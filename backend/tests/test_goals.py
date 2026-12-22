"""计划模式和复测按服务端账号时区工作。"""
import json
import unittest
from datetime import datetime, timezone, timedelta
from unittest import mock

from .support import WEEK, Script, ai, clock, db, fc, fresh_db, make_program, plan, resp, svc
from app import coach_review, personal, training

BASE = {"height_cm": "170", "weight_kg": "80", "age": "25", "days_per_week": "3", "session_minutes": "60"}
LOSS = {"plan_mode": "fat_loss", "plan_target_kg": "72", "plan_weeks": "16"}
LIFT = {"plan_mode": "strength", "plan_target_kg": "60", "plan_weeks": "12",
        "plan_exercise": "杠铃卧推", "plan_reps": "5"}


class GoalsTest(unittest.TestCase):
    def setUp(self):
        fresh_db()
        self.start = datetime(2026, 12, 31, 16, 15, tzinfo=timezone.utc)
        scope = clock.using("Asia/Shanghai", self.start)
        scope.__enter__()
        self.addCleanup(scope.__exit__, None, None, None)

    def view(self):
        return personal.home()["goal_plan"]

    def first_week(self, concurrent=False):
        svc.update_profile(BASE | LIFT)
        draft = plan("mutate", [{"tool": "set_program", "long_term": True, "summary": "制定周计划",
                                "args": {"name": "目标周计划", "description": "力量练习", "days": WEEK}}])

        def complete(messages, **kwargs):
            self.assertIn("杠铃卧推 60 kg × 5 次", messages[1]["content"])
            if concurrent:
                make_program()
            return draft

        with mock.patch.object(ai, "_complete", side_effect=complete) as call:
            output = ai.chat("coach", "请按计划模式制定并保存以后每周执行的七天周计划。")
        self.assertEqual(1, call.call_count)
        self.assertTrue(self.view()["has_program"])
        return output

    def test_first_plan_is_verified_and_saved(self):
        result = self.first_week()
        self.assertTrue(result["changed"])
        self.assertEqual("目标周计划", svc.get_active_program()["name"])
        self.assertEqual(7, len(svc.get_active_program()["days"]))

    def test_concurrent_first_program_is_not_replaced(self):
        result = self.first_week(concurrent=True)
        self.assertFalse(result["changed"])
        self.assertEqual("测试计划", svc.get_active_program()["name"])

    def test_plan_is_not_reset_by_measurement_or_notes_and_unchanged_weight_can_be_confirmed(self):
        saved = svc.update_profile(BASE | LOSS)
        self.assertEqual(saved["plan_started"], "2027-01-01")
        self.assertEqual(saved["plan_deadline"], "2027-04-23")
        self.assertFalse(self.view()["has_program"])
        self.assertIn("减脂", ai.build_context("coach"))
        self.assertIn("2027-04-23", ai.build_context("coach"))
        with clock.using("Asia/Shanghai", self.start + timedelta(days=29)):
            self.assertFalse(self.view()["update_due"])
        with clock.using("Asia/Shanghai", self.start + timedelta(days=30)):
            svc.update_profile({"notes": "synthetic"})
            self.assertTrue(self.view()["update_due"])
            self.assertIn("体重", training.today_view()["goal_reminder"])
            svc.update_profile({"weight_kg": "80"})
            self.assertFalse(self.view()["update_due"])
            self.assertEqual(self.view()["next_update"], "2027-03-02")
            self.assertEqual(svc.update_profile(LOSS)["plan_started"], "2027-01-01")
            svc.update_profile({"weight_kg": "72"})
            self.assertEqual(self.view()["state"], "reached")
            self.assertEqual(len(svc.weight_history()), 2)
        with clock.using("Asia/Shanghai", self.start + timedelta(days=112)):
            svc.update_profile({"weight_kg": "76"})
            self.assertEqual(self.view()["state"], "ended")
        self.assertFalse(any(k.startswith("plan_") for k in svc.update_profile({"plan_mode": ""})))

    def test_invalid_inputs_are_atomic(self):
        for patch in ({"plan_mode": "other"}, {"plan_weeks": "2"}, {"plan_started": "2025-01-01"},
                      LOSS | {"plan_weeks": "2"}, LOSS | {"plan_target_kg": "51", "plan_weeks": "52"},
                      LOSS | {"age": "15"}, LOSS | {"plan_target_kg": "80"},
                      LIFT | {"plan_target_kg": "NaN"}, LIFT | {"plan_reps": "0"},
                      LIFT | {"plan_exercise": ""}, LIFT | {"plan_weeks": "1.5"}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                svc.update_profile(BASE | patch)
            self.assertEqual({}, svc.get_profile())
            self.assertFalse(svc.weight_history())

    def test_review_uses_updated_measurement_and_respects_switch(self):
        make_program()
        svc.update_profile(BASE | LOSS)
        svc.update_profile(LIFT)
        svc.update_profile({"weight_kg": "79"})
        self.assertTrue(self.view()["has_program"])
        self.assertEqual("active", self.view()["state"])
        self.assertIn("杠铃卧推 60 kg × 5 次", ai.build_context("coach"))
        with db.connect() as conn:
            jobs = conn.execute("SELECT snapshot FROM coach_job WHERE kind='plan' AND status='queued'").fetchall()
        self.assertEqual(len(jobs), 1)
        snapshot = json.loads(jobs[0][0])
        self.assertEqual(snapshot["body_weight"][0]["weight"], 79)
        scripted = Script(resp(fc("review_training", {"summary": "保持当前训练", "attention": "先适应重量",
                          "decision": "keep", "reason": "当前计划合适", "plan": None}, "test")))
        with mock.patch.object(ai, "_complete", scripted):
            coach_review.analyze(snapshot)
        payload = json.loads(scripted.calls[0]["input"][1]["content"])
        self.assertEqual(payload["current_goal"]["mode"], "strength")
        self.assertEqual(payload["current_goal"]["deadline"], "2027-03-26")
        svc.set_strength("杠铃卧推", 60, 5)
        self.assertEqual("reached", self.view()["state"])
        coach_review.set_policy(False, False)
        with db.connect() as conn:
            before = conn.execute("SELECT COUNT(*) FROM coach_job").fetchone()[0]
        svc.update_profile({"weight_kg": "78"})
        self.assertFalse(self.view()["review_enabled"])
        with db.connect() as conn:
            self.assertEqual(before, conn.execute("SELECT COUNT(*) FROM coach_job").fetchone()[0])
        svc.reset("profile")
        self.assertFalse(self.view().get("mode"))
