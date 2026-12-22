"""称号依据当前账号的实际记录。所有记录均为合成数据。"""
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from .support import clock, db, fresh_db, svc
from .test_personal import add_session
from app import achievements, personal


class AchievementTests(unittest.TestCase):
    def setUp(self):
        fresh_db()
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def bmi(self, kg, day=0, age=30):
        with clock.using("UTC", self.start + timedelta(days=day)):
            svc.update_profile({"age": str(age), "height_cm": "200 cm", "weight_kg": str(kg)})
            titles = personal.home()["title_series"][0]["titles"]
            return [t["name"] for t in titles if t["available"]]

    def test_adult_bands_do_not_reward_low_bmi_or_make_an_automatic_choice(self):
        self.assertEqual(self.bmi(112), ["大胃袋"])
        self.assertEqual(self.bmi(96), ["小胃袋"])
        self.assertEqual(self.bmi(95.9), ["薄肌小子"])
        self.assertEqual(self.bmi(74), ["薄肌小子"])
        self.assertFalse(self.bmi(73.9))
        self.assertFalse(self.bmi(80, age=17))
        self.assertFalse(self.bmi(80, age=65))
        self.assertEqual("rookie", personal.home()["active_title_id"])
        with self.assertRaises(ValueError):
            personal.equip(None, "bmi_fit")

    def test_real_dates_and_changes_invalidate_bmi_without_publishing_another_band(self):
        self.bmi(94)
        self.assertEqual(self.bmi(90, 29), ["薄肌小子"])
        self.assertIn("薄肌教父", self.bmi(90, 30))
        data = personal.equip(None, "bmi_steady")
        self.assertEqual(data["active_title_id"], "bmi_steady")
        self.assertIn(data["equipped_title_id"], [t["id"] for t in data["titles"]])
        self.bmi(100, 31)
        self.assertEqual(personal.home()["active_title_id"], "rookie")
        self.assertEqual(self.bmi(90, 40), ["薄肌小子"])
        personal.equip(None, "bmi_fit")
        svc.reset("profile")
        self.assertEqual(personal.home()["active_title_id"], "rookie")
        self.assertIsNone(personal.home()["pinned_title_id"])

    def test_change_is_between_measurements_even_when_opened_later(self):
        self.bmi(96)
        self.bmi(90, 5)
        self.bmi(92, 5)
        with clock.using("UTC", self.start + timedelta(days=8)):
            bmi = personal.home()["title_series"][0]
            self.assertIn("23.00", bmi["metric"])
            self.assertIn("-1.00", bmi["metric"])

    def test_primary_group_only_excludes_unrecorded_timed_and_cancelled_sessions(self):
        for name, kind, n in [("引体向上", "strength", 1), ("杠铃卧推", "strength", 20),
                              ("平板支撑", "core", 80), ("深蹲", "strength", 200),
                              ("未知动作", "strength", 2), ("划船", "warmup", 1),
                              ("深蹲", "stretch", 5), ("划船", "cardio", 10)]:
            sid = add_session("2026-01-01", [(0, 5)] * n + [(20, 0)], kind=kind)
            with db.connect() as conn:
                conn.execute("UPDATE session_exercise SET name=? WHERE session_id=?", (name, sid))
        sid = add_session("2026-01-01", [(10, 10)] * 500, status="cancelled")
        with db.connect() as conn:
            conn.execute("UPDATE session_exercise SET name='引体向上' WHERE session_id=?", (sid,))
            self.assertEqual(achievements.region_counts(conn), {"back": 1, "upper": 20, "core": 80, "lower": 200})
            conn.execute("INSERT INTO exercise_muscle (exercise,primary_muscle,secondary,source) "
                         "VALUES ('未知动作','背','[]','reference')")
            self.assertEqual(achievements.region_counts(conn)["back"], 3)
        with self.assertRaises(ValueError):
            personal.equip(None, "back_500")
        with db.connect() as conn:
            conn.execute("UPDATE session SET status='active' WHERE id=?", (sid,))
        with mock.patch("app.ai.classify_muscles", side_effect=AssertionError("no model")):
            state = personal.equip(None, "back_500")
            self.assertEqual("back_500", state["active_title_id"])
            self.assertEqual("鬼背", state["title_series"][1]["titles"][-1]["name"])
            self.assertEqual("upper_20", personal.equip(None, "upper_20")["active_title_id"])
        self.assertTrue(personal.equip(None, "auto_weight")["auto_weight"])
