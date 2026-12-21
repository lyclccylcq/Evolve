"""个人主页。签到与训练记录相互独立，所有读写使用当前请求的账号与时区。"""
import re
from datetime import timedelta

from . import clock, db, users

AVATARS = ("tabby", "panda", "rabbit", "shiba", "wolf", "frog", "red_panda", "black_cat", "bear")
# 稳定标识用于佩戴，显示名和累计天数由服务端统一提供。
TITLES = (
    ("rookie", "初来乍到", 0),
    ("first", "迈出第一步", 1),
    ("spark", "三日火花", 3),
    ("regular", "七日常客", 7),
    ("orbit", "月度领跑者", 30),
    ("century", "百日传奇", 100),
)


def _nickname() -> str:
    path = db.current_path()
    if path == db.DB_PATH:
        return "主用户"
    for key, info in users.load().items():
        if users.db_path(key) == path:
            label = re.sub(r"[\x00-\x1f\x7f]", "", str(info.get("label") or "")).strip()[:20]
            if label:
                return label
            break
    return "训练者"


def _summary(conn) -> dict:
    today = clock.today()
    monday = today - timedelta(days=today.weekday())
    # 换时区后已签到的日期仍计入累计，但不会提前计入当地的连续天数。
    days = {row[0] for row in conn.execute("SELECT day FROM daily_check_in")}
    week = [(monday + timedelta(days=i)).isoformat() in days for i in range(7)]
    cursor = today if week[today.weekday()] else today - timedelta(days=1)
    streak = 0
    while cursor.isoformat() in days:
        streak += 1
        cursor -= timedelta(days=1)

    settings = dict(conn.execute(
        "SELECT key, value FROM app_setting WHERE key IN ('personal_avatar', 'personal_title')"
    ))
    avatar = settings.get("personal_avatar")
    title = settings.get("personal_title")
    if not any(key == title and len(days) >= threshold for key, _, threshold in TITLES):
        title = TITLES[0][0]
    return {
        "name": _nickname(), "avatar_id": avatar if avatar in AVATARS else AVATARS[0],
        "title_id": title, "titles": [{"id": key, "name": label, "days": n} for key, label, n in TITLES],
        "today": today.isoformat(), "today_index": today.weekday(), "week": week,
        "total_days": len(days), "streak": streak,
    }


def home() -> dict:
    with db.read_snapshot() as conn:
        return _summary(conn)


def check_in() -> dict:
    with db.connect() as conn:
        db.write_lock(conn)
        conn.execute("INSERT INTO daily_check_in(day) VALUES (?) ON CONFLICT(day) DO NOTHING",
                     (clock.today().isoformat(),))
        return _summary(conn)


def equip(avatar_id: str | None, title_id: str | None) -> dict:
    if (avatar_id is None) == (title_id is None):
        raise ValueError("请选择一个头像或一个称号")
    with db.connect() as conn:
        db.write_lock(conn)
        if avatar_id is not None:
            if avatar_id not in AVATARS:
                raise ValueError("只能选择内置像素头像")
            key, value = "personal_avatar", avatar_id
        else:
            total = conn.execute("SELECT COUNT(*) FROM daily_check_in").fetchone()[0]
            if not any(item == title_id and total >= days for item, _, days in TITLES):
                raise ValueError("该称号尚未解锁")
            key, value = "personal_title", title_id
        conn.execute("INSERT INTO app_setting(key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
        return _summary(conn)
