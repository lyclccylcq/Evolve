"""AC-1：教练改数据先计划、再由服务端执行并回读核对。
模型只列计划，修改由服务端执行；回读核对所有要求的字段；实际写入和是否符合要求分开报告；改了什么只由服务端生成。"""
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


def repair(*moves):
    changes = [{"slot": i, "exercises": items} for i, items in enumerate(moves, 1)]
    return resp(fc("repair_plan_days", {"changes": changes}, "repair-1"))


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
    def test_model_rounds_and_recheck_share_time_without_truncating_the_question(self):
        question = "合成提问" * 3000
        script = Script(plan("read_only"), calls(fc("get_meals", {"start": TODAY}, "c1")),
                        say("这组已记入今天的训练。"), plan("read_only", call_id="plan-2"))
        elapsed = iter([80, 30, 32, 3])
        with mock.patch.object(ai, "monotonic", return_value=1000) as timer:
            def respond(messages, **kwargs):
                timer.return_value += next(elapsed)
                return script(messages, **kwargs)

            out = self.run_chat(respond, question)
        self.assertFalse(out["changed"])
        self.assertEqual([call["timeout"].read for call in script.calls], [150, 70, 40, 8])
        self.assertEqual([call["timeout"].connect for call in script.calls], [15, 15, 15, 8])
        self.assertEqual(svc.chat_history("coach")[0]["content"], question)
        for call in script.calls:
            self.assertIn({"role": "user", "content": question}, call["input"])

    def test_expired_budget_stops_before_next_round_and_quota_charge(self):
        original = ai._run_tool
        with mock.patch.object(ai, "monotonic", return_value=1000) as timer:
            def slow_read(name, args):
                timer.return_value += ai.CHAT_MODEL_SECONDS
                return original(name, args)

            script = Script(plan("read_only"), calls(fc("get_meals", {"start": TODAY}, "c1")))
            with mock.patch.object(ai, "_run_tool", side_effect=slow_read), \
                    mock.patch.object(ai.ai_protocol, "complete", side_effect=lambda cfg, *a, **kw: script(*a, **kw)), \
                    mock.patch.object(ai, "DAILY_LIMIT", 20), mock.patch.object(svc, "take_ai_call") as quota, \
                    self.assertRaises(ai.ai_config.AIConfigError) as caught:
                ai.chat("coach", "今天吃了什么")
        self.assertEqual(caught.exception.status, 502)
        self.assertEqual(quota.call_count, 2)
        self.assertEqual(len(script.calls), 2)
        self.assertEqual(svc.chat_history("coach"), [])

    def test_late_mutation_is_discarded_without_history_or_writes(self):
        with mock.patch.object(ai, "monotonic", return_value=1000) as timer:
            def late_plan(*args, **kwargs):
                timer.return_value += ai.CHAT_MODEL_SECONDS + 1
                return plan("mutate", [act("log_set", self.log())])

            with self.assertRaisesRegex(ai.ai_config.AIConfigError, "回复超时"):
                self.run_chat(late_plan)
        self.assertEqual(self.sets(), 0)
        self.assertEqual(svc.chat_history("coach"), [])

    def test_planned_action_is_executed_by_host_without_model_tool_calls(self):
        meal = svc.add_meal({"meal": "午餐", "description": "米饭", "calories": 500})
        script = Script(plan("mutate", [act("log_set", self.log(), "记录卧推一组")]))
        out = self.run_chat(script, "卧推 60kg 做了 8 个")
        self.assertEqual([(s["weight"], s["reps"]) for s in svc.exercise_sets(self.ex_id)], [(60, 8)])
        self.assertTrue(out["changed"])
        self.assertEqual(out["execution_status"], "completed")
        self.assertEqual([a["status"] for a in out["actions"]], ["verified"])
        self.assertEqual(out["reply"], "已保存并核对：\n- 记录卧推一组")
        self.assertEqual(len(script.calls), 1)  # 只有计划这一次模型调用，模型没有机会自己说改了什么
        self.assertIsNotNone(svc.get_meal(meal["id"]))

    def test_partial_failure_is_reported_separately(self):
        real = ai._run_tool

        def fail_65(name, args):
            if name == "log_set" and args["weight"] == 65:
                raise svc.Conflict("器械被占用")
            return real(name, args)

        script = Script(plan("mutate", [act("log_set", self.log(), "第一组"), act("log_set", self.log(weight=65), "第二组")]))
        with mock.patch.object(ai, "_run_tool", fail_65):
            out = self.run_chat(script)
        self.assertEqual(self.sets(), 1)
        self.assertTrue(out["changed"])
        self.assertEqual(out["execution_status"], "partial")
        self.assertEqual([a["status"] for a in out["actions"]], ["verified", "failed"])
        self.assertIn("已保存并核对：\n- 第一组", out["reply"])
        self.assertIn("第 2 步未完成 · 第二组", out["reply"])
        self.assertIn("器械被占用", out["reply"])
        self.assertIn("刷新", out["reply"])
        self.assertNotIn("本次没有保存任何修改", out["reply"])

    def test_identical_planned_sets_are_both_logged(self):
        script = Script(plan("mutate", [act("log_set", self.log(), "第一组"), act("log_set", self.log(), "第二组")]))
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 2)
        self.assertEqual(out["execution_status"], "completed")

    def test_plain_read_only_answer_is_kept_verbatim(self):
        script = Script(plan("read_only"), say("今天练胸，注意肩胛收紧。"))
        out = self.run_chat(script, "今天练什么")
        self.assertEqual(out["reply"], "今天练胸，注意肩胛收紧。")
        self.assertEqual(len(script.calls), 2)
        self.assertEqual(out["execution_status"], "read_only")

    def test_false_acknowledgement_is_rechecked_and_executed(self):
        # 计划判断成了聊天，回复却说记好了：重新判断一次，是要记录就由服务端真的记下来
        script = Script(plan("read_only"), say("好的，这组已记入今天的训练。"),
                        plan("mutate", [act("log_set", self.log(), "记录卧推一组")], call_id="plan-2"))
        out = self.run_chat(script, "卧推 60kg 做了 8 个")
        self.assertEqual(self.sets(), 1)
        self.assertEqual(out["execution_status"], "completed")
        self.assertEqual(out["reply"], "已保存并核对：\n- 记录卧推一组")
        self.assertTrue(any(m.get("content") == ai.RECHECK_PROMPT for m in script.calls[2]["input"] if isinstance(m, dict)))

    def test_alternate_false_acknowledgements_are_never_forwarded(self):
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
                script = Script(plan("read_only"), say(ack), plan("read_only", call_id="plan-2"))
                out = self.run_chat(script, "卧推 60kg 做了 8 个")
                self.assertEqual(out["reply"], ai.NO_CHANGE_REPLY)
                self.assertEqual(self.sets(), 0)
                self.assertFalse(out["changed"])
                self.assertEqual(len(script.calls), 3)

    def test_completion_claim_detection(self):
        claims = ["这组已记入今天的训练。", "好的，保存到训练记录里了", "Done, logged 60kg x 8.", "给你登记上了！",
                  "训练页上已经有这一组了。", "OK, I've recorded that set for you.", "卧推 60kg×8 搞定",
                  "这一组算你完成了，同步到训练页。", "已经帮你删掉了", "周一改好了", "帮你把卧推改成 70kg",
                  "记下来了", "已取消明天的训练", "安排好了，明天练腿"]
        # 名词、建议、对已有数据的描述不算「改了」，照常转发
        fine = ["今天还没有饮食记录。", "报告里写了你的完成率很高。", "周计划里周三安排了有氧。", "完成 3 组后休息 90 秒。",
                "可以把重量改成 62.5kg。", "记得先热身。", "你已经连续练了三周，很稳。", "力量数据会在训练后自动更新。",
                "如果想取消哪天，告诉我日期。", "你的训练记录显示卧推进步了 5kg。"]
        for text in claims:
            self.assertEqual(ai.read_only_reply(text), ("", True), text)
        for text in fine:
            self.assertEqual(ai.read_only_reply(text), (text, False), text)

    def test_coaching_is_kept_when_separated_from_acknowledgement(self):
        script = Script(plan("read_only"), say("卧推注意收紧肩胛。这组已经记好了。下次可以试 62.5kg。"),
                        plan("read_only", call_id="plan-2"))
        out = self.run_chat(script)
        self.assertEqual(out["reply"], "卧推注意收紧肩胛。下次可以试 62.5kg。")

    def test_mutation_attempt_while_answering_is_rejected_then_planned(self):
        script = Script(plan("read_only"), calls(fc("log_set", self.log(), "c1")), say("好"),
                        plan("mutate", [act("log_set", self.log(), "记录卧推一组")], call_id="plan-2"))
        out = self.run_chat(script)
        self.assertEqual(len(out["rejected"]), 1)
        self.assertEqual(self.sets(), 1)  # 只有服务端按计划执行的那一次
        self.assertEqual(out["execution_status"], "completed")

    def test_read_only_performs_zero_writes(self):
        meal = svc.add_meal({"meal": "午餐", "description": "米饭", "calories": 500})
        ai.build_context("coach")  # 先填好肌群分类缓存，下面只比较这一轮对话本身的写入
        before = table_counts()
        script = Script(
            plan("read_only"),
            calls(fc("delete_meal", {"meal_id": meal["id"]}, "c1"), fc("get_meals", {"start": TODAY}, "c2"),
                  fc("get_day_plan", {"date": TODAY}, "c3")),
            say("已经帮你删掉了"),
            plan("read_only", call_id="plan-2"),
        )
        out = self.run_chat(script, "我今天吃了什么")
        self.assertEqual(table_counts(), before)
        self.assertFalse(out["changed"])
        self.assertEqual(out["execution_status"], "read_only")
        self.assertEqual(out["reply"], ai.NO_CHANGE_REPLY)
        self.assertEqual([t["name"] for t in script.calls[1]["tools"]],
                         ["get_day_plan", "get_exercise_history", "get_meals"])

    def test_bad_arguments_and_unknown_tool_are_rejected(self):
        script = Script(plan("read_only"), calls(fc("get_meals", "{bad json", "c1"), fc("drop_everything", {}, "c2")),
                        say("今天还没有饮食记录。"), plan("read_only", call_id="plan-2"))
        out = self.run_chat(script)
        self.assertEqual(len(out["rejected"]), 2)
        self.assertEqual(out["reply"], "今天还没有饮食记录。")
        self.assertEqual(self.sets(), 0)

    def test_answer_rounds_are_bounded(self):
        script = Script(plan("read_only"), calls(fc("get_meals", {"start": TODAY}, "c1")), say("今天还没有饮食记录。"))
        with mock.patch.object(ai, "MAX_TOOL_ROUNDS", 2):
            out = self.run_chat(script)
        self.assertEqual(script.calls[-1]["tool_choice"], "none")
        self.assertEqual(out["reply"], "今天还没有饮食记录。")

    def test_duplicate_call_id_runs_once(self):
        script = Script(plan("read_only"),
                        calls(fc("get_meals", {"start": TODAY}, "same"), fc("get_meals", {"start": TODAY}, "same")),
                        say("今天还没有饮食记录。"))
        self.run_chat(script)
        outputs = [m for m in script.calls[-1]["input"] if isinstance(m, dict) and m.get("call_id") == "same"]
        self.assertEqual(len(outputs), 1)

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

    def test_guessed_new_record_id_needs_clarification(self):
        guess = max(self.ex_id, self.ex2_id) + 1  # 还不存在、模型猜的新动作 id
        script = Script(plan("mutate", [
            act("add_session_exercise", {"session_id": self.session["id"], "exercise": dict(BENCH, name="椭圆机")}),
            act("log_set", self.log(guess, 0, 30)),
        ]))
        out = self.run_chat(script)
        self.assertEqual(out["execution_status"], "clarify")
        self.assertEqual(len(svc.get_session(self.session["id"])["exercises"]), 2)

    def test_empty_string_deletes_profile_field(self):
        svc.update_profile({"injuries": "膝盖"})
        out = self.run_chat(Script(plan("mutate", [act("update_profile", {"injuries": ""})])))
        self.assertEqual(out["execution_status"], "completed")
        self.assertNotIn("injuries", svc.get_profile())

    def test_malformed_plan_never_claims_completion(self):
        script = Script(resp(fc("plan_actions", "{broken", "plan-1")), say("已经帮你记上了 60kg×8"),
                        resp(fc("plan_actions", "{broken", "plan-2")))
        out = self.run_chat(script)
        self.assertEqual(self.sets(), 0)
        self.assertEqual(out["reply"], ai.NO_CHANGE_REPLY)

    def test_model_failure_raises_without_writes(self):
        for script in (Script(RuntimeError("network")), Script(plan("read_only"), RuntimeError("network"))):
            with self.subTest(calls=len(script.steps)):
                with self.assertRaises(RuntimeError):
                    self.run_chat(script)
                self.assertEqual(svc.chat_history("coach"), [])
                self.assertEqual(self.sets(), 0)

    def test_template_changes_require_explicit_long_term(self):
        program = svc.get_active_program()
        day = dict(program["days"][0], name="上肢（背+二头）")
        args = {"day_index": 0, "day": day}
        script = Script(plan("mutate", [act("update_program_day", args, "改周一")]), say("周一改好了"),
                        plan("mutate", [act("update_program_day", args, "改周一")], call_id="plan-2"))
        out = self.run_chat(script, "今天想练背")
        self.assertEqual(svc.get_active_program()["days"], program["days"])
        self.assertEqual(out["execution_status"], "read_only")
        self.assertEqual(out["reply"], ai.NO_CHANGE_REPLY + "\n\n" + ai.TEMPLATE_HINT)

    def test_long_term_template_change_is_verified(self):
        program = svc.get_active_program()
        args = {"day_index": 0, "day": dict(program["days"][0], name="上肢（胸+肩）")}
        out = self.run_chat(Script(plan("mutate", [act("update_program_day", args, "以后周一练胸肩", long_term=True)])),
                            "以后每周一都练胸和肩")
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
        self.assertEqual(self.sets(), 0)
        self.assertFalse(out["changed"])
        self.assertIn("分几次", out["reply"])
        self.assertEqual(len(script.calls), 1)

    def test_cancel_today_and_noop_repeat(self):
        args = {"date": TODAY}
        out = self.run_chat(Script(plan("mutate", [act("cancel_day", args, "取消今天")])), "今天不练了")
        self.assertEqual(out["execution_status"], "completed")
        self.assertTrue(out["changed"])
        self.assertEqual(svc.get_session(self.session["id"])["status"], "cancelled")
        out = self.run_chat(Script(plan("mutate", [act("cancel_day", args, "取消今天")])), "今天不练了")
        self.assertEqual(out["actions"][0]["status"], "noop")
        self.assertFalse(out["changed"])
        self.assertEqual(out["execution_status"], "completed")

    def test_reasoning_and_call_outputs_are_carried_forward(self):
        script = Script(plan("read_only"), calls(fc("get_meals", {"start": TODAY}, "c1"), with_reasoning=True),
                        say("今天还没有饮食记录。"))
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
        self.assertEqual(json.loads(plan_output["output"])["mode"], "read_only")


class FailureReportTest(Base):
    @staticmethod
    def edit(index, day):
        return act("update_program_day", {"day_index": index, "day": day}, "调整固定计划", long_term=True)

    def test_duration_limit_points_to_first_step_and_groups_blocked_days(self):
        svc.update_profile({"session_minutes": "35"})
        original = svc.get_active_program()
        actions = [self.edit(0, WEEK[1]), self.edit(2, WEEK[3]), self.edit(4, WEEK[3])]
        script = Script(plan("mutate", actions), repair())
        with mock.patch.object(ai, "_run_tool", wraps=ai._run_tool) as run, \
                self.assertLogs("evolve.agent", "INFO") as logs:
            out = self.run_chat(script)
        self.assertEqual((len(script.calls), run.call_count), (2, 0))
        self.assertEqual(svc.get_active_program(), original)
        self.assertEqual(out["execution_status"], "failed")
        self.assertFalse(out["changed"])
        failure, *skipped = out["actions"]
        self.assertEqual(failure["reason_code"], "duration_limit")
        self.assertIn("精简", failure["suggestion"])
        self.assertEqual([a["blocked_by"] for a in skipped], [1, 1])
        self.assertEqual([a["status"] for a in skipped], ["unexecuted"] * 2)
        reply = out["reply"]
        self.assertEqual(reply.count("已跳过"), 1)
        for term in ("周一", "36 分钟", "35 分钟", "拉伸", "精简", "第 1 步未成功", "周三", "周五", "没有保存任何修改"):
            self.assertIn(term, reply)
        self.assertEqual(svc.chat_history("coach")[-1]["content"], reply)
        self.assertIn("reason=duration_limit", logs.output[0])
        self.assertNotIn("35", logs.output[0])
        self.assertNotIn("调整固定计划", logs.output[0])

    def test_equipment_failure_names_the_move_only_in_personal_reply(self):
        svc.set_equipment([])
        with self.assertLogs("evolve.agent", "INFO") as logs:
            out = self.run_chat(Script(plan("mutate", [self.edit(2, WEEK[0])]), repair()))
        self.assertIn("杠铃卧推", out["reply"])
        self.assertIn("替换", out["reply"])
        self.assertIn("周三", out["reply"])
        self.assertIn("reason=equipment_missing", logs.output[0])
        self.assertNotIn("杠铃卧推", str(logs.output))
        self.assertFalse(out["changed"])

    def test_missing_week_is_distinct_from_invalid_index_and_invalid_day(self):
        bad_stretch = dict(BENCH, kind="stretch", reps="20秒")
        cases = [
            (self.edit(8, WEEK[3]), "weekday_range", "周几"),
            (self.edit(1, dict(WEEK[1], exercises=[BENCH])), "day_type", "有氧日"),
            (self.edit(1, dict(WEEK[0], exercises=[])), "empty_day", "补充动作"),
            (self.edit(1, dict(WEEK[0], exercises=[bad_stretch])), "stretch_format", "整分钟"),
            (self.edit(1, dict(WEEK[0], exercises=[BENCH] * 15)), "move_limit", "14 个"),
        ]
        for edit, code, phrase in cases:
            with self.subTest(code=code):
                script = Script(plan("mutate", [edit]), repair())
                out = self.run_chat(script)
                self.assertEqual(len(script.calls), 1 if code == "weekday_range" else 2)
                self.assertEqual(out["actions"][0]["reason_code"], code)
                self.assertIn(phrase, out["reply"])
                self.assertFalse(out["changed"])
        fresh_db()
        out = self.run_chat(Script(plan("mutate", [self.edit(2, WEEK[3])])))
        self.assertEqual(out["actions"][0]["reason_code"], "no_weekly_plan")
        self.assertIn("制定一周计划", out["reply"])
        self.assertIn("具体日期", out["reply"])
        self.assertIsNone(svc.get_active_program())

    def test_whole_week_names_the_conflicting_day(self):
        svc.update_profile({"session_minutes": "20"})
        action = act("set_program", {"name": "新计划", "description": "合成", "days": WEEK}, long_term=True)
        out = self.run_chat(Script(plan("mutate", [action]), repair()))
        self.assertIn("周二", out["reply"])
        self.assertIn("20 分钟", out["reply"])
        self.assertFalse(out["changed"])

    def test_empty_and_internal_errors_have_a_safe_reason_and_guidance(self):
        for error in (RuntimeError(), RuntimeError("sensitive-marker"), ValueError("sensitive-marker")):
            with self.subTest(error=type(error)), self.assertLogs("evolve.agent", "INFO") as logs, \
                    mock.patch.object(ai, "_run_tool", side_effect=error):
                out = self.run_chat(Script(plan("mutate", [self.edit(2, WEEK[3])])))
            failed = out["actions"][0]
            self.assertTrue(failed["detail"] and failed["suggestion"])
            self.assertIn(failed["detail"], out["reply"])
            self.assertIn(failed["suggestion"], out["reply"])
            self.assertNotIn("sensitive-marker", str(out) + str(logs.output))


class PlanRepairTest(Base):
    def setUp(self):
        super().setUp()
        svc.update_profile({"session_minutes": "35"})
        self.week = svc.get_active_program()
        self.edit = FailureReportTest.edit
        self.long = self.edit(0, WEEK[1])
        self.moves = [dict(WEEK[1]["exercises"][0], reps="29分钟")]
        self.whole = act("set_program", {"name": "新计划", "description": "合成", "days": WEEK}, long_term=True)
        self.date = "2026-11-01"
        self.daily = act("set_day_plan", {"date": self.date, "day": WEEK[1]})

    def test_repair_precedes_all_writes_and_uses_only_draft_tool(self):
        script = Script(plan("mutate", [self.edit(3, WEEK[2]), self.long]), repair(self.moves))
        original = ai._run_tool
        order = []

        def run(tool, args):
            self.assertEqual(len(script.calls), 2)
            order.append(args["day_index"])
            return original(tool, args)

        with mock.patch.object(ai, "_run_tool", run):
            out = self.run_chat(script, "请调整每周一和周四的固定训练")
        self.assertEqual(order, [3, 0])
        retry = script.calls[1]
        self.assertEqual([t["name"] for t in retry["tools"]], ["repair_plan_days"])
        self.assertEqual(retry["tool_choice"], {"type": "function", "name": "repair_plan_days"})
        self.assertNotIn("repair_plan_days", ai.TOOLS_BY_NAME)
        [issue] = json.loads(retry["input"][-1]["content"])["待修正"]
        self.assertEqual((issue["日期"], issue["code"]), ("周一", "duration_limit"))
        self.assertIn("35 分钟", issue["原因"])
        self.assertEqual(out["execution_status"], "completed")
        self.assertEqual(out["actions"][1]["repair_reasons"], ["duration_limit"])
        self.assertNotIn("repair_reasons", out["actions"][0])
        self.assertIn("自动调整", out["reply"])
        self.assertIn("原安排超出时长限制", out["reply"])
        self.assertNotIn("30分钟", out["reply"])
        self.assertEqual(svc.get_active_program()["days"][0]["exercises"], self.moves)
        self.assertEqual(svc.get_active_program()["days"][3], WEEK[2])
        self.assertEqual([m["role"] for m in svc.chat_history("coach")], ["user", "assistant"])
        self.assertEqual(svc.chat_history("coach")[-1]["content"], out["reply"])

    def test_new_week_repairs_two_days_in_one_round_and_keeps_five(self):
        short = [dict(self.moves[0], reps="18分钟")]
        script = Script(plan("mutate", [self.whole]), repair(self.moves, short))
        out = self.run_chat(script, "重做一周计划")
        self.assertEqual(len(script.calls), 2)
        self.assertEqual(out["execution_status"], "completed")
        expected = copy.deepcopy(WEEK)
        expected[1]["exercises"], expected[5]["exercises"] = self.moves, short
        self.assertEqual(svc.get_active_program()["days"], expected)
        self.assertIn("周二", out["reply"])
        self.assertIn("周六", out["reply"])

    def test_date_repair_replaces_missing_gear_and_never_starts_session_or_changes_week(self):
        svc.set_equipment([])
        moves = [dict(self.moves[0], name="快走")]
        script = Script(plan("mutate", [self.daily]), repair(moves))
        out = self.run_chat(script, "周日用现有器材练有氧")
        self.assertEqual(out["execution_status"], "completed")
        self.assertEqual(out["actions"][0]["repair_reasons"], ["equipment_missing"])
        self.assertEqual(svc.get_day_plan(self.date)["day"]["exercises"][0]["name"], "快走")
        self.assertEqual(svc.get_active_program(), self.week)
        self.assertEqual(svc.get_active_session()["id"], self.session["id"])

    def test_second_round_gets_only_latest_rejected_day_and_latest_rule(self):
        svc.set_equipment(["barbell", "flat_bench", "power_rack"])
        first = [dict(self.moves[0], name="快走")]
        too_long = [dict(first[0], reps="32分钟")]
        last = [dict(first[0], reps="25分钟")]
        script = Script(plan("mutate", [self.whole]), repair(first, too_long), repair(last))
        original = ai._run_tool
        def run(name, args):
            self.assertEqual(len(script.calls), 3)
            self.assertEqual(svc.get_active_program(), self.week)
            return original(name, args)

        stages = []
        with mock.patch.object(ai, "_run_tool", side_effect=run) as save, mock.patch.object(ai, "_complete", script):
            out = ai.chat("coach", "按现有器材和时间排一周", progress=lambda *step: stages.append(step))
        self.assertEqual(stages, [
            ("prepare",), ("model",), ("validate",),
            ("repair", 1, 2), ("validate_repair", 1, 2),
            ("repair", 2, 2), ("validate_repair", 2, 2),
            ("execute",), ("history",),
        ])
        self.assertEqual((out["execution_status"], save.call_count), ("completed", 1))
        prompts = [json.loads(c["input"][-1]["content"]) for c in script.calls[1:]]
        self.assertEqual([p["修正轮次"] for p in prompts], [1, 2])
        self.assertEqual([x["code"] for x in prompts[0]["待修正"]], ["equipment_missing"] * 2)
        [remaining] = prompts[1]["待修正"]
        self.assertEqual((remaining["日期"], remaining["code"]), ("周六", "duration_limit"))
        self.assertEqual(remaining["草稿"]["exercises"], too_long)
        self.assertIn("38 分钟", remaining["原因"])
        days = svc.get_active_program()["days"]
        self.assertEqual((days[1]["exercises"], days[5]["exercises"]), (first, last))
        self.assertEqual(len(svc.chat_history("coach")), 2)

    def test_rejects_wrong_tools_extra_fields_wrong_slots_and_another_invalid_plan(self):
        row = {"slot": 1, "exercises": self.moves}
        def result(changes):
            return resp(fc("repair_plan_days", {"changes": changes}, "r"))
        for i, attempt in enumerate((
            say("修改成功"), plan("mutate", [act("log_set", self.log())]), result([dict(row, day_index=2)]),
            result([dict(row, slot=True)]), result([dict(row, slot=2)]), result([row, row]),
            repair([]), repair([BENCH]), repair([dict(self.moves[0], name="快走")]),
            calls(fc("repair_plan_days", {"changes": [row]}, "a"), fc("cancel_day", {"date": TODAY}, "b")),
        )):
            with self.subTest(case=i), mock.patch.object(ai, "_run_tool") as run:
                script = Script(plan("mutate", [self.long]), attempt)
                out = self.run_chat(script, "保持椭圆机训练")
                self.assertEqual(len(script.calls), 2)
                run.assert_not_called()
                self.assertFalse(out["changed"])
                self.assertIn("35 分钟", out["reply"])
                self.assertEqual(svc.get_active_program(), self.week)

    def test_mixed_writes_and_valid_plans_do_not_trigger_repair(self):
        script = Script(plan("mutate", [act("log_set", self.log()), self.long]))
        out = self.run_chat(script)
        self.assertEqual((out["execution_status"], self.sets(), len(script.calls)), ("partial", 1, 1))
        script = Script(plan("mutate", [self.edit(2, WEEK[3])]))
        self.assertEqual(self.run_chat(script)["execution_status"], "completed")
        self.assertEqual(len(script.calls), 1)

    def test_named_prescription_cannot_be_shortened_or_made_heavier(self):
        for moves in (self.moves, [dict(self.moves[0], weight=5)]):
            with self.subTest(moves=moves):
                script = Script(plan("mutate", [self.long]), repair(moves))
                out = self.run_chat(script, "周一必须保留椭圆机 30 分钟")
                self.assertFalse(out["changed"])
                self.assertIn("没有保存任何修改", out["reply"])
                self.assertEqual(svc.get_active_program(), self.week)
        weighted = [dict(self.moves[0], weight=5)]
        out = self.run_chat(Script(plan("mutate", [self.long]), repair(weighted)), "缩短周一训练")
        self.assertFalse(out["changed"])

    def test_intervening_write_before_commit_wins_even_after_repair_validation(self):
        for mode in ("whole", "weekday", "date"):
            with self.subTest(mode=mode):
                make_program()
                original = ai._run_tool
                def race(name, args):
                    if mode == "date":
                        svc.save_day_plan(self.date, WEEK[3])
                    else:
                        svc.update_program_day(0, WEEK[3])
                    return original(name, args)
                action = {"whole": self.whole, "weekday": self.long, "date": self.daily}[mode]
                correction = repair(self.moves, self.moves) if mode == "whole" else repair(self.moves)
                with mock.patch.object(ai, "_run_tool", side_effect=race) as run:
                    out = self.run_chat(Script(plan("mutate", [action]), correction))
                self.assertEqual(run.call_count, 1)
                self.assertEqual(out["actions"][0]["reason_code"], "conflict")
                if mode == "date":
                    self.assertEqual(svc.get_day_plan(self.date)["day"], WEEK[3])
                else:
                    self.assertEqual(svc.get_active_program()["days"][0], WEEK[3])

    def test_rejected_second_correction_leaves_entire_batch_unwritten(self):
        script = Script(plan("mutate", [self.long, self.edit(2, WEEK[1])]),
                        repair(self.moves, WEEK[1]["exercises"]), repair([dict(self.moves[0], reps="40分钟")]))
        with mock.patch.object(ai, "_run_tool") as run:
            out = self.run_chat(script)
        run.assert_not_called()
        self.assertEqual(svc.get_active_program(), self.week)
        self.assertEqual(out["actions"][0]["args"]["day"], WEEK[1])
        self.assertEqual(len(script.calls), 3)
        self.assertEqual(out["actions"][0]["blocked_by"], 2)
        self.assertIn("周三", out["reply"])
        self.assertIn("46 分钟", out["reply"])
        self.assertIn("已自动调整 2 次", out["reply"])
        self.assertNotIn("可以回复", out["reply"])
        self.assertEqual(out["reply"].count("仍未通过"), 1)
        self.assertIn("没有保存任何修改", out["reply"])

    def test_second_round_cannot_switch_target_raise_load_or_change_named_duration(self):
        invalid = [dict(self.moves[0], weight=-1, reps="30分钟")]
        for final in (repair(self.moves), repair([dict(self.moves[0], weight=5)]),
                      repair(self.moves, self.moves), plan("mutate", [act("log_set", self.log())]), repair(invalid)):
            with self.subTest(final=final), mock.patch.object(ai, "_run_tool") as run:
                script = Script(plan("mutate", [self.long]), repair(invalid), final)
                out = self.run_chat(script, "必须保留椭圆机 30 分钟")
                self.assertEqual(len(script.calls), 3)
                self.assertFalse(out["changed"])
                run.assert_not_called()
                self.assertEqual(svc.get_active_program(), self.week)

    def test_second_round_observes_shared_deadline_and_concurrent_edit(self):
        with mock.patch.object(ai, "monotonic", return_value=1000) as timer:
            replies = iter([plan("mutate", [self.long]), repair(WEEK[1]["exercises"]), repair(self.moves)])
            remaining = []
            def delayed(messages, **kwargs):
                remaining.append(kwargs["timeout"].read)
                timer.return_value += 51
                return next(replies)
            out = self.run_chat(delayed)
        self.assertEqual(remaining[-1], 48)
        self.assertFalse(out["changed"])
        self.assertIn("超时", out["reply"])
        self.assertEqual(svc.get_active_program(), self.week)

        replies = iter([plan("mutate", [self.long]), repair(WEEK[1]["exercises"]), repair(self.moves)])
        def race(messages, **kwargs):
            if kwargs["tool_choice"]["name"] == "repair_plan_days" and json.loads(messages[-1]["content"])["修正轮次"] == 2:
                svc.update_program_day(0, WEEK[3])
            return next(replies)
        out = self.run_chat(race)
        self.assertFalse(out["changed"])
        self.assertIn("刷新核对", out["reply"])
        self.assertEqual(svc.get_active_program()["days"][0], WEEK[3])

    def test_invalid_optional_value_is_explained_before_estimating_time(self):
        day = dict(WEEK[1], exercises=[dict(self.moves[0], rest_sec=None)])
        script = Script(plan("mutate", [self.edit(1, day)]), repair(self.moves))
        out = self.run_chat(script)
        self.assertEqual(out["execution_status"], "completed")
        self.assertEqual(out["actions"][0]["repair_reasons"], ["day_format"])

    def test_quota_or_timeout_cannot_save_or_retry(self):
        with mock.patch.object(ai, "DAILY_LIMIT", 1), mock.patch.object(svc, "take_ai_call", side_effect=[True, False]), \
                mock.patch.object(ai.ai_protocol, "complete", return_value=plan("mutate", [self.long])) as model:
            out = ai.chat("coach", "请调整周一")
            self.assertEqual(model.call_count, 1)
            self.assertIn("额度", out["reply"])
            self.assertEqual(out["diagnosis"], "evolve_daily_limit")
            self.assertEqual(out["actions"][0]["reason_code"], "duration_limit")
        with mock.patch.object(ai, "monotonic", return_value=1000) as timer:
            def slow(messages, **kwargs):
                if kwargs["tool_choice"]["name"] == "plan_actions":
                    timer.return_value += 110
                    return plan("mutate", [self.long])
                self.assertEqual(kwargs["timeout"].read, 40)
                timer.return_value += 41
                return repair(self.moves)
            out = self.run_chat(slow)
        self.assertFalse(out["changed"])
        self.assertIn("超时", out["reply"])
        self.assertEqual(out["diagnosis"], "ai_timeout")
        self.assertEqual(svc.get_active_program(), self.week)

    def test_concurrent_edit_during_repair_is_kept(self):
        for kind in ("week", "date", "profile"):
            with self.subTest(kind=kind):
                def changing(messages, **kwargs):
                    if kwargs["tool_choice"]["name"] == "plan_actions":
                        return plan("mutate", [self.daily if kind == "date" else self.long])
                    if kind == "week":
                        svc.update_program_day(0, WEEK[3])
                    elif kind == "date":
                        svc.save_day_plan(self.date, WEEK[3])
                    else:
                        svc.update_profile({"session_minutes": "40"})
                    return repair(self.moves)
                out = self.run_chat(changing)
                self.assertFalse(out["changed"])
                self.assertIn("刷新核对", out["reply"])
        self.assertEqual(svc.get_day_plan(self.date)["day"], WEEK[3])
        self.assertEqual(svc.get_active_program()["days"][0], WEEK[3])


class EffectTrackingTest(Base):
    def run_with(self, run):
        calls_made = []

        def counting(name, args):
            calls_made.append(name)
            return run(name, args)

        with mock.patch.object(ai, "_run_tool", counting):
            out = self.run_chat(Script(plan("mutate", [act("log_set", self.log())])))
        return out, calls_made.count("log_set")

    def test_readback_mismatch_keeps_observed_change_and_is_not_retried(self):
        real = ai._run_tool
        out, attempts = self.run_with(lambda n, a: real(n, dict(a, weight=61) if n == "log_set" else a))
        self.assertEqual((self.sets(), attempts), (1, 1))  # 没有重试插入
        self.assertEqual(out["actions"][0]["status"], "failed")
        self.assertTrue(out["actions"][0]["uncertain"])
        self.assertTrue(out["changed"])  # 数据确实变了，App 要刷新
        self.assertEqual(out["execution_status"], "partial")
        self.assertIn("部分改动", out["reply"])

    def test_readback_failure_without_write_is_not_retried(self):
        real = ai._run_tool
        out, attempts = self.run_with(lambda n, a: svc.get_session(self.session["id"]) if n == "log_set" else real(n, a))
        self.assertEqual(out["actions"][0]["status"], "failed")
        self.assertFalse(out["changed"])
        self.assertEqual(attempts, 1)
        self.assertIn("核对", out["reply"])
        self.assertNotIn("没有保存任何修改", out["reply"])

    def test_exception_after_partial_write_is_reported(self):
        real = ai._run_tool

        def write_then_fail(name, args):
            out = real(name, args)
            if name == "log_set":
                raise RuntimeError("连接中断")
            return out

        out, attempts = self.run_with(write_then_fail)
        self.assertEqual((self.sets(), attempts), (1, 1))  # 已经写入，不再重试
        self.assertIn("不要重复提交", out["reply"])
        self.assertNotIn("稍后重试", out["reply"])
        self.assertTrue(out["changed"])
        self.assertTrue(out["actions"][0]["uncertain"])

    def test_exception_without_write_can_retry_once(self):
        real = ai._run_tool
        failures = [RuntimeError("busy")]

        def flaky(name, args):
            if name == "log_set" and failures:
                raise failures.pop()
            return real(name, args)

        out, attempts = self.run_with(flaky)
        self.assertEqual((self.sets(), attempts), (1, 2))
        self.assertEqual(out["actions"][0]["status"], "verified")
        self.assertNotIn("reason_code", out["actions"][0])
        self.assertNotIn("suggestion", out["actions"][0])


class WholeSessionTest(Base):
    """整体重排今天的训练：比对完整的最终训练，包括多出来的动作和已经记录的组"""

    def bench_workout(self):
        moves = svc.get_active_session()["exercises"]
        self.assertEqual([(ex["name"], ex["kind"], ex["sets"]) for ex in moves[-3:]],
                         [(name, "stretch", []) for name in ("扶墙拉伸胸肌", "横臂拉伸肩后侧", "过顶拉伸肱三头肌")])
        return moves[:-3]

    def run_executor(self, args, run):
        planned = agent.parse_plan(json.dumps({"mode": "mutate", "actions": [act("set_today_session", args)]}),
                                   ai.MUTATING_SCHEMAS)
        agent.Executor(planned, run, set(ai.TOOLS_BY_NAME)).run()
        return planned.actions[0]

    def test_only_a_requested_removes_b(self):
        args = {"title": "只练卧推", "day_index": 4, "exercises": [BENCH]}
        action = self.run_executor(args, ai._run_tool)
        self.assertEqual(action.status, "verified", action.detail)
        self.assertEqual([e["name"] for e in self.bench_workout()], ["杠铃卧推"])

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
        names = [(e["name"], len(e["sets"])) for e in self.bench_workout()]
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
                for e in self.bench_workout()]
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
        script = Script(plan("mutate", [act("add_session_exercise", self.add(), "加椭圆机"),
                                        act("log_set", self.log_ref(1), "记录椭圆机 30 分钟")]))
        out = self.run_chat(script, "加个椭圆机，做了 30 分钟")
        self.assertEqual(out["execution_status"], "completed")
        [new_id] = self.new_ids()
        self.assertEqual(out["actions"][0]["produced"], {"exercise_id": new_id})  # 来自服务端回读的新记录
        self.assertEqual([s["reps"] for s in svc.exercise_sets(new_id)], [30])
        self.assertEqual((self.sets(self.ex_id), self.sets(self.ex2_id)), (0, 0))

    def test_failed_predecessor_blocks_dependent(self):
        real = ai._run_tool
        script = Script(plan("mutate", [act("add_session_exercise", self.add()), act("log_set", self.log_ref(1))]))
        with mock.patch.object(ai, "_run_tool",
                               lambda n, a: (_ for _ in ()).throw(RuntimeError("down")) if n == "add_session_exercise"
                               else real(n, a)):
            out = self.run_chat(script)
        self.assertEqual([a["status"] for a in out["actions"]], ["failed", "unexecuted"])
        self.assertIn("依赖", out["actions"][1]["detail"])
        self.assertEqual(out["actions"][1]["blocked_by"], 1)
        self.assertIn("依赖第 1 步", out["reply"])
        self.assertEqual((self.new_ids(), self.sets(self.ex_id)), ([], 0))

    def test_duplicate_names_resolve_to_their_own_rows(self):
        script = Script(plan("mutate", [act("add_session_exercise", self.add(), "椭圆机 1"),
                                        act("add_session_exercise", self.add(), "椭圆机 2"),
                                        act("log_set", self.log_ref(2, 20)), act("log_set", self.log_ref(1, 30))]))
        out = self.run_chat(script, "两台椭圆机")
        self.assertEqual(out["execution_status"], "completed")
        first, second = self.new_ids()
        self.assertEqual([s["reps"] for s in svc.exercise_sets(first)], [30])
        self.assertEqual([s["reps"] for s in svc.exercise_sets(second)], [20])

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
    """同一个目标上的几步按计划顺序执行；前面的没成功，后面的不执行"""

    def run_plan(self, actions, fail):
        real = ai._run_tool
        order = []

        def run(name, args):
            order.append((name, args.get("weight")))
            if fail(name, args):
                raise RuntimeError("busy")
            return real(name, args)

        with mock.patch.object(ai, "_run_tool", run):
            return self.run_chat(Script(plan("mutate", actions))), order

    def weights(self):
        return [act("update_session_exercise", {"exercise_id": self.ex_id, "weight": 70}, "改成 70"),
                act("update_session_exercise", {"exercise_id": self.ex_id, "weight": 80}, "改成 80")]

    def test_retry_happens_before_later_step(self):
        failures = [True]
        out, order = self.run_plan(self.weights(), lambda n, a: a.get("weight") == 70 and failures and failures.pop())
        self.assertEqual(order, [("update_session_exercise", 70)] * 2 + [("update_session_exercise", 80)])
        self.assertEqual(svc.get_exercise(self.ex_id)["target_weight"], 80)
        self.assertEqual(out["execution_status"], "completed")

    def test_earlier_permanent_failure_blocks_later(self):
        out, order = self.run_plan(self.weights(), lambda n, a: a.get("weight") == 70)
        self.assertEqual(order, [("update_session_exercise", 70)] * 2)
        self.assertEqual(svc.get_exercise(self.ex_id)["target_weight"], 60)
        self.assertEqual([a["status"] for a in out["actions"]], ["failed", "unexecuted"])
        self.assertIn("已跳过", out["reply"])
        self.assertIn("第 2 步 · 改成 80", out["reply"])
        self.assertIn("第 1 步未成功", out["reply"])
        self.assertIn("同一条记录", out["reply"])
        self.assertEqual(out["actions"][1]["blocked_by"], 1)
        self.assertEqual(out["execution_status"], "failed")

    def test_failed_replan_blocks_later_edits_of_the_session(self):
        # 先整体重排今天、再加一个动作：重排没成功时不能加，否则之后的重排会把加的动作替换掉
        day = {"title": "上肢", "day_index": 4, "exercises": [BENCH]}
        add = {"session_id": self.session["id"], "exercise": dict(SQUAT, name="哈克深蹲")}
        out, _ = self.run_plan([act("set_today_session", day), act("add_session_exercise", add)],
                               lambda n, a: n == "set_today_session")
        self.assertEqual([a["status"] for a in out["actions"]], ["failed", "unexecuted"])
        self.assertEqual([e["name"] for e in svc.get_active_session()["exercises"]], ["杠铃卧推", "深蹲"])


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
        with self.snapshot_failing_on({2}):  # 第 1 次是执行前，第 2 次是写入之后
            out = self.run_chat(Script(plan("mutate", [act("log_set", self.log())])))
        self.assertEqual(self.sets(), 1)  # 不再重试插入
        action = out["actions"][0]
        self.assertEqual((action["status"], action["uncertain"], action["changed"]), ("failed", True, True))
        self.assertTrue(out["changed"])
        self.assertEqual(out["execution_status"], "partial")
        self.assertIn("无法回读", out["reply"])

    def test_preflight_failure_does_not_execute(self):
        with self.snapshot_failing_on({1}):
            out = self.run_chat(Script(plan("mutate", [act("log_set", self.log())])))
        self.assertEqual(self.sets(), 1)  # 第一次没执行，重试那次执行了
        self.assertEqual(out["actions"][0]["status"], "verified")


class FieldVerificationTest(Base):
    """每类修改都注入一个字段错误：回读必须发现；不注入时必须通过"""

    def execute(self, tool, args, corrupt=None):
        planned = agent.parse_plan(json.dumps({"mode": "mutate", "actions": [act(tool, args, long_term=True)]}),
                                   ai.MUTATING_SCHEMAS)
        self.assertEqual(planned.mode, "mutate", tool)
        run = ai._run_tool if corrupt is None else (lambda n, a: ai._run_tool(n, corrupt(copy.deepcopy(a))))
        agent.Executor(planned, run, set(ai.TOOLS_BY_NAME)).run()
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
