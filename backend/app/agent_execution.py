"""教练改数据：先计划、再执行、最后由服务端回读核对。

- 计划里每一步都写明完整的工具参数（改哪个动作 / 哪条记录 / 哪一天、改成什么值），执行时的调用必须和计划逐字段一致，
  目标、日期或数值对不上的在执行前就拦下，不会「计划改 A、实际改了 B、报告 A 成功」。
- 每一步执行前后都对相关数据取快照：有没有真的写入数据库（effect）和是否按要求写对（verified）分开记录，
  回读对不上时照样如实报告已经写入的内容，并且不再重试，避免重复插入。
- 回复里改了什么只由这里的核对结果生成，模型不能自己宣布成功。
日志里只记工具名和结果，不记用户的具体内容。
"""
import copy
import json
import logging
from dataclasses import dataclass, field

from . import clock, services as svc

log = logging.getLogger("evolve.agent")

READ_ONLY_TOOLS = {"get_exercise_history", "get_meals"}
# 改周计划模板（长期生效），只有用户明确要求长期修改时才允许
LONG_TERM_TOOLS = {"set_program", "update_program_day"}
MODES = ("read_only", "clarify", "mutate")
# 一次最多执行几步；超过时整个计划都不执行，请用户分几次说（不会只做前面一部分却显示完成）
MAX_ACTIONS = 20
# 同一个动作最多尝试几次（只有工具报错、而且数据确认没有变化时才允许重试）
MAX_ATTEMPTS = 2
# 必须是整数的目标 id
_ID_KEYS = ("exercise_id", "meal_id", "session_id", "day_index")
# 改已有对象的工具：除了 id 至少还要改一个字段
_UPDATE_TOOLS = {"update_session_exercise": "exercise_id", "update_meal": "meal_id"}

TOOL_LABELS = {
    "update_profile": "更新资料",
    "set_program": "制定周计划",
    "update_program_day": "修改周计划的一天",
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
  args（之后调用这个工具时要用的完整参数，目标 id、日期 YYYY-MM-DD、要改成的值都要写全，按上下文里今天的日期换算「明天」「下周一」）
  和一句话 summary。之后的工具调用必须和 args 完全一致，不一致的不会执行。
规则：
- 用户说某一天不练了、取消某天的训练：用 cancel_day 并在 args 里填 date，不要改周计划；恢复某天用 restore_day。
- set_program / update_program_day 会改以后每周的模板，只有用户明确说以后都这样、长期调整计划时才列入，并把 long_term 设为 true。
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
                            "args": {"type": "object", "description": "调用这个工具的完整参数，执行时必须完全一致"},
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


def _key(args: dict) -> str:
    return json.dumps(canonical(args), ensure_ascii=False, sort_keys=True)


def _identity(tool: str, args: dict) -> str:
    """这一步的目标（给回执看的规范写法）"""
    for k in _ID_KEYS:
        if k in args:
            return f"{k}={args[k]}"
    for k in ("date", "exercise", "title", "name", "meal"):
        if args.get(k):
            return f"{k}={args[k]}"
    return tool


@dataclass
class Action:
    id: int
    tool: str
    args: dict
    summary: str
    target: str = ""
    date: str | None = None
    # planned → verified（已保存并核对）/ noop（本来就是这样）/ failed；最后还是 planned 的记为 unexecuted
    status: str = "planned"
    detail: str = ""
    # 数据库里确实观察到了变化（不管是否符合要求）
    effect: bool = False
    # 结果不确定（回读对不上，或者报错但数据变了）：不再重试
    uncertain: bool = False
    attempts: int = 0
    key: str = field(default="", repr=False)

    def label(self) -> str:
        text = self.summary.strip() or TOOL_LABELS.get(self.tool, self.tool)
        return f"{text}（{self.date}）" if self.date and self.date not in text else text

    def receipt(self) -> dict:
        return {
            "id": self.id, "tool": self.tool, "target": self.target, "date": self.date, "args": self.args,
            "summary": self.summary, "status": self.status, "detail": self.detail,
            "changed": self.effect, "uncertain": self.uncertain,
        }


@dataclass
class Plan:
    mode: str
    question: str
    actions: list[Action]
    notes: list[str]


def _check_args(tool: str, args, required: list[str]) -> dict | None:
    """计划里的参数是否足够确定目标；不够时返回 None（需要先问清楚）"""
    if not isinstance(args, dict):
        return None
    args = {k: v for k, v in args.items() if v is not None}
    if any(k not in args for k in required):
        return None
    for k in _ID_KEYS:
        if k in args and (isinstance(args[k], bool) or not isinstance(args[k], int)):
            return None
    if "date" in args:
        try:
            args["date"] = clock.parse_day(args["date"])
        except ValueError:
            return None
    if tool in _UPDATE_TOOLS and len(args) < 2:
        return None
    if tool == "update_profile" and not args:
        return None
    if tool == "update_equipment" and not (args.get("add") or args.get("remove")):
        return None
    return args


def parse_plan(arguments: str | None, required: dict[str, list[str]]) -> Plan:
    """校验模型给出的计划。格式不对时按只读处理：不改任何数据，比乱改安全。
    required：每个修改工具必填的参数"""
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
    actions: list[Action] = []
    notes: list[str] = []
    unclear = False
    for item in raw:
        if not isinstance(item, dict) or item.get("tool") not in required:
            notes.append("dropped_unknown_tool")
            continue
        tool = item["tool"]
        if tool in LONG_TERM_TOOLS and item.get("long_term") is not True:
            notes.append("dropped_template_change_not_long_term")
            continue
        args = _check_args(tool, item.get("args"), required[tool])
        if args is None:
            unclear = True
            continue
        actions.append(Action(len(actions) + 1, tool, args, str(item.get("summary") or "")[:120],
                              target=_identity(tool, args), date=args.get("date"), key=_key(args)))
    if unclear:
        # 有一步的目标 / 日期 / 数值不明确，整个计划都不执行，先问清楚，避免只做了一半
        return Plan("clarify", question or "要改的内容还不够明确（哪个动作 / 哪条记录 / 哪一天、改成多少）。"
                                           "再具体说一下，这次什么都没有改。", [], notes + ["unclear_action"])
    if not actions:
        return Plan("read_only", "", [], notes + ["no_valid_actions"])
    return Plan(mode, question, actions, notes)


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
    if tool in ("cancel_day", "restore_day"):
        return ("day", args.get("date"))
    return ("none",)


def _snapshot(scope: tuple):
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
        if kind == "day":
            return svc.day_override(scope[1]), svc.sessions_on(scope[1])
    except svc.NotFound:
        return None
    return None


def _same(a, b) -> bool:
    return json.dumps(a, sort_keys=True, ensure_ascii=False, default=str) == \
        json.dumps(b, sort_keys=True, ensure_ascii=False, default=str)


# ---------- 回读核对：按服务层规范化之后的结果，逐个字段比对计划要求的值 ----------

def _num(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return False


def _row_targets(row: dict) -> tuple:
    return (row["target_sets"], row["target_reps"], row["target_weight"], row["rest_sec"], row["notes"], row["kind"])


def _targets_match(row: dict, ex: dict) -> bool:
    want = svc._targets(ex)
    got = _row_targets(row)
    return (int(got[0]) == want[0] and str(got[1]) == want[1] and _num(got[2], want[2])
            and int(got[3]) == want[3] and (got[4] or "") == want[4] and got[5] == want[5])


def _expectation(tool: str, args: dict, before):
    """执行前按服务层的规则算出应该保存成什么样（服务层可能会改名字、补默认值）"""
    if tool == "set_program":
        days = copy.deepcopy(args["days"])
        for d in days:
            d.setdefault("exercises", [])
        return svc._clean_days(days)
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
        return svc._clean_days(days)
    if tool == "set_today_session":
        active = before[0] if before else None
        program = svc.get_active_program()
        return {"active": active, "logged": bool(active and any(e["sets"] for e in active["exercises"])),
                "program_id": program["id"] if program else None}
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
_MEAL_COLUMNS = {k: k for k in svc.MEAL_FIELDS}
_MACROS = {"calories", "protein_g", "carbs_g", "fat_g"}


def _verify(tool: str, args: dict, result, before, expect) -> str:
    """返回空字符串表示核对通过，否则是对不上的原因"""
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
        if s["status"] != "active" or s["title"] != args["title"] or s["date"] != today:
            return "今天的训练没有按要求保存（标题 / 日期 / 状态）"
        if args.get("notes") is not None and s["notes"] != args["notes"]:
            return "训练提示没有保存"
        active = expect["active"]
        if not expect["logged"]:
            want_index = args.get("day_index")
            if active is not None and want_index not in range(7):
                want_index = svc.today_index()
            if s["day_index"] != want_index or s["program_id"] != expect["program_id"]:
                return "训练的 day_index / program_id 和今天不一致"
        planned = [e["name"] for e in args["exercises"]]
        rows = [e for e in s["exercises"] if e["name"] in planned]
        if [e["name"] for e in rows] != planned:
            return "动作或顺序和要求不一致"
        for row, ex in zip(rows, args["exercises"]):
            if not _targets_match(row, ex):
                return f"「{ex['name']}」的组数 / 次数 / 重量 / 休息 / 类型和要求不一致"
        if svc.is_cancelled(s["date"]):
            return "今天还是取消状态"
        return ""
    if tool == "add_session_exercise":
        s = svc.get_session(args["session_id"])
        old = {e["id"] for e in before["exercises"]} if before else set()
        new = [e for e in s["exercises"] if e["id"] not in old]
        if len(new) != 1:
            return "动作没有加进训练（或加了不止一个）"
        row, ex = new[0], args["exercise"]
        if row["name"] != ex["name"] or not _targets_match(row, ex):
            return "新动作的名称 / 组数 / 次数 / 重量 / 休息 / 类型和要求不一致"
        if args.get("position") is not None and row["position"] != args["position"]:
            return "新动作的位置不对"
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


class Executor:
    """按计划执行一轮对话里的工具调用"""

    def __init__(self, plan: Plan, run_tool, known_tools: set[str]):
        self.plan = plan
        self.run_tool = run_tool
        self.known_tools = known_tools
        self.outputs: dict[str, str] = {}
        self.rejected: list[dict] = []

    def allowed_tools(self) -> set[str]:
        planned = {a.tool for a in self.plan.actions} if self.plan.mode == "mutate" else set()
        return READ_ONLY_TOOLS | planned

    def pending(self) -> list[Action]:
        return [a for a in self.plan.actions
                if a.status == "planned" or (a.status == "failed" and not a.uncertain and a.attempts < MAX_ATTEMPTS)]

    def handle(self, calls) -> list[dict]:
        """执行一轮的工具调用，返回要带回给模型的 function_call_output。同一个 call_id 只执行、只回复一次"""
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
        try:
            args = json.loads(arguments or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except (TypeError, ValueError):
            return self._reject(name, "参数不是有效的 JSON 对象，没有执行")
        if name in READ_ONLY_TOOLS:
            try:
                result = self.run_tool(name, args)
            except Exception as e:
                log.info("read tool %s failed: %s", name, type(e).__name__)
                return json.dumps({"error": str(e)}, ensure_ascii=False)
            return json.dumps(result, ensure_ascii=False, default=svc.json_default)
        if name not in self.allowed_tools():
            return self._reject(name, "这个修改不在本轮确认的计划里，没有执行。只能执行计划里的修改")
        candidates = [a for a in self.pending() if a.tool == name]
        if not candidates:
            return self._reject(name, "计划里对应的修改已经完成或不能再重试，没有再执行")
        args = {k: v for k, v in args.items() if v is not None}
        if "date" in args:
            try:
                args["date"] = clock.parse_day(args["date"])
            except ValueError:
                pass  # 日期无效：和计划对不上，下面会拦下
        key = _key(args)
        action = next((a for a in candidates if a.key == key), None)
        if action is None:
            return self._reject(name, "参数和计划不一致（目标、日期或数值不同），没有执行。请按计划里的 args 原样调用")
        return self._execute(action)

    def _execute(self, action: Action) -> str:
        name, args = action.tool, copy.deepcopy(action.args)
        action.attempts += 1
        try:
            scope = _scope(name, args)
        except Exception:
            scope = ("none",)
        before = _snapshot(scope)
        try:
            expect = _expectation(name, args, before)
        except Exception:
            expect = None
        try:
            result = self.run_tool(name, copy.deepcopy(args))
        except Exception as e:
            # 服务层报错：再看一眼数据有没有变（部分写入），变了就不能再重试
            effect = not _same(_snapshot(scope), before)
            action.status, action.detail = "failed", str(e)[:200]
            action.effect = action.effect or effect
            action.uncertain = action.uncertain or effect
            log.info("tool %s action %s failed (effect=%s)", name, action.id, effect)
            return json.dumps({"error": str(e), "host_check": "failed"}, ensure_ascii=False)
        try:
            detail = _verify(name, args, result, before, expect)
        except Exception as e:
            detail = f"回读核对失败（{type(e).__name__}）"
        effect = not _same(_snapshot(scope), before)
        action.effect = action.effect or effect
        if not detail:
            action.status, action.detail = ("verified" if effect else "noop"), ""
        else:
            # 回读对不上：不管有没有写入都不再重试，避免重复插入；写入了的照实报告
            action.status, action.detail, action.uncertain = "failed", detail, True
        log.info("tool %s action %s %s (effect=%s)", name, action.id, action.status, effect)
        return json.dumps(
            {"result": result, "host_check": action.status, **({"detail": detail} if detail else {})},
            ensure_ascii=False, default=svc.json_default,
        )

    def finish(self) -> None:
        for a in self.plan.actions:
            if a.status == "planned":
                a.status = "unexecuted"

    def has_effects(self) -> bool:
        return any(a.effect or a.uncertain for a in self.plan.actions)

    def changed(self) -> bool:
        """数据库里确实有变化（包括没完全按要求写对的），App 要刷新"""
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
        def failed(a: Action) -> str:
            text = a.label() + (f"（{a.detail}）" if a.detail else "")
            return text + ("，数据已经有部分改动，请在 App 里核对" if a.effect else "")

        groups = [
            ("已保存并核对：", [a.label() for a in self.plan.actions if a.status == "verified"]),
            ("本来就是这样，不需要改：", [a.label() for a in self.plan.actions if a.status == "noop"]),
            ("没有完成：", [failed(a) for a in self.plan.actions if a.status == "failed"]),
            ("没有执行：", [a.label() for a in self.plan.actions if a.status == "unexecuted"]),
        ]
        return "\n".join(title + "\n" + "\n".join(f"- {x}" for x in items) for title, items in groups if items)
