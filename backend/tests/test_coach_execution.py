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
        self.assertEqual(out["reply"], "今天练胸，注意肩胛收紧。\n\n" + ai.READ_ONLY_FOOTER)

    def test_alternate_false_acknowledgements_are_not_forwarded(self):
        acks = [
            "这组已记入今天的训练。",
            "好的，保存到训练记录里了",
            "Done, logged 60kg x 8.",
            "给你登记上了！",
            "训练页上已经有这一组了。",
            "OK, I've recorded that set for you.",
            "卧推 60kg×8 搞定",
            "这一组算你完成了，同步到训练页。",
        ]
        for ack in acks:
            with self.subTest(ack=ack):
                self.reset()
                out = self.run_chat(Script(plan("read_only"), say(ack)), "卧推 60kg 做了 8 个")
                self.assertNotIn(ack.rstrip("。！"), out["reply"])
                self.assertTrue(out["reply"].startswith(ai.READ_ONLY_FOOTER))
                self.assertEqual(self.sets(), 0)
                self.assertFalse(out["changed"])

    def test_coaching_is_kept_when_separated_from_acknowledgement(self):
        out = self.run_chat(Script(plan("read_only"), say("卧推注意收紧肩胛。这组已经记好了。下次可以试 62.5kg。")))
        self.assertTrue(out["reply"].startswith("卧推注意收紧肩胛。下次可以试 62.5kg。"))
        self.assertNotIn("记好", out["reply"])
        self.assertIn(ai.READ_ONLY_FOOTER, out["reply"])

    def test_unknown_fields_wrong_types_and_empty_patches_need_clarification(self):
        meal = svc.add_meal({"meal": "午餐", "description": "米饭", "calories": 500})
        bad = [
            act("update_session_exercise", {"exercise_id": self.ex_id, "target_weight": 70}),
            act("update_session_exercise", {"exercise_id": self.ex_id}),
            act("update_session_exercise", {"exercise_id": self.ex_id, "weight": None}),
            act("update_session_exercise", {"exercise_id": self.ex_id, "kind": "yoga"}),
            act("update_meal", {"meal_id": meal["id"]}),
            act("update_meal", {"meal_id": meal["id"], "kcal": 400}),
            act("update_profile", {}),
            act("log_set", {"exercise_id": self.ex_id, "weight": "60kg", "reps": 8}),
            act("log_set", {"exercise_id": str(self.ex_id), "weight": 60, "reps": 8}),
            act("add_session_exercise", {"session_id": self.session["id"], "exercise": dict(BENCH, tempo="3-1-1")}),
            act("update_equipment", {"add": ["not-a-real-item"]}),
        ]
        for item in bad:
            with self.subTest(args=item["args"]):
                planned = agent.parse_plan(json.dumps({"mode": "mutate", "actions": [item]}), ai.MUTATING_SCHEMAS)
                self.assertEqual(planned.mode, "clarify")
                self.assertEqual(planned.actions, [])
        out = self.run_chat(Script(plan("mutate", [bad[0]])), "卧推改成 70")
        self.assertEqual(out["execution_status"], "clarify")
        self.assertEqual(svc.get_exercise(self.ex_id)["target_weight"], 60)

    def test_empty_string_deletes_profile_field(self):
        svc.update_profile({"injuries": "膝盖"})
        args = {"injuries": ""}
        script = Script(plan("mutate", [act("update_profile", args)]), calls(fc("update_profile", args, "c1")), say("好"))
        out = self.run_chat(script)
        self.assertEqual(out["execution_status"], "completed")
        self.assertNotIn("injuries", svc.get_profile())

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
        # 计划阶段能看到每个工具的字段和类型（只能调用 plan_actions），计划里的 args 才能按工具定义写
        self.assertEqual([t["name"] for t in script.calls[0]["tools"]], ["plan_actions"] + list(ai.TOOLS_BY_NAME))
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


class WholeSessionTest(Base):
    """整体重排今天的训练：比对完整的最终训练，包括多出来的动作和已经记录的组"""

    def run_executor(self, args, run):
        planned = agent.parse_plan(json.dumps({"mode": "mutate", "actions": [act("set_today_session", args)]}),
                                   ai.MUTATING_SCHEMAS)
        ex = agent.Executor(planned, run, set(ai.TOOLS_BY_NAME))
        ex.handle([fc("set_today_session", args, "c1")])
        return planned.actions[0]

    def test_only_a_requested_removes_b(self):
        args = {"title": "只练卧推", "day_index": 4, "exercises": [BENCH]}
        action = self.run_executor(args, ai._run_tool)
        self.assertEqual(action.status, "verified", action.detail)
        self.assertEqual([e["name"] for e in svc.get_active_session()["exercises"]], ["杠铃卧推"])

    def test_omitted_deletion_of_b_fails(self):
        args = {"title": "只练卧推", "day_index": 4, "exercises": [BENCH]}
        action = self.run_executor(args, lambda n, a: ai._run_tool(n, dict(a, exercises=a["exercises"] + [SQUAT])))
        self.assertEqual(action.status, "failed")
        self.assertTrue(action.uncertain)

    def test_logged_sets_are_retained(self):
        svc.log_set(self.ex_id, 60, 8)
        svc.log_set(self.ex_id, 60, 7)
        args = {"title": "上肢", "day_index": 4, "exercises": [dict(BENCH, weight=62.5), dict(SQUAT, name="哈克深蹲")]}
        action = self.run_executor(args, ai._run_tool)
        self.assertEqual(action.status, "verified", action.detail)
        bench = svc.get_active_session()["exercises"][0]
        self.assertEqual((bench["name"], len(bench["sets"]), bench["target_weight"]), ("杠铃卧推", 2, 62.5))

    def test_lost_logged_set_fails(self):
        svc.log_set(self.ex_id, 60, 8)
        lost = svc.log_set(self.ex_id, 60, 7)["exercises"][0]["sets"][-1]["id"]
        args = {"title": "上肢", "day_index": 4, "exercises": [dict(BENCH, weight=62.5), SQUAT]}

        def lose_a_set(name, a):
            svc.delete_set(lost)  # 模拟服务层 bug：重排时丢了一组记录
            return ai._run_tool(name, a)

        action = self.run_executor(args, lose_a_set)
        self.assertEqual(action.status, "failed")
        self.assertTrue(action.effect)

    def test_kept_logged_exercise_not_in_plan_stays_first(self):
        svc.log_set(self.ex2_id, 80, 5)  # 深蹲记过，新安排里没有它
        args = {"title": "上肢", "day_index": 4, "exercises": [BENCH]}
        action = self.run_executor(args, ai._run_tool)
        self.assertEqual(action.status, "verified", action.detail)
        names = [(e["name"], len(e["sets"])) for e in svc.get_active_session()["exercises"]]
        self.assertEqual(names, [("深蹲", 1), ("杠铃卧推", 0)])

    def test_duplicate_named_logged_exercises_keep_all_sets(self):
        # 同名动作做了两次、都记过：新安排里只有一个同名的，两次的组都要留下
        dup = svc.add_exercise(self.session["id"], BENCH)["exercises"][-1]["id"]
        svc.log_set(self.ex_id, 60, 8)
        svc.log_set(dup, 50, 10)
        args = {"title": "上肢", "day_index": 4, "exercises": [dict(BENCH, weight=62.5), BENCH]}
        action = self.run_executor(args, ai._run_tool)
        self.assertEqual(action.status, "verified", action.detail)
        rows = [(e["id"], e["target_weight"], [s["reps"] for s in e["sets"]])
                for e in svc.get_active_session()["exercises"]]
        self.assertEqual(rows, [(self.ex_id, 62.5, [8]), (dup, 60, [10])])

    def test_duplicate_named_logged_exercise_lost_fails(self):
        dup = svc.add_exercise(self.session["id"], BENCH)["exercises"][-1]["id"]
        svc.log_set(self.ex_id, 60, 8)
        svc.log_set(dup, 50, 10)
        args = {"title": "上肢", "day_index": 4, "exercises": [BENCH]}

        def lose_duplicate(name, a):
            out = ai._run_tool(name, a)
            svc.remove_exercise(dup)  # 模拟服务层按名称去重、把另一个同名动作和它的组删掉
            return out

        action = self.run_executor(args, lose_duplicate)
        self.assertEqual(action.status, "failed")
        self.assertTrue(action.effect)


class ReferenceTest(Base):
    """后一步用前一步新建的记录：id 只从服务端核对过的新记录取"""

    ELLIPTICAL = {"name": "椭圆机", "kind": "cardio", "sets": 1, "reps": "30分钟", "weight": 0}

    def add(self, name="椭圆机"):
        return {"session_id": self.session["id"], "exercise": dict(self.ELLIPTICAL, name=name)}

    def log_ref(self, n, reps=30):
        return {"exercise_id": {"from_action": n}, "weight": 0, "reps": reps}

    def new_ids(self):
        return [e["id"] for e in svc.get_session(self.session["id"])["exercises"]
                if e["id"] not in (self.ex_id, self.ex2_id)]

    def test_add_then_log(self):
        holder = {}

        def second_round(messages, **kwargs):
            # 模型从服务端返回的 produced 里拿到新动作的 id
            out = next(json.loads(m["output"]) for m in messages if isinstance(m, dict) and m.get("call_id") == "c1")
            holder["id"] = out["produced"]["exercise_id"]
            return calls(fc("log_set", {"exercise_id": holder["id"], "weight": 0, "reps": 30}, "c2"))

        steps = [plan("mutate", [act("add_session_exercise", self.add(), "加椭圆机"),
                                 act("log_set", self.log_ref(1), "记录椭圆机 30 分钟")]),
                 calls(fc("add_session_exercise", self.add(), "c1")), None, say("好")]

        def complete(messages, **kwargs):
            step = steps.pop(0)
            return second_round(messages) if step is None else step

        with mock.patch.object(ai, "_complete", complete):
            out = ai.chat("coach", "加个椭圆机，做了 30 分钟")
        self.assertEqual(out["execution_status"], "completed")
        self.assertEqual(self.new_ids(), [holder["id"]])
        self.assertEqual([s["reps"] for s in svc.exercise_sets(holder["id"])], [30])

    def test_literal_reference_echo_uses_verified_id(self):
        # 模型原样照抄计划里的 {"from_action": 1}：服务端换成核对过的新动作 id
        script = Script(
            plan("mutate", [act("add_session_exercise", self.add()), act("log_set", self.log_ref(1))]),
            calls(fc("add_session_exercise", self.add(), "c1")),
            calls(fc("log_set", self.log_ref(1), "c2")),
            say("好"),
        )
        out = self.run_chat(script)
        self.assertEqual(out["execution_status"], "completed")
        [new_id] = self.new_ids()
        self.assertEqual(out["actions"][1]["status"], "verified")
        self.assertEqual([s["reps"] for s in svc.exercise_sets(new_id)], [30])
        self.assertEqual((self.sets(self.ex_id), self.sets(self.ex2_id)), (0, 0))

    def test_literal_reference_before_predecessor_is_rejected(self):
        script = Script(
            plan("mutate", [act("add_session_exercise", self.add()), act("log_set", self.log_ref(1))]),
            calls(fc("log_set", self.log_ref(1), "c0")),
            say("好"), say("好"),
        )
        out = self.run_chat(script)
        self.assertEqual([a["status"] for a in out["actions"]], ["unexecuted", "unexecuted"])
        self.assertEqual(len(out["rejected"]), 1)
        self.assertEqual(self.new_ids(), [])

    def test_failed_predecessor_blocks_dependent(self):
        bad_add = {"session_id": 99999, "exercise": self.ELLIPTICAL}
        script = Script(
            plan("mutate", [act("add_session_exercise", bad_add), act("log_set", self.log_ref(1))]),
            calls(fc("add_session_exercise", bad_add, "c1"), fc("log_set", self.log(self.ex_id, 0, 30), "c2")),
            say("好"), say("好"),
        )
        out = self.run_chat(script)
        self.assertEqual([a["status"] for a in out["actions"]], ["failed", "unexecuted"])
        self.assertIn("依赖", out["actions"][1]["detail"])
        self.assertEqual(self.sets(self.ex_id), 0)

    def test_duplicate_names_resolve_to_their_own_rows(self):
        steps = [plan("mutate", [act("add_session_exercise", self.add(), "椭圆机 1"),
                                 act("add_session_exercise", self.add(), "椭圆机 2"),
                                 act("log_set", self.log_ref(1, 30)), act("log_set", self.log_ref(2, 20))]),
                 calls(fc("add_session_exercise", self.add(), "c1"), fc("add_session_exercise", self.add(), "c2")),
                 "log", say("好")]

        def complete(messages, **kwargs):
            step = steps.pop(0)
            if step != "log":
                return step
            outs = {m["call_id"]: json.loads(m["output"]) for m in messages
                    if isinstance(m, dict) and m.get("type") == "function_call_output"}
            first, second = outs["c1"]["produced"]["exercise_id"], outs["c2"]["produced"]["exercise_id"]
            return calls(fc("log_set", {"exercise_id": second, "weight": 0, "reps": 20}, "c3"),
                         fc("log_set", {"exercise_id": first, "weight": 0, "reps": 30}, "c4"))

        with mock.patch.object(ai, "_complete", complete):
            out = ai.chat("coach", "两台椭圆机")
        self.assertEqual(out["execution_status"], "completed")
        first, second = self.new_ids()
        self.assertEqual([s["reps"] for s in svc.exercise_sets(first)], [30])
        self.assertEqual([s["reps"] for s in svc.exercise_sets(second)], [20])

    def test_wrong_or_guessed_id_is_rejected(self):
        guess = max(self.ex_id, self.ex2_id) + 1  # 模型在新增之前猜的 id
        script = Script(
            plan("mutate", [act("add_session_exercise", self.add()), act("log_set", self.log_ref(1))]),
            calls(fc("log_set", {"exercise_id": guess, "weight": 0, "reps": 30}, "c0")),
            calls(fc("add_session_exercise", self.add(), "c1")),
            calls(fc("log_set", {"exercise_id": self.ex_id, "weight": 0, "reps": 30}, "c2")),
            say("好"), say("好"),
        )
        out = self.run_chat(script)
        self.assertEqual([a["status"] for a in out["actions"]], ["verified", "unexecuted"])
        self.assertEqual(len(out["rejected"]), 2)
        self.assertEqual(self.sets(self.ex_id), 0)
        self.assertEqual(svc.exercise_sets(self.new_ids()[0]), [])

    def test_reference_must_point_to_earlier_producing_step(self):
        for actions in (
            [act("log_set", self.log_ref(2)), act("add_session_exercise", self.add())],  # 引用后面的步骤
            [act("log_set", self.log(self.ex_id)), act("log_set", self.log_ref(1))],  # 引用的步骤不产生动作
            [act("add_session_exercise", self.add()), act("update_meal", {"meal_id": {"from_action": 1}, "calories": 1})],
        ):
            with self.subTest(actions=actions):
                planned = agent.parse_plan(json.dumps({"mode": "mutate", "actions": actions}), ai.MUTATING_SCHEMAS)
                self.assertEqual(planned.mode, "clarify")


class OrderingTest(Base):
    """同一个目标上的几步按计划顺序执行，旧的重试不能覆盖后面的结果"""

    def flaky_once(self):
        real = ai._run_tool
        failures = [RuntimeError("busy")]

        def run(name, args):
            if name == "update_session_exercise" and args.get("weight") == 70 and failures:
                raise failures.pop()
            return real(name, args)
        return run

    def plan70_80(self):
        return plan("mutate", [act("update_session_exercise", {"exercise_id": self.ex_id, "weight": 70}, "改成 70"),
                               act("update_session_exercise", {"exercise_id": self.ex_id, "weight": 80}, "改成 80")])

    def call(self, weight, cid):
        return fc("update_session_exercise", {"exercise_id": self.ex_id, "weight": weight}, cid)

    def test_later_step_waits_and_stale_retry_cannot_win(self):
        # 70 失败（没写入）→ 80 被拦下 → 70 重试成功 → 模型不再调用 80
        script = Script(self.plan70_80(), calls(self.call(70, "c1"), self.call(80, "c2")),
                        calls(self.call(70, "c3")), say("好"), say("好"))
        with mock.patch.object(ai, "_run_tool", self.flaky_once()):
            out = self.run_chat(script)
        self.assertEqual(svc.get_exercise(self.ex_id)["target_weight"], 70)
        self.assertEqual([a["status"] for a in out["actions"]], ["verified", "unexecuted"])
        self.assertEqual(out["execution_status"], "partial")
        self.assertIn("改成 80", out["reply"].split("没有执行：")[1])

    def test_in_order_retry_reaches_final_value(self):
        script = Script(self.plan70_80(), calls(self.call(70, "c1"), self.call(80, "c2")),
                        calls(self.call(70, "c3"), self.call(80, "c4")), say("好"))
        with mock.patch.object(ai, "_run_tool", self.flaky_once()):
            out = self.run_chat(script)
        self.assertEqual(svc.get_exercise(self.ex_id)["target_weight"], 80)
        self.assertEqual(out["execution_status"], "completed")

    def test_failed_replan_blocks_later_edits_of_the_session(self):
        # 先整体重排今天、再加一个动作：重排没成功时不能先加，否则重排的重试会把加的动作替换掉
        day = {"title": "上肢", "day_index": 4, "exercises": [BENCH]}
        add = {"session_id": self.session["id"], "exercise": SQUAT}
        real = ai._run_tool
        failures = [RuntimeError("busy")]

        def run(name, args):
            if name == "set_today_session" and failures:
                raise failures.pop()
            return real(name, args)

        script = Script(plan("mutate", [act("set_today_session", day), act("add_session_exercise", add)]),
                        calls(fc("set_today_session", day, "c1"), fc("add_session_exercise", add, "c2")),
                        calls(fc("set_today_session", day, "c3"), fc("add_session_exercise", add, "c4")),
                        say("好"))
        with mock.patch.object(ai, "_run_tool", run):
            out = self.run_chat(script)
        self.assertEqual(out["execution_status"], "completed")
        self.assertEqual(len(out["rejected"]), 1)  # c2 在重排成功之前被拦下
        self.assertEqual([e["name"] for e in svc.get_active_session()["exercises"]], ["杠铃卧推", "深蹲"])

    def test_earlier_permanent_failure_blocks_later(self):
        script = Script(self.plan70_80(), calls(self.call(70, "c1")), calls(self.call(80, "c2")), say("好"), say("好"))
        always = mock.patch.object(ai, "_run_tool", lambda n, a: (_ for _ in ()).throw(RuntimeError("down"))
                                   if n == "update_session_exercise" and a.get("weight") == 70 else None)
        with always:
            out = self.run_chat(script)
        self.assertEqual(svc.get_exercise(self.ex_id)["target_weight"], 60)
        self.assertEqual(out["actions"][1]["status"], "unexecuted")
        self.assertEqual(out["execution_status"], "failed")


class SnapshotFailureTest(Base):
    def snapshot_failing_on(self, call_numbers):
        real = agent._snapshot
        count = [0]

        def snap(scope):
            count[0] += 1
            if count[0] in call_numbers:
                raise RuntimeError("database is locked")
            return real(scope)
        return mock.patch.object(agent, "_snapshot", snap)

    def test_snapshot_failure_after_committed_write(self):
        script = Script(plan("mutate", [act("log_set", self.log())]),
                        calls(fc("log_set", self.log(), "c1")), calls(fc("log_set", self.log(), "c2")), say("好"))
        with self.snapshot_failing_on({2}):  # 第 1 次是执行前，第 2 次是写入之后
            out = self.run_chat(script)
        self.assertEqual(self.sets(), 1)
        action = out["actions"][0]
        self.assertEqual((action["status"], action["uncertain"], action["changed"]), ("failed", True, True))
        self.assertTrue(out["changed"])
        self.assertEqual(out["execution_status"], "partial")
        self.assertEqual(len(out["rejected"]), 1)  # 不再重试插入
        self.assertIn("无法回读", out["reply"])

    def test_preflight_failure_does_not_execute(self):
        script = Script(plan("mutate", [act("log_set", self.log())]),
                        calls(fc("log_set", self.log(), "c1")), calls(fc("log_set", self.log(), "c2")), say("好"))
        with self.snapshot_failing_on({1}):
            out = self.run_chat(script)
        self.assertEqual(self.sets(), 1)  # 第一次没执行，重试那次执行了
        self.assertEqual(out["actions"][0]["status"], "verified")


class FieldVerificationTest(Base):
    """每类修改都注入一个字段错误：回读必须发现；不注入时必须通过"""

    def execute(self, tool, args, corrupt=None):
        planned = agent.parse_plan(json.dumps({"mode": "mutate", "actions": [act(tool, args, long_term=True)]}),
                                   ai.MUTATING_SCHEMAS)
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
