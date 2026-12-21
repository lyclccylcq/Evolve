"""教练工具定义与执行。参数校验和回读由 agent_execution 负责，这里不调用模型。"""
import re
from dataclasses import dataclass

from . import (
    agent_execution as agent, equipment, nutrition, plan_constraints as rules,
    services as svc, training, training_review as review,
)


def _exercise_schema(desc: str = "动作") -> dict:
    return {
        "type": "object",
        "description": desc,
        "properties": {
            "name": {"type": "string", "description": "动作名称，例如 杠铃卧推"},
            "kind": {
                "type": "string",
                "enum": ["warmup", "strength", "core", "cardio", "stretch"],
                "description": "warmup 热身 / strength 力量 / core 核心腰腹 / cardio 有氧 / stretch 练后拉伸",
            },
            "sets": {"type": "integer", "description": "目标组数；热身和有氧填 1"},
            "reps": {"type": "string", "description": "目标次数，例如 8 或 8-10 或 30秒；热身和有氧填时长，例如 20分钟"},
            "weight": {"type": "number", "description": "目标重量 kg，可以精确到 0.25；自重、热身、有氧填 0"},
            "rest_sec": {"type": "integer", "description": "组间休息秒数"},
            "notes": {"type": "string", "description": "要点提示"},
        },
        "required": ["name", "kind", "sets", "reps", "weight"],
    }


_DAY_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "这一天的名称，例如「上肢（胸+三头）」「有氧（中低强度）」「休息」"},
        "type": {"type": "string", "enum": ["strength", "cardio", "rest"],
                 "description": "strength 力量日 / cardio 有氧日（不练力量）/ rest 休息日（不安排动作）"},
        "focus": {"type": "string", "description": "训练重点；休息日写恢复建议"},
        "exercises": {"type": "array", "items": _exercise_schema()},
    },
    "required": ["name", "type", "focus", "exercises"],
}


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    # Responses API 的函数工具格式。strict 默认是开的，要求每个字段都必填，这里很多字段是可选的，所以关掉
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required},
        "strict": False,
    }


TOOLS = [
    _tool(
        "update_profile",
        "更新用户资料。只传需要修改的字段，传空字符串表示删除。",
        {
            k: {"type": "string", "description": d}
            for k, d in {
                "goal": "训练目标，例如 增肌/减脂/力量",
                "sex": "性别",
                "age": "年龄",
                "height_cm": "身高 cm",
                "weight_kg": "体重 kg",
                "experience": "训练经验",
                "days_per_week": "每周训练天数",
                "session_minutes": "每次训练时长",
                "equipment": "器材补充说明（具体器材用 update_equipment 记录）",
                "body_fat_pct": "体脂率 %",
                "resting_hr": "静息心率 bpm",
                "injuries": "伤病/限制",
                "notes": "其他备注",
            }.items()
        },
        [],
    ),
    _tool(
        "set_program",
        "制定新的一周训练计划（替换当前计划）。days 正好 7 个，依次是周一到周日，每天按日期执行。",
        {
            "name": {"type": "string"},
            "description": {"type": "string", "description": "计划说明：一周怎么安排、原则、进阶方式"},
            "days": {"type": "array", "items": _DAY_SCHEMA, "minItems": 7, "maxItems": 7},
        },
        ["name", "description", "days"],
    ),
    _tool(
        "update_program_day",
        "修改周计划中的某一天（长期生效）。",
        {"day_index": {"type": "integer", "description": "周一 0，周二 1 … 周日 6"}, "day": _DAY_SCHEMA},
        ["day_index", "day"],
    ),
    _tool(
        "get_day_plan", "查询指定日期的实际安排和动作。",
        {"date": {"type": "string", "description": "YYYY-MM-DD"}}, ["date"],
    ),
    _tool(
        "set_day_plan", "只修改一个日期的完整训练计划，不启动训练，不影响其他周或当天的取消状态。",
        {"date": {"type": "string", "description": "YYYY-MM-DD"}, "day": _DAY_SCHEMA}, ["date", "day"],
    ),
    _tool(
        "set_today_session",
        "用户要求立即开练或重排进行中训练时使用。只修改计划用 set_day_plan。此工具会立即创建或替换训练；"
        "已经有进行中的训练时替换它还没记录的动作（已经记录过组的动作保留，同名的改成新的目标），不会多出一次训练。",
        {
            "title": {"type": "string"},
            "day_index": {"type": "integer", "description": "周计划里对应的那一天（周一 0 … 周日 6）"},
            "exercises": {"type": "array", "items": _exercise_schema()},
            "notes": {"type": "string", "description": "今天训练的整体提示"},
        },
        ["title", "day_index", "exercises"],
    ),
    _tool(
        "add_session_exercise",
        "给某次训练添加动作。",
        {
            "session_id": {"type": "integer"},
            "exercise": _exercise_schema(),
            "position": {"type": "integer", "description": "插入位置（从 0 开始），不传则加到最后"},
        },
        ["session_id", "exercise"],
    ),
    _tool(
        "update_session_exercise",
        "修改某次训练中的某个动作（换动作、改重量/组数/次数等），只传需要改的字段。",
        {
            "exercise_id": {"type": "integer"},
            "name": {"type": "string"},
            "kind": {"type": "string", "enum": ["warmup", "strength", "core", "cardio", "stretch"]},
            "sets": {"type": "integer"},
            "reps": {"type": "string"},
            "weight": {"type": "number"},
            "rest_sec": {"type": "integer"},
            "notes": {"type": "string"},
        },
        ["exercise_id"],
    ),
    _tool(
        "remove_session_exercise",
        "从训练中删除一个动作。",
        {"exercise_id": {"type": "integer"}},
        ["exercise_id"],
    ),
    _tool(
        "log_set",
        "记录实际完成的训练。力量和核心每组调用一次；热身和有氧做完调用一次，weight 填 0，reps 填完成的分钟数。"
        "已经结束的训练也可以补记。",
        {
            "exercise_id": {"type": "integer"},
            "weight": {"type": "number"},
            "reps": {"type": "integer", "description": "次数；按秒计的动作填秒数；热身和有氧填分钟数"},
            "rpe": {"type": "number", "description": "主观用力程度 1-10，可选"},
        },
        ["exercise_id", "weight", "reps"],
    ),
    _tool(
        "set_strength",
        "记录用户某个动作 / 器械当前的工作重量（例如 坐姿推胸机 45kg 做 10 次）。训练完成后系统会自动更新，只在用户主动告诉你时使用。",
        {
            "exercise": {"type": "string", "description": "动作名称，和训练里的名称保持一致"},
            "weight": {"type": "number", "description": "kg，自重填 0"},
            "reps": {"type": "integer"},
            "note": {"type": "string"},
        },
        ["exercise", "weight", "reps"],
    ),
    _tool(
        "update_equipment",
        "更新用户可用的器材。用户说自己有 / 没有某些器材，或换了训练场地时使用。",
        {
            "add": {"type": "array", "items": {"type": "string", "enum": list(equipment.BY_ID)}},
            "remove": {"type": "array", "items": {"type": "string", "enum": list(equipment.BY_ID)}},
        },
        [],
    ),
    _tool(
        "get_exercise_history",
        "查询某个动作最近几次的目标与实际完成情况。",
        {"name": {"type": "string"}, "limit": {"type": "integer"}},
        ["name"],
    ),
    _tool(
        "set_diet_plan",
        "制定新的每日饮食计划（替换当前计划）。",
        {
            "calories": {"type": "number"},
            "protein_g": {"type": "number"},
            "carbs_g": {"type": "number"},
            "fat_g": {"type": "number"},
            "meals": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "例如 早餐/训练后"},
                        "time": {"type": "string"},
                        "foods": {"type": "string", "description": "具体食物和分量"},
                        "calories": {"type": "number"},
                    },
                    "required": ["name", "foods"],
                },
            },
            "notes": {"type": "string"},
        },
        ["calories", "protein_g", "carbs_g", "fat_g", "meals"],
    ),
    _tool(
        "log_meal",
        "记录用户吃的一餐，热量和营养素由你估算。",
        {
            "meal": {"type": "string", "description": "早餐/午餐/晚餐/加餐"},
            "description": {"type": "string"},
            "calories": {"type": "number"},
            "protein_g": {"type": "number"},
            "carbs_g": {"type": "number"},
            "fat_g": {"type": "number"},
            "date": {"type": "string", "description": "YYYY-MM-DD，默认今天"},
        },
        ["meal", "description", "calories", "protein_g", "carbs_g", "fat_g"],
    ),
    _tool(
        "update_meal",
        "修改一条已有的饮食记录，只传需要改的字段。可以改 date 把记录挪到另一天。",
        {
            "meal_id": {"type": "integer"},
            "meal": {"type": "string", "description": "早餐/午餐/晚餐/加餐"},
            "description": {"type": "string"},
            "calories": {"type": "number"},
            "protein_g": {"type": "number"},
            "carbs_g": {"type": "number"},
            "fat_g": {"type": "number"},
            "date": {"type": "string", "description": "YYYY-MM-DD"},
        },
        ["meal_id"],
    ),
    _tool(
        "delete_meal",
        "删除一条饮食记录。",
        {"meal_id": {"type": "integer"}},
        ["meal_id"],
    ),
    _tool(
        "get_meals",
        "查询某几天的饮食记录（含 meal_id），用于修改或删除 7 天以前的记录。",
        {
            "start": {"type": "string", "description": "YYYY-MM-DD"},
            "end": {"type": "string", "description": "YYYY-MM-DD，默认和 start 相同"},
        },
        ["start"],
    ),
    _tool(
        "cancel_day",
        "取消某一天的训练（只影响这一天，不改周计划模板，已经记录的组不删）。重复取消没有影响。",
        {
            "date": {"type": "string", "description": "YYYY-MM-DD，按上下文里今天的日期换算"},
            "reason": {"type": "string", "description": "取消原因，可选"},
        },
        ["date"],
    ),
    _tool(
        "restore_day",
        "恢复之前取消的某一天，只影响这一天。",
        {"date": {"type": "string", "description": "YYYY-MM-DD"}},
        ["date"],
    ),
]

TOOLS_BY_NAME = {t["name"]: t for t in TOOLS}

# 只读工具，调用它们不算“数据有变化”
READ_ONLY_TOOLS = agent.READ_ONLY_TOOLS
MUTATING_TOOLS = [t["name"] for t in TOOLS if t["name"] not in READ_ONLY_TOOLS]
# 计划里每个修改工具的参数定义（字段名、类型、必填），计划按它校验
MUTATING_SCHEMAS = {t["name"]: t["parameters"] for t in TOOLS if t["name"] in MUTATING_TOOLS}

# 修正只提交出错日的动作清单，不接受工具名、日期、周模板或写入指令。
# 不放入 TOOLS，正常规划和只读回答看不到这个工具。
REPAIR_TOOL = _tool("repair_plan_days", "只修正校验失败的动作安排。无法满足明确要求时返回空数组。", {
    "changes": {"type": "array", "items": {"type": "object", "properties": {
        "slot": {"type": "integer", "description": "照抄待修正项的 slot"},
        "exercises": _DAY_SCHEMA["properties"]["exercises"],
    }, "required": ["slot", "exercises"]}},
}, ["changes"])


@dataclass
class DayIssue:
    action: agent.Action
    target: str
    day: dict
    error: rules.PlanIssue
    candidate: dict | None = None
    rejection: rules.PlanIssue | None = None
    summary: str = ""

    @property
    def problem(self) -> rules.PlanIssue:
        return self.rejection or self.error


def _validate_draft(day, gear, profile):
    # 先检查结构和数值，再估时。保留动作数量和拉伸的具体错误。
    rules.check_stretches(day["exercises"])
    normalized = svc.normalize_day_plan(day)
    rules.check_coach_day(day, gear, profile)
    rules.check_coach_day(normalized, gear, profile)
    return normalized


def plan_issues(plan: agent.Plan, program, gear, profile) -> list[DayIssue]:
    """只检查尚未执行、目标互不重叠的训练计划。混合写入可能先改变器材或资料。"""
    kinds = {a.tool for a in plan.actions}
    if plan.mode != "mutate" or plan.notes or len(kinds) != 1:
        return []
    tool = next(iter(kinds))
    if tool == "set_program":
        if len(plan.actions) != 1:
            return []
        days = [(plan.actions[0], svc.WEEKDAY_NAMES[i], d) for i, d in enumerate(plan.actions[0].args["days"])]
    elif tool == "update_program_day":
        if not svc.is_weekly(program) or any(a.args["day_index"] not in range(7) for a in plan.actions):
            return []
        days = [(a, svc.WEEKDAY_NAMES[a.args["day_index"]], a.args["day"]) for a in plan.actions]
    elif tool == "set_day_plan":
        days = [(a, a.args["date"], a.args["day"]) for a in plan.actions]
    else:
        return []
    if len({target for _, target, _ in days}) != len(days):
        return []
    errors = []
    for action, target, day in days:
        try:
            _validate_draft(day, gear, profile)
        except rules.PlanIssue as issue:
            errors.append(DayIssue(action, target, day, issue))
    return errors


def repair_revisions(plan: agent.Plan, program) -> list[str]:
    """在模型修正前后比较，写入时还会在数据库写锁内再核对一次。"""
    revisions = []
    for a in plan.actions:
        if a.tool == "set_program":
            revisions.append(svc.program_revision(program))
        elif a.tool == "update_program_day":
            revisions.append(svc.program_slot(program, a.args["day_index"])["revision"])
        else:
            current = svc.get_day_plan(a.args["date"])
            svc.check_day_edit(current, None)
            revisions.append(current["revision"])
    return revisions


def _keeps_requests(old, moves, message: str) -> bool:
    """对用户直接点名的动作和数字再做一次硬校验，避免靠删减指定内容过关。"""
    text = re.sub(r"\s+", "", message.lower())
    for ex in old:
        name = re.sub(r"\s+", "", ex["name"].lower())
        if not name or name not in text:
            continue
        matching = [m for m in moves if m["name"] == ex["name"] and m["kind"] == ex["kind"]]
        reps = re.sub(r"\s+", "", ex["reps"].lower())
        values = {"sets": [f"{ex['sets']}组"], "weight": [f"{ex['weight']:g}kg", f"{ex['weight']:g}公斤"],
                  "reps": [reps + "次" if reps.isdigit() else reps]}
        locked = [key for key, terms in values.items()
                  if any(t and re.search(r"(?<!\d)" + re.escape(t), text) for t in terms)]
        if not any(all(m[k] == ex[k] for k in locked) for m in matching):
            return False
    return True


def check_repairs(issues: list[DayIssue], data, gear, profile, message: str) -> bool:
    """仅在隔离的草稿中记录本轮结果。越权、主动放弃或违背明确要求时停止。"""
    if not isinstance(data, dict) or set(data) != {"changes"} or not agent.valid(data, REPAIR_TOOL["parameters"]):
        return False
    changes = data["changes"]
    if len(changes) != len(issues) or any(set(c) != {"slot", "exercises"} for c in changes):
        return False
    edits = {c["slot"]: c["exercises"] for c in changes}
    if set(edits) != set(range(1, len(issues) + 1)):
        return False
    for index, item in enumerate(issues, 1):
        moves = edits[index]
        # 两轮都与初稿比对，防止第一次修正改变了第二次的限制。
        old = item.day["exercises"]
        # 不能通过清空主项、换成拉伸或删除用户点名要保留的动作来满足时长。
        primary = item.day["type"]
        if primary != "rest" and not any(ex["kind"] != "stretch" for ex in moves):
            return False
        if any(ex["kind"] == primary for ex in old) and not any(ex["kind"] == primary for ex in moves):
            return False
        if not _keeps_requests(old, moves, message):
            return False
        # 替换器材不得擅自沿用原负重，也不能用加重来补偿缩短时间。
        for move in moves:
            limit = max((e["weight"] for e in old if e["name"] == move["name"]), default=0)
            if move["weight"] > limit:
                return False
    for index, item in enumerate(issues, 1):
        item.candidate = {**item.day, "exercises": edits[index]}
        try:
            normalized = _validate_draft(item.candidate, gear, profile)
        except rules.PlanIssue as error:
            item.rejection = error
            continue
        item.rejection = None
        minutes = svc.plan_timing(normalized)["estimated_minutes"]
        item.summary = f"{item.target}预计 {minutes} 分钟"
        if item.error.code == "equipment_missing":
            item.summary += "（已按现有器材调整）"
        elif item.error.code == "duration_limit":
            item.summary += "（原安排超出时长限制）"
    return True


def apply_repairs(issues: list[DayIssue]) -> None:
    """整批校验通过才替换执行计划，后续仍须走原执行与回读核对流程。"""
    summaries: dict[int, list[str]] = {}
    for item in issues:
        summaries.setdefault(item.action.id, []).append(item.summary)
    for item in issues:
        item.day["exercises"] = item.candidate["exercises"]
        item.action.repair_reasons.append(item.error.code)
        # 原摘要可能说的是被拒绝的动作或旧时长，不能用来声称已完成。
        item.action.summary = "自动调整后，" + "、".join(summaries[item.action.id])


def _run_tool(name: str, args: dict) -> object:
    result = _run(name, args)
    if name in ("set_program", "update_program_day"):
        review.invalidate_stale_targets()
    elif name in ("log_set", "update_session_exercise", "remove_session_exercise", "add_session_exercise"):
        # 已经完成的训练补记、改动作：按新的记录同步每组表现、力量数据和下次目标（进行中的训练什么都不做）
        return training.sync_change(result)
    return result


def _run(name: str, args: dict) -> object:
    if name in ('set_program', 'update_program_day', 'set_day_plan', 'set_today_session', 'add_session_exercise'):
        gear, profile = svc.current_equipment(), svc.get_profile()
        if name == 'add_session_exercise':
            days = [{'exercises': [args['exercise']]}]
        elif name == 'set_today_session':
            days = [args]
        else:
            days = args['days'] if name == 'set_program' else [args['day']]
        for index, day in enumerate(days):
            try:
                rules.check_coach_day(day, gear, profile)
            except rules.PlanIssue as issue:
                if name != "set_program":
                    raise
                weekday = svc.WEEKDAY_NAMES[index]
                raise rules.PlanIssue(issue.code, f"{weekday}的安排有问题。{issue.reason}", issue.suggestion) from None
    if name == "update_profile":
        return svc.update_profile(args)
    if name == "set_program":
        return svc.set_program(args["name"], args.get("description", ""), args["days"], revision=args.get("revision"))
    if name == "update_program_day":
        return svc.update_program_day(args["day_index"], args["day"], args.get("revision"))
    if name == "get_day_plan":
        current = svc.get_day_plan(args["date"])
        current.pop("revision")
        return current
    if name == "set_day_plan":
        return svc.save_day_plan(args["date"], args["day"], args.get("revision"), request_ns=args.get("request_ns"))
    if name == "set_today_session":
        current = svc.get_active_session()
        moves = rules.planned_moves(args)
        if current:
            program = svc.get_active_program()
            # 用户明确要安排今天的训练，等于恢复今天：和改训练在同一个事务里，只清这次训练所在那天的取消标记。
            # 之前开始、已经记录了内容的训练不能挪到今天：在写锁里重新检查（检查和改动之间可能刚记了一组）
            return svc.replan_session(current["id"], args["title"], moves, args.get("notes"),
                                      day_index=args.get("day_index"), program_id=program["id"] if program else None,
                                      restore=True, keep_logged_day=True)
        program = svc.get_active_program()
        return svc.create_session(
            args["title"],
            moves,
            program_id=program["id"] if program else None,
            day_index=args.get("day_index"),
            notes=args.get("notes", ""),
            restore=True,
        )
    if name == "add_session_exercise":
        return svc.add_exercise(args["session_id"], args["exercise"], args.get("position"))
    if name == "update_session_exercise":
        fields = {k: v for k, v in args.items() if k != "exercise_id"}
        if fields.get("name") and rules.unavailable(fields, svc.current_equipment()):
            raise rules.PlanIssue("equipment_missing", "当前场地缺少这个动作需要的器材。", "请换个动作或核对器材清单。")
        return svc.update_exercise(args["exercise_id"], fields)
    if name == "remove_session_exercise":
        return svc.remove_exercise(args["exercise_id"])
    if name == "log_set":
        return svc.log_set(args["exercise_id"], args["weight"], args["reps"], args.get("rpe"))
    if name == "set_strength":
        svc.set_strength(args["exercise"], args["weight"], int(args["reps"]), args.get("note", ""))
        return {"ok": True}
    if name == "update_equipment":
        ids = svc.update_equipment(args.get("add") or [], args.get("remove") or [])
        return {"equipment": [equipment.BY_ID[i] for i in ids]}
    if name == "get_exercise_history":
        return svc.exercise_history(args["name"], args.get("limit") or 5)
    if name == "set_diet_plan":
        return nutrition.set_diet_plan(args)
    if name == "log_meal":
        return nutrition.add_meal(args)
    if name == "update_meal":
        fields = {k: v for k, v in args.items() if k != "meal_id"}
        return nutrition.update_meal(args["meal_id"], fields)
    if name == "delete_meal":
        nutrition.delete_meal(args["meal_id"])
        return {"ok": True, "deleted_meal_id": args["meal_id"]}
    if name == "get_meals":
        return nutrition.meals_between(args["start"], args.get("end") or args["start"])
    if name == "cancel_day":
        return svc.cancel_day(args["date"], args.get("reason") or "")
    if name == "restore_day":
        return svc.restore_day(args["date"])
    raise ValueError(f"未知工具 {name}")
