"""Structured coach proposals and deterministic future-plan constraints."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


# Stable identifiers, aliases, kinds, movement patterns and equipment alternatives.
# Unknown movements remain readable; newly changed movements need a known mapping.
CATALOG = {
    "barbell_bench": ("杠铃卧推", ["平板杠铃卧推"], "strength", "horizontal_push", [["barbell", "flat_bench"]]),
    "dumbbell_bench": ("哑铃卧推", ["平板哑铃卧推"], "strength", "horizontal_push", [["dumbbell", "flat_bench"], ["adjustable_dumbbell", "flat_bench"]]),
    "chest_press": ("器械推胸", ["坐姿推胸", "坐姿推胸机", "器械推胸机"], "strength", "horizontal_push", [["chest_press"]]),
    "pushup": ("俯卧撑", ["标准俯卧撑"], "strength", "horizontal_push", [[]]),
    "barbell_row": ("杠铃划船", ["俯身杠铃划船"], "strength", "horizontal_pull", [["barbell"]]),
    "dumbbell_row": ("哑铃划船", ["单臂哑铃划船"], "strength", "horizontal_pull", [["dumbbell"], ["adjustable_dumbbell"]]),
    "cable_row": ("坐姿划船", ["坐姿绳索划船", "坐姿划船机"], "strength", "horizontal_pull", [["cable_row"]]),
    "machine_row": ("器械划船", [], "strength", "horizontal_pull", [["machine_row"]]),
    "pullup": ("引体向上", [], "strength", "vertical_pull", [["pullup_bar"]]),
    "lat_pulldown": ("高位下拉", [], "strength", "vertical_pull", [["lat_pulldown"]]),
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
    "leg_curl": ("腿弯举", ["器械腿弯举"], "strength", "knee_flexion", [["leg_curl"]]),
    "leg_extension": ("腿屈伸", [], "strength", "knee_extension", [["leg_extension"]]),
    "dumbbell_curl": ("哑铃弯举", [], "strength", "elbow_flexion", [["dumbbell"], ["adjustable_dumbbell"]]),
    "barbell_curl": ("杠铃弯举", [], "strength", "elbow_flexion", [["barbell"], ["ez_bar"]]),
    "tricep_pushdown": ("绳索下压", ["肱三头肌下压"], "strength", "elbow_extension", [["single_cable"], ["cable_crossover"]]),
    "plank": ("平板支撑", [], "core", "core", [[]]),
    "crunch": ("卷腹", [], "core", "core", [[]]),
    "elliptical": ("椭圆机", ["椭圆机慢速", "椭圆机热身"], "cardio", "cardio", [["elliptical"]]),
    "treadmill": ("跑步机", ["跑步机快走", "跑步机慢跑"], "cardio", "cardio", [["treadmill"]]),
    "bike": ("动感单车", ["固定单车"], "cardio", "cardio", [["spin_bike"]]),
    "rowing": ("划船机", [], "cardio", "cardio", [["rowing_machine"]]),
    "walk": ("快走", ["步行"], "cardio", "cardio", [[]]),
    "march": ("原地踏步", [], "warmup", "warmup", [[]]),
    "dynamic_warmup": ("动态热身", ["动态拉伸"], "warmup", "warmup", [[]]),
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class PlannedExercise(StrictModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["warmup", "strength", "core", "cardio"]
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
    exercises: list[Exercise] = Field(max_length=14)


class SingleDay(Day):
    exercises: list[PlannedExercise] = Field(max_length=14)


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


def conflicts(program: dict | None, gear: list[str]) -> list[str]:
    if not program:
        return []
    return list(dict.fromkeys(f"周{'一二三四五六日'[i]}：{ex['name']}的所需器材当前不可用"
                             for i, day in enumerate(program["days"])
                             for ex in day.get("exercises", [])
                             if resolve(ex) and not available(resolve(ex), gear)))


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


def estimated_minutes(day: dict) -> float:
    """Deterministic planning estimate, not a promise of actual workout duration."""
    seconds = 0.0
    for ex in day["exercises"]:
        nums = re.findall(r"\d+(?:\.\d+)?", ex["reps"])
        count = max(map(float, nums), default=0)
        scale = 60 if "分钟" in ex["reps"] or "minute" in ex["reps"].lower() else 1
        if "秒" not in ex["reps"] and "sec" not in ex["reps"].lower() and scale == 1:
            scale = 3
        seconds += count * scale * ex["sets"] + max(0, ex["sets"] - 1) * ex["rest_sec"] + 30
    return seconds / 60


def describe(day: dict) -> str:
    types = {'strength': '力量', 'cardio': '有氧', 'rest': '休息', 'warmup': '热身', 'core': '核心'}
    parts = [f"{day['name']}（{types.get(day['type'], day['type'])}）"]
    if day.get('focus'):
        parts.append('重点：' + day['focus'])
    for item in day['exercises']:
        ex = normalized(item)
        text = (f"{ex['name']}（{types.get(ex['kind'], ex['kind'])}） {ex['sets']}×{ex['reps']}"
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
                if not available(key, snapshot["equipment"]):
                    raise ValueError("候选计划仍使用不可用器材")
                ex["catalog_id"] = key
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
