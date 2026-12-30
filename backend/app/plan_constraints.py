"""Structured coach proposals and deterministic future-plan constraints."""
import math
import re
from copy import deepcopy
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .workout import is_stretch, rule_classify


# Stable identifiers, aliases, kinds, movement patterns and equipment alternatives.
# Unknown movements remain readable; newly changed movements need a known mapping.
CATALOG = {
    "barbell_bench": ("杠铃卧推", ["平板杠铃卧推"], "strength", "horizontal_push", [["barbell", "flat_bench"], ["barbell", "adjustable_bench"]]),
    "dumbbell_bench": ("哑铃卧推", ["平板哑铃卧推"], "strength", "horizontal_push", [[d, b] for d in ("dumbbell", "adjustable_dumbbell") for b in ("flat_bench", "adjustable_bench")]),
    "floor_press": ("哑铃地板卧推", ["哑铃地板推"], "strength", "horizontal_push", [["dumbbell"], ["adjustable_dumbbell"]]),
    "chest_press": ("器械推胸", ["坐姿推胸", "坐姿推胸机", "器械推胸机"], "strength", "horizontal_push", [["chest_press"]]),
    "pushup": ("俯卧撑", ["标准俯卧撑"], "strength", "horizontal_push", [[]]),
    "barbell_row": ("杠铃划船", ["俯身杠铃划船"], "strength", "horizontal_pull", [["barbell"]]),
    "dumbbell_row": ("哑铃划船", ["单臂哑铃划船"], "strength", "horizontal_pull", [["dumbbell"], ["adjustable_dumbbell"]]),
    "cable_row": ("坐姿划船", ["坐姿绳索划船", "坐姿划船机"], "strength", "horizontal_pull", [["cable_row"]]),
    "machine_row": ("器械划船", [], "strength", "horizontal_pull", [["machine_row"]]),
    "pullup": ("引体向上", [], "strength", "vertical_pull", [["pullup_bar"]]),
    "lat_pulldown": ("高位下拉", ["宽握高位下拉", "窄握高位下拉", "坐姿高位下拉"], "strength", "vertical_pull", [["lat_pulldown"]]),
    "band_row": ("弹力带划船", [], "strength", "horizontal_pull", [["resistance_band"]]),
    "band_pulldown": ("弹力带下拉", ["弹力带高位下拉"], "strength", "vertical_pull", [["resistance_band"]]),
    "band_curl": ("弹力带弯举", [], "strength", "elbow_flexion", [["resistance_band"]]),
    "band_extension": ("弹力带臂屈伸", [], "strength", "elbow_extension", [["resistance_band"]]),
    "dumbbell_extension": ("哑铃臂屈伸", ["哑铃颈后臂屈伸"], "strength", "elbow_extension", [["dumbbell"], ["adjustable_dumbbell"]]),
    "band_press": ("弹力带推肩", [], "strength", "vertical_push", [["resistance_band"]]),
    "assisted_pullup": ("辅助引体向上", [], "strength", "vertical_pull", [["assisted_pullup"]]),
    "dumbbell_press": ("哑铃推肩", ["哑铃肩推"], "strength", "vertical_push", [["dumbbell"], ["adjustable_dumbbell"]]),
    "shoulder_press": ("器械推肩", ["坐姿推肩"], "strength", "vertical_push", [["shoulder_press"]]),
    "barbell_squat": ("杠铃深蹲", ["深蹲"], "strength", "squat", [["barbell", "power_rack"]]),
    "goblet_squat": ("高脚杯深蹲", [], "strength", "squat", [["dumbbell"], ["adjustable_dumbbell"], ["kettlebell"]]),
    "bodyweight_squat": ("徒手深蹲", [], "strength", "squat", [[]]),
    "leg_press": ("腿举", ["倒蹬", "倒蹬机", "腿举机"], "strength", "squat", [["leg_press"]]),
    "deadlift": ("杠铃硬拉", ["硬拉"], "strength", "hinge", [["barbell"]]),
    "romanian_deadlift": ("罗马尼亚硬拉", ["杠铃罗马尼亚硬拉"], "strength", "hinge", [["barbell"]]),
    "dumbbell_deadlift": ("哑铃罗马尼亚硬拉", [], "strength", "hinge", [["dumbbell"], ["adjustable_dumbbell"]]),
    "leg_curl": ("腿弯举", ["器械腿弯举", "坐姿腿弯举", "俯卧腿弯举"], "strength", "knee_flexion", [["leg_curl"]]),
    "leg_extension": ("腿屈伸", ["坐姿腿屈伸"], "strength", "knee_extension", [["leg_extension"]]),
    "dumbbell_curl": ("哑铃弯举", [], "strength", "elbow_flexion", [["dumbbell"], ["adjustable_dumbbell"]]),
    "barbell_curl": ("杠铃弯举", [], "strength", "elbow_flexion", [["barbell"], ["ez_bar"]]),
    "tricep_pushdown": ("绳索下压", ["肱三头肌下压", "绳索臂屈伸", "龙门架绳索下压"], "strength", "elbow_extension", [["single_cable"], ["cable_crossover"]]),
    "plank": ("平板支撑", [], "core", "core", [[]]),
    "crunch": ("卷腹", [], "core", "core", [[]]),
    "elliptical": ("椭圆机", ["椭圆机慢速", "椭圆机热身", "椭圆机慢速 + 动态拉伸"], "cardio", "cardio", [["elliptical"]]),
    "treadmill": ("跑步机", ["跑步机快走", "跑步机慢跑"], "cardio", "cardio", [["treadmill"]]),
    "bike": ("动感单车", ["固定单车"], "cardio", "cardio", [["spin_bike"]]),
    "rowing": ("划船机", [], "cardio", "cardio", [["rowing_machine"]]),
    "walk": ("快走", ["步行"], "cardio", "cardio", [[]]),
    "march": ("原地踏步", [], "warmup", "warmup", [[]]),
    "dynamic_warmup": ("动态热身", ["动态拉伸"], "warmup", "warmup", [[]]),
    "smith_squat": ("史密斯深蹲", ["史密斯机深蹲"], "strength", "squat", [["smith_machine"]]),
    "smith_bench": ("史密斯卧推", ["史密斯机卧推"], "strength", "horizontal_push", [["smith_machine", "flat_bench"], ["smith_machine", "adjustable_bench"]]),
    "hack_squat": ("哈克深蹲", ["哈克深蹲机"], "strength", "squat", [["hack_squat"]]),
    "stairs": ("爬楼机", ["登阶机"], "cardio", "cardio", [["stair_climber"]]),
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class PlannedExercise(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["warmup", "strength", "core", "cardio", "stretch"]
    sets: int = Field(ge=1, le=20)
    reps: str = Field(min_length=1, max_length=80)
    weight: float = Field(ge=0, le=1000, allow_inf_nan=False)
    rest_sec: int = Field(ge=0, le=600)
    notes: str = Field(max_length=500)


class Exercise(PlannedExercise):
    catalog_id: str = Field(max_length=64)


class Day(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    type: Literal["strength", "cardio", "rest"]
    focus: str = Field(max_length=500)
    exercises: list[Exercise] = Field(max_length=17)


class SingleDay(Day):
    exercises: list[PlannedExercise] = Field(max_length=17)


class Plan(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(max_length=1200)
    days: list[Day] = Field(min_length=7, max_length=7)


class Analysis(StrictModel):
    summary: str = Field(min_length=1, max_length=180)
    attention: str = Field(min_length=1, max_length=180)
    decision: Literal["keep", "adjust", "confirm", "insufficient"]
    reason: str = Field(min_length=1, max_length=500)
    plan: Plan | None


class WeightReview(StrictModel):
    exercise: str = Field(min_length=1, max_length=120)
    verdict: Literal["keep", "adjust", "insufficient"]
    reason: str = Field(min_length=4, max_length=180)


class WeightAnalysis(Analysis):
    weight_reviews: list[WeightReview]


def resolve(ex: dict) -> str | None:
    key = ex.get("catalog_id")
    if key in CATALOG and ex.get("name") in [CATALOG[key][0], *CATALOG[key][1]]:
        return key
    return next((k for k, row in CATALOG.items() if ex.get("name") in [row[0], *row[1]]), None)


def available(key: str, gear: list[str]) -> bool:
    return any(set(option) <= set(gear) for option in CATALOG[key][4])


def normalized(ex: dict) -> dict:
    return {"name": ex["name"], "kind": ex.get("kind", "strength"),
            "sets": int(ex.get("sets", 3)), "reps": str(ex.get("reps", "")),
            "weight": float(ex.get("weight", 0)), "rest_sec": int(ex.get("rest_sec", 90)),
            "notes": ex.get("notes") or ""}


# Extra words in old, free-form names must not turn a known machine into a free movement.
_GEAR_NAMES = {
    "史密斯": ["smith_machine"], "龙门架": ["cable_crossover"], "哑铃": ["dumbbell", "adjustable_dumbbell"],
    "杠铃": ["barbell"], "壶铃": ["kettlebell"], "弹力带": ["resistance_band"], "蝴蝶机": ["pec_deck"],
    "绳索": ["single_cable", "cable_crossover"], "高位下拉": ["lat_pulldown"], "椭圆机": ["elliptical"],
    "跑步机": ["treadmill"], "倒蹬机": ["leg_press"], "腿举机": ["leg_press"], "坐姿推胸": ["chest_press"],
    "哈克深蹲": ["hack_squat"], "腿屈伸": ["leg_extension"], "腿弯举机": ["leg_curl"],
    "划船机": ["rowing_machine"], "动感单车": ["spin_bike"], "爬楼机": ["stair_climber"],
}


def unavailable(ex: dict, gear: list[str] | None) -> bool:
    if gear is None:
        return False
    key = resolve(ex)
    if key:
        return not available(key, gear)
    return any(name in ex['name'] and not set(options).intersection(gear)
               for name, options in _GEAR_NAMES.items())


def missing(day, gear):
    return list(dict.fromkeys(ex['name'] for ex in day.get('exercises', []) if unavailable(ex, gear)))


def adapt_day(day, gear, strength):
    """Only suggest a complete, like-for-like replacement. Never move load between exercises."""
    if not missing(day, gear):
        return None
    result = deepcopy(day)
    used = {resolve(ex) for ex in day['exercises']}
    for i, ex in enumerate(day['exercises']):
        if not unavailable(ex, gear):
            continue
        key = resolve(ex)
        if ex.get('kind') == 'warmup':
            pattern = 'warmup'
        elif key:
            pattern = CATALOG[key][3]
        else:
            return None
        options = [k for k, row in CATALOG.items() if row[3] == pattern
                   and row[2] == ex.get('kind', 'strength') and k not in used and available(k, gear)]
        if not options:
            return None

        def known(k):
            name, aliases = CATALOG[k][:2]
            return next((s['weight'] for s in strength if s['exercise'] in [name, *aliases]), 0)

        new = max(options, key=lambda k: (bool(known(k)), CATALOG[k][4] != [[]]))
        used.add(new)
        name, _, kind, _, required = CATALOG[new]
        weighted = kind == 'strength' and required != [[]] and not new.startswith('band_') and new != 'pullup'
        weight = known(new) if weighted else 0
        result['exercises'][i] = {**normalized(ex), 'name': name, 'weight': weight,
                                   'notes': '按现场器材选重量' if not weight and weighted else ''}
    return result


def conflicts(program: dict | None, gear: list[str] | None) -> list[str]:
    if not program or gear is None:
        return []
    return [f"周{'一二三四五六日'[i]} · {name}缺少器材" for i, day in enumerate(program["days"])
            for name in missing(day, gear)]


def catalog_for_model(gear: list[str]) -> list[dict]:
    return [{"catalog_id": k, "name": row[0], "kind": row[2], "pattern": row[3],
             "equipment_alternatives": row[4]}
            for k, row in CATALOG.items() if available(k, gear)]


def _number(value) -> float | None:
    match = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    if not match:
        return None
    number = float(match[0])
    if match.start() > 0 and str(value)[match.start() - 1] == '-':
        number = -number
    return number * (60 if '小时' in str(value) else 1)


_STRETCHES = {
    "chest": ("扶墙拉伸胸肌", "前臂贴墙，身体轻轻转向另一侧"),
    "shoulder": ("横臂拉伸肩后侧", "一只手臂横放胸前，另一只手轻托上臂"),
    "triceps": ("过顶拉伸肱三头肌", "举臂屈肘，手掌向背后放，另一手轻扶肘部"),
    "back": ("侧屈拉伸背阔肌", "一手上举，身体缓缓向另一侧倾斜"),
    "arm": ("伸臂拉伸前臂", "手臂前伸，掌心向上，另一手轻带指尖向下"),
    "quad": ("站姿拉伸大腿前侧", "扶墙站稳，屈膝握住脚踝，膝盖并拢"),
    "glute": ("仰卧拉伸臀部", "脚踝搭在对侧膝上，双手轻抱下方大腿靠近身体"),
    "leg": ("坐姿拉伸大腿后侧", "单腿前伸，膝盖微屈，背部挺直向前倾"),
    "calf": ("扶墙拉伸小腿", "双手扶墙，后腿伸直，脚跟贴地"),
    "hip": ("半跪拉伸髋前侧", "单膝跪地，身体直立，髋部轻轻前移"),
}
for _key, (_name, _) in _STRETCHES.items():
    CATALOG["stretch_" + _key] = (_name, [], "stretch", "stretch", [[]])


def _stretch_targets(day, moves):
    groups = []
    for ex in moves:
        if ex.get("kind", "strength") == "strength":
            match = rule_classify(ex["name"])
            if match:
                groups.append(match[0])
    if not groups and (day.get("type") == "cardio" or any(m.get("kind") == "cardio" for m in moves)):
        return "calf", "quad", "leg"
    title = day.get("name") or day.get("title") or ""
    focus = max(groups, key=groups.count) if groups else title
    if re.search("腿|臀|下肢|股四头|蹲", focus):
        return "quad", "glute", "leg"
    if re.search("背|二头|拉", focus):
        return "back", "shoulder", "arm"
    if re.search("胸|肩|三头|推|上肢", focus):
        return "chest", "shoulder", "triceps"
    return "back", "hip", "glute"


def planned_moves(day):
    """Project old templates without writing to them. Keep explicit prescriptions and their durations."""
    moves = day.get("exercises", [])
    if not moves or day.get("type") in ("rest", "unplanned"):
        return moves
    main, stretching = [], []
    for ex in moves:
        if not is_stretch(ex):
            main.append(ex)
            continue
        if ex["name"].strip() in ("拉伸", "练后拉伸", "全身拉伸", "放松拉伸") and not ex.get("notes"):
            continue  # 把旧版占位时间换成分项处方
        if (ex.get("kind") != "stretch" and not ex.get("weight") and ex.get("sets", 1) == 1
                and re.fullmatch(r"[1-9]\d?\s*分钟", str(ex.get("reps", "")))):
            ex = dict(ex, kind="stretch", rest_sec=0)
        stretching.append(ex)
    if not stretching:
        for key, minutes in zip(_stretch_targets(day, main), (2, 2, 1)):
            name, cue = _STRETCHES[key]
            stretching.append(dict(name=name, kind="stretch", sets=1, reps=f"{minutes}分钟",
                                   weight=0, rest_sec=0, notes=f"{cue}。每侧 30 秒，左右各 {minutes} 次。"))
    return main + stretching


class PlanIssue(ValueError):
    """固定原因码用于诊断。面向本人的原因与建议只进入回执。"""

    def __init__(self, code: str, reason: str, suggestion: str):
        self.code = code
        self.reason = reason
        self.suggestion = suggestion
        super().__init__(reason + suggestion)


def check_stretches(moves):
    regular = sum(ex.get("kind") != "stretch" for ex in moves)
    if regular > 14 or len(moves) > 17:
        raise PlanIssue("move_limit", f"安排了 {regular} 个常规动作，含拉伸共 {len(moves)} 个。",
                        "请精简到每天最多 14 个常规动作，含拉伸最多 17 个。")
    for index, ex in enumerate(moves, 1):
        if ex.get("kind") == "stretch" and (
                ex.get("sets", 1) != 1 or ex.get("weight", 0) or ex.get("rest_sec", 0)
                or not re.fullmatch(r"([1-9]\d?|1[01]\d|120)\s*分钟", str(ex.get("reps", "")))):
            raise PlanIssue("stretch_format", f"第 {index} 个动作的拉伸安排不符合要求。",
                            "请改用整分钟安排拉伸，每项 1–120 分钟、1 组，重量和组间休息都填 0。")


def with_stretches(day):
    return {**day, "exercises": planned_moves(day)}


def stretch_minutes(day: dict) -> int:
    return sum(int(_number(ex["reps"]) or 0) for ex in day.get("exercises", []) if ex.get("kind") == "stretch")


def estimated_minutes(day: dict, *, snapshot=False) -> float:
    """Deterministic planning estimate, not a promise of actual workout duration."""
    seconds = 0.0
    for item in day["exercises"] if snapshot else planned_moves(day):
        ex = normalized(item)
        nums = re.findall(r"\d+(?:\.\d+)?", ex["reps"])
        count = max(map(float, nums), default=0)
        scale = 60 if re.search(r'分钟|min', ex["reps"], re.I) else 1
        if ex['kind'] in ('warmup', 'cardio') and ex['reps'].isdigit():
            scale = 60
        if "秒" not in ex["reps"] and "sec" not in ex["reps"].lower() and scale == 1:
            scale = 3
        seconds += count * scale * ex["sets"] + max(0, ex["sets"] - 1) * ex["rest_sec"]
        if ex["kind"] != "stretch":
            seconds += 30
    return seconds / 60


def check_coach_day(day, gear, profile):
    check_stretches(day.get("exercises", []))
    missing_names = missing(day, gear)
    if missing_names:
        names = "、".join(" ".join(name.split())[:40] for name in missing_names[:3])
        if len(missing_names) > 3:
            names += f"等 {len(missing_names)} 个动作"
        raise PlanIssue("equipment_missing", f"当前场地缺少「{names}」所需的器材。",
                        "可以回复「用现有器材替换这些动作」，或先核对场地的器材清单。")
    minutes = _number(profile.get('session_minutes'))
    if minutes and minutes > 0 and day.get('type') != 'rest':
        estimate = estimated_minutes(day)
        if estimate > minutes:
            raise PlanIssue("duration_limit",
                            f"计入组间休息、动作转换和拉伸后，预计需要 {math.ceil(estimate)} 分钟，"
                            f"超过了你设置的 {minutes:g} 分钟。",
                            f"可以回复「精简动作或组数，含拉伸控制在 {minutes:g} 分钟内」。")


def describe(day: dict) -> str:
    types = {'strength': '力量', 'cardio': '有氧', 'rest': '休息', 'warmup': '热身', 'core': '核心'}
    parts = [f"{day['name']}（{types.get(day['type'], day['type'])}）"]
    if day.get('focus'):
        parts.append('重点：' + day['focus'])
    for item in day['exercises']:
        ex = normalized(item)
        text = (f"{ex['name']} {ex['reps']}" if ex["kind"] == "stretch" else
                f"{ex['name']}（{types.get(ex['kind'], ex['kind'])}） {ex['sets']}×{ex['reps']}"
                f" @ {ex['weight']:g}kg，组间休息 {ex['rest_sec']}秒")
        if ex['notes']:
            text += '，说明：' + ex['notes']
        parts.append(text)
    return '；'.join(parts)


def validate(snapshot: dict, proposed: Plan) -> tuple[dict, list[str]]:
    before = snapshot.get("program")
    if not before or len(before["days"]) != 7:
        raise ValueError("需要已有的一周计划才能采用调整")
    result, changes = proposed.model_dump(), []
    minutes = _number(snapshot['profile'].get('session_minutes'))
    days = _number(snapshot['profile'].get('days_per_week'))
    for field, number, upper in [('session_minutes', minutes, 1440), ('days_per_week', days, 7)]:
        if snapshot['profile'].get(field) not in (None, '') and (number is None or number < 0 or number > upper):
            raise ValueError('请先填写有效的可用训练时间和天数')
    for i, day in enumerate(result["days"]):
        check_stretches(day["exercises"])
        old_day = before["days"][i]
        if day["type"] == "rest" and day["exercises"]:
            raise ValueError("休息日不能包含训练动作")
        if day["type"] != "rest" and not day["exercises"]:
            raise ValueError("训练日需要实际动作")
        if day["type"] == "cardio" and any(e["kind"] == "strength" for e in day["exercises"]):
            raise ValueError("有氧日不能包含力量动作")
        for j, ex in enumerate(day["exercises"]):
            old = old_day["exercises"][j] if j < len(old_day["exercises"]) else None
            changed = old is None or normalized(old) != normalized(ex)
            key = resolve(ex)
            if ex["catalog_id"] and (ex["catalog_id"] not in CATALOG or key != ex["catalog_id"]):
                raise ValueError("动作标识与名称不一致")
            if changed and not key:
                raise ValueError("调整的动作缺少可靠的器材映射")
            if key:
                row = CATALOG[key]
                if ex["kind"] != row[2] and not (ex["kind"] == "warmup" and row[2] == "cardio"):
                    raise ValueError("动作类型与目录不一致")
                ex["catalog_id"] = key
            # 未配置器材时可以核对原有动作的重量。新增、替换或明确缺少器材的动作仍须通过器材检查。
            same_move = old and dict(normalized(old), weight=ex["weight"]) == normalized(ex)
            if unavailable(ex, snapshot["equipment"]) and not (snapshot.get("equipment_known") is False and same_move):
                raise ValueError("候选计划仍使用不可用器材")
            if ex["kind"] in ("cardio", "warmup") and ex["weight"]:
                raise ValueError("热身和有氧不应携带力量重量")
        old_ex = [normalized(x) for x in old_day["exercises"]]
        new_ex = [normalized(x) for x in day["exercises"]]
        if old_ex != new_ex or any(old_day.get(k, "") != day[k] for k in ("name", "type", "focus")):
            changes.append(f"周{'一二三四五六日'[i]}：\n原安排：{describe(old_day)}\n建议安排：{describe(day)}")
        if minutes is not None and day["type"] != "rest" and estimated_minutes(day) > minutes:
            raise ValueError("候选训练预计超过用户设置的单次时长")
    if days is not None and sum(d["type"] != "rest" for d in result["days"]) > days:
        raise ValueError("候选训练天数超过用户可用天数")
    if result["name"] != before["name"] or result["description"] != before.get("description", ""):
        changes.append(f"周计划名称：{before['name']} → {result['name']}\n"
                       f"说明：{before.get('description', '')} → {result['description']}")
    return result, changes


def _strain(snapshot: dict, name: str) -> bool:
    prior = []
    for session in snapshot["recent"]:
        for ex in session["exercises"]:
            if ex["name"] != name:
                continue
            if not prior and any(s.get("rpe") is not None and s["rpe"] >= 9 for s in ex["sets"]):
                return True
            target = re.findall(r"\d+", ex["target_reps"])
            upper = max(map(int, target), default=0)
            prior.append(bool(upper and len(ex["sets"]) >= ex["target_sets"]
                              and any(s["reps"] < upper for s in ex["sets"])))
    return len(prior) >= 2 and all(prior[:2])


def automatic(snapshot: dict, proposed: dict) -> bool:
    """Conservative product bounds; an opt-in and current input are also required."""
    before = snapshot["program"]
    if before["name"] != proposed["name"] or before.get("description", "") != proposed["description"]:
        return False
    changed = 0
    for old_day, new_day in zip(before["days"], proposed["days"]):
        if (any(old_day.get(k, '') != new_day[k] for k in ('name', 'type', 'focus'))
                or len(old_day["exercises"]) != len(new_day["exercises"])):
            return False
        for old, new in zip(old_day["exercises"], new_day["exercises"]):
            a, b = normalized(old), normalized(new)
            if a == b:
                continue
            changed += 1
            if changed > 2 or a["kind"] != b["kind"]:
                return False
            old_key, new_key = resolve(old), resolve(new)
            if a["name"] != b["name"]:
                if not old_key or not new_key or CATALOG[old_key][3] != CATALOG[new_key][3]:
                    return False
                if available(old_key, snapshot['equipment']):
                    return False
                names = [CATALOG[new_key][0], *CATALOG[new_key][1]]
                own = [s["weight"] for s in snapshot["strength"] if s["exercise"] in names]
                if b["weight"] and (not own or b["weight"] > max(own)):
                    return False
                if a["sets"] != b["sets"] or a["reps"] != b["reps"]:
                    return False
            else:
                if snapshot.get("equipment_known") is False and unavailable(old, snapshot["equipment"]):
                    return False  # 器材未确认时只允许用户确认
                if a['notes'] != b['notes']:
                    return False
                if b["reps"] != a["reps"] or not a["sets"] - 1 <= b["sets"] <= a["sets"]:
                    return False
                if b["weight"] > a["weight"] or b["weight"] < a["weight"] * .9:
                    return False
                if (a["sets"], a["weight"]) != (b["sets"], b["weight"]) and not _strain(snapshot, a["name"]):
                    return False
            if not a["rest_sec"] <= b["rest_sec"] <= a["rest_sec"] + 30:
                return False
            if b['rest_sec'] != a['rest_sec'] and not _strain(snapshot, a['name']):
                return False
    return True
