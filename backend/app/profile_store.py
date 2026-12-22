"""账号内的资料、体重、器材和设置。复合更新由调用方持有写事务。"""
import json

from . import achievements, clock, equipment, goals
from .db import connect, read_snapshot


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

def get_profile(conn=None) -> dict:
    if conn is None:
        with connect() as opened:
            return get_profile(opened)
    row = conn.execute("SELECT data FROM profile WHERE id = 1").fetchone()
    return json.loads(row["data"]) if row else {}


def apply_patch(conn, patch: dict) -> dict:
    profile = get_profile(conn)
    patch = goals.prepare(profile, patch)
    for key, value in patch.items():
        if value is None or value == "":
            profile.pop(key, None)
        else:
            profile[key] = value
    conn.execute(
        "INSERT INTO profile (id, data) VALUES (1, ?) "
        "ON CONFLICT(id) DO UPDATE SET data = excluded.data",
        (json.dumps(profile, ensure_ascii=False),),
    )
    weight = goals.measurements(patch)[2]
    if "weight_kg" in patch and patch["weight_kg"] not in (None, "") and not weight:
        raise ValueError("请填写有效的体重（kg）")
    if weight:
        conn.execute(
            "INSERT INTO body_weight (date, weight) VALUES (?, ?) "
            "ON CONFLICT(date) DO UPDATE SET weight = excluded.weight",
            (clock.today().isoformat(), weight),
        )
    if set(patch) & {"weight_kg", "age", "height_cm"}:
        achievements.release_ineligible_bmi(conn, profile)
    return profile


def parse_weight_kg(value) -> float | None:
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


def get_equipment_ids(conn=None) -> list[str]:
    if conn is None:
        with connect() as opened:
            return get_equipment_ids(opened)
    return [r["id"] for r in conn.execute("SELECT id FROM equipment_owned")]


def current_equipment(conn=None, profile=None) -> list[str] | None:
    if conn is None:
        with read_snapshot() as opened:
            return current_equipment(opened)
    if profile is None:
        profile = get_profile(conn)
    configured = conn.execute("SELECT 1 FROM app_setting WHERE key='equipment_configured'").fetchone()
    return equipment.current(get_equipment_ids(conn), profile.get("equipment", ""), bool(configured))


def equipment_change(conn=None):
    """Last inventory edit, kept separately from the list of currently usable items."""
    if conn is None:
        with connect() as opened:
            return equipment_change(opened)
    row = conn.execute("SELECT value FROM app_setting WHERE key='equipment_change'").fetchone()
    return json.loads(row["value"]) if row else {}


def replace_equipment(conn, ids: list[str]) -> None:
    unknown = [i for i in ids if i not in equipment.BY_ID]
    if unknown:
        raise ValueError(f"未知的器材 {unknown}")
    before = set(get_equipment_ids(conn))
    after = set(ids)
    if before != after:
        change = {"date": clock.today().isoformat(), "added": sorted(after - before), "removed": sorted(before - after)}
        conn.execute("INSERT INTO app_setting(key,value) VALUES ('equipment_change',?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(change),))
    conn.execute("DELETE FROM equipment_owned")
    conn.execute("INSERT OR IGNORE INTO app_setting(key,value) VALUES ('equipment_configured','1')")
    conn.executemany("INSERT OR IGNORE INTO equipment_owned (id) VALUES (?)", [(i,) for i in ids])
