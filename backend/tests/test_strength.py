"""Upgrade behavior with existing records, repeated movements and different finish dates."""
import sqlite3
import unittest
from unittest import mock

from .support import db, fresh_db, svc
from app import strength


class StrengthBackfillTests(unittest.TestCase):
    def setUp(self):
        fresh_db()

    @staticmethod
    def insert(conn, day, name, sets, kind="strength", status="done", position=0, session=None):
        if session is None:
            session = conn.execute("INSERT INTO session(date,title,status) VALUES(?,?,?)",
                                   (day, name, status)).lastrowid
        eid = conn.execute("INSERT INTO session_exercise(session_id,position,name,kind) VALUES(?,?,?,?)",
                           (session, position, name, kind)).lastrowid
        conn.executemany("INSERT INTO set_log(exercise_id,weight,reps) VALUES(?,?,?)",
                         [(eid, *record) for record in sets])
        return session

    def test_replay_order_and_existing_records(self):
        # Insert reverse dates and a repeated movement on the same day. Keep previous
        # distinct performance, the most recent target and the existing manual note.
        svc.set_strength("manual", 60, 9, "keep")
        with db.connect() as conn:
            second = self.insert(conn, "2026-01-02", "press", [(50, 7), (50, 8)], position=2)
            self.insert(conn, "2026-01-02", "press", [(35, 4)], position=1, session=second)
            self.insert(conn, "2026-01-01", "press", [(40, 3), (30, 8), (40, 5)])
            self.insert(conn, "2026-01-03", "manual", [(75, 8)])
            self.insert(conn, "2026-01-03", "plank", [(0, 45)], kind="core")
            self.insert(conn, "2026-01-04", "warmup", [(1, 3)], kind="warmup")
            self.insert(conn, "2026-01-04", "stretch", [(1, 2)], kind="stretch")
            self.insert(conn, "2026-01-04", "cardio", [(1, 10)], kind="cardio")
            self.insert(conn, "2026-01-05", "other", [(60, 9)], status="active")
            self.insert(conn, "2026-01-06", "press", [(90, 7)], status="cancelled")
            self.insert(conn, "2026-01-07", "empty", [])
        before = svc.get_strength("manual")
        svc.backfill_strength()
        rows = {item["exercise"]: item for item in svc.list_strength()}
        self.assertEqual(set(rows), {"press", "manual", "plank"})
        self.assertEqual(svc.get_strength("manual"), before)
        press = rows["press"]
        self.assertEqual((press["weight"], press["reps"]), (50, 8))
        self.assertEqual((press["prev_weight"], press["prev_reps"]), (40, 5))
        self.assertEqual(press["date"], "2026-01-02")
        self.assertEqual(rows["plank"]["weight"], 0)
        with mock.patch.object(strength, "upsert", side_effect=AssertionError("existing entry")):
            svc.backfill_strength()
        self.assertEqual({item["exercise"]: item for item in svc.list_strength()}, rows)

    def test_startup_reads_stay_bounded_and_failure_cannot_leave_half_a_history(self):
        with db.connect() as conn:
            for index in range(120):
                self.insert(conn, f"2026-01-{index % 28 + 1:02d}", "press", [(50 + index, 8)])
            conn.execute("CREATE TRIGGER reject_later BEFORE INSERT ON strength WHEN NEW.weight = 51 "
                         "BEGIN SELECT RAISE(ABORT, 'fixture'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            svc.backfill_strength()
        self.assertIsNone(svc.get_strength("press"))
        with db.connect() as conn:
            conn.execute("DROP TRIGGER reject_later")
        svc.backfill_strength()
        queries = []
        connect = sqlite3.connect

        def traced(*args, **kw):
            conn = connect(*args, **kw)
            conn.set_trace_callback(queries.append)
            return conn

        with mock.patch.object(sqlite3, "connect", side_effect=traced) as connections:
            svc.backfill_strength()
        self.assertEqual(connections.call_count, 1)
        self.assertEqual(len([q for q in queries if q.lstrip().upper().startswith("SELECT")]), 1)
        self.assertFalse(any(q.lstrip().upper().startswith(("UPDATE", "INSERT")) for q in queries))
