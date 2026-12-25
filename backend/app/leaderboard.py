"""训练容量榜单：周／月包含未训练账号，日榜按实际记录上榜。跨用户汇总只读。"""
import hashlib
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from time import monotonic

from . import clock, db, personal, stats, users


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


def _entry(path: Path, name: str, previous_start: str, start: str, end: str) -> dict:
    result = {"name": name, "title": personal.TITLES[0][1], "title_id": personal.TITLES[0][0],
              "avatar_id": personal.AVATARS[0], "volume": 0.0, "sets": 0, "sessions": 0}
    if not path.is_file():
        return result  # 还没用过的账号不创建数据库
    try:
        # as_uri 正确转义文件名；mode=ro 确保不建表、不迁移、不改 peers 的数据。
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=3)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "app_setting" in tables:
                result["name"] = personal.saved_name(conn) or name
                result["avatar_id"] = personal.public_avatar(conn)
            if not {"session", "session_exercise", "set_log"} <= tables:
                return result  # 尚未建立训练表的旧账号
            has_kind = any(r["name"] == "kind" for r in conn.execute("PRAGMA table_info(session_exercise)"))
            result["title_id"], result["title"] = personal.public_title(conn, tables, has_kind)
            # 同一快照、同一统计口径，前一期只在内存中计算本人名次。
            for row in conn.execute(
                "SELECT s.date < ? AS prior, COUNT(*) AS sets, COUNT(DISTINCT s.id) AS sessions, "
                "COALESCE(SUM(l.weight * l.reps), 0) AS volume "
                "FROM set_log l JOIN session_exercise e ON e.id = l.exercise_id "
                "JOIN session s ON s.id = e.session_id "
                "WHERE s.date BETWEEN ? AND ? AND s.status != 'cancelled'"
                + (" AND e.kind != 'stretch'" if has_kind else "") + " GROUP BY prior",
                (start, previous_start, end),
            ):
                volume = round(row["volume"], 2)
                if row["prior"]:
                    result["_previous"] = volume
                else:
                    result.update(volume=volume, sets=row["sets"], sessions=row["sessions"])
            return result
    except sqlite3.Error:
        raise Unavailable("榜单暂时不可用，请稍后重试") from None


@lru_cache(maxsize=512)
def _cached_entry(path, name, previous_start, start, end, version, window):
    # Cache only the public aggregate. Viewer flags and ranks are always rebuilt.
    return _entry(path, name, previous_start, start, end)


def _snapshot(path, name, previous_start, start, end):
    try:
        info = path.stat()
    except FileNotFoundError:
        return _entry(path, name, previous_start, start, end)
    except OSError:
        raise Unavailable("榜单暂时不可用，请稍后重试") from None
    # A WAL commit need not update the main file. Also bypass a live rollback
    # journal, and never retain a failed read. Changes to other users stay cheap.
    if Path(str(path) + "-wal").exists() or Path(str(path) + "-journal").exists():
        return _entry(path, name, previous_start, start, end)
    version = info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    return _cached_entry(path, name, previous_start, start, end, version, int(monotonic() // 5)).copy()


def summarize(period: str = "week", offset: int = 0) -> dict:
    if period not in ("day", "week", "month"):
        raise ValueError("榜单只支持日、周、月")
    if not -3650 <= offset <= 0:
        raise ValueError("榜单时间范围无效")
    today = clock.today()
    r = stats.period_range(period, offset, today)
    start, end = r["start"].isoformat(), min(r["end"], today).isoformat()
    current = Path(db.current_path()).resolve()
    previous_start = stats.period_range(period, offset - 1, today)["start"]
    rows = []
    previous_volumes = []
    mine = None
    for path, name in _accounts():
        entry = _snapshot(path, name, previous_start.isoformat(), start, end)
        prior = entry.pop("_previous", None)
        if prior is not None:
            previous_volumes.append(prior)
            if path == current and entry["sets"]:
                mine = prior
        if period == "day" and not entry["sets"]:
            continue
        rows.append({**entry, "is_me": path == current, "_key": str(path)})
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
        "previous_rank": None if mine is None else 1 + sum(v > mine for v in previous_volumes),
        "entries": rows,
    }
