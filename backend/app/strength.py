"""力量记录。手动录入、完成训练和旧数据回填共用相同的日期与上次表现规则。"""
from itertools import groupby

from . import clock, db, workout


def upsert(conn, exercise: str, weight: float, reps: int, source: str, day: str,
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


def backfill_strength() -> None:
    """每个账号启动时只补缺失项目。已存在的记录（包括手动值）原样保留。"""
    marks = ",".join("?" for _ in workout.TIMED_KINDS)
    with db.connect() as conn:
        db.write_lock(conn)
        # 先取完整的缺失集合再回放，避免刚插入的结果让同名动作后续的训练被过滤。
        rows = conn.execute(
            "SELECT e.id, e.name, s.date, l.weight, l.reps FROM session_exercise e "
            "JOIN session s ON s.id=e.session_id JOIN set_log l ON l.exercise_id=e.id "
            "LEFT JOIN strength k ON k.exercise=e.name "
            f"WHERE s.status='done' AND k.exercise IS NULL AND e.kind NOT IN ({marks}) "
            "ORDER BY s.date, s.id, e.position, e.id, l.id", workout.TIMED_KINDS,
        ).fetchall()
        for _, group in groupby(rows, key=lambda row: row["id"]):
            sets = list(group)
            first = sets[0]
            weight, reps = workout.top_set(sets)
            upsert(conn, first["name"], weight, reps, "session", first["date"])


def list_strength() -> list[dict]:
    with db.read_snapshot() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM strength ORDER BY date DESC, exercise")]
        best: dict[str, float] = {}
        for r in conn.execute(
            "SELECT e.name, l.weight, l.reps FROM set_log l JOIN session_exercise e ON e.id = l.exercise_id"
        ):
            best[r["name"]] = max(best.get(r["name"], 0), workout.estimate_1rm(r["weight"], r["reps"]))
    for r in rows:
        current = workout.estimate_1rm(r["weight"], r["reps"])
        r["estimated_1rm"] = round(current, 1)
        r["best_1rm"] = round(max(current, best.get(r["exercise"], 0)), 1)
    return rows


def set_strength(exercise: str, weight: float, reps: int, note: str = "") -> None:
    with db.connect() as conn:
        upsert(conn, exercise.strip(), weight, reps, "manual", clock.today().isoformat(), note or "")


def delete_strength(exercise: str) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM strength WHERE exercise = ?", (exercise,))


def get_strength(exercise: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM strength WHERE exercise = ?", (exercise.strip(),)).fetchone()
    return dict(row) if row else None
