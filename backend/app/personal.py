"""个人主页。签到与训练记录相互独立，所有读写使用当前请求的账号与时区。"""
import math
import re
import unicodedata
from datetime import timedelta

from . import achievements, clock, db, goals, profile_store, review_queue, users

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
AUTO_WEIGHT = "auto_weight"
WEIGHT_TITLES = (
    ("weight_1t", "一吨新秀", 1_000),
    ("weight_5t", "举铁新星", 5_000),
    ("weight_10t", "十吨力士", 10_000),
    ("weight_50t", "钢铁之躯", 50_000),
    ("weight_100t", "百吨战将", 100_000),
    ("weight_500t", "力撼山岳", 500_000),
    ("weight_1000t", "千吨传奇", 1_000_000),
)


def _total_weight_kg(conn) -> float:
    """与排行榜的训练量口径一致，累计当前账号全部训练历史。"""
    total = conn.execute(
        "SELECT COALESCE(SUM(l.weight * l.reps), 0) FROM set_log l "
        "JOIN session_exercise e ON e.id = l.exercise_id "
        "JOIN session s ON s.id = e.session_id "
        "WHERE s.status != 'cancelled' AND e.kind != 'stretch' "
        "AND l.weight > 0 AND l.reps > 0"
    ).fetchone()[0]
    return round(total, 2) if math.isfinite(total) else 0


def _unlocked(days, kg):
    return ([key for key, _, n in TITLES if days >= n],
            [key for key, _, n in WEIGHT_TITLES if kg >= n])


def _default_name() -> str:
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


def saved_name(conn) -> str | None:
    """榜单可用已有只读连接取这一个公开字段，不读取其他设置。"""
    row = conn.execute("SELECT value FROM app_setting WHERE key = 'personal_name'").fetchone()
    return row[0] if row else None


def public_avatar(conn) -> str:
    row = conn.execute("SELECT value FROM app_setting WHERE key='personal_avatar'").fetchone()
    return row[0] if row and row[0] in AVATARS else AVATARS[0]


def public_title(conn, tables, has_kind) -> tuple[str, str]:
    """只返回已佩戴的内置称号编号和名称，不读取他人的身体测量、资料或计划。"""
    initial = TITLES[0][:2]
    if not has_kind or "app_setting" not in tables:
        return initial
    row = conn.execute("SELECT value FROM app_setting WHERE key='personal_title'").fetchone()
    selected = row[0] if row else AUTO_WEIGHT
    if selected in achievements.BMI_TITLES:
        return selected, achievements.BMI_TITLES[selected][0]
    if selected in achievements.REGION_IDS and "exercise_muscle" in tables:
        region, n, name = achievements.REGION_IDS[selected]
        if achievements.region_counts(conn)[region] >= n:
            return selected, name
    for key, name, threshold in TITLES:
        if selected == key and ("daily_check_in" in tables and
                                conn.execute("SELECT COUNT(*) FROM daily_check_in").fetchone()[0] >= threshold):
            return key, name
    kg = _total_weight_kg(conn)
    ready = {key: name for key, name, threshold in WEIGHT_TITLES if kg >= threshold}
    return (selected, ready[selected]) if selected in ready else next(reversed(ready.items()), initial)


def rename(name: str) -> dict:
    name = name.strip()
    if not 1 <= len(name) <= 20:
        raise ValueError("用户名需要 1–20 个字符")
    # 允许 emoji 的连接符，拒绝控制字符、换行、双向覆盖符和纯不可见名称。
    if any(unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp", "Cf"} and c != "\u200d" for c in name):
        raise ValueError("用户名不能包含换行或控制字符")
    if not any(unicodedata.category(c)[0] in "LNPS" for c in name):
        raise ValueError("请填写可见的用户名")
    with db.connect() as conn:
        db.write_lock(conn)
        conn.execute("INSERT INTO app_setting(key, value) VALUES ('personal_name', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (name,))
        return _summary(conn)


def _summary(conn, kg: float | None = None, series=None) -> dict:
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
    if kg is None:
        kg = _total_weight_kg(conn)
    check_in_ids, weight_ids = _unlocked(len(days), kg)
    profile = profile_store.get_profile(conn)
    if series is None:
        series = achievements.series(conn, profile)
    plan = goals.view(conn, profile)
    plan["has_program"] = bool(conn.execute("SELECT 1 FROM program WHERE active=1 LIMIT 1").fetchone())
    plan["review_enabled"] = review_queue.policy(conn)["enabled"]
    selected = settings.get("personal_title", AUTO_WEIGHT)
    # 删改记录可能让手选称号暂时失效。只回退显示，保留用户的选择。
    equipped = selected
    if equipped not in check_in_ids and equipped not in weight_ids:
        equipped = weight_ids[-1] if weight_ids else check_in_ids[0]
    # 1.35 只能解析签到和重量系列，保留其可识别的字段。
    extra = any(t["id"] == selected and t["available"] for group in series for t in group["titles"])
    active = selected if extra else equipped
    return {
        "name": saved_name(conn) or _default_name(), "avatar_id": avatar if avatar in AVATARS else AVATARS[0],
        # 旧版要求 title_id 必须能在签到列表里找到。
        "title_id": equipped if equipped in check_in_ids else check_in_ids[0],
        "titles": [{"id": key, "name": label, "days": n} for key, label, n in TITLES],
        "equipped_title_id": equipped, "auto_weight": selected == AUTO_WEIGHT,
        "active_title_id": active, "title_series": series, "goal_plan": plan,
        "pinned_title_id": None if selected == AUTO_WEIGHT else selected,
        "total_weight_kg": kg,
        "weight_titles": [{"id": key, "name": label, "kg": n} for key, label, n in WEIGHT_TITLES],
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
        kg = _total_weight_kg(conn)
        series = achievements.series(conn, profile_store.get_profile(conn))
        if avatar_id is not None:
            if avatar_id not in AVATARS:
                raise ValueError("只能选择内置像素头像")
            key, value = "personal_avatar", avatar_id
        else:
            total = conn.execute("SELECT COUNT(*) FROM daily_check_in").fetchone()[0]
            check_in_ids, weight_ids = _unlocked(total, kg)
            extra = {t["id"] for group in series for t in group["titles"] if t["available"]}
            if title_id not in {AUTO_WEIGHT, *check_in_ids, *weight_ids, *extra}:
                raise ValueError("该称号尚未解锁")
            key, value = "personal_title", title_id
        conn.execute("INSERT INTO app_setting(key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
        return _summary(conn, kg, series)
