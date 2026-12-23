"""Plan history runs on temporary accounts, with no network, model or personal data."""
import copy
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import TMP, TOKENS, WEEK, Script, ai, clock, db, fresh_db, make_program, plan, svc, write_users_file
from app import coach_review, main, plan_history, users
from test_day_plan import BACK, FRIDAY, NEXT, action
import test_coach_review as reviews


def head():
    return plan_history.history()[0]["revision"]


class PlanHistoryTests(unittest.TestCase):
    def setUp(self):
        fresh_db()
        scope = clock.using("Asia/Shanghai", datetime(2026, 10, 30, 1, tzinfo=timezone.utc))
        scope.__enter__()
        self.addCleanup(scope.__exit__, None, None, None)
        self.original = make_program()

    def test_five_days_share_one_version_and_chat_undo_uses_no_model(self):
        dates = ["2026-11-0" + str(i) for i in range(2, 7)]
        svc.save_day_plan(dates[0], WEEK[3])
        svc.cancel_day(dates[-1])
        initial = [svc.get_day_plan(day) for day in dates]
        previous = head()
        script = Script(plan("mutate", [action(d) for d in dates]))
        with mock.patch.object(ai, "_complete", script):
            result = ai.chat("coach", "调整五天")
            self.assertTrue(result["changed"], result)
            versions = plan_history.history()
            self.assertEqual(len(versions), 3)
            self.assertEqual(versions[0]["label"], "5 天单日安排")
            self.assertEqual(versions[0]["source"], "AI 教练")
            self.assertTrue(all(svc.get_day_plan(d)["custom"] for d in dates))
            result = ai.chat("coach", "请帮我恢复原计划！")
            self.assertTrue(result["changed"], result)
            self.assertEqual(head(), previous)
            self.assertEqual([svc.get_day_plan(d) for d in dates], initial)
            self.assertFalse(ai.chat("coach", "恢复原计划")["changed"])
            self.assertEqual(head(), previous)
            self.assertEqual(len(script.calls), 1)

    def test_intent_does_not_capture_negation_or_restore_cancelled_training(self):
        for prompt in ["恢复原来训练计划", "回退到上一版计划", "撤销刚才的计划调整", "把计划恢复到修改前"]:
            self.assertTrue(ai._UNDO.fullmatch(prompt), prompt)
        for prompt in ["不要恢复原计划", "恢复明天的训练", "恢复原计划会怎么样", "恢复原计划并改成三天"]:
            self.assertFalse(ai._UNDO.fullmatch(prompt), prompt)
        with mock.patch.object(ai, "_complete", side_effect=AssertionError):
            self.assertIn("首次创建", ai.chat("coach", "恢复原计划")["reply"])
            self.assertEqual(svc.get_active_program(), self.original)
        svc.reset("plans")
        with mock.patch.object(ai, "_complete", side_effect=AssertionError):
            self.assertIn("暂无可撤销", ai.chat("coach", "恢复原计划")["reply"])

    def test_same_date_repeated_edits_restore_complete_custom_values(self):
        svc.save_day_plan(NEXT, BACK)
        original = svc.get_day_plan(NEXT)
        svc.save_day_plan(NEXT, WEEK[3])
        svc.save_day_plan(NEXT, {**BACK, "name": "调整"})
        coach_review.undo_plan(head())
        self.assertEqual(svc.get_day_plan(NEXT)["day"]["type"], "rest")
        coach_review.undo_plan(head())
        self.assertEqual(svc.get_day_plan(NEXT), original)

    def test_exception_recording_batch_keeps_no_unversioned_writes(self):
        before = plan_history.history()
        script = Script(plan("mutate", [action(FRIDAY), action(NEXT)]))
        with mock.patch.object(ai, "_complete", script), mock.patch.object(plan_history, "_record", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                ai.chat("coach", "修改这两天")
        self.assertEqual(plan_history.history(), before)
        self.assertFalse(svc.get_day_plan(FRIDAY)["custom"])
        self.assertFalse(svc.get_day_plan(NEXT)["custom"])

    def test_stack_preserves_original_id_custom_dates_and_detects_races(self):
        svc.save_day_plan(NEXT, BACK)
        snapshot = svc.get_day_plan(NEXT)
        svc.update_program_day(0, copy.deepcopy(WEEK[3]))
        edited = svc.get_active_program()
        old = head()
        svc.set_program("新版", "", copy.deepcopy(WEEK))
        latest = head()
        with self.assertRaises(db.Conflict):
            coach_review.undo_plan(old)
        coach_review.undo_plan(latest)
        self.assertEqual(svc.get_active_program(), edited)
        with self.assertRaises(db.Conflict):
            coach_review.undo_plan(latest)
        coach_review.undo_plan(old)
        self.assertEqual(svc.get_active_program(), self.original)
        self.assertEqual(svc.get_day_plan(NEXT), snapshot)
        coach_review.undo_plan(head())
        self.assertFalse(svc.get_day_plan(NEXT)["custom"])
        coach_review.undo_plan(head())
        self.assertIsNone(svc.get_active_program())

    def test_snapshot_failure_rolls_back_write_and_noop_has_no_version(self):
        svc.save_day_plan(FRIDAY, BACK)
        old = head()
        svc.save_day_plan(FRIDAY, BACK)
        self.assertEqual(head(), old)
        with mock.patch.object(plan_history, "_record", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                svc.save_day_plan(FRIDAY, WEEK[3])
        self.assertEqual(head(), old)
        self.assertEqual(svc.get_day_plan(FRIDAY)["day"]["name"], BACK["name"])

    def test_started_day_blocks_whole_batch_and_does_not_change_session(self):
        with mock.patch.object(ai, "_complete", Script(plan("mutate", [action(FRIDAY), action(NEXT)]))):
            self.assertTrue(ai.chat("coach", "调整安排")["changed"])
        current = head()
        session = ai.plan_today()
        with self.assertRaises(db.Conflict):
            coach_review.undo_plan(current)
        self.assertEqual(svc.get_session(session["id"]), session)
        self.assertTrue(svc.get_day_plan(NEXT)["custom"])
        self.assertEqual(head(), current)

    def test_constraints_stale_content_and_pending_generation(self):
        svc.save_day_plan(FRIDAY, WEEK[3])
        old = head()
        svc.set_equipment([])
        with self.assertRaises(ValueError):
            coach_review.undo_plan(old)
        self.assertEqual(head(), old)
        with db.connect() as conn:
            conn.execute("UPDATE day_plan SET plan='{}'")
        with self.assertRaises(db.Conflict):
            coach_review.undo_plan(old)

    def test_newer_manual_template_protected_against_late_first_model_reply(self):
        def slow(*args, **kwargs):
            svc.update_program_day(0, copy.deepcopy(WEEK[3]))
            return plan("mutate", [{"tool":"update_program_day", "long_term":True, "summary":"调整周一",
                                    "args":{"day_index":0, "day":copy.deepcopy(BACK)}}])
        with mock.patch.object(ai, "_complete", slow):
            reply = ai.chat("coach", "以后每周一改成练背")
        self.assertEqual(reply.get("diagnosis"), "conflict")
        self.assertEqual(svc.get_active_program()["days"][0]["type"], "rest")

    def test_late_plan_cannot_reapply_undone_edit(self):
        svc.save_day_plan(NEXT, BACK)
        started = time.time_ns()
        coach_review.undo_plan(head())
        with self.assertRaises(db.Conflict):
            with plan_history.batch([mock.Mock(tool="set_day_plan", status="planned")], started):
                self.fail("late write was admitted")

    def test_day_stack_is_bounded_and_erased_by_plan_reset(self):
        for i in range(14):
            svc.save_day_plan(NEXT, {**BACK, "name": f"第{i}天"})
        self.assertEqual(len(plan_history.history()), 10)
        svc.reset("plans")
        self.assertEqual(plan_history.history(), [])
        db.init_db()
        self.assertEqual(plan_history.history(), [])

    def test_general_undo_syncs_review_receipt(self):
        fixture = reviews.CombinedReviewTests()
        fixture.setUp()
        session, job = fixture.train(rpe=9)
        proposal = reviews.candidate()
        proposal["days"][0]["exercises"][0]["weight"] = 57
        fixture.run_job(job, reviews.reply("adjust", proposal))
        coach_review.act(job, "apply")
        self.assertEqual(plan_history.history()[0]["source"], "计划复评")
        coach_review.undo_plan(head())
        self.assertEqual(coach_review.view(job)["latest"]["decision"], "undone")
        self.assertEqual(svc.get_active_program(), fixture.program)
        self.assertEqual(svc.get_session(session["id"])["exercises"][0]["target_weight"], 60)

    def test_protected_api_cannot_cross_accounts_or_replay(self):
        with mock.patch.multiple(users, USERS_FILE=write_users_file(), USERS_DIR=Path(tempfile.mkdtemp(dir=TMP)),
                                 OWNER_TOKEN="owner-fixture", _cache=(-1.0, {})), TestClient(main.app) as client:
            hdr = lambda who: {"Authorization": "Bearer " + TOKENS[who]}
            url = "/api/days/" + NEXT + "/plan"
            history = "/api/program/history"
            undo = "/api/program/undo"
            self.assertEqual(client.get(history).status_code, 401)
            self.assertEqual(client.post(undo, json={}).status_code, 401)
            rev = client.get(url, headers=hdr("alice")).json()["revision"]
            self.assertEqual(client.put(url, headers=hdr("alice"), json={"revision": rev, "day": BACK}).status_code, 200)
            token = {"revision": client.get(history, headers=hdr("alice")).json()[0]["revision"]}
            self.assertEqual(client.get(history, headers=hdr("bob")).json(), [])
            self.assertEqual(client.post(undo, headers=hdr("bob"), json=token).status_code, 409)
            self.assertEqual(client.post(undo, headers=hdr("alice"), json=token).status_code, 200)
            self.assertEqual(client.post(undo, headers=hdr("alice"), json=token).status_code, 409)
            self.assertFalse(client.get(url, headers=hdr("alice")).json()["custom"])
