"""照片入口的真实 HTTP、模型请求与持久化回归，所有照片和用户均为合成数据。"""
import asyncio
import base64
import io
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import (TMP, TOKENS, ai, clock, db, fc, fresh_db, plan, resp, say,  # noqa: E402
                     svc, table_counts, write_users_file)

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from app import ai_dispatcher, chat_photo, main, users  # noqa: E402


def image_data(size=(24, 16), format="JPEG", **kwargs):
    output = io.BytesIO()
    Image.new("RGB", size, "orange").save(output, format=format, **kwargs)
    return base64.b64encode(output.getvalue()).decode("ascii")


from app import ai_config, ai_protocol
from support import FakeResponseClient


class PhotoApiTest(unittest.TestCase):
    def setUp(self):
        fixed_now = datetime(2026, 12, 4, 4, 0, tzinfo=timezone.utc)
        self.clock = clock.using("Asia/Shanghai", fixed_now)
        self.clock.__enter__()
        self.addCleanup(self.clock.__exit__, None, None, None)
        bind = clock.bind
        self.directory = Path(tempfile.mkdtemp(prefix="photo-api-", dir=TMP))
        self.patches = [
            mock.patch.object(clock, "bind", side_effect=lambda zone, now=None: bind(zone, now or fixed_now)),
            mock.patch.object(users, "USERS_FILE", write_users_file()),
            mock.patch.object(users, "USERS_DIR", self.directory / "users"),
            mock.patch.object(users, "_cache", (-1.0, {})),
            mock.patch.object(ai, "DAILY_LIMIT", 100),
        ]
        for patch in self.patches:
            patch.start()
        self.client = TestClient(main.app)
        self.create = mock.Mock(return_value=say("照片里是一份食物，可以补充份量帮助估算营养。"))
        original_db = db.current_path()
        for user in TOKENS:
            path = Path(users.db_path(user)); path.parent.mkdir(parents=True, exist_ok=True)
            db.use(str(path)); db.init_db()
            ai_config.save(ai_config.Config("https://api.example.com/v1/", "synthetic-vision-model", "responses", "synthetic-key-" + user, True))
        db.use(original_db)
        self.model = mock.patch.object(ai_protocol, "create_client", return_value=FakeResponseClient(self.create))
        self.model.start()
        self.payload = {"message": "这份午餐怎么样？", "image_base64": image_data()}

    def tearDown(self):
        self.client.close()
        self.model.stop()
        for patch in reversed(self.patches):
            patch.stop()

    def headers(self, user="alice"):
        return {"Authorization": "Bearer " + TOKENS[user], "X-Timezone": "Asia/Shanghai"}

    def post(self, body=None, thread="coach", user="alice"):
        return self.client.post("/api/chat/" + thread + "/photo", headers=self.headers(user),
                                json=self.payload if body is None else body)

    def history(self, thread="coach", user="alice"):
        response = self.client.get("/api/chat/" + thread, headers=self.headers(user))
        self.assertEqual(response.status_code, 200)
        return response.json()

    def use_user(self, user="alice"):
        self.client.get("/api/profile", headers=self.headers(user))
        db.use(users.db_path(user))

    def test_decoder_concurrency_is_bounded_and_released_on_failure(self):
        gate, ready, lock = threading.Event(), threading.Event(), threading.Lock()
        active = peak = 0

        def decode(body):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
                if active == 1:
                    ready.set()
            try:
                gate.wait(4)
                if body == 0:
                    raise ValueError("test")
                return body
            finally:
                with lock:
                    active -= 1

        async def run():
            tasks = [asyncio.create_task(chat_photo.prepare(i)) for i in range(12)]
            try:
                self.assertTrue(await asyncio.to_thread(ready.wait, 2))
                self.assertEqual(chat_photo._uploads.borrowed_tokens, 8)
            finally:
                gate.set()
            results = await asyncio.gather(*tasks, return_exceptions=True)
            self.assertIsInstance(results[0], ValueError)
            self.assertEqual(results[1:], list(range(1, 12)))
            self.assertEqual(chat_photo._decoders.borrowed_tokens, 0)
            self.assertEqual(chat_photo._uploads.borrowed_tokens, 0)

        with mock.patch.object(chat_photo, "read_body", side_effect=lambda req: req), \
                mock.patch.object(chat_photo, "validate", side_effect=decode):
            asyncio.run(run())
        self.assertEqual(peak, 1)

    def test_all_photo_routes_observe_shared_capacity_without_sending_or_echoing_photos(self):
        with mock.patch.object(ai_dispatcher, "MAX_PHOTOS", 0):
            for path in ["/api/chat/coach/tasks/photo", "/api/chat/coach/photo", "/api/diet/photo/estimate"]:
                headers = {**self.headers("alice"), "Request-Id": "test-photo-admission-001"}
                response = self.client.post(path, headers=headers, json=self.payload)
                self.assertEqual(response.status_code, 429, path)
                self.assertEqual(response.json()["code"], "queue_full")
                self.assertNotIn(self.payload["image_base64"], response.text)
            stream = self.client.post("/api/chat/coach/photo", headers={**headers, "Accept": "text/event-stream"},
                                      json=self.payload)
            self.assertIn("queue_full", stream.text)
        self.create.assert_not_called()

    def test_photo_becomes_model_image_and_text_history(self):
        self.use_user()
        svc.add_chat_message("coach", "user", "想吃得清淡一点")
        before = table_counts()
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "reply": self.create.return_value.output_text, "changed": False, "execution_status": "read_only",
            "interrupted": False, "actions": [], "rejected": [],
        })
        call = self.create.call_args.kwargs
        self.assertEqual(call["model"], "synthetic-vision-model")
        self.assertFalse(call["store"])
        self.assertEqual(call["tool_choice"], "none")
        self.assertNotIn("tools", call)
        self.assertEqual(call["input"][-2], {"role": "user", "content": "想吃得清淡一点"})
        content = call["input"][-1]["content"]
        self.assertEqual(content[0], {"type": "input_text", "text": self.payload["message"]})
        self.assertEqual(content[1]["type"], "input_image")
        self.assertTrue(content[1]["image_url"].startswith("data:image/jpeg;base64,"))
        history = self.history()
        self.assertEqual(history[-2]["content"], "[照片]\n" + self.payload["message"])
        self.assertNotIn(self.payload["image_base64"], json.dumps(history))
        self.assertEqual(table_counts(), before)
        self.assertEqual(self.history(user="bob"), [])

    def test_photo_without_text_uses_default_question(self):
        for body in ({"image_base64": image_data()}, {"message": "  ", "image_base64": image_data()}):
            self.assertEqual(self.post(body).status_code, 200)
            content = self.create.call_args.kwargs["input"][-1]["content"]
            self.assertEqual(content[0]["text"], ai.PHOTO_DEFAULT_QUESTION)
        self.assertEqual(self.history()[0]["content"], "[照片]")
        messages = self.create.call_args.kwargs["input"]
        self.assertEqual(sum(part.get("type") == "input_image" for message in messages
                             if isinstance(message.get("content"), list) for part in message["content"]), 1)

    def test_exif_is_removed_and_orientation_is_applied(self):
        exif = Image.Exif()
        exif[274] = 6
        exif[270] = "private metadata"
        body = {"image_base64": image_data(exif=exif)}
        self.assertEqual(self.post(body).status_code, 200)
        encoded = self.create.call_args.kwargs["input"][-1]["content"][1]["image_url"].split(",", 1)[1]
        raw = base64.b64decode(encoded)
        self.assertNotIn(b"private metadata", raw)
        with Image.open(io.BytesIO(raw)) as image:
            self.assertEqual(image.size, (16, 24))
            self.assertEqual(len(image.getexif()), 0)

    def test_auth_and_thread_access_are_checked_before_model(self):
        self.assertEqual(self.client.post("/api/chat/coach/photo", json=self.payload).status_code, 401)
        self.assertEqual(self.client.post("/api/chat/coach/photo", json=self.payload,
                                        headers={"Authorization": "Bearer wrong"}).status_code, 401)
        self.use_user()
        session = svc.create_session("合成训练", [])
        thread = "session-" + str(session["id"])
        self.assertEqual(self.post(thread=thread).status_code, 200)
        self.assertEqual(len(self.history(thread)), 2)
        self.assertEqual(self.history(), [])
        self.assertEqual(self.post(thread=thread, user="bob").status_code, 404)
        for invalid in ("session-0", "session-01", "session--1", "other", "session-99999999999999999999999"):
            self.assertEqual(self.post(thread=invalid).status_code, 404)
        self.assertEqual(self.create.call_count, 1)

    def test_invalid_fields_and_images_never_call_model(self):
        for body in ([], "image", {"message": "x"}, {"message": 1, "image_base64": image_data()},
                     {"message": None, "image_base64": image_data()},
                     {"message": "x" * 4001, "image_base64": image_data()},
                     {"image_base64": []}, {"image_base64": ""}, {"image_base64": "***"},
                     {"image_base64": image_data() + "\n"},
                     {"image_base64": base64.b64encode(b"not-a-jpeg").decode()},
                     {"image_base64": base64.b64encode(b"\xff\xd8\xff\xe0broken").decode()},
                     {"image_base64": image_data(format="PNG")},
                     {"image_base64": image_data(), "image_url": "https://example.com/x.jpg"}):
            with self.subTest(body_type=type(body).__name__):
                self.assertEqual(self.post(body).status_code, 400)
        self.assertEqual(self.history(), [])
        self.create.assert_not_called()

    def test_byte_and_dimension_limits_ignore_content_length(self):
        self.assertEqual(self.post({"image_base64": "A" * (900 * 1024)}).status_code, 413)
        self.assertEqual(self.post({"image_base64": image_data(size=(1601, 1))}).status_code, 413)
        self.assertEqual(self.post({"image_base64": image_data(size=(1, 1601))}).status_code, 413)
        chunks = iter([b'{"image_base64":"', b"A" * 600000, b"A" * 600000, b'"}'])
        response = self.client.post("/api/chat/coach/photo", content=chunks,
                                    headers=self.headers() | {"Content-Type": "application/json", "Content-Length": "1"})
        self.assertEqual(response.status_code, 413)
        self.create.assert_not_called()

    def test_corrupt_json_and_wrong_content_type_are_short_errors(self):
        for content, media in ((b"{", "application/json"), (b"\xff", "application/json"),
                               (b"{}", "text/plain"), (b"[]", "application/json")):
            response = self.client.post("/api/chat/coach/photo", content=content,
                                        headers=self.headers() | {"Content-Type": media})
            self.assertEqual(response.status_code, 400)
            self.assertIsInstance(response.json()["detail"], str)
        self.create.assert_not_called()

    def test_bad_photos_do_not_consume_quota_valid_photo_is_counted_once(self):
        with mock.patch.object(ai, "DAILY_LIMIT", 1):
            self.assertEqual(self.post({"image_base64": "invalid"}).status_code, 400)
            self.assertEqual(self.post().status_code, 200)
            self.assertEqual(self.post().status_code, 429)
        self.assertEqual(self.create.call_count, 1)
        self.assertEqual(len(self.history()), 2)

    def test_late_photo_reply_does_not_create_history_or_expose_the_photo(self):
        with mock.patch.object(ai, "monotonic", return_value=1000) as timer:
            def delayed(**kwargs):
                timer.return_value += ai.CHAT_MODEL_SECONDS + 1
                return say("迟到的合成结果")

            self.create.side_effect = delayed
            with self.assertLogs(level="WARNING") as logs:
                response = self.post()
        self.assertEqual(self.create.call_count, 1)
        self.assertEqual(self.create.call_args.kwargs["timeout"].read, ai.CHAT_MODEL_SECONDS)
        self.assertEqual(response.status_code, 502)
        self.assertIn("回复超时", response.json()["detail"])
        self.assertEqual(response.json()["diagnosis"], "ai_timeout")
        self.assertNotIn(self.payload["image_base64"], response.text + "".join(logs.output))
        self.assertEqual(self.history(), [])

    def test_model_failure_does_not_echo_request_or_create_history(self):
        secret = "sensitive upstream image " + self.payload["image_base64"]
        self.create.side_effect = RuntimeError(secret)
        with self.assertLogs(level="WARNING") as captured:
            response = self.post()
        self.assertEqual(response.status_code, 502)
        self.assertNotIn(secret, response.text + "".join(captured.output))
        self.assertNotIn(self.payload["image_base64"], response.text + "".join(captured.output))
        self.assertEqual(self.history(), [])

    def test_empty_or_tool_response_never_runs_mutations(self):
        self.use_user()
        before = table_counts()
        for response in (say(""), say("   "), say("已帮你记录好了。"),
                         resp(fc("update_profile", {"injuries": "invalid"}, "attack"), text="建议多喝水。")):
            self.create.return_value = response
            result = self.post()
            self.assertEqual(result.status_code, 502)
            self.assertEqual(result.json()["code"], "ai_protocol_error")
            self.assertEqual(self.history(), [])
            self.assertEqual(table_counts(), before)

    def test_completion_claim_is_removed_and_text_chat_remains_compatible(self):
        self.create.return_value = say("已帮你记录好了。\n可以补充大概份量。")
        self.assertEqual(self.post().json()["reply"], "可以补充大概份量。")
        with mock.patch.object(ai, "_complete", side_effect=[plan("read_only"), say("你好，今天想练什么？")]) as text_model:
            response = self.client.post("/api/chat/coach", headers=self.headers(), json={"message": "你好"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["reply"], "你好，今天想练什么？")
            self.assertNotIn(self.payload["image_base64"], repr(text_model.call_args_list))
        self.assertEqual(len(self.history()), 4)
        self.assertEqual(self.client.delete("/api/chat/coach", headers=self.headers()).status_code, 200)
        self.assertEqual(self.history(), [])


class PhotoPersistenceTest(unittest.TestCase):
    def setUp(self):
        fresh_db()

    def test_exchange_is_atomic_if_second_insert_fails(self):
        with db.connect() as connection:
            connection.execute("""CREATE TRIGGER fail_photo_reply BEFORE INSERT ON chat_message
                WHEN NEW.role = 'assistant' BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END""")
        with mock.patch.object(ai, "_complete", return_value=say("请告诉我份量。")):
            with self.assertRaises(sqlite3.IntegrityError):
                ai.chat_photo("coach", "看看", image_data())
        self.assertEqual(svc.chat_history("coach"), [])

    def test_request_day_is_kept_when_model_returns_after_midnight(self):
        before_midnight = datetime(2026, 12, 4, 15, 59, tzinfo=timezone.utc)
        after_midnight = before_midnight + timedelta(minutes=2)

        def reply(*args, **kwargs):
            clock.bind(clock.parse_zone("Asia/Shanghai"), after_midnight)
            return say("请补充份量。")

        with clock.using("Asia/Shanghai", before_midnight), mock.patch.object(ai, "_complete", side_effect=reply):
            ai.chat_photo("coach", "午餐", image_data())
            self.assertEqual(svc.chat_history("coach"), [])
            history = svc.chat_history("coach", day="2026-12-04")
            self.assertEqual([row["day"] for row in history], ["2026-12-04", "2026-12-04"])
