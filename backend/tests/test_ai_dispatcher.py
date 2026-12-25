"""Deterministic isolation, capacity and fairness checks without model traffic."""
import asyncio
from threading import Event, Lock
from unittest import TestCase, mock

from .support import db, fresh_db
from app import ai_config, ai_dispatcher
from app.ai_dispatcher import Dispatcher, Full


class DispatcherTests(TestCase):
    def setUp(self):
        self.a, self.b, self.c = fresh_db(), fresh_db(), fresh_db()
        self.queue = Dispatcher(2)
        self.release = Event()
        self.addCleanup(self.queue.pool.shutdown)
        self.addCleanup(self.release.set)

    def test_parallel_accounts_serial_jobs_context_and_limit(self):
        a, b, c = Event(), Event(), Event()
        def hold(event):
            event.set()
            self.release.wait(4)
            return db.current_path()
        db.use(self.a)
        first = self.queue.submit(hold, a)
        self.assertTrue(a.wait(2))
        later = [self.queue.submit(db.current_path) for _ in range(5)]
        with self.assertRaises(Full):
            self.queue.submit(db.current_path)
        db.use(self.b)
        second = self.queue.submit(hold, b)
        self.assertTrue(b.wait(2))
        db.use(self.c)
        third = self.queue.submit(hold, c)
        self.assertFalse(c.wait(.04))
        self.assertFalse(any(job.done() for job in later))
        self.release.set()
        self.assertEqual([first.result(3), second.result(3), third.result(3)], [self.a, self.b, self.c])
        self.assertTrue(all(f.result(2) == self.a for f in later))

    def test_fifty_accounts_share_eight_default_slots(self):
        pool = Dispatcher()
        self.addCleanup(pool.pool.shutdown)
        self.addCleanup(self.release.set)
        occupied, lock, started = Event(), Lock(), []

        def hold():
            with lock:
                started.append(db.current_path())
                if len(started) == 8:
                    occupied.set()
            self.release.wait(5)
            return db.current_path()

        paths = [self.a + str(i) for i in range(50)]
        jobs = []
        for path in paths:
            db.use(path)
            jobs.append(pool.submit(hold))
        self.assertTrue(occupied.wait(3))
        with pool.lock:
            self.assertEqual(len(pool.running), 8)
            self.assertEqual(len(pool.ready), 42)
        self.release.set()
        self.assertEqual([job.result(3) for job in jobs], paths)

    @mock.patch("app.ai_dispatcher.MAX_PHOTOS", 2)
    def test_photo_budget_counts_running_and_waiting_releases_on_withdrawal(self):
        db.use(self.a)
        running = self.queue.submit(self.release.wait, 5, photo=True)
        self.queue.submit(db.current_path, key="queued", photo=True)
        db.use(self.b)
        with self.assertRaises(Full):
            self.queue.submit(db.current_path, photo=True)
        self.assertEqual(self.queue.submit(db.current_path).result(2), self.b)
        db.use(self.a)
        self.queue.remove(["queued"])
        db.use(self.b)
        self.assertEqual(self.queue.submit(db.current_path, photo=True).result(2), self.b)
        self.release.set()
        self.assertTrue(running.result(3))

    @mock.patch("app.ai_dispatcher.MAX_PHOTOS", 1)
    @mock.patch("app.ai_dispatcher.COMPAT_WAIT", .01)
    def test_compat_timeout_releases_photo_while_account_still_running(self):
        db.use(self.a)
        running = self.queue.submit(self.release.wait, 5)
        work = mock.Mock()
        with mock.patch.object(ai_dispatcher, "dispatcher", self.queue):
            with self.assertRaises(ai_config.AIConfigError) as error:
                asyncio.run(ai_dispatcher.call(work, photo=True))
        self.assertEqual(error.exception.code, "queue_timeout")
        self.assertNotIn(self.a, self.queue.ready)
        db.use(self.b)
        self.assertEqual(self.queue.submit(db.current_path, photo=True).result(2), self.b)
        self.release.set()
        self.assertTrue(running.result(3))
        work.assert_not_called()

    def test_yield_to_other_account_before_repeat_and_defer_background(self):
        pool = Dispatcher(1)
        self.addCleanup(pool.pool.shutdown)
        order = []
        db.use(self.a)
        pool.submit(self.release.wait, 3)
        second = pool.submit(order.append, "a2")
        db.use(self.b)
        pool.submit(order.append, "b1")
        db.use(self.c)
        bg = pool.submit(order.append, "review", background=True)
        self.release.set()
        second.result(3)
        bg.result(3)
        self.assertEqual(order, ["b1", "a2", "review"])
