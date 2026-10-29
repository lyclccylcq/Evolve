"""AC-1：教练改数据先计划、再执行、服务端回读核对；没有工具调用、部分失败、轮数用完时不能说成功。"""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import Script, ai, clock, fc, fresh_db, make_program, plan, reasoning, resp, say, svc, table_counts  # noqa: E402

NOW = datetime(2026, 10, 30, 1, 0, tzinfo=timezone.utc)  # 悉尼 2026-10-30 12:00


def log_action(summary="记录卧推一组"):
    return {"tool": "log_set", "target": "杠铃卧推", "summary": summary}


class CoachExecutionTest(unittest.TestCase):
    def setUp(self):
        fresh_db()
        self._clock = clock.using("Australia/Sydney", NOW)
        self._clock.__enter__()
        make_program()
        self.session = svc.create_session("上肢", [{"name": "杠铃卧推", "kind": "strength", "sets": 3, "reps": "8", "weight": 60}])
        self.ex_id = self.session["exercises"][0]["id"]

    def tearDown(self):
        self._clock.__exit__(None, None, None)

    def run_chat(self, script, message="记一下", thread="coach"):
        with mock.patch.object(ai, "_complete", script):
            return ai.chat(thread, message)

    def sets(self):
        return svc.count_sets(self.ex_id)

    def test_promise_without_tool_call_is_not_reported_as_done(self):
        script = Script(plan("mutate", [log_action()]), say("已经帮你记上了"), say("已经记好了"))
        out = self.run_chat(script, "卧推 60kg 做了 8 个")
        self.assertEqual(self.sets(), 0)
        self.assertFalse(out["changed"])
        self.assertEqual(out["execution_status"], "failed")
        self.assertEqual([a["status"] for a in out["actions"]], ["unexecuted"])
        self.assertNotIn("记好了", out["reply"])
        self.assertIn("没有执行", out["reply"])
        # 提醒过一次模型补上工具调用
        self.assertTrue(any("没有完成" in str(m) for m in script.calls[2]["input"]))

    def test_partial_failure_is_reported_separately(self):
        script = Script(
            plan("mutate", [log_action("第一组"), log_action("第二组")]),
            resp_calls(fc("log_set", {"exercise_id": self.ex_id, "weight": 60, "reps": 8}, "c1"),
                       fc("log_set", {"exercise_id": 99999, "weight": 60, "reps": 8}, "c2")),
            say("两组都记好了"),
            say("两组都记好了"),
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
            plan("mutate", [log_action()]),
            resp_calls(fc("log_set", "{bad json", "c1"), fc("drop_everything", {}, "c2")),
            say("记好了"),
            say("记好了"),
        )
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 0)
        self.assertEqual(len(out["rejected"]), 2)
        self.assertEqual(out["actions"][0]["status"], "unexecuted")
        self.assertFalse(out["changed"])

    def test_readback_mismatch_fails_and_is_not_retried(self):
        real = ai._run_tool

        def fake(name, args):
            if name == "log_set":  # 假装成功，其实没有写入
                return svc.get_session(self.session["id"])
            return real(name, args)

        call = fc("log_set", {"exercise_id": self.ex_id, "weight": 60, "reps": 8}, "c1")
        retry = fc("log_set", {"exercise_id": self.ex_id, "weight": 60, "reps": 8}, "c2")
        script = Script(plan("mutate", [log_action()]), resp_calls(call), resp_calls(retry), say("记好了"))
        with mock.patch.object(ai, "_run_tool", fake):
            out = self.run_chat(script)
        self.assertEqual(out["actions"][0]["status"], "failed")
        self.assertEqual(out["execution_status"], "failed")
        self.assertFalse(out["changed"])
        self.assertEqual(len(out["rejected"]), 1)  # 结果不确定时不再重试
        self.assertIn("没有完成", out["reply"])

    def test_final_round_reports_unexecuted(self):
        script = Script(
            plan("mutate", [log_action("第一组"), log_action("第二组")]),
            resp_calls(fc("log_set", {"exercise_id": self.ex_id, "weight": 60, "reps": 8}, "c1")),
            resp_calls(fc("log_set", {"exercise_id": self.ex_id, "weight": 60, "reps": 8}, "c2")),
        )
        with mock.patch.object(ai, "MAX_TOOL_ROUNDS", 2):
            out = self.run_chat(script)
        self.assertEqual(script.calls[-1]["tool_choice"], "none")
        self.assertEqual(self.sets(), 1)
        self.assertEqual([a["status"] for a in out["actions"]], ["verified", "unexecuted"])
        self.assertEqual(out["execution_status"], "partial")
        self.assertIn("没有执行", out["reply"])

    def test_duplicate_call_id_executes_once(self):
        args = {"exercise_id": self.ex_id, "weight": 60, "reps": 8}
        script = Script(
            plan("mutate", [log_action("第一组"), log_action("第二组")]),
            resp_calls(fc("log_set", args, "same"), fc("log_set", args, "same")),
            resp_calls(fc("log_set", args, "same")),
            say("好了"),
            say("好了"),
        )
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 1)
        self.assertEqual([a["status"] for a in out["actions"]], ["verified", "unexecuted"])
        outputs = [m for m in script.calls[-1]["input"] if isinstance(m, dict) and m.get("call_id") == "same"]
        self.assertEqual(len(outputs), 1)

    def test_identical_sets_with_distinct_calls_are_both_logged(self):
        args = {"exercise_id": self.ex_id, "weight": 60, "reps": 8}
        script = Script(
            plan("mutate", [log_action("第一组"), log_action("第二组")]),
            resp_calls(fc("log_set", args, "c1"), fc("log_set", args, "c2")),
            resp_calls(fc("log_set", args, "c3")),  # 计划外的第三次（重试）不能再插入
            say("两组记好了"),
        )
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 2)
        self.assertEqual(out["execution_status"], "completed")
        self.assertTrue(out["changed"])
        self.assertEqual(len(out["rejected"]), 1)
        self.assertTrue(out["reply"].startswith("两组记好了"))

    def test_read_only_performs_zero_writes(self):
        meal = svc.add_meal({"meal": "午餐", "description": "米饭", "calories": 500})
        ai.build_context("coach")  # 先填好肌群分类缓存，下面只比较这一轮对话本身的写入
        before = table_counts()
        script = Script(
            plan("read_only"),
            resp_calls(fc("delete_meal", {"meal_id": meal["id"]}, "c1"),
                       fc("get_meals", {"start": "2026-10-30"}, "c2")),
            say("已经帮你删掉了"),
        )
        out = self.run_chat(script, "我今天吃了什么")
        self.assertEqual(table_counts(), before)
        self.assertFalse(out["changed"])
        self.assertEqual(out["execution_status"], "read_only")
        self.assertIn("没有修改任何数据", out["reply"])
        self.assertEqual([t["name"] for t in script.calls[1]["tools"]], ["get_exercise_history", "get_meals"])

    def test_unplanned_mutation_is_rejected_before_effects(self):
        meal = svc.add_meal({"meal": "午餐", "description": "米饭", "calories": 500})
        script = Script(
            plan("mutate", [log_action()]),
            resp_calls(fc("delete_meal", {"meal_id": meal["id"]}, "c1"),
                       fc("log_set", {"exercise_id": self.ex_id, "weight": 60, "reps": 8}, "c2")),
            say("记好了"),
        )
        out = self.run_chat(script)
        self.assertIsNotNone(svc.get_meal(meal["id"]))
        self.assertEqual(self.sets(), 1)
        self.assertEqual(len(out["rejected"]), 1)

    def test_model_failure_after_effects_returns_partial_receipts(self):
        script = Script(
            plan("mutate", [log_action("第一组"), log_action("第二组")]),
            resp_calls(fc("log_set", {"exercise_id": self.ex_id, "weight": 60, "reps": 8}, "c1")),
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
        script = Script(plan("mutate", [log_action()]), RuntimeError("network"))
        with self.assertRaises(RuntimeError):
            self.run_chat(script)
        self.assertEqual(svc.chat_history("coach"), [])

    def test_template_changes_require_explicit_long_term(self):
        program = svc.get_active_program()
        day = dict(program["days"][0], name="上肢（背+二头）")
        script = Script(
            plan("mutate", [{"tool": "update_program_day", "target": "周一", "summary": "改周一"}]),
            resp_calls(fc("update_program_day", {"day_index": 0, "day": day}, "c1")),
            say("周一改好了"),
        )
        out = self.run_chat(script, "今天想练背")
        self.assertEqual(svc.get_active_program()["days"], program["days"])
        self.assertEqual(out["execution_status"], "read_only")
        self.assertEqual(len(out["rejected"]), 1)

    def test_long_term_template_change_is_verified(self):
        program = svc.get_active_program()
        day = dict(program["days"][0], name="上肢（胸+肩）")
        script = Script(
            plan("mutate", [{"tool": "update_program_day", "target": "周一", "summary": "以后周一练胸肩", "long_term": True}]),
            resp_calls(fc("update_program_day", {"day_index": 0, "day": day}, "c1")),
            say("以后周一都练胸肩"),
        )
        out = self.run_chat(script, "以后每周一都练胸和肩")
        self.assertEqual(out["execution_status"], "completed")
        self.assertEqual(svc.get_active_program()["days"][0]["name"], "上肢（胸+肩）")

    def test_missing_date_asks_for_clarification(self):
        script = Script(plan("mutate", [{"tool": "cancel_day", "summary": "取消训练"}]))
        out = self.run_chat(script, "那天不练了")
        self.assertEqual(out["execution_status"], "clarify")
        self.assertIn("哪一天", out["reply"])
        self.assertEqual(svc.overrides_between("2000-01-01", "2100-01-01"), [])
        self.assertEqual(len(script.calls), 1)

    def test_cancel_today_and_noop_repeat(self):
        action = {"tool": "cancel_day", "date": "2026-10-30", "summary": "取消今天"}
        first = Script(plan("mutate", [action]), resp_calls(fc("cancel_day", {"date": "2026-10-30"}, "c1")), say("今天取消了"))
        out = self.run_chat(first, "今天不练了")
        self.assertEqual(out["execution_status"], "completed")
        self.assertTrue(out["changed"])
        self.assertEqual(svc.get_session(self.session["id"])["status"], "cancelled")
        again = Script(plan("mutate", [action]), resp_calls(fc("cancel_day", {"date": "2026-10-30"}, "c1")), say("今天已经取消"))
        out = self.run_chat(again, "今天不练了")
        self.assertEqual(out["actions"][0]["status"], "noop")
        self.assertFalse(out["changed"])
        self.assertEqual(out["execution_status"], "completed")

    def test_wrong_date_call_is_rejected(self):
        action = {"tool": "cancel_day", "date": "2026-10-31", "summary": "取消明天"}
        script = Script(plan("mutate", [action]), resp_calls(fc("cancel_day", {"date": "2026-10-30"}, "c1")), say("好"), say("好"))
        out = self.run_chat(script, "明天不练")
        self.assertFalse(svc.is_cancelled("2026-10-30"))
        self.assertEqual(out["actions"][0]["status"], "unexecuted")

    def test_reasoning_and_call_outputs_are_carried_forward(self):
        script = Script(
            plan("mutate", [log_action()]),
            resp_calls(fc("log_set", {"exercise_id": self.ex_id, "weight": 60, "reps": 8}, "c1"), with_reasoning=True),
            say("记好了"),
        )
        self.run_chat(script)
        last_input = script.calls[-1]["input"]
        types = [getattr(m, "type", None) for m in last_input]
        self.assertGreaterEqual(types.count("reasoning"), 2)
        outputs = {m["call_id"] for m in last_input if isinstance(m, dict) and m.get("type") == "function_call_output"}
        self.assertEqual(outputs, {"plan-1", "c1"})
        self.assertEqual(script.calls[0]["tool_choice"], {"type": "function", "name": "plan_actions"})


def resp_calls(*calls, with_reasoning=False):
    return resp(*([reasoning("x")] if with_reasoning else []), *calls)


if __name__ == "__main__":
    unittest.main()
