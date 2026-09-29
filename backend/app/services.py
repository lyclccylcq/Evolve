"""业务逻辑。HTTP 接口和 AI 工具调用共用这一层，保证两边行为一致。"""
import json
from datetime import date, datetime
from typing import Any

from .db import connect


class NotFound(Exception):
    pass


def today() -> str:
    return date.today().isoformat()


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
        row = conn.execute(
            "SELECT * FROM program WHERE active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not row:
        return None
    program = dict(row)
    program["days"] = json.loads(program["days"])
    return program


def set_program(name: str, description: str, days: list[dict]) -> dict:
    if not days:
        raise ValueError("训练规划至少需要一天")
    with connect() as conn:
        conn.execute("UPDATE program SET active = 0")
        conn.execute(
            "INSERT INTO program (name, description, days) VALUES (?, ?, ?)",
            (name, description, json.dumps(days, ensure_ascii=False)),
        )
    return get_active_program()


def update_program_day(day_index: int, day: dict) -> dict:
    program = get_active_program()
    if not program:
        raise NotFound("还没有训练规划")
    if not 0 <= day_index < len(program["days"]):
        raise ValueError(f"day_index 超出范围 (0..{len(program['days']) - 1})")
    program["days"][day_index] = day
    with connect() as conn:
        conn.execute(
            "UPDATE program SET days = ? WHERE id = ?",
            (json.dumps(program["days"], ensure_ascii=False), program["id"]),
        )
    return program


def next_day_index(program: dict) -> int:
    """规划按顺序循环：上一次完成（或进行中）的训练日的下一天。"""
    with connect() as conn:
        row = conn.execute(
            "SELECT day_index FROM session WHERE program_id = ? AND day_index IS NOT NULL "
            "ORDER BY id DESC LIMIT 1",
            (program["id"],),
        ).fetchone()
    if not row:
        return 0
    return (row["day_index"] + 1) % len(program["days"])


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
    return session


def session_minutes(session: dict) -> int:
    """按每组的记录时间估算训练时长；时间戳不可靠（例如一次性补录）时按每组 2.5 分钟估算。"""
    times = sorted(s["created_at"] for ex in session["exercises"] for s in ex["sets"])
    if not times:
        return 0
    span = (datetime.fromisoformat(times[-1]) - datetime.fromisoformat(times[0])).total_seconds() / 60
    return round(max(span + 3, len(times) * 2.5))


def get_today_session() -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM session WHERE date = ? ORDER BY id DESC LIMIT 1", (today(),)
        ).fetchone()
    return get_session(row["id"]) if row else None


def create_session(
    title: str,
    exercises: list[dict],
    program_id: int | None = None,
    day_index: int | None = None,
    notes: str = "",
) -> dict:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO session (date, title, program_id, day_index, notes) VALUES (?, ?, ?, ?, ?)",
            (today(), title, program_id, day_index, notes),
        )
        session_id = cur.lastrowid
        for i, ex in enumerate(exercises):
            _insert_exercise(conn, session_id, i, ex)
    return get_session(session_id)


def _insert_exercise(conn, session_id: int, position: int, ex: dict) -> int:
    cur = conn.execute(
        "INSERT INTO session_exercise "
        "(session_id, position, name, target_sets, target_reps, target_weight, rest_sec, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            session_id,
            position,
            ex["name"],
            int(ex.get("sets") or 3),
            str(ex.get("reps") or ""),
            float(ex.get("weight") or 0),
            int(ex.get("rest_sec") or 90),
            ex.get("notes") or "",
        ),
    )
    return cur.lastrowid


def add_exercise(session_id: int, ex: dict, position: int | None = None) -> dict:
    get_session(session_id)  # 校验存在
    with connect() as conn:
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
    return get_session(session_id)


_EXERCISE_FIELDS = {
    "name": "name",
    "sets": "target_sets",
    "reps": "target_reps",
    "weight": "target_weight",
    "rest_sec": "rest_sec",
    "notes": "notes",
}


def update_exercise(exercise_id: int, fields: dict) -> dict:
    updates = {_EXERCISE_FIELDS[k]: v for k, v in fields.items() if k in _EXERCISE_FIELDS and v is not None}
    with connect() as conn:
        row = conn.execute(
            "SELECT session_id FROM session_exercise WHERE id = ?", (exercise_id,)
        ).fetchone()
        if not row:
            raise NotFound(f"动作 {exercise_id} 不存在")
        if updates:
            assignments = ", ".join(f"{col} = ?" for col in updates)
            conn.execute(
                f"UPDATE session_exercise SET {assignments} WHERE id = ?",
                (*updates.values(), exercise_id),
            )
    return get_session(row["session_id"])


def remove_exercise(exercise_id: int) -> dict:
    with connect() as conn:
        row = conn.execute(
            "SELECT session_id FROM session_exercise WHERE id = ?", (exercise_id,)
        ).fetchone()
        if not row:
            raise NotFound(f"动作 {exercise_id} 不存在")
        conn.execute("DELETE FROM session_exercise WHERE id = ?", (exercise_id,))
    return get_session(row["session_id"])


def log_set(exercise_id: int, weight: float, reps: int, rpe: float | None = None) -> dict:
    with connect() as conn:
        row = conn.execute(
            "SELECT session_id FROM session_exercise WHERE id = ?", (exercise_id,)
        ).fetchone()
        if not row:
            raise NotFound(f"动作 {exercise_id} 不存在")
        conn.execute(
            "INSERT INTO set_log (exercise_id, weight, reps, rpe) VALUES (?, ?, ?, ?)",
            (exercise_id, weight, reps, rpe),
        )
    return get_session(row["session_id"])


def delete_set(set_id: int) -> dict:
    with connect() as conn:
        row = conn.execute(
            "SELECT e.session_id FROM set_log s JOIN session_exercise e ON e.id = s.exercise_id "
            "WHERE s.id = ?",
            (set_id,),
        ).fetchone()
        if not row:
            raise NotFound(f"组 {set_id} 不存在")
        conn.execute("DELETE FROM set_log WHERE id = ?", (set_id,))
    return get_session(row["session_id"])


def finish_session(session_id: int, notes: str | None = None) -> dict:
    get_session(session_id)
    with connect() as conn:
        conn.execute(
            "UPDATE session SET status = 'done', finished_at = datetime('now', 'localtime'), "
            "notes = COALESCE(?, notes) WHERE id = ?",
            (notes, session_id),
        )
    return get_session(session_id)


def set_session_calories(session_id: int, calories: float) -> None:
    with connect() as conn:
        conn.execute("UPDATE session SET calories = ? WHERE id = ?", (round(calories), session_id))


def delete_session(session_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM session WHERE id = ?", (session_id,))
        conn.execute("DELETE FROM chat_message WHERE thread = ?", (f"session-{session_id}",))


def list_sessions(limit: int = 30) -> list[dict]:
    with connect() as conn:
        ids = [
            r["id"]
            for r in conn.execute("SELECT id FROM session ORDER BY date DESC, id DESC LIMIT ?", (limit,))
        ]
    return [get_session(i) for i in ids]


def sessions_between(start: str, end: str) -> list[dict]:
    with connect() as conn:
        ids = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM session WHERE date BETWEEN ? AND ? ORDER BY date DESC, id DESC",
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
    if row and (row["weight"], row["reps"]) != (weight, reps):
        prev = (row["weight"], row["reps"])
    elif row:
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


def sync_strength_from_session(session: dict) -> None:
    """完成一次训练后，把每个动作的最佳组写成当前工作重量"""
    with connect() as conn:
        for ex in session["exercises"]:
            best = top_set(ex["sets"])
            if best:
                _upsert_strength(conn, ex["name"], best[0], best[1], "session", session["date"])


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
                best = top_set(ex["sets"])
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


def set_equipment(ids: list[str]) -> list[str]:
    from .equipment import BY_ID
    unknown = [i for i in ids if i not in BY_ID]
    if unknown:
        raise ValueError(f"未知的器材 {unknown}")
    with connect() as conn:
        conn.execute("DELETE FROM equipment_owned")
        conn.executemany("INSERT OR IGNORE INTO equipment_owned (id) VALUES (?)", [(i,) for i in ids])
    return get_equipment_ids()


def update_equipment(add: list[str], remove: list[str]) -> list[str]:
    current = set(get_equipment_ids())
    return set_equipment(sorted((current | set(add)) - set(remove)))


# ---------- 删除数据 ----------

RESET_SCOPES = {
    "sessions": ["DELETE FROM session", "DELETE FROM chat_message WHERE thread LIKE 'session-%'"],
    "meals": ["DELETE FROM meal_log"],
    "chat": ["DELETE FROM chat_message"],
    "plans": ["DELETE FROM program", "DELETE FROM diet_plan"],
    "strength": ["DELETE FROM strength"],
    "profile": ["DELETE FROM profile", "DELETE FROM body_weight", "DELETE FROM equipment_owned"],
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
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO meal_log (date, meal, description, calories, protein_g, carbs_g, fat_g) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                meal.get("date") or today(),
                meal["meal"],
                meal["description"],
                float(meal.get("calories") or 0),
                float(meal.get("protein_g") or 0),
                float(meal.get("carbs_g") or 0),
                float(meal.get("fat_g") or 0),
            ),
        )
        row = conn.execute("SELECT * FROM meal_log WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def delete_meal(meal_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM meal_log WHERE id = ?", (meal_id,))


def meal_totals(meals: list[dict]) -> dict[str, float]:
    keys = ("calories", "protein_g", "carbs_g", "fat_g")
    return {k: round(sum(m[k] for m in meals), 1) for k in keys}


# ---------- 聊天记录 ----------

def chat_history(thread: str, limit: int = 40) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, role, content, created_at FROM chat_message WHERE thread = ? "
            "ORDER BY id DESC LIMIT ?",
            (thread, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def add_chat_message(thread: str, role: str, content: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO chat_message (thread, role, content) VALUES (?, ?, ?)",
            (thread, role, content),
        )


def clear_chat(thread: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM chat_message WHERE thread = ?", (thread,))


def summarize_session(session: dict) -> str:
    """把一次训练压缩成一行文字，放进 AI 上下文。"""
    parts = []
    for ex in session["exercises"]:
        done = ", ".join(f"{s['weight']:g}x{s['reps']}" for s in ex["sets"]) or "未做"
        parts.append(f"{ex['name']}[{done}]")
    return f"{session['date']} {session['title']}({session['status']}): " + "; ".join(parts)


def json_default(obj: Any) -> str:
    return str(obj)
