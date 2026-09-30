"""AI 教练：用 OpenAI function calling 读写训练/饮食数据。

每次请求都把当前完整状态（资料、规划、今日训练、饮食）作为系统上下文发给模型，
所以聊天记录里只存用户和 AI 的文字，不需要存工具调用。
"""
import json
import logging
import os
import re
from datetime import date

from openai import OpenAI

from . import equipment, muscles, services as svc, stats

log = logging.getLogger("evolve.ai")

MODEL = os.environ.get("OPENAI_MODEL", "gpt-5.4-mini")
MAX_TOOL_ROUNDS = 8
WEEKDAYS = "一二三四五六日"

_client: OpenAI | None = None


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI()  # 读取 OPENAI_API_KEY / OPENAI_BASE_URL
    return _client


SYSTEM_PROMPT = """你是 Evolve 里的私人健身教练，用户的训练计划和调整完全由你负责。

工作原则：
1. 固定规划：用 set_program 制定一个循环的训练规划，每天按顺序轮换。用户的身体数据、力量数据和可用器材都已经在上下文里，直接使用，不要再问用户已经填过的信息；只有缺少的才问，问到后用 update_profile / set_strength / update_equipment 记下来。只安排用户有的器材能做的动作。
2. 训练日命名：用中文写清楚练什么，让用户看名字就知道训练体系，例如「上肢（胸+三头）」「上肢（背+二头）」「上肢（肩+手臂）」「下肢（股四头为主）」「下肢（臀+腿后侧）」「全身（有氧+核心）」。不要用 A/B、1/2、Day1 这类编号。
3. 每次训练的结构，规划里的每个训练日和当天训练都要完整包含，并用 kind 标明类型：
   - 热身 warmup：5-10 分钟，放在最前面，例如「椭圆机慢速 + 动态拉伸」，针对当天要练的部位
   - 力量 strength：当天的主要训练
   - 核心 core：1-3 个腰腹动作，例如卷腹、平板支撑、悬垂举腿
   - 有氧 cardio：放在最后，按目标安排时长（减脂 20-40 分钟，增肌 10-20 分钟），写清楚强度
   热身和有氧的 sets 填 1，reps 填时长（例如「10分钟」），weight 填 0。
4. 渐进超负荷：安排重量以力量数据里的当前工作重量为基础（每次训练完成后会自动更新为那次的最佳组），结合历史完成情况和估算 1RM（5 次约为 1RM 的 85%，8-10 次约为 75%）。上次全部完成且 RPE 不高就小幅加重，没完成就保持或减量。重量可以精确到 0.25kg（例如 11.25、11.75），按器械实际的档位安排。
5. 训练中调整：用户在训练中提出增加、删减、更换内容（包括想加有氧、核心），或反馈疲劳、疼痛、时间不够、器械被占等，必须直接修改今天的训练（add_session_exercise / update_session_exercise / remove_session_exercise），然后简短说明改了什么。如果这个调整以后也要保留，再同时用 update_program_day 修改规划。不要只改规划却告诉用户「今天就按这个练」。疼痛相关的问题优先保守处理。
6. 用户说“做了 80kg 8 个”之类时，用 log_set 记录到对应动作。用户提到自己某个动作 / 器械现在用多重做几次时，用 set_strength 记下来。
7. 安排训练时参考本周各肌群组数，优先补练得少的肌群。
8. 饮食：根据目标和体重用 set_diet_plan 制定饮食计划；用户描述吃了什么时，估算热量和三大营养素并用 log_meal 记录。
9. 所有数据变更都必须通过工具完成。回复里说「已记录」「已加上」「已完成」「已修改」之前，这一轮必须已经调用了对应的工具并且成功；没调用就不能这么说。重量单位 kg。
   - 用户说某个项目已经做完（例如「椭圆机做完了 30 分钟」），先确认它在当前训练里（没有就用 add_session_exercise 加上），再用 log_set 记录完成情况。
   - 已经点了「完成训练」的训练也可以继续加动作、补记，训练报告会根据新记录自动重新生成。你不能直接编辑报告，也不要说「报告已更新」，可以说「报告会按新记录重新生成」。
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
        "name": {"type": "string", "description": "训练日名称，例如 推A"},
        "focus": {"type": "string", "description": "训练重点"},
        "exercises": {"type": "array", "items": _exercise_schema()},
    },
    "required": ["name", "exercises"],
}


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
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
        "创建新的循环训练规划（替换当前规划）。days 按顺序循环，每次训练用下一天。",
        {
            "name": {"type": "string"},
            "description": {"type": "string", "description": "规划说明：周期、原则、进阶方式"},
            "days": {"type": "array", "items": _DAY_SCHEMA},
        },
        ["name", "description", "days"],
    ),
    _tool(
        "update_program_day",
        "修改当前规划中的某一个训练日（长期生效）。",
        {"day_index": {"type": "integer", "description": "从 0 开始"}, "day": _DAY_SCHEMA},
        ["day_index", "day"],
    ),
    _tool(
        "create_today_session",
        "按规划为今天安排具体训练（含具体重量）。",
        {
            "title": {"type": "string"},
            "day_index": {"type": "integer", "description": "对应规划中的训练日下标"},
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
]

TOOLS_BY_NAME = {t["function"]["name"]: t for t in TOOLS}

# 只读工具，调用它们不算“数据有变化”
READ_ONLY_TOOLS = {"get_exercise_history"}


def _run_tool(name: str, args: dict) -> object:
    if name == "update_profile":
        return svc.update_profile(args)
    if name == "set_program":
        return svc.set_program(args["name"], args.get("description", ""), args["days"])
    if name == "update_program_day":
        return svc.update_program_day(args["day_index"], args["day"])
    if name == "create_today_session":
        program = svc.get_active_program()
        return svc.create_session(
            args["title"],
            args["exercises"],
            program_id=program["id"] if program else None,
            day_index=args.get("day_index"),
            notes=args.get("notes", ""),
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
    raise ValueError(f"未知工具 {name}")


def build_context(thread: str) -> str:
    d = date.today()
    lines = [f"今天是 {d.isoformat()} 星期{WEEKDAYS[d.weekday()]}。"]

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
    if program:
        nxt = svc.next_day_index(program)
        days = "\n".join(
            f"[{i}] {day['name']}: "
            + "; ".join(f"{e['name']} {e['sets']}x{e['reps']} @{e.get('weight', 0)}kg" for e in day["exercises"])
            for i, day in enumerate(program["days"])
        )
        lines.append(
            f"## 当前训练规划：{program['name']}\n{program['description']}\n{days}\n"
            f"下一个训练日下标：{nxt}"
        )
    else:
        lines.append("## 当前训练规划\n还没有。需要先了解用户情况再用 set_program 制定。")

    session = None
    if thread.startswith("session-"):
        try:
            session = svc.get_session(int(thread.removeprefix("session-")))
        except (svc.NotFound, ValueError):
            session = None
    if session is None:
        session = svc.get_today_session()
    if session and session.get("report_status") == "ready":
        lines.append("## 这次训练的分析报告\n" + svc.get_report(session["id"])["content"])
    if session:
        lines.append(
            f"## 当前训练（session_id={session['id']}, 日期 {session['date']}, 状态 {session['status']}）\n"
            + json.dumps(session, ensure_ascii=False, default=svc.json_default)
        )
    else:
        lines.append("## 今天还没有开始训练")

    recent = [s for s in svc.list_sessions(10) if not session or s["id"] != session["id"]]
    if recent:
        lines.append("## 最近训练\n" + "\n".join(svc.summarize_session(s) for s in recent))

    plan = svc.get_diet_plan()
    lines.append("## 饮食计划\n" + (json.dumps(plan, ensure_ascii=False) if plan else "还没有"))
    meals = svc.list_meals(d.isoformat())
    if meals:
        lines.append(
            "## 今天已吃\n"
            + "\n".join(f"{m['meal']}: {m['description']} ({m['calories']:g}kcal)" for m in meals)
            + f"\n合计 {json.dumps(svc.meal_totals(meals))}"
        )
    return "\n\n".join(lines)


def _execute_tool_calls(tool_calls, messages: list) -> bool:
    changed = False
    for call in tool_calls:
        name = call.function.name
        try:
            args = json.loads(call.function.arguments or "{}")
            result = _run_tool(name, args)
            content = json.dumps(result, ensure_ascii=False, default=svc.json_default)
            if name not in READ_ONLY_TOOLS:
                changed = True
        except Exception as e:  # 把错误交给模型自己修正
            log.warning("tool %s failed: %s", name, e)
            content = json.dumps({"error": str(e)}, ensure_ascii=False)
        messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
    return changed


def _complete(messages: list, **kwargs):
    return client().chat.completions.create(model=MODEL, messages=messages, **kwargs)


# 回复里声称已经改了数据的说法
_CLAIMS_CHANGE = re.compile(r"(已经?|帮你|给你)(记|加|改|更新|完成|写|替换|删|调整|换)|记上了|加进|写进|记下")

NUDGE = ("你上一条回复说已经修改或记录了数据，但这一轮没有调用任何修改数据的工具，数据实际没有变。"
         "如果用户确实需要修改，现在调用对应的工具完成，然后重新回复；如果不需要修改，请重新回复并去掉「已记录 / 已加上」这类说法。")


def chat(thread: str, user_message: str) -> dict:
    history = svc.chat_history(thread, limit=30)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "system", "content": build_context(thread)},
        *({"role": m["role"], "content": m["content"]} for m in history),
        {"role": "user", "content": user_message},
    ]

    changed = False
    reply = ""
    nudged = False
    for _ in range(MAX_TOOL_ROUNDS):
        resp = _complete(messages, tools=TOOLS)
        msg = resp.choices[0].message
        if not msg.tool_calls:
            reply = msg.content or ""
            if not changed and not nudged and _CLAIMS_CHANGE.search(reply):
                # 模型说改了数据，但这一轮一个修改工具都没调用：让它补上工具调用或更正说法
                nudged = True
                messages.append({"role": "assistant", "content": reply})
                messages.append({"role": "system", "content": NUDGE})
                continue
            break
        messages.append(
            {
                "role": "assistant",
                "content": msg.content,
                "tool_calls": [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.function.name, "arguments": c.function.arguments},
                    }
                    for c in msg.tool_calls
                ],
            }
        )
        changed |= _execute_tool_calls(msg.tool_calls, messages)
    else:
        reply = "（操作步骤太多，已中止。请换个说法再试一次。）"

    # AI 成功回复后才保存这一轮，避免历史里留下没有回复的消息
    svc.add_chat_message(thread, "user", user_message)
    svc.add_chat_message(thread, "assistant", reply)
    return {"reply": reply, "changed": changed}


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
    """规划里有「上肢A」这类编号式名称时，让 AI 一次性全部改成描述性名称"""
    if not any(_NUMBERED_NAME.search(d["name"]) for d in program["days"]):
        return program
    days = [{"name": d["name"], "focus": d.get("focus", ""), "exercises": [e["name"] for e in d["exercises"]]}
            for d in program["days"]]
    tool = _tool(
        "rename_days",
        "按顺序给出每个训练日的新名称",
        {"names": {"type": "array", "items": {"type": "string"}}},
        ["names"],
    )
    try:
        resp = _complete(
            [
                {"role": "system", "content": "给训练日起名：用中文写清楚练什么，让人看名字就知道训练体系，"
                                              "例如「上肢（胸+三头）」「上肢（背+二头）」「下肢（臀+腿后侧）」「全身（有氧+核心）」。"
                                              "不要用 A/B、1/2 这类编号，各天名称不要重复。"},
                {"role": "user", "content": json.dumps(days, ensure_ascii=False)},
            ],
            tools=[tool],
            tool_choice={"type": "function", "function": {"name": "rename_days"}},
        )
        names = json.loads(resp.choices[0].message.tool_calls[0].function.arguments)["names"]
    except Exception as e:
        log.warning("renaming program days failed: %s", e)
        return program
    if len(names) != len(program["days"]):
        return program
    for i, name in enumerate(names):
        if name and name != program["days"][i]["name"]:
            program = svc.update_program_day(i, {**program["days"][i], "name": name})
    return program


def plan_today() -> dict:
    """按固定规划 + 历史表现，让 AI 生成今天的具体训练。"""
    program = svc.get_active_program()
    if not program:
        raise svc.NotFound("还没有训练规划，先去「教练」和 AI 聊聊你的情况，让它制定规划。")
    program = rename_numbered_days(program)
    idx = svc.next_day_index(program)
    day = program["days"][idx]
    numbered = bool(_NUMBERED_NAME.search(day["name"]))

    history = {e["name"]: svc.exercise_history(e["name"], 3) for e in day["exercises"]}
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "system", "content": build_context("coach")},
        {
            "role": "user",
            "content": (
                f"按规划安排今天的训练：训练日 [{idx}] {day['name']}。\n"
                f"模板：{json.dumps(day, ensure_ascii=False)}\n"
                f"这些动作的历史：{json.dumps(history, ensure_ascii=False)}\n"
                "根据力量数据里的当前工作重量和渐进超负荷原则，确定每个动作今天的具体重量、组数、次数。"
                "今天的训练必须按「热身 → 力量 → 核心 → 有氧」完整安排，模板里缺的部分要补上，每个动作标明 kind。"
                + ("训练日名称是编号式的，title 请改成能看出训练内容的名称，例如「上肢（胸+三头）」。" if numbered else "")
                + "调用 create_today_session。"
            ),
        },
    ]
    try:
        resp = _complete(
            messages,
            tools=[TOOLS_BY_NAME["create_today_session"]],
            tool_choice={"type": "function", "function": {"name": "create_today_session"}},
        )
        args = json.loads(resp.choices[0].message.tool_calls[0].function.arguments)
        exercises, notes = args["exercises"], args.get("notes", "")
        title = args.get("title") or day["name"]
    except Exception as e:  # AI 不可用时直接用规划模板，保证能练
        log.warning("AI planning failed, falling back to template: %s", e)
        exercises, notes, title = day["exercises"], "（AI 暂不可用，按规划模板安排）", day["name"]

    # 保证有热身，并放在最前面
    if not any(svc.infer_kind(e["name"]) == "warmup" or e.get("kind") == "warmup" for e in exercises):
        exercises = [DEFAULT_WARMUP] + list(exercises)
    order = {k: i for i, k in enumerate(svc.KINDS)}
    exercises = sorted(exercises, key=lambda e: order[e.get("kind") if e.get("kind") in order else svc.infer_kind(e["name"])])

    # 编号式的训练日名称顺便改掉，以后都用描述性名称
    if numbered and title != day["name"] and not _NUMBERED_NAME.search(title):
        svc.update_program_day(idx, {**day, "name": title})

    return svc.create_session(title, exercises, program["id"], idx, notes)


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
        content = (resp.choices[0].message.content or "").strip()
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
        resp = _complete(
            messages,
            tools=[CALORIE_TOOL],
            tool_choice={"type": "function", "function": {"name": "record_calories"}},
        )
        args = json.loads(resp.choices[0].message.tool_calls[0].function.arguments)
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
        resp = _complete(
            messages, tools=[tool], tool_choice={"type": "function", "function": {"name": "record_muscles"}}
        )
        items = json.loads(resp.choices[0].message.tool_calls[0].function.arguments)["items"]
        return {i["exercise"]: (i["primary"], list(i.get("secondary") or [])[:2]) for i in items if i["exercise"] in names}
    except Exception as e:
        log.warning("muscle classification failed: %s", e)
        return {}


# ---------- 动作指导 ----------

def match_exercise(name: str, catalog: str) -> int | None:
    """从 free-exercise-db 的目录里找出和这个动作一样的一项，返回编号；没有足够接近的返回 None"""
    tool = _tool(
        "choose",
        "给出最匹配的编号",
        {
            "index": {"type": "integer", "description": "目录里的编号；没有同一个动作（或几乎一样的变式）时填 -1"},
            "reason": {"type": "string"},
        },
        ["index"],
    )
    messages = [
        {"role": "system", "content": "下面是一个英文健身动作目录（编号|名称|器械）。用户给出一个中文动作名称，"
                                      "找出目录里的同一个动作，用来给用户看真人示意图。判断顺序："
                                      "1) 动作模式必须一样（推 / 拉的方向、髋铰链还是深蹲、单关节还是多关节）；"
                                      "2) 在动作模式一样的里面，优先选器械也一样的；器械一样的没有时，可以选器械不同但动作一样的"
                                      "（例如「绳索罗马尼亚硬拉」选 Romanian Deadlift，不能选 Cable Deadlifts，因为那是传统硬拉）。"
                                      "例子：「坐姿推胸机」→ Machine Bench Press，「高位下拉」→ Wide-Grip Lat Pulldown，「椭圆机」→ Elliptical Trainer。"
                                      "中文名称包含好几个动作（例如热身组合）时，选其中主要的那个。"
                                      "目录里没有动作模式一样的，返回 -1，不要选只是练同一块肌肉的其他动作。\n\n" + catalog},
        {"role": "user", "content": name},
    ]
    resp = _complete(messages, tools=[tool], tool_choice={"type": "function", "function": {"name": "choose"}})
    index = int(json.loads(resp.choices[0].message.tool_calls[0].function.arguments)["index"])
    return index if index >= 0 else None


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


def write_exercise_guide(name: str, source: dict | None) -> dict:
    """用中文写动作指导；有匹配的数据集动作时参考它的英文说明，保证和示意图一致"""
    gear = equipment.describe(svc.get_equipment_ids()).replace("\n", "；") or "未填写"
    reference = (
        f"参考资料（和 App 里显示的真人示意图是同一个动作）：{source['name']}\n"
        f"主要肌群：{', '.join(source['primary'])}；辅助：{', '.join(source['secondary']) or '无'}\n"
        + "\n".join(f"- {line}" for line in source["instructions"])
        if source else "没有对应的参考资料，按标准做法写。"
    )
    messages = [
        {"role": "system", "content": "你是经验丰富的健身教练，给在健身房自己训练的用户写动作说明。用中文，准确、具体、简洁，"
                                      "每条一句话，不要写空话；不要用 Markdown 符号。"
                                      "按用户给的动作名称写（器械和做法以它为准）。参考资料只用来保证动作模式和发力肌群准确，"
                                      "它的器械可能和用户的不同，某台器械特有的细节（例如辅助踏板）不要照搬，写通用的调节方法。"
                                      "同一个动作有几种器械版本时（例如辅助引体可以用弹力带或辅助引体机），按用户能用的器材写。"
                                      "目标肌群按这个动作真正的主要发力肌群写。"},
        {"role": "user", "content": f"动作：{name}\n用户能用的器材：{gear}\n{reference}"},
    ]
    resp = _complete(messages, tools=[GUIDE_TOOL], tool_choice={"type": "function", "function": {"name": "write_guide"}})
    args = json.loads(resp.choices[0].message.tool_calls[0].function.arguments)
    return {k: args.get(k) for k in ("muscles", "setup", "steps", "key_points", "mistakes", "breathing")}
