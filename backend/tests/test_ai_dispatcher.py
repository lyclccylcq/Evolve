"""Deterministic isolation, capacity and fairness checks without model traffic."""
from threading import Event
from unittest import TestCase

from .support import db, fresh_db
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
