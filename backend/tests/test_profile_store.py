"""Profile patches, venue changes and their review jobs share the caller's transaction."""
import json
import sqlite3
import unittest
from unittest import mock

from .support import db, fresh_db, make_program, svc
from app import profile_store, review_queue


class ProfileTransactionTests(unittest.TestCase):
    def setUp(self):
        fresh_db()
        make_program()

    def test_review_sees_committed_values_and_venue_changes(self):
        svc.update_profile({"height_cm": "171", "weight_kg": "72.5 kg"})
        svc.update_profile({"notes": "fixture"})
        svc.set_equipment(["barbell"])
        svc.update_equipment(["dumbbell"], ["barbell"])
        with db.connect() as conn:
            snapshot = json.loads(conn.execute(
                "SELECT snapshot FROM coach_job WHERE kind='plan' ORDER BY id DESC LIMIT 1"
            ).fetchone()["snapshot"])
        self.assertEqual(snapshot["profile"], svc.get_profile())
        self.assertEqual(snapshot["profile"]["height_cm"], "171")
        self.assertEqual(snapshot["body_weight"][0]["weight"], 72.5)
        self.assertTrue(snapshot["equipment_known"])
        self.assertEqual(snapshot["equipment"], ["dumbbell"])
        self.assertEqual(snapshot["last_equipment_edit"]["removed"], ["barbell"])
        self.assertEqual(snapshot["last_equipment_edit"]["added"], ["dumbbell"])

    def test_failure_after_enqueue_rolls_back_the_entire_change(self):
        original = review_queue.queue_plan

        def abort(conn, trigger):
            self.assertIsNotNone(original(conn, trigger))
            raise RuntimeError("fixture")

        with mock.patch.object(review_queue, "queue_plan", side_effect=abort):
            with self.assertRaises(RuntimeError):
                svc.update_profile({"weight_kg": "80"})
            with self.assertRaises(RuntimeError):
                svc.set_equipment(["barbell"])
        self.assertEqual(profile_store.get_profile(), {})
        self.assertEqual(svc.weight_history(), [])
        self.assertIsNone(profile_store.current_equipment())
        self.assertEqual(svc.equipment_change(), {})
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM coach_job").fetchone()[0], 0)

    def test_relative_writes_read_under_the_same_lock_and_day_reads_use_one_connection(self):
        original = sqlite3.connect
        queries = []

        def trace(*args, **kwargs):
            conn = original(*args, **kwargs)
            conn.set_trace_callback(queries.append)
            return conn

        for change in (lambda: svc.update_profile({"notes": "x"}),
                       lambda: svc.update_equipment(["dumbbell"], [])):
            queries.clear()
            with mock.patch.object(sqlite3, "connect", side_effect=trace) as calls:
                change()
            self.assertEqual(calls.call_count, 1)
            self.assertLess(queries.index("BEGIN IMMEDIATE"),
                            next(i for i, q in enumerate(queries) if q.lstrip().upper().startswith("SELECT")))
        with mock.patch.object(sqlite3, "connect", side_effect=trace) as calls:
            svc.get_day_plan(svc.today())
        self.assertEqual(calls.call_count, 1)
