"""按请求和数据库事务组装训练记录。所有入口都使用当前账号的连接。

API 需要完整记录，复评只取快照白名单，进阶判定需要组 ID。三者共享同一次
有序读取，按调用方投影。不能在进程里跨请求缓存训练数据。
"""
from datetime import timedelta, timezone

from . import clock, db, workout

# 低于旧 SQLite 常见的 999 个绑定参数限制，按训练 ID 分批，与每次的动作数无关。
_BATCH_SIZE = 400
RECENT_FINISH_HOURS = 16
_SESSION = """
    SELECT s.*, COALESCE(r.status, 'none') AS report_status
    FROM session s LEFT JOIN session_report r ON r.session_id = s.id
"""


def _batches(ids):
    for start in range(0, len(ids), _BATCH_SIZE):
        batch = ids[start:start + _BATCH_SIZE]
        yield batch, ",".join("?" for _ in batch)


def exercise_rows(conn, session_ids) -> dict[int, list[tuple[dict, list[dict]]]]:
    """在调用方的读快照或写事务内，按训练分组。空动作、空组和同名动作均保留。"""
    result = {sid: [] for sid in session_ids}
    for batch, marks in _batches(list(result)):
        by_exercise = {}
        for ex in conn.execute(
            f"SELECT * FROM session_exercise WHERE session_id IN ({marks}) ORDER BY session_id, position, id", batch
        ):
            sets = []
            by_exercise[ex["id"]] = sets
            result[ex["session_id"]].append((dict(ex), sets))
        if not by_exercise:
            continue
        for record in conn.execute(
            "SELECT l.exercise_id, l.id, l.weight, l.reps, l.rpe, l.created_at "
            "FROM set_log l JOIN session_exercise e ON e.id = l.exercise_id "
            f"WHERE e.session_id IN ({marks}) ORDER BY l.id", batch
        ):
            item = dict(record)
            exercise_id = item.pop("exercise_id")
            by_exercise[exercise_id].append(item)
    return result


def _sessions(conn, clause, params=()):
    rows = conn.execute(_SESSION + clause, params).fetchall()
    related = exercise_rows(conn, (r["id"] for r in rows))
    result = []
    for row in rows:
        session = dict(row)
        # 会话也直接序列化到教练上下文中，保持 1.28 的键顺序。
        report_status = session.pop("report_status")
        exercises = []
        for ex, sets in related[row["id"]]:
            ex["sets"] = sets
            exercises.append(ex)
        session["exercises"] = exercises
        session["minutes"] = workout.session_minutes(session)
        # 1.27 会按此字段额外询问时长。只有旧训练还需要单独填写。
        session["planned_stretch_minutes"] = 5 if exercises and not any(
            workout.is_stretch(ex) for ex in exercises) else 0
        session["report_status"] = report_status
        result.append(session)
    return result


def _one(conn, session_id):
    rows = _sessions(conn, "WHERE s.id = ?", (session_id,))
    if not rows:
        raise db.NotFound(f"训练 {session_id} 不存在")
    return rows[0]


def get_session(session_id: int) -> dict:
    with db.read_snapshot() as conn:
        return _one(conn, session_id)


def list_sessions(limit: int = 30) -> list[dict]:
    with db.read_snapshot() as conn:
        return _sessions(conn, "WHERE s.status != 'cancelled' ORDER BY s.date DESC, s.id DESC LIMIT ?", (limit,))


def sessions_between(start: str, end: str) -> list[dict]:
    with db.read_snapshot() as conn:
        return _sessions(conn, "WHERE s.date BETWEEN ? AND ? AND s.status != 'cancelled' "
                               "ORDER BY s.date DESC, s.id DESC", (start, end))


def recent_days(days: int = 7) -> list[dict]:
    """教练上下文使用时间正序，历史列表和统计接口使用倒序。"""
    since = (clock.today() - timedelta(days=days)).isoformat()
    with db.read_snapshot() as conn:
        return _sessions(conn, "WHERE s.date >= ? AND s.status != 'cancelled' ORDER BY s.date, s.id", (since,))


def _active(conn):
    rows = _sessions(conn, "WHERE s.status = 'active' ORDER BY s.id DESC LIMIT 1")
    return rows[0] if rows else None


def get_active_session() -> dict | None:
    """跨过午夜仍然是同一次进行中的训练。"""
    with db.read_snapshot() as conn:
        return _active(conn)


def get_current_session() -> dict | None:
    """进行中训练优先。完成时间兼容新旧格式，按绝对时间判断跨时区和夏令时。"""
    with db.read_snapshot() as conn:
        active = _active(conn)
        if active:
            return active
        since = clock.now().astimezone(timezone.utc) - timedelta(hours=RECENT_FINISH_HOURS)
        rows = conn.execute(
            "SELECT id, finished_at FROM session WHERE status = 'done' AND finished_at IS NOT NULL "
            "ORDER BY id DESC LIMIT 50"
        )
        recent = [(t, r["id"]) for r in rows if (t := clock.parse_instant(r["finished_at"])) and t >= since]
        return _one(conn, max(recent)[1]) if recent else None


def exercise_history(name: str, limit: int = 5) -> list[dict]:
    """先对动作限量，再取该动作的全部组。多组或没记组都占一个动作名额。"""
    with db.read_snapshot() as conn:
        rows = conn.execute(
            "SELECT e.id, s.date, e.target_sets, e.target_reps, e.target_weight "
            "FROM session_exercise e JOIN session s ON s.id = e.session_id "
            "WHERE e.name = ? ORDER BY s.date DESC, s.id DESC LIMIT ?",
            (name, limit),
        )
        history = {row["id"]: {
            "date": row["date"],
            "target": f"{row['target_sets']}x{row['target_reps']} @ {row['target_weight']}kg",
            "done": [],
        } for row in rows}
        for batch, marks in _batches(list(history)):
            for record in conn.execute(
                f"SELECT exercise_id, weight, reps, rpe FROM set_log WHERE exercise_id IN ({marks}) ORDER BY id", batch
            ):
                item = dict(record)
                exercise_id = item.pop("exercise_id")
                history[exercise_id]["done"].append(item)
        return list(history.values())
