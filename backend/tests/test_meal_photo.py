"""Synthetic HTTP/model/SQLite regressions for estimate -> review -> confirm."""
import base64
from concurrent.futures import ThreadPoolExecutor
import copy
import io
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import TMP, TOKENS, ai, db, fc, resp, say, svc, table_counts, write_users_file
from fastapi.testclient import TestClient
from PIL import Image
from app import main, users, ai_config, ai_protocol
from support import FakeResponseClient


def jpeg():
    output = io.BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    exif[270] = "synthetic-private-metadata"
    Image.new("RGB", (24, 16), "orange").save(output, format="JPEG", exif=exif)
    return base64.b64encode(output.getvalue()).decode()


def candidate():
    return {"foods": [{"name": "米饭", "grams": 150, "calories_per_100g": 116,
                       "protein_per_100g": 2.6, "carbs_per_100g": 25.9, "fat_per_100g": 0.3}],
            "notes": "以熟米饭约 150 克估算，请核对份量。"}


class MealPhotoTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="meal-photo-", dir=TMP))
        self.patches = [mock.patch.object(users, "USERS_FILE", write_users_file()),
                        mock.patch.object(users, "USERS_DIR", self.directory / "users"),
                        mock.patch.object(users, "_cache", (-1.0, {})),
                        mock.patch.object(ai, "DAILY_LIMIT", 100)]
        for patch in self.patches:
            patch.start()
        self.client = TestClient(main.app)
        self.create = mock.Mock(return_value=resp(fc("estimate_meal_photo", candidate(), "estimate-1")))
        original_db = db.current_path()
        for user in TOKENS:
            path = Path(users.db_path(user)); path.parent.mkdir(parents=True, exist_ok=True)
            db.use(str(path)); db.init_db()
            ai_config.save(ai_config.Config("https://api.example.com/v1/", "synthetic-vision-model", "responses", "synthetic-key-" + user, True))
        db.use(original_db)
        self.model = mock.patch.object(ai_protocol, "create_client", return_value=FakeResponseClient(self.create))
        self.model.start()
        self.payload = {"message": "米饭大约 150 克", "image_base64": jpeg()}
        self.meal = {"request_id": "synthetic-meal-request-0001", "date": "2026-12-05", "meal": "午餐",
                     "description": "米饭 150g（照片估算）", "calories": 174, "protein_g": 3.9,
                     "carbs_g": 38.85, "fat_g": 0.45}

    def tearDown(self):
        self.client.close()
        self.model.stop()
        for patch in reversed(self.patches):
            patch.stop()

    def headers(self, user="alice"):
        return {"Authorization": "Bearer " + TOKENS[user], "X-Timezone": "Asia/Shanghai"}

    def estimate(self, payload=None, user="alice"):
        return self.client.post("/api/diet/photo/estimate", json=self.payload if payload is None else payload,
                                headers=self.headers(user))

    def save(self, body=None, user="alice"):
        return self.client.post("/api/meals/confirm", json=self.meal if body is None else body, headers=self.headers(user))

    def meals(self, user="alice"):
        response = self.client.get("/api/diet?date=2026-12-05", headers=self.headers(user))
        self.assertEqual(response.status_code, 200)
        return response.json()["meals"]

    def use_user(self):
        self.client.get("/api/profile", headers=self.headers())
        db.use(users.db_path("alice"))

    def test_estimate_is_read_only_cleaned_and_structured(self):
        self.use_user()
        before = table_counts()
        result = self.estimate()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), candidate() | {"estimated": True})
        self.assertEqual(table_counts(), before)
        self.assertEqual(self.meals(), [])
        self.assertEqual(self.client.get("/api/chat/coach", headers=self.headers()).json(), [])
        call = self.create.call_args.kwargs
        self.assertFalse(call["store"])
        self.assertFalse(call["parallel_tool_calls"])
        self.assertEqual(call["tool_choice"], {"type": "function", "name": "estimate_meal_photo"})
        self.assertEqual([tool["name"] for tool in call["tools"]], ["estimate_meal_photo"])
        self.assertTrue(call["tools"][0]["strict"])
        encoded = call["input"][-1]["content"][1]["image_url"].split(",", 1)[1]
        raw = base64.b64decode(encoded)
        self.assertNotIn(b"synthetic-private-metadata", raw)
        with Image.open(io.BytesIO(raw)) as image:
            self.assertEqual(image.size, (16, 24))
            self.assertEqual(len(image.getexif()), 0)

    def test_auth_and_bad_photos_do_not_reach_model(self):
        self.assertEqual(self.client.post("/api/diet/photo/estimate", json=self.payload).status_code, 401)
        for body in ({}, {"image_base64": "bad"}, {"image_base64": "A" * 900000},
                     self.payload | {"unknown": "field"}, self.payload | {"message": "x" * 4001}):
            self.assertIn(self.estimate(body).status_code, (400, 413))
        self.create.assert_not_called()

    def test_non_food_can_return_no_candidates(self):
        self.create.return_value = resp(fc("estimate_meal_photo", {"foods": [], "notes": "不是可辨认的食物，请补拍或手动输入。"}, "no-food"))
        result = self.estimate()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["foods"], [])
        self.assertEqual(self.meals(), [])

    def test_malformed_or_mutating_outputs_never_write(self):
        self.use_user()
        before = table_counts()
        invalid = [say("已帮你记录"), resp(fc("log_meal", self.meal, "attack")),
                   resp(fc("estimate_meal_photo", candidate(), "one"), fc("log_meal", self.meal, "two")),
                   resp(fc("estimate_meal_photo", "broken-json", "bad"))]
        for key, value in [("grams", 0), ("grams", 5001), ("grams", "150"),
                           ("calories_per_100g", -1), ("calories_per_100g", float("nan")),
                           ("protein_per_100g", 101), ("name", " ")]:
            item = candidate()
            item["foods"][0][key] = value
            invalid.append(resp(fc("estimate_meal_photo", item, "invalid")))
        item = candidate()
        item["foods"] *= 13
        invalid.append(resp(fc("estimate_meal_photo", item, "too-many")))
        for output in invalid:
            self.create.return_value = output
            with self.assertLogs(level="WARNING"):
                self.assertEqual(self.estimate().status_code, 502)
            self.assertEqual(table_counts(), before)
            self.assertEqual(self.meals(), [])

    def test_model_completion_claims_are_not_shown_as_saved(self):
        item = candidate()
        item["notes"] = "已帮你记录好了。\n单张照片只能估算，请核对份量。"
        self.create.return_value = resp(fc("estimate_meal_photo", item, "false-ack"))
        result = self.estimate()
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("已帮你记录", result.json()["notes"])
        self.assertIn("请核对份量", result.json()["notes"])
        self.assertEqual(self.meals(), [])

    def test_quota_shared_with_existing_ai_and_save_does_not_call_model(self):
        with mock.patch.object(ai, "DAILY_LIMIT", 1):
            self.assertEqual(self.estimate({"image_base64": "invalid"}).status_code, 400)
            self.assertEqual(self.estimate().status_code, 200)
            self.assertEqual(self.estimate().status_code, 429)
            self.assertEqual(self.save().status_code, 200)
        self.assertEqual(self.create.call_count, 1)

    def test_upstream_errors_do_not_echo_image_or_exception(self):
        self.create.side_effect = RuntimeError("private-upstream-" + self.payload["image_base64"])
        with self.assertLogs(level="WARNING") as captured:
            result = self.estimate()
        self.assertEqual(result.status_code, 502)
        combined = result.text + "".join(captured.output)
        self.assertNotIn(self.payload["image_base64"], combined)
        self.assertNotIn("private-upstream", combined)
        self.assertEqual(self.meals(), [])

    def test_same_submission_survives_reprepare_and_returns_original_record(self):
        first = self.save()
        self.assertEqual(first.status_code, 200)
        main._ready.discard(users.db_path("alice"))
        second = self.save()
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(len(self.meals()), 1)
        self.assertEqual(self.meals()[0]["date"], self.meal["date"])
        self.assertAlmostEqual(self.meals()[0]["carbs_g"], 38.85)

    def test_different_intents_and_users_remain_distinct(self):
        self.assertEqual(self.save().status_code, 200)
        other = self.meal | {"request_id": "synthetic-meal-request-0002"}
        self.assertEqual(self.save(other).status_code, 200)
        self.assertEqual(len(self.meals()), 2)
        self.assertEqual(self.save(user="bob").status_code, 200)
        self.assertEqual(len(self.meals(user="bob")), 1)

    def test_conflicting_payload_and_deleted_record_cannot_be_replayed(self):
        record = self.save().json()
        self.assertEqual(self.save(self.meal | {"calories": 200}).status_code, 409)
        self.assertEqual(len(self.meals()), 1)
        self.assertEqual(self.client.delete("/api/meals/" + str(record["id"]), headers=self.headers()).status_code, 200)
        self.assertEqual(self.save().status_code, 409)
        self.assertEqual(self.meals(), [])

    def test_concurrent_identical_submissions_write_once(self):
        self.meals()
        with ThreadPoolExecutor(max_workers=6) as executor:
            results = list(executor.map(lambda _: self.save(), range(6)))
        self.assertTrue(all(result.status_code == 200 for result in results))
        self.assertEqual(len({result.json()["id"] for result in results}), 1)
        self.assertEqual(len(self.meals()), 1)

    def test_legacy_requests_and_invalid_dates_numbers(self):
        old = self.meal.copy()
        old.pop("request_id")
        self.assertEqual(self.save(old).status_code, 422)
        self.assertEqual(self.save(self.meal | {"date": None}).status_code, 422)
        self.assertEqual(self.client.post("/api/meals", json=old, headers=self.headers()).status_code, 200)
        self.assertEqual(self.client.post("/api/meals", json=old, headers=self.headers()).status_code, 200)
        for patch in ({"calories": -1}, {"protein_g": "NaN"}, {"request_id": "short"},
                      {"description": ""}, {"date": "not-a-day"}):
            self.assertIn(self.save(self.meal | patch).status_code, (400, 422))
        self.assertEqual(len(self.meals()), 2)
