"""The UI and coach share deterministic training flows, independent of the model."""
from datetime import datetime, timedelta, timezone
import unittest
from unittest import mock

from .support import WEEK, ai, clock, fresh_db, make_program, svc
from app import coach_actions, training, training_review


FRIDAY = datetime(2026, 12, 18, 23, 59, tzinfo=timezone.utc)


class TrainingFlowTests(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_revision_template_override_cancel_and_midnight_resume_offline(self):
        with mock.patch.object(ai, "_complete", side_effect=AssertionError("unexpected model call")) as model:
            with clock.using("UTC", FRIDAY):
                make_program()
                before = training.today_view()
                template = training.program_view()["program"]
                svc.save_day_plan(svc.today(), WEEK[2], before["plan_revision"])
                with self.assertRaises(svc.Conflict):
                    training.start(before["plan_revision"])
                self.assertEqual(training.program_view()["program"], template)
                svc.cancel_day(svc.today(), "fixture")
                view = training.today_view()
                self.assertTrue(view["cancelled"])
                started = training.start(view["plan_revision"])
                self.assertTrue(started["day_restored"])
                self.assertEqual(started["exercises"][0]["name"], WEEK[2]["exercises"][0]["name"])
                self.assertEqual(started["exercises"][-1]["kind"], "stretch")
            with clock.using("UTC", FRIDAY + timedelta(minutes=2)):
                self.assertEqual(training.start()["id"], started["id"])
                self.assertEqual(training.today_view()["session"]["id"], started["id"])
                self.assertEqual(len(svc.list_sessions()), 1)
            model.assert_not_called()

    def test_recording_before_and_after_finish_uses_same_fact_sync(self):
        with clock.using("UTC", FRIDAY), mock.patch.object(training_review, "after_change") as sync:
            make_program()
            active = training.start()
            item = active["exercises"][0]["id"]
            data = {"exercise_id": item, "weight": 40, "reps": 8}
            coach_actions._run_tool("log_set", data)
            training.sync_change(svc.log_set(item, 40, 7))
            sync.assert_not_called()
            svc.finish_session(active["id"])
            sync.reset_mock()
            coach_actions._run_tool("log_set", data)
            training.sync_change(svc.log_set(item, 40, 6))
            self.assertEqual(sync.call_args_list, [mock.call(active["id"])] * 2)
            self.assertEqual(len(svc.get_session(active["id"])["exercises"][0]["sets"]), 4)
