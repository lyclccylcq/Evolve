"""动作 → 肌群。先用关键词规则判断，规则认不出的交给 AI 分类，结果缓存在数据库里。

统计时每组训练给主要发力肌群计 1 组、辅助肌群计 0.5 组。
"""
import json
import logging

from .db import connect

log = logging.getLogger("evolve.muscles")

GROUPS = ["胸", "背", "肩", "二头", "三头", "股四头", "腿后侧", "臀", "小腿", "核心"]
OTHER = "其他"

# (关键词, 主要肌群, 辅助肌群)。按顺序匹配，更具体的写在前面
RULES: list[tuple[tuple[str, ...], str, tuple[str, ...]]] = [
    (("罗马尼亚硬拉", "直腿硬拉", "早安"), "腿后侧", ("臀", "背")),
    (("相扑硬拉",), "臀", ("股四头", "腿后侧")),
    (("硬拉",), "背", ("腿后侧", "臀")),
    (("髋外展", "外展", "驴踢"), "臀", ()),
    (("臀推", "臀桥", "臀冲"), "臀", ("腿后侧",)),
    (("腿弯举", "北欧挺", "腿后"), "腿后侧", ()),
    (("山羊挺身", "背屈伸", "挺身"), "背", ("臀", "腿后侧")),
    (("腿屈伸",), "股四头", ()),
    (("深蹲", "腿举", "倒蹬", "箭步", "弓步", "分腿蹲", "哈克", "上台阶", "蹲"), "股四头", ("臀",)),
    (("提踵", "小腿"), "小腿", ()),
    (("窄距卧推", "窄握卧推"), "三头", ("胸",)),
    (("反向飞鸟", "面拉", "后束", "俯身飞鸟"), "肩", ("背",)),
    (("直立划船",), "肩", ("背",)),
    (("飞鸟", "夹胸", "蝴蝶机"), "胸", ()),
    (("卧推", "推胸", "上斜", "下斜", "俯卧撑", "胸"), "胸", ("三头", "肩")),
    (("耸肩",), "背", ()),
    (("引体", "下拉", "划船", "背"), "背", ("二头",)),
    (("侧平举", "前平举"), "肩", ()),
    (("推肩", "推举", "肩推", "阿诺德", "肩"), "肩", ("三头",)),
    (("卷腹", "平板支撑", "健腹轮", "举腿", "腹", "核心", "转体", "死虫", "悬垂"), "核心", ()),
    (("腿", "髋内收", "内收"), "股四头", ()),
    (("弯举", "二头"), "二头", ()),
    (("下压", "臂屈伸", "三头", "颈后", "法式"), "三头", ("胸",)),
]


def rule_classify(name: str) -> tuple[str, list[str]] | None:
    for keywords, primary, secondary in RULES:
        if any(k in name for k in keywords):
            return primary, list(secondary)
    return None


def classify(names: list[str]) -> dict[str, tuple[str, list[str]]]:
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
        from . import ai  # 避免循环引用
        for n, value in ai.classify_muscles(ai_needed).items():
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


def sets_by_muscle(sessions: list[dict]) -> dict[str, dict]:
    """每个肌群的组数（主要 1 组、辅助 0.5 组）和容量（只算主要肌群）"""
    # 热身和有氧不算肌群训练量
    counted = [ex for s in sessions for ex in s["exercises"]
               if ex["sets"] and ex.get("kind", "strength") not in ("warmup", "cardio")]
    mapping = classify([ex["name"] for ex in counted]) if counted else {}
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
