"""单日与每周固定安排使用不同的写入范围。全部用临时账号、固定时钟和模型桩。"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import (TMP, TOKENS, WEEK, Script, ai, clock, db, fc, fresh_db, make_program, plan,
                     resp, svc, table_counts, write_users_file)
from app import agent_execution as agent

FRIDAY = "2026-10-30"
NEXT = "2026-11-06"
BACK = {"name": "背部", "type": "strength", "focus": "单独调整", "exercises": [
    {"kind": "strength", "name": "划船", "sets": 4, "reps": "8-10", "weight": 22.5,
     "notes": "匀速", "rest_sec": 0}]}


def action(day=FRIDAY, value=BACK):
    return {"tool": "set_day_plan", "args": {"date": day, "day": value}, "summary": "单日调整"}


class DailyPlanTest(unittest.TestCase):
    def setUp(self):
        fresh_db()
        self.program = make_program()
        timer = clock.using("Asia/Shanghai", datetime(2026, 10, 30, 1, tzinfo=timezone.utc))
        timer.__enter__()
        self.addCleanup(timer.__exit__, None, None, None)

    def test_daily_plan_can_be_created_and_started_without_any_weekly_program(self):
        svc.reset("plans")
        initial = svc.get_day_plan(FRIDAY)
        self.assertEqual(initial["day"]["type"], "unplanned")
        with mock.patch.object(ai, "_complete", Script(plan("mutate", [action()]))):
            self.assertTrue(ai.chat("coach", "只安排今天的训练")["changed"])
        self.assertIn("划船", ai.build_context("coach"))
        self.assertIsNone(svc.get_active_program())
        self.assertEqual(svc.get_day_plan(NEXT)["day"]["type"], "unplanned")
        self.assertEqual(ai.plan_today()["exercises"][0]["target_sets"], 4)
        self.assertIsNone(svc.get_active_program())

    def test_custom_date_wins_at_start_and_survives_cancel_restore(self):
        svc.save_day_plan(FRIDAY, BACK)
        svc.cancel_day(FRIDAY, "仅这一天取消")
        self.assertTrue(svc.get_day_plan(FRIDAY)["cancelled"])
        svc.restore_day(FRIDAY)
        self.assertEqual(svc.get_day_plan(FRIDAY)["day"], BACK)
        self.assertEqual(svc.week_overview(self.program)[4]["name"], "背部")
        self.assertEqual(svc.month_activity("2026-10"), {FRIDAY: {
            "plan": {"name": "背部", "type": "strength"}, "sessions": [], "cancelled": False}})
        self.assertEqual(svc.month_activity("2026-11"), {})
        with mock.patch.object(ai.review, "prescribe", side_effect=AssertionError):
            session = ai.plan_today()
        ex = session["exercises"][0]
        self.assertEqual((session["title"], ex["target_sets"], ex["target_weight"], ex["rest_sec"]),
                         ("背部", 4, 22.5, 0))
        self.assertEqual(svc.get_active_program(), self.program)
        self.assertEqual(svc.get_day_plan(NEXT)["day"]["name"], WEEK[4]["name"])

    def test_coach_can_set_a_rest_day_without_cancelling_it_or_changing_next_week(self):
        with mock.patch.object(ai, "_complete", Script(plan("mutate", [action(FRIDAY, WEEK[3])]))):
            result = ai.chat("coach", "把今天的计划改成休息日")
        self.assertTrue(result["changed"])
        self.assertFalse(svc.is_cancelled(FRIDAY))
        self.assertEqual(svc.get_day_plan(FRIDAY)["day"]["type"], "rest")
        self.assertEqual(svc.get_day_plan(NEXT)["day"]["type"], "strength")
        self.assertIsNone(svc.get_active_session())

    def test_started_and_finished_session_keep_original_targets(self):
        s = ai.plan_today()
        svc.log_set(s["exercises"][0]["id"], 58, 7)
        svc.update_program_day(4, BACK)
        for status in ("active", "done"):
            if status == "done":
                svc.finish_session(s["id"])
            snapshot = svc.get_day_plan(FRIDAY)
            self.assertEqual(snapshot["session_status"], status)
            self.assertEqual(snapshot["day"]["exercises"][0]["weight"], 60)
            before = table_counts()
            with self.assertRaises(svc.Conflict):
                svc.save_day_plan(FRIDAY, BACK)
            self.assertEqual(table_counts(), before)
        self.assertEqual(svc.get_day_plan(NEXT)["day"], BACK)

    def test_stale_start_does_not_consume_new_plan_or_clear_cancellation(self):
        svc.cancel_day(FRIDAY)
        revision = svc.get_day_plan(FRIDAY)["revision"]
        svc.save_day_plan(FRIDAY, BACK)
        with self.assertRaises(svc.Conflict):
            svc.create_session("旧安排", [], restore=True, plan_revision=revision)
        self.assertTrue(svc.is_cancelled(FRIDAY))
        self.assertIsNone(svc.get_active_session())

    def test_invalid_fields_dates_and_injected_metadata_do_not_write(self):
        before = table_counts()
        for invalid in ("2026-02-29", "2026-1-02", "周二"):
            with self.assertRaises(ValueError):
                svc.save_day_plan(invalid, BACK)
        for invalid in ({"type": "rest"}, {"type": "cardio"}, {"name": "   "}, {"exercises": []},
                        {"exercises": [dict(BACK["exercises"][0], sets=False)]},
                        {"exercises": [dict(BACK["exercises"][0], weight=-1)]},
                        {"exercises": [dict(BACK["exercises"][0], prescription_sig="invalid")]}):
            with self.assertRaises(ValueError):
                svc.save_day_plan(FRIDAY, {**BACK, **invalid})
        self.assertEqual(table_counts(), before)

    def test_replacing_week_preserves_date_and_reset_plans_clears_it(self):
        initial = svc.save_day_plan(NEXT, BACK)
        make_program()
        self.assertEqual(svc.get_day_plan(NEXT), initial)
        svc.reset("plans")
        make_program()
        self.assertFalse(svc.get_day_plan(NEXT)["custom"])

    def test_chat_only_modifies_one_date_and_verifies_noop(self):
        for changed in (True, False):
            with mock.patch.object(ai, "_complete", Script(plan("mutate", [action()]))):
                result = ai.chat("coach", "只把今天的计划改成练背")
            self.assertEqual(result["execution_status"], "completed")
            self.assertEqual(result["changed"], changed)
            self.assertEqual(result["actions"][0]["date"], FRIDAY)
            self.assertEqual(result["actions"][0]["status"], "verified" if changed else "noop")
        self.assertEqual(svc.get_active_program(), self.program)
        self.assertIsNone(svc.get_active_session())
        self.assertIn("划船", ai.build_context("coach"))
        self.assertEqual(ai._run_tool("get_day_plan", {"date": FRIDAY})["day"], BACK)

    def test_concurrent_edit_while_coach_thinks_is_not_overwritten(self):
        def while_thinking(*args, **kwargs):
            svc.save_day_plan(NEXT, WEEK[3])
            return plan("mutate", [action(NEXT)])

        with mock.patch.object(ai, "_complete", while_thinking):
            result = ai.chat("coach", "下周五改成背部")
        self.assertEqual(result["execution_status"], "failed")
        self.assertEqual(svc.get_day_plan(NEXT)["day"], WEEK[3])
        self.assertEqual(svc.get_active_program(), self.program)

    def test_detail_uses_adopted_today_target_without_modifying_weekly_slot(self):
        adopted = [dict(WEEK[4]["exercises"][0], weight=61.5, target_source="adopted")]
        with mock.patch.object(ai.review, "prescribe", return_value=adopted):
            today = svc.get_day_plan(FRIDAY)
            self.assertEqual(today["day"]["exercises"][0]["weight"], 61.5)
            self.assertNotIn("target_source", today["day"]["exercises"][0])
            self.assertEqual(svc.program_slot(self.program, 4)["day"]["exercises"][0]["weight"], 60)

    def test_mixed_date_and_template_writes_fail_closed(self):
        weekly = {"tool": "update_program_day", "args": {"day_index": 4, "day": WEEK[3]}, "long_term": True}
        before = table_counts()
        with mock.patch.object(ai, "_complete", Script(plan("mutate", [action(), weekly]))):
            result = ai.chat("coach", "只改这一天")
        self.assertEqual(result["execution_status"], "clarify")
        self.assertEqual(table_counts(), before)

    def test_wrong_target_is_not_reported_as_verified(self):
        planned = agent.parse_plan(json.dumps({"mode": "mutate", "actions": [action()]}), ai.MUTATING_SCHEMAS)
        def wrong(tool, args):
            args["day"]["exercises"][0]["weight"] = 1
            return ai._run_tool(tool, args)
        agent.Executor(planned, wrong, set(ai.TOOLS_BY_NAME)).run()
        self.assertEqual(planned.actions[0].status, "failed")
        self.assertTrue(planned.actions[0].effect)


class DailyApiTest(unittest.TestCase):
    def setUp(self):
        from app import main, users
        self.addCleanup(db.use, db.current_path())
        folder = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(folder.cleanup)
        for key, value in (("USERS_FILE", write_users_file()), ("USERS_DIR", Path(folder.name)),
                           ("_cache", (-1.0, {}))):
            patch = mock.patch.object(users, key, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        for user in TOKENS:
            self.headers = {"Authorization": "Bearer " + TOKENS[user]}
            self.assertEqual(self.client.get("/api/today", headers=self.headers).status_code, 200)
            db.use(users.db_path(user))
            make_program()
        self.headers = {"Authorization": "Bearer " + TOKENS["alice"]}
        self.date_url = "/api/days/" + FRIDAY + "/plan"
        self.week_url = "/api/program/days/4"

    def get(self, url):
        response = self.client.get(url, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def put(self, url, item, value, status=200):
        result = self.client.put(url, headers=self.headers, json={"revision": item["revision"], "day": value})
        self.assertEqual(result.status_code, status, result.text)
        return result.json()

    def test_independent_revisions_both_directions_and_user_isolation(self):
        for url in (self.date_url, self.week_url):
            self.assertEqual(self.client.get(url).status_code, 401)
        weekly, daily = self.get(self.week_url), self.get(self.date_url)
        self.put(self.date_url, weekly, BACK, 409)
        self.put(self.week_url, daily, BACK, 409)
        custom = self.put(self.date_url, daily, BACK)
        self.assertEqual(self.get(self.week_url), weekly)
        self.put(self.date_url, daily, WEEK[1], 409)
        new_week = self.put(self.week_url, weekly, WEEK[3])
        self.assertEqual(self.get(self.date_url), custom)
        self.assertEqual(self.get("/api/days/" + NEXT + "/plan")["day"]["type"], "rest")
        self.put(self.date_url, custom, WEEK[1])
        self.assertEqual(self.get(self.week_url), new_week)
        bob = {"Authorization": "Bearer " + TOKENS["bob"]}
        self.assertEqual(self.client.get(self.date_url, headers=bob).json()["day"]["name"], WEEK[4]["name"])
        self.assertFalse(self.client.get(self.date_url, headers=bob).json()["custom"])

    def test_today_home_month_and_start_share_the_date(self):
        date = self.get("/api/today")["date"]
        weekly_before = self.get("/api/program")
        url = "/api/days/" + date + "/plan"
        self.put(url, self.get(url), BACK)
        self.assertEqual(self.get("/api/program"), weekly_before)
        self.assertEqual(self.get("/api/today")["plan_day"]["name"], "背部")
        self.assertEqual(self.get("/api/program?month=" + date[:7])["month_activity"][date]["plan"]["name"], "背部")
        started = self.client.post("/api/today/start", headers=self.headers).json()
        self.assertEqual(started["exercises"][0]["target_weight"], 22.5)
        self.put(url, self.get(url), WEEK[2], 409)

    def test_client_can_start_a_daily_plan_with_no_template(self):
        from app import users
        db.use(users.db_path("alice"))
        svc.reset("plans")
        home = self.get("/api/today")
        self.assertFalse(home["has_program"])
        self.assertEqual(len(home["week"]), 7)
        self.assertIsNone(home["plan_day"])
        day = home["date"]
        url = "/api/days/" + day + "/plan"
        self.put(url, self.get(url), BACK)
        self.assertEqual(self.get("/api/today")["plan_day"]["name"], "背部")
        month = self.get("/api/program?month=" + day[:7])
        self.assertIsNone(month["program"])
        self.assertEqual(month["month_activity"][day]["plan"]["name"], "背部")
        started = self.client.post("/api/today/start", headers=self.headers)
        self.assertEqual(started.status_code, 200)
        self.assertIsNone(started.json()["program_id"])
        self.assertIsNone(self.get("/api/program")["program"])

    def test_suggestion_is_bound_to_date_and_cannot_save(self):
        current = self.get(self.date_url)
        body = {"revision": current["revision"], "message": "改成背部"}
        url = self.date_url + "/suggestion"
        script = Script(resp(fc("suggest_day_plan", BACK, "draft")), resp(fc("set_program", {}, "bad")))
        with mock.patch.object(ai, "_complete", script):
            result = self.client.post(url, headers=self.headers, json=body)
            self.assertEqual(result.json(), BACK)
            self.assertEqual([t["name"] for t in script.calls[0]["tools"]], ["suggest_day_plan"])
            self.assertIn(FRIDAY, script.calls[0]["input"][0]["content"])
            self.assertEqual(self.client.post(url, headers=self.headers, json=body).status_code, 502)
            self.assertEqual(self.get(self.date_url), current)
            self.put(self.date_url, current, BACK)
            self.assertEqual(self.client.post(url, headers=self.headers, json=body).status_code, 409)
            self.assertEqual(len(script.calls), 2)
