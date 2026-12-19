"""训练记录和处方共用的计算规则。输入是普通数据，不查库，不调用教练。"""
import re

from . import clock


# 与 Android Kinds 的顺序保持一致
KINDS = ("warmup", "strength", "core", "cardio", "stretch")
# 计时动作每条记录的 reps 是分钟，不计入力量数据和肌群统计
TIMED_KINDS = ("warmup", "cardio", "stretch")

# strength 力量日（含热身、核心、有氧）/ cardio 有氧日（不练力量）/ rest 休息日
DAY_TYPES = ("strength", "cardio", "rest")


def is_weekly(program: dict | None) -> bool:
    return bool(program) and len(program["days"]) == 7 and all(d.get("type") in DAY_TYPES for d in program["days"])


_KIND_KEYWORDS = {
    "warmup": ("热身", "激活", "动态拉伸", "关节活动", "开合跳", "慢骑热身"),
    "cardio": ("跑步机", "椭圆机", "动感单车", "单车", "划船机", "爬楼", "风阻", "快走", "慢跑",
               "跳绳", "有氧", "HIIT", "游泳", "骑行"),
    "core": ("卷腹", "平板支撑", "健腹轮", "举腿", "死虫", "鸟狗", "俄罗斯转体", "侧桥", "核心", "腹",
             "悬垂抬腿", "登山跑", "帕洛夫"),
}


def infer_kind(name: str) -> str:
    """AI 没写类型时按名称判断，旧的规划模板也靠这个归类"""
    for kind in ("warmup", "cardio", "core"):
        if any(k in name for k in _KIND_KEYWORDS[kind]):
            return kind
    return "strength"


def kind_of(ex: dict) -> str:
    kind = ex.get("kind")
    return kind if kind in KINDS else infer_kind(ex["name"])


def targets(ex: dict) -> tuple:
    """(target_sets, target_reps, target_weight, rest_sec, notes, kind)，没写的按类型给默认值"""
    kind = kind_of(ex)
    return (
        int(ex.get("sets") or (1 if kind in TIMED_KINDS else 3)),
        str(ex.get("reps") or ""),
        float(ex.get("weight") or 0),
        int(ex["rest_sec"] if ex.get("rest_sec") not in (None, "") else (0 if kind in TIMED_KINDS else 90)),
        ex.get("notes") or "",
        kind,
    )


def is_stretch(ex):
    name = ex.get("name") or ""
    return ex.get("kind") == "stretch" or ("拉伸" in name and ex.get("kind") != "warmup"
                                          and "热身" not in name and "动态" not in name)


# 「上肢A（胸+三头）」「下肢 2」这类名称里跟在中文后面的字母 / 数字编号
_DAY_CODE = re.compile(r"(?<=[\u4e00-\u9fff])\s*[A-Za-z0-9](?=\s*(?:[（(]|$))")


def clean_day_name(name: str) -> str:
    """去掉训练日名称里的 A/B、1/2 编号：「上肢A（胸+三头）」→「上肢（胸+三头）」"""
    return _DAY_CODE.sub("", name).strip()


def clean_days(days: list[dict]) -> list[dict]:
    """去掉编号。原本不同的两天去掉编号后重名（例如「上肢A」「上肢B」都变成「上肢」）时保留原名，
    开始训练前由 AI 改成描述性名称；原本就同名的（例如两个「有氧」日）不算冲突"""
    originals: dict[str, set[str]] = {}
    for d in days:
        originals.setdefault(clean_day_name(d["name"]), set()).add(d["name"])
    return [
        {**d, "name": n} if len(originals[n]) == 1 else d
        for d, n in ((d, clean_day_name(d["name"])) for d in days)
    ]


def match_logged(logged: list[dict], exercises: list[dict]) -> tuple[list[dict], list[dict | None]]:
    """新安排里的每个动作按名称对应一个已经记录过的动作（同名的按顺序一一对应，一个已记录的动作只对应一次）。
    返回 (没有对应上、原样保留的已记录动作, 新安排每个动作对应的已记录动作或 None)。已记录的动作一个都不丢"""
    free = list(logged)
    matched = []
    for ex in exercises:
        row = next((r for r in free if r["name"] == ex["name"]), None)
        if row is not None:
            free.remove(row)
        matched.append(row)
    return free, matched


def session_minutes(session: dict) -> int:
    """训练时长：力量和核心按组的记录时间跨度估算（时间戳不可靠时按每组 2.5 分钟），热身、有氧和拉伸直接加上记录的分钟数。
    点了「完成训练」之后补记的组不拉长时间跨度。"""
    # 时间戳先转成绝对时间再比较、相减：新旧格式混在一起、中途换了时区也不会算错
    finished = clock.parse_instant(session.get("finished_at"))
    timed = sum(st["reps"] for ex in session["exercises"] if ex.get("kind") in TIMED_KINDS for st in ex["sets"])
    sets = [st for ex in session["exercises"] if ex.get("kind") not in TIMED_KINDS for st in ex["sets"]]
    instants = (clock.parse_instant(st["created_at"]) for st in sets)
    times = sorted(t for t in instants if t and (not finished or t <= finished))
    span = 0.0
    if len(times) > 1:
        span = (times[-1] - times[0]).total_seconds() / 60 + 3
    legacy = 0 if has_logged_stretch(session) else session.get("stretch_minutes") or 0
    return round(max(span, len(sets) * 2.5) + timed) + legacy


def has_logged_stretch(session):
    return any(e.get("kind") == "stretch" and e["sets"] for e in session["exercises"])


def estimate_1rm(weight: float, reps: int) -> float:
    """Epley 公式；次数太多时估算不准，不参与计算"""
    if weight <= 0 or reps <= 0 or reps > 12:
        return 0
    return weight if reps == 1 else weight * (1 + reps / 30)


def top_set(sets: list[dict]) -> tuple[float, int] | None:
    """一个动作里最有代表性的一组：重量最大，同重量取次数最多"""
    if not sets:
        return None
    best = max(sets, key=lambda s: (s["weight"], s["reps"]))
    return best["weight"], best["reps"]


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
