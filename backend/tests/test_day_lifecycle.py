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
SQUAT = {"name": "深蹲", "kind": "strength", "sets": 3, "reps": "5", "weight": 80}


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

    def test_failed_creation_keeps_cancellation(self):
        svc.cancel_day("2026-10-30")
        with self.assertRaises(Exception):
            ai._run_tool("set_today_session", {"title": "上肢", "day_index": 4, "exercises": [{"kind": "strength"}]})
        self.assertTrue(svc.is_cancelled("2026-10-30"))
        self.assertEqual(svc.sessions_on("2026-10-30"), [])

    def test_prior_day_unlogged_replan_clears_only_today(self):
        with clock.using(SYD, at(2026, 10, 28, 23, 0)):  # 10-29 开始、没记录
            old = svc.create_session("旧的", BENCH, day_index=3)
        svc.cancel_day("2026-10-30")
        svc.cancel_day("2026-10-31")
        s = ai._run_tool("set_today_session", {"title": "上肢", "day_index": 4, "exercises": BENCH})
        self.assertEqual((s["id"], s["date"]), (old["id"], "2026-10-30"))
        self.assertFalse(svc.is_cancelled("2026-10-30"))
        self.assertTrue(svc.is_cancelled("2026-10-31"))

    def test_failed_replan_keeps_cancellation(self):
        with clock.using(SYD, at(2026, 10, 28, 23, 0)):
            svc.create_session("旧的", BENCH, day_index=3)
        svc.cancel_day("2026-10-30")
        with self.assertRaises(Exception):
            ai._run_tool("set_today_session", {"title": "上肢", "day_index": 4, "exercises": [{"kind": "strength"}]})
        self.assertTrue(svc.is_cancelled("2026-10-30"))
        self.assertEqual(svc.get_active_session()["date"], "2026-10-29")

    def test_start_restores_today_atomically(self):
        svc.cancel_day("2026-10-30")
        svc.cancel_day("2026-10-31")
        with mock.patch.object(ai, "_complete", Script(RuntimeError("offline"), RuntimeError("offline"))):
            s = ai.plan_today()  # AI 不可用时按模板安排
        self.assertEqual(s["date"], "2026-10-30")
        self.assertFalse(svc.is_cancelled("2026-10-30"))
        self.assertTrue(svc.is_cancelled("2026-10-31"))

    def test_start_without_program_keeps_cancellation(self):
        svc.reset("plans")
        svc.cancel_day("2026-10-30")
        with self.assertRaises(svc.NotFound):
            ai.plan_today()
        self.assertTrue(svc.is_cancelled("2026-10-30"))

    def test_stale_exercise_id_cannot_record_into_cancelled_session(self):
        s = svc.create_session("上肢", BENCH)
        ex_id = s["exercises"][0]["id"]
        svc.cancel_day("2026-10-30")
        with self.assertRaises(ValueError):
            svc.log_set(ex_id, 60, 8)
        with self.assertRaises(ValueError):
            svc.add_exercise(s["id"], {"name": "深蹲", "kind": "strength", "sets": 3, "reps": "5", "weight": 80})
        self.assertEqual(svc.count_sets(ex_id), 0)
        self.assertEqual(svc.get_session(s["id"])["status"], "cancelled")

    def test_cached_ids_cannot_edit_or_finish_cancelled_session(self):
        # App 里还留着取消前的训练：改动作、删动作、点完成都不能改到已经取消的训练
        s = svc.create_session("上肢", BENCH + [SQUAT])
        ex_id, ex2_id = (e["id"] for e in s["exercises"])
        svc.cancel_day("2026-10-30")
        for fn in (lambda: svc.update_exercise(ex_id, {"weight": 70}),
                   lambda: svc.remove_exercise(ex2_id),
                   lambda: svc.finish_session(s["id"], "练完了")):
            with self.assertRaises(ValueError):
                fn()
        after = svc.get_session(s["id"])
        self.assertEqual((after["status"], after["finished_at"], after["notes"]), ("cancelled", None, ""))
        self.assertEqual([(e["id"], e["target_weight"]) for e in after["exercises"]], [(ex_id, 60), (ex2_id, 80)])
        self.assertTrue(svc.is_cancelled("2026-10-30"))
        # 恢复那一天也不会让旧的这次训练重新可改：要重新开始训练
        svc.restore_day("2026-10-30")
        with self.assertRaises(ValueError):
            svc.finish_session(s["id"])
        self.assertEqual(svc.get_session(s["id"])["status"], "cancelled")

    def test_replan_keeps_every_logged_duplicate(self):
        # 同一个动作做了两次（两条同名的动作）、都记过组：重排时两条都保留，组一个不丢
        s = svc.create_session("上肢", BENCH + BENCH + [SQUAT])
        first, second, squat = (e["id"] for e in s["exercises"])
        svc.log_set(first, 60, 8)
        svc.log_set(second, 50, 10)
        out = svc.replan_session(s["id"], "上肢", [dict(BENCH[0], weight=62.5)], day_index=4,
                                 program_id=self.program["id"])
        self.assertEqual([(e["id"], e["target_weight"], [st["reps"] for st in e["sets"]]) for e in out["exercises"]],
                         [(second, 60, [10]), (first, 62.5, [8])])
        self.assertIsNone(svc.get_exercise(squat))

    def test_cancel_and_record_race_is_consistent(self):
        for _ in range(8):
            svc.restore_day("2026-10-30")
            s = svc.create_session("上肢", BENCH)
            ex_id = s["exercises"][0]["id"]
            errors = {}
            barrier = threading.Barrier(2)

            def run(name, fn):
                barrier.wait()
                try:
                    fn()
                except ValueError as e:
                    errors[name] = e

            threads = [threading.Thread(target=contextvars.copy_context().run, args=(run, n, f)) for n, f in (
                ("cancel", lambda: svc.cancel_day("2026-10-30")),
                ("log", lambda: svc.log_set(ex_id, 60, 8)),
            )]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            status, n = svc.get_session(s["id"])["status"], svc.count_sets(ex_id)
            if status == "cancelled":
                self.assertEqual((n, set(errors)), (0, {"log"}))
                self.assertTrue(svc.is_cancelled("2026-10-30"))
            else:
                self.assertEqual((status, n, set(errors)), ("active", 1, {"cancel"}))
                self.assertFalse(svc.is_cancelled("2026-10-30"))
                svc.finish_session(s["id"])

    def test_reset_clears_cancellations_per_user(self):
        svc.cancel_day("2026-10-30", "出差")
        other = db._current.get()
        mine = fresh_db()
        svc.cancel_day("2026-10-31", "出差")
        svc.reset("sessions")
        self.assertEqual(svc.overrides_between("2000-01-01", "2100-01-01"), [])
        svc.cancel_day("2026-11-01")
        svc.reset("all")
        self.assertEqual(svc.overrides_between("2000-01-01", "2100-01-01"), [])
        db.use(other)  # 另一个用户的数据不受影响
        self.assertTrue(svc.is_cancelled("2026-10-30"))
        self.assertEqual(svc.day_override("2026-10-30")["reason"], "出差")
        db.use(mine)


class InterleavingTest(unittest.TestCase):
    """固定的并发顺序：这里的服务函数开始拿写锁之前，另一个请求（另一个数据库连接）刚好提交了修改。
    服务函数必须在拿到写锁之后才读状态、做检查，不能用拿锁之前读到的旧状态"""

    def setUp(self):
        fresh_db()
        self._clock = clock.using(SYD, at(2026, 10, 29, 23, 0))  # 悉尼 10-30 10:00
        self._clock.__enter__()
        self.program = make_program()

    def tearDown(self):
        self._clock.__exit__(None, None, None)

    @staticmethod
    def commit_before_lock(other_request):
        real = svc._write_lock
        pending = [other_request]

        def lock(conn):
            if pending and not conn.in_transaction:
                pending.pop()()  # 另一个连接写入并提交（它自己拿锁时 pending 已经空了）
            real(conn)
        return mock.patch.object(svc, "_write_lock", lock)

    def test_set_logged_just_before_replan_lock_is_kept(self):
        s = svc.create_session("上肢", BENCH)
        ex_id = s["exercises"][0]["id"]
        with self.commit_before_lock(lambda: svc.log_set(ex_id, 60, 8)):
            out = svc.replan_session(s["id"], "下肢", [SQUAT], day_index=4, program_id=self.program["id"])
        self.assertEqual([(e["id"], len(e["sets"])) for e in out["exercises"]][0], (ex_id, 1))
        self.assertEqual([e["name"] for e in out["exercises"]], ["杠铃卧推", "深蹲"])
        self.assertEqual(svc.count_sets(ex_id), 1)
        # 已经记录过：保留原来的日期、day_index、program_id
        self.assertEqual((out["date"], out["day_index"], out["program_id"]), ("2026-10-30", None, None))

    def test_prior_day_session_logged_just_before_lock_keeps_identity(self):
        with clock.using(SYD, at(2026, 10, 28, 23, 0)):  # 10-29 开始，还没记录
            old = svc.create_session("旧的", BENCH, day_index=3)
        ex_id = old["exercises"][0]["id"]
        svc.cancel_day("2026-10-30")
        with self.commit_before_lock(lambda: svc.log_set(ex_id, 60, 8)):
            with self.assertRaises(ValueError):
                ai._run_tool("set_today_session", {"title": "上肢", "day_index": 4, "exercises": [SQUAT]})
        s = svc.get_session(old["id"])
        self.assertEqual((s["date"], s["day_index"], s["status"], s["title"]), ("2026-10-29", 3, "active", "旧的"))
        self.assertEqual([(e["id"], len(e["sets"])) for e in s["exercises"]], [(ex_id, 1)])
        self.assertTrue(svc.is_cancelled("2026-10-30"))  # 没改成，今天的取消标记不动

    def test_cancel_committed_just_before_finish_wins(self):
        s = svc.create_session("上肢", BENCH)
        with self.commit_before_lock(lambda: svc.cancel_day("2026-10-30")):
            with self.assertRaises(ValueError):
                svc.finish_session(s["id"])
        after = svc.get_session(s["id"])
        self.assertEqual((after["status"], after["finished_at"]), ("cancelled", None))
        self.assertTrue(svc.is_cancelled("2026-10-30"))

    def test_cancel_committed_just_before_edit_wins(self):
        s = svc.create_session("上肢", BENCH)
        ex_id = s["exercises"][0]["id"]
        with self.commit_before_lock(lambda: svc.cancel_day("2026-10-30")):
            with self.assertRaises(ValueError):
                svc.update_exercise(ex_id, {"weight": 70})
        self.assertEqual(svc.get_exercise(ex_id)["target_weight"], 60)
        self.assertEqual(svc.get_session(s["id"])["status"], "cancelled")

    def test_finish_committed_just_before_cancel_is_kept(self):
        # 反过来：先完成了，再取消那一天，完成的训练和它的组都不受影响
        s = svc.create_session("上肢", BENCH)
        ex_id = s["exercises"][0]["id"]
        svc.log_set(ex_id, 60, 8)
        with self.commit_before_lock(lambda: svc.finish_session(s["id"])):
            svc.cancel_day("2026-10-30")
        after = svc.get_session(s["id"])
        self.assertEqual((after["status"], len(after["exercises"][0]["sets"])), ("done", 1))


class BusinessDateTest(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_month_activity_uses_session_dates_and_respects_leap_day(self):
        with clock.using(SYD, at(2024, 2, 28, 14)):
            first = svc.create_session("背部", BENCH)
            svc.finish_session(first["id"])
            svc.create_session("加练", BENCH)
        svc.cancel_day("2024-01-31")
        svc.cancel_day("2024-02-01", "临时调整")
        svc.cancel_day("2024-03-01")
        self.assertEqual(svc.month_activity("2024-02"), {
            "2024-02-01": {"cancelled": True, "sessions": []},
            "2024-02-29": {"cancelled": False, "sessions": [
                {"title": "背部", "status": "done"}, {"title": "加练", "status": "active"}]},
        })
        svc.cancel_day("2024-02-29")
        self.assertEqual(svc.month_activity("2024-02")["2024-02-29"], {
            "cancelled": True, "sessions": [{"title": "背部", "status": "done"}]})
        svc.restore_day("2024-02-01")
        self.assertNotIn("2024-02-01", svc.month_activity("2024-02"))

    def finished_at(self, instant):
        with clock.using(SYD, instant):
            s = svc.create_session("上肢", BENCH)
            svc.log_set(s["exercises"][0]["id"], 60, 8)
            svc.finish_session(s["id"])
        return s["id"]

    def test_recent_finish_window_counts_real_hours_across_dst_start(self):
        # 悉尼 2026-10-04 02:00 夏令时开始。UTC 10-03 09:30 完成（悉尼 19:30 +10）
        sid = self.finished_at(at(2026, 10, 3, 9, 30))
        with clock.using(SYD, at(2026, 10, 4, 1, 0)):  # 悉尼 12:00 +11：墙上差 16.5 小时，实际 15.5 小时
            self.assertEqual(svc.get_current_session()["id"], sid)
        with clock.using(SYD, at(2026, 10, 4, 1, 29)):  # 实际 15 小时 59 分
            self.assertEqual(svc.get_current_session()["id"], sid)
        with clock.using(SYD, at(2026, 10, 4, 1, 31)):  # 实际 16 小时 1 分
            self.assertIsNone(svc.get_current_session())

    def test_recent_finish_window_counts_real_hours_across_dst_end(self):
        # 悉尼 2026-04-05 03:00 夏令时结束。UTC 04-04 09:00 完成（悉尼 20:00 +11）
        sid = self.finished_at(at(2026, 4, 4, 9, 0))
        with clock.using(SYD, at(2026, 4, 5, 0, 59)):  # 实际 15 小时 59 分
            self.assertEqual(svc.get_current_session()["id"], sid)
        with clock.using(SYD, at(2026, 4, 5, 1, 30)):  # 悉尼 11:30 +10：墙上差 15.5 小时，实际 16.5 小时
            self.assertIsNone(svc.get_current_session())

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
            self.assertEqual(svc.get_session(s["id"])["finished_at"], "2026-10-31T01:00:00+11:00")
        with clock.using(SYD, at(2026, 10, 31, 4, 0)):  # 15:00，完成 14 小时
            self.assertEqual(svc.get_current_session()["id"], s["id"])
        with clock.using(SYD, at(2026, 10, 31, 8, 0)):  # 19:00，超过 16 小时
            self.assertIsNone(svc.get_current_session())
        with clock.using(SYD, at(2026, 10, 31, 8, 0)):
            self.assertEqual(stats.summarize("week", 0, stats.sessions_in("week", 0))["totals"]["sessions"], 1)

    @staticmethod
    def legacy(instant: datetime) -> str:
        """升级前的写法：服务器本地时间、不带偏移"""
        return instant.astimezone().strftime("%Y-%m-%d %H:%M:%S")

    def test_mixed_legacy_and_new_set_times(self):
        with clock.using(SYD, at(2026, 10, 30, 1, 0)):
            s = svc.create_session("上肢", BENCH)
            ex_id = s["exercises"][0]["id"]
        with db.connect() as conn:  # 旧版写的一组：UTC 01:00 时刻，按服务器本地时间存
            conn.execute("INSERT INTO set_log (exercise_id, weight, reps, created_at) VALUES (?, 60, 8, ?)",
                         (ex_id, self.legacy(at(2026, 10, 30, 1, 0))))
        with clock.using(SYD, at(2026, 10, 30, 1, 5)):  # 5 分钟后新版按悉尼时间记一组
            svc.log_set(ex_id, 60, 8)
            self.assertEqual(svc.get_session(s["id"])["minutes"], 8)  # 5 分钟跨度 + 3

    def test_sets_across_zone_change(self):
        with clock.using(SYD, at(2026, 10, 30, 1, 0)):
            s = svc.create_session("上肢", BENCH)
            ex_id = s["exercises"][0]["id"]
            svc.log_set(ex_id, 60, 8)
        with clock.using("Asia/Tokyo", at(2026, 10, 30, 1, 10)):  # 中途换了时区，10 分钟后
            svc.log_set(ex_id, 60, 8)
            svc.log_set(ex_id, 60, 8)
            self.assertEqual(svc.get_session(s["id"])["minutes"], 13)
        with clock.using("America/Los_Angeles", at(2026, 10, 30, 7, 0)):  # 完成后补记的一组不拉长时长
            svc.finish_session(s["id"])
        with clock.using(SYD, at(2026, 10, 30, 8, 0)):
            svc.log_set(ex_id, 60, 8)
            self.assertEqual(svc.get_session(s["id"])["minutes"], 13)

    def test_recent_finish_across_zones_and_legacy_rows(self):
        with clock.using(SYD, at(2026, 10, 30, 1, 0)):
            s = svc.create_session("上肢", BENCH)
            svc.log_set(s["exercises"][0]["id"], 60, 8)
            svc.finish_session(s["id"])
        # 6 小时后在洛杉矶时区查看：还在 16 小时内
        with clock.using("America/Los_Angeles", at(2026, 10, 30, 7, 0)):
            self.assertEqual(svc.get_current_session()["id"], s["id"])
        with clock.using("Pacific/Kiritimati", at(2026, 10, 30, 18, 0)):  # 17 小时后
            self.assertIsNone(svc.get_current_session())
        # 旧版写的 finished_at（服务器本地时间）按绝对时间比较
        with db.connect() as conn:
            conn.execute("UPDATE session SET finished_at = ? WHERE id = ?", (self.legacy(at(2026, 10, 30, 1, 0)), s["id"]))
        with clock.using(SYD, at(2026, 10, 30, 7, 0)):
            self.assertEqual(svc.get_current_session()["id"], s["id"])
        with clock.using(SYD, at(2026, 10, 30, 18, 0)):
            self.assertIsNone(svc.get_current_session())

    def test_parse_instant(self):
        self.assertEqual(clock.parse_instant("2026-10-30T12:00:00+11:00"), at(2026, 10, 30, 1, 0))
        self.assertEqual(clock.parse_instant(self.legacy(at(2026, 10, 30, 1, 0))), at(2026, 10, 30, 1, 0))
        self.assertIsNone(clock.parse_instant("garbage"))
        self.assertIsNone(clock.parse_instant(None))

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
            self.assertEqual([m["content"] for m in svc.chat_history("coach")], ["早", out["reply"]])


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

    def test_program_month_is_optional_authenticated_and_scoped(self):
        path = "/program?month=2026-12"
        self.assertEqual(self.client.get("/api" + path).status_code, 401)
        users = self.main.users
        self.addCleanup(db.use, db.current_path())
        with mock.patch.object(users, "USERS_DIR", TMP / "calendar-users"):
            for user in ("alice", "bob"):
                self.assertIsNone(self.get(path, user).json()["program"])
                db.use(users.db_path(user))
                make_program()
            svc.cancel_day("2026-12-31", "不向月历发送原因")
            svc.cancel_day("2027-01-01")
            week = self.get("/program", "bob").json()
            self.assertNotIn("month_activity", week)
            month = self.get(path, "bob").json()
            self.assertEqual(month.pop("month_activity"), {
                "2026-12-31": {"sessions": [], "cancelled": True}})
            self.assertEqual(month, week)
            self.assertEqual(self.get(path, "alice").json()["month_activity"], {})
            for bad in ("2026-13", "2026-1", "2026-12-01", "x", ""):
                self.assertEqual(self.get("/program?month=" + bad, "bob").status_code, 400)


if __name__ == "__main__":
    unittest.main()
