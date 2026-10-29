"""教练改数据：先计划、再执行、最后由服务端回读核对。

模型只负责说明要做什么（计划）和调用工具；每个动作是否成功由这里按数据库里实际保存的内容判断，
模型不能自己宣布成功。核对过的、失败的、没执行到的分开报告，一个成功不会掩盖其他失败。
日志里只记工具名和结果，不记用户的具体内容。
"""
import json
import logging
from dataclasses import dataclass

from . import clock, services as svc

log = logging.getLogger("evolve.agent")

READ_ONLY_TOOLS = {"get_exercise_history", "get_meals"}
# 改周计划模板（长期生效），只有用户明确要求长期修改时才允许
LONG_TERM_TOOLS = {"set_program", "update_program_day"}
# 必须指定具体日期的工具；没说清是哪天时先问用户
DATE_TOOLS = {"cancel_day", "restore_day"}
MODES = ("read_only", "clarify", "mutate")
MAX_ACTIONS = 20
# 同一个动作最多尝试几次（只有工具直接报错、数据没有写入时才允许重试）
MAX_ATTEMPTS = 2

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

PLAN_PROMPT = """先不要调用任何修改数据的工具。判断用户这条消息需要做什么，调用 plan_actions 列出计划：
- read_only：只是聊天、提问、查询，不改任何数据。
- clarify：用户想改数据，但缺少必要信息（例如没说取消哪一天、要改的动作不明确），在 question 里问清楚。
- mutate：用户明确要求改数据。actions 里每个要做的修改单独一项（记 3 组就是 3 项 log_set），写清楚 tool、target（改哪个动作 / 哪条记录 / 哪个字段）、date（涉及具体日期时填 YYYY-MM-DD，按上下文里今天的日期换算「明天」「下周一」）和一句话 summary。
规则：
- 用户说某一天不练了、取消某天的训练：用 cancel_day 并填 date，不要改周计划；恢复某天用 restore_day。
- set_program / update_program_day 会改以后每周的模板，只有用户明确说以后都这样、长期调整计划时才列入，并把 long_term 设为 true。
- 用户的请求清楚时直接列入计划执行，不要再问确认。"""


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
                            "target": {"type": "string", "description": "改哪个对象，例如 exercise_id=12、meal_id=3、周三"},
                            "date": {"type": "string", "description": "YYYY-MM-DD，涉及具体日期时填"},
                            "summary": {"type": "string", "description": "一句话说明这一步"},
                            "long_term": {"type": "boolean", "description": "用户明确要求长期修改周计划"},
                        },
                        "required": ["tool", "summary"],
                    },
                },
            },
            "required": ["mode", "actions"],
        },
        "strict": False,
    }


@dataclass
class Action:
    id: int
    tool: str
    target: str
    date: str | None
    summary: str
    # planned → verified（已保存并核对）/ noop（本来就是这样）/ failed；最后还是 planned 的记为 unexecuted
    status: str = "planned"
    detail: str = ""
    changed: bool = False
    # 工具执行了但回读对不上：数据可能已经部分写入，不能再重试
    uncertain: bool = False
    attempts: int = 0

    def label(self) -> str:
        text = self.summary.strip() or TOOL_LABELS.get(self.tool, self.tool)
        return f"{text}（{self.date}）" if self.date and self.date not in text else text

    def receipt(self) -> dict:
        return {
            "id": self.id, "tool": self.tool, "target": self.target, "date": self.date,
            "summary": self.summary, "status": self.status, "detail": self.detail, "changed": self.changed,
        }


@dataclass
class Plan:
    mode: str
    question: str
    actions: list[Action]
    notes: list[str]


def parse_plan(arguments: str | None, mutating_tools: set[str]) -> Plan:
    """校验模型给出的计划。格式不对时按只读处理：不改任何数据，比乱改安全"""
    try:
        data = json.loads(arguments or "")
        if not isinstance(data, dict):
            raise ValueError
    except (TypeError, ValueError):
        return Plan("read_only", "", [], ["plan_unavailable"])
    mode = data.get("mode") if data.get("mode") in MODES else "read_only"
    question = str(data.get("question") or "").strip()
    actions: list[Action] = []
    notes: list[str] = []
    missing_date = []
    raw = data.get("actions") if isinstance(data.get("actions"), list) else []
    for item in raw[:MAX_ACTIONS]:
        if not isinstance(item, dict) or item.get("tool") not in mutating_tools:
            notes.append("dropped_unknown_tool")
            continue
        tool = item["tool"]
        if tool in LONG_TERM_TOOLS and item.get("long_term") is not True:
            notes.append(f"dropped_{tool}_not_long_term")
            continue
        try:
            day = clock.parse_day(item["date"]) if item.get("date") else None
        except ValueError:
            day = None
        if tool in DATE_TOOLS and day is None:
            missing_date.append(tool)
            continue
        actions.append(Action(len(actions) + 1, tool, str(item.get("target") or "")[:120], day,
                              str(item.get("summary") or "")[:120]))
    if mode != "mutate":
        return Plan(mode, question, [], notes)
    if missing_date:
        # 缺日期就不执行任何一步，先问清楚，避免只做了一半
        return Plan("clarify", "要取消或恢复哪一天的训练？告诉我具体日期（例如今天、明天或几月几号）。", [], notes)
    if not actions:
        return Plan("read_only", "", [], notes + ["no_valid_actions"])
    return Plan(mode, question, actions, notes)


# ---------- 回读核对：before 在执行前取快照，check 返回 (是否符合, 是否有变化, 说明) ----------

def _num(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return False


def _active_snapshot():
    s = svc.get_active_session()
    if not s:
        return None
    return (s["id"], s["date"], s["day_index"], s["program_id"], s["title"],
            [(e["name"], e["target_sets"], e["target_reps"], e["target_weight"], e["kind"]) for e in s["exercises"]])


def _before(tool: str, args: dict):
    if tool == "update_profile":
        return svc.get_profile()
    if tool == "set_program":
        p = svc.get_active_program()
        return p["id"] if p else None
    if tool == "update_program_day":
        p = svc.get_active_program()
        i = args["day_index"]
        return json.dumps(p["days"][i], sort_keys=True, ensure_ascii=False) if p and 0 <= i < len(p["days"]) else None
    if tool == "set_today_session":
        return _active_snapshot()
    if tool == "add_session_exercise":
        s = svc.get_session(args["session_id"])
        return sum(1 for e in s["exercises"] if e["name"] == args["exercise"]["name"])
    if tool in ("update_session_exercise", "remove_session_exercise"):
        return svc.get_exercise(args["exercise_id"])
    if tool == "log_set":
        return svc.count_sets(args["exercise_id"])
    if tool == "set_strength":
        return svc.get_strength(args["exercise"])
    if tool == "update_equipment":
        return set(svc.get_equipment_ids())
    if tool == "set_diet_plan":
        return svc.get_diet_plan()
    if tool in ("update_meal", "delete_meal"):
        return svc.get_meal(args["meal_id"])
    if tool in DATE_TOOLS:
        return svc.day_override(args["date"])
    return None


_FIELD_COLUMNS = {"name": "name", "sets": "target_sets", "reps": "target_reps", "weight": "target_weight",
                  "rest_sec": "rest_sec", "notes": "notes", "kind": "kind"}


def _check(tool: str, args: dict, result, before) -> tuple[bool, bool, str]:
    if tool == "update_profile":
        after = svc.get_profile()
        for k, v in args.items():
            if v is None or v == "":
                if k in after:
                    return False, after != before, f"{k} 没有删除"
            elif after.get(k) != v:
                return False, after != before, f"{k} 没有保存"
        return True, after != before, ""
    if tool == "set_program":
        p = svc.get_active_program()
        ok = bool(p) and p["id"] != before and p["name"] == args["name"] and len(p["days"]) == 7
        return ok, ok, "" if ok else "新的周计划没有生效"
    if tool == "update_program_day":
        p = svc.get_active_program()
        day = p["days"][args["day_index"]] if p else None
        want = [e["name"] for e in args["day"].get("exercises", [])]
        ok = day is not None and [e["name"] for e in day.get("exercises", [])] == want
        changed = day is not None and json.dumps(day, sort_keys=True, ensure_ascii=False) != before
        return ok, changed, "" if ok else "周计划里这一天没有改成新的内容"
    if tool == "set_today_session":
        s = svc.get_session(result["id"])
        names = {e["name"] for e in s["exercises"]}
        missing = [e["name"] for e in args["exercises"] if e["name"] not in names]
        ok = s["status"] == "active" and s["title"] == args["title"] and not missing
        return ok, _active_snapshot() != before, "" if ok else "今天的训练没有按新的安排保存"
    if tool == "add_session_exercise":
        s = svc.get_session(args["session_id"])
        n = sum(1 for e in s["exercises"] if e["name"] == args["exercise"]["name"])
        ok = n == before + 1
        return ok, n != before, "" if ok else "动作没有加进训练"
    if tool == "update_session_exercise":
        row = svc.get_exercise(args["exercise_id"])
        if row is None:
            return False, False, "动作不存在"
        for k, col in _FIELD_COLUMNS.items():
            v = args.get(k)
            if v is None:
                continue
            same = _num(row[col], v) if col in ("target_sets", "target_weight", "rest_sec") else str(row[col]) == str(v)
            if not same:
                return False, row != before, f"{k} 没有保存"
        return True, row != before, ""
    if tool == "remove_session_exercise":
        ok = svc.get_exercise(args["exercise_id"]) is None
        return ok, ok and before is not None, "" if ok else "动作还在"
    if tool == "log_set":
        n = svc.count_sets(args["exercise_id"])
        last = None
        for e in result.get("exercises", []):
            if e["id"] == args["exercise_id"] and e["sets"]:
                last = e["sets"][-1]
        ok = n == before + 1 and last is not None and _num(last["weight"], args["weight"]) and int(last["reps"]) == int(args["reps"])
        return ok, n != before, "" if ok else "这一组没有按要求保存"
    if tool == "set_strength":
        row = svc.get_strength(args["exercise"])
        ok = bool(row) and _num(row["weight"], args["weight"]) and int(row["reps"]) == int(args["reps"])
        return ok, row != before, "" if ok else "力量数据没有更新（可能已经有更新日期的数据）"
    if tool == "update_equipment":
        after = set(svc.get_equipment_ids())
        ok = set(args.get("add") or []) <= after and not (set(args.get("remove") or []) & after)
        return ok, after != before, "" if ok else "器材没有更新"
    if tool == "set_diet_plan":
        after = svc.get_diet_plan()
        ok = json.dumps(after, sort_keys=True) == json.dumps(args, sort_keys=True)
        return ok, after != before, "" if ok else "饮食计划没有保存"
    if tool == "log_meal":
        row = svc.get_meal(result["id"]) if isinstance(result, dict) and result.get("id") else None
        day = clock.parse_day(args["date"]) if args.get("date") else svc.today()
        ok = bool(row) and row["description"] == args["description"] and row["date"] == day
        return ok, bool(row), "" if ok else "饮食记录没有保存"
    if tool == "update_meal":
        row = svc.get_meal(args["meal_id"])
        if row is None:
            return False, False, "饮食记录不存在"
        for k, v in args.items():
            if k == "meal_id" or v is None or k not in svc.MEAL_FIELDS:
                continue
            want = clock.parse_day(v) if k == "date" else v
            same = _num(row[k], want) if k in ("calories", "protein_g", "carbs_g", "fat_g") else row[k] == want
            if not same:
                return False, row != before, f"{k} 没有保存"
        return True, row != before, ""
    if tool == "delete_meal":
        ok = svc.get_meal(args["meal_id"]) is None
        return ok, ok and before is not None, "" if ok else "记录还在"
    if tool == "cancel_day":
        ok = svc.is_cancelled(args["date"])
        return ok, ok and (before is None or bool(result.get("cancelled_session_ids"))), "" if ok else "这一天没有标记为取消"
    if tool == "restore_day":
        ok = not svc.is_cancelled(args["date"])
        return ok, ok and before is not None, "" if ok else "这一天还是取消状态"
    return False, False, "没有核对方法"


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
        log.info("tool %s rejected: %s", name, reason)
        return json.dumps({"error": reason, "host_check": "rejected"}, ensure_ascii=False)

    def _match(self, name: str, args: dict) -> Action | None:
        for a in self.pending():
            if a.tool != name:
                continue
            if name in DATE_TOOLS:
                try:
                    if clock.parse_day(args.get("date")) != a.date:
                        continue
                except ValueError:
                    continue
            return a
        return None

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
        action = self._match(name, args)
        if action is None:
            return self._reject(name, "计划里对应的修改已经完成、日期不符或重试次数用完，没有再执行")
        action.attempts += 1
        try:
            before = _before(name, args)
            result = self.run_tool(name, args)
        except Exception as e:
            # 服务层出错时整个事务没有提交，数据没变，可以按错误修正后重试
            action.status, action.detail = "failed", str(e)[:200]
            log.info("tool %s action %s failed: %s", name, action.id, type(e).__name__)
            return json.dumps({"error": str(e), "host_check": "failed"}, ensure_ascii=False)
        try:
            ok, changed, detail = _check(name, args, result, before)
        except Exception as e:
            ok, changed, detail = False, False, f"回读核对失败（{type(e).__name__}）"
        if ok:
            action.status = "verified" if changed else "noop"
            action.changed, action.detail = changed, ""
        else:
            action.status, action.detail, action.uncertain = "failed", detail, True
        log.info("tool %s action %s %s", name, action.id, action.status)
        return json.dumps(
            {"result": result, "host_check": action.status, **({"detail": detail} if detail else {})},
            ensure_ascii=False, default=svc.json_default,
        )

    def finish(self) -> None:
        for a in self.plan.actions:
            if a.status == "planned":
                a.status = "unexecuted"

    def has_effects(self) -> bool:
        return any(a.changed or a.uncertain for a in self.plan.actions)

    def changed(self) -> bool:
        return any(a.status == "verified" and a.changed for a in self.plan.actions)

    def status(self) -> str:
        if self.plan.mode != "mutate":
            return self.plan.mode
        ok = [a for a in self.plan.actions if a.status in ("verified", "noop")]
        if len(ok) == len(self.plan.actions):
            return "completed"
        return "partial" if ok else "failed"

    def receipts(self) -> list[dict]:
        return [a.receipt() for a in self.plan.actions]

    def report(self) -> str:
        """服务端按核对结果写的说明，代替模型的说法"""
        groups = [
            ("已保存并核对：", [a.label() for a in self.plan.actions if a.status == "verified"]),
            ("本来就是这样，不需要改：", [a.label() for a in self.plan.actions if a.status == "noop"]),
            ("没有完成：", [a.label() + (f"（{a.detail}）" if a.detail else "")
                          for a in self.plan.actions if a.status == "failed"]),
            ("没有执行：", [a.label() for a in self.plan.actions if a.status == "unexecuted"]),
        ]
        return "\n".join(title + "\n" + "\n".join(f"- {x}" for x in items) for title, items in groups if items)

    def short_receipt(self) -> str:
        done = [a.label() for a in self.plan.actions if a.status in ("verified", "noop")]
        return f"（已核对保存：{'；'.join(done)}）" if done else ""
