"""账号内计划撤销栈。每次只保存实际改动的模板和单日处方，不复制训练和对话。"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
import hashlib
import json
import secrets
import time

from . import clock, db, plan_constraints as rules, profile_store, training_review, weight_followup

KEEP = 10
PLAN_TOOLS = {"set_program", "update_program_day", "set_day_plan"}
_pending: ContextVar[dict | None] = ContextVar("pending_plan_edits", default=None)


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _read(conn, key):
    if key == "week":
        row = conn.execute("SELECT id,name,description,days FROM program WHERE active=1 ORDER BY id DESC LIMIT 1").fetchone()
        return {**dict(row), "days": json.loads(row["days"])} if row else None
    row = conn.execute("SELECT plan FROM day_plan WHERE date=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def _digest(values):
    return hashlib.sha256(_json(values).encode()).hexdigest()


def _record(conn, before, source, review_id=None):
    after = {key: _read(conn, key) for key in before}
    changed = {key: value for key, value in before.items() if after[key] != value}
    if not changed:
        return
    if "week" in changed:
        weight_followup.retire_changed(conn, after["week"])
    expected = _digest({key: after[key] for key in changed})
    conn.execute("INSERT INTO plan_snapshot(revision,created_at,source,previous,expected,review_id) "
                 "VALUES(?,?,?,?,?,?)", (secrets.token_hex(32), clock.stamp(), source, _json(changed), expected, review_id))
    conn.execute("DELETE FROM plan_snapshot WHERE id NOT IN (SELECT id FROM plan_snapshot ORDER BY id DESC LIMIT ?)", (KEEP,))


@contextmanager
def edit(key):
    with db.connect() as conn:
        db.write_lock(conn)
        batch = _pending.get()
        if batch is not None:
            if key not in batch:
                batch[key] = _read(conn, key)
            yield conn
        else:
            before = {key: _read(conn, key)}
            yield conn
            _record(conn, before, "手动修改")


@contextmanager
def review(conn, job_id):
    before = {"week": _read(conn, "week")}
    yield
    _record(conn, before, "计划复评", job_id)


@contextmanager
def batch(actions, request_ns):
    if not any(a.tool in PLAN_TOOLS and a.status == "planned" for a in actions):
        if db.active_job.get():
            with db.write_batch():
                yield
        else:
            yield
        return
    with db.write_batch() as conn:
        # 撤销单日覆盖会直接删除该行，不能只依靠 day_plan.updated_ns 检查迟到的模型结果。
        last = conn.execute("SELECT value FROM app_setting WHERE key='plan_restored_ns'").fetchone()
        if last and int(last[0]) > request_ns:
            raise db.Conflict("教练生成期间计划已回退，请查看新计划后再调整")
        before = {}
        token = _pending.set(before)
        try:
            yield
        finally:
            _pending.reset(token)
        _record(conn, before, "AI 教练")


def mark_restore(conn):
    # A command submitted before the undo must not silently reapply it when its turn comes.
    conn.execute("""UPDATE ai_task SET state='paused',detail='计划已回退，请核对后再继续。'
                    WHERE state='queued' AND photo=0""")
    conn.execute("INSERT OR REPLACE INTO app_setting(key,value) VALUES('plan_restored_ns',?)", (str(time.time_ns()),))


def _summary(row):
    before = json.loads(row["previous"])
    labels = []
    if "week" in before:
        labels.append("每周模板" if before["week"] else "新建周计划")
    days = sorted(key for key in before if key != "week")
    if days:
        labels.append(f"{len(days)} 天单日安排")
    details = []
    if "week" in before:
        name = before["week"]["name"] if before["week"] else "未设置周计划"
        details.append("每周模板 → " + name)
    for day in days:
        name = before[day]["name"] if before[day] else "跟随周模板（无模板时留空）"
        details.append(day + " → " + name)
    stamp = clock.parse_instant(row["created_at"]).astimezone(clock.zone()).strftime("%Y-%m-%d %H:%M")
    return {"revision": row["revision"], "time": stamp, "source": row["source"],
            "creates_week": "week" in before and before["week"] is None,
            "label": "、".join(labels), "details": "\n".join(details)}


def history():
    with db.read_snapshot() as conn:
        return [_summary(row) for row in conn.execute("SELECT * FROM plan_snapshot ORDER BY id DESC LIMIT ?", (KEEP,))]


def latest(conn, revision):
    row = conn.execute("SELECT * FROM plan_snapshot ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        raise db.Conflict("暂无可撤销的修改。只能恢复启用快照后保存的计划。")
    before = json.loads(row["previous"])
    if row["revision"] != revision or _digest({key: _read(conn, key) for key in before}) != row["expected"]:
        raise db.Conflict("计划已变化，请刷新版本后重试")
    return row


def restore(conn, row):
    """调用方持有写事务。先逐项校验，再恢复存储内容，保留原模板 ID 和日期继承关系。"""
    before = json.loads(row["previous"])
    current_week = _read(conn, "week")
    program = before.get("week", current_week)
    profile = profile_store.get_profile(conn)
    gear = profile_store.current_equipment(conn, profile)
    template = training_review.weekly_view(program)
    if "week" in before and template:
        current = training_review.weekly_view(current_week)
        for i, day in enumerate(template["days"]):
            if not current or day != current["days"][i]:
                rules.check_coach_day(day, gear, profile)
    for key, value in before.items():
        if key == "week":
            continue
        if conn.execute("SELECT 1 FROM session WHERE date=? AND status!='cancelled'", (key,)).fetchone():
            raise db.Conflict(f"{key} 的训练已开始，本次未回退任何安排")
        old_day = value or (template["days"][date.fromisoformat(key).weekday()] if template else None)
        if old_day:
            rules.check_coach_day(old_day, gear, profile)

    if "week" in before:
        conn.execute("UPDATE program SET active=0 WHERE active=1")
        if program:
            saved = conn.execute("UPDATE program SET active=1,name=?,description=?,days=? WHERE id=?",
                                 (program["name"], program["description"], _json(program["days"]), program["id"]))
            if saved.rowcount != 1:
                raise db.Conflict("原周计划已不存在，本次未回退")
        training_review.invalidate_stale_targets()
        weight_followup.retire_changed(conn, program)
    for key, value in before.items():
        if key == "week":
            continue
        if value is None:
            conn.execute("DELETE FROM day_plan WHERE date=?", (key,))
        else:
            conn.execute("UPDATE day_plan SET plan=?,updated_ns=? WHERE date=?", (_json(value), time.time_ns(), key))
    if any(_read(conn, k) != v for k, v in before.items()):
        raise db.Conflict("恢复结果核对失败，计划未改动")
    conn.execute("DELETE FROM plan_snapshot WHERE id=?", (row["id"],))
    mark_restore(conn)
