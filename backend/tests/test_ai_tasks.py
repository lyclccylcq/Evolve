"""Concurrency regressions on disposable accounts and stubbed models."""
import copy
from concurrent.futures import ThreadPoolExecutor
import threading
import time
import unittest
import uuid
from unittest.mock import patch

from .support import WEEK, ai, db, fresh_db, make_program, plan, svc
from app import ai_dispatcher, ai_tasks, clock, main, plan_history, training, users
from fastapi.testclient import TestClient


def wait_until(check):
    for _ in range(300):
        if check():
            return
        time.sleep(.01)
    raise AssertionError("task not finished")


def action(day):
    return {"tool": "set_day_plan", "args": {"date": day, "day": copy.deepcopy(WEEK[0])}, "summary": "调整"}


class Tasks(unittest.TestCase):
    def setUp(self):
        self.path = fresh_db()
        make_program()
        self.key = uuid.uuid4().hex
        self.stop, self.seen = threading.Event(), threading.Event()
        pool = ai_dispatcher.Dispatcher(2)
        mock = patch.object(ai_dispatcher, "dispatcher", pool)
        mock.start()
        self.addCleanup(mock.stop)
        self.addCleanup(pool.pool.shutdown)
        self.addCleanup(self.stop.set)
        self.mock = patch.object(ai, "_complete", self.model)
        self.mock.start()
        self.addCleanup(self.mock.stop)
        self.invocations = 0

    def model(self, *args, **kwargs):
        self.invocations += 1
        self.seen.set()
        self.stop.wait(4)
        return plan("clarify", question="需要进一步确认")

    def enqueue(self, i=0):
        return ai_tasks.submit("coach", "test", self.key + str(i))

    def status(self, i=0):
        return ai_tasks.lookup(self.key + str(i))["state"]

    def start(self):
        self.enqueue()
        self.assertTrue(self.seen.wait(2))

    def test_replay_control_and_normal_operations(self):
        self.start()
        self.assertEqual(self.enqueue()["state"], "running")
        self.assertEqual(self.enqueue(1)["state"], "queued")
        with self.assertRaises(db.Conflict):
            ai_tasks.submit("coach", "different", self.key+"0")
        for i in range(2, 6):
            self.enqueue(i)
        with self.assertRaises(ai_dispatcher.Full):
            self.enqueue(6)
        self.assertEqual(ai_tasks.listing()[-1]["position"], 5)
        task = training.start()
        ex = task["exercises"][0]["id"]
        svc.log_set(ex, 1., 1, request_id=self.key)
        svc.add_meal({"meal":"test","description":"test","calories":1})
        self.assertEqual(self.status(), "running")
        self.assertEqual(ai_tasks.control(self.key+"1", "cancel")["state"], "cancelled")
        self.assertEqual(self.status(2), "paused")
        self.stop.set()
        wait_until(lambda: self.status() == "done")
        ai_tasks.control(self.key+"2", "resume")
        wait_until(lambda: self.status(2) == "done")
        self.assertEqual(self.enqueue()["state"], "done")
        self.assertEqual(self.invocations, 2)
        self.assertIn("model", ai_tasks.lookup(self.key+"0")["timing"])

    def test_uncached_muscles_wait_for_receipt_and_coexist_with_pending_review(self):
        name = "SyntheticUnclassified"
        session = svc.create_session("test", [{"name": name, "kind": "strength"}])
        svc.log_set(session["exercises"][0]["id"], 1., 1)
        pool = ai_dispatcher.dispatcher
        gate = threading.Event()
        seen = []

        def classify(names):
            seen.append((names, db.current_path(), db.active_job.get(), self.status()))
            return {name: ("胸", [])}

        with patch.object(ai, "classify_muscles", side_effect=classify):
            try:
                pool.submit(gate.wait, 4)
                review = pool.submit(db.current_path, background=True)
                self.enqueue()
                gate.set()
                self.assertTrue(self.seen.wait(2))
                self.assertFalse(review.done())
                self.assertEqual(seen, [])
                self.stop.set()
                self.assertEqual(review.result(3), self.path)
                wait_until(lambda: len(seen) == 1)
                pool.submit(lambda: None).result(3)
            finally:
                gate.set()
                self.stop.set()
        self.assertEqual(seen, [([name], self.path, None, "done")])
        with db.connect() as conn:
            row = conn.execute("SELECT primary_muscle FROM exercise_muscle WHERE exercise=?", (name,)).fetchone()
            self.assertEqual(row[0], "胸")

    def test_failed_predecessor_replay_and_reconfirmation(self):
        def fail(*args, **kw):
            self.seen.set()
            self.stop.wait(4)
            raise ai.QuotaExceeded()
        with patch.object(ai, "_complete", fail):
            self.start()
            self.enqueue(1)
            self.stop.set()
            wait_until(lambda: self.status() == "failed")
        self.assertEqual(self.status(1), "paused")
        retry_key = "retry-" + self.key
        ai_tasks.retry(self.key+"0", retry_key)
        wait_until(lambda: ai_tasks.lookup(retry_key)["state"] == "done")
        self.assertEqual(ai_tasks.retry(self.key+"0", retry_key)["request_id"], retry_key)
        self.assertEqual(self.invocations, 1)
        ai_tasks.control(self.key+"1", "resume")
        wait_until(lambda: self.status(1)=="done")
        self.assertEqual(self.invocations, 2)

    def test_ordinary_http_writes_when_all_ai_slots_are_occupied(self):
        other = fresh_db()
        ordinary = fresh_db()
        make_program()
        ex = training.start()["exercises"][0]["id"]
        with TestClient(main.app) as client:
            seen = [threading.Event(), threading.Event()]
            def hold(i):
                seen[i].set()
                self.stop.wait(4)
            for i, path in enumerate([self.path, other]):
                db.use(path)
                ai_dispatcher.dispatcher.submit(hold, i)
            self.assertTrue(all(event.wait(2) for event in seen))
            headers = {"Authorization": "Bearer normal"}
            with patch.object(users, "resolve", return_value=ordinary):
                for _ in range(2):
                    resp = client.post(f"/api/exercises/{ex}/sets", headers=headers,
                                       json={"weight":1, "reps":1, "request_id":self.key})
                    self.assertEqual(resp.status_code, 200)
                    meal = client.post("/api/meals", headers=headers,
                                       json={"meal":"test","description":"fixture","request_id":self.key})
                    self.assertEqual(meal.status_code, 200)
                db.use(ordinary)
                self.assertEqual(svc.count_sets(ex), 1)
                self.assertEqual(len(ai_dispatcher.dispatcher.running), 2)
                self.stop.set()

    def test_fifo_reads_previous_commit_and_keeps_manual_undo(self):
        from app import coach_review
        day = "2099-01-02"
        old = len(plan_history.history())
        observations = []
        def inspect(*args, **kw):
            observations.append(svc.get_day_plan(day)["custom"])
            if len(observations)==1:
                self.seen.set()
                self.stop.wait(3)
                return plan("mutate", [action(day)])
            return plan("clarify", question="请确认")
        with patch.object(ai, "_complete", inspect):
            self.start()
            self.enqueue(1)
            self.stop.set()
            wait_until(lambda: self.status(1) == "done")
        self.assertEqual(observations,[False, True])
        self.assertEqual(len(plan_history.history()),old+1)
        self.seen.clear()
        self.stop.clear()
        self.enqueue(2)
        self.assertTrue(self.seen.wait(3))
        self.enqueue(3)
        coach_review.undo_plan(plan_history.history()[0]["revision"])
        self.stop.set()
        wait_until(lambda: self.status(2) == "done")
        self.assertEqual(self.status(3),"paused")
        self.assertFalse(svc.get_day_plan(day)["custom"])

    def test_failure_does_not_block_new_unrelated_submissions(self):
        with patch.object(ai,"_decide", side_effect=ai.QuotaExceeded()):
            self.enqueue()
            wait_until(lambda: self.status()=="failed")
            self.assertEqual(ai_tasks.lookup(self.key+"0")["code"],"evolve_daily_limit")
        self.enqueue(1)
        self.assertTrue(self.seen.wait(2))
        self.enqueue(2)
        self.stop.set()
        wait_until(lambda: self.status(2)=="done")
        self.assertEqual(len(svc.chat_history("coach")), 4)

    def test_clear_during_generation_prevents_history_and_action(self):
        def fake(*a, **kw):
            self.seen.set()
            self.stop.wait(3)
            return plan("mutate", [action("2099-01-01")])
        with patch.object(ai, "_complete", fake):
            self.start()
            self.enqueue(1)
            ai_tasks.clear("coach")
            self.stop.set()
            ai_dispatcher.dispatcher.submit(lambda: None).result(3)
        self.assertEqual(ai_tasks.listing(), [])
        self.assertFalse(svc.get_day_plan("2099-01-01")["custom"])
        self.assertEqual(svc.chat_history("coach"), [])

    def test_crash_recovery_skips_uncertain_writes_and_never_persists_images(self):
        data = "private-photo-placeholder"
        with patch.object(ai_tasks, "_schedule"):
            self.enqueue()
            self.enqueue(1)
            ai_tasks.submit("coach", "question", self.key+"2", data)
        with db.connect() as conn:
            conn.execute("UPDATE ai_task SET state='running' WHERE seq=1")
            self.assertNotIn(data, str([tuple(row) for row in conn.execute("SELECT * FROM ai_task")]))
        ai_tasks.recover()
        self.assertEqual([self.status(i) for i in range(3)], ["interrupted", "paused", "interrupted"])
        self.assertEqual(self.invocations, 0)
        ai_tasks.control(self.key+"1", "cancel")
        with patch.object(ai_tasks, "_schedule"):
            self.enqueue(3)
        self.stop.set()
        ai_tasks.recover()
        wait_until(lambda: self.status(3) == "done")
        self.assertEqual(self.invocations, 1)

    def test_api_reconnect_account_isolation(self):
        other = fresh_db()
        client = TestClient(main.app)
        self.addCleanup(client.close)
        with patch.object(users, "resolve", side_effect=lambda key: {"test-a":self.path, "test-b":other}.get(key)):
            a = {"authorization":"Bearer test-a", "request-id":self.key}
            b = {"authorization":"Bearer test-b"}
            uri = "/api/ai/tasks/" + self.key
            response = client.post("/api/chat/coach/tasks", headers=a, json={"message":"test"})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(self.seen.wait(2))
            self.assertEqual(client.get(uri, headers=b).status_code, 404)
            self.assertEqual(client.post(uri+"/cancel", headers=b).status_code, 404)
            self.assertEqual(client.get("/api/ai/tasks", headers=b).json(), [])
            self.assertEqual(client.get(uri, headers=a).json()["stage"], "model")
            self.stop.set()
            wait_until(lambda: client.get(uri, headers=a).json()["state"]=="done")
            self.assertEqual(client.post("/api/chat/coach/tasks", headers=a, json={"message":"test"}).json()["state"], "done")
            self.assertEqual(self.invocations, 1)

    def test_double_start_after_finished_session_and_distinct_set_ids(self):
        with clock.using("Asia/Shanghai", clock.parse_instant("2026-10-26T08:00:00+08:00")):
            svc.finish_session(training.start()["id"])
            rev = svc.get_day_plan(svc.today())["revision"]
            gate = threading.Barrier(2, timeout=4)
            original = svc.create_session
            def create(*a, **kw):
                gate.wait()
                return original(*a, **kw)
            def begin(_):
                db.use(self.path)
                with clock.using("Asia/Shanghai", clock.parse_instant("2026-10-26T08:00:00+08:00")):
                    return training.start(rev)["id"]
            with ThreadPoolExecutor(2) as pool, patch.object(svc,"create_session",create):
                ids = list(pool.map(begin, range(2)))
            self.assertEqual(ids[0], ids[1])
            ex = svc.get_session(ids[0])["exercises"][0]["id"]
            def log(key):
                db.use(self.path)
                svc.log_set(ex,1.,1,request_id=key)
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(log,[self.key,self.key]))
            self.assertEqual(svc.count_sets(ex),1)
            with self.assertRaises(db.Conflict):
                svc.log_set(ex,1.,2,request_id=self.key)
            log(self.key+"2")
            self.assertEqual(svc.count_sets(ex),2)

    def test_concurrent_weekly_and_batch_conflicts(self):
        for tool in ("update_program_day","set_program","batch"):
            with self.subTest(tool=tool):
                day = {**copy.deepcopy(WEEK[0]),"name":"AI"}
                state = svc.get_active_program()
                def model(*a,**kwargs):
                    manual = {**day, "name":"manual-"+tool}
                    if tool=="batch":
                        svc.save_day_plan("2099-01-02", manual)
                        return plan("mutate",[action("2099-01-01"),action("2099-01-02")])
                    svc.update_program_day(0,manual,svc.program_slot(state,0)["revision"])
                    args = ({"day_index":0,"day":day} if tool=="update_program_day" else
                            {"name":"whole","description":"","days":[day,*copy.deepcopy(WEEK[1:])]})
                    return plan("mutate",[{"tool":tool,"args":args,"long_term":True,"summary":"调整"}])
                before = len(plan_history.history())
                with patch.object(ai,"_complete",model):
                    out=ai.chat("coach","以后每周调整" if tool!="batch" else "调整这两天")
                self.assertFalse(out["changed"])
                self.assertEqual(len(plan_history.history()),before+1)
                if tool=="batch":
                    self.assertFalse(svc.get_day_plan("2099-01-01")["custom"])
                else:
                    self.assertEqual(svc.get_active_program()["days"][0]["name"],"manual-"+tool)
