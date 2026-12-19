"""Read contracts shared by the API, progress rules and coach snapshots."""
import sqlite3
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import clock, db, fresh_db, svc
from app import coach_review, session_reader, stats, training_review


DAY = "2026-12-18"
STAMP = "2026-12-18T13:00:00+08:00"


def insert_session(conn, title, *, status="done", day=DAY):
    return conn.execute(
        "INSERT INTO session(date,title,status,finished_at) VALUES(?,?,?,?)",
        (day, title, status, STAMP if status == "done" else None),
    ).lastrowid


def exercise(conn, sid, position, name, kind="strength"):
    return conn.execute(
        "INSERT INTO session_exercise(session_id,position,name,kind,prescription_sig) VALUES(?,?,?,?,?)",
        (sid, position, name, kind, "internal-sig"),
    ).lastrowid


def record(conn, eid, reps, weight=10):
    return conn.execute(
        "INSERT INTO set_log(exercise_id,weight,reps,created_at) VALUES(?,?,?,?)",
        (eid, weight, reps, STAMP),
    ).lastrowid


class SessionReads(unittest.TestCase):
    def setUp(self):
        self.path = fresh_db()
        zone = clock.using("Asia/Shanghai", datetime(2026, 12, 18, 6, tzinfo=timezone.utc))
        zone.__enter__()
        self.addCleanup(zone.__exit__, None, None, None)

    def recorded(self, count):
        with db.connect() as conn:
            for i in range(count):
                sid = insert_session(conn, str(i))
                for j in range(3):
                    eid = exercise(conn, sid, j, "卧推")
                    record(conn, eid, i + 1)
                    record(conn, eid, j + 1)

    def measured(self, fn, *args):
        counts = {"connections": 0, "selects": 0}
        original = sqlite3.connect

        def trace(sql):
            if sql.lstrip().upper().startswith("SELECT"):
                counts["selects"] += 1

        def counted(*a, **kw):
            counts["connections"] += 1
            conn = original(*a, **kw)
            conn.set_trace_callback(trace)
            return conn

        with mock.patch.object(sqlite3, "connect", counted):
            result = fn(*args)
        self.assertEqual(counts["connections"], 1)
        return result, counts["selects"]

    def test_one_snapshot_preserves_order_duplicates_empty_joins_and_fields(self):
        with db.connect() as conn:
            first = insert_session(conn, "first")
            last = insert_session(conn, "last")
            cancelled = insert_session(conn, "cancelled", status="cancelled")
            a = exercise(conn, last, 2, "卧推")
            b = exercise(conn, last, 1, "划船")
            c = exercise(conn, last, 2, "卧推")
            one = record(conn, a, 8)
            record(conn, c, 5)
            two = record(conn, a, 9)
            conn.execute("INSERT INTO session_report(session_id,status,content) VALUES(?,'ready','private')", (last,))
        sessions, queries = self.measured(svc.sessions_between, DAY, DAY)
        self.assertLessEqual(queries, 3)
        self.assertEqual([s["id"] for s in sessions], [last, first])
        self.assertEqual(sessions, svc.list_sessions())
        self.assertEqual(sessions[1]["exercises"], [])
        self.assertEqual(sessions[1]["report_status"], "none")
        self.assertEqual(sessions[0]["report_status"], "ready")
        self.assertNotIn("content", sessions[0])
        self.assertEqual([e["id"] for e in sessions[0]["exercises"]], [b, a, c])
        empty, bench, other = sessions[0]["exercises"]
        self.assertEqual(empty["sets"], [])
        self.assertEqual([s["id"] for s in bench["sets"]], [one, two])
        self.assertEqual(other["sets"][0]["reps"], 5)
        self.assertEqual(set(other["sets"][0]), {"id", "weight", "reps", "rpe", "created_at"})
        self.assertEqual(svc.get_session(last), sessions[0])
        self.assertEqual(svc.get_current_session(), sessions[0])
        self.assertEqual(svc.get_session(cancelled)["status"], "cancelled")
        with self.assertRaises(svc.NotFound):
            svc.get_session(-1)
        self.assertEqual(svc.list_sessions(0), [])
        self.assertEqual(svc.sessions_between("2026-12-20", "2026-12-21"), [])

    def test_many_sessions_and_more_than_999_exercises_use_bounded_batches(self):
        self.recorded(1001)
        sessions, queries = self.measured(svc.list_sessions, 1001)
        self.assertEqual(len(sessions), 1001)
        self.assertLessEqual(queries, 7)
        self.assertEqual([s["title"] for s in sessions], [str(i) for i in range(1000, -1, -1)])
        for s in sessions:
            self.assertEqual([[st["reps"] for st in e["sets"]] for e in s["exercises"]],
                             [[int(s["title"]) + 1, j + 1] for j in range(3)])
        sample, queries = self.measured(svc.list_sessions, 30)
        self.assertEqual(sample, sessions[:30])
        self.assertLessEqual(queries, 3)
        history, queries = self.measured(svc.exercise_history, "卧推", 1001)
        self.assertEqual(len(history), 1001)
        self.assertLessEqual(queries, 4)
        self.assertEqual(history[0]["done"][0], {"weight": 10, "reps": 1001, "rpe": None})
        self.assertEqual(svc.exercise_history("没有这个动作"), [])

    def test_coach_projection_and_revision_use_the_same_rows_including_an_older_source(self):
        self.recorded(15)

        def snapshot():
            with db.connect() as conn:
                return coach_review.capture(conn, 1)

        snap, queries = self.measured(snapshot)
        self.assertLessEqual(queries, 18)
        self.assertEqual([s["id"] for s in snap["recent"]], list(range(15, 3, -1)))
        self.assertEqual(snap["session"]["id"], 1)
        for s in [snap["session"], *snap["recent"]]:
            self.assertEqual(s["revision"], training_review.data_revision(s["id"]))
            self.assertEqual(set(s), {"id", "date", "title", "status", "notes", "finished_at",
                                      "stretch_minutes", "minutes", "exercises", "revision"})
            for ex in s["exercises"]:
                self.assertEqual(set(ex), {"name", "kind", "target_sets", "target_reps", "target_weight", "notes", "sets"})
                self.assertEqual(set(ex["sets"][0]), {"weight", "reps", "rpe", "created_at"})
        with db.connect() as conn:
            with self.assertRaises(svc.NotFound):
                coach_review.capture(conn, 99999)

    def test_reads_never_reuse_another_account_or_prior_call(self):
        self.recorded(1)
        original = svc.get_session(1)
        original["exercises"][0]["sets"].clear()
        second = fresh_db()
        self.assertEqual(svc.list_sessions(), [])
        with db.connect() as conn:
            self.assertEqual(insert_session(conn, "second"), 1)
        self.assertEqual(svc.get_session(1)["title"], "second")
        db.use(self.path)
        self.assertNotEqual(db.current_path(), second)
        self.assertEqual(len(svc.get_session(1)["exercises"][0]["sets"]), 2)

    def test_write_between_header_and_details_does_not_mix_snapshots(self):
        with db.connect() as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            sid = insert_session(conn, "before")
            eid = exercise(conn, sid, 0, "卧推")
        original = session_reader.exercise_rows

        def interleave(read_conn, ids):
            self.assertTrue(read_conn.in_transaction)
            with db.connect() as writer:
                writer.execute("UPDATE session SET title='after' WHERE id=?", (sid,))
                record(writer, eid, 7)
            return original(read_conn, ids)

        with mock.patch.object(session_reader, "exercise_rows", interleave):
            before = svc.get_session(sid)
        self.assertEqual((before["title"], before["exercises"][0]["sets"]), ("before", []))
        after = svc.get_session(sid)
        self.assertEqual((after["title"], len(after["exercises"][0]["sets"])), ("after", 1))

    def test_caller_owned_write_transaction_and_stats_share_stretch_semantics(self):
        with db.connect() as conn:
            db.write_lock(conn)
            sid = insert_session(conn, "workout")
            record(conn, exercise(conn, sid, 0, "卧推"), 8)
            record(conn, exercise(conn, sid, 1, "胸肌拉伸", "stretch"), 2, weight=0)
            snapshot = coach_review.capture(conn, sid)
            self.assertTrue(conn.in_transaction)
            self.assertEqual(len(snapshot["session"]["exercises"]), 2)
        sessions = svc.sessions_between(DAY, DAY)
        summary = stats.summarize("day", 0, sessions)["totals"]
        activity = stats.activity()["days"][0]
        for key, expected in [("sets", 1), ("volume", 80), ("minutes", snapshot["session"]["minutes"])]:
            self.assertEqual(summary[key], expected)
            self.assertEqual(activity[key], expected)
