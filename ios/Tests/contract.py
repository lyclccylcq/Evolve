"""Exercise the Swift response models against a temporary, offline FastAPI instance."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import unquote, urlparse
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def run(folder):
    for key in list(os.environ):
        if key.startswith(("EVOLVE_", "OPENAI_", "ANTHROPIC_", "CLAUDE_")):
            del os.environ[key]
    token = str(uuid4())
    os.environ.update(
        EVOLVE_DB=str(folder / "owner.db"), EVOLVE_USERS=str(folder / "users.json"),
        EVOLVE_RELEASES=str(folder / "releases"), EVOLVE_TOKEN=token,
        EVOLVE_COACH_WORKER_ENABLED="0", PYTHON_DOTENV_DISABLED="1", PYDANTIC_DISABLE_PLUGINS="__all__",
    )

    def block(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.bind"):
            raise RuntimeError("Offline fixture only")
        if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
            if Path(os.fsdecode(args[0])).name == ".env":
                raise RuntimeError("No dotenv")
        if event == "sqlite3.connect" and str(args[0]) != ":memory:":
            path = str(args[0])
            if path.startswith("file:"):
                path = unquote(urlparse(path).path)
            if folder not in Path(path).resolve().parents:
                raise RuntimeError("Unexpected fixture database")

    sys.addaudithook(block)
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False
    sys.path.insert(0, str(ROOT / "backend"))
    from fastapi.testclient import TestClient
    from app import ai_protocol, main, users

    def forbid_model(*args, **kwargs):
        raise AssertionError("Unexpected AI client")

    ai_protocol.create_client = forbid_model
    with patch("app.ai.cached_calories", return_value=None), TestClient(main.app) as client:
        client.headers.update({"Authorization": "Bearer " + token, "X-Timezone": "UTC"})

        def call(path, name=None, method="GET", body=None, expected=200):
            response = client.request(method, "/api/" + path, json=body)
            if response.status_code != expected:
                raise AssertionError(f"{method} {path.split('?')[0]} returned {response.status_code}")
            if name:
                (folder / name).write_bytes(response.content)
            return response.json()

        before = call("today")
        day = before["date"]
        plan = {"revision": before["plan_revision"], "day": {
            "name": "Fixture", "type": "strength", "focus": "",
            "exercises": [{"name": "杠铃卧推", "kind": "strength", "sets": 2, "reps": "8",
                           "weight": 5, "rest_sec": 45, "notes": ""}]}}
        updated = call(f"days/{day}/plan", "plan", "PUT", plan)
        call(f"days/{day}/plan", None, "PUT", plan, 409)
        call("program/history", "history")
        call("program?month=" + day[:7], "program")
        call("today/start?plan_revision=" + before["plan_revision"], None, "POST", expected=409)
        session = call("today/start?plan_revision=" + updated["revision"], None, "POST")
        move = session["exercises"][0]["id"]
        exercise = {"weight": 5, "reps": 8, "request_id": str(uuid4())}
        meal = {"meal": "加餐", "date": day, "description": "Fixture", "calories": 1, "request_id": str(uuid4())}
        for _ in range(2):
            call(f"exercises/{move}/sets", None, "POST", exercise)
            call("meals/confirm", None, "POST", meal)
        call("personal/check-in", "personal", "POST", {})
        call("strength", "strength", "PUT", {"exercise": "杠铃卧推", "weight": 5, "reps": 8})
        with patch("app.ai_tasks._schedule") as schedule:
            first, second = str(uuid4()), str(uuid4())
            for key in (first, first, second):
                client.headers["Request-Id"] = key
                call("chat/coach/tasks", None, "POST", {"message": "Fixture"})
            del client.headers["Request-Id"]
            if schedule.call_count != 2:
                raise AssertionError("Duplicate coach job")
            call(f"ai/tasks/{first}/cancel", None, "POST")
            call("ai/tasks?thread=coach", "tasks")
            call(f"ai/tasks/{second}/resume", "resumed", "POST")
            call(f"ai/tasks/{second}/cancel", None, "POST")
        for path, name in [
            ("today", "today"), ("diet", "diet"), ("equipment", "gear"), ("ai/config", "ai"),
            ("coach/review", "review"), ("stats", "stats"), ("stats/activity", "activity"),
            ("stats/diet", "summary"), ("leaderboard", "board")
        ]:
            call(path, name)
        with patch("app.ai_dispatcher.report") as enqueue:
            call(f"sessions/{session['id']}/finish", "finished", "POST", {})
            enqueue.assert_called_once()
        call(f"sessions/{session['id']}/report", "report")
        call("reports", "reports")
        call("sessions", "historySessions")
        call("strength", "updatedStrength")
        call("stats?period=day&offset=0", "completedStats")
        call(f"days/{day}/plan", "lockedDay")
        # Switch credentials after writing data. Both users are confined to this temp directory.
        del client.headers["Authorization"]
        call("profile", expected=401)
        invitation = users.create_invite(days=1, uses=1)
        admission = call("join", method="POST", body={
            "code": invitation["code"], "name": "Fixture", "client_id": str(uuid4())
        })
        client.headers["Authorization"] = "Bearer " + admission["token"]
        call("profile", "newProfile")
        call("diet", "newDiet")
        call("today", "newToday")
        call("ai/tasks?thread=coach", "newTasks")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="evolve-ios-") as temp:
        folder = Path(temp).resolve()
        original = Path.cwd()
        os.chdir(folder)
        try:
            run(folder)
        finally:
            os.chdir(original)
        subprocess.run(["bash", "ios/check.sh", str(folder)], cwd=ROOT, check=True)
