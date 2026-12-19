"""统计：按日 / 周 / 月 / 年汇总训练（次数、容量、消耗热量）和饮食（摄入、基础代谢、热量缺口）。"""
import calendar
import re
from datetime import date, timedelta

from . import clock, muscles, services as svc

WEEKDAYS = "一二三四五六日"


def period_range(period: str, offset: int, today: date | None = None) -> dict:
    """返回时间段的起止日期、标题，以及图表每根柱子对应的日期区间。"""
    today = today or clock.today()
    if period == "day":
        start = end = today + timedelta(days=offset)
        buckets = [(start, end)]
        labels = [f"{start.month}月{start.day}日"]
        title = {0: "今天", -1: "昨天"}.get(offset, f"{start.month}月{start.day}日")
        subtitle = f"{start.month}月{start.day}日 周{WEEKDAYS[start.weekday()]}" + (
            f" · {title}" if offset in (0, -1) else "")
    elif period == "week":
        start = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
        end = start + timedelta(days=6)
        buckets = [(start + timedelta(days=i),) * 2 for i in range(7)]
        labels = list(WEEKDAYS)
        title = {0: "本周", -1: "上周"}.get(offset, f"{start.month}月{start.day}日这周")
        subtitle = f"{start.month}月{start.day}日 – {end.month}月{end.day}日"
    elif period == "month":
        index = today.year * 12 + today.month - 1 + offset
        year, month = divmod(index, 12)
        month += 1
        start = date(year, month, 1)
        end = date(year, month, calendar.monthrange(year, month)[1])
        buckets = [(start + timedelta(days=i),) * 2 for i in range(end.day)]
        labels = [str(d.day) for d, _ in buckets]
        title = {0: "本月", -1: "上个月"}.get(offset, f"{month}月")
        subtitle = f"{year}年{month}月"
    elif period == "year":
        year = today.year + offset
        start, end = date(year, 1, 1), date(year, 12, 31)
        buckets = [
            (date(year, m, 1), date(year, m, calendar.monthrange(year, m)[1])) for m in range(1, 13)
        ]
        labels = [f"{m}月" for m in range(1, 13)]
        title = {0: "今年", -1: "去年"}.get(offset, f"{year}年")
        subtitle = f"{year}年"
    else:
        raise ValueError(f"未知的统计周期 {period}")

    current = next((i for i, (a, b) in enumerate(buckets) if a <= today <= b), None)
    return {
        "start": start, "end": end, "buckets": buckets, "labels": labels,
        "title": title, "subtitle": subtitle, "current": current,
    }


def _workload(session: dict) -> tuple[int, float]:
    """打卡图和训练统计沿用同一组数、容量口径。拉伸只计用时。"""
    moves = [ex for ex in session["exercises"] if ex.get("kind") != "stretch"]
    sets = sum(len(ex["sets"]) for ex in moves)
    volume = sum(st["weight"] * st["reps"] for ex in moves for st in ex["sets"])
    return sets, volume


def summarize(period: str, offset: int, sessions: list[dict]) -> dict:
    r = period_range(period, offset)
    buckets = [
        {"label": label, "sessions": 0, "sets": 0, "volume": 0.0, "calories": 0.0, "minutes": 0}
        for label in r["labels"]
    ]
    for s in sessions:
        d = date.fromisoformat(s["date"])
        i = next((i for i, (a, b) in enumerate(r["buckets"]) if a <= d <= b), None)
        if i is None:
            continue
        b = buckets[i]
        b["sessions"] += 1
        sets, volume = _workload(s)
        b["sets"] += sets
        b["volume"] += volume
        b["calories"] += s.get("calories") or 0
        b["minutes"] += s.get("minutes") or 0

    totals = {k: sum(b[k] for b in buckets) for k in ("sessions", "sets", "volume", "calories", "minutes")}
    for b in buckets:
        b["volume"] = round(b["volume"])
        b["calories"] = round(b["calories"])
    totals["volume"] = round(totals["volume"])
    totals["calories"] = round(totals["calories"])

    # 肌群：按已经过去的天数折算成每周平均组数（本月才过了 10 天，就按 10 天算）
    elapsed_end = min(r["end"], clock.today())
    days = max(1, (elapsed_end - r["start"]).days + 1) if elapsed_end >= r["start"] else 7
    weeks = max(1.0, days / 7)
    by_muscle = muscles.sets_by_muscle(sessions)
    muscle_rows = [
        {
            "name": name,
            "sets": round(v["sets"], 1),
            "weekly_sets": round(v["sets"] / weeks, 1),
            "volume": round(v["volume"]),
        }
        for name, v in by_muscle.items()
        if name in muscles.GROUPS or v["sets"] > 0
    ]
    return {
        "period": period,
        "offset": offset,
        "title": r["title"],
        "subtitle": r["subtitle"],
        "current_index": r["current"],
        "buckets": buckets,
        "totals": totals,
        "weeks": round(weeks, 2),
        "muscles": muscle_rows,
        "sessions": sessions,
    }


def sessions_in(period: str, offset: int) -> list[dict]:
    r = period_range(period, offset)
    return svc.sessions_between(r["start"].isoformat(), r["end"].isoformat())


# ---------- 训练打卡（近一年每天练了没有、练了多久） ----------

ACTIVITY_WEEKS = 53


def activity(today: date | None = None) -> dict:
    """GitHub 式打卡图：从 52 周前的周一到今天，每个练过的日子的次数、时长、容量和颜色深浅。
    深浅按自己练过的日子里时长的四分位分 1–4 档，所以练得比平时多就是深色，和别人比没有意义。
    至少记了一组才算练过（点了开始但什么都没记的不算）"""
    today = today or clock.today()
    start = today - timedelta(days=today.weekday()) - timedelta(weeks=ACTIVITY_WEEKS - 1)
    days: dict[str, dict] = {}
    for s in svc.sessions_between(start.isoformat(), today.isoformat()):
        sets, volume = _workload(s)
        if not sets:
            continue
        d = days.setdefault(s["date"], {"date": s["date"], "sessions": 0, "minutes": 0, "sets": 0,
                                        "volume": 0.0, "session_ids": []})
        d["sessions"] += 1
        d["minutes"] += s.get("minutes") or 0
        d["sets"] += sets
        d["volume"] += volume
        d["session_ids"].append(s["id"])

    minutes = sorted(d["minutes"] for d in days.values() if d["minutes"] > 0)

    def quartile(p: float) -> int:
        return minutes[min(len(minutes) - 1, int(p * len(minutes)))] if minutes else 0

    q1, q2, q3 = quartile(0.25), quartile(0.5), quartile(0.75)
    for d in days.values():
        m = d["minutes"]
        d["level"] = 4 if m and m >= q3 else 3 if m and m >= q2 else 2 if m and m >= q1 else 1
        d["volume"] = round(d["volume"])

    # 连续几周都练过：本周还没练不算断，从上周往前数
    trained_weeks = {date.fromisoformat(k) - timedelta(days=date.fromisoformat(k).weekday()) for k in days}
    week = today - timedelta(days=today.weekday())
    if week not in trained_weeks:
        week -= timedelta(weeks=1)
    streak = 0
    while week in trained_weeks:
        streak += 1
        week -= timedelta(weeks=1)

    return {
        "start": start.isoformat(),
        "end": today.isoformat(),
        "days": sorted(days.values(), key=lambda d: d["date"]),
        "trained_days": len(days),
        "streak_weeks": streak,
    }


# ---------- 饮食 ----------

def _number(value) -> float | None:
    """资料里的「28岁」「175cm」「18%」→ 数字"""
    m = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    return float(m.group()) if m else None


def _sex(value) -> str | None:
    text = str(value or "").strip().lower()
    if text in ("男", "男性", "male", "m", "man"):
        return "male"
    if text in ("女", "女性", "female", "f", "woman"):
        return "female"
    return None


def body_type(profile: dict) -> str:
    """肌群图画男体还是女体；没填性别时画男体"""
    return "female" if _sex(profile.get("sex")) == "female" else "male"


def bmr(profile: dict) -> dict:
    """基础代谢（kcal/天）：填了体脂率用 Katch-McArdle，否则用 Mifflin-St Jeor；资料不够时列出缺什么。"""
    weight = _number(profile.get("weight_kg"))
    height = _number(profile.get("height_cm"))
    age = _number(profile.get("age"))
    fat = _number(profile.get("body_fat_pct"))
    sex = _sex(profile.get("sex"))
    if weight and fat and 3 <= fat <= 60:
        lean = weight * (1 - fat / 100)
        return {"value": round(370 + 21.6 * lean), "method": "按体重和体脂率（Katch-McArdle 公式）", "missing": []}
    missing = [label for label, v in (("体重", weight), ("身高", height), ("年龄", age)) if not v]
    if missing:
        return {"value": None, "method": None, "missing": missing}
    value = 10 * weight + 6.25 * height - 5 * age + {"male": 5, "female": -161}.get(sex, -78)
    method = "按体重、身高、年龄和性别（Mifflin-St Jeor 公式）" if sex else "按体重、身高和年龄（Mifflin-St Jeor 公式，没填性别取男女平均）"
    return {"value": round(value), "method": method, "missing": []}


MACROS = ("calories", "protein_g", "carbs_g", "fat_g")

# 日常活动系数：取久坐的 1.2，偏保守；训练消耗另外按每次训练的估算值加上，不算在系数里
ACTIVITY_FACTOR = 1.2


def daily_burn(profile: dict) -> dict:
    """不训练时一天的消耗 = 基础代谢 × 活动系数"""
    base = bmr(profile)
    value = round(base["value"] * ACTIVITY_FACTOR) if base["value"] else None
    return base | {"activity_factor": ACTIVITY_FACTOR, "daily": value}


def diet_summary(period: str, offset: int, meals: list[dict], sessions: list[dict],
                 profile: dict, plan: dict | None) -> dict:
    """饮食统计，按天算：每天的热量缺口 = 基础代谢 × 活动系数 + 训练消耗 − 摄入。
    没有饮食记录的天不知道吃了多少，不算；多天只给出有记录那几天的缺口总量，不算日均。"""
    r = period_range(period, offset)
    base = daily_burn(profile)
    per_day = base["daily"]

    days: dict[date, dict] = {}
    for m in meals:
        row = days.setdefault(date.fromisoformat(m["date"]), {k: 0.0 for k in MACROS} | {"meals": 0})
        row["meals"] += 1
        for k in MACROS:
            row[k] += m[k] or 0
    burned: dict[date, float] = {}
    for s in sessions:
        d = date.fromisoformat(s["date"])
        burned[d] = burned.get(d, 0) + (s.get("calories") or 0)

    def aggregate(rows: list[tuple[date, dict]]) -> dict:
        out = {k: sum(row[k] for _, row in rows) for k in MACROS}
        out["days"] = len(rows)
        out["burned"] = sum(burned.get(d, 0) for d, _ in rows)
        out["gap"] = per_day * len(rows) + out["burned"] - out["calories"] if per_day else None
        return out

    def rounded(agg: dict) -> dict:
        return {k: (round(v) if k in ("calories", "burned", "gap") else round(v, 1)) if v is not None else None
                for k, v in agg.items()}

    buckets = []
    for (a, b), label in zip(r["buckets"], r["labels"]):
        agg = aggregate([(d, row) for d, row in days.items() if a <= d <= b])
        buckets.append({"label": label, **rounded(agg)})

    total = aggregate(sorted(days.items()))
    elapsed_end = min(r["end"], clock.today())
    elapsed =(elapsed_end - r["start"]).days + 1 if elapsed_end >= r["start"] else 0

    day_rows = [
        {"date": d.isoformat(), "meals": row["meals"], "calories": round(row["calories"]),
         "burned": round(burned.get(d, 0)),
         "gap": round(per_day + burned.get(d, 0) - row["calories"]) if per_day else None,
         "is_today": d == clock.today()}
        for d, row in sorted(days.items(), reverse=True)
    ]
    return {
        "period": period,
        "offset": offset,
        "title": r["title"],
        "subtitle": r["subtitle"],
        "current_index": r["current"],
        "bmr": base,
        "plan": {k: plan.get(k) for k in MACROS} if plan else None,
        "buckets": buckets,
        "totals": rounded(total) | {"elapsed_days": elapsed},
        "days": day_rows,
        "meals": meals if period == "day" else [],
    }


def meals_in(period: str, offset: int) -> list[dict]:
    r = period_range(period, offset)
    return svc.meals_between(r["start"].isoformat(), r["end"].isoformat())
