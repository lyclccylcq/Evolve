"""业务逻辑。HTTP 接口和 AI 工具调用共用这一层，保证两边行为一致。"""
import json
from datetime import date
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
    return profile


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
    return session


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
        if notes is not None:
            conn.execute(
                "UPDATE session SET status = 'done', notes = ? WHERE id = ?", (notes, session_id)
            )
        else:
            conn.execute("UPDATE session SET status = 'done' WHERE id = ?", (session_id,))
    return get_session(session_id)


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
