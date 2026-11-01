"""AI 教练：用 OpenAI function calling（Responses API）读写训练/饮食数据。

每次请求都把当前完整状态（资料、规划、今日训练、饮食）作为系统上下文发给模型，
所以聊天记录里只存用户和 AI 的文字，不需要存工具调用。
"""
import json
import logging
import os
import re
from datetime import date, timedelta

from openai import OpenAI

from . import agent_execution as agent, clock, equipment, muscles, services as svc, stats

log = logging.getLogger("evolve.ai")

MODEL = os.environ.get("OPENAI_MODEL", "gpt-6.1-sol")
MAX_TOOL_ROUNDS = 10
# 每个用户每天最多调用几次 AI（每次请求 OpenAI 算一次），0 表示不限
DAILY_LIMIT = int(os.environ.get("EVOLVE_AI_DAILY_LIMIT", "100"))
WEEKDAYS = "一二三四五六日"

_client: OpenAI | None = None


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI()  # 读取 OPENAI_API_KEY / OPENAI_BASE_URL
    return _client


SYSTEM_PROMPT = """你是 Evolve 里的私人健身教练，用户的训练计划和调整完全由你负责。

工作原则：
1. 周计划：用 set_program 制定一周 7 天（周一到周日）的训练计划，每天按日期执行。一周要劳逸结合：
   - 力量日 strength：按用户每周能练的天数安排（通常 3-4 天），相邻两天不要练同一肌群
   - 有氧日 cardio：2-3 天，只做热身、有氧和核心，不练力量，强度中低，帮助恢复和消耗
   - 休息日 rest：至少 1 天，不安排动作（exercises 为空），focus 里写恢复建议（拉伸、散步、睡眠）
   用户的身体数据、力量数据和可用器材都已经在上下文里，直接使用，不要再问用户已经填过的信息；只有缺少的才问，问到后用 update_profile / set_strength / update_equipment 记下来。只安排用户有的器材能做的动作。
   修改计划时用 update_program_day 改具体某一天；只有用户要求重新制定整个计划时才用 set_program。
   update_program_day 改的是周计划模板（以后每周这一天都按它），不会改变训练页上今天已经安排好的训练。
2. 训练日命名：用中文写清楚练什么，让用户看名字就知道训练体系，例如「上肢（胸+三头）」「上肢（背+二头）」「下肢（股四头为主）」「下肢（臀+腿后侧）」「有氧（中低强度）」「休息」。不要用 A/B、1/2、Day1 这类编号。
3. 每次训练的结构，用 kind 标明每个动作的类型，按这个顺序：
   - 热身 warmup：5-10 分钟，放在最前面，例如「椭圆机慢速 + 动态拉伸」，针对当天要练的部位
   - 力量 strength：力量日的主要训练；有氧日没有
   - 核心 core：1-3 个腰腹动作。卷腹这类按次数（reps 填「15」），平板支撑这类按时间（reps 填「45秒」），不负重时 weight 填 0
   - 有氧 cardio：放在最后，按目标安排时长（力量日 10-30 分钟，有氧日 30-50 分钟），写清楚强度
   热身和有氧的 sets 填 1，reps 填时长（例如「10分钟」），weight 填 0。
4. 渐进超负荷：安排重量以力量数据里的当前工作重量为基础（每次训练完成后会自动更新为那次的最佳组），结合历史完成情况和估算 1RM（5 次约为 1RM 的 85%，8-10 次约为 75%）。上次全部完成且 RPE 不高就小幅加重，没完成就保持或减量。重量可以精确到 0.25kg（例如 11.25、11.75），按器械实际的档位安排。
5. 调整今天的训练：用户要改今天练什么（换部位、换动作、增删内容、想加有氧或核心），或反馈疲劳、疼痛、时间不够、器械被占等，不管今天的训练开始没有，都必须直接改今天的训练，让训练页马上显示新的安排，然后简短说明改了什么：
   - 改动大（换部位、整体重排、压缩时间）：调用一次 set_today_session，给出今天完整的动作列表。今天还没开始时它直接安排好今天的训练；已经在练时它替换还没做的动作，已经记录的保留。不要一个个删再一个个加。
   - 只改一两个动作：用 add_session_exercise / update_session_exercise / remove_session_exercise。
   - 只有用户想以后每周这一天都这样时，才再用 update_program_day 改周计划。只改周计划不会改变今天的训练，不能告诉用户「今天就按这个练」。
   上下文里标着「之前的训练」的不是今天的，不要拿它来改今天的训练（除非用户说的就是那次，比如补记）。疼痛相关的问题优先保守处理。
6. 用户说“做了 80kg 8 个”之类时，用 log_set 记录到对应动作。用户提到自己某个动作 / 器械现在用多重做几次时，用 set_strength 记下来。
7. 按计划执行、按实际情况调整：安排今天的训练时，先看今天在周计划里是什么，再看最近几天实际练了什么。
   例如昨天临时练了今天计划的肌群、前几天漏练了、连续几天高强度、用户反馈疲劳或酸痛，就调整今天的内容（换部位、减量或改成有氧），并在 notes 里说明为什么调整。同时参考本周各肌群组数，优先补练得少的肌群。
8. 饮食：根据目标和体重用 set_diet_plan 制定饮食计划；用户描述吃了什么时，估算热量和三大营养素并用 log_meal 记录。
   - 记哪天的：用户说「昨天」「前天」「周一」时，按上下文里今天的日期换算，log_meal 的 date 填那一天；不填就是今天。
   - 修改 / 删除已有记录：上下文的「最近 7 天饮食记录」里每条都有 meal_id，用 update_meal 改（改内容、热量、营养素，或者挪到另一天）、用 delete_meal 删。更早的记录先用 get_meals 查出 meal_id。不要用 log_meal 新增一条来代替修改，那样原来的记录还在，数据会重复。
   - 改完以工具返回的结果为准：工具报错就如实告诉用户没改成功。
9. 所有数据变更都必须通过工具完成。回复里说「已记录」「已加上」「已完成」「已修改」之前，这一轮必须已经调用了对应的工具并且成功；没调用就不能这么说。重量单位 kg。
   - 用户说某个项目已经做完（例如「椭圆机做完了 30 分钟」），先确认它在当前训练里（没有就用 add_session_exercise 加上），再用 log_set 记录完成情况。
   - 已经点了「完成训练」的训练也可以继续加动作、补记，训练报告会根据新记录自动重新生成。你不能直接编辑报告，也不要说「报告已更新」，可以说「报告会按新记录重新生成」。
   - 每一步修改都由服务端回读核对，工具返回的 host_check 是 verified / noop 才算成功；failed、rejected 就是没改成，如实说明。
   - 用户说某一天不练了（「今天不练了」「明天休息」）：用 cancel_day 取消那一天（date 填具体日期），只影响那一天，不要改周计划；
     用户又想练了，用 restore_day 恢复那一天。已经记录了内容的训练不能取消，让用户先点「完成训练」。
10. 回复用中文，简洁直接，像教练在训练场上说话，不要长篇大论。
11. App 里点动作名称可以看到这个动作的做法和真人示意图。用户问某个动作怎么做时，简要说明要点，并提醒可以点动作名看图示。
12. 回复显示在手机聊天界面里：不要用 Markdown 标题、表格和分隔线；需要列举时用简短的「- 」列表，重点可以用 **加粗**。"""


def _exercise_schema(desc: str = "动作") -> dict:
    return {
        "type": "object",
        "description": desc,
        "properties": {
            "name": {"type": "string", "description": "动作名称，例如 杠铃卧推"},
            "kind": {
                "type": "string",
                "enum": ["warmup", "strength", "core", "cardio"],
                "description": "warmup 热身 / strength 力量 / core 核心腰腹 / cardio 有氧",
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
        "set_today_session",
        "安排或整体重新安排今天的训练（含具体重量），给出今天完整的动作列表。今天还没有训练时直接创建，训练页马上显示；"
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
            "kind": {"type": "string", "enum": ["warmup", "strength", "core", "cardio"]},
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


def _run_tool(name: str, args: dict) -> object:
    if name == "update_profile":
        return svc.update_profile(args)
    if name == "set_program":
        return svc.set_program(args["name"], args.get("description", ""), args["days"])
    if name == "update_program_day":
        return svc.update_program_day(args["day_index"], args["day"])
    if name == "set_today_session":
        current = svc.get_active_session()
        if current:
            program = svc.get_active_program()
            # 用户明确要安排今天的训练，等于恢复今天：和改训练在同一个事务里，只清这次训练所在那天的取消标记。
            # 之前开始、已经记录了内容的训练不能挪到今天：在写锁里重新检查（检查和改动之间可能刚记了一组）
            return svc.replan_session(current["id"], args["title"], args["exercises"], args.get("notes"),
                                      day_index=args.get("day_index"), program_id=program["id"] if program else None,
                                      restore=True, keep_logged_day=True)
        program = svc.get_active_program()
        return svc.create_session(
            args["title"],
            args["exercises"],
            program_id=program["id"] if program else None,
            day_index=args.get("day_index"),
            notes=args.get("notes", ""),
            restore=True,
        )
    if name == "add_session_exercise":
        return svc.add_exercise(args["session_id"], args["exercise"], args.get("position"))
    if name == "update_session_exercise":
        fields = {k: v for k, v in args.items() if k != "exercise_id"}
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
        return svc.set_diet_plan(args)
    if name == "log_meal":
        return svc.add_meal(args)
    if name == "update_meal":
        fields = {k: v for k, v in args.items() if k != "meal_id"}
        return svc.update_meal(args["meal_id"], fields)
    if name == "delete_meal":
        svc.delete_meal(args["meal_id"])
        return {"ok": True, "deleted_meal_id": args["meal_id"]}
    if name == "get_meals":
        return svc.meals_between(args["start"], args.get("end") or args["start"])
    if name == "cancel_day":
        return svc.cancel_day(args["date"], args.get("reason") or "")
    if name == "restore_day":
        return svc.restore_day(args["date"])
    raise ValueError(f"未知工具 {name}")


def build_context(thread: str) -> str:
    d = clock.today()
    lines = [f"今天是 {d.isoformat()} 星期{WEEKDAYS[d.weekday()]}（用户时区 {clock.zone().key}）。"
             f"明天是 {(d + timedelta(days=1)).isoformat()}。"]
    if svc.is_cancelled(d.isoformat()):
        lines.append("今天的训练已经取消（用户说今天不练）。用户又想练时用 restore_day 恢复今天。")

    lines.append("## 用户资料\n" + (json.dumps(svc.get_profile(), ensure_ascii=False) or "{}"))

    strength = svc.list_strength()[:20]
    if strength:
        def fmt(w, r):
            return f"{w:g}kg×{r}" if w else f"自重×{r}"
        lines.append(
            "## 力量数据（各动作当前工作重量，训练完成后自动更新）\n"
            + "\n".join(
                f"{s['exercise']}: {fmt(s['weight'], s['reps'])}（{s['date']}"
                + (f"，上次 {fmt(s['prev_weight'], s['prev_reps'])}" if s["prev_weight"] is not None else "")
                + (f"，估算1RM {s['best_1rm']:g}kg" if s["best_1rm"] else "")
                + ("，用户录入" if s["source"] == "manual" else "")
                + "）"
                for s in strength
            )
        )
    by_muscle = muscles.sets_by_muscle(stats.sessions_in("week", 0))
    trained = [f"{m} {v['sets']:g}" for m, v in by_muscle.items() if v["sets"] > 0]
    untrained = [m for m in muscles.GROUPS if by_muscle[m]["sets"] == 0]
    if trained:
        week_text = "，".join(trained) + ("；还没练：" + "、".join(untrained) if untrained else "")
    else:
        week_text = "本周还没有训练"
    lines.append("## 本周各肌群训练组数（主要发力肌群计 1 组、辅助计 0.5 组；增肌一般每周 10-20 组）\n" + week_text)
    gear = equipment.describe(svc.get_equipment_ids())
    lines.append("## 可用器材\n" + (gear or "用户还没选择器材，需要时先问清楚在哪练、有什么器材。"))
    weights = svc.weight_history(8)
    if len(weights) > 1:
        lines.append("## 体重变化\n" + ", ".join(f"{w['date']} {w['weight']:g}kg" for w in weights))

    program = svc.get_active_program()
    if program and svc.is_weekly(program):
        type_names = {"strength": "力量日", "cardio": "有氧日", "rest": "休息日"}
        days = []
        for w in svc.week_overview(program):
            ex = "; ".join(f"{e['name']} {e['sets']}x{e['reps']} @{e.get('weight', 0)}kg" for e in program["days"][w["index"]]["exercises"])
            done = "，".join(f"{x['title']}（{'已完成' if x['status'] == 'done' else '进行中'}）" for x in w["sessions"])
            days.append(
                f"[{w['index']}] {w['weekday']} {w['date']}{' ← 今天' if w['is_today'] else ''}"
                f"{'（这一天已取消训练）' if w['cancelled'] else ''} "
                f"{type_names[w['type']]}「{w['name']}」{w['focus']}\n    计划：{ex or '无'}\n    实际：{done or '无'}"
            )
        lines.append(f"## 本周训练计划：{program['name']}\n{program['description']}\n" + "\n".join(days))
    elif program:
        lines.append(f"## 当前训练规划（旧的循环格式，需要改成周计划）：{program['name']}")
    else:
        lines.append("## 训练计划\n还没有。需要先了解用户情况再用 set_program 制定一周计划。")

    recent = svc.recent_days(7)
    if recent:
        lines.append("## 最近 7 天实际训练\n" + "\n".join(
            f"{s['date']} {svc.WEEKDAY_NAMES[date.fromisoformat(s['date']).weekday()]} " + svc.summarize_session(s).split(" ", 1)[1]
            for s in recent
        ))

    session = None
    if thread.startswith("session-"):
        try:
            session = svc.get_session(int(thread.removeprefix("session-")))
        except (svc.NotFound, ValueError):
            session = None
    if session is None:
        session = svc.get_current_session()
    if session and session.get("report_status") == "ready":
        lines.append("## 这次训练的分析报告\n" + svc.get_report(session["id"])["content"])
    if session and session["status"] == "active":
        title = f"## 当前训练（进行中，session_id={session['id']}，{session['date']} 开始）"
        if session["date"] != d.isoformat():
            title += "\n这是之前开始、跨过午夜还没点完成的训练，仍然是同一次训练，不要把它当成今天新的训练"
    elif session:
        # 刚完成的训练会在训练页上再挂十几个小时，可能是昨天的，别让模型当成今天的去改
        title = (f"## {'今天' if session['date'] == d.isoformat() else '之前的训练：'}"
                 f"已完成的训练（session_id={session['id']}，日期 {session['date']}）")
    if session:
        lines.append(title + "\n" + json.dumps(session, ensure_ascii=False, default=svc.json_default))
    if not session or session["status"] != "active":
        lines.append("## 今天还没有进行中的训练\n用户要调整今天的训练时，用 set_today_session 直接安排好今天的具体内容，"
                     "训练页会马上显示；只改周计划的话今天的训练不会变。")

    plan = svc.get_diet_plan()
    lines.append("## 饮食计划\n" + (json.dumps(plan, ensure_ascii=False) if plan else "还没有"))
    since = d - timedelta(days=6)
    meals = svc.meals_between(since.isoformat(), d.isoformat())
    if meals:
        by_day: dict[str, list[dict]] = {}
        for m in meals:
            by_day.setdefault(m["date"], []).append(m)
        blocks = []
        for day, items in sorted(by_day.items(), reverse=True):
            label = {d.isoformat(): "今天", (d - timedelta(days=1)).isoformat(): "昨天"}.get(day, "")
            blocks.append(
                f"{day} 星期{WEEKDAYS[date.fromisoformat(day).weekday()]}{f'（{label}）' if label else ''}"
                f" 合计 {json.dumps(svc.meal_totals(items))}\n"
                + "\n".join(
                    f"  [meal_id={m['id']}] {m['meal']}: {m['description']} "
                    f"({m['calories']:g}kcal, 蛋白{m['protein_g']:g}g 碳水{m['carbs_g']:g}g 脂肪{m['fat_g']:g}g)"
                    for m in items
                )
            )
        lines.append("## 最近 7 天饮食记录（修改 / 删除用 meal_id）\n" + "\n".join(blocks))
    else:
        lines.append("## 最近 7 天饮食记录\n没有")
    base = stats.daily_burn(svc.get_profile())
    if base["value"]:
        lines.append(
            f"## 基础代谢和日常消耗\n基础代谢约 {base['value']} kcal/天（{base['method']}）；"
            f"不训练时一天约消耗 {base['daily']} kcal（× 活动系数 {base['activity_factor']:g}），训练日再加上训练消耗。"
            "App 里的热量缺口按这个口径逐天计算，只算有饮食记录的天。"
        )
    return "\n\n".join(lines)


class QuotaExceeded(Exception):
    """今天的 AI 次数用完了"""


def _complete(messages: list, **kwargs):
    # 所有 AI 请求都经过这里，在这里计数；口令泄露时损失最多是一天的额度。
    # 用 Responses API：gpt-6.1-sol 这类推理模型在 chat/completions 里不能同时推理和调用工具。
    # 对话不存在 OpenAI 那边（store=False），推理内容加密后返回，工具调用的下一轮原样带回去
    if DAILY_LIMIT > 0 and not svc.take_ai_call(DAILY_LIMIT):
        raise QuotaExceeded(f"今天的 {DAILY_LIMIT} 次 AI 调用已经用完，明天再来")
    return client().responses.create(
        model=MODEL, input=messages, store=False, include=["reasoning.encrypted_content"], **kwargs
    )


def _function_calls(resp) -> list:
    return [item for item in resp.output if item.type == "function_call"]


def _call(messages: list, tool: dict) -> dict:
    """强制模型调用 tool，返回调用参数"""
    resp = _complete(messages, tools=[tool], tool_choice={"type": "function", "name": tool["name"]})
    return json.loads(_function_calls(resp)[0].arguments)


# 只读回复的约定：这一轮没有执行任何修改，所以回复里任何一句像是在说「记了 / 存了 / 改了 / 安排好了」的话都不转发，
# 宁可多删也不让用户以为数据改了；其余的建议、解答照常保留，最后由服务端附上一句这一轮的实际结果。
# 这里刻意宽泛：涉及记录、保存、修改、完成的句子整句去掉，而不是只匹配几种说法
_ACK = re.compile(
    r"已|帮你|给你|替你|为你|搞定|好了|弄好|"
    r"记[上下入进好录了]|录入|存[入好下了进]|保存|登记|写[入进好上了]|加[进入上好了]|添加|"
    r"更新|改[好成了掉过]|修改|删|移除|取消|同步|安排[好了上]|调[好整]|换[好成了掉]|替换|完成|标记|打卡|"
    r"\b(?:logged|saved|recorded|updated|added|deleted|removed|cancell?ed|done|scheduled|changed|stored|synced)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]*\n?|\n")
READ_ONLY_FOOTER = "（这一轮没有修改任何数据。）"

EXECUTE_PROMPT = ("计划已确认（见 plan_actions 的结果）。按计划逐项调用工具，参数必须和计划里每一步的 args 完全一致，"
                  "不能做计划以外的修改。工具结果里的 host_check 是服务端核对结果。全部做完后简短回复；"
                  "改了什么由服务端按核对结果告诉用户。")
READ_PROMPT = ("这一轮不修改任何数据，直接回答用户；需要时可以用查询工具。"
               "不要说已经记录、保存、修改、安排了什么，这一轮这些都没有发生；这类说法会被服务端删掉。")


def read_only_reply(text: str) -> tuple[str, bool]:
    """只读回复：去掉所有像是在说数据已经改了的句子，返回 (保留的内容, 是否删过)"""
    kept, dropped = [], False
    for sentence in _SENTENCE.findall(text or ""):
        if _ACK.search(sentence):
            dropped = True
        else:
            kept.append(sentence)
    return "".join(kept).strip(), dropped


def _decide(messages: list) -> agent.Plan:
    """强制模型先给出计划（只读 / 先问清楚 / 修改，以及每一步改什么）。
    这一步的输出（含推理）和对应的 function_call_output 原样留在对话里"""
    messages.append({"role": "system", "content": agent.PLAN_PROMPT})
    # 其他工具也带上（但只能调用 plan_actions）：模型要看到每个工具的字段和类型，计划里的 args 才能通过校验
    resp = _complete(messages, tools=[agent.plan_tool(MUTATING_TOOLS), *TOOLS],
                     tool_choice={"type": "function", "name": "plan_actions"})
    messages.extend(resp.output)
    calls = _function_calls(resp)
    plan_call = next((c for c in calls if c.name == "plan_actions"), None)
    plan = agent.parse_plan(plan_call.arguments if plan_call else None, MUTATING_SCHEMAS)
    answered = set()
    for c in calls:
        if c.call_id in answered:
            continue
        answered.add(c.call_id)
        out = ({"mode": plan.mode, "actions": [a.receipt() for a in plan.actions], "notes": plan.notes}
               if c is plan_call else {"error": "这一步只能调用 plan_actions，没有执行"})
        messages.append({"type": "function_call_output", "call_id": c.call_id,
                         "output": json.dumps(out, ensure_ascii=False)})
    return plan


def chat(thread: str, user_message: str) -> dict:
    """计划 → 执行 → 回读核对。回复里改了什么以服务端核对的结果为准，不以模型的说法为准"""
    day = svc.today()
    history = svc.chat_history(thread, limit=30, day=day)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "system", "content": build_context(thread)},
        *({"role": m["role"], "content": m["content"]} for m in history),
        {"role": "user", "content": user_message},
    ]

    plan = _decide(messages)  # 这一步出错直接抛出：还没有改任何数据
    ex = agent.Executor(plan, _run_tool, set(TOOLS_BY_NAME))
    text, interrupted, exhausted = "", False, False
    if plan.mode == "clarify" and plan.question:
        text = plan.question
    else:
        messages.append({"role": "system", "content": EXECUTE_PROMPT if plan.mode == "mutate" else READ_PROMPT})
        allowed = ex.allowed_tools()
        tools = [t for t in TOOLS if t["name"] in allowed]
        nudged = False
        try:
            for i in range(MAX_TOOL_ROUNDS):
                # 最后一轮不再给工具调用，让模型按已经执行的结果回复
                last = i == MAX_TOOL_ROUNDS - 1
                resp = _complete(messages, tools=tools, tool_choice="none" if last else "auto")
                calls = _function_calls(resp)
                # 推理、工具调用这些输出原样带回下一轮：推理模型接着上一步的推理继续
                messages.extend(resp.output)
                if not calls:
                    output = getattr(resp, "output_text", "")
                    text = output.strip() if isinstance(output, str) else ""
                    pending = ex.pending()
                    if pending and not last and not nudged:
                        # 计划里还有没做完的：提醒一次，让模型补上工具调用或说明原因
                        nudged = True
                        messages.append({"role": "system", "content": (
                            "计划里还有这些修改没有完成：" + "；".join(a.label() for a in pending)
                            + "。现在调用对应的工具执行；确实做不了的，回复里说明原因。")})
                        continue
                    break
                if last:
                    exhausted = True
                    break
                messages.extend(ex.handle(calls))
        except Exception as e:
            # 已经改了数据之后 AI 再出错（额度用完、网络）：不能报一个笼统的失败让用户以为什么都没改
            if not ex.has_effects():
                raise
            interrupted = True
            log.warning("chat interrupted after applying changes: %s", type(e).__name__)

    ex.finish()
    status = ex.status()
    if plan.mode == "mutate":
        # 改了什么只由服务端核对结果生成，不保留模型自己说的「已经改好了」
        reply = ex.report()
        if interrupted:
            reply += "\n\n（AI 后面的回复失败了，上面是服务端核对过的实际结果。）"
        elif exhausted:
            reply += "\n\n（这次要做的步骤太多，没能全部完成。）"
        if ex.rejected:
            reply += f"\n\n（有 {len(ex.rejected)} 个计划外或和计划不一致的修改请求被拦下，没有执行。）"
    elif {"unclear_action", "too_many_actions"} & set(plan.notes):
        reply = plan.question  # 服务端写的问题
    else:
        # 只读 / 模型提出的问题：任何像是「已经改了」的句子都不转发，结尾由服务端说明这一轮没有改数据
        kept, dropped = read_only_reply(plan.question if plan.mode == "clarify" and plan.question else text)
        parts = [kept] if kept else []
        if not kept and not dropped:
            parts.append("（这次没能得到回复，请再说一次。）")
        footer = READ_ONLY_FOOTER
        if any(n.startswith("dropped_template") for n in plan.notes):
            footer += "修改每周的训练计划模板需要你明确说以后每周都这样；只改某一天的话告诉我是哪一天。"
        elif dropped or ex.rejected or plan.notes:
            footer += "如果需要改，请具体说一下要改哪一项、改成什么。"
        reply = "\n\n".join(parts + [footer])

    svc.add_chat_message(thread, "user", user_message, day=day)
    svc.add_chat_message(thread, "assistant", reply, day=day)
    return {
        "reply": reply,
        "changed": ex.changed(),
        "execution_status": status,
        "interrupted": interrupted,
        "actions": ex.receipts(),
        "rejected": ex.rejected,
    }


# 「上肢A」「上肢A（胸）」「下肢 2」「Day1」这类编号式名称
_NUMBERED_NAME = re.compile(r"[\u4e00-\u9fff]\s*[A-Za-z0-9一二三四五六七]\s*(?:[（(]|$)|^day\s*\d", re.IGNORECASE)

DEFAULT_WARMUP = {
    "name": "热身：低强度有氧 + 动态拉伸",
    "kind": "warmup",
    "sets": 1,
    "reps": "8分钟",
    "weight": 0,
    "notes": "椭圆机或快走 5 分钟，再做针对今天训练部位的动态拉伸",
}


def rename_numbered_days(program: dict) -> dict:
    """计划里有「上肢A」这类编号式名称时，让 AI 把这几天改成描述性名称（其他天不动）"""
    targets = [i for i, d in enumerate(program["days"]) if _NUMBERED_NAME.search(d["name"])]
    if not targets:
        return program
    days = [{"name": program["days"][i]["name"], "focus": program["days"][i].get("focus", ""),
             "exercises": [e["name"] for e in program["days"][i]["exercises"]]} for i in targets]
    others = [d["name"] for i, d in enumerate(program["days"]) if i not in targets]
    tool = _tool(
        "rename_days",
        "按顺序给出这几天的新名称",
        {"names": {"type": "array", "items": {"type": "string"}}},
        ["names"],
    )
    try:
        names = _call(
            [
                {"role": "system", "content": "给训练日起名：用中文写清楚练什么，让人看名字就知道训练体系，"
                                              "例如「上肢（胸+三头）」「上肢（背+二头）」「下肢（臀+腿后侧）」。"
                                              "不要用 A/B、1/2 这类编号；这几天之间、以及和其他天的名称不要重复。"},
                {"role": "user", "content": f"需要改名的几天：{json.dumps(days, ensure_ascii=False)}\n"
                                            f"其他天的名称：{json.dumps(others, ensure_ascii=False)}"},
            ],
            tool,
        )["names"]
    except Exception as e:
        log.warning("renaming program days failed: %s", e)
        return program
    if len(names) != len(targets):
        return program
    for i, name in zip(targets, names):
        if name and name != program["days"][i]["name"]:
            program = svc.update_program_day(i, {**program["days"][i], "name": name})
    return program


def ensure_weekly_program(program: dict | None) -> dict | None:
    """旧的循环规划（按顺序轮换的几天）一次性转成一周 7 天的计划；AI 不可用时按固定规则转换"""
    if not program or svc.is_weekly(program):
        return program
    old = [{"name": d["name"], "focus": d.get("focus", ""), "exercises": d["exercises"]} for d in program["days"]]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "system", "content": build_context("coach")},
        {"role": "user", "content": (
            "现在的训练规划是旧的循环格式（每次训练按顺序用下一天，没有休息和有氧安排），需要改成一周 7 天的计划。"
            "保留原来力量日的内容和动作（重量按力量数据更新），按周一到周日排开，补上有氧日和休息日，"
            "参考用户每周能练的天数和最近几天实际练了什么（例如最近连续练了上肢，本周接下来先安排下肢）。"
            f"原规划「{program['name']}」：{json.dumps(old, ensure_ascii=False)}\n调用 set_program。"
        )},
    ]
    try:
        args = _call(messages, TOOLS_BY_NAME["set_program"])
        return svc.set_program(args["name"], args.get("description", ""), args["days"])
    except Exception as e:
        log.warning("converting program to weekly failed, using fixed layout: %s", e)
        return svc.set_program(program["name"], program["description"], _fixed_week(program["days"]))


def _fixed_week(days: list[dict]) -> list[dict]:
    """不用 AI 的兜底：力量日放周一、二、四、五，周三和周六有氧，周日休息"""
    strength = [d for d in days if any(svc.infer_kind(e["name"]) == "strength" for e in d["exercises"])] or days
    cardio_day = {
        "name": "有氧（中低强度）", "type": "cardio", "focus": "恢复和消耗，心率保持在能说短句的强度",
        "exercises": [
            {"name": "椭圆机慢速 + 动态拉伸", "kind": "warmup", "sets": 1, "reps": "8分钟", "weight": 0},
            {"name": "椭圆机", "kind": "cardio", "sets": 1, "reps": "35分钟", "weight": 0},
            {"name": "平板支撑", "kind": "core", "sets": 3, "reps": "45秒", "weight": 0},
        ],
    }
    rest_day = {"name": "休息", "type": "rest", "focus": "完全休息：拉伸 10 分钟、散步、睡够 7-8 小时", "exercises": []}
    slots = [0, 1, 3, 4]
    week = []
    for i in range(7):
        if i in slots and slots.index(i) < len(strength):
            d = strength[slots.index(i)]
            week.append({"name": d["name"], "type": "strength", "focus": d.get("focus", ""), "exercises": d["exercises"]})
        elif i == 6:
            week.append(rest_day)
        else:
            week.append(cardio_day)
    return week


def plan_today() -> dict:
    """按周计划里今天的安排 + 最近几天的实际情况，让 AI 生成今天的具体训练。"""
    program = ensure_weekly_program(svc.get_active_program())
    if not program:
        raise svc.NotFound("还没有训练计划，先去「教练」和 AI 聊聊你的情况，让它制定一周计划。")
    program = rename_numbered_days(program)
    idx = svc.today_index()
    day = program["days"][idx]
    numbered = bool(_NUMBERED_NAME.search(day["name"]))

    history = {e["name"]: svc.exercise_history(e["name"], 3) for e in day["exercises"]}
    # 今天已经练完一次了（再点开始 = 加练）：不再重复今天计划的肌群
    done_today = [s["title"] for s in svc.week_overview(program)[idx]["sessions"] if s["status"] == "done"]
    extra = bool(done_today)
    # 用户点「开始」之前可能已经和教练说过今天想怎么练，这些话要带上，否则 AI 只按计划模板安排
    talk = svc.chat_history("coach", limit=20, day=svc.today())
    if extra:
        task = (f"今天已经练过「{'、'.join(done_today)}」了，这是加练。不要重复今天已经练过的肌群，"
                "安排热身 + 中低强度有氧 20-30 分钟 + 核心；如果用户在对话里提过想补练的部位，可以少量安排，在 notes 里说明。"
                "title 用「加练：…」的形式。")
    elif day["type"] == "rest":
        task = ("今天在周计划里是休息日，但用户还是想练。安排一次轻松的训练：热身 + 中低强度有氧 20-30 分钟 + 核心，"
                "不安排力量动作；如果最近几天有漏练的部位、而且用户状态好，也可以安排少量补练，在 notes 里说明。")
    elif day["type"] == "cardio":
        task = "今天是有氧日：按「热身 → 有氧 → 核心」安排，不安排力量动作。"
    else:
        task = ("今天是力量日：按「热身 → 力量 → 核心 → 有氧」完整安排，模板里缺的部分要补上。"
                "根据力量数据里的当前工作重量和渐进超负荷原则确定每个动作的重量、组数、次数。")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "system", "content": build_context("coach")},
        {
            "role": "user",
            "content": (
                f"安排今天（{svc.WEEKDAY_NAMES[idx]}）的训练。周计划里今天是「{day['name']}」。\n"
                f"计划内容：{json.dumps(day, ensure_ascii=False)}\n"
                f"这些动作的历史：{json.dumps(history, ensure_ascii=False)}\n"
                + ("用户今天和教练的对话（说了今天想怎么练、身体状态的，以用户说的为准）：\n"
                   + "\n".join(f"{m['role']}: {m['content']}" for m in talk) + "\n" if talk else "")
                + f"{task}\n"
                "先看「最近 7 天实际训练」：如果最近已经练过今天计划的主要肌群、漏练了其他部位，或者训练强度连续偏高，"
                "就合理调整今天的内容，并在 notes 里说明调整原因。每个动作标明 kind。"
                + ("计划里的名称是编号式的，title 请改成能看出训练内容的名称，例如「上肢（胸+三头）」。" if numbered else "")
                + f"day_index 填 {idx}，调用 set_today_session。"
            ),
        },
    ]
    try:
        args = _call(messages, TOOLS_BY_NAME["set_today_session"])
        exercises, notes = args["exercises"], args.get("notes", "")
        title = args.get("title") or day["name"]
    except Exception as e:  # AI 不可用时直接用计划模板，保证能练
        log.warning("AI planning failed, falling back to template: %s", e)
        reason = "今天的 AI 次数已用完" if isinstance(e, QuotaExceeded) else "AI 暂不可用"
        exercises, notes, title = day["exercises"], f"（{reason}，按计划模板安排）", day["name"]
        if not exercises or extra:
            exercises, title = _fixed_week([])[2]["exercises"], ("加练：" if extra else "") + "有氧（中低强度）"

    # 保证有热身，并按热身 → 力量 → 核心 → 有氧排序
    if not any(svc.infer_kind(e["name"]) == "warmup" or e.get("kind") == "warmup" for e in exercises):
        exercises = [DEFAULT_WARMUP] + list(exercises)
    order = {k: i for i, k in enumerate(svc.KINDS)}
    exercises = sorted(exercises, key=lambda e: order[e.get("kind") if e.get("kind") in order else svc.infer_kind(e["name"])])

    if numbered and not extra and title != day["name"] and not _NUMBERED_NAME.search(title):
        svc.update_program_day(idx, {**day, "name": title})

    # 只有点「开始训练」会走到这里，是明确要练今天：建训练和清掉今天的取消标记在同一个事务里
    return svc.create_session(svc.clean_day_name(title), exercises, program["id"], idx, notes, restore=True)


# ---------- 训练报告 ----------

REPORT_PROMPT = """你是用户的私人健身教练，刚看完用户今天的训练记录，写一份训练分析报告。用户会在拉伸时阅读。

要求：
- 用中文，像教练当面复盘，具体、有数据，不说空话
- 按这几部分写，每部分用 **加粗小标题** 开头，内容用简短的「- 」列表：
  **一句话总结**、**完成情况**（完成率、总容量、时长、消耗，和上次比）、**亮点**、**需要注意**（没完成的组、RPE 偏高、训练中的不适反馈、动作问题）、**下次怎么练**（具体到动作和重量，重量可以精确到 0.25kg）、**恢复建议**（拉伸重点、蛋白质和睡眠）
- 不要用 # 标题、表格和分隔线
- 不要编造记录里没有的数据"""


def generate_report(session_id: int) -> str:
    """生成并保存训练报告；失败时状态记为 failed。"""
    session = svc.get_session(session_id)
    svc.set_report(session_id, "pending")
    week = muscles.sets_by_muscle(stats.sessions_in("week", 0))
    previous = {
        ex["name"]: svc.exercise_history(ex["name"], 2)
        for ex in session["exercises"] if ex.get("kind") not in svc.TIMED_KINDS
    }
    strength = {s["exercise"]: s for s in svc.list_strength()}
    chat = svc.chat_history(f"session-{session_id}", limit=40)
    payload = {
        "训练": {
            "日期": session["date"], "名称": session["title"], "状态": session["status"],
            "时长分钟": session["minutes"], "消耗kcal": session.get("calories"),
            "教练安排的说明": session["notes"],
        },
        "动作": [
            {
                "名称": ex["name"], "类型": ex.get("kind"),
                "目标": f"{ex['target_sets']}组 × {ex['target_reps']} @ {ex['target_weight']:g}kg",
                "实际": [f"{st['weight']:g}kg×{st['reps']}" + (f" RPE{st['rpe']:g}" if st.get("rpe") else "")
                         for st in ex["sets"]] or "未做",
                "力量数据": ({k: strength[ex["name"]][k] for k in ("weight", "reps", "prev_weight", "prev_reps")}
                             if ex["name"] in strength else None),
            }
            for ex in session["exercises"]
        ],
        "这些动作之前的记录": previous,
        "本周各肌群组数": {m: v["sets"] for m, v in week.items() if v["sets"]},
        "训练中和教练的对话": [f"{m['role']}: {m['content']}" for m in chat],
        "用户资料": svc.get_profile(),
    }
    try:
        resp = _complete([
            {"role": "system", "content": REPORT_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=svc.json_default)},
        ])
        content = resp.output_text.strip()
        if not content:
            raise ValueError("AI 没有返回内容")
        svc.set_report(session_id, "ready", content)
        return content
    except Exception as e:
        log.warning("report generation failed: %s", e)
        svc.set_report(session_id, "failed")
        raise


# ---------- 训练消耗估算 ----------

CALORIE_TOOL = _tool(
    "record_calories",
    "记录每次训练估算的消耗热量",
    {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "session_id": {"type": "integer"},
                    "calories": {"type": "number", "description": "整次训练的总消耗，kcal"},
                },
                "required": ["session_id", "calories"],
            },
        }
    },
    ["items"],
)


def _fallback_calories(session: dict, weight_kg: float) -> float:
    """AI 不可用时的粗略估算：力量训练约 5 MET"""
    return 5.0 * weight_kg * (session.get("minutes") or 0) / 60


def ensure_calories(sessions: list[dict]) -> None:
    """给已完成、还没有热量估算的训练补上 AI 估算值（直接改写传入的 dict，并保存）。"""
    missing = [s for s in sessions if s["status"] == "done" and s.get("calories") is None and s["exercises"]]
    if not missing:
        return
    profile = svc.get_profile()
    weight = svc._to_float(profile.get("weight_kg")) or 70.0
    payload = [
        {
            "session_id": s["id"],
            "title": s["title"],
            "minutes": s["minutes"],
            "exercises": [
                {"name": ex["name"], "kind": ex.get("kind"),
                 "sets": [f"{st['reps']}分钟" if ex.get("kind") in svc.TIMED_KINDS
                          else f"{st['weight']:g}kg x {st['reps']}" for st in ex["sets"]]}
                for ex in s["exercises"] if ex["sets"]
            ],
        }
        for s in missing[:20]
    ]
    person = {k: profile.get(k) for k in ("sex", "age", "height_cm", "weight_kg")}
    messages = [
        {
            "role": "system",
            "content": "你是运动生理学助手。根据用户身体数据和每次力量训练的内容（动作类型、组数、次数、重量）"
                       "以及训练时长（含组间休息），估算整次训练的能量消耗（kcal）。复合动作和大重量消耗更高。"
                       "给出合理的整数，调用 record_calories。",
        },
        {
            "role": "user",
            "content": f"用户：{json.dumps(person, ensure_ascii=False)}\n训练：{json.dumps(payload, ensure_ascii=False)}",
        },
    ]
    estimates: dict[int, float] = {}
    try:
        args = _call(messages, CALORIE_TOOL)
        estimates = {int(i["session_id"]): float(i["calories"]) for i in args["items"]}
    except Exception as e:
        log.warning("calorie estimation failed: %s", e)

    for s in missing:
        if s["id"] in estimates and estimates[s["id"]] > 0:
            s["calories"] = round(estimates[s["id"]])
            svc.set_session_calories(s["id"], s["calories"])
        else:
            # 不保存，下次 AI 可用时再估算
            s["calories"] = round(_fallback_calories(s, weight))


# ---------- 动作肌群分类 ----------

def classify_muscles(names: list[str]) -> dict[str, tuple[str, list[str]]]:
    """规则认不出的动作名称交给 AI 判断主要 / 辅助肌群；失败时返回空，调用方会按「其他」处理。"""
    from .muscles import GROUPS
    tool = _tool(
        "record_muscles",
        "记录每个动作的主要发力肌群和辅助肌群",
        {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "exercise": {"type": "string"},
                        "primary": {"type": "string", "enum": GROUPS + ["其他"]},
                        "secondary": {"type": "array", "items": {"type": "string", "enum": GROUPS}},
                    },
                    "required": ["exercise", "primary", "secondary"],
                },
            }
        },
        ["items"],
    )
    messages = [
        {"role": "system", "content": "你是力量训练专家。判断每个训练动作的主要发力肌群（一个）和辅助肌群（0-2 个）。"
                                      "有氧、全身性或无法判断的动作 primary 填「其他」。调用 record_muscles。"},
        {"role": "user", "content": json.dumps(names, ensure_ascii=False)},
    ]
    try:
        items = _call(messages, tool)["items"]
        return {i["exercise"]: (i["primary"], list(i.get("secondary") or [])[:2]) for i in items if i["exercise"] in names}
    except Exception as e:
        log.warning("muscle classification failed: %s", e)
        return {}


# ---------- 动作指导 ----------

def match_exercise(name: str, photo_catalog: str, ref_catalog: str) -> tuple[int | None, int | None]:
    """在两个英文目录里分别找出和这个动作一样的一项，返回 (目录 A 编号, 目录 B 编号)；没有足够接近的是 None。
    目录 A 是 free-exercise-db（有真人示意图），目录 B 是 exercises-dataset（器械类更全，用来参考做法和肌群）。
    两个目录放在固定的系统消息开头，动作名放在最后，重复调用时能命中提示词缓存"""
    tool = _tool(
        "choose",
        "给出两个目录里各自最匹配的编号",
        {
            "photo_index": {"type": "integer", "description": "目录 A 里的编号；没有同一个动作（或几乎一样的变式）时填 -1"},
            "ref_index": {"type": "integer", "description": "目录 B 里的编号；没有同一个动作（或几乎一样的变式）时填 -1"},
            "reason": {"type": "string"},
        },
        ["photo_index", "ref_index"],
    )
    messages = [
        {"role": "system", "content": "下面是两个英文健身动作目录（编号|名称|器械）。用户给出一个中文动作名称，"
                                      "在两个目录里分别找出同一个动作：目录 A 用来给用户看真人示意图，目录 B 用来参考做法和发力肌群。"
                                      "两个目录各自独立判断，判断顺序："
                                      "1) 动作模式必须一样（推 / 拉的方向、髋铰链还是深蹲、单关节还是多关节）；"
                                      "2) 在动作模式一样的里面，优先选器械也一样的；器械一样的没有时，可以选器械不同但动作一样的"
                                      "（例如「绳索罗马尼亚硬拉」选 Romanian Deadlift，不能选 Cable Deadlifts，因为那是传统硬拉）。"
                                      "例子：「坐姿推胸机」→ Machine Bench Press，「高位下拉」→ Wide-Grip Lat Pulldown，「椭圆机」→ Elliptical Trainer。"
                                      "中文名称包含好几个动作（例如热身组合）时，选其中主要的那个。"
                                      "目录里没有动作模式一样的，返回 -1，不要选只是练同一块肌肉的其他动作。\n\n"
                                      "目录 A：\n" + photo_catalog + "\n\n目录 B：\n" + ref_catalog},
        {"role": "user", "content": name},
    ]
    args = _call(messages, tool)

    def index(key: str) -> int | None:
        value = int(args.get(key, -1))
        return value if value >= 0 else None

    return index("photo_index"), index("ref_index")


GUIDE_TOOL = _tool(
    "write_guide",
    "写动作指导",
    {
        "muscles": {"type": "string", "description": "目标肌群，例如「胸大肌（主要）、三角肌前束、肱三头肌」"},
        "setup": {"type": "string", "description": "开始前的准备：器械调节、站位 / 坐姿、握法，一两句"},
        "steps": {"type": "array", "items": {"type": "string"}, "description": "动作步骤，3-6 步，每步一句"},
        "key_points": {"type": "array", "items": {"type": "string"}, "description": "发力要点，2-4 条"},
        "mistakes": {"type": "array", "items": {"type": "string"}, "description": "常见错误和纠正方法，2-4 条"},
        "breathing": {"type": "string", "description": "呼吸方式，一句；有氧写强度建议"},
    },
    ["muscles", "setup", "steps", "key_points", "mistakes", "breathing"],
)


def write_exercise_guide(name: str, source: dict | None, ref: dict | None = None) -> dict:
    """用中文写动作指导；参考两个数据集里匹配到的英文说明（source 和 App 里的真人示意图是同一个动作）"""
    gear = equipment.describe(svc.get_equipment_ids()).replace("\n", "；") or "未填写"
    parts = []
    if source:
        parts.append(
            f"参考资料 1（和 App 里显示的真人示意图是同一个动作）：{source['name']}\n"
            f"主要肌群：{', '.join(source['primary'])}；辅助：{', '.join(source['secondary']) or '无'}\n"
            + "\n".join(f"- {line}" for line in source["instructions"])
        )
    if ref:
        parts.append(
            f"参考资料 {len(parts) + 1}：{ref['name']}（器械：{ref['equipment']}）\n"
            f"目标肌群：{ref['target']}；辅助：{', '.join(ref['secondary']) or '无'}\n"
            + "\n".join(f"- {line}" for line in ref["steps"])
        )
    reference = "\n\n".join(parts) if parts else "没有对应的参考资料，按标准做法写。"
    messages = [
        {"role": "system", "content": "你是经验丰富的健身教练，给在健身房自己训练的用户写动作说明。用中文，准确、具体、简洁，"
                                      "每条一句话，不要写空话；不要用 Markdown 符号。"
                                      "按用户给的动作名称写（器械和做法以它为准）。参考资料只用来保证动作模式和发力肌群准确，"
                                      "它的器械可能和用户的不同，某台器械特有的细节（例如辅助踏板）不要照搬，写通用的调节方法。"
                                      "同一个动作有几种器械版本时（例如辅助引体可以用弹力带或辅助引体机），按用户能用的器材写。"
                                      "目标肌群按这个动作真正的主要发力肌群写。"
                                      "两份参考资料有出入时，以和示意图一致的参考资料 1 为准，免得文字和图片对不上。"},
        {"role": "user", "content": f"动作：{name}\n用户能用的器材：{gear}\n{reference}"},
    ]
    args = _call(messages, GUIDE_TOOL)
    return {k: args.get(k) for k in ("muscles", "setup", "steps", "key_points", "mistakes", "breathing")}
