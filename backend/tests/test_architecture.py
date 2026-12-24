"""Compatibility checks at the HTTP boundary. Only temporary synthetic accounts are used."""
import ast
import base64
import hashlib
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from .support import ROOT, TMP, TOKENS, write_users_file
from app import main, users


# These paths are still used by released clients. New private routes are also probed.
PUBLIC = {
    "GET /",
    "GET /api/app/download",
    "GET /api/app/latest",
    "GET /download",
    "GET /health",
    "GET /invite",
    "HEAD /",
    "HEAD /download",
    "HEAD /invite",
    "POST /api/join",
}
PRIVATE_128 = {
    "DELETE /ai/config",
    "DELETE /chat/{thread}",
    "DELETE /data/{scope}",
    "DELETE /days/{day}/cancel",
    "DELETE /exercises/{exercise_id}",
    "DELETE /meals/{meal_id}",
    "DELETE /sessions/{session_id}",
    "DELETE /sets/{set_id}",
    "DELETE /strength",
    "GET /ai/config",
    "GET /chat/{thread}",
    "GET /coach/review",
    "GET /coach/review/{job_id}",
    "GET /days/{day}/plan",
    "GET /diet",
    "GET /equipment",
    "GET /exercise-guide",
    "GET /exercise-images/{exercise_id}/{index}",
    "GET /leaderboard",
    "GET /profile",
    "GET /program",
    "GET /program/days/{index}",
    "GET /reports",
    "GET /review/week",
    "GET /sessions",
    "GET /sessions/{session_id}",
    "GET /sessions/{session_id}/report",
    "GET /sessions/{session_id}/review",
    "GET /stats",
    "GET /stats/activity",
    "GET /stats/diet",
    "GET /strength",
    "GET /today",
    "POST /ai/config/test",
    "POST /chat/{thread}",
    "POST /chat/{thread}/photo",
    "POST /coach/review",
    "POST /coach/review/{job_id}/{action}",
    "POST /days/{day}/cancel",
    "POST /days/{day}/plan/suggestion",
    "POST /diet/photo/estimate",
    "POST /exercises/{exercise_id}/sets",
    "POST /meals",
    "POST /meals/confirm",
    "POST /sessions/{session_id}/exercises",
    "POST /sessions/{session_id}/finish",
    "POST /sessions/{session_id}/report",
    "POST /today/start",
    "PUT /ai/config",
    "PUT /coach/review/settings",
    "PUT /days/{day}/plan",
    "PUT /equipment",
    "PUT /profile",
    "PUT /program/days/{index}",
    "PUT /strength",
}


def operations(app):
    return {method.upper() + " " + path for path, methods in app.openapi()["paths"].items()
            for method in methods}


def canonical(operation):
    # Retrofit and FastAPI name several parameters differently.
    return re.sub(r"\{[^{}]+\}", "{}", operation)


class RoutingTests(unittest.TestCase):
    def setUp(self):
        for key, value in (("USERS_FILE", write_users_file()), ("USERS_DIR", Path(tempfile.mkdtemp(dir=TMP))),
                           ("OWNER_TOKEN", "owner-fixture"), ("_cache", (-1.0, {}))):
            patch = mock.patch.object(users, key, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)

    def test_released_routes_and_authentication_before_business_handlers(self):
        self.assertEqual(operations(main.app), PUBLIC)
        protected = operations(main.api)
        self.assertTrue(PRIVATE_128 <= protected, PRIVATE_128 - protected)
        with mock.patch.object(main, "_prepare") as prepare:
            for operation in sorted(protected):
                method, path = operation.split()
                with self.subTest(operation=operation):
                    # A JSON object lets FastAPI resolve dependencies, even for a route with a body.
                    response = self.client.request(method, "/api" + re.sub(r"\{[^{}]+\}", "1", path), json={})
                    self.assertEqual(response.status_code, 401)
            prepare.assert_not_called()
        self.assertEqual(self.client.get("/health").json(), {"ok": True})

    def test_download_and_invite_share_one_page_and_leave_admission_to_the_app(self):
        with mock.patch.object(main._admission, "attempt") as attempt, \
                mock.patch.object(users, "join") as join, mock.patch.object(main, "_prepare") as prepare:
            empty = self.client.get("/invite")
            for url in ["/", "/download", "/download?code=ABCD-2345", "/download#ABCD-2345",
                        "/invite#ABCD-2345", "/invite?code=ABCD-2345", "/invite#malformed"]:
                response = self.client.get(url)
                self.assertEqual(200, response.status_code)
                self.assertEqual(empty.content, response.content)
                self.assertEqual(empty.headers["content-security-policy"], response.headers["content-security-policy"])
            for path in ("/", "/download", "/invite"):
                preview = self.client.head(path)
                self.assertEqual(200, preview.status_code)
                self.assertEqual(b"", preview.content)
                self.assertEqual(empty.headers["content-length"], preview.headers["content-length"])
            attempt.assert_not_called()
            join.assert_not_called()
            prepare.assert_not_called()
        self.assertEqual(405, self.client.post("/invite", json={}).status_code)
        self.assertEqual(405, self.client.post("/download", json={}).status_code)
        self.assertTrue(empty.headers["content-type"].startswith("text/html"))
        self.assertEqual("no-store", empty.headers["cache-control"])
        self.assertEqual("no-referrer", empty.headers["referrer-policy"])
        self.assertIn('href="/api/app/download"', empty.text)
        self.assertNotIn("ABCD-2345", empty.text)
        self.assertNotIn("/api/join", empty.text)
        self.assertNotIn("innerHTML", empty.text)
        self.assertIn('new URL("/download", location.origin)', empty.text)
        self.assertNotIn("location.href", empty.text)
        self.assertNotIn("{{", empty.text)
        self.assertNotRegex(empty.text, r'(?:href|src)="(?:https?:)?//')
        policy = empty.headers["content-security-policy"]
        for rule in ["default-src 'none'", "frame-ancestors 'none'", "form-action 'none'", "base-uri 'none'"]:
            self.assertIn(rule, policy)
        for tag in ["script", "style"]:
            blocks = re.findall(f"<{tag}>(.*?)</{tag}>", empty.text, re.S)
            self.assertEqual(1, len(blocks))
            digest = base64.b64encode(hashlib.sha256(blocks[0].encode()).digest()).decode()
            self.assertIn(f"{tag}-src 'sha256-{digest}'", policy.split("; "))

    def test_public_landing_follows_the_existing_release_and_not_the_request_host(self):
        folder = Path(tempfile.mkdtemp(dir=TMP))
        package = b"x" * 1572864
        (folder / "sample.apk").write_bytes(package)
        digest = hashlib.sha256(package).hexdigest()
        data = dict(file="sample.apk", version_code=42, version_name="1.39", notes="internal note",
                    size=len(package), sha256=digest)
        meta = folder / "latest.json"
        with mock.patch.object(main, "RELEASES_DIR", folder), mock.patch.object(users, "resolve") as resolve:
            meta.write_text(json.dumps(data))
            page = self.client.get("/download", headers={"host": "custom.example.org"}).text
            self.assertEqual(page, self.client.get("/invite").text)
            self.assertNotIn("custom.example.org", page)
            self.assertNotIn("internal note", page)
            self.assertIn("v1.39", page)
            self.assertIn("1.5 MB", page)
            self.assertIn(digest, page)
            self.assertNotIn('id="release" hidden', page)
            self.assertIn('class="unavailable" hidden', page)
            self.assertEqual(["/api/app/download"], re.findall(r'<a [^>]*href="([^"]+)"', page))
            self.assertIn("iOS 版暂未开放下载", page)
            self.assertEqual(42, self.client.get("/api/app/latest").json()["version_code"])
            partial = self.client.get("/api/app/download", headers={"Range": "bytes=0-15"})
            self.assertEqual(206, partial.status_code)
            self.assertEqual(package[:16], partial.content)
            meta.write_text(json.dumps(data | {"version_name": "2.0<script>bad()</script>"}))
            updated = self.client.get("/download").text
            self.assertIn("v2.0&lt;script&gt;", updated)
            self.assertNotIn("<script>bad()", updated)
            self.assertNotIn("v1.39", updated)
            resolve.assert_not_called()

    def test_download_hides_missing_incomplete_and_restricted_releases_even_for_owner(self):
        folder = Path(tempfile.mkdtemp(dir=TMP))
        (folder / "old.apk").write_bytes(b"data")
        data = dict(file="old.apk", version_code=10, version_name="private-build", notes="",
                    size=4, sha256="e" * 64)
        meta = folder / "latest.json"
        with mock.patch.object(main, "RELEASES_DIR", folder):
            with mock.patch.object(users, "resolve") as resolve:
                for content in [None, "{", "{}", json.dumps(data | {"version_code": 42, "file": "absent.apk"}),
                                json.dumps(data | {"version_code": 42, "size": 3}),
                                json.dumps(data | {"version_code": 42, "sha256": "bad"}), json.dumps(data)]:
                    if content is not None:
                        meta.write_text(content)
                    for path in ("/", "/download", "/invite"):
                        page = self.client.get(path, headers={"Authorization": "Bearer owner-fixture"})
                        self.assertEqual(200, page.status_code)
                        self.assertIn('id="release" hidden', page.text)
                        self.assertNotIn("private-build", page.text)
                        self.assertNotIn("owner-fixture", page.text)
                        self.assertNotIn(data["sha256"], page.text)
                resolve.assert_not_called()
            for path in ("/api/app/download", "/api/app/latest"):
                self.assertEqual(401, self.client.get(path).status_code)
                self.assertEqual(200, self.client.get(path, headers={"Authorization": "Bearer owner-fixture"}).status_code)

    def test_android_http_methods_and_paths_exist(self):
        api = ROOT.parent / "app/src/main/java/com/example/evolve/data/Api.java"
        source = api.read_text(encoding="utf-8")
        calls = re.findall(r'@(GET|POST|PUT|DELETE|PATCH)\("([^"?]+)', source)
        self.assertTrue(calls)
        published = operations(main.app) | {op.replace(" /", " /api/") for op in operations(main.api)}
        routes = {canonical(op) for op in published}
        for method, path in calls:
            with self.subTest(method=method, path=path):
                if path == "exercise-images/{path}":
                    # Retrofit passes the complete encoded pair in a single placeholder.
                    self.assertIn('@Path(value = "path", encoded = true)', source)
                    path = "exercise-images/{exercise_id}/{index}"
                self.assertIn(canonical(f"{method} /api/{path}"), routes)

    def test_account_and_timezone_binding_across_routers(self):
        day = "2026-12-18"

        def request(user, method, path, zone="Asia/Shanghai", **kwargs):
            response = self.client.request(method, "/api" + path, headers={
                "Authorization": "Bearer " + TOKENS[user], "X-Timezone": zone,
            }, **kwargs)
            self.assertEqual(response.status_code, 200)
            return response.json()

        item = {"date": day, "meal": "lunch", "description": "synthetic", "calories": 220}
        request("alice", "POST", "/meals", json=item)
        self.assertEqual(request("bob", "GET", "/diet?date=" + day, "UTC")["meals"], [])
        self.assertEqual(request("alice", "GET", "/diet?date=" + day)["totals"]["calories"], 220)
        for path in ("/today", "/diet", "/chat/coach"):
            with self.subTest(path=path):
                response = self.client.get("/api" + path, headers={
                    "Authorization": "Bearer " + TOKENS["alice"], "X-Timezone": "Invalid/Zone",
                })
                self.assertEqual(response.status_code, 400)


class LayerTests(unittest.TestCase):
    def test_storage_and_rules_can_be_used_without_http_or_model_clients(self):
        # Include imports inside functions. Moving an import into a handler must not hide a cycle.
        for name in ("db", "workout", "plan_constraints", "session_reader", "nutrition",
                     "chat_store", "coach_feedback", "training", "coach_actions", "strength",
                     "profile_store", "review_queue", "training_review", "services"):
            source = (ROOT / "app" / (name + ".py")).read_text(encoding="utf-8")
            forbidden = {"ai", "ai_protocol", "ai_transport", "main", "fastapi", "httpx", "requests"}
            if name not in ("training", "coach_actions"):
                forbidden.update({"services", "training", "coach_actions", "coach_review"})
            if name not in ("services", "review_queue", "training", "coach_actions"):
                forbidden.add("training_review")
            for stmt in ast.walk(ast.parse(source)):
                if not isinstance(stmt, (ast.ImportFrom, ast.Import)):
                    continue
                parent = getattr(stmt, "module", None)
                for alias in stmt.names:
                    dep = (parent or alias.name).removeprefix("app.").split(".")[0]
                    with self.subTest(module=name, dependency=dep):
                        self.assertNotIn(dep, forbidden)
                        self.assertFalse(dep.endswith("_api"))
