"""训练数据：稳定的计划、实际表现、每周汇总和下次目标。

- 开始训练时按保存的周计划原样复制（不调用 AI、不改周计划），同样的计划每次安排出来都一样。
  每个动作记下处方签名（周计划、动作、类型、组数、次数、重量），判断进步时只用按同一个处方完成的训练；
  一周里两天安排了同样的处方（例如周一、周五都是卧推 3×8 60kg）算同一个处方。
- 实际表现只从 set_log 来：训练完成或之后补记时，按这次训练当前的记录（带数据版本）重写每组表现，
  更新力量数据和那一周的汇总。同一个版本重复同步没有变化；不解析报告文字，不编数据。
- 下次目标和实际表现、历史训练分开存，按固定的保守规则（RULE_TEXT）采用，记下依据的两次训练和当时的数据版本；
  只用于之后新建的、处方签名相同的训练，不改进行中和已完成的训练。证据不够就保持原来的目标。
  这个规则是产品默认做法，不是生理学结论。
"""
import hashlib
import json
import logging
import math
import re
from datetime import date, timedelta

from . import clock, db, plan_constraints, session_reader, strength as strength_store, workout
from .db import connect

log = logging.getLogger("evolve.review")

RULE = "progression-v1"
RULE_TEXT = ("连续两次按同样的重量完成全部计划组，每组次数达到目标上限、每组都记了 RPE 且不超过 8，"
             "下次加约 2.5%（按 0.25kg 取整）；每个动作每周最多加一次")
MAX_RPE = 8
STEP_KG = 0.25
INCREASE = 0.025
WEIGHT_REVIEW_GAP_KG = 10.0  # 工作组与目标相差至少 10 kg 时核对，确认后才改重

# 休息日加练、当天已经练过再加练：固定安排，不让 AI 临场编
LIGHT_SESSION = [
    {"name": "椭圆机慢速 + 动态拉伸", "kind": "warmup", "sets": 1, "reps": "8分钟", "weight": 0},
    {"name": "椭圆机", "kind": "cardio", "sets": 1, "reps": "35分钟", "weight": 0},
    {"name": "平板支撑", "kind": "core", "sets": 3, "reps": "45秒", "weight": 0},
]


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:16]


def template_sig(program_id: int, ex: dict) -> str:
    """周计划里某个动作的处方签名。换了周计划、或者这个动作的组数 / 次数 / 重量改了，签名就不一样"""
    sets, reps, weight, _rest, _notes, kind = workout.targets(ex)
    return _hash([program_id, ex["name"], kind, sets, reps, weight])


def iso_week(day: str) -> str:
    year, week, _ = date.fromisoformat(day).isocalendar()
    return f"{year}-W{week:02d}"


def week_start(day: str) -> str:
    d = date.fromisoformat(day)
    return (d - timedelta(days=d.weekday())).isoformat()


def _rep_range(text: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"\s*(\d+)\s*(?:[-–~～至到]\s*(\d+))?\s*(?:次|reps?)?\s*", str(text or ""), re.IGNORECASE)
    if not m:
        return None
    low, high = int(m[1]), int(m[2] or m[1])
    return (low, high) if 0 < low <= high else None


def upper_reps(text: str) -> int | None:
    """目标次数的上限：「8」→ 8，「8-10」→ 10；「30秒」「力竭」这类无法判断的返回 None"""
    bounds = _rep_range(text)
    return bounds[1] if bounds else None


def weight_gaps(program, sessions, next_targets):
    """只提供固定计划的核对依据，不采用新重量。每个动作只看最近一次，避免从旧记录择优。"""
    if not program or not sessions:
        return []
    active = {t["template_sig"]: t["weight"] for t in next_targets}
    templates = {template_sig(program["id"], ex): workout.targets(ex)[2]
                 for day in program["days"] for ex in day["exercises"]}
    gaps, seen = [], set()
    for day, exercises in sessions:
        for ex, sets in exercises:
            name, sig = ex["name"], ex.get("prescription_sig")
            if ex["kind"] != "strength" or name in seen:
                continue
            seen.add(name)
            if (sig not in templates or ex["target_source"] not in ("template", "adopted")
                    or "辅助" in name or "助力" in name):
                continue
            goal = ex["target_weight"]
            if goal <= 0 or not sets:
                continue
            # 以末尾完整工作组中最轻的一组为准，不用单组最高值或推算重量。允许前面有额外热身组。
            count = max(2, ex["target_sets"])
            work = sets[-count:]
            floor = min(s["weight"] for s in work)
            current = active.get(sig, templates[sig])
            upper = max(goal, current) + WEIGHT_REVIEW_GAP_KG
            lower = min(goal, current) - WEIGHT_REVIEW_GAP_KG
            # 下调须整组偏轻，热身或最后一组减重不代表整次训练的工作重量。
            down = floor > 0 and max(s["weight"] for s in work) <= lower
            if not down and max(s["weight"] for s in sets) < upper:
                continue
            reps = _rep_range(ex["target_reps"])
            reason = ""
            if not reps:
                reason = "需要明确的目标次数"
            elif len(work) < count or any(s["reps"] < reps[0] for s in work):
                reason = f"还没有 {count} 组都达到目标次数"
            elif down and floor >= templates[sig]:
                reason = "工作重量未低于固定计划的基础重量，请先核对进阶目标"
            elif not down and floor < upper:
                reason = "不能只按个别较重的组修改计划"
            elif not down and any(s["rpe"] is not None and s["rpe"] > MAX_RPE for s in work):
                reason = "有组用力程度较高，先核对体感"
            elif not plan_constraints.resolve(ex):
                reason = "无法核对所需器材，请在固定计划中手动修改"
            gap = dict(exercise=name, date=day, template_sig=sig, target_weight=goal,
                       working_weight=floor if not reason else None, sets=len(work), reason=reason)
            if down:
                gap["direction"] = "down"
            gaps.append(gap)
    return gaps


def restore_weight_targets(conn, snapshot):
    """撤销核重时，只恢复本次替换且训练依据至今未变的进阶目标。"""
    replaced = {g["template_sig"] for g in snapshot["weight_gaps"] if g["working_weight"] is not None}
    for target in snapshot["next_targets"]:
        sig = target["template_sig"]
        if sig not in replaced:
            continue
        sources = json.loads(target["sources"])
        if not sources or any(_revision_of(conn, s["session_id"]) != s["revision"] for s in sources):
            continue
        conn.execute("UPDATE next_target SET status='active' WHERE template_sig=? AND exercise=? AND weight=? "
                     "AND sources=? AND status='invalidated' AND NOT EXISTS "
                     "(SELECT 1 FROM next_target WHERE template_sig=? AND status='active')",
                     (sig, target["exercise"], target["weight"], target["sources"], sig))


# ---------- 周计划 ----------

def legacy_week(days: list[dict]) -> list[dict]:
    """旧的循环规划（按顺序轮换的几天）按固定规则排成一周：力量日放周一、二、四、五，周三和周六有氧，周日休息"""
    strength = [d for d in days if any(workout.infer_kind(e["name"]) == "strength" for e in d["exercises"])] or days
    cardio_day = {"name": "有氧（中低强度）", "type": "cardio", "focus": "恢复和消耗，心率保持在能说短句的强度",
                  "exercises": LIGHT_SESSION}
    rest_day = {"name": "休息", "type": "rest", "focus": "完全休息：拉伸 10 分钟、散步、睡够 7-8 小时", "exercises": []}
    slots = [0, 1, 3, 4]
    week = []
    for i in range(7):
        if i in slots and slots.index(i) < len(strength):
            d = strength[slots.index(i)]
            week.append({"name": d["name"], "type": "strength", "focus": d.get("focus", ""), "exercises": d["exercises"]})
        elif i == 6:
            week.append(rest_day)
        else:
            week.append(cardio_day)
    return week


def weekly_view(program: dict | None) -> dict | None:
    """按周使用的计划。旧的循环规划只在读的时候排成一周，不改保存的规划"""
    if not program or workout.is_weekly(program):
        return program
    return {**program, "days": legacy_week(program["days"]), "legacy_cycle": True}


def _current_prescriptions(conn) -> dict[tuple[str, str], float]:
    """当前周计划里每个动作的 (名称, 处方签名) → 计划重量"""
    row = conn.execute("SELECT * FROM program WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return {}
    program = weekly_view({**dict(row), "days": json.loads(row["days"])})
    return {(ex["name"], template_sig(program["id"], ex)): workout.targets(ex)[2]
            for day in program["days"] for ex in day["exercises"]}


def _active_targets(conn) -> dict[tuple[str, str], dict]:
    current = _current_prescriptions(conn)
    rows = conn.execute("SELECT * FROM next_target WHERE status = 'active' ORDER BY id").fetchall()
    return {(r["exercise"], r["template_sig"]): dict(r) for r in rows if (r["exercise"], r["template_sig"]) in current}


def prescribe(program: dict, day: dict, *, conn=None) -> list[dict]:
    """按周计划这一天原样复制出今天的动作。有按规则采用的下次目标、而且处方没变时用目标重量"""
    if conn is None:
        with connect() as opened:
            return prescribe(program, day, conn=opened)
    targets = _active_targets(conn)
    out = []
    for ex in day["exercises"]:
        ex = dict(ex)
        sig = template_sig(program["id"], ex)
        target = targets.get((ex["name"], sig))
        ex["prescription_sig"] = sig
        if target:
            ex.update(weight=target["weight"], target_source="adopted", next_target_id=target["id"])
        else:
            ex["target_source"] = "template"
        out.append(ex)
    return out


def invalidate_stale_targets() -> int:
    """周计划被明确修改后，处方已经不在计划里的下次目标作废（之后的训练按新计划的重量）"""
    with connect() as conn:
        db.write_lock(conn)
        current = _current_prescriptions(conn)
        stale = [r["id"] for r in conn.execute("SELECT id, exercise, template_sig FROM next_target WHERE status = 'active'")
                 if (r["exercise"], r["template_sig"]) not in current]
        for i in stale:
            conn.execute("UPDATE next_target SET status = 'invalidated' WHERE id = ?", (i,))
    return len(stale)


# ---------- 实际表现 ----------

def _session_rows(conn, session_id: int) -> list[tuple[dict, list[dict]]]:
    return session_reader.exercise_rows(conn, [session_id])[session_id]


def session_revision(session: dict, rows) -> str:
    """这次训练实际记录的版本：日期、状态、每个动作的目标和每一组"""
    return _hash([session["date"], session["status"], [
        [e["id"], e["name"], e["kind"], e["target_sets"], e["target_reps"], e["target_weight"], e.get("prescription_sig"),
         [[s["id"], s["weight"], s["reps"], s["rpe"]] for s in sets]] for e, sets in rows]])


def _revision_of(conn, session_id: int) -> str | None:
    row = conn.execute("SELECT * FROM session WHERE id = ?", (session_id,)).fetchone()
    return session_revision(dict(row), _session_rows(conn, session_id)) if row else None


def data_revision(session_id: int) -> str | None:
    with db.read_snapshot() as conn:
        return _revision_of(conn, session_id)


def sync_session(session_id: int) -> str | None:
    """完成的训练按当前记录同步事实：每组表现、力量数据、本周汇总，再评估下次目标。
    在一个写事务里读、算、写，不会用旧数据覆盖新数据；同一个版本重复同步没有变化。
    返回这次的数据版本；训练还没完成（或已取消）时什么都不做，返回 None"""
    with connect() as conn:
        db.write_lock(conn)
        row = conn.execute("SELECT * FROM session WHERE id = ?", (session_id,)).fetchone()
        if not row or row["status"] != "done":
            return None
        session = dict(row)
        rows = _session_rows(conn, session_id)
        revision = session_revision(session, rows)
        old = conn.execute("SELECT revision FROM session_review WHERE session_id = ?", (session_id,)).fetchone()
        if old and old["revision"] == revision:
            return revision
        conn.execute("DELETE FROM set_performance WHERE session_id = ?", (session_id,))
        for e, sets in rows:
            # 计时动作记的是时长，不算力量表现
            if e["kind"] in workout.TIMED_KINDS:
                continue
            for i, s in enumerate(sets, start=1):
                conn.execute(
                    "INSERT INTO set_performance (set_id, session_id, exercise_id, exercise, set_index, date, weight, reps, "
                    "rpe, target_weight, target_reps, revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (s["id"], session_id, e["id"], e["name"], i, session["date"], s["weight"], s["reps"], s["rpe"],
                     e["target_weight"], e["target_reps"], revision))
            best = workout.top_set(sets)
            if best:
                strength_store.upsert(conn, e["name"], best[0], best[1], "session", session["date"])
        _recheck_targets(conn, session_id)
        detail = _evaluate_session(conn, session, rows)
        conn.execute(
            "INSERT INTO session_review (session_id, revision, synced_at, adoption, detail) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET revision = excluded.revision, synced_at = excluded.synced_at, "
            "adoption = excluded.adoption, detail = excluded.detail",
            (session_id, revision, clock.stamp(), "adopted" if "adopted" in detail.values() else "none",
             json.dumps(detail, ensure_ascii=False)))
        _refresh_week(conn, week_start(session["date"]))
    return revision


def after_change(session_id: int) -> None:
    """训练完成后又补记、删组、改动作：重新同步事实（进行中的训练什么都不做）。失败不影响已经保存的训练记录"""
    try:
        sync_session(session_id)
    except Exception:  # noqa: BLE001 - 事实同步失败不能让记录本身报错
        log.exception("syncing session facts failed")


# ---------- 下次目标 ----------

def _evidence(conn, name: str, rows: list) -> str:
    """两次训练是否满足加重规则；满足返回空字符串，否则返回原因"""
    if len(rows) < 2:
        return "需要两次按同样安排完成的训练"
    weight = rows[0]["target_weight"]
    if weight <= 0 or any(r["target_weight"] != weight for r in rows):
        return "两次的目标重量不同，或者没有负重"
    if len({(r["target_sets"], r["target_reps"]) for r in rows}) != 1:
        return "两次的组数 / 次数安排不同"
    upper = upper_reps(rows[0]["target_reps"])
    if upper is None:
        return "目标次数不是固定的次数，不自动调整"
    for r in rows:
        sets = conn.execute("SELECT weight, reps, rpe FROM set_log WHERE exercise_id = ? ORDER BY id", (r["id"],)).fetchall()
        if len(sets) < r["target_sets"]:
            return "有计划的组没有做"
        for s in sets:
            if s["weight"] < weight:
                return "有的组重量低于目标"
            if s["reps"] < upper:
                return f"有的组没做到 {upper} 次"
            if s["rpe"] is None:
                return "有的组没记 RPE"
            if s["rpe"] > MAX_RPE:
                return f"有的组 RPE 超过 {MAX_RPE}"
    return ""


def _evaluate(conn, name: str, sig: str, current: dict, targets: dict) -> str:
    rows = conn.execute(
        "SELECT e.id, e.session_id, e.target_sets, e.target_reps, e.target_weight, s.date FROM session_exercise e "
        "JOIN session s ON s.id = e.session_id WHERE e.name = ? AND e.prescription_sig = ? AND e.kind = 'strength' "
        "AND s.status = 'done' ORDER BY s.date DESC, s.id DESC LIMIT 2", (name, sig)).fetchall()
    reason = _evidence(conn, name, rows)
    if reason:
        return reason
    weight = rows[0]["target_weight"]
    active = targets.get((name, sig))
    if active and sorted(s["session_id"] for s in json.loads(active["sources"])) == sorted(r["session_id"] for r in rows):
        return "adopted"  # 就是按这两次训练采用的（例如之后补记过、重新核对仍然成立）
    # 两次训练用的必须是现在生效的重量；用旧重量的记录已经用过了，不能再加一次
    if weight != (active["weight"] if active else current[(name, sig)]):
        return "这两次训练的重量已经调整过"
    increment = math.floor(weight * INCREASE / STEP_KG) * STEP_KG
    if increment < STEP_KG:
        return "加重幅度不到 0.25kg，保持现在的重量"
    week = iso_week(rows[0]["date"])
    if conn.execute("SELECT 1 FROM next_target WHERE exercise = ? AND iso_week = ?", (name, week)).fetchone():
        return "这个动作这周已经调整过一次"
    sources = [{"session_id": r["session_id"], "revision": _revision_of(conn, r["session_id"])} for r in rows]
    conn.execute("UPDATE next_target SET status = 'superseded' WHERE exercise = ? AND template_sig = ? AND status = 'active'",
                 (name, sig))
    conn.execute(
        "INSERT INTO next_target (exercise, template_sig, weight, previous_weight, rule, iso_week, sources, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (name, sig, round(weight + increment, 2), weight, RULE, week, json.dumps(sources), clock.stamp()))
    return "adopted"


def _evaluate_session(conn, session: dict, rows) -> dict[str, str]:
    """这次训练里按周计划安排的力量动作，逐个判断下次要不要加重。返回 {动作: adopted 或保持原样的原因}"""
    current = _current_prescriptions(conn)
    targets = _active_targets(conn)
    result = {}
    for e, _sets in rows:
        sig = e.get("prescription_sig")
        if e["kind"] != "strength" or not sig:
            continue
        if (e["name"], sig) not in current:
            result[e["name"]] = "周计划里这个动作的安排改过，不自动调整"
            continue
        result[e["name"]] = _evaluate(conn, e["name"], sig, current, targets)
    return result


def _recheck_targets(conn, session_id: int) -> None:
    """依据的训练之后被补记、修改过：重新核对证据，不满足了就撤销这个目标（已经用过它的训练不改）"""
    for t in conn.execute("SELECT * FROM next_target WHERE status = 'active'").fetchall():
        sources = json.loads(t["sources"])
        if session_id not in [s["session_id"] for s in sources]:
            continue
        rows = [conn.execute(
            "SELECT e.id, e.session_id, e.target_sets, e.target_reps, e.target_weight FROM session_exercise e "
            "JOIN session s ON s.id = e.session_id WHERE e.session_id = ? AND e.name = ? AND e.prescription_sig = ? "
            "AND s.status = 'done'", (s["session_id"], t["exercise"], t["template_sig"])).fetchone() for s in sources]
        rows = [r for r in rows if r]
        if _evidence(conn, t["exercise"], rows) or rows[0]["target_weight"] != t["previous_weight"]:
            conn.execute("UPDATE next_target SET status = 'revoked' WHERE id = ?", (t["id"],))
        else:
            fresh = [{"session_id": s["session_id"], "revision": _revision_of(conn, s["session_id"])} for s in sources]
            conn.execute("UPDATE next_target SET sources = ? WHERE id = ?", (json.dumps(fresh), t["id"]))


# ---------- 每周汇总 ----------

def _week_data(conn, start: str) -> dict:
    end = (date.fromisoformat(start) + timedelta(days=6)).isoformat()
    sessions = conn.execute("SELECT COUNT(*) AS n FROM session WHERE status = 'done' AND date BETWEEN ? AND ?",
                            (start, end)).fetchone()["n"]
    rows = conn.execute(
        "SELECT e.name, e.kind, l.weight, l.reps FROM set_log l JOIN session_exercise e ON e.id = l.exercise_id "
        "JOIN session s ON s.id = e.session_id WHERE s.status = 'done' AND s.date BETWEEN ? AND ? ORDER BY l.id",
        (start, end)).fetchall()
    exercises: dict[str, dict] = {}
    volume, cardio = 0.0, 0
    for r in rows:
        if r["kind"] in workout.TIMED_KINDS:
            cardio += r["reps"] if r["kind"] == "cardio" else 0
            continue
        ex = exercises.setdefault(r["name"], {"sets": 0, "volume_kg": 0.0, "best": None})
        ex["sets"] += 1
        ex["volume_kg"] = round(ex["volume_kg"] + r["weight"] * r["reps"], 2)
        if ex["best"] is None or (r["weight"], r["reps"]) > tuple(ex["best"]):
            ex["best"] = [r["weight"], r["reps"]]
        volume += r["weight"] * r["reps"]
    return {"week_start": start, "sessions": sessions, "strength_sets": sum(e["sets"] for e in exercises.values()),
            "volume_kg": round(volume, 2), "cardio_minutes": cardio, "exercises": exercises}


def _refresh_week(conn, start: str) -> dict:
    data = _week_data(conn, start)
    previous = _week_data(conn, (date.fromisoformat(start) - timedelta(days=7)).isoformat())
    data["previous"] = {k: previous[k] for k in ("sessions", "strength_sets", "volume_kg", "cardio_minutes")}
    data["trends"] = {
        name: {"best": ex["best"], "previous_best": previous["exercises"][name]["best"]}
        for name, ex in data["exercises"].items() if name in previous["exercises"]
    }
    revision = _hash(data)
    conn.execute(
        "INSERT INTO weekly_review (week_start, revision, data, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(week_start) DO UPDATE SET revision = excluded.revision, data = excluded.data, "
        "updated_at = excluded.updated_at WHERE weekly_review.revision != excluded.revision",
        (start, revision, json.dumps(data, ensure_ascii=False), clock.stamp()))
    return data | {"revision": revision}


def weekly_summary(offset: int = 0) -> dict:
    """某一周的汇总（offset=0 本周，-1 上周）。按当前的完成记录重新算，数据变了才更新保存的版本"""
    start = (date.fromisoformat(week_start(clock.today().isoformat())) + timedelta(days=7 * offset)).isoformat()
    with connect() as conn:
        db.write_lock(conn)
        return _refresh_week(conn, start)


# ---------- 读出来给 App、报告和教练用 ----------

def session_review(session_id: int) -> dict:
    """一次训练的复盘：事实同步到的数据版本、每组表现、每个动作下次目标的评估结果"""
    with connect() as conn:
        row = conn.execute("SELECT * FROM session_review WHERE session_id = ?", (session_id,)).fetchone()
        sets = [dict(r) for r in conn.execute(
            "SELECT * FROM set_performance WHERE session_id = ? ORDER BY exercise_id, set_index", (session_id,))]
        current = _revision_of(conn, session_id)
        targets = [_target_view(r) for r in conn.execute("SELECT * FROM next_target ORDER BY id")
                   if session_id in [s["session_id"] for s in json.loads(r["sources"])]]
    return {
        "session_id": session_id,
        "revision": row["revision"] if row else None,
        "current_revision": current,
        "synced": bool(row) and row["revision"] == current,
        "synced_at": row["synced_at"] if row else None,
        "evaluations": json.loads(row["detail"]) if row else {},
        "performance": sets,
        "targets": targets,
        "rule": RULE_TEXT,
    }


def _target_view(r) -> dict:
    return {"id": r["id"], "exercise": r["exercise"], "weight": r["weight"], "previous_weight": r["previous_weight"],
            "status": r["status"], "rule": r["rule"], "iso_week": r["iso_week"], "created_at": r["created_at"],
            "sources": json.loads(r["sources"])}


def strength_details(rows: list[dict]) -> list[dict]:
    """力量数据附上最近一次训练每组的实际表现和按规则采用的下次目标（只增加字段）"""
    with connect() as conn:
        targets = {k[0]: v for k, v in _active_targets(conn).items()}
        for r in rows:
            last = conn.execute(
                "SELECT session_id, date FROM set_performance WHERE exercise = ? ORDER BY date DESC, session_id DESC LIMIT 1",
                (r["exercise"],)).fetchone()
            r["last_session_date"] = last["date"] if last else None
            r["last_sets"] = [dict(s) for s in conn.execute(
                "SELECT weight, reps, rpe FROM set_performance WHERE session_id = ? AND exercise = ? ORDER BY set_index",
                (last["session_id"], r["exercise"]))] if last else []
            target = targets.get(r["exercise"])
            r["next_target"] = (_target_view(target) | {"rule_text": RULE_TEXT}) if target else None
    return rows


def report_footer(session_id: int) -> str:
    """训练报告最后由服务端写的一段：这次按实际记录更新了哪些数据、下次目标采用了没有。报告正文里的建议不会自动采用"""
    review = session_review(session_id)
    counts: dict[str, int] = {}
    for s in review["performance"]:
        counts[s["exercise"]] = counts.get(s["exercise"], 0) + 1
    lines = ["**数据更新（按实际记录）**"]
    if counts:
        strength = {s["exercise"]: s for s in strength_store.list_strength()}
        for name, n in counts.items():
            s = strength.get(name)
            best = f"，力量数据 {s['weight']:g}kg×{s['reps']}" if s and s["source"] == "session" else ""
            lines.append(f"- {name}：记录了 {n} 组{best}")
    else:
        lines.append("- 这次没有力量组的记录，力量数据没有变化")
    lines.append("**下次目标**")
    adopted = [t for t in review["targets"] if t["status"] == "active"]
    for t in adopted:
        lines.append(f"- 已采用：{t['exercise']} 下次 {t['weight']:g}kg（原来 {t['previous_weight']:g}kg）")
    kept = {k: v for k, v in review["evaluations"].items() if v != "adopted"}
    for name, reason in kept.items():
        lines.append(f"- 保持原来的目标：{name}（{reason}）")
    if not adopted and not kept:
        lines.append("- 这次训练不是按周计划原样安排的，不自动调整目标")
    lines.append(f"- 规则：{RULE_TEXT}。上面「下次怎么练」里的其他建议没有自动采用，要改计划请告诉教练。")
    return "\n".join(lines)


def coach_context() -> str:
    """给教练看的：按规则采用的下次目标（开始训练时自动用这个重量）"""
    with connect() as conn:
        targets = list(_active_targets(conn).values())
    if not targets:
        return ""
    return "\n".join(f"{t['exercise']}: 下次 {t['weight']:g}kg（原来 {t['previous_weight']:g}kg，{t['created_at'][:10]} 按规则采用）"
                     for t in targets)
