"""饮食计划与饮食记录。手动记餐、照片确认和教练工具共用同一写入事务。"""
import hashlib
import json
import math
import re
from datetime import date

from . import clock
from .db import Conflict, NotFound, connect, read_snapshot, write_lock

# 此顺序也用于已有记餐请求的内容摘要，变更次序会破坏旧版重试。
MACROS = ("calories", "protein_g", "carbs_g", "fat_g")
MEAL_FIELDS = ("date", "meal", "description", *MACROS)


def _plan(conn):
    row = conn.execute("SELECT data FROM diet_plan WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    return json.loads(row["data"]) if row else None


def get_diet_plan() -> dict | None:
    with connect() as conn:
        return _plan(conn)


def set_diet_plan(plan: dict) -> dict:
    with connect() as conn:
        conn.execute("UPDATE diet_plan SET active = 0")
        conn.execute(
            "INSERT INTO diet_plan (data) VALUES (?)", (json.dumps(plan, ensure_ascii=False),)
        )
    return plan


def _meals(conn, day):
    return [dict(r) for r in conn.execute("SELECT * FROM meal_log WHERE date = ? ORDER BY id", (day,))]


def list_meals(day: str) -> list[dict]:
    with connect() as conn:
        return _meals(conn, day)


def day_view(day: str) -> dict:
    """同一快照返回饮食计划、当天的记录和合计。"""
    with read_snapshot() as conn:
        meals = _meals(conn, day)
        return {"date": day, "plan": _plan(conn), "meals": meals, "totals": meal_totals(meals)}


def add_meal(meal: dict) -> dict:
    values = (
        date.fromisoformat(meal["date"]).isoformat() if meal.get("date") else clock.today().isoformat(),
        meal["meal"], meal["description"],
        *(float(meal.get(key) or 0) for key in MACROS),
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
            write_lock(conn)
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


def update_meal(meal_id: int, fields: dict) -> dict:
    """修改一条已有的饮食记录（可以改日期），只改传入的字段。"""
    fields = {k: v for k, v in fields.items() if k in MEAL_FIELDS and v is not None}
    if "date" in fields:
        fields["date"] = date.fromisoformat(fields["date"]).isoformat()
    for k in MACROS:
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
    return {k: round(sum(m[k] for m in meals), 1) for k in MACROS}


def get_meal(meal_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM meal_log WHERE id = ?", (meal_id,)).fetchone()
    return dict(row) if row else None


def diet_plan_row() -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT id, data FROM diet_plan WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None
