"""进度只跟随当前连接。验证流式到达、原有 JSON 和断流边界。"""
import asyncio
import json
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from .support import Script, ai, ai_config, db, fresh_db, make_program, plan, say, svc
from .test_chat_photo import image_data
from app import coach_api, main, users


def frames(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


class ProgressTest(unittest.TestCase):
    def setUp(self):
        path = fresh_db()
        make_program()
        resolve = patch.object(users, "resolve", side_effect=lambda token: path if token == "fixture" else None)
        resolve.start()
        self.addCleanup(resolve.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.headers = {"Accept": "text/event-stream", "Authorization": "Bearer fixture"}

    def test_phase_is_sent_while_work_is_still_blocked(self):
        # TestClient 会缓冲正文。直接观测 ASGI 发包，在收到修正事件后才放行后台工作。
        released = threading.Event()
        observed = []

        def chat(*, progress):
            progress("repair", 2, 2)
            if not released.wait(3):
                raise TimeoutError()
            return {"reply": "done"}

        async def send(message):
            if message.get("body"):
                event = json.loads(message["body"].decode().removeprefix("data: "))
                observed.append(event)
                if event.get("stage") == "repair":
                    released.set()

        async def receive():
            await asyncio.Future()

        async def run():
            scope = {"type": "http", "asgi": {"spec_version": "2.4"}}
            await asyncio.wait_for(coach_api._stream_chat(chat)(scope, receive, send), timeout=5)

        asyncio.run(run())
        self.assertEqual(observed, [
            {"type": "progress", "stage": "repair", "attempt": 2, "limit": 2},
            {"type": "result", "reply": {"reply": "done"}},
        ])

    def test_disconnect_during_execution_does_not_restart_or_interrupt_the_write(self):
        resume = threading.Event()
        done = threading.Event()
        calls = []

        def chat(*, progress):
            calls.append("execute")
            progress("execute")
            if not resume.wait(3):
                raise TimeoutError()
            progress("history")
            calls.append("history")
            done.set()
            return {"reply": "done"}

        async def run():
            stream = coach_api._stream_chat(chat).body_iterator
            try:
                self.assertIn('"execute"', await asyncio.wait_for(anext(stream), timeout=3))
                await stream.aclose()
            finally:
                resume.set()
            self.assertTrue(await asyncio.to_thread(done.wait, 3))

        asyncio.run(run())
        self.assertEqual(calls, ["execute", "history"])

    def test_two_inflight_requests_observe_only_their_own_model_and_history(self):
        # 同时运行两个真实的聊天流程，模型替身在收到各自首个模型事件前不返回。
        paths = [db.current_path(), fresh_db()]
        make_program()
        seen = [threading.Event(), threading.Event()]
        rendezvous = threading.Barrier(2, timeout=4)

        def model(messages, **kwargs):
            i = paths.index(db.current_path())
            if kwargs["tool_choice"] == "auto":
                return say("合成答复")
            rendezvous.wait()
            if not seen[i].wait(timeout=3):
                raise TimeoutError()
            if i == 0:
                return plan("read_only")
            raise ai.QuotaExceeded("internal")

        async def converse(i):
            db.use(paths[i])
            events = []
            async for chunk in coach_api._stream_chat(ai.chat, "coach", f"合成问题{i}").body_iterator:
                event = json.loads(chunk.removeprefix("data: "))
                events.append(event)
                if event.get("stage") == "model":
                    seen[i].set()
            return events, svc.chat_history("coach")

        async def run():
            return await asyncio.gather(converse(0), converse(1))

        with patch.object(ai, "_complete", model):
            (success, history), (failure, other) = asyncio.run(run())
        self.assertEqual([e.get("stage", e["type"]) for e in success],
                         ["prepare", "model", "answer", "history", "result"])
        self.assertEqual([e.get("stage", e["type"]) for e in failure], ["prepare", "model", "error"])
        self.assertEqual(failure[-1]["code"], "evolve_daily_limit")
        self.assertEqual([m["content"] for m in history], ["合成问题0", "合成答复"])
        self.assertEqual(other, [])

    def test_photo_queue_returns_account_receipt_and_keeps_image_out_of_storage(self):
        from app import ai_dispatcher
        image = image_data()
        key = "photo-task-12345678"
        headers = {**self.headers, "Request-Id":key}
        with patch.object(ai, "_complete", return_value=say("收到")) as model:
            for _ in range(2):
                r = self.client.post("/api/chat/coach/tasks/photo", headers=headers,
                                     json={"image_base64":image,"message":"图片"})
                self.assertEqual(r.status_code, 200)
                self.assertNotIn(image, r.text)
            ai_dispatcher.dispatcher.submit(lambda: None).result(4)
            model.assert_called_once()
        r = self.client.get("/api/ai/tasks/"+key, headers=self.headers)
        self.assertEqual(r.json()["state"], "done")
        self.assertNotIn(image, r.text)
        with db.connect() as conn:
            self.assertNotIn(image, str(tuple(conn.execute("SELECT * FROM ai_task").fetchone())))

    def test_legacy_response_matches_stream_without_extra_model_calls_or_chat_rows(self):
        payload = {"message": "synthetic-private-marker"}
        script = Script(plan("read_only"), say("合成答复"), plan("read_only"), say("合成答复"))
        with patch.object(ai, "_complete", script):
            r = self.client.post("/api/chat/coach", headers=self.headers, json=payload)
            self.assertEqual(len(script.calls), 2)
            self.assertEqual(len(svc.chat_history("coach")), 2)
            legacy = self.client.post("/api/chat/coach", headers={"Authorization": "Bearer fixture"}, json=payload)
        self.assertEqual(len(script.calls), 4)
        self.assertTrue(r.headers["content-type"].startswith("text/event-stream"))
        self.assertIn("no-store", r.headers["cache-control"])
        self.assertTrue(legacy.headers["content-type"].startswith("application/json"))
        events = frames(r)
        self.assertEqual([f["stage"] for f in events[:-1]], ["prepare", "model", "answer", "history"])
        self.assertTrue(all(set(f) == {"type", "stage"} for f in events[:-1]))
        self.assertEqual(events[-1], {"type": "result", "reply": legacy.json()})
        self.assertNotIn("synthetic-private-marker", r.text)

    def test_photo_is_validated_before_stream_and_history_is_thread_scoped(self):
        thread = "session-" + str(svc.create_session("训练", [])["id"])
        path = "/api/chat/" + thread + "/photo"
        with patch.object(ai, "_complete", return_value=say("收到")) as model:
            self.assertEqual(self.client.post(path, headers=self.headers, json={}).status_code, 400)
            self.assertEqual(self.client.post(path, headers={"Accept": "text/event-stream"}, json={}).status_code, 401)
            model.assert_not_called()
            image = image_data()
            r = self.client.post(path, headers=self.headers, json={"image_base64": image})
        model.assert_called_once()
        events = frames(r)
        self.assertEqual([f["stage"] for f in events[:-1]], ["prepare", "photo", "history"])
        self.assertEqual(events[-1]["reply"]["reply"], "收到")
        self.assertNotIn(image, r.text)
        self.assertEqual(len(svc.chat_history(thread)), 2)
        self.assertFalse(svc.chat_history("coach"))

    def test_persisted_failure_does_not_copy_provider_text(self):
        from app import ai_dispatcher
        key = "failed-task-12345678"
        error = ai_config.AIConfigError("secret-provider-message", "ai_connection_failed", 502, diagnosis="ai_timeout")
        with patch.object(ai, "_complete", side_effect=error):
            self.client.post("/api/chat/coach/tasks", headers={**self.headers, "Request-Id":key},
                             json={"message":"test"})
            ai_dispatcher.dispatcher.submit(lambda: None).result(3)
        result = self.client.get("/api/ai/tasks/"+key, headers=self.headers)
        self.assertNotIn("secret-provider-message", result.text)
        self.assertEqual(result.json()["code"], "ai_timeout")

    def test_failure_has_one_terminal_code_and_no_provider_text(self):
        for error, code, status in [
            (ai.QuotaExceeded("secret"), "evolve_daily_limit", 429),
            (ai_config.AIConfigError("secret", "ai_connection_failed", 502, diagnosis="ai_timeout"),
             "ai_connection_failed", 502),
            (RuntimeError("secret"), "coach_server_error", 502),
        ]:
            with self.subTest(code=code), patch.object(ai, "_complete", side_effect=error) as model:
                r = self.client.post("/api/chat/coach", headers=self.headers, json={"message": "secret"})
                model.assert_called_once()
                events = frames(r)
                self.assertEqual([f["type"] for f in events], ["progress", "progress", "error"])
                self.assertEqual((events[-1]["code"], events[-1]["status"]), (code, status))
                if code == "ai_connection_failed":
                    self.assertEqual(events[-1]["diagnosis"], "ai_timeout")
                self.assertNotIn("secret", r.text)
                self.assertFalse(svc.chat_history("coach"))
