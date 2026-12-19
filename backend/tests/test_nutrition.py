"""Snapshot consistency and compatibility with submitted meals from 1.28."""
import json
import unittest
from unittest import mock

from .support import db, fresh_db, svc
from app import coach_actions, nutrition


DAY = "2026-12-18"
MEAL = dict(date=DAY, meal="lunch", description="synthetic", calories=200, protein_g=15, carbs_g=20, fat_g=7)


class NutritionTests(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_day_view_stays_on_one_revision(self):
        with db.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
        nutrition.set_diet_plan({"goal": "first"})
        item = nutrition.add_meal(MEAL)
        read_meals = nutrition._meals

        def replace_after_first_read(conn, day):
            meals = read_meals(conn, day)
            with db.connect() as writer:
                writer.execute("DELETE FROM meal_log WHERE id = ?", (item["id"],))
                writer.execute("UPDATE diet_plan SET data = ?", (json.dumps({"goal": "next"}),))
            return meals

        with mock.patch.object(nutrition, "_meals", side_effect=replace_after_first_read):
            view = nutrition.day_view(DAY)
        self.assertEqual(view["plan"]["goal"], "first")
        self.assertEqual(view["meals"], [item])
        self.assertEqual(view["totals"], {"calories": 200, "protein_g": 15, "carbs_g": 20, "fat_g": 7})
        after = nutrition.day_view(DAY)
        self.assertEqual(after["plan"]["goal"], "next")
        self.assertEqual(after["meals"], [])

    def test_legacy_receipt_survives_refactor_edit_and_delete(self):
        # Build the old receipt independently of the current order of MACROS.
        import hashlib
        receipt = "fixture-request-128"
        item = svc.add_meal(MEAL)
        fields = [DAY, "lunch", "synthetic", 200.0, 15.0, 20.0, 7.0]
        fingerprint = hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()
        with db.connect() as conn:
            conn.execute("INSERT INTO meal_submission(request_id,fingerprint,meal_id) VALUES(?,?,?)",
                         (receipt, fingerprint, item["id"]))
        retry = {**MEAL, "request_id": receipt}
        self.assertEqual(nutrition.add_meal(retry), item)
        edited = coach_actions._run_tool("update_meal", {"meal_id": item["id"], "calories": 201})
        self.assertEqual(nutrition.add_meal(retry), edited)
        self.assertEqual(svc.list_meals(DAY), [edited])
        with self.assertRaises(svc.Conflict):
            nutrition.add_meal({**retry, "calories": 201})
        coach_actions._run_tool("delete_meal", {"meal_id": item["id"]})
        with self.assertRaises(svc.Conflict):
            nutrition.add_meal(retry)
        self.assertEqual(nutrition.day_view(DAY)["meals"], [])
