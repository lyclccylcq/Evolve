"""Daily conversations and training threads have different retention rules."""
from datetime import datetime, timezone
import sqlite3
import unittest

from .support import clock, db, fresh_db, svc
from app import chat_store


class ChatStoreTests(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_same_instant_different_local_dates_and_session_scope(self):
        now = datetime(2026, 12, 18, 21, tzinfo=timezone.utc)
        for zone, content in (("UTC", "day-a"), ("Asia/Shanghai", "day-b")):
            with clock.using(zone, now):
                for thread in ("coach", "session-3"):
                    svc.add_chat_message(thread, "user", content)
        with clock.using("Asia/Shanghai", now):
            self.assertEqual([m["content"] for m in chat_store.chat_history("coach")], ["day-b"])
            self.assertEqual([m["content"] for m in chat_store.chat_history("session-3")], ["day-a", "day-b"])
            chat_store.clear_chat("coach")
            chat_store.clear_chat("session-3")
            self.assertEqual(svc.chat_history("coach"), [])
        with clock.using("UTC", now):
            self.assertEqual([m["content"] for m in svc.chat_history("coach")], ["day-a"])
            self.assertEqual(svc.chat_history("session-3"), [])

    def test_failed_second_insert_rolls_back_entire_exchange(self):
        with db.connect() as conn:
            conn.execute("CREATE TRIGGER reject_reply BEFORE INSERT ON chat_message "
                         "WHEN NEW.role = 'assistant' BEGIN SELECT RAISE(ABORT, 'fixture'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            chat_store.add_chat_exchange("coach", "question", "reply", "2026-12-18")
        self.assertEqual(svc.chat_history("coach", day="2026-12-18"), [])
