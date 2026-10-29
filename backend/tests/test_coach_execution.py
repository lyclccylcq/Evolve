"""AC-1：教练改数据先计划、再执行、服务端回读核对。
计划和调用逐字段绑定；回读核对所有要求的字段；实际写入和是否符合要求分开报告；改了什么只由服务端生成。"""
import copy
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import (WEEK, Script, ai, clock, fc, fresh_db, make_program, plan, reasoning, resp,  # noqa: E402
                     say, svc, table_counts)

from app import agent_execution as agent, equipment  # noqa: E402

NOW = datetime(2026, 10, 30, 1, 0, tzinfo=timezone.utc)  # 悉尼 2026-10-30 12:00（周五）
TODAY = "2026-10-30"
BENCH = {"name": "杠铃卧推", "kind": "strength", "sets": 3, "reps": "8", "weight": 60, "rest_sec": 90}
SQUAT = {"name": "深蹲", "kind": "strength", "sets": 3, "reps": "5", "weight": 80, "rest_sec": 120}


def act(tool, args, summary="", long_term=None):
    item = {"tool": tool, "args": args, "summary": summary or tool}
    if long_term is not None:
        item["long_term"] = long_term
    return item


def calls(*items, with_reasoning=False):
    return resp(*([reasoning("x")] if with_reasoning else []), *items)


class Base(unittest.TestCase):
    def setUp(self):
        self.reset()

    def tearDown(self):
        self._clock.__exit__(None, None, None)

    def reset(self):
        if getattr(self, "_clock", None):
            self._clock.__exit__(None, None, None)
        fresh_db()
        self._clock = clock.using("Australia/Sydney", NOW)
        self._clock.__enter__()
        make_program()
        self.session = svc.create_session("上肢", [BENCH, SQUAT])
        self.ex_id = self.session["exercises"][0]["id"]
        self.ex2_id = self.session["exercises"][1]["id"]

    def log(self, ex_id=None, weight=60, reps=8):
        return {"exercise_id": ex_id or self.ex_id, "weight": weight, "reps": reps}

    def run_chat(self, script, message="记一下", thread="coach"):
        with mock.patch.object(ai, "_complete", script):
            return ai.chat(thread, message)

    def sets(self, ex_id=None):
        return svc.count_sets(ex_id or self.ex_id)


class ChatFlowTest(Base):
    def test_promise_without_tool_call_is_not_reported_as_done(self):
        script = Script(plan("mutate", [act("log_set", self.log(), "记录卧推一组")]), say("已经帮你记上了"), say("已经记好了"))
        out = self.run_chat(script, "卧推 60kg 做了 8 个")
        self.assertEqual(self.sets(), 0)
        self.assertFalse(out["changed"])
        self.assertEqual(out["execution_status"], "failed")
        self.assertEqual([a["status"] for a in out["actions"]], ["unexecuted"])
        self.assertNotIn("记好了", out["reply"])
        self.assertIn("没有执行", out["reply"])
        self.assertTrue(any("没有完成" in str(m) for m in script.calls[2]["input"]))

    def test_partial_failure_is_reported_separately(self):
        script = Script(
            plan("mutate", [act("log_set", self.log(), "第一组"), act("log_set", self.log(99999), "第二组")]),
            calls(fc("log_set", self.log(), "c1"), fc("log_set", self.log(99999), "c2")),
            say("两组都记好了"), say("两组都记好了"),
        )
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 1)
        self.assertTrue(out["changed"])
        self.assertEqual(out["execution_status"], "partial")
        self.assertEqual([a["status"] for a in out["actions"]], ["verified", "failed"])
        self.assertIn("已保存并核对", out["reply"])
        self.assertIn("没有完成", out["reply"])
        self.assertNotIn("两组都记好了", out["reply"])

    def test_bad_arguments_and_unknown_tool_do_nothing(self):
        script = Script(
            plan("mutate", [act("log_set", self.log())]),
            calls(fc("log_set", "{bad json", "c1"), fc("drop_everything", {}, "c2")),
            say("记好了"), say("记好了"),
        )
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 0)
        self.assertEqual(len(out["rejected"]), 2)
        self.assertEqual(out["actions"][0]["status"], "unexecuted")
        self.assertFalse(out["changed"])

    def test_final_round_reports_unexecuted(self):
        script = Script(
            plan("mutate", [act("log_set", self.log(), "第一组"), act("log_set", self.log(), "第二组")]),
            calls(fc("log_set", self.log(), "c1")),
            calls(fc("log_set", self.log(), "c2")),
        )
        with mock.patch.object(ai, "MAX_TOOL_ROUNDS", 2):
            out = self.run_chat(script)
        self.assertEqual(script.calls[-1]["tool_choice"], "none")
        self.assertEqual(self.sets(), 1)
        self.assertEqual([a["status"] for a in out["actions"]], ["verified", "unexecuted"])
        self.assertEqual(out["execution_status"], "partial")
        self.assertIn("没有执行", out["reply"])

    def test_duplicate_call_id_executes_once(self):
        script = Script(
            plan("mutate", [act("log_set", self.log(), "第一组"), act("log_set", self.log(), "第二组")]),
            calls(fc("log_set", self.log(), "same"), fc("log_set", self.log(), "same")),
            calls(fc("log_set", self.log(), "same")),
            say("好了"), say("好了"),
        )
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 1)
        self.assertEqual([a["status"] for a in out["actions"]], ["verified", "unexecuted"])
        outputs = [m for m in script.calls[-1]["input"] if isinstance(m, dict) and m.get("call_id") == "same"]
        self.assertEqual(len(outputs), 1)

    def test_identical_sets_with_distinct_calls_are_both_logged(self):
        script = Script(
            plan("mutate", [act("log_set", self.log(), "第一组"), act("log_set", self.log(), "第二组")]),
            calls(fc("log_set", self.log(), "c1"), fc("log_set", self.log(), "c2")),
            calls(fc("log_set", self.log(), "c3")),  # 计划外的第三次（重试）不能再插入
            say("两组记好了"),
        )
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 2)
        self.assertEqual(out["execution_status"], "completed")
        self.assertTrue(out["changed"])
        self.assertEqual(len(out["rejected"]), 1)
        self.assertIn("已保存并核对", out["reply"])

    def test_read_only_performs_zero_writes(self):
        meal = svc.add_meal({"meal": "午餐", "description": "米饭", "calories": 500})
        ai.build_context("coach")  # 先填好肌群分类缓存，下面只比较这一轮对话本身的写入
        before = table_counts()
        script = Script(
            plan("read_only"),
            calls(fc("delete_meal", {"meal_id": meal["id"]}, "c1"), fc("get_meals", {"start": TODAY}, "c2")),
            say("已经帮你删掉了"),
        )
        out = self.run_chat(script, "我今天吃了什么")
        self.assertEqual(table_counts(), before)
        self.assertFalse(out["changed"])
        self.assertEqual(out["execution_status"], "read_only")
        self.assertIn("没有修改任何数据", out["reply"])
        self.assertNotIn("删掉", out["reply"])
        self.assertEqual([t["name"] for t in script.calls[1]["tools"]], ["get_exercise_history", "get_meals"])

    def test_plain_read_only_answer_is_kept(self):
        script = Script(plan("read_only"), say("今天练胸，注意肩胛收紧。"))
        out = self.run_chat(script, "今天练什么")
        self.assertEqual(out["reply"], "今天练胸，注意肩胛收紧。")

    def test_malformed_plan_does_not_keep_completion_prose(self):
        script = Script(resp(fc("plan_actions", "{broken", "plan-1")), say("已经帮你记上了 60kg×8"))
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 0)
        self.assertNotIn("记上了", out["reply"])
        self.assertIn("没有修改任何数据", out["reply"])

    def test_model_confirmations_are_not_retained(self):
        meal = svc.add_meal({"meal": "午餐", "description": "米饭", "calories": 500})
        script = Script(
            plan("mutate", [act("log_set", self.log(), "记录卧推一组")]),
            calls(fc("log_set", self.log(), "c1")),
            say("记好了，也帮你删掉了午餐"),
        )
        out = self.run_chat(script)
        self.assertIsNotNone(svc.get_meal(meal["id"]))
        self.assertNotIn("删掉", out["reply"])
        self.assertIn("已保存并核对", out["reply"])
        self.assertIn("记录卧推一组", out["reply"])

    def test_unplanned_mutation_is_rejected_before_effects(self):
        meal = svc.add_meal({"meal": "午餐", "description": "米饭", "calories": 500})
        script = Script(
            plan("mutate", [act("log_set", self.log())]),
            calls(fc("delete_meal", {"meal_id": meal["id"]}, "c1"), fc("log_set", self.log(), "c2")),
            say("记好了"),
        )
        out = self.run_chat(script)
        self.assertIsNotNone(svc.get_meal(meal["id"]))
        self.assertEqual(self.sets(), 1)
        self.assertEqual(len(out["rejected"]), 1)

    def test_model_failure_after_effects_returns_partial_receipts(self):
        script = Script(
            plan("mutate", [act("log_set", self.log(), "第一组"), act("log_set", self.log(), "第二组")]),
            calls(fc("log_set", self.log(), "c1")),
            ai.QuotaExceeded("额度用完"),
        )
        out = self.run_chat(script)
        self.assertTrue(out["interrupted"])
        self.assertTrue(out["changed"])
        self.assertEqual([a["status"] for a in out["actions"]], ["verified", "unexecuted"])
        history = svc.chat_history("coach")
        self.assertEqual([m["role"] for m in history], ["user", "assistant"])
        self.assertIn("已保存并核对", history[-1]["content"])

    def test_model_failure_without_effects_raises(self):
        script = Script(plan("mutate", [act("log_set", self.log())]), RuntimeError("network"))
        with self.assertRaises(RuntimeError):
            self.run_chat(script)
        self.assertEqual(svc.chat_history("coach"), [])

    def test_template_changes_require_explicit_long_term(self):
        program = svc.get_active_program()
        day = dict(program["days"][0], name="上肢（背+二头）")
        args = {"day_index": 0, "day": day}
        script = Script(
            plan("mutate", [act("update_program_day", args, "改周一")]),
            calls(fc("update_program_day", args, "c1")),
            say("周一改好了"),
        )
        out = self.run_chat(script, "今天想练背")
        self.assertEqual(svc.get_active_program()["days"], program["days"])
        self.assertEqual(out["execution_status"], "read_only")
        self.assertEqual(len(out["rejected"]), 1)
        self.assertNotIn("改好了", out["reply"])

    def test_long_term_template_change_is_verified(self):
        program = svc.get_active_program()
        args = {"day_index": 0, "day": dict(program["days"][0], name="上肢（胸+肩）")}
        script = Script(
            plan("mutate", [act("update_program_day", args, "以后周一练胸肩", long_term=True)]),
            calls(fc("update_program_day", args, "c1")),
            say("以后周一都练胸肩"),
        )
        out = self.run_chat(script, "以后每周一都练胸和肩")
        self.assertEqual(out["execution_status"], "completed")
        self.assertEqual(svc.get_active_program()["days"][0]["name"], "上肢（胸+肩）")

    def test_missing_date_asks_for_clarification(self):
        script = Script(plan("mutate", [act("cancel_day", {}, "取消训练")]))
        out = self.run_chat(script, "那天不练了")
        self.assertEqual(out["execution_status"], "clarify")
        self.assertIn("这次什么都没有改", out["reply"])
        self.assertEqual(svc.overrides_between("2000-01-01", "2100-01-01"), [])
        self.assertEqual(len(script.calls), 1)

    def test_too_many_actions_are_not_partially_completed(self):
        actions = [act("log_set", self.log(), f"第{i}组") for i in range(agent.MAX_ACTIONS + 1)]
        script = Script(plan("mutate", actions))
        out = self.run_chat(script, "记 21 组")
        self.assertEqual(out["execution_status"], "clarify")
        self.assertNotEqual(out["execution_status"], "completed")
        self.assertEqual(self.sets(), 0)
        self.assertFalse(out["changed"])
        self.assertIn("分几次", out["reply"])
        self.assertEqual(len(script.calls), 1)

    def test_cancel_today_and_noop_repeat(self):
        args = {"date": TODAY}
        first = Script(plan("mutate", [act("cancel_day", args, "取消今天")]), calls(fc("cancel_day", args, "c1")), say("好"))
        out = self.run_chat(first, "今天不练了")
        self.assertEqual(out["execution_status"], "completed")
        self.assertTrue(out["changed"])
        self.assertEqual(svc.get_session(self.session["id"])["status"], "cancelled")
        again = Script(plan("mutate", [act("cancel_day", args, "取消今天")]), calls(fc("cancel_day", args, "c1")), say("好"))
        out = self.run_chat(again, "今天不练了")
        self.assertEqual(out["actions"][0]["status"], "noop")
        self.assertFalse(out["changed"])
        self.assertEqual(out["execution_status"], "completed")

    def test_reasoning_and_call_outputs_are_carried_forward(self):
        script = Script(
            plan("mutate", [act("log_set", self.log())]),
            calls(fc("log_set", self.log(), "c1"), with_reasoning=True),
            say("记好了"),
        )
        self.run_chat(script)
        last_input = script.calls[-1]["input"]
        types = [getattr(m, "type", None) for m in last_input]
        self.assertGreaterEqual(types.count("reasoning"), 2)
        outputs = {m["call_id"] for m in last_input if isinstance(m, dict) and m.get("type") == "function_call_output"}
        self.assertEqual(outputs, {"plan-1", "c1"})
        self.assertEqual(script.calls[0]["tool_choice"], {"type": "function", "name": "plan_actions"})
        plan_output = next(m for m in last_input if isinstance(m, dict) and m.get("call_id") == "plan-1")
        self.assertEqual(json.loads(plan_output["output"])["actions"][0]["args"], self.log())


class BindingTest(Base):
    """计划改 A，调用改 B：执行前拦下，B 不变，A 不会报成功"""

    def run_mismatch(self, tool, planned, called):
        script = Script(plan("mutate", [act(tool, planned)]), calls(fc(tool, called, "c1")), say("好"), say("好"))
        return self.run_chat(script)

    def test_other_exercise_is_rejected(self):
        out = self.run_mismatch("log_set", self.log(self.ex_id), self.log(self.ex2_id))
        self.assertEqual((self.sets(self.ex_id), self.sets(self.ex2_id)), (0, 0))
        self.assertEqual(out["actions"][0]["status"], "unexecuted")
        self.assertEqual(len(out["rejected"]), 1)

    def test_other_value_is_rejected(self):
        self.run_mismatch("log_set", self.log(weight=60), self.log(weight=65))
        self.assertEqual(self.sets(), 0)

    def test_other_meal_is_rejected(self):
        a = svc.add_meal({"meal": "午餐", "description": "A", "calories": 500})
        b = svc.add_meal({"meal": "晚餐", "description": "B", "calories": 600})
        out = self.run_mismatch("update_meal", {"meal_id": a["id"], "calories": 450}, {"meal_id": b["id"], "calories": 450})
        self.assertEqual(svc.get_meal(b["id"])["calories"], 600)
        self.assertEqual(svc.get_meal(a["id"])["calories"], 500)
        self.assertFalse(out["changed"])

    def test_other_day_index_is_rejected(self):
        program = svc.get_active_program()
        day = dict(program["days"][0], name="上肢（胸+肩）")
        script = Script(plan("mutate", [act("update_program_day", {"day_index": 0, "day": day}, long_term=True)]),
                        calls(fc("update_program_day", {"day_index": 1, "day": day}, "c1")), say("好"), say("好"))
        self.run_chat(script)
        self.assertEqual(svc.get_active_program()["days"], program["days"])

    def test_other_date_is_rejected(self):
        out = self.run_mismatch("cancel_day", {"date": "2026-10-31"}, {"date": TODAY})
        self.assertFalse(svc.is_cancelled(TODAY))
        self.assertFalse(svc.is_cancelled("2026-10-31"))
        self.assertEqual(out["actions"][0]["status"], "unexecuted")

    def test_equivalent_number_forms_match(self):
        script = Script(plan("mutate", [act("log_set", {"exercise_id": self.ex_id, "weight": 60, "reps": 8})]),
                        calls(fc("log_set", {"exercise_id": self.ex_id, "weight": 60.0, "reps": 8, "rpe": None}, "c1")),
                        say("好"))
        out = self.run_chat(script)
        self.assertEqual(out["execution_status"], "completed")


class EffectTrackingTest(Base):
    def test_readback_mismatch_keeps_observed_change_and_is_not_retried(self):
        real = ai._run_tool

        def wrong_weight(name, args):
            if name == "log_set":  # 要求 60，实际写成 61
                args = dict(args, weight=61)
            return real(name, args)

        script = Script(plan("mutate", [act("log_set", self.log())]),
                        calls(fc("log_set", self.log(), "c1")), calls(fc("log_set", self.log(), "c2")), say("好"))
        with mock.patch.object(ai, "_run_tool", wrong_weight):
            out = self.run_chat(script)
        self.assertEqual(self.sets(), 1)  # 没有重试插入
        self.assertEqual(out["actions"][0]["status"], "failed")
        self.assertTrue(out["actions"][0]["uncertain"])
        self.assertTrue(out["changed"])  # 数据确实变了，App 要刷新
        self.assertEqual(out["execution_status"], "partial")
        self.assertIn("部分改动", out["reply"])

    def test_readback_failure_without_write_is_not_retried(self):
        real = ai._run_tool

        def silent(name, args):
            return svc.get_session(self.session["id"]) if name == "log_set" else real(name, args)

        script = Script(plan("mutate", [act("log_set", self.log())]),
                        calls(fc("log_set", self.log(), "c1")), calls(fc("log_set", self.log(), "c2")), say("好"))
        with mock.patch.object(ai, "_run_tool", silent):
            out = self.run_chat(script)
        self.assertEqual(out["actions"][0]["status"], "failed")
        self.assertFalse(out["changed"])
        self.assertEqual(len(out["rejected"]), 1)

    def test_exception_after_partial_write_is_reported(self):
        real = ai._run_tool

        def write_then_fail(name, args):
            if name == "log_set":
                real(name, args)
                raise RuntimeError("连接中断")
            return real(name, args)

        script = Script(plan("mutate", [act("log_set", self.log())]),
                        calls(fc("log_set", self.log(), "c1")), calls(fc("log_set", self.log(), "c2")), say("好"))
        with mock.patch.object(ai, "_run_tool", write_then_fail):
            out = self.run_chat(script)
        self.assertEqual(self.sets(), 1)
        self.assertTrue(out["changed"])
        self.assertTrue(out["actions"][0]["uncertain"])
        self.assertEqual(len(out["rejected"]), 1)  # 已经写入，不再重试

    def test_exception_without_write_can_retry_once(self):
        real = ai._run_tool
        failures = [RuntimeError("busy")]

        def flaky(name, args):
            if name == "log_set" and failures:
                raise failures.pop()
            return real(name, args)

        script = Script(plan("mutate", [act("log_set", self.log())]),
                        calls(fc("log_set", self.log(), "c1")), calls(fc("log_set", self.log(), "c2")), say("好"))
        with mock.patch.object(ai, "_run_tool", flaky):
            out = self.run_chat(script)
        self.assertEqual(self.sets(), 1)
        self.assertEqual(out["actions"][0]["status"], "verified")


class FieldVerificationTest(Base):
    """每类修改都注入一个字段错误：回读必须发现；不注入时必须通过"""

    def execute(self, tool, args, corrupt=None):
        planned = agent.parse_plan(json.dumps({"mode": "mutate", "actions": [act(tool, args, long_term=True)]}),
                                   ai.MUTATING_REQUIRED)
        self.assertEqual(planned.mode, "mutate", tool)
        run = ai._run_tool if corrupt is None else (lambda n, a: ai._run_tool(n, corrupt(copy.deepcopy(a))))
        ex = agent.Executor(planned, run, set(ai.TOOLS_BY_NAME))
        ex.handle([fc(tool, args, "c1")])
        return planned.actions[0]

    def cases(self):
        gear = list(equipment.BY_ID)

        def week():
            return {"name": "新计划", "description": "说明", "days": copy.deepcopy(WEEK)}

        def meal():
            return svc.add_meal({"meal": "午餐", "description": "米饭", "calories": 500, "protein_g": 20})

        def bump(path, value):
            def corrupt(a):
                target = a
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                return a
            return corrupt

        return [
            ("update_profile", lambda: {"goal": "增肌", "weight_kg": "70"}, bump(["goal"], "减脂")),
            ("set_program", week, bump(["days", 0, "exercises", 0, "weight"], 65)),
            ("set_program", week, bump(["days", 2, "exercises", 0, "reps"], "8")),
            ("update_program_day", lambda: {"day_index": 0, "day": copy.deepcopy(WEEK[2])},
             bump(["day", "exercises", 0, "sets"], 5)),
            ("set_today_session", lambda: {"title": "上肢", "day_index": 4, "exercises": [BENCH, SQUAT]},
             bump(["exercises", 1, "weight"], 85)),
            ("set_today_session", lambda: {"title": "上肢", "day_index": 4, "exercises": [BENCH, SQUAT]},
             lambda a: dict(a, exercises=list(reversed(a["exercises"])))),
            ("set_today_session", lambda: {"title": "上肢", "day_index": 4, "exercises": [BENCH, SQUAT]},
             bump(["exercises", 0, "kind"], "core")),
            ("set_today_session", lambda: {"title": "上肢", "day_index": 4, "exercises": [BENCH, SQUAT]},
             bump(["exercises", 0, "rest_sec"], 30)),
            ("add_session_exercise", lambda: {"session_id": self.session["id"], "exercise": dict(BENCH, name="哑铃卧推")},
             bump(["exercise", "rest_sec"], 30)),
            ("add_session_exercise", lambda: {"session_id": self.session["id"], "exercise": dict(BENCH, name="哑铃卧推")},
             bump(["exercise", "sets"], 4)),
            ("update_session_exercise", lambda: {"exercise_id": self.ex_id, "weight": 70}, bump(["weight"], 75)),
            ("update_session_exercise", lambda: {"exercise_id": self.ex_id, "weight": 70}, bump(["sets"], 5)),
            ("remove_session_exercise", lambda: {"exercise_id": self.ex_id},
             lambda a: dict(a, exercise_id=self.ex2_id)),
            ("log_set", lambda: self.log(), bump(["reps"], 7)),
            ("log_set", lambda: dict(self.log(), rpe=8), bump(["rpe"], 9)),
            ("set_strength", lambda: {"exercise": "杠铃卧推", "weight": 62.5, "reps": 6}, bump(["weight"], 60)),
            ("update_equipment", lambda: {"add": gear[:1]}, bump(["add"], gear[1:2])),
            ("set_diet_plan", lambda: {"calories": 2200, "protein_g": 150, "carbs_g": 250, "fat_g": 60,
                                       "meals": [{"name": "早餐", "foods": "燕麦"}]}, bump(["protein_g"], 140)),
            ("log_meal", lambda: {"meal": "晚餐", "description": "鸡胸", "calories": 450, "protein_g": 40,
                                  "carbs_g": 30, "fat_g": 10}, bump(["fat_g"], 15)),
            ("update_meal", lambda: {"meal_id": meal()["id"], "calories": 450}, bump(["calories"], 400)),
            ("update_meal", lambda: {"meal_id": meal()["id"], "calories": 450}, bump(["protein_g"], 30)),
            ("delete_meal", lambda: {"meal_id": meal()["id"]}, lambda a: dict(a, meal_id=meal()["id"])),
            ("cancel_day", lambda: {"date": TODAY, "reason": "累了"}, bump(["reason"], "忙")),
            ("cancel_day", lambda: {"date": TODAY}, bump(["date"], "2026-10-31")),
            ("restore_day", lambda: (svc.cancel_day("2026-10-31"), {"date": "2026-10-31"})[1],
             bump(["date"], TODAY)),
        ]

    def test_correct_writes_verify(self):
        for i, (tool, make_args, _) in enumerate(self.cases()):
            with self.subTest(case=i, tool=tool):
                self.reset()
                action = self.execute(tool, make_args())
                self.assertIn(action.status, ("verified", "noop"), action.detail)

    def test_wrong_fields_fail(self):
        for i, (tool, make_args, corrupt) in enumerate(self.cases()):
            with self.subTest(case=i, tool=tool):
                self.reset()
                action = self.execute(tool, make_args(), corrupt)
                self.assertEqual(action.status, "failed", f"{tool} 回读没有发现错误")
                self.assertTrue(action.uncertain)


if __name__ == "__main__":
    unittest.main()
