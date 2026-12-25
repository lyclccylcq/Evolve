"""榜单行为回归：仅使用运行器临时目录里的合成多用户数据。"""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import TMP, clock, db, svc  # noqa: E402
from app import leaderboard, main, personal, users  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

NOW = datetime(2026, 12, 11, 12, tzinfo=ZoneInfo("Asia/Shanghai"))


class LeaderboardTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="leaderboard-", dir=TMP)
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.owner = self.base / "owner.db"
        self.registry = self.base / "users.json"
        self.registry.write_text("{}")
        self.patch = mock.patch.multiple(users, USERS_DIR=self.base / "users", USERS_FILE=self.registry,
                                         OWNER_TOKEN="synthetic-owner", _cache=(-1.0, {}))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        patch = mock.patch.object(db, "DB_PATH", str(self.owner))
        patch.start()
        self.addCleanup(patch.stop)
        self.time = clock.using("Asia/Shanghai", NOW)
        self.time.__enter__()
        self.addCleanup(self.time.__exit__, None, None, None)
        self.owner.parent.mkdir(exist_ok=True)
        db.use(str(self.owner))
        db.init_db()

    def account(self, name, label=None):
        registry = json.loads(self.registry.read_text())
        registry[name] = {"token_sha256": hashlib.sha256(("token-" + name).encode()).hexdigest(),
                          "label": label or name, "invite": "PRIVATE-INVITE"}
        self.registry.write_text(json.dumps(registry))
        # 避免文件系统时间粒度影响本测试的多次注册。
        users._cache = (-1.0, {})
        return Path(users.db_path(name))

    def session(self, path, day, sets=(), status="done"):
        path.parent.mkdir(parents=True, exist_ok=True)
        db.use(str(path))
        db.init_db()
        with db.connect() as conn:
            sid = conn.execute("INSERT INTO session (date, title, status) VALUES (?, 'private-title', ?)",
                               (day, status)).lastrowid
            eid = conn.execute("INSERT INTO session_exercise (session_id, position, name) VALUES (?, 0, 'private-exercise')",
                               (sid,)).lastrowid
            conn.executemany("INSERT INTO set_log (exercise_id, weight, reps, created_at) VALUES (?, ?, ?, '2026-12-20 18:00:00')",
                             [(eid, weight, reps) for weight, reps in sets])
        db.use(str(self.owner))
        return sid, eid

    def test_sum_real_sets_across_exercises_and_sessions(self):
        alice = self.account("alice", "阿梨")
        sid, _ = self.session(alice, "2026-12-11", [(60, 8), (60, 8)], status="active")
        with db_context(alice), db.connect() as conn:
            eid = conn.execute("INSERT INTO session_exercise (session_id, position, name) VALUES (?, 1, 'private')", (sid,)).lastrowid
            conn.execute("INSERT INTO set_log (exercise_id, weight, reps) VALUES (?, 20, 10)", (eid,))
        self.session(alice, "2026-12-11", [(30, 10)])
        self.session(alice, "2026-12-10", [(100, 10)])
        self.session(alice, "2026-12-11", [(999, 99)], status="cancelled")
        self.session(alice, "2026-12-12", [(999, 99)])  # 未来日期不提前计入本周/月
        day = leaderboard.summarize("day")["entries"][0]
        self.assertEqual((day["volume"], day["sets"], day["sessions"]), (1460, 4, 2))
        self.assertEqual(leaderboard.summarize("week")["entries"][0]["volume"], 2460)
        self.assertEqual(leaderboard.summarize("month")["entries"][0]["volume"], 2460)

    def test_daily_excludes_unlogged_cancelled_historical_only_and_removed_accounts(self):
        for name in ("empty", "cancelled", "old", "missing"):
            self.account(name)
        self.session(Path(users.db_path("empty")), "2026-12-11")
        self.session(Path(users.db_path("cancelled")), "2026-12-11", [(100, 10)], status="cancelled")
        self.session(Path(users.db_path("old")), "2026-11-30", [(100, 10)])
        self.session(Path(users.db_path("removed")), "2026-12-11", [(999, 99)])
        self.assertEqual(leaderboard.summarize("day")["entries"], [])
        self.assertFalse(Path(users.db_path("missing")).exists())
        zero = self.account("zero", "徒手训练者")
        self.session(zero, "2026-12-11", [(0, 30)])
        row = leaderboard.summarize("day")["entries"][0]
        self.assertEqual((row["volume"], row["sets"]), (0, 1))

    def test_week_month_include_current_untrained_accounts_and_zero_ties(self):
        active = self.account("active", "活跃")
        self.session(active, "2026-12-11", [(60, 8)])
        old = self.account("old", "历史训练者")
        self.session(old, "2026-11-30", [(100, 10)])
        empty = self.account("empty", "只开训未记组")
        self.session(empty, "2026-12-11")
        cancelled = self.account("cancelled", "只取消过训练")
        self.session(cancelled, "2026-12-11", [(99, 99)], status="cancelled")
        future = self.account("future", "未来日期")
        self.session(future, "2026-12-12", [(99, 99)])
        bodyweight = self.account("bodyweight", "徒手训练者")
        self.session(bodyweight, "2026-12-11", [(0, 30)])
        missing = self.account("missing", "还未训练")
        self.session(Path(users.db_path("removed")), "2026-12-11", [(999, 99)])
        before = {path: hashlib.sha256(path.read_bytes()).digest()
                  for path in (active, old, empty, cancelled, future, bodyweight, self.owner)}
        db.use(str(missing))
        for period in ("week", "month"):
            with self.subTest(period=period):
                board = leaderboard.summarize(period)
                rows = {row["name"]: row for row in board["entries"]}
                self.assertEqual(board["participants"], 8)
                self.assertEqual(set(rows), {"活跃", "历史训练者", "只开训未记组", "只取消过训练",
                                             "未来日期", "徒手训练者", "还未训练", "主用户"})
                self.assertEqual((rows["活跃"]["rank"], rows["活跃"]["volume"]), (1, 480))
                for name in set(rows) - {"活跃"}:
                    self.assertEqual((rows[name]["rank"], rows[name]["volume"]), (2, 0))
                    expected = (1, 1) if name == "徒手训练者" else (0, 0)
                    self.assertEqual((rows[name]["sets"], rows[name]["sessions"]), expected)
                self.assertEqual(board["my_rank"], 2)
                self.assertEqual([row["name"] for row in board["entries"] if row["is_me"]], ["还未训练"])
                self.assertEqual(db.current_path(), str(missing))
                self.assertFalse(missing.exists())
        for path, digest in before.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), digest)

    def test_all_untrained_users_share_first_rank_in_current_and_previous_week_month(self):
        missing = self.account("missing", "未初始化")
        empty = self.account("empty", "空训练")
        self.session(empty, "2026-12-11")
        for period in ("week", "month"):
            for offset in (0, -1):
                with self.subTest(period=period, offset=offset):
                    board = leaderboard.summarize(period, offset)
                    self.assertEqual(board["participants"], 3)
                    self.assertEqual(board["my_rank"], 1)
                    self.assertEqual([row["rank"] for row in board["entries"]], [1, 1, 1])
                    for row in board["entries"]:
                        self.assertEqual((row["volume"], row["sets"], row["sessions"]), (0, 0, 0))
        day = leaderboard.summarize("day")
        self.assertEqual(day["participants"], 0)
        self.assertIsNone(day["my_rank"])
        self.assertFalse(missing.exists())

    def test_api_current_user_without_training_gets_week_month_rank_only(self):
        active = self.account("active", "活跃")
        self.session(active, "2026-12-11", [(60, 8)])
        self.account("bob", "小博")
        unused = self.account("unused", "未使用")
        real_bind = clock.bind
        headers = {"Authorization": "Bearer token-bob", "X-Timezone": "Asia/Shanghai"}
        with mock.patch.object(clock, "bind", side_effect=lambda zone: real_bind(zone, NOW)), TestClient(main.app) as client:
            for period in ("week", "month"):
                response = client.get("/api/leaderboard?period=" + period, headers=headers)
                self.assertEqual(response.status_code, 200)
                board = response.json()
                self.assertEqual(board["participants"], 4)
                self.assertEqual(board["my_rank"], 2)
                mine = next(row for row in board["entries"] if row["is_me"])
                self.assertEqual((mine["name"], mine["volume"], mine["sets"], mine["sessions"]), ("小博", 0, 0, 0))
                self.assertEqual(set(mine), {"name", "title", "title_id", "avatar_id", "volume", "sets", "sessions", "is_me", "rank"})
            day = client.get("/api/leaderboard?period=day", headers=headers).json()
            self.assertEqual(day["participants"], 1)
            self.assertIsNone(day["my_rank"])
            self.assertFalse(any(row["is_me"] for row in day["entries"]))
            prior = client.get("/api/leaderboard?period=month&offset=-1", headers=headers).json()
            self.assertEqual(prior["my_rank"], 1)
            self.assertEqual(prior["participants"], 4)
        self.assertFalse(unused.exists())

    def test_renamed_peers_and_owner_use_current_names_even_for_empty_periods(self):
        alice = self.account("alice", "旧昵称")
        self.session(alice, "2026-12-11", [(20, 10)])
        self.session(self.owner, "2026-12-11", [(10, 10)])
        personal.rename("新昵称")
        with db_context(alice):
            personal.rename("新昵称")
            svc.set_setting("private_setting", "private-value")
        before = alice.read_bytes()
        for period, offset in (("day", 0), ("week", 0), ("month", -1)):
            rows = leaderboard.summarize(period, offset)["entries"]
            self.assertEqual(["新昵称", "新昵称"], [r["name"] for r in rows])
            self.assertEqual(1, sum(r["is_me"] for r in rows))
            self.assertEqual(0 if offset else 100, next(r["volume"] for r in rows if r["is_me"]))
            self.assertNotIn("private-value", str(rows))
        self.assertEqual(before, alice.read_bytes())
        self.assertEqual(db.current_path(), str(self.owner))

    def test_precision_ties_owner_and_current_user(self):
        alice, bob = self.account("alice", "A"), self.account("bob", "B")
        self.session(alice, "2026-12-11", [(10.25, 3)])
        self.session(bob, "2026-12-11", [(10.25, 3)])
        self.session(self.owner, "2026-12-11", [(10, 3)])
        db.use(str(bob))
        result = leaderboard.summarize("day")
        self.assertEqual([r["rank"] for r in result["entries"]], [1, 1, 3])
        self.assertEqual([r["volume"] for r in result["entries"]], [30.75, 30.75, 30])
        self.assertEqual([r["is_me"] for r in result["entries"]], [False, True, False])
        self.assertEqual(result["my_rank"], 1)
        self.assertEqual(db.current_path(), str(bob))
        db.use(str(self.owner))
        self.assertEqual(leaderboard.summarize("day")["my_rank"], 3)

    def test_peer_titles_follow_manual_and_auto_without_publishing_measurements(self):
        path = self.account("alice", "示例")
        self.session(path, "2026-11-01", [(100, 10)])

        def entry():
            return next(row for row in leaderboard.summarize("week")["entries"] if not row["is_me"])

        self.assertEqual(entry()["title"], "一吨新秀")
        with db_context(path):
            svc.update_profile({"age": "25", "weight_kg": "96", "height_cm": "200", "goal": "private-goal"})
            personal.equip(None, "bmi_small")
        before = path.read_bytes()
        self.assertEqual({"name": "示例", "title": "小胃袋", "title_id": "bmi_small",
                          "avatar_id": "tabby", "volume": 0, "sets": 0,
                          "sessions": 0, "is_me": False, "rank": 1}, entry())
        self.assertEqual(before, path.read_bytes())
        with db_context(path):
            svc.update_profile({"weight_kg": "95"})
        self.assertEqual(entry()["title"], "初来乍到")
        with db_context(path):
            with db.connect() as conn:
                conn.execute("UPDATE session_exercise SET name='引体向上'")
            personal.equip(None, "back_1")
        self.assertEqual(entry()["title"], "开背新手")
        with db_context(path):
            svc.reset("sessions")
        self.assertEqual(entry()["title"], "初来乍到")
        self.assertEqual(str(self.owner), db.current_path())

    def test_display_ids_are_whitelisted_and_private_settings_never_returned(self):
        path = self.account("one", "同名")
        self.session(path, "2026-12-11", [(100, 10)])
        with db_context(path):
            personal.equip("frog", None)
        row = leaderboard.summarize("week")["entries"][0]
        self.assertEqual((row["avatar_id"], row["title_id"]), ("frog", "weight_1t"))
        with db_context(path), db.connect() as conn:
            conn.execute("UPDATE app_setting SET value='private-setting' WHERE key='personal_avatar'")
            conn.execute("INSERT OR REPLACE INTO app_setting VALUES ('personal_title','private-setting')")
        board = leaderboard.summarize("week")
        self.assertEqual(board["entries"][0]["avatar_id"], "tabby")
        self.assertNotIn("private", json.dumps(board))

    def test_previous_rank_uses_path_handles_ties_and_skips_untrained_periods(self):
        # 名称相同，上一日只有一人领先，且该成员在当前日未出现。
        same = self.account("one", "主用户")
        other = self.account("two", "主用户")
        self.session(same, "2026-12-10", [(50, 2)])
        self.session(other, "2026-12-10", [(200, 1)])
        self.session(self.owner, "2026-12-10", [(100, 1)])
        self.assertIsNone(leaderboard.summarize("day")["previous_rank"])
        self.session(self.owner, "2026-12-11", [(0, 10)])
        day = leaderboard.summarize("day")
        self.assertEqual((day["my_rank"], day["previous_rank"]), (1, 2))
        self.assertNotIn("_previous", json.dumps(day))
        self.assertIsNone(leaderboard.summarize("week")["previous_rank"])
        self.session(self.owner, "2026-12-03", [(0, 8)])
        self.session(same, "2026-12-03", [(100, 1)])
        self.assertEqual(leaderboard.summarize("week")["previous_rank"], 2)
        self.assertIsNone(leaderboard.summarize("month")["previous_rank"])
        self.session(self.owner, "2026-11-30", [(80, 5)])
        self.assertEqual(leaderboard.summarize("month")["previous_rank"], 1)

    def test_aggregate_cache_keeps_ranks_private_and_rechecks_membership_and_writes(self):
        other = self.account("other", "Other")
        self.session(other, "2026-12-11", [(50, 2)])
        self.session(other, "2026-12-10", [(50, 2)])
        self.session(self.owner, "2026-12-11", [(80, 2)])
        self.session(self.owner, "2026-12-10", [(40, 2)])
        with mock.patch.object(leaderboard, "monotonic", return_value=1) as timer, \
                mock.patch.object(leaderboard, "_entry", wraps=leaderboard._entry) as load:
            first = leaderboard.summarize("day")
            self.assertEqual((first["my_rank"], first["previous_rank"]), (1, 2))
            first["entries"][0]["name"] = "client-only"
            with db_context(other):
                second = leaderboard.summarize("day")
            self.assertEqual((second["my_rank"], second["previous_rank"]), (2, 1))
            self.assertEqual([r["is_me"] for r in second["entries"]], [False, True])
            self.assertNotIn("client-only", json.dumps(second))
            self.assertEqual(load.call_count, 2)
            self.session(other, "2026-12-11", [(90, 1)])
            self.assertEqual(leaderboard.summarize("day")["my_rank"], 2)
            self.assertEqual(load.call_count, 3)
            self.registry.write_text("{}")
            users._cache = (-1.0, {})
            self.assertEqual(leaderboard.summarize("day")["participants"], 1)
            timer.return_value = 8
            self.assertEqual(leaderboard.summarize("day")["my_rank"], 1)
            self.assertEqual(load.call_count, 4)

    def test_calendar_boundaries_and_previous_periods(self):
        alice = self.account("alice")
        for day, weight in (("2026-11-30", 100), ("2026-12-01", 200), ("2026-12-06", 300),
                            ("2026-12-07", 400), ("2026-12-11", 500)):
            self.session(alice, day, [(weight, 1)])
        week = leaderboard.summarize("week")
        self.assertEqual((week["start"], week["end"]), ("2026-12-07", "2026-12-13"))
        self.assertEqual(week["entries"][0]["volume"], 900)
        self.assertEqual(leaderboard.summarize("week", -1)["entries"][0]["volume"], 600)
        self.assertEqual(leaderboard.summarize("month")["entries"][0]["volume"], 1400)
        self.assertEqual(leaderboard.summarize("month", -1)["entries"][0]["volume"], 100)
        self.assertEqual(leaderboard.summarize("day", -1)["entries"], [])
        with clock.using("Asia/Shanghai", datetime(2027, 1, 1, 12, tzinfo=ZoneInfo("Asia/Shanghai"))):
            self.assertEqual(leaderboard.summarize("month", -1)["start"], "2026-12-01")
        with clock.using("UTC", datetime(2026, 12, 7, 0, tzinfo=ZoneInfo("UTC"))):
            self.assertEqual(leaderboard.summarize("week")["entries"][0]["volume"], 400)
        for period, offset in (("year", 0), ("invalid", 0), ("day", 1), ("month", -99999)):
            with self.assertRaises(ValueError):
                leaderboard.summarize(period, offset)

    def test_deleting_records_recomputes_without_cached_stale_rank(self):
        alice = self.account("alice")
        sid, eid = self.session(alice, "2026-12-11", [(60, 8), (50, 8)])
        self.assertEqual(leaderboard.summarize("day")["entries"][0]["volume"], 880)
        with db_context(alice):
            with db.connect() as conn:
                set_id = conn.execute("SELECT MAX(id) FROM set_log WHERE exercise_id = ?", (eid,)).fetchone()[0]
            svc.delete_set(set_id)
        self.assertEqual(leaderboard.summarize("day")["entries"][0]["volume"], 480)
        with db_context(alice):
            svc.delete_session(sid)
        self.assertEqual(leaderboard.summarize("day")["entries"], [])
        week = leaderboard.summarize("week")
        self.assertEqual(week["participants"], 2)
        self.assertTrue(all(row["volume"] == row["sets"] == row["sessions"] == 0 for row in week["entries"]))

    def test_peer_reads_do_not_change_files_or_migrate_legacy_schema(self):
        alice, legacy = self.account("alice"), self.account("legacy")
        self.session(alice, "2026-12-11", [(60, 8)])
        legacy.parent.mkdir(exist_ok=True)
        with sqlite3.connect(str(legacy)) as conn:
            # 只有本功能需要的旧表；故意没有新版本列或其他业务表。
            conn.executescript("CREATE TABLE session(id INTEGER, date TEXT, status TEXT);"
                               "CREATE TABLE session_exercise(id INTEGER, session_id INTEGER);"
                               "CREATE TABLE set_log(exercise_id INTEGER, weight REAL, reps INTEGER);"
                               "INSERT INTO session VALUES(1, '2026-12-11', 'done');"
                               "INSERT INTO session_exercise VALUES(1, 1); INSERT INTO set_log VALUES(1, 10, 10);")
        before = {p: hashlib.sha256(p.read_bytes()).digest() for p in (alice, legacy)}
        self.assertEqual(leaderboard.summarize("week")["participants"], 3)
        self.assertEqual(db.current_path(), str(self.owner))
        for path, digest in before.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), digest)
        with db.connect() as conn:
            conn.execute("UPDATE profile SET data = '{}' WHERE id = 1")

    def test_corrupt_existing_database_does_not_publish_partial_rankings(self):
        bad = self.account("bad")
        bad.parent.mkdir(exist_ok=True)
        bad.write_bytes(b"synthetic corrupt SQLite")
        self.session(self.owner, "2026-12-11", [(60, 8)])
        for period in ("day", "week", "month"):
            with self.subTest(period=period), self.assertRaises(leaderboard.Unavailable):
                leaderboard.summarize(period)
        with TestClient(main.app) as client:
            response = client.get("/api/leaderboard", headers={"Authorization": "Bearer synthetic-owner"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(str(bad), response.text)

    def test_api_auth_public_allowlist_and_post_read_user_isolation(self):
        alice = self.account("alice", "测试昵称")
        self.session(alice, "2026-12-11", [(60, 8)])
        with db_context(alice):
            svc.update_profile({"goal": "private-goal"})
        real_bind = clock.bind
        with mock.patch.object(clock, "bind", side_effect=lambda zone: real_bind(zone, NOW)), TestClient(main.app) as client:
            self.assertEqual(client.get("/api/leaderboard").status_code, 401)
            self.assertEqual(client.get("/api/leaderboard", headers={"Authorization": "Bearer wrong"}).status_code, 401)
            headers = {"Authorization": "Bearer token-alice", "X-Timezone": "Asia/Shanghai"}
            response = client.get("/api/leaderboard?period=day", headers=headers)
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertEqual(result["timezone"], "Asia/Shanghai")
            self.assertEqual(result["my_rank"], 1)
            self.assertEqual(set(result["entries"][0]), {"name", "title", "title_id", "avatar_id", "volume", "sets", "sessions", "is_me", "rank"})
            self.assertTrue(result["entries"][0]["is_me"])
            for secret in ("private-goal", "private-exercise", "private-title", "PRIVATE-INVITE", "token_sha256", str(alice), "token-alice"):
                self.assertNotIn(secret, response.text)
            self.assertEqual(client.get("/api/profile", headers=headers).json()["goal"], "private-goal")
            self.assertEqual(client.get("/api/profile", headers={"Authorization": "Bearer synthetic-owner"}).json(), {})
            for query in ("period=year", "offset=1", "offset=-999999"):
                self.assertEqual(client.get("/api/leaderboard?" + query, headers=headers).status_code, 400)
            self.assertEqual(client.get("/api/leaderboard?offset=abc", headers=headers).status_code, 422)


from contextlib import contextmanager  # noqa: E402


@contextmanager
def db_context(path):
    before = db.current_path()
    db.use(str(path))
    try:
        yield
    finally:
        db.use(before)
