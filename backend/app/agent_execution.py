"""教练改数据：先计划、再由服务端执行、最后由服务端回读核对。

- 计划里每一步都写明完整的工具参数，并按工具的参数定义校验（不认识的字段、类型不对、没有实际要改的内容都不接受）。
- 计划确认后由服务端按顺序直接执行每一步，不再让模型自己去调用修改工具：
  不会出现模型说要做、却没调用（或调用时改了目标、数值）的情况。模型在回答问题时只能用查询工具。
- 后一步要用前一步新建出来的记录（例如先加一个动作再记录它）时，计划里写 {"from_action": N}，
  执行时换成服务端核对过的新记录 id。
- 同一个目标上的几步按计划顺序执行：前面的没成功，后面的不执行。
- 每一步执行前后都对相关数据取快照：有没有真的写入数据库（effect）和是否按要求写对（verified）分开记录；
  执行前读不到数据就不执行；执行后读不到就当作结果不确定，提醒 App 刷新，不再重试。
- 回复里改了什么只由这里的核对结果生成，模型不能自己宣布成功。
日志里只记工具名和结果，不记用户的具体内容。
"""
import copy
import json
import logging
import sqlite3
from dataclasses import dataclass, field

from . import clock, nutrition, plan_constraints, services as svc, workout

log = logging.getLogger("evolve.agent")

READ_ONLY_TOOLS = {"get_exercise_history", "get_meals", "get_day_plan"}
# 改周计划模板（长期生效），只有用户明确要求长期修改时才允许
LONG_TERM_TOOLS = {"set_program", "update_program_day"}
MODES = ("read_only", "clarify", "mutate")
# 一次最多执行几步；超过时整个计划都不执行，请用户分几次说（不会只做前面一部分却显示完成）
MAX_ACTIONS = 20
# 临时故障且确认没有变化时才允许重试，规则冲突不重复提交。
MAX_ATTEMPTS = 2
# 必须是整数的目标 id
_ID_KEYS = ("exercise_id", "meal_id", "session_id", "day_index")
# 哪些工具会新建记录、新记录的 id 可以给后面的步骤引用
PRODUCES = {"add_session_exercise": "exercise_id", "log_meal": "meal_id", "set_today_session": "session_id"}
# 改已有对象的工具：除了 id 至少还要改一个字段
_PATCH_TOOLS = {"update_session_exercise": "exercise_id", "update_meal": "meal_id"}

TOOL_LABELS = {
    "update_profile": "更新资料",
    "set_program": "制定周计划",
    "update_program_day": "修改周计划的一天",
    "set_day_plan": "修改单日计划",
    "set_today_session": "安排今天的训练",
    "add_session_exercise": "添加动作",
    "update_session_exercise": "修改动作",
    "remove_session_exercise": "删除动作",
    "log_set": "记录一组",
    "set_strength": "记录力量数据",
    "update_equipment": "更新器材",
    "set_diet_plan": "制定饮食计划",
    "log_meal": "记录饮食",
    "update_meal": "修改饮食记录",
    "delete_meal": "删除饮食记录",
    "cancel_day": "取消训练",
    "restore_day": "恢复训练",
}

PLAN_PROMPT = f"""先不要调用任何修改数据的工具。判断用户这条消息需要做什么，调用 plan_actions 列出计划：
- read_only：只是聊天、提问、查询，不改任何数据。
- clarify：用户想改数据，但缺少必要信息（例如没说取消哪一天、要改的动作不明确），在 question 里问清楚。
- mutate：用户明确要求改数据。actions 里每个要做的修改单独一项（记 3 组就是 3 项 log_set），写清楚 tool、
  args（之后调用这个工具时要用的完整参数，只能用工具列表里这个工具定义的字段和类型；目标 id、日期 YYYY-MM-DD、要改成的值都要写全，
  按上下文里今天的日期换算「明天」「下周一」）和一句话 summary。服务端会按 args 原样执行并核对，所以 args 必须完整准确。
- 后面一步要用前面一步新建的记录时（例如先 add_session_exercise 加一个动作，再 log_set 记录它），id 写成
  {{"from_action": N}}，N 是前面那一步在 actions 里的序号（从 1 开始）。能引用的：add_session_exercise 的 exercise_id、
  log_meal 的 meal_id、set_today_session 的 session_id。服务端执行时换成前一步核对过的新记录 id。
规则：
- 用户告诉你做完了什么（例如「卧推 60kg 做了 8 个」「椭圆机做完了 30 分钟」）就是要记录：用 mutate 列出 log_set 等步骤。
- 只改一个日期（含今天尚未开始的计划、明天、本周五或下周一），用 set_day_plan，写完整的 date 和 day，保留未要求改变的动作细节。
  不要同时改周模板或创建训练。日期不明确时先澄清。
- 用户说某一天不练了、取消某天的训练：用 cancel_day 并在 args 里填 date，不要改周计划；恢复某天用 restore_day。
- set_program / update_program_day 会改以后每周的模板，只有用户明确说以后都这样、长期调整计划时才列入，并把 long_term 设为 true。
- 没有周模板时不要调用 update_program_day，先问用户要为具体日期安排，还是要创建完整周计划。
- 安排训练前逐天核对器材和单次时长。每个常规动作另计 30 秒转换时间，算上组间休息和默认 5 分钟拉伸，
  不超过资料里的可用时间。每天最多 14 个常规动作，含拉伸最多 17 个。有冲突且不能满足用户要求时先问清楚。
- 同一个目标的多次修改按顺序执行，前面一步没成功后面的不会执行。
- 用户的请求清楚时直接列入计划执行，不要再问确认。一次最多 {MAX_ACTIONS} 项，更多的请用户分几次说。"""


def plan_tool(mutating_tools: list[str]) -> dict:
    return {
        "type": "function",
        "name": "plan_actions",
        "description": "列出这条消息要执行的计划。服务端会按计划执行并核对结果。",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": list(MODES)},
                "question": {"type": "string", "description": "mode 为 clarify 时要问用户的问题"},
                "actions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "tool": {"type": "string", "enum": mutating_tools},
                            "args": {"type": "object", "description": "调用这个工具的完整参数，服务端按它原样执行；"
                                                                     "引用前面步骤新建的记录用 {\"from_action\": N}"},
                            "summary": {"type": "string", "description": "一句话说明这一步"},
                            "long_term": {"type": "boolean", "description": "用户明确要求长期修改周计划"},
                        },
                        "required": ["tool", "args", "summary"],
                    },
                },
            },
            "required": ["mode", "actions"],
        },
        "strict": False,
    }


def canonical(value):
    """比较参数用的规范形式：数字统一成浮点，去掉值为 null 的键，键排序"""
    if isinstance(value, dict):
        return {k: canonical(v) for k, v in sorted(value.items()) if v is not None}
    if isinstance(value, list):
        return [canonical(v) for v in value]
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    return value


def valid(value, schema: dict) -> bool:
    """按工具的参数定义校验：类型、枚举、必填字段，不认识的字段不接受。null 表示没传（可选字段）"""
    kind = schema.get("type")
    if "enum" in schema and value not in schema["enum"]:
        return False
    if kind == "object":
        if not isinstance(value, dict):
            return False
        props = schema.get("properties")
        present = {k: v for k, v in value.items() if v is not None}
        if any(k not in present for k in schema.get("required", [])):
            return False
        if props is not None:
            return all(k in props and valid(v, props[k]) for k, v in present.items())
        return True
    if kind == "array":
        if not isinstance(value, list):
            return False
        if "minItems" in schema and len(value) < schema["minItems"]:
            return False
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            return False
        return all(valid(v, schema.get("items", {})) for v in value)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    return True


def _ref(value) -> int | None:
    if isinstance(value, dict) and set(value) == {"from_action"} and isinstance(value["from_action"], int) \
            and not isinstance(value["from_action"], bool):
        return value["from_action"]
    return None


def _target_key(action_id: int, tool: str, args: dict) -> str:
    """同一个目标上的步骤按顺序执行；新增记录（各自独立）不互相排队"""
    if tool in LONG_TERM_TOOLS:
        return "program"
    if tool == "set_today_session":
        return "today"
    if tool == "add_session_exercise":
        return f"session:{args.get('session_id')}"
    if tool in ("update_session_exercise", "remove_session_exercise", "log_set"):
        return f"exercise:{args.get('exercise_id')}"
    if tool in ("update_meal", "delete_meal"):
        return f"meal:{args.get('meal_id')}"
    if tool in ("set_day_plan", "cancel_day", "restore_day"):
        return f"day:{args.get('date')}"
    if tool == "set_strength":
        return f"strength:{str(args.get('exercise', '')).strip()}"
    if tool in ("update_profile", "update_equipment", "set_diet_plan"):
        return tool
    return f"new:{action_id}"


def _same_target(a: str, b: str) -> bool:
    """整体重排今天的训练会替换训练里没记录的动作，和改训练里的动作也要按顺序来"""
    if a == b:
        return True
    other = b if a == "today" else a if b == "today" else ""
    return other.startswith(("session:", "exercise:"))


@dataclass
class Action:
    id: int
    tool: str
    args: dict
    summary: str
    target: str = ""
    date: str | None = None
    # 引用前面步骤新建的记录：{参数名: 前面步骤的序号}
    refs: dict = field(default_factory=dict)
    # planned → verified（已保存并核对）/ noop（本来就是这样）/ failed；最后还是 planned 的记为 unexecuted
    status: str = "planned"
    detail: str = ""
    # 数据库里确实观察到了变化（不管是否符合要求）
    effect: bool = False
    # 结果不确定（回读对不上、回读失败，或者报错但数据变了）：不再重试
    uncertain: bool = False
    attempts: int = 0
    # 核对过的新记录 id，后面的步骤可以引用
    produced: dict = field(default_factory=dict)
    reason_code: str = ""
    suggestion: str = ""
    blocked_by: int | None = None
    retryable: bool = True
    # 仅由服务端在修正前绑定。模型不能指定版本或成功状态。
    revision: str | None = None
    repair_reasons: list[str] = field(default_factory=list)

    def label(self) -> str:
        text = self.summary.strip() or TOOL_LABELS.get(self.tool, self.tool)
        return f"{text}（{self.date}）" if self.date and self.date not in text else text

    def step_label(self) -> str:
        # 摘要来自模型，可能很长或没写明星期。按实际目标指明出错的固定计划。
        if self.tool == "update_program_day" and self.args["day_index"] in range(7):
            return svc.WEEKDAY_NAMES[self.args["day_index"]] + "的固定计划"
        return " ".join(self.label().split())

    def receipt(self) -> dict:
        return {
            "id": self.id, "tool": self.tool, "target": self.target, "date": self.date, "args": self.args,
            "summary": self.summary, "status": self.status, "detail": self.detail,
            "changed": self.effect, "uncertain": self.uncertain, "produced": self.produced,
            **({"reason_code": self.reason_code} if self.reason_code else {}),
            **({"suggestion": self.suggestion} if self.suggestion else {}),
            **({"blocked_by": self.blocked_by} if self.blocked_by is not None else {}),
            **({"repair_reasons": self.repair_reasons} if self.repair_reasons else {}),
        }


@dataclass
class Plan:
    mode: str
    question: str
    actions: list[Action]
    notes: list[str]


def _check_args(tool: str, args, schema: dict, earlier: dict[int, "Action"]) -> tuple[dict, dict] | None:
    """计划里的参数是否合法、是否足够确定目标；不行时返回 None（需要先问清楚）。返回 (参数, 引用)"""
    if not isinstance(args, dict):
        return None
    args = {k: v for k, v in args.items() if v is not None}
    refs = {}
    for k in list(args):
        n = _ref(args[k])
        if n is None:
            continue
        source = earlier.get(n)
        if k not in ("exercise_id", "meal_id", "session_id") or source is None or PRODUCES.get(source.tool) != k:
            return None
        refs[k] = n
    # 校验时引用先当作一个整数 id
    if not valid({k: (0 if k in refs else v) for k, v in args.items()}, schema):
        return None
    if "date" in args:
        try:
            args["date"] = clock.parse_day(args["date"])
        except ValueError:
            return None
    if tool in _PATCH_TOOLS and not [k for k in args if k != _PATCH_TOOLS[tool]]:
        return None
    if tool == "update_profile" and not args:
        return None
    if tool == "update_equipment" and not (args.get("add") or args.get("remove")):
        return None
    return args, refs


def _targets_exist(args: dict, refs: dict, exists) -> bool:
    """计划里直接写的目标 id 现在就必须存在；还不存在的只可能是模型猜的新记录 id，要用 from_action 引用"""
    return all(exists(k, args[k]) for k in ("exercise_id", "meal_id", "session_id") if k in args and k not in refs)


def parse_plan(arguments: str | None, schemas: dict[str, dict], exists=None) -> Plan:
    """校验模型给出的计划。格式不对时按只读处理：不改任何数据，比乱改安全。
    schemas：每个修改工具的参数定义；exists(参数名, id)：目标记录现在是否存在"""
    try:
        data = json.loads(arguments or "")
        if not isinstance(data, dict):
            raise ValueError
    except (TypeError, ValueError):
        return Plan("read_only", "", [], ["plan_unavailable"])
    mode = data.get("mode") if data.get("mode") in MODES else "read_only"
    question = str(data.get("question") or "").strip()
    raw = data.get("actions") if isinstance(data.get("actions"), list) else []
    if mode != "mutate":
        return Plan(mode, question, [], [])
    if len(raw) > MAX_ACTIONS:
        return Plan("clarify", f"这次要改的有 {len(raw)} 项，超过一次能处理的 {MAX_ACTIONS} 项。"
                               "请分几次告诉我，我一次处理一部分，这次什么都没有改。", [], ["too_many_actions"])
    actions: dict[int, Action] = {}
    notes: list[str] = []
    unclear = False
    # 序号按模型列出的顺序（从 1 开始），引用也按这个序号
    for n, item in enumerate(raw, start=1):
        if not isinstance(item, dict) or item.get("tool") not in schemas:
            notes.append("dropped_unknown_tool")
            continue
        tool = item["tool"]
        if tool in LONG_TERM_TOOLS and item.get("long_term") is not True:
            notes.append("dropped_template_change_not_long_term")
            continue
        checked = _check_args(tool, item.get("args"), schemas[tool], actions)
        if checked is None or (exists is not None and not _targets_exist(*checked, exists)):
            unclear = True
            continue
        args, refs = checked
        target = ", ".join(f"{k}=第{v}步新建的" for k, v in refs.items()) or _identity(args) or tool
        actions[n] = Action(n, tool, args, str(item.get("summary") or "")[:120],
                            target=target, date=args.get("date"), refs=refs)
    selected = {a.tool for a in actions.values()}
    if "set_day_plan" in selected and selected & (LONG_TERM_TOOLS | {"set_today_session"}):
        return Plan("clarify", "单日计划和其他安排请分开调整。这次没有修改。", [], ["unclear_action"])
    if unclear:
        # 有一步的字段、目标、日期或数值不明确，整个计划都不执行，先问清楚，避免只做了一半
        return Plan("clarify", "要改的内容还不够明确（哪个动作 / 哪条记录 / 哪一天、改哪个字段、改成多少）。"
                               "再具体说一下，这次什么都没有改。", [], notes + ["unclear_action"])
    if not actions:
        return Plan("read_only", "", [], notes + ["no_valid_actions"])
    return Plan(mode, question, list(actions.values()), notes)


def _identity(args: dict) -> str:
    for k in _ID_KEYS:
        if k in args:
            return f"{k}={args[k]}"
    for k in ("date", "exercise", "title", "name", "meal"):
        if args.get(k):
            return f"{k}={args[k]}"
    return ""


# ---------- 快照：判断数据库里有没有真的变化 ----------

def _scope(tool: str, args: dict) -> tuple:
    """这一步会影响到的数据范围，执行前确定（删除动作后就查不到它属于哪次训练了）"""
    if tool == "update_profile":
        return ("profile",)
    if tool in LONG_TERM_TOOLS:
        return ("program",)
    if tool == "set_today_session":
        return ("today", svc.today())
    if tool == "add_session_exercise":
        return ("session", args.get("session_id"))
    if tool in ("update_session_exercise", "remove_session_exercise", "log_set"):
        row = svc.get_exercise(args.get("exercise_id"))
        return ("session", row["session_id"] if row else None)
    if tool == "set_strength":
        return ("strength", str(args.get("exercise", "")))
    if tool == "update_equipment":
        return ("equipment",)
    if tool == "set_diet_plan":
        return ("diet",)
    if tool == "log_meal":
        return ("meal_day", args.get("date") or svc.today())
    if tool in ("update_meal", "delete_meal"):
        return ("meal", args.get("meal_id"))
    if tool == "set_day_plan":
        return ("day_plan", args["date"])
    if tool in ("cancel_day", "restore_day"):
        return ("day", args.get("date"))
    raise ValueError(f"没有 {tool} 的快照范围")


def _snapshot(scope: tuple):
    """取快照。对象不存在算 None；其他读取错误直接抛出，由调用方决定（执行前：不执行；执行后：结果不确定）"""
    kind = scope[0]
    try:
        if kind == "profile":
            return svc.get_profile(), svc.weight_history(3)
        if kind == "program":
            return svc.get_active_program()
        if kind == "today":
            return svc.get_active_session(), svc.sessions_on(scope[1]), svc.day_override(scope[1])
        if kind == "session":
            return svc.get_session(scope[1]) if scope[1] is not None else None
        if kind == "strength":
            return svc.get_strength(scope[1])
        if kind == "equipment":
            return sorted(svc.get_equipment_ids())
        if kind == "diet":
            return svc.diet_plan_row()
        if kind == "meal_day":
            return svc.meals_between(scope[1], scope[1])
        if kind == "meal":
            return svc.get_meal(scope[1])
        if kind == "day_plan":
            return svc.get_day_plan(scope[1])
        if kind == "day":
            return svc.day_override(scope[1]), svc.sessions_on(scope[1])
    except svc.NotFound:
        return None
    raise ValueError(f"未知的快照范围 {kind}")


def _same(a, b) -> bool:
    return json.dumps(a, sort_keys=True, ensure_ascii=False, default=str) == \
        json.dumps(b, sort_keys=True, ensure_ascii=False, default=str)


# ---------- 回读核对：按服务层规范化之后的结果，逐个字段比对计划要求的值 ----------

def _num(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return False


def _norm_targets(t: tuple) -> tuple:
    return int(t[0]), str(t[1]), round(float(t[2]), 6), int(t[3]), t[4] or "", t[5]


def _row_targets(row: dict) -> tuple:
    return _norm_targets((row["target_sets"], row["target_reps"], row["target_weight"], row["rest_sec"],
                          row["notes"], row["kind"]))


def _want_targets(ex: dict) -> tuple:
    return _norm_targets(workout.targets(ex))


def _session_rows(session: dict) -> list:
    """一次训练完整的样子：按顺序每个动作的名称、目标和已经记录的组"""
    return [(e["name"], _row_targets(e), [(st["id"], st["weight"], st["reps"], st["rpe"]) for st in e["sets"]])
            for e in session["exercises"]]


def _expectation(tool: str, args: dict, before):
    """执行前按服务层的规则算出应该保存成什么样（服务层可能会改名字、补默认值）"""
    if tool == "set_program":
        days = copy.deepcopy(args["days"])
        for d in days:
            d.setdefault("exercises", [])
        return workout.clean_days(days)
    if tool == "update_program_day":
        program = before
        if not program or not 0 <= args["day_index"] < len(program["days"]):
            return None
        days = copy.deepcopy(program["days"])
        day = copy.deepcopy(args["day"])
        day.setdefault("exercises", [])
        if svc.is_weekly(program):
            day.setdefault("type", program["days"][args["day_index"]].get("type", "strength"))
        days[args["day_index"]] = day
        return workout.clean_days(days)
    if tool == "set_today_session":
        active = before[0] if before else None
        program = svc.get_active_program()
        # 完整的最终样子：已经记录过、新安排里没有对应的动作原样保留在最前面（含已记录的组），后面按新安排的顺序；
        # 新安排里和已记录动作同名的（同名的按顺序一一对应），用新目标、保留原来的组；其余没记录的动作都去掉。
        # 执行前记录过的每一组都必须还在
        logged = [e for e in active["exercises"] if e["sets"]] if active else []
        moves = plan_constraints.planned_moves(args)
        kept, matched = workout.match_logged(logged, moves)
        rows = _session_rows({"exercises": kept})
        for ex, row in zip(moves, matched):
            rows.append((ex["name"], _want_targets(ex), _session_rows({"exercises": [row]})[0][2] if row else []))
        return {"active": active, "logged": bool(logged), "program_id": program["id"] if program else None,
                "rows": rows}
    return None


def _changed_fields_ok(row: dict, before: dict | None, wanted: dict, columns: dict, numeric: set) -> str:
    """要改的字段等于要求的值；没要求改的字段保持原样"""
    for key, col in columns.items():
        if key in wanted:
            v = wanted[key]
            same = _num(row[col], v) if col in numeric else str(row[col]) == str(v)
            if not same:
                return f"{key} 没有按要求保存"
        elif before is not None and row[col] != before[col]:
            return f"{key} 被意外改动"
    return ""


_EXERCISE_COLUMNS = {"name": "name", "sets": "target_sets", "reps": "target_reps", "weight": "target_weight",
                     "rest_sec": "rest_sec", "notes": "notes", "kind": "kind"}
_MEAL_COLUMNS = {k: k for k in nutrition.MEAL_FIELDS}
_MACROS = set(nutrition.MACROS)


def _verify(tool: str, args: dict, result, before, expect, produced: dict) -> str:
    """返回空字符串表示核对通过，否则是对不上的原因。新建的记录 id 写进 produced（只在核对通过时有效）"""
    today = svc.today()
    if tool == "update_profile":
        after = svc.get_profile()
        for k, v in args.items():
            if v == "":
                if k in after:
                    return f"{k} 没有删除"
            elif after.get(k) != v:
                return f"{k} 没有保存"
        return ""
    if tool == "set_day_plan":
        actual = svc.get_day_plan(args["date"])
        if actual["session_status"] or actual["cancelled"] != before["cancelled"]:
            return "当天训练状态已变化，请核对"
        expected = svc.normalize_day_plan(args["day"])
        return "" if actual["custom"] and _same(actual["day"], expected) else "单日计划与要求不一致"
    if tool == "set_program":
        p = svc.get_active_program()
        if not p or (before and p["id"] == before["id"]):
            return "新的周计划没有生效"
        if p["name"] != args["name"] or p["description"] != args.get("description", ""):
            return "周计划名称或说明不对"
        return "" if _same(p["days"], expect) else "周计划的内容（动作、组数、次数、重量、顺序）和要求不一致"
    if tool == "update_program_day":
        p = svc.get_active_program()
        return "" if p and expect is not None and _same(p["days"], expect) else "周计划里这一天没有改成要求的内容"
    if tool == "set_today_session":
        s = svc.get_session(result["id"])
        active = expect["active"]
        if active is not None and s["id"] != active["id"]:
            return "没有改进行中的那次训练，而是另外建了一次"
        if active is None and len([x for x in svc.sessions_on(today) if x["status"] == "active"]) != 1:
            return "今天进行中的训练不止一次"
        if s["status"] != "active" or s["title"] != args["title"] or s["date"] != today:
            return "今天的训练没有按要求保存（标题 / 日期 / 状态）"
        if args.get("notes") is not None and s["notes"] != args["notes"]:
            return "训练提示没有保存"
        if not expect["logged"]:
            want_index = args.get("day_index")
            if active is not None and want_index not in range(7):
                want_index = svc.today_index()
            if s["day_index"] != want_index or s["program_id"] != expect["program_id"]:
                return "训练的 day_index / program_id 和今天不一致"
        else:
            if (s["day_index"], s["program_id"]) != (active["day_index"], active["program_id"]):
                return "已记录的训练的 day_index / program_id 被改动"
        # 整次训练逐个比对：多出来的动作、少了的动作、顺序、目标、已经记录的组（不能丢）
        if _session_rows(s) != expect["rows"]:
            return "训练的动作、顺序、目标或已记录的组和要求不一致"
        if svc.is_cancelled(s["date"]):
            return "今天还是取消状态"
        produced["session_id"] = s["id"]
        return ""
    if tool == "add_session_exercise":
        s = svc.get_session(args["session_id"])
        old = {e["id"] for e in before["exercises"]} if before else set()
        new = [e for e in s["exercises"] if e["id"] not in old]
        if len(new) != 1:
            return "动作没有加进训练（或加了不止一个）"
        row, ex = new[0], args["exercise"]
        if row["name"] != ex["name"] or _row_targets(row) != _want_targets(ex):
            return "新动作的名称 / 组数 / 次数 / 重量 / 休息 / 类型和要求不一致"
        if args.get("position") is not None and row["position"] != args["position"]:
            return "新动作的位置不对"
        others = [(e["id"], e["name"], _row_targets(e), e["sets"]) for e in s["exercises"] if e["id"] in old]
        was = [(e["id"], e["name"], _row_targets(e), e["sets"]) for e in before["exercises"]] if before else []
        if sorted(others, key=lambda x: x[0]) != sorted(was, key=lambda x: x[0]):
            return "训练里其他动作被意外改动"
        produced["exercise_id"] = row["id"]
        return ""
    if tool == "update_session_exercise":
        row = svc.get_exercise(args["exercise_id"])
        if row is None:
            return "动作不存在"
        old = next((e for e in before["exercises"] if e["id"] == args["exercise_id"]), None) if before else None
        return _changed_fields_ok(row, old, args, _EXERCISE_COLUMNS, {"target_sets", "target_weight", "rest_sec"})
    if tool == "remove_session_exercise":
        return "" if svc.get_exercise(args["exercise_id"]) is None else "动作还在"
    if tool == "log_set":
        old = {st["id"] for e in before["exercises"] for st in e["sets"]} if before else set()
        new = [st for st in svc.exercise_sets(args["exercise_id"]) if st["id"] not in old]
        if len(new) != 1:
            return "这一组没有保存（或保存了不止一组）"
        st = new[0]
        rpe_ok = (st["rpe"] is None) if args.get("rpe") is None else _num(st["rpe"], args["rpe"])
        if not (_num(st["weight"], args["weight"]) and _num(st["reps"], args["reps"]) and rpe_ok):
            return "这一组的重量 / 次数 / RPE 和要求不一致"
        return ""
    if tool == "set_strength":
        row = svc.get_strength(args["exercise"])
        if not row or not _num(row["weight"], args["weight"]) or int(row["reps"]) != int(args["reps"]):
            return "力量数据没有按要求更新（可能已经有更新日期的数据）"
        if row["source"] != "manual" or row["date"] != today:
            return "力量数据的来源或日期不对"
        if args.get("note") and row["note"] != args["note"]:
            return "备注没有保存"
        return ""
    if tool == "update_equipment":
        after = set(svc.get_equipment_ids())
        want = (set(before or []) | set(args.get("add") or [])) - set(args.get("remove") or [])
        return "" if after == want else "器材和要求不一致"
    if tool == "set_diet_plan":
        row = svc.diet_plan_row()
        if not row or (before and row["id"] == before["id"]):
            return "新的饮食计划没有生效"
        return "" if canonical(json.loads(row["data"])) == canonical(args) else "饮食计划的数值和要求不一致"
    if tool == "log_meal":
        day = args.get("date") or today
        old = {m["id"] for m in before or []}
        new = [m for m in svc.meals_between(day, day) if m["id"] not in old]
        if len(new) != 1:
            return "饮食记录没有保存（或保存了不止一条）"
        m = new[0]
        for k in ("meal", "description"):
            if m[k] != args[k]:
                return f"{k} 和要求不一致"
        for k in _MACROS:
            if not _num(m[k], args.get(k) or 0):
                return f"{k} 和要求不一致"
        produced["meal_id"] = m["id"]
        return ""
    if tool == "update_meal":
        row = svc.get_meal(args["meal_id"])
        if row is None:
            return "饮食记录不存在"
        return _changed_fields_ok(row, before, {k: v for k, v in args.items() if k != "meal_id"},
                                  _MEAL_COLUMNS, _MACROS)
    if tool == "delete_meal":
        return "" if svc.get_meal(args["meal_id"]) is None else "记录还在"
    if tool == "cancel_day":
        row = svc.day_override(args["date"])
        if not row or row["status"] != "cancelled":
            return "这一天没有标记为取消"
        existed = before and before[0]
        if not existed and row["reason"] != (args.get("reason") or ""):
            return "取消原因没有保存"
        if any(s["status"] == "active" for s in svc.sessions_on(args["date"])):
            return "这一天还有进行中的训练"
        return ""
    if tool == "restore_day":
        return "" if not svc.is_cancelled(args["date"]) else "这一天还是取消状态"
    return "没有核对方法"


def _tool_failure(tool: str, error: Exception) -> tuple[str, str, str]:
    """只向用户解释已知业务规则，未知服务异常不回显原文。"""
    if isinstance(error, plan_constraints.PlanIssue):
        return error.code, error.reason, error.suggestion
    if isinstance(error, svc.NotFound):
        if tool == "update_program_day":
            return ("no_weekly_plan", "还没有可修改的周计划。",
                    "可以回复「制定一周计划」。如果只安排一天，请直接告诉我具体日期。")
        return "record_missing", "找不到需要修改的记录。", "请刷新后重新选择要修改的记录。"
    if isinstance(error, svc.Conflict):
        return "conflict", str(error) or "记录已变化。", "请刷新后核对最新内容，再决定如何修改。"
    if isinstance(error, sqlite3.OperationalError) and getattr(error, "sqlite_errorcode", None) in (
            sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return "storage_busy", "其他操作正在写入数据。", "请稍后再试。"
    if isinstance(error, ValueError):
        if tool == "log_meal" and str(error) == "营养数值须为非负有限数":
            return "nutrition_value", "营养数值超出有效范围。", "请检查热量和营养素数值，不能填写负数。"
        return "invalid_input", "这一步的参数没有通过校验。", "请说明要修改的具体项目和目标值，再单独提交这一步。"
    return "execution_error", "服务器执行这一步时出错。", "请稍后重试。如果再次失败，请反馈发生时间和步骤编号。"


class Executor:
    """服务端按计划执行修改；回答问题时模型只能调用查询工具"""

    def __init__(self, plan: Plan, run_tool, known_tools: set[str]):
        self.plan = plan
        self.run_tool = run_tool
        self.known_tools = known_tools
        self.outputs: dict[str, str] = {}
        self.rejected: list[dict] = []
        self.by_id = {a.id: a for a in plan.actions}

    def pending(self) -> list[Action]:
        return [a for a in self.plan.actions
                if a.status == "planned" or (a.status == "failed" and a.retryable
                                             and not a.uncertain and a.attempts < MAX_ATTEMPTS)]

    def resolve(self, action: Action) -> dict | None:
        """把引用换成前面步骤核对过的新记录 id；前面那步还没核对通过时返回 None"""
        args = copy.deepcopy(action.args)
        for k, n in action.refs.items():
            source = self.by_id.get(n)
            if source is None or source.status != "verified" or k not in source.produced:
                return None
            args[k] = source.produced[k]
        return args

    def _blocker(self, action: Action, args: dict) -> Action | None:
        """同一个目标上排在前面、还没成功的步骤"""
        key = _target_key(action.id, action.tool, args)
        for b in self.plan.actions:
            if b.id >= action.id or b.status in ("verified", "noop"):
                continue
            b_args = self.resolve(b)
            if b_args is not None and _same_target(_target_key(b.id, b.tool, b_args), key):
                return b
        return None

    def run(self) -> None:
        """按计划顺序逐步执行。临时故障且确认数据没有变化时重试一次；
        依赖的前面步骤没成功、或者同一个目标上前面的步骤没成功时，这一步不执行"""
        if self.plan.mode != "mutate":
            return
        for action in self.plan.actions:
            while action in self.pending():
                args = self.resolve(action)
                if args is None or self._blocker(action, args) is not None:
                    break
                self._execute(action, args)
        self.finish()

    def handle(self, calls) -> list[dict]:
        """回答问题时模型发起的工具调用：只执行查询，返回要带回给模型的 function_call_output。
        同一个 call_id 只执行、只回复一次"""
        items = []
        for call in calls:
            if call.call_id in self.outputs:
                continue
            content = self._handle(call.name, call.arguments)
            self.outputs[call.call_id] = content
            items.append({"type": "function_call_output", "call_id": call.call_id, "output": content})
        return items

    def _reject(self, name: str, reason: str) -> str:
        self.rejected.append({"tool": name, "reason": reason})
        log.info("tool %s rejected", name)
        return json.dumps({"error": reason, "host_check": "rejected"}, ensure_ascii=False)

    def _handle(self, name: str, arguments: str | None) -> str:
        if name not in self.known_tools:
            return self._reject(name, f"未知工具 {name}，没有执行")
        if name not in READ_ONLY_TOOLS:
            return self._reject(name, "修改数据要先在 plan_actions 里列出，由服务端执行；这里只能查询，没有执行")
        try:
            args = json.loads(arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except (TypeError, ValueError):
            return self._reject(name, "参数不是有效的 JSON 对象，没有执行")
        try:
            result = self.run_tool(name, args)
        except Exception as e:
            log.info("read tool %s failed: %s", name, type(e).__name__)
            return json.dumps({"error": str(e)}, ensure_ascii=False)
        return json.dumps(result, ensure_ascii=False, default=svc.json_default)

    def _execute(self, action: Action, args: dict) -> None:
        name = action.tool
        action.attempts += 1
        try:
            scope = _scope(name, args)
            before = _snapshot(scope)
        except Exception:
            # 执行前读不到数据：不执行，数据没变，可以重试
            action.status, action.detail = "failed", "执行前读取数据失败，没有执行"
            action.reason_code, action.suggestion = "preflight", "请刷新后再试。"
            log.info("tool %s action %s failed (effect=False, reason=preflight)", name, action.id)
            return
        try:
            expect = _expectation(name, args, before)
        except Exception:
            expect = None
        try:
            values = copy.deepcopy(args)
            if action.revision is not None:
                values["revision"] = action.revision
            elif name == "set_day_plan" and before:
                values["revision"] = before["revision"]
            result = self.run_tool(name, values)
        except Exception as e:
            # 服务层报错：再看一眼数据有没有变（部分写入），变了或看不了就不能再重试
            try:
                effect = not _same(_snapshot(scope), before)
                unknown = False
            except Exception:
                effect, unknown = True, True
            action.status = "failed"
            action.reason_code, action.detail, action.suggestion = _tool_failure(name, e)
            action.retryable = action.reason_code in ("storage_busy", "execution_error")
            if unknown:
                action.detail += " 保存后无法回读确认结果。"
            if effect:
                action.suggestion = ""
            action.effect = action.effect or effect
            action.uncertain = action.uncertain or effect
            log.info("tool %s action %s failed (effect=%s, reason=%s)", name, action.id, effect, action.reason_code)
            return
        produced: dict = {}
        try:
            detail = _verify(name, args, result, before, expect, produced)
        except Exception:
            detail = "服务器无法回读核对保存结果"
        try:
            effect = not _same(_snapshot(scope), before)
        except Exception:
            # 写完之后读不到：可能已经改了，当作有改动（App 刷新），结果不确定，不再重试
            effect = True
            detail = detail or "执行后无法回读确认"
        action.effect = action.effect or effect
        action.reason_code, action.suggestion = "", ""
        if not detail:
            action.status, action.detail = ("verified" if effect else "noop"), ""
            action.produced = produced
        else:
            # 回读对不上：不管有没有写入都不再重试，避免重复插入；写入了的照实报告
            action.status, action.detail, action.uncertain = "failed", detail, True
            action.reason_code = "verification_failed"
        log.info("tool %s action %s %s (effect=%s, reason=%s)", name, action.id, action.status, effect,
                 action.reason_code or "ok")

    def finish(self) -> None:
        for a in self.plan.actions:
            if a.status != "planned":
                continue
            a.status = "unexecuted"
            resolved = self.resolve(a)
            if resolved is None:
                a.blocked_by = next(n for key, n in a.refs.items()
                                    if self.by_id[n].status != "verified" or key not in self.by_id[n].produced)
                a.reason_code = "dependency_failed"
                a.detail = f"这一步依赖第 {a.blocked_by} 步产生的记录，暂时无法继续。"
            elif blocker := self._blocker(a, resolved):
                a.blocked_by = blocker.id
                a.reason_code = "target_blocked"
                target = "同一份周计划" if a.tool in LONG_TERM_TOOLS else "同一条记录"
                a.detail = f"第 {blocker.id} 步未成功。为避免覆盖{target}，已暂停后续修改。"

    def changed(self) -> bool:
        """数据库里确实有变化或可能有变化（包括没完全按要求写对的），App 要刷新"""
        return any(a.effect for a in self.plan.actions)

    def status(self) -> str:
        if self.plan.mode != "mutate":
            return self.plan.mode
        ok = [a for a in self.plan.actions if a.status in ("verified", "noop")]
        if len(ok) == len(self.plan.actions):
            return "completed"
        return "partial" if ok or self.changed() else "failed"

    def receipts(self) -> list[dict]:
        return [a.receipt() for a in self.plan.actions]

    def report(self) -> str:
        """服务端按核对结果写的说明；改了什么只以这里为准"""
        sections = []
        skipped: dict[str, list[str]] = {}
        for a in self.plan.actions:
            if a.status == "failed":
                state = "待核对" if a.uncertain else "未完成"
                lines = [f"**第 {a.id} 步{state} · {a.step_label()}**", a.detail]
                if a.effect:
                    lines.append("数据可能已有部分改动。请先在 App 里核对，不要重复提交。")
                elif a.uncertain:
                    lines.append("请先刷新并核对结果，再决定是否需要重新提交。")
                elif a.suggestion:
                    lines.append(a.suggestion)
                sections.append("\n".join(lines))
            elif a.status == "unexecuted":
                skipped.setdefault(a.detail, []).append(f"第 {a.id} 步 · {a.step_label()}")
        for detail, names in skipped.items():
            sections.append("**已跳过**\n" + detail + "\n" + "\n".join(f"- {name}" for name in names))
        if sections and not self.changed() and not any(a.uncertain for a in self.plan.actions):
            sections.append("本次没有保存任何修改。")
        for status, title in (("verified", "已保存并核对："), ("noop", "本来就是这样，不需要改：")):
            items = [a.label() for a in self.plan.actions if a.status == status]
            if items:
                sections.append(title + "\n" + "\n".join(f"- {item}" for item in items))
        return "\n\n".join(sections)
