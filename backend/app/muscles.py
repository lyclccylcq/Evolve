"""动作 → 肌群。先用关键词规则判断，规则认不出的交给 AI 分类，结果缓存在数据库里。
查看过动作指导、并且在 exercises-dataset 里找到了同一个动作的，改用数据集里的肌群（最准）。

统计时每组训练给主要发力肌群计 1 组、辅助肌群计 0.5 组。
"""
import json
import logging

from .db import connect
from .workout import TIMED_KINDS, rule_classify

log = logging.getLogger("evolve.muscles")

GROUPS = ["胸", "背", "肩", "二头", "三头", "股四头", "腿后侧", "臀", "小腿", "核心"]
OTHER = "其他"

# exercises-dataset 的肌群名称 → 统计用的肌群；没有对应的（前臂、颈部、心肺等）不计
_REFERENCE_MUSCLES = {
    "pectorals": "胸", "chest": "胸", "upper chest": "胸", "serratus anterior": "胸",
    "lats": "背", "latissimus dorsi": "背", "upper back": "背", "back": "背", "lower back": "背", "spine": "背",
    "traps": "背", "trapezius": "背", "rhomboids": "背", "levator scapulae": "背",
    "delts": "肩", "deltoids": "肩", "shoulders": "肩", "rear deltoids": "肩", "rotator cuff": "肩",
    "biceps": "二头", "brachialis": "二头",
    "triceps": "三头",
    "quads": "股四头", "quadriceps": "股四头", "adductors": "股四头", "inner thighs": "股四头",
    "hamstrings": "腿后侧",
    "glutes": "臀", "abductors": "臀",
    "calves": "小腿", "soleus": "小腿",
    "abs": "核心", "abdominals": "核心", "lower abs": "核心", "obliques": "核心", "core": "核心",
}


def save_reference(name: str, target: str, secondary: list[str]) -> None:
    """用 exercises-dataset 的肌群数据更新这个动作的分类（比关键词规则和 AI 判断准）"""
    primary = _REFERENCE_MUSCLES.get(target.lower(), OTHER)
    others = []
    for m in secondary:
        group = _REFERENCE_MUSCLES.get(m.lower())
        if group and group != primary and group not in others:
            others.append(group)
    _save(name, (primary, others[:2]), "reference")


def classify(names: list[str], *, defer_unknown=False) -> dict[str, tuple[str, list[str]]]:
    """返回 {动作: (主要肌群, [辅助肌群])}，未知的先用规则，再批量问 AI，结果都会缓存。"""
    names = sorted(set(names))
    with connect() as conn:
        cached = {
            r["exercise"]: (r["primary_muscle"], json.loads(r["secondary"]))
            for r in conn.execute("SELECT * FROM exercise_muscle")
        }
    result = {n: cached[n] for n in names if n in cached}
    unknown = [n for n in names if n not in cached]

    ai_needed = []
    for n in unknown:
        rule = rule_classify(n)
        if rule:
            result[n] = rule
            _save(n, rule, "rule")
        else:
            ai_needed.append(n)

    if ai_needed:
        from . import ai, ai_dispatcher
        if defer_unknown or not ai_dispatcher.in_lane.get():
            ai_dispatcher.defer(classify, ai_needed)
            ai_needed = []
        for n, value in (ai.classify_muscles(ai_needed) if ai_needed else {}).items():
            # AI 判断为「其他」（有氧、全身性动作）也是有效结果，一样缓存
            if value[0] in GROUPS or value[0] == OTHER:
                result[n] = value
                _save(n, value, "ai")
    for n in names:
        # AI 不可用时先记为其他，不缓存，下次再试
        result.setdefault(n, (OTHER, []))
    return result


def _save(name: str, value: tuple[str, list[str]], source: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO exercise_muscle (exercise, primary_muscle, secondary, source) VALUES (?, ?, ?, ?)",
            (name, value[0], json.dumps(value[1], ensure_ascii=False), source),
        )


def sets_by_muscle(sessions: list[dict], *, defer_unknown=False) -> dict[str, dict]:
    """每个肌群的组数（主要 1 组、辅助 0.5 组）和容量（只算主要肌群）"""
    # 热身和有氧不算肌群训练量
    counted = [ex for s in sessions for ex in s["exercises"]
               if ex["sets"] and ex.get("kind", "strength") not in TIMED_KINDS]
    mapping = classify([ex["name"] for ex in counted], defer_unknown=defer_unknown) if counted else {}
    stats = {g: {"sets": 0.0, "volume": 0.0} for g in GROUPS}
    for ex in counted:
        n = len(ex["sets"])
        primary, secondary = mapping.get(ex["name"], (OTHER, []))
        stats.setdefault(primary, {"sets": 0.0, "volume": 0.0})
        stats[primary]["sets"] += n
        stats[primary]["volume"] += sum(st["weight"] * st["reps"] for st in ex["sets"])
        for m in secondary:
            if m in stats:
                stats[m]["sets"] += n * 0.5
    return stats
