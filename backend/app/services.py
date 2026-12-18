"""业务逻辑。HTTP 接口和 AI 工具调用共用这一层，保证两边行为一致。"""
import calendar
import hashlib
import json
import math
import re
import time
from datetime import date, timedelta, timezone
from typing import Any

from . import clock, equipment, plan_constraints
from .db import connect


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


def today() -> str:
    """用户时区的业务日期"""
    return clock.today().isoformat()


# ---------- 设置 ----------

def get_setting(key: str) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT value FROM app_setting WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_setting(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO app_setting (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value WHERE value != excluded.value",
            (key, value),
        )


# ---------- 个人资料 ----------

def get_profile() -> dict:
    with connect() as conn:
        row = conn.execute("SELECT data FROM profile WHERE id = 1").fetchone()
    return json.loads(row["data"]) if row else {}


def update_profile(patch: dict) -> dict:
    profile = get_profile()
    for key, value in patch.items():
        if value is None or value == "":
            profile.pop(key, None)
        else:
            profile[key] = value
    with connect() as conn:
        conn.execute(
            "INSERT INTO profile (id, data) VALUES (1, ?) "
            "ON CONFLICT(id) DO UPDATE SET data = excluded.data",
            (json.dumps(profile, ensure_ascii=False),),
        )
        weight = _to_float(patch.get("weight_kg"))
        if weight:
            conn.execute(
                "INSERT INTO body_weight (date, weight) VALUES (?, ?) "
                "ON CONFLICT(date) DO UPDATE SET weight = excluded.weight",
                (today(), weight),
            )
        from . import coach_review
        coach_review.queue_plan(conn, "equipment" if "equipment" in patch else "profile")
    return profile


def _to_float(value) -> float | None:
    try:
        return float(str(value).lower().replace("kg", "").strip())
    except (TypeError, ValueError):
        return None


def weight_history(limit: int = 10) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT date, weight FROM body_weight ORDER BY date DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


# ---------- 训练规划 ----------

def get_active_program() -> dict | None:
    with connect() as conn:
        return _active_program(conn)


def _active_program(conn) -> dict | None:
    row = conn.execute("SELECT * FROM program WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return None
    program = dict(row)
    program["days"] = json.loads(program["days"])
    return program


# 「上肢A（胸+三头）」「下肢 2」这类名称里跟在中文后面的字母 / 数字编号
_DAY_CODE = re.compile(r"(?<=[\u4e00-\u9fff])\s*[A-Za-z0-9](?=\s*(?:[（(]|$))")


def clean_day_name(name: str) -> str:
    """去掉训练日名称里的 A/B、1/2 编号：「上肢A（胸+三头）」→「上肢（胸+三头）」"""
    return _DAY_CODE.sub("", name).strip()


def _clean_days(days: list[dict]) -> list[dict]:
    """去掉编号。原本不同的两天去掉编号后重名（例如「上肢A」「上肢B」都变成「上肢」）时保留原名，
    开始训练前由 AI 改成描述性名称；原本就同名的（例如两个「有氧」日）不算冲突"""
    originals: dict[str, set[str]] = {}
    for d in days:
        originals.setdefault(clean_day_name(d["name"]), set()).add(d["name"])
    return [
        {**d, "name": n} if len(originals[n]) == 1 else d
        for d, n in ((d, clean_day_name(d["name"])) for d in days)
    ]


def normalize_program_names() -> None:
    """启动时把当前规划和进行中的训练里的编号式名称清理掉"""
    program = get_active_program()
    if program:
        days = _clean_days(program["days"])
        if days != program["days"]:
            with connect() as conn:
                conn.execute("UPDATE program SET days = ? WHERE id = ?",
                             (json.dumps(days, ensure_ascii=False), program["id"]))
    with connect() as conn:
        for row in conn.execute("SELECT id, title FROM session WHERE status = 'active'").fetchall():
            title = clean_day_name(row["title"])
            if title != row["title"] and "（" in title:
                conn.execute("UPDATE session SET title = ? WHERE id = ?", (title, row["id"]))


WEEKDAY_NAMES = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
# strength 力量日（含热身、核心、有氧）/ cardio 有氧日（不练力量）/ rest 休息日
DAY_TYPES = ("strength", "cardio", "rest")


def today_index() -> int:
    """周计划里今天是第几天：周一 0 … 周日 6"""
    return clock.today().weekday()


def is_weekly(program: dict | None) -> bool:
    return bool(program) and len(program["days"]) == 7 and all(d.get("type") in DAY_TYPES for d in program["days"])


def _check_day(day: dict) -> None:
    plan_constraints.check_stretches(day.get("exercises", []))
    if day.get("type") not in DAY_TYPES:
        raise ValueError(f"「{day.get('name')}」的 type 必须是 {DAY_TYPES} 之一")
    if day["type"] != "rest" and not day.get("exercises"):
        raise ValueError(f"「{day.get('name')}」不是休息日，需要安排动作")
    if day["type"] == "cardio" and any(e.get("kind") == "strength" for e in day.get("exercises", [])):
        raise ValueError(f"「{day.get('name')}」是有氧日，不要安排力量动作")


def set_program(name: str, description: str, days: list[dict]) -> dict:
    """周计划：按周一到周日顺序的 7 天，每天是力量日、有氧日或休息日"""
    if len(days) != 7:
        raise ValueError(f"周计划必须正好 7 天（周一到周日），现在是 {len(days)} 天")
    for day in days:
        day.setdefault("exercises", [])
        _check_day(day)
    days = _clean_days(days)
    with connect() as conn:
        conn.execute("UPDATE program SET active = 0")
        conn.execute(
            "INSERT INTO program (name, description, days) VALUES (?, ?, ?)",
            (name, description, json.dumps(days, ensure_ascii=False)),
        )
    return get_active_program()


def program_slot(program: dict | None, day_index: int) -> dict:
    """每周固定安排只从 program 读取，不查询任何具体日期的记录。"""
    if not program:
        raise NotFound("还没有训练规划")
    if not is_weekly(program):
        raise Conflict("旧版循环计划请先由教练制定一周计划")
    if not 0 <= day_index < 7:
        raise ValueError("星期超出范围")
    raw = program["days"][day_index]
    content = json.dumps(["weekly", program["id"], day_index, raw], sort_keys=True).encode()
    plan = _template_day(raw)
    return {"index": day_index, "day": plan, "revision": hashlib.sha256(content).hexdigest(), **plan_timing(plan)}


def plan_timing(day: dict, *, snapshot=False) -> dict:
    return {"stretch_minutes": plan_constraints.stretch_minutes(day),
            "estimated_minutes": math.ceil(plan_constraints.estimated_minutes(day, snapshot=snapshot))}


def update_program_day(day_index: int, day: dict, revision: str | None = None) -> dict:
    with connect() as conn:
        _write_lock(conn)
        program = _active_program(conn)
        if not program:
            raise NotFound("还没有训练规划")
        if revision is not None and program_slot(program, day_index)["revision"] != revision:
            raise Conflict("周计划已更新，请重新打开后再修改")
        if not 0 <= day_index < len(program["days"]):
            raise ValueError(f"day_index 超出范围 (0..{len(program['days']) - 1})")
        day.setdefault("exercises", [])
        if is_weekly(program):
            day.setdefault("type", program["days"][day_index].get("type", "strength"))
            _check_day(day)
        program["days"][day_index] = day
        program["days"] = _clean_days(program["days"])
        conn.execute(
            "UPDATE program SET days = ? WHERE id = ?",
            (json.dumps(program["days"], ensure_ascii=False), program["id"]),
        )
    return program


def normalize_day_plan(plan: dict) -> dict:
    """手工和教练共用同一份校验。教练可以省略组间休息和动作提示。"""
    try:
        if not isinstance(plan["exercises"], list):
            raise ValueError()
        moves = []
        for ex in plan["exercises"]:
            rest = 0 if ex["kind"] in TIMED_KINDS else 90
            moves.append({"rest_sec": rest, "notes": "", **ex})
        result = plan_constraints.SingleDay.model_validate({**plan, "exercises": moves}).model_dump()
    except (TypeError, KeyError, ValueError):
        raise ValueError("请检查训练名称和动作处方，含拉伸最多 17 个动作，组数 1–20，重量 0–1000 kg，休息 0–600 秒") from None
    _check_day(result)
    if result["type"] == "rest" and result["exercises"]:
        raise ValueError("休息日不能安排动作")
    return plan_constraints.with_stretches(result)


def _template_day(day: dict) -> dict:
    """补齐旧周模板的缺省字段，只传可编辑的动作处方。"""
    exercises = []
    for ex in day.get("exercises", []):
        sets, reps, weight, rest, notes, kind = _targets(ex)
        exercises.append(dict(name=ex["name"], kind=kind, sets=sets, reps=reps,
                              weight=weight, rest_sec=rest, notes=notes))
    return plan_constraints.with_stretches(dict(name=day["name"], type=day["type"],
                                                focus=day.get("focus") or "", exercises=exercises))


def _empty_day() -> dict:
    return {"type": "unplanned", "name": "", "focus": "", "exercises": []}


def _read_day_plan(conn, day: str) -> dict:
    row = conn.execute("SELECT plan FROM day_plan WHERE date = ?", (day,)).fetchone()
    cancelled = conn.execute("SELECT 1 FROM day_override WHERE date = ?", (day,)).fetchone()
    session = conn.execute(
        "SELECT id,title,status,notes FROM session WHERE date = ? AND status != 'cancelled' ORDER BY id LIMIT 1",
        (day,)).fetchone()
    if session:
        # 主训练开始后看当时实际采用的动作目标，不能让新模板改写过去，也不返回任何组记录。
        moves = [dict(ex) for ex in conn.execute(
            "SELECT name,kind,target_sets AS sets,target_reps AS reps,target_weight AS weight,rest_sec,notes "
            "FROM session_exercise WHERE session_id = ? ORDER BY position,id", (session["id"],))]
        kind = "strength" if any(e["kind"] == "strength" for e in moves) else "cardio"
        plan = dict(name=session["title"], type=kind, focus=session["notes"], exercises=moves)
    elif row:
        plan = plan_constraints.with_stretches(json.loads(row["plan"]))
    else:
        from .training_review import prescribe, weekly_view
        program = weekly_view(_active_program(conn))
        if program:
            template = program["days"][date.fromisoformat(day).weekday()]
            if day == today() and template.get("exercises"):
                # 编辑今天时，初始重量应与点「开始」实际采用的下次目标一致。
                template = {**template, "exercises": prescribe(program, template)}
            plan = _template_day(template)
        else:
            plan = _empty_day()
    result = {"date": day, "day": plan, "custom": bool(row), "cancelled": bool(cancelled),
              "session_status": session["status"] if session else None}
    profile = conn.execute("SELECT data FROM profile WHERE id=1").fetchone()
    person = json.loads(profile["data"]) if profile else {}
    gear = current_equipment(conn, person)
    # A venue edit while a draft is open also invalidates its equipment assumptions.
    content = json.dumps([result, gear, person.get("equipment"), person.get("session_minutes")], sort_keys=True).encode()
    conflicts = [] if session else plan_constraints.missing(plan, gear)
    replacement = None
    if conflicts:
        strength = [dict(r) for r in conn.execute("SELECT exercise,weight FROM strength")]
        replacement = plan_constraints.adapt_day(plan, gear, strength)
        if replacement:
            try:
                plan_constraints.check_coach_day(replacement, gear, person)
            except ValueError:
                # A like-for-like swap alone cannot solve a shorter time budget.
                replacement = None
    return {**result, "revision": hashlib.sha256(content).hexdigest(), **plan_timing(plan, snapshot=bool(session)),
            "equipment_conflicts": conflicts, "equipment_suggestion": replacement}


def get_day_plan(day: str) -> dict:
    with connect() as conn:
        conn.execute("BEGIN")
        return _read_day_plan(conn, clock.parse_day(day))


def check_day_edit(current: dict, revision: str | None) -> None:
    if current["session_status"]:
        raise Conflict("当天训练已开始，不能覆盖已安排的训练记录")
    if revision is not None and current["revision"] != revision:
        raise Conflict("计划已更新，请重新打开这一天后再修改")


def save_day_plan(day: str, plan: dict, revision: str | None = None, *, request_ns: int | None = None) -> dict:
    """只写入所选日期，不更新周模板、取消状态或训练会话。"""
    day = clock.parse_day(day)
    value = normalize_day_plan(plan)
    with connect() as conn:
        _write_lock(conn)
        check_day_edit(_read_day_plan(conn, day), revision)
        # 普通教练对话只有在模型返回后才知道目标日期。防止覆盖生成期间手动保存的新内容。
        if request_ns is not None and conn.execute(
                "SELECT 1 FROM day_plan WHERE date=? AND updated_ns>?", (day, request_ns)).fetchone():
            raise Conflict("教练生成期间这一天已被修改，请查看新计划后再调整")
        conn.execute("INSERT INTO day_plan(date,plan,updated_ns) VALUES (?,?,?) "
                     "ON CONFLICT(date) DO UPDATE SET plan=excluded.plan, updated_ns=excluded.updated_ns "
                     "WHERE plan != excluded.plan",
                     (day, json.dumps(value, ensure_ascii=False, sort_keys=True), time.time_ns()))
        return _read_day_plan(conn, day)


def _day_activity(start: str, end: str, *, include_plans: bool = True) -> dict[str, dict]:
    """实际训练和取消只属于指定日期，不能随周模板重复。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT date, title, status FROM session WHERE date BETWEEN ? AND ? AND status != 'cancelled' ORDER BY id",
            (start, end),
        ).fetchall()
        activity = {}
        if include_plans:
            for row in conn.execute("SELECT date,plan FROM day_plan WHERE date BETWEEN ? AND ?", (start, end)):
                activity[row["date"]] = {"sessions": [], "plan": json.loads(row["plan"])}
    for r in rows:
        day = activity.setdefault(r["date"], {"sessions": []})
        day["sessions"].append({"title": r["title"], "status": r["status"]})
    for override in overrides_between(start, end):
        day = activity.setdefault(override["date"], {"sessions": []})
        day.update(cancelled=True, cancel_reason=override["reason"])
    return activity


def month_activity(month: str) -> dict[str, dict]:
    """仅返回稀疏的状态及单日调整摘要，省略动作、训练重点和取消原因。"""
    first = date.fromisoformat(clock.parse_day(f"{month}-01"))
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    return {
        day: {"sessions": info["sessions"], "cancelled": info.get("cancelled", False),
              **({"plan": {k: info["plan"][k] for k in ("name", "type")}} if "plan" in info else {})}
        for day, info in _day_activity(first.isoformat(), last.isoformat()).items()
    }


def week_overview(program: dict | None, *, include_exercises: bool = False,
                  include_plans: bool = True) -> list[dict]:
    """本周一到周日：计划内容 + 那天实际的训练"""
    monday = clock.today() - timedelta(days=today_index())
    dates = [(monday + timedelta(days=i)).isoformat() for i in range(7)]
    activity = _day_activity(dates[0], dates[-1], include_plans=include_plans)
    week = []
    for i in range(7):
        template = program["days"][i] if program else _empty_day()
        info = activity.get(dates[i], {})
        custom = info.pop("plan", None)
        d = custom or template
        week.append({
            "index": i,
            "weekday": WEEKDAY_NAMES[i],
            "date": dates[i],
            "name": d["name"],
            "type": d.get("type", "strength"),
            "focus": d.get("focus", ""),
            "is_today": i == today_index(),
            "sessions": [],
            "cancelled": False,
            "cancel_reason": "",
            **({"custom": True} if custom else {}),
            **({"exercises": d["exercises"]} if include_exercises else {}),
            **info,
        })
    return week


# ---------- 按日期取消 / 恢复训练 ----------
# 只影响那一天，不改周计划模板；已经记录的组不删

def day_override(day: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM day_override WHERE date = ?", (clock.parse_day(day),)).fetchone()
    return dict(row) if row else None


def overrides_between(start: str, end: str) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM day_override WHERE date BETWEEN ? AND ? ORDER BY date", (start, end))]


def is_cancelled(day: str) -> bool:
    return day_override(day) is not None


def cancel_day(day: str, reason: str = "") -> dict:
    """取消某一天的训练。重复取消不会有变化。那天还没记录任何组的进行中训练标记为 cancelled（不删除）；
    已经记录了组的进行中训练不能悄悄取消，要先完成它"""
    day = clock.parse_day(day)
    with connect() as conn:
        # 先拿写锁再检查：和同时进行的记录一组（log_set）互斥，不会出现取消后又记进去、记录被藏起来的情况
        _write_lock(conn)
        active = conn.execute(
            "SELECT id FROM session WHERE status = 'active' AND date = ? ORDER BY id", (day,)).fetchall()
        logged = [r["id"] for r in active if conn.execute(
            "SELECT 1 FROM set_log l JOIN session_exercise e ON e.id = l.exercise_id WHERE e.session_id = ? LIMIT 1",
            (r["id"],)).fetchone()]
        if logged:
            raise ValueError(f"{day} 的训练（session_id={logged[0]}）已经记录了内容，不能直接取消；先在训练页点「完成训练」")
        existed = conn.execute("SELECT 1 FROM day_override WHERE date = ?", (day,)).fetchone() is not None
        if not existed:
            conn.execute("INSERT INTO day_override (date, status, reason, created_at) VALUES (?, 'cancelled', ?, ?)",
                         (day, reason or "", clock.stamp()))
        ids = [r["id"] for r in active]
        for i in ids:
            conn.execute("UPDATE session SET status = 'cancelled' WHERE id = ?", (i,))
    return {"date": day, "cancelled": True, "already_cancelled": existed and not ids, "cancelled_session_ids": ids}


def restore_day(day: str) -> dict:
    """恢复某一天：只删这一天的取消标记，其他日期和周计划不变。重复恢复不会有变化"""
    day = clock.parse_day(day)
    with connect() as conn:
        restored = _clear_override(conn, day)
    return {"date": day, "cancelled": False, "restored": restored}


def _clear_override(conn, day: str) -> bool:
    return conn.execute("DELETE FROM day_override WHERE date = ?", (day,)).rowcount > 0


def _write_lock(conn) -> None:
    """立即拿到数据库写锁，之后的「先查再写」在同一个事务里完成"""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")


def _require_open(conn, session_id: int) -> None:
    """取消了的训练不能再记录（记进去也会被历史和统计过滤掉，等于丢了）"""
    row = conn.execute("SELECT status, date FROM session WHERE id = ?", (session_id,)).fetchone()
    if row and row["status"] == "cancelled":
        raise ValueError(f"这次训练（{row['date']}）已经取消了，不能再记录；先恢复那天、重新开始训练")


# ---------- 训练记录 ----------

def get_session(session_id: int) -> dict:
    with connect() as conn:
        row = conn.execute("SELECT * FROM session WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise NotFound(f"训练 {session_id} 不存在")
        session = dict(row)
        exercises = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM session_exercise WHERE session_id = ? ORDER BY position, id",
                (session_id,),
            )
        ]
        for ex in exercises:
            ex["sets"] = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, weight, reps, rpe, created_at FROM set_log "
                    "WHERE exercise_id = ? ORDER BY id",
                    (ex["id"],),
                )
            ]
    session["exercises"] = exercises
    session["minutes"] = session_minutes(session)
    # 1.27 会按此字段额外询问时长。只有旧训练还需要单独填写。
    session["planned_stretch_minutes"] = 5 if exercises and not any(
        plan_constraints.is_stretch(e) for e in exercises) else 0
    report = get_report(session_id)
    session["report_status"] = report["status"] if report else "none"
    return session


def session_minutes(session: dict) -> int:
    """训练时长：力量和核心按组的记录时间跨度估算（时间戳不可靠时按每组 2.5 分钟），热身和有氧直接加上记录的分钟数。
    点了「完成训练」之后补记的组不拉长时间跨度。"""
    # 时间戳先转成绝对时间再比较、相减：新旧格式混在一起、中途换了时区也不会算错
    finished = clock.parse_instant(session.get("finished_at"))
    timed = sum(st["reps"] for ex in session["exercises"] if ex.get("kind") in TIMED_KINDS for st in ex["sets"])
    sets = [st for ex in session["exercises"] if ex.get("kind") not in TIMED_KINDS for st in ex["sets"]]
    instants = (clock.parse_instant(st["created_at"]) for st in sets)
    times = sorted(t for t in instants if t and (not finished or t <= finished))
    span = 0.0
    if len(times) > 1:
        span = (times[-1] - times[0]).total_seconds() / 60 + 3
    legacy = 0 if has_logged_stretch(session) else session.get("stretch_minutes") or 0
    return round(max(span, len(sets) * 2.5) + timed) + legacy


def has_logged_stretch(session):
    return any(e.get("kind") == "stretch" and e["sets"] for e in session["exercises"])


# 完成后多久内训练页仍显示这次训练（方便补记、看报告）
RECENT_FINISH_HOURS = 16


def get_active_session() -> dict | None:
    """进行中的训练，不管是哪天开始的（夜里练到第二天也还是同一次）"""
    with connect() as conn:
        row = conn.execute("SELECT id FROM session WHERE status = 'active' ORDER BY id DESC LIMIT 1").fetchone()
    return get_session(row["id"]) if row else None


def get_current_session() -> dict | None:
    """训练页显示的训练：进行中的；没有的话，最近刚完成的那次"""
    active = get_active_session()
    if active:
        return active
    # finished_at 新旧格式不同（带偏移 / 服务器本地时间），不能按字符串比较：转成绝对时间再比
    # 先换成 UTC 再减：带时区的本地时间直接相减是按墙上时间算的，跨夏令时会差一小时
    since = clock.now().astimezone(timezone.utc) - timedelta(hours=RECENT_FINISH_HOURS)
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, finished_at FROM session WHERE status = 'done' AND finished_at IS NOT NULL "
            "ORDER BY id DESC LIMIT 50"
        ).fetchall()
    recent = [(t, r["id"]) for r in rows if (t := clock.parse_instant(r["finished_at"])) and t >= since]
    return get_session(max(recent)[1]) if recent else None


def create_session(
    title: str,
    exercises: list[dict],
    program_id: int | None = None,
    day_index: int | None = None,
    notes: str = "",
    restore: bool = False,
    plan_revision: str | None = None,
) -> dict:
    """新建今天的训练。restore=True 表示用户明确要练今天：在同一个事务里清掉今天的取消标记，
    建训练失败时取消标记保持不变"""
    with connect() as conn:
        if plan_revision is not None:
            _write_lock(conn)
            if _read_day_plan(conn, today())["revision"] != plan_revision:
                raise Conflict("今天的计划有变化，请刷新后重新开始")
        cur = conn.execute(
            "INSERT INTO session (date, title, program_id, day_index, notes) VALUES (?, ?, ?, ?, ?)",
            (today(), title, program_id, day_index, notes),
        )
        session_id = cur.lastrowid
        for i, ex in enumerate(exercises):
            _insert_exercise(conn, session_id, i, ex)
        if restore:
            _clear_override(conn, today())
    return get_session(session_id)


def replan_session(session_id: int, title: str, exercises: list[dict], notes: str | None = None,
                   day_index: int | None = None, program_id: int | None = None, restore: bool = False,
                   keep_logged_day: bool = False) -> dict:
    """整体重新安排一次训练：已经记录过组的动作保留（记录不能丢），其余换成新的安排。
    新安排里和已记录动作同名的，直接改那个动作的目标，不重复添加（同名的按顺序一一对应，见 match_logged）。
    一次都还没记录时，这次训练就是今天的：日期改成今天，day_index 和 program_id 也跟着改成今天的，三者保持一致；
    已经记录过的训练保留原来的日期、day_index 和 program_id。
    keep_logged_day=True：之前某天开始、已经记录了内容的训练不能拿来安排今天（报错，不改动）。
    restore=True 时在同一个事务里清掉这次训练所在那天的取消标记（只清那一天）。
    先拿写锁再读这次训练的状态：读和改之间不会有别的请求插进来记一组、然后被这里删掉"""
    with connect() as conn:
        _write_lock(conn)
        row = conn.execute("SELECT * FROM session WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise NotFound(f"训练 {session_id} 不存在")
        session = dict(row)
        _require_open(conn, session_id)
        rows = conn.execute(
            "SELECT e.*, (SELECT COUNT(*) FROM set_log l WHERE l.exercise_id = e.id) AS logged_sets "
            "FROM session_exercise e WHERE e.session_id = ? ORDER BY e.position, e.id",
            (session_id,),
        ).fetchall()
        logged = [dict(r) for r in rows if r["logged_sets"]]
        if keep_logged_day and logged and session["date"] != today():
            raise ValueError(f"进行中的训练是 {session['date']} 开始的，已经记录了内容但还没点完成。"
                             "先让用户在训练页点「完成训练」，再安排今天的")
        conn.execute(
            f"DELETE FROM session_exercise WHERE session_id = ? AND id NOT IN ({','.join('?' * len(logged))})",
            (session_id, *(ex["id"] for ex in logged)),
        )
        # 已经做过、新安排里没有的动作排在最前面，后面按新安排的顺序
        kept, matched = match_logged(logged, exercises)
        for i, ex in enumerate(kept):
            conn.execute("UPDATE session_exercise SET position = ? WHERE id = ?", (i, ex["id"]))
        for i, (ex, row) in enumerate(zip(exercises, matched), start=len(kept)):
            if row is not None:
                if (row["kind"] == "stretch") != (_kind_of(ex) == "stretch"):
                    raise ValueError("不能改变已记录拉伸的计时方式")
                # 目标换成了新的安排，不再是周计划原来的处方
                conn.execute(
                    "UPDATE session_exercise SET position = ?, target_sets = ?, target_reps = ?, target_weight = ?, "
                    "rest_sec = ?, notes = ?, kind = ?, prescription_sig = NULL, target_source = '' WHERE id = ?",
                    (i, *_targets(ex), row["id"]),
                )
            else:
                _insert_exercise(conn, session_id, i, ex)
        if logged:
            conn.execute("UPDATE session SET title = ?, notes = COALESCE(?, notes) WHERE id = ?",
                         (title, notes, session_id))
        else:
            conn.execute(
                "UPDATE session SET title = ?, notes = COALESCE(?, notes), date = ?, day_index = ?, program_id = ? "
                "WHERE id = ?",
                (title, notes, today(), day_index if day_index in range(7) else today_index(), program_id, session_id),
            )
        if restore:
            _clear_override(conn, session["date"] if logged else today())
        _touch(conn, session_id)
    return get_session(session_id)


def match_logged(logged: list[dict], exercises: list[dict]) -> tuple[list[dict], list[dict | None]]:
    """新安排里的每个动作按名称对应一个已经记录过的动作（同名的按顺序一一对应，一个已记录的动作只对应一次）。
    返回 (没有对应上、原样保留的已记录动作, 新安排每个动作对应的已记录动作或 None)。已记录的动作一个都不丢"""
    free = list(logged)
    matched = []
    for ex in exercises:
        row = next((r for r in free if r["name"] == ex["name"]), None)
        if row is not None:
            free.remove(row)
        matched.append(row)
    return free, matched


# 一次训练里的四类内容，按这个顺序做
KINDS = ("warmup", "strength", "core", "cardio", "stretch")
# 计时动作每条记录的 reps 是分钟，不计入力量数据和肌群统计
TIMED_KINDS = ("warmup", "cardio", "stretch")

_KIND_KEYWORDS = {
    "warmup": ("热身", "激活", "动态拉伸", "关节活动", "开合跳", "慢骑热身"),
    "cardio": ("跑步机", "椭圆机", "动感单车", "单车", "划船机", "爬楼", "风阻", "快走", "慢跑",
               "跳绳", "有氧", "HIIT", "游泳", "骑行"),
    "core": ("卷腹", "平板支撑", "健腹轮", "举腿", "死虫", "鸟狗", "俄罗斯转体", "侧桥", "核心", "腹",
             "悬垂抬腿", "登山跑", "帕洛夫"),
}


def infer_kind(name: str) -> str:
    """AI 没写类型时按名称判断，旧的规划模板也靠这个归类"""
    for kind in ("warmup", "cardio", "core"):
        if any(k in name for k in _KIND_KEYWORDS[kind]):
            return kind
    return "strength"


def _kind_of(ex: dict) -> str:
    kind = ex.get("kind")
    return kind if kind in KINDS else infer_kind(ex["name"])


def _targets(ex: dict) -> tuple:
    """(target_sets, target_reps, target_weight, rest_sec, notes, kind)，没写的按类型给默认值"""
    kind = _kind_of(ex)
    return (
        int(ex.get("sets") or (1 if kind in TIMED_KINDS else 3)),
        str(ex.get("reps") or ""),
        float(ex.get("weight") or 0),
        int(ex["rest_sec"] if ex.get("rest_sec") not in (None, "") else (0 if kind in TIMED_KINDS else 90)),
        ex.get("notes") or "",
        kind,
    )


def _insert_exercise(conn, session_id: int, position: int, ex: dict) -> int:
    if ex.get("kind") == "stretch":
        plan_constraints.check_stretches([ex])
    # prescription_sig / target_source / next_target_id 只有按周计划开始训练时才有（见 training_review.prescribe）
    cur = conn.execute(
        "INSERT INTO session_exercise "
        "(session_id, position, name, target_sets, target_reps, target_weight, rest_sec, notes, kind, "
        "prescription_sig, target_source, next_target_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (session_id, position, ex["name"], *_targets(ex),
         ex.get("prescription_sig"), ex.get("target_source") or "", ex.get("next_target_id")),
    )
    return cur.lastrowid


def _touch(conn, session_id: int) -> None:
    """已完成的训练又被修改（补记有氧、补一组等）：清掉热量估算，报告标记为过期，之后会重新生成"""
    row = conn.execute("SELECT status FROM session WHERE id = ?", (session_id,)).fetchone()
    if row and row["status"] == "done":
        conn.execute("UPDATE session SET calories = NULL WHERE id = ?", (session_id,))
        conn.execute(
            "UPDATE session_report SET status = 'outdated' WHERE session_id = ? AND status = 'ready'",
            (session_id,),
        )
        from . import coach_review
        coach_review.queue_report(conn, session_id, "correction")


def add_exercise(session_id: int, ex: dict, position: int | None = None) -> dict:
    get_session(session_id)  # 校验存在
    with connect() as conn:
        _write_lock(conn)
        _require_open(conn, session_id)
        if position is None:
            row = conn.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 AS p FROM session_exercise WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            position = row["p"]
        else:
            conn.execute(
                "UPDATE session_exercise SET position = position + 1 "
                "WHERE session_id = ? AND position >= ?",
                (session_id, position),
            )
        _insert_exercise(conn, session_id, position, ex)
        _touch(conn, session_id)
    return get_session(session_id)


_EXERCISE_FIELDS = {
    "name": "name",
    "sets": "target_sets",
    "reps": "target_reps",
    "weight": "target_weight",
    "rest_sec": "rest_sec",
    "notes": "notes",
    "kind": "kind",
}


def update_exercise(exercise_id: int, fields: dict) -> dict:
    updates = {_EXERCISE_FIELDS[k]: v for k, v in fields.items() if k in _EXERCISE_FIELDS and v is not None}
    if "kind" in updates and updates["kind"] not in KINDS:
        raise ValueError(f"动作类型只能是 {KINDS}")
    with connect() as conn:
        _write_lock(conn)
        row = conn.execute(
            "SELECT * FROM session_exercise WHERE id = ?", (exercise_id,)
        ).fetchone()
        if not row:
            raise NotFound(f"动作 {exercise_id} 不存在")
        _require_open(conn, row["session_id"])
        if updates:
            new = dict(row) | updates
            if (new["kind"] == "stretch") != (row["kind"] == "stretch") and conn.execute(
                    "SELECT 1 FROM set_log WHERE exercise_id=?", (exercise_id,)).fetchone():
                raise ValueError("不能改变已记录拉伸的计时方式")
            if new["kind"] == "stretch":
                plan_constraints.check_stretches([dict(name=new["name"], kind="stretch", sets=new["target_sets"],
                                                       reps=new["target_reps"], weight=new["target_weight"],
                                                       rest_sec=new["rest_sec"])])
            assignments = ", ".join(f"{col} = ?" for col in updates)
            # 改了目标（组数、次数、重量、动作）就不再是周计划原来的处方，不拿来判断该不该加重
            if {"name", "target_sets", "target_reps", "target_weight", "kind"} & set(updates):
                assignments += ", prescription_sig = NULL, target_source = 'edited'"
            conn.execute(
                f"UPDATE session_exercise SET {assignments} WHERE id = ?",
                (*updates.values(), exercise_id),
            )
            _touch(conn, row["session_id"])
    return get_session(row["session_id"])


def remove_exercise(exercise_id: int) -> dict:
    with connect() as conn:
        _write_lock(conn)
        row = conn.execute(
            "SELECT session_id FROM session_exercise WHERE id = ?", (exercise_id,)
        ).fetchone()
        if not row:
            raise NotFound(f"动作 {exercise_id} 不存在")
        _require_open(conn, row["session_id"])
        conn.execute("DELETE FROM session_exercise WHERE id = ?", (exercise_id,))
        _touch(conn, row["session_id"])
    return get_session(row["session_id"])


def log_set(exercise_id: int, weight: float, reps: int, rpe: float | None = None) -> dict:
    with connect() as conn:
        # 和取消那天（cancel_day）互斥：检查训练状态和写入在同一个写事务里
        _write_lock(conn)
        row = conn.execute(
            "SELECT session_id,kind FROM session_exercise WHERE id = ?", (exercise_id,)
        ).fetchone()
        if not row:
            raise NotFound(f"动作 {exercise_id} 不存在")
        _require_open(conn, row["session_id"])
        if row["kind"] == "stretch" and (weight or type(reps) is not int or not 1 <= reps <= 120):
            raise ValueError("拉伸只记分钟数，范围 1–120")
        conn.execute(
            "INSERT INTO set_log (exercise_id, weight, reps, rpe, created_at) VALUES (?, ?, ?, ?, ?)",
            (exercise_id, weight, reps, rpe, clock.stamp()),
        )
        _touch(conn, row["session_id"])
    return get_session(row["session_id"])


def delete_set(set_id: int) -> dict:
    with connect() as conn:
        _write_lock(conn)
        row = conn.execute(
            "SELECT e.session_id FROM set_log s JOIN session_exercise e ON e.id = s.exercise_id "
            "WHERE s.id = ?",
            (set_id,),
        ).fetchone()
        if not row:
            raise NotFound(f"组 {set_id} 不存在")
        _require_open(conn, row["session_id"])
        conn.execute("DELETE FROM set_log WHERE id = ?", (set_id,))
        _touch(conn, row["session_id"])
    return get_session(row["session_id"])


def finish_session(session_id: int, notes: str | None = None, stretch_minutes: int | None = None) -> dict:
    if stretch_minutes is not None and (type(stretch_minutes) is not int or not 0 <= stretch_minutes <= 120):
        raise ValueError("拉伸时间请填写 0 到 120 分钟")
    with connect() as conn:
        # 和取消那天互斥：取消了的训练不能再标记完成（App 里可能还留着旧的 id）
        _write_lock(conn)
        if not conn.execute("SELECT 1 FROM session WHERE id = ?", (session_id,)).fetchone():
            raise NotFound(f"训练 {session_id} 不存在")
        _require_open(conn, session_id)
        conn.execute(
            "UPDATE session SET status = 'done', finished_at = ?, notes = COALESCE(?, notes), "
            "stretch_minutes = COALESCE(?, stretch_minutes) WHERE id = ?",
            (clock.stamp(), notes, stretch_minutes, session_id),
        )
        from . import coach_review
        coach_review.queue_report(conn, session_id)
    return get_session(session_id)


def set_session_calories(session_id: int, calories: float) -> None:
    with connect() as conn:
        conn.execute("UPDATE session SET calories = ? WHERE id = ?", (round(calories), session_id))


def delete_session(session_id: int) -> None:
    with connect() as conn:
        _write_lock(conn)
        conn.execute("DELETE FROM session WHERE id = ?", (session_id,))
        conn.execute("DELETE FROM chat_message WHERE thread = ?", (f"session-{session_id}",))
        from . import coach_review
        coach_review.after_delete(conn, session_id)


def list_sessions(limit: int = 30) -> list[dict]:
    with connect() as conn:
        ids = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM session WHERE status != 'cancelled' ORDER BY date DESC, id DESC LIMIT ?", (limit,))
        ]
    return [get_session(i) for i in ids]


def sessions_between(start: str, end: str) -> list[dict]:
    with connect() as conn:
        ids = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM session WHERE date BETWEEN ? AND ? AND status != 'cancelled' "
                "ORDER BY date DESC, id DESC",
                (start, end),
            )
        ]
    return [get_session(i) for i in ids]


def exercise_history(name: str, limit: int = 5) -> list[dict]:
    """某个动作最近几次训练的实际完成情况，用于渐进超负荷。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT e.id, s.date, e.target_sets, e.target_reps, e.target_weight "
            "FROM session_exercise e JOIN session s ON s.id = e.session_id "
            "WHERE e.name = ? ORDER BY s.date DESC, s.id DESC LIMIT ?",
            (name, limit),
        ).fetchall()
        result = []
        for r in rows:
            sets = conn.execute(
                "SELECT weight, reps, rpe FROM set_log WHERE exercise_id = ? ORDER BY id", (r["id"],)
            ).fetchall()
            result.append(
                {
                    "date": r["date"],
                    "target": f"{r['target_sets']}x{r['target_reps']} @ {r['target_weight']}kg",
                    "done": [dict(s) for s in sets],
                }
            )
    return result


# ---------- 训练报告 ----------

def get_report(session_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM session_report WHERE session_id = ?", (session_id,)).fetchone()
    return dict(row) if row else None


def set_report(session_id: int, status: str, content: str = "", revision: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO session_report (session_id, status, content, revision) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET status = excluded.status, content = excluded.content, "
            "revision = excluded.revision, created_at = datetime('now', 'localtime')",
            (session_id, status, content, revision),
        )


def save_report(session_id: int, revision: str | None, content: str, current_revision: str | None) -> str:
    """保存生成好的报告。只写开始生成时登记的那一版（之后又开始了新的生成，这份就作废）；
    生成期间训练记录又变了，报告标记为 outdated。返回保存后的状态，作废时返回 superseded"""
    status = "ready" if current_revision == revision else "outdated"
    with connect() as conn:
        cur = conn.execute(
            "UPDATE session_report SET status = ?, content = ?, generated_date = ?, created_at = datetime('now', 'localtime') "
            "WHERE session_id = ? AND status = 'pending' AND revision IS ?",
            (status, content, today(), session_id, revision),
        )
    return status if cur.rowcount else "superseded"


def list_reports(limit: int = 10) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT r.session_id, r.status, r.content, r.created_at, s.date, s.title FROM session_report r "
            "JOIN session s ON s.id = r.session_id ORDER BY s.date DESC, s.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------- 力量数据 ----------

def estimate_1rm(weight: float, reps: int) -> float:
    """Epley 公式；次数太多时估算不准，不参与计算"""
    if weight <= 0 or reps <= 0 or reps > 12:
        return 0
    return weight if reps == 1 else weight * (1 + reps / 30)


def top_set(sets: list[dict]) -> tuple[float, int] | None:
    """一个动作里最有代表性的一组：重量最大，同重量取次数最多"""
    if not sets:
        return None
    best = max(sets, key=lambda s: (s["weight"], s["reps"]))
    return best["weight"], best["reps"]


def _upsert_strength(conn, exercise: str, weight: float, reps: int, source: str, day: str,
                     note: str | None = None) -> None:
    row = conn.execute("SELECT * FROM strength WHERE exercise = ?", (exercise,)).fetchone()
    if row and row["date"] > day:
        return  # 已经有更新的数据，不用旧训练覆盖
    if row and row["date"] < day and (row["weight"], row["reps"]) != (weight, reps):
        prev = (row["weight"], row["reps"])
    elif row:
        # 同一天重复更新（例如训练完成后又补了一组）不改变「上次」
        prev = (row["prev_weight"], row["prev_reps"])
    else:
        prev = (None, None)
    conn.execute(
        "INSERT INTO strength (exercise, weight, reps, prev_weight, prev_reps, source, date, note) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(exercise) DO UPDATE SET "
        "weight = excluded.weight, reps = excluded.reps, prev_weight = excluded.prev_weight, "
        "prev_reps = excluded.prev_reps, source = excluded.source, date = excluded.date, note = excluded.note",
        (exercise, weight, reps, *prev, source, day, note if note is not None else (row["note"] if row else "")),
    )


def backfill_kinds() -> None:
    """升级时给已有动作按名称补上类型（旧数据都默认是力量）"""
    with connect() as conn:
        rows = conn.execute("SELECT id, name FROM session_exercise").fetchall()
        for r in rows:
            kind = infer_kind(r["name"])
            if kind != "strength":
                conn.execute("UPDATE session_exercise SET kind = ? WHERE id = ?", (kind, r["id"]))


def backfill_strength() -> None:
    """升级后第一次启动：用已完成的历史训练补齐还没有力量数据的动作"""
    with connect() as conn:
        known = {r["exercise"] for r in conn.execute("SELECT exercise FROM strength")}
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM session WHERE status = 'done' ORDER BY date, id")]
    for session_id in ids:
        session = get_session(session_id)
        with connect() as conn:
            for ex in session["exercises"]:
                best = top_set(ex["sets"]) if ex.get("kind") not in TIMED_KINDS else None
                if best and ex["name"] not in known:
                    _upsert_strength(conn, ex["name"], best[0], best[1], "session", session["date"])


def list_strength() -> list[dict]:
    with connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM strength ORDER BY date DESC, exercise")]
        best: dict[str, float] = {}
        for r in conn.execute(
            "SELECT e.name, l.weight, l.reps FROM set_log l JOIN session_exercise e ON e.id = l.exercise_id"
        ):
            best[r["name"]] = max(best.get(r["name"], 0), estimate_1rm(r["weight"], r["reps"]))
    for r in rows:
        current = estimate_1rm(r["weight"], r["reps"])
        r["estimated_1rm"] = round(current, 1)
        r["best_1rm"] = round(max(current, best.get(r["exercise"], 0)), 1)
    return rows


def set_strength(exercise: str, weight: float, reps: int, note: str = "") -> None:
    with connect() as conn:
        _upsert_strength(conn, exercise.strip(), weight, reps, "manual", today(), note or "")


def delete_strength(exercise: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM strength WHERE exercise = ?", (exercise,))


# ---------- 器材 ----------

def get_equipment_ids() -> list[str]:
    with connect() as conn:
        return [r["id"] for r in conn.execute("SELECT id FROM equipment_owned")]


def current_equipment(conn=None, profile=None) -> list[str] | None:
    if conn is None:
        with connect() as opened:
            opened.execute("BEGIN")
            row = opened.execute("SELECT data FROM profile WHERE id=1").fetchone()
            return current_equipment(opened, json.loads(row["data"]) if row else {})
    ids = [r["id"] for r in conn.execute("SELECT id FROM equipment_owned")]
    configured = conn.execute("SELECT 1 FROM app_setting WHERE key='equipment_configured'").fetchone()
    return equipment.current(ids, profile.get("equipment", ""), bool(configured))


def equipment_change(conn=None):
    """Last inventory edit, kept separately from the list of currently usable items."""
    if conn is None:
        with connect() as opened:
            return equipment_change(opened)
    row = conn.execute("SELECT value FROM app_setting WHERE key='equipment_change'").fetchone()
    return json.loads(row["value"]) if row else {}


def set_equipment(ids: list[str]) -> list[str]:
    from .equipment import BY_ID
    unknown = [i for i in ids if i not in BY_ID]
    if unknown:
        raise ValueError(f"未知的器材 {unknown}")
    with connect() as conn:
        _write_lock(conn)
        before = {r["id"] for r in conn.execute("SELECT id FROM equipment_owned")}
        after = set(ids)
        if before != after:
            change = {"date": today(), "added": sorted(after - before), "removed": sorted(before - after)}
            conn.execute("INSERT INTO app_setting(key,value) VALUES ('equipment_change',?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(change),))
        conn.execute("DELETE FROM equipment_owned")
        conn.execute("INSERT OR IGNORE INTO app_setting(key,value) VALUES ('equipment_configured','1')")
        conn.executemany("INSERT OR IGNORE INTO equipment_owned (id) VALUES (?)", [(i,) for i in ids])
        from . import coach_review
        coach_review.queue_plan(conn, "equipment")
    return get_equipment_ids()


def update_equipment(add: list[str], remove: list[str]) -> list[str]:
    current = set(get_equipment_ids())
    return set_equipment(sorted((current | set(add)) - set(remove)))


# ---------- AI 次数 ----------

def take_ai_call(limit: int) -> bool:
    """今天的 AI 次数加 1；已经到上限时不加，返回 False。一条语句完成，并发请求也不会超"""
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO ai_usage (date, calls) VALUES (?, 1) "
            "ON CONFLICT(date) DO UPDATE SET calls = calls + 1 WHERE calls < ?",
            (today(), limit),
        )
        return cur.rowcount > 0


# ---------- 删除数据 ----------

RESET_SCOPES = {
    "sessions": ["DELETE FROM session", "DELETE FROM chat_message WHERE thread LIKE 'session-%'",
                 "DELETE FROM day_override", "DELETE FROM set_performance", "DELETE FROM session_review",
                 "DELETE FROM weekly_review", "DELETE FROM next_target"],
    "meals": ["DELETE FROM meal_log"],
    "chat": ["DELETE FROM chat_message"],
    "plans": ["DELETE FROM program", "DELETE FROM day_plan", "DELETE FROM diet_plan", "DELETE FROM next_target"],
    "strength": ["DELETE FROM strength"],
    "profile": ["DELETE FROM profile", "DELETE FROM body_weight", "DELETE FROM equipment_owned",
                "DELETE FROM app_setting WHERE key IN ('equipment_configured', 'equipment_change')"],
}


def reset(scope: str) -> None:
    if scope == "all":
        statements = [sql for group in RESET_SCOPES.values() for sql in group]
    elif scope in RESET_SCOPES:
        statements = RESET_SCOPES[scope]
    else:
        raise ValueError(f"未知的删除范围 {scope}")
    with connect() as conn:
        for sql in statements:
            conn.execute(sql)
        if scope == "all":
            conn.execute("DELETE FROM app_setting WHERE key='ai_provider_v1'")
        if scope in ("all", "sessions", "plans", "profile", "strength"):
            # Review snapshots must not retain data the user explicitly removed.
            conn.execute("DELETE FROM coach_job")
            conn.execute("DELETE FROM coach_plan_version")
            conn.execute("UPDATE session_report SET status='outdated',coach_job_id=NULL WHERE coach_job_id IS NOT NULL")


# ---------- 饮食 ----------

def get_diet_plan() -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT data FROM diet_plan WHERE active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return json.loads(row["data"]) if row else None


def set_diet_plan(plan: dict) -> dict:
    with connect() as conn:
        conn.execute("UPDATE diet_plan SET active = 0")
        conn.execute(
            "INSERT INTO diet_plan (data) VALUES (?)", (json.dumps(plan, ensure_ascii=False),)
        )
    return plan


def list_meals(day: str) -> list[dict]:
    with connect() as conn:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM meal_log WHERE date = ? ORDER BY id", (day,))
        ]


def add_meal(meal: dict) -> dict:
    values = (
        date.fromisoformat(meal["date"]).isoformat() if meal.get("date") else today(),
        meal["meal"], meal["description"],
        *(float(meal.get(key) or 0) for key in ("calories", "protein_g", "carbs_g", "fat_g")),
    )
    if any(not math.isfinite(value) or value < 0 for value in values[3:]):
        raise ValueError("营养数值须为非负有限数")
    request_id = meal.get("request_id")
    if request_id is not None and (not isinstance(request_id, str)
                                  or not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", request_id)):
        raise ValueError("记餐请求标识无效")
    fingerprint = hashlib.sha256(json.dumps(values, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    with connect() as conn:
        if request_id:
            # Serialize lookup + meal insert + ledger insert in one transaction.
            conn.execute("BEGIN IMMEDIATE")
            previous = conn.execute("SELECT * FROM meal_submission WHERE request_id = ?", (request_id,)).fetchone()
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise Conflict("这次记餐的内容已变化，请返回饮食页核对")
                row = conn.execute("SELECT * FROM meal_log WHERE id = ?", (previous["meal_id"],)).fetchone()
                if row is None:
                    raise Conflict("这条饮食记录已删除，请返回饮食页核对")
                return dict(row)
        cur = conn.execute(
            "INSERT INTO meal_log (date, meal, description, calories, protein_g, carbs_g, fat_g) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", values,
        )
        if request_id:
            conn.execute("INSERT INTO meal_submission (request_id, fingerprint, meal_id) VALUES (?, ?, ?)",
                         (request_id, fingerprint, cur.lastrowid))
        row = conn.execute("SELECT * FROM meal_log WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def meals_between(start: str, end: str) -> list[dict]:
    with connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM meal_log WHERE date BETWEEN ? AND ? ORDER BY date, id", (start, end)
            )
        ]


MEAL_FIELDS = ("date", "meal", "description", "calories", "protein_g", "carbs_g", "fat_g")


def update_meal(meal_id: int, fields: dict) -> dict:
    """修改一条已有的饮食记录（可以改日期），只改传入的字段。"""
    fields = {k: v for k, v in fields.items() if k in MEAL_FIELDS and v is not None}
    if "date" in fields:
        fields["date"] = date.fromisoformat(fields["date"]).isoformat()
    for k in ("calories", "protein_g", "carbs_g", "fat_g"):
        if k in fields:
            fields[k] = float(fields[k])
    with connect() as conn:
        if fields:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(f"UPDATE meal_log SET {sets} WHERE id = ?", (*fields.values(), meal_id))
        row = conn.execute("SELECT * FROM meal_log WHERE id = ?", (meal_id,)).fetchone()
    if row is None:
        raise NotFound(f"饮食记录 {meal_id} 不存在")
    return dict(row)


def delete_meal(meal_id: int) -> None:
    with connect() as conn:
        cur = conn.execute("DELETE FROM meal_log WHERE id = ?", (meal_id,))
    if cur.rowcount == 0:
        raise NotFound(f"饮食记录 {meal_id} 不存在")


def meal_totals(meals: list[dict]) -> dict[str, float]:
    keys = ("calories", "protein_g", "carbs_g", "fat_g")
    return {k: round(sum(m[k] for m in meals), 1) for k in keys}


# ---------- 聊天记录 ----------

# 日常对话（"coach"）按业务日期分开：每天从头开始，以前的记录保留但不再显示、不再发给 AI；
# 训练中的对话（"session-<id>"）跟着那次训练，跨过午夜也是同一段

def is_daily_thread(thread: str) -> bool:
    return not thread.startswith("session-")


def chat_history(thread: str, limit: int = 40, day: str | None = None) -> list[dict]:
    with connect() as conn:
        if is_daily_thread(thread):
            rows = conn.execute(
                "SELECT id, role, content, created_at, day FROM chat_message WHERE thread = ? AND day = ? "
                "ORDER BY id DESC LIMIT ?",
                (thread, day or today(), limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, role, content, created_at, day FROM chat_message WHERE thread = ? "
                "ORDER BY id DESC LIMIT ?",
                (thread, limit),
            ).fetchall()
    return [dict(r) for r in reversed(rows)]


def add_chat_message(thread: str, role: str, content: str, day: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO chat_message (thread, role, content, created_at, day) VALUES (?, ?, ?, ?, ?)",
            (thread, role, content, clock.stamp(), day or today()),
        )


def add_chat_exchange(thread: str, message: str, reply: str, day: str) -> None:
    """一次成功的问答原子落库，失败时整对回滚。"""
    stamp = clock.stamp()
    with connect() as conn:
        conn.executemany(
            "INSERT INTO chat_message (thread, role, content, created_at, day) VALUES (?, ?, ?, ?, ?)",
            [(thread, "user", message, stamp, day), (thread, "assistant", reply, stamp, day)],
        )


def clear_chat(thread: str) -> None:
    """日常对话只清今天的，以前的记录保留"""
    with connect() as conn:
        if is_daily_thread(thread):
            conn.execute("DELETE FROM chat_message WHERE thread = ? AND day = ?", (thread, today()))
        else:
            conn.execute("DELETE FROM chat_message WHERE thread = ?", (thread,))


# ---------- 回读（AI 改完数据后由服务端核对） ----------

def get_meal(meal_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM meal_log WHERE id = ?", (meal_id,)).fetchone()
    return dict(row) if row else None


def get_exercise(exercise_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM session_exercise WHERE id = ?", (exercise_id,)).fetchone()
    return dict(row) if row else None


def count_sets(exercise_id: int) -> int:
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM set_log WHERE exercise_id = ?", (exercise_id,)).fetchone()["n"]


def exercise_sets(exercise_id: int) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, weight, reps, rpe FROM set_log WHERE exercise_id = ? ORDER BY id", (exercise_id,))]


def diet_plan_row() -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT id, data FROM diet_plan WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def sessions_on(day: str) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, status, date, day_index, program_id, title FROM session WHERE date = ? ORDER BY id", (day,))]


def get_strength(exercise: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM strength WHERE exercise = ?", (exercise.strip(),)).fetchone()
    return dict(row) if row else None


def recent_days(days: int = 7) -> list[dict]:
    since = (clock.today() - timedelta(days=days)).isoformat()
    with connect() as conn:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM session WHERE date >= ? AND status != 'cancelled' ORDER BY date, id", (since,))]
    return [get_session(i) for i in ids]


def summarize_session(session: dict) -> str:
    """把一次训练压缩成一行文字，放进 AI 上下文。"""
    parts = []
    for ex in session["exercises"]:
        done = ", ".join(f"{s['weight']:g}x{s['reps']}" for s in ex["sets"]) or "未做"
        parts.append(f"{ex['name']}[{done}]")
    return f"{session['date']} {session['title']}({session['status']}): " + "; ".join(parts)


def json_default(obj: Any) -> str:
    return str(obj)
