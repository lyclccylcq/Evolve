"""个人主页只使用临时账号、合成资料和固定的服务端时钟。"""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from .support import TMP, TOKENS, clock, db, fresh_db, svc, write_users_file
from app import main, personal, users


class PersonalApiTests(unittest.TestCase):
    def setUp(self):
        index = write_users_file()
        accounts = json.loads(index.read_text())
        accounts["alice"]["label"] = " 小风\n"
        index.write_text(json.dumps(accounts))
        for key, value in (("USERS_FILE", index), ("USERS_DIR", Path(tempfile.mkdtemp(dir=TMP))),
                           ("OWNER_TOKEN", "owner-fixture"), ("_cache", (-1.0, {}))):
            patch = mock.patch.object(users, key, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.instant = datetime(2026, 12, 20, 16, 15, tzinfo=timezone.utc)
        bind = clock.bind
        patch = mock.patch.object(clock, "bind", lambda zone: bind(zone, self.instant))
        patch.start()
        self.addCleanup(patch.stop)

    def request(self, method="GET", data=None, account="alice", zone="Asia/Shanghai", status=200):
        path = {"GET": "", "PUT": "/appearance", "POST": "/check-in"}[method]
        headers = {"Authorization": "Bearer " + TOKENS[account], "X-Timezone": zone}
        response = self.client.request(method, "/api/personal" + path, json=data, headers=headers)
        self.assertEqual(status, response.status_code, response.text)
        return response.json()

    def test_default_and_account_bound_appearance(self):
        default = self.request()
        self.assertEqual(set(default), {"name", "avatar_id", "title_id", "titles", "week", "today",
                                        "today_index", "total_days", "streak"})
        self.assertEqual(("小风", "tabby", "rookie"), (default["name"], default["avatar_id"], default["title_id"]))
        self.assertEqual([False] * 7, default["week"])
        self.assertEqual(9, len(set(personal.AVATARS)))
        for avatar in personal.AVATARS:
            self.assertEqual(avatar, self.request("PUT", {"avatar_id": avatar})["avatar_id"])
        self.request("POST", {})
        self.request("PUT", {"title_id": "first"})
        self.assertEqual("bear", self.request()["avatar_id"])
        self.assertEqual("first", self.request()["title_id"])
        self.assertEqual(dict(default, name="训练者"), self.request(account="bob"))
        self.assertEqual({}, self.client.get("/api/profile", headers={
            "Authorization": "Bearer " + TOKENS["alice"]}).json())

    def test_reject_arbitrary_images_dates_and_locked_titles(self):
        original = self.request()
        for patch in ({"avatar_id": "https://fixture.invalid/x"}, {"avatar_id": "content://photos/1"},
                      {"avatar_id": "../x"}, {"title_id": "first"}, {"title_id": "made-up"},
                      {"avatar_id": "panda", "title_id": "first"}, {}):
            self.request("PUT", patch, status=400)
        for patch in ({"name": "other"}, {"total_days": 300}, {"avatar_id": 1}, {"image": "data:"}):
            self.request("PUT", patch, status=422)
        self.request("POST", {"day": "2026-12-13"}, status=422)
        self.assertEqual(original, self.request())

    def test_midnight_week_rollover_and_skipped_day(self):
        sunday = self.request("POST", {}, zone="UTC")
        self.assertEqual("2026-12-20", sunday["today"])
        self.assertEqual([False] * 6 + [True], sunday["week"])
        monday = self.request()
        self.assertEqual((0, 1, 1), (monday["today_index"], monday["streak"], monday["total_days"]))
        self.assertFalse(any(monday["week"]))
        second = self.request("POST", {})
        self.assertEqual((2, 2), (second["streak"], second["total_days"]))
        self.assertEqual(second, self.request("POST", {}))
        self.assertEqual(1, self.request(zone="UTC")["streak"])
        self.request("PUT", {"title_id": "first"})
        self.instant += timedelta(days=2)
        self.assertEqual(0, self.request()["streak"])
        third = self.request("POST", {})
        self.assertEqual((1, 3, "first"), (third["streak"], third["total_days"], third["title_id"]))
        self.assertEqual([True, False, True] + [False] * 4, third["week"])
        self.assertEqual("spark", self.request("PUT", {"title_id": "spark"})["title_id"])


class CheckInStorageTests(unittest.TestCase):
    def setUp(self):
        self.path = fresh_db()
        self.now = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)

    def test_duplicate_concurrent_signs_count_once_and_do_not_touch_training(self):
        def sign(_):
            db.use(self.path)
            with clock.using("UTC", self.now):
                return personal.check_in()
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(sign, range(12)))
        self.assertTrue(all(r["total_days"] == r["streak"] == 1 for r in results))
        with clock.using("UTC", self.now + timedelta(minutes=1)):
            self.assertEqual(2, personal.check_in()["streak"])
        with db.connect() as conn:
            for table in ("session", "set_log", "profile", "coach_job"):
                self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM " + table).fetchone()[0])

    def test_every_threshold_and_explicit_reset_boundaries(self):
        for key, _, days in personal.TITLES:
            if days:
                with self.assertRaises(ValueError):
                    personal.equip(None, key)
                with db.connect() as conn:
                    conn.executemany("INSERT OR IGNORE INTO daily_check_in VALUES (?)",
                                     [((self.now.date() - timedelta(days=i)).isoformat(),) for i in range(days)])
            self.assertEqual(key, personal.equip(None, key)["title_id"])
        personal.equip("panda", None)
        db.init_db()
        svc.reset("profile")
        self.assertEqual("century", personal.home()["title_id"])
        self.assertEqual("panda", personal.home()["avatar_id"])
        svc.reset("all")
        home = personal.home()
        self.assertEqual((0, "tabby", "rookie"), (home["total_days"], home["avatar_id"], home["title_id"]))
