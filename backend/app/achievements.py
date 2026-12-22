"""额外称号。查询期间只读当前连接，未分类的动作不触发 AI。"""
from datetime import date

from . import clock, goals, workout

BMI_TITLES = {
    "bmi_large": ("大胃袋", "BMI ≥ 28"),
    "bmi_small": ("小胃袋", "24 ≤ BMI < 28"),
    "bmi_fit": ("薄肌小子", "18.5 ≤ BMI < 24"),
    "bmi_steady": ("薄肌教父", "区间内两次记录相隔至少 30 天，期间无越界记录"),
}

REGIONS = {
    "back": ("背部", ("背",), ("开背新手", "划船达人", "倒三角", "背阔如翼", "鬼背")),
    "upper": ("上肢", ("胸", "肩", "二头", "三头"), ("推举新手", "铁臂初成", "宽肩战士", "钢铁巨臂", "麒麟臂")),
    "core": ("腰腹", ("核心",), ("核心觉醒", "平板达人", "腰腹如盾", "腹甲战将", "钢铁腹甲")),
    "lower": ("下肢", ("股四头", "腿后侧", "臀", "小腿"), ("下盘初稳", "深蹲达人", "铁腿战士", "人形打桩机", "擎天腿")),
}
LEVELS = (1, 20, 80, 200, 500)
MUSCLE_REGION = {m: key for key, (_, muscles, _) in REGIONS.items() for m in muscles}
REGION_IDS = {f"{key}_{n}": (key, n, name) for key, (_, _, names) in REGIONS.items()
              for n, name in zip(LEVELS, names)}


def bmi_series(conn, profile):
    age, cm, kg = goals.measurements(profile)
    current = goals.bmi(kg, cm)
    eligible = set()
    metric = "请补全年龄、身高和体重"
    hint = "在「身体与训练目标」中登记资料"
    if current and age:
        metric = f"当前 BMI {current:.2f}"
        previous = conn.execute("SELECT weight FROM body_weight WHERE date <= ? AND weight BETWEEN 10 AND 600 "
                                "ORDER BY date DESC LIMIT 1 OFFSET 1", (clock.today().isoformat(),)).fetchone()
        if previous:
            change = current - goals.bmi(previous[0], cm)
            metric += f"（较上次 {change:+.2f}）"
        if not 18 <= age < 65:
            hint = "本系列仅按 18–64 岁一般成人区间展示"
        elif current < 18.5:
            hint = "低于参考区间，暂停发放 BMI 称号"
        else:
            first = latest = None
            for day, weight in conn.execute("SELECT date,weight FROM body_weight "
                                            "WHERE weight BETWEEN 10 AND 600 AND date<=? ORDER BY date DESC",
                                            (clock.today().isoformat(),)):
                try:
                    measured = date.fromisoformat(day)
                except (TypeError, ValueError):
                    continue
                if not 18.5 <= goals.bmi(weight, cm) < 24:
                    break
                latest = latest or measured
                first = measured
            span = (latest - first).days if latest else 0
            if current >= 28:
                eligible.add("bmi_large")
            elif current >= 24:
                eligible.add("bmi_small")
            else:
                eligible.add("bmi_fit")
                if span >= 30:
                    eligible.add("bmi_steady")
            hint = "按最新记录更新，称号可手动佩戴"
            if "bmi_fit" in eligible:
                hint = f"区间内记录跨度 {span} 天 · " + ("已解锁薄肌教父" if span >= 30 else "满 30 天后复测")
    return {"id": "bmi", "name": "BMI", "metric": metric, "goal": hint,
            "rule": "按当前身高回算。仅作趣味称号，BMI 无法区分肌肉和脂肪。佩戴后榜单会显示称号。",
            "titles": [{"id": key, "name": name, "condition": condition, "available": key in eligible}
                       for key, (name, condition) in BMI_TITLES.items()]}


def release_ineligible_bmi(conn, profile):
    # 不在榜单读取他人的身体资料。体重变化后不再符合的称号立即停止公开。
    row = conn.execute("SELECT value FROM app_setting WHERE key='personal_title'").fetchone()
    if row and row[0] in BMI_TITLES:
        if not any(t["available"] and t["id"] == row[0] for t in bmi_series(conn, profile)["titles"]):
            conn.execute("UPDATE app_setting SET value='rookie' WHERE key='personal_title'")


def region_counts(conn):
    counts = dict.fromkeys(REGIONS, 0)
    rows = conn.execute(
        "SELECT e.name,e.kind,m.primary_muscle,COUNT(*) FROM set_log l "
        "JOIN session_exercise e ON e.id=l.exercise_id JOIN session s ON s.id=e.session_id "
        "LEFT JOIN exercise_muscle m ON m.exercise=e.name "
        "WHERE s.status!='cancelled' AND e.kind IN ('strength','core') AND l.reps>0 AND l.weight>=0 "
        "GROUP BY e.name,e.kind,m.primary_muscle"
    )
    for name, kind, cached, n in rows:
        primary = cached or (workout.rule_classify(name) or (None,))[0]
        region = "core" if kind == "core" else MUSCLE_REGION.get(primary)
        if region:
            counts[region] += n
    return counts


def series(conn, profile):
    result = [bmi_series(conn, profile)]
    for key, count in region_counts(conn).items():
        label, _, names = REGIONS[key]
        titles = [{"id": f"{key}_{n}", "name": name, "condition": f"{label}累计 {n} 组",
                   "available": count >= n} for n, name in zip(LEVELS, names)]
        upcoming = next(((n, name) for n, name in zip(LEVELS, names) if count < n), None)
        result.append({"id": key, "name": label, "metric": f"{label}累计 {count} 组",
                       "goal": f"再练 {upcoming[0] - count} 组，解锁「{upcoming[1]}」" if upcoming else "已集齐本部位称号",
                       "progress": min(99, count * 100 // upcoming[0]) if upcoming else 100,
                       "rule": "按主要部位累计力量和核心训练组，含自重。每组只计一个部位，不计已取消训练。",
                       "titles": titles})
    return result
