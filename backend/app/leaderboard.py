"""训练容量榜单：周／月包含未训练账号，日榜按实际记录上榜。跨用户汇总只读。"""
import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from . import clock, db, stats, users


class Unavailable(Exception):
    """已有数据库无法读取时拒绝不完整排名。"""


def _accounts() -> list[tuple[Path, str]]:
    registered = users.load()
    accounts = []
    if users.OWNER_TOKEN or not registered:
        accounts.append((Path(db.DB_PATH).resolve(), "主用户"))
    for name, info in sorted(registered.items()):
        # 注册表是唯一来源；不枚举 users 目录，已删除账号留下的数据库不会上榜。
        if not users._NAME.fullmatch(name):
            continue
        label = re.sub(r"[\x00-\x1f\x7f]", "", str(info.get("label") or "")).strip()[:20]
        label = label or "训练者 " + hashlib.sha256(name.encode()).hexdigest()[:6]
        accounts.append((Path(users.db_path(name)).resolve(), label))
    return accounts


def _totals(path: Path, start: str, end: str) -> dict | None:
    if not path.is_file():
        return None  # 还没用过的账号不创建数据库
    try:
        # as_uri 正确转义文件名；mode=ro 确保不建表、不迁移、不改 peers 的数据。
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as conn:
            conn.row_factory = sqlite3.Row
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if not {"session", "session_exercise", "set_log"} <= tables:
                return None  # 尚未建立训练表的旧账号
            has_kind = any(r["name"] == "kind" for r in conn.execute("PRAGMA table_info(session_exercise)"))
            row = conn.execute(
                "SELECT COUNT(*) AS sets, COUNT(DISTINCT s.id) AS sessions, "
                "COALESCE(SUM(l.weight * l.reps), 0) AS volume "
                "FROM set_log l JOIN session_exercise e ON e.id = l.exercise_id "
                "JOIN session s ON s.id = e.session_id "
                "WHERE s.date BETWEEN ? AND ? AND s.status != 'cancelled'"
                + (" AND e.kind != 'stretch'" if has_kind else ""),
                (start, end),
            ).fetchone()
            return dict(row) if row["sets"] else None
    except sqlite3.Error:
        raise Unavailable("榜单暂时不可用，请稍后重试") from None


def summarize(period: str = "week", offset: int = 0) -> dict:
    if period not in ("day", "week", "month"):
        raise ValueError("榜单只支持日、周、月")
    if not -3650 <= offset <= 0:
        raise ValueError("榜单时间范围无效")
    r = stats.period_range(period, offset)
    start, end = r["start"].isoformat(), min(r["end"], clock.today()).isoformat()
    current = Path(db.current_path()).resolve()
    rows = []
    for path, name in _accounts():
        totals = _totals(path, start, end)
        if totals is None:
            if period == "day":
                continue
            # 小范围测试：周／月保留现有账号，没有本期记录时容量、组数和次数均为 0。
            totals = {"volume": 0.0, "sets": 0, "sessions": 0}
        rows.append({"name": name, "volume": round(totals["volume"], 2),
                     "sets": totals["sets"], "sessions": totals["sessions"],
                     "is_me": path == current, "_key": str(path)})
    rows.sort(key=lambda row: (-row["volume"], row["name"].casefold(), row["_key"]))
    previous = None
    rank = 0
    for index, row in enumerate(rows, 1):
        if row["volume"] != previous:
            rank = index
        previous = row["volume"]
        row["rank"] = rank
        del row["_key"]
    return {
        "period": period, "offset": offset, "title": r["title"], "subtitle": r["subtitle"],
        "start": r["start"].isoformat(), "end": r["end"].isoformat(), "timezone": clock.zone().key,
        "participants": len(rows), "my_rank": next((row["rank"] for row in rows if row["is_me"]), None),
        "entries": rows,
    }
