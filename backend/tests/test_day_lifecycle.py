"""AC-2 / AC-3 / AC-4：按日期取消、设备时区的业务日期、日常对话按天分开。"""
import contextvars
import sys
import threading
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import (TMP, TOKENS, Script, ai, clock, db, fresh_db, make_program, plan, say, svc,  # noqa: E402
                     write_users_file)

from app import stats  # noqa: E402

SYD = "Australia/Sydney"
BENCH = [{"name": "杠铃卧推", "kind": "strength", "sets": 3, "reps": "8", "weight": 60}]


def at(*args):
    return datetime(*args, tzinfo=timezone.utc)


class CancellationTest(unittest.TestCase):
    def setUp(self):
        fresh_db()
        # 悉尼 2026-10-30（周五）10:00
        self._clock = clock.using(SYD, at(2026, 10, 29, 23, 0))
        self._clock.__enter__()
        self.program = make_program()

    def tearDown(self):
        self._clock.__exit__(None, None, None)

    def test_cancel_today_is_date_scoped_and_idempotent(self):
        first = svc.cancel_day("2026-10-30", "累了")
        again = svc.cancel_day("2026-10-30")
        self.assertTrue(first["cancelled"])
        self.assertTrue(again["already_cancelled"])
        self.assertEqual(len(svc.overrides_between("2026-01-01", "2026-12-31")), 1)
        self.assertEqual(svc.get_active_program()["days"], self.program["days"])
        self.assertFalse(svc.is_cancelled("2026-10-31"))
        self.assertFalse(svc.is_cancelled("2026-11-06"))  # 下周同一天
        week = svc.week_overview(svc.get_active_program())
        self.assertEqual([w["cancelled"] for w in week], [False, False, False, False, True, False, False])
        # 下周五（模板同一天）不受影响
        with clock.using(SYD, at(2026, 11, 5, 23, 0)):
            self.assertFalse(svc.week_overview(svc.get_active_program())[4]["cancelled"])

    def test_cancel_tomorrow_leaves_today(self):
        svc.cancel_day("2026-10-31")
        self.assertFalse(svc.is_cancelled("2026-10-30"))
        with clock.using(SYD, at(2026, 10, 30, 23, 0)):
            self.assertEqual(svc.today(), "2026-10-31")
            self.assertTrue(svc.is_cancelled(svc.today()))

    def test_unlogged_session_is_marked_not_deleted_and_logged_one_is_refused(self):
        s = svc.create_session("上肢", BENCH)
        svc.cancel_day("2026-10-30")
        self.assertEqual(svc.get_session(s["id"])["status"], "cancelled")
        self.assertIsNone(svc.get_active_session())
        svc.restore_day("2026-10-30")
        logged = svc.create_session("上肢", BENCH)
        svc.log_set(logged["exercises"][0]["id"], 60, 8)
        with self.assertRaises(ValueError):
            svc.cancel_day("2026-10-30")
        self.assertEqual(len(svc.get_session(logged["id"])["exercises"][0]["sets"]), 1)
        self.assertEqual(svc.get_session(logged["id"])["status"], "active")

    def test_previous_day_logged_session_keeps_identity(self):
        with clock.using(SYD, at(2026, 10, 29, 11, 0)):  # 悉尼 10-29 22:00 开始
            s = svc.create_session("上肢", BENCH)
            svc.log_set(s["exercises"][0]["id"], 60, 8)
        # 过了午夜：今天 10-30
        svc.cancel_day("2026-10-30")
        active = svc.get_active_session()
        self.assertEqual((active["id"], active["date"], active["status"]), (s["id"], "2026-10-29", "active"))
        with self.assertRaises(ValueError):
            ai._run_tool("set_today_session", {"title": "下肢", "day_index": 4, "exercises": BENCH})
        self.assertEqual(svc.get_active_session()["date"], "2026-10-29")

    def test_restore_clears_only_that_date(self):
        svc.cancel_day("2026-10-30")
        svc.cancel_day("2026-10-31")
        self.assertTrue(svc.restore_day("2026-10-30")["restored"])
        self.assertFalse(svc.restore_day("2026-10-30")["restored"])
        self.assertFalse(svc.is_cancelled("2026-10-30"))
        self.assertTrue(svc.is_cancelled("2026-10-31"))

    def test_invalid_dates_are_rejected(self):
        for bad in ("2026-13-01", "tomorrow", "2026/10/30", "", "2026-10-30T00:00"):
            with self.assertRaises(ValueError):
                svc.cancel_day(bad)

    def test_replan_old_unlogged_session_moves_consistently(self):
        with clock.using(SYD, at(2026, 10, 27, 23, 0)):  # 10-28 周三
            old = svc.create_session("旧的", BENCH, program_id=None, day_index=2)
        program = svc.get_active_program()
        s = ai._run_tool("set_today_session", {"title": "上肢", "day_index": 4, "exercises": BENCH})
        self.assertEqual(s["id"], old["id"])
        self.assertEqual((s["date"], s["day_index"], s["program_id"]), ("2026-10-30", 4, program["id"]))

    def test_replan_logged_session_keeps_date(self):
        s = svc.create_session("上肢", BENCH, program_id=None, day_index=4)
        svc.log_set(s["exercises"][0]["id"], 60, 8)
        out = svc.replan_session(s["id"], "上肢2", BENCH + [{"name": "深蹲", "kind": "strength", "sets": 3, "reps": "5", "weight": 80}],
                                 day_index=0, program_id=self.program["id"])
        self.assertEqual((out["date"], out["day_index"], out["program_id"]), ("2026-10-30", 4, None))
        self.assertEqual(len(out["exercises"][0]["sets"]), 1)

    def test_set_today_session_restores_cancelled_today(self):
        svc.cancel_day("2026-10-30")
        svc.cancel_day("2026-10-31")
        ai._run_tool("set_today_session", {"title": "上肢", "day_index": 4, "exercises": BENCH})
        self.assertFalse(svc.is_cancelled("2026-10-30"))
        self.assertTrue(svc.is_cancelled("2026-10-31"))


class BusinessDateTest(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_sydney_after_midnight_while_utc_is_previous_day(self):
        with clock.using(SYD, at(2026, 10, 30, 13, 30)):  # UTC 10-30 13:30 = 悉尼 10-31 00:30（夏令时 +11）
            self.assertEqual(svc.today(), "2026-10-31")
            self.assertEqual(svc.today_index(), 5)
            self.assertEqual(stats.period_range("week", 0)["start"], date(2026, 10, 26))
            self.assertEqual(stats.period_range("day", -1)["start"], date(2026, 10, 30))
            ctx = ai.build_context("coach")
            self.assertIn("今天是 2026-10-31", ctx)
            self.assertIn("明天是 2026-11-01", ctx)
        with clock.using("UTC", at(2026, 10, 30, 13, 30)):
            self.assertEqual(svc.today(), "2026-10-30")

    def test_dst_end_boundary(self):
        # 悉尼 2026-04-05 03:00 夏令时结束（+11 → +10）
        with clock.using(SYD, at(2026, 4, 5, 13, 30)):
            self.assertEqual(svc.today(), "2026-04-05")  # 23:30 +10
        with clock.using(SYD, at(2026, 4, 5, 14, 30)):
            self.assertEqual(svc.today(), "2026-04-06")  # 00:30，周一
            self.assertEqual(stats.period_range("week", 0)["start"], date(2026, 4, 6))
        with clock.using(SYD, at(2026, 4, 4, 13, 30)):
            self.assertEqual(svc.today(), "2026-04-05")  # 00:30 +11，UTC 还是 04-04

    def test_dst_start_boundary(self):
        # 悉尼 2026-10-04 02:00 夏令时开始（+10 → +11）
        with clock.using(SYD, at(2026, 10, 3, 13, 59)):
            self.assertEqual(svc.today(), "2026-10-03")
        with clock.using(SYD, at(2026, 10, 3, 14, 0)):
            self.assertEqual(svc.today(), "2026-10-04")

    def test_concurrent_users_do_not_leak(self):
        results = {}
        barrier = threading.Barrier(2)

        def worker(name, zone):
            clock.bind(ZoneInfo(zone), at(2026, 10, 30, 13, 30))
            barrier.wait()
            results[name] = svc.today()

        threads = [threading.Thread(target=contextvars.copy_context().run, args=(worker, n, z))
                   for n, z in (("syd", SYD), ("la", "America/Los_Angeles"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results, {"syd": "2026-10-31", "la": "2026-10-30"})

    def test_overnight_session_and_recent_finish(self):
        with clock.using(SYD, at(2026, 10, 30, 11, 0)):  # 悉尼 22:00 开始
            s = svc.create_session("上肢", BENCH)
            svc.log_set(s["exercises"][0]["id"], 60, 8)
        with clock.using(SYD, at(2026, 10, 30, 14, 0)):  # 01:00 第二天，同一次训练
            self.assertEqual(svc.get_active_session()["id"], s["id"])
            svc.finish_session(s["id"])
            self.assertEqual(svc.get_session(s["id"])["finished_at"], "2026-10-31 01:00:00")
        with clock.using(SYD, at(2026, 10, 31, 4, 0)):  # 15:00，完成 14 小时
            self.assertEqual(svc.get_current_session()["id"], s["id"])
        with clock.using(SYD, at(2026, 10, 31, 8, 0)):  # 19:00，超过 16 小时
            self.assertIsNone(svc.get_current_session())
        with clock.using(SYD, at(2026, 10, 31, 8, 0)):
            self.assertEqual(stats.summarize("week", 0, stats.sessions_in("week", 0))["totals"]["sessions"], 1)

    def test_invalid_zone(self):
        for bad in ("Mars/Olympus", "GMT+10:00", "../etc/passwd", ""):
            with self.assertRaises(ValueError):
                clock.parse_zone(bad)


class ChatIsolationTest(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_today_history_excludes_earlier_days_but_keeps_rows(self):
        with db.connect() as conn:  # 升级前的旧记录没有日期
            conn.execute("INSERT INTO chat_message (thread, role, content) VALUES ('coach', 'user', '旧的：取消明天')")
        with clock.using(SYD, at(2026, 10, 29, 1, 0)):
            svc.add_chat_message("coach", "user", "昨天：把周一改成背")
            svc.add_chat_message("session-7", "user", "训练中：换个动作")
        with clock.using(SYD, at(2026, 10, 30, 1, 0)):
            svc.add_chat_message("coach", "user", "今天：你好")
            self.assertEqual([m["content"] for m in svc.chat_history("coach")], ["今天：你好"])
            # 训练中的对话跟着训练走，跨过午夜还在
            self.assertEqual([m["content"] for m in svc.chat_history("session-7")], ["训练中：换个动作"])
            svc.clear_chat("coach")
            self.assertEqual(svc.chat_history("coach"), [])
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chat_message WHERE thread = 'coach'").fetchone()[0], 2)
        with clock.using(SYD, at(2026, 10, 29, 1, 0)):
            self.assertEqual([m["content"] for m in svc.chat_history("coach")], ["昨天：把周一改成背"])

    def test_old_commands_are_not_replayed_to_model(self):
        with clock.using(SYD, at(2026, 10, 29, 1, 0)):
            svc.add_chat_message("coach", "user", "昨天：取消明天的训练")
        with clock.using(SYD, at(2026, 10, 30, 1, 0)):
            script = Script(plan("read_only"), say("早上好"))
            with mock.patch.object(ai, "_complete", script):
                out = ai.chat("coach", "早")
            self.assertEqual(out["reply"], "早上好")
            for call in script.calls:
                self.assertNotIn("昨天：取消明天的训练", str(call["input"]))
            self.assertEqual([m["content"] for m in svc.chat_history("coach")], ["早", "早上好"])


try:
    from fastapi.testclient import TestClient
except Exception:  # httpx 没装时跳过 HTTP 层测试，服务层测试照常运行
    TestClient = None


@unittest.skipIf(TestClient is None, "fastapi.testclient 不可用")
class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import main, users
        # 测试运行器可能在 support 之前就导入了 app（用它自己的临时目录）：口令文件和用户数据库都指向这里的临时目录
        cls._patches = [
            mock.patch.object(users, "USERS_FILE", write_users_file()),
            mock.patch.object(users, "USERS_DIR", TMP / "users"),
            mock.patch.object(users, "_cache", (-1.0, {})),
        ]
        for p in cls._patches:
            p.start()
        cls.main = main
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls._patches):
            p.stop()

    def get(self, path, user, zone=None):
        headers = {"Authorization": f"Bearer {TOKENS[user]}"}
        if zone:
            headers["X-Timezone"] = zone
        return self.client.get("/api" + path, headers=headers)

    @staticmethod
    def local_day(zone):
        return datetime.now(ZoneInfo(zone)).date().isoformat()

    def test_timezone_header_saved_fallback_default_and_invalid(self):
        # +14 和 -11 的两个时区永远不是同一天，用来检查用户之间不串
        east, west = "Pacific/Kiritimati", "Pacific/Pago_Pago"
        r = self.get("/today", "alice", east)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["date"], self.local_day(east))
        # 不带头：用 alice 保存的时区；bob 没发过别的时区：悉尼
        self.assertEqual(self.get("/today", "alice").json()["date"], self.local_day(east))
        self.assertEqual(self.get("/today", "bob").json()["date"], self.local_day(SYD))
        self.assertEqual(self.get("/today", "bob", west).json()["date"], self.local_day(west))
        self.assertEqual(self.get("/today", "alice").json()["date"], self.local_day(east))
        self.assertEqual(self.get("/today", "bob").json()["date"], self.local_day(west))
        self.assertEqual(self.get("/today", "alice", "Not/AZone").status_code, 400)
        self.assertEqual(self.get("/today", "alice", "Not/AZone").status_code, 400)
        self.assertEqual(self.client.get("/api/today", headers={"Authorization": "Bearer nope"}).status_code, 401)

    def test_cancel_restart_endpoints(self):
        h = {"Authorization": f"Bearer {TOKENS['bob']}", "X-Timezone": SYD}
        today = self.get("/today", "bob", SYD).json()["date"]
        self.assertEqual(self.client.post(f"/api/days/{today}/cancel", headers=h).status_code, 200)
        self.assertEqual(self.client.post(f"/api/days/{today}/cancel", headers=h).status_code, 200)
        self.assertTrue(self.get("/today", "bob", SYD).json()["cancelled"])
        self.assertEqual(self.client.post("/api/days/2026-02-30/cancel", headers=h).status_code, 400)
        self.assertEqual(self.client.delete(f"/api/days/{today}/cancel", headers=h).status_code, 200)
        self.assertFalse(self.get("/today", "bob", SYD).json()["cancelled"])


if __name__ == "__main__":
    unittest.main()
