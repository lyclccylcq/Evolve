"""统计：按周 / 月 / 年汇总训练次数、容量、消耗热量。"""
import calendar
from datetime import date, timedelta

from . import muscles, services as svc

WEEKDAYS = "一二三四五六日"


def period_range(period: str, offset: int, today: date | None = None) -> dict:
    """返回时间段的起止日期、标题，以及图表每根柱子对应的日期区间。"""
    today = today or date.today()
    if period == "week":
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
        b["sets"] += sum(len(ex["sets"]) for ex in s["exercises"])
        b["volume"] += sum(st["weight"] * st["reps"] for ex in s["exercises"] for st in ex["sets"])
        b["calories"] += s.get("calories") or 0
        b["minutes"] += s.get("minutes") or 0

    totals = {k: sum(b[k] for b in buckets) for k in ("sessions", "sets", "volume", "calories", "minutes")}
    for b in buckets:
        b["volume"] = round(b["volume"])
        b["calories"] = round(b["calories"])
    totals["volume"] = round(totals["volume"])
    totals["calories"] = round(totals["calories"])

    # 肌群：按已经过去的天数折算成每周平均组数（本月才过了 10 天，就按 10 天算）
    elapsed_end = min(r["end"], date.today())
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
