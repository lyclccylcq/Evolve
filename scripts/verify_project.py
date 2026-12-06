#!/usr/bin/env python3
"""Offline verification for Evolve; never deploys or calls an AI service.

Exit codes: 0 passed, 1 check failed, 2 blocked by the environment.
The backend smoke uses a temporary database and disables dotenv and network access.
Android checks require an already cached Gradle distribution and dependencies.
"""

import argparse
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
ANDROID_TEST_TASKS = (":app:assembleDebug", ":app:assembleDebugAndroidTest")
ANDROID_TASKS = (
    ":app:assembleDebug",
    ":app:testDebugUnitTest",
    ":app:lintDebug",
)


def report(state, message):
    print("[{}] {}".format(state, message), flush=True)


def backend_syntax():
    files = sorted((ROOT / "backend" / "app").rglob("*.py"))
    if not files:
        report("FAIL", "No backend Python source files found.")
        return 1
    failures = 0
    for path in files:
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (SyntaxError, UnicodeError) as exc:
            report("FAIL", "{}: {}".format(path.relative_to(ROOT), exc))
            failures += 1
    if failures:
        return 1
    report("PASS", "Parsed {} backend Python files; syntax only.".format(len(files)))
    return 0


def backend_smoke(python=None, *, tests=False):
    configured = python or os.environ.get("EVOLVE_VERIFY_PYTHON")
    local_python = ROOT / "backend" / ".venv" / "bin" / "python"
    interpreter = (Path(configured).expanduser().absolute() if configured
                   else local_python if local_python.is_file()
                   else Path(sys.executable))
    if not interpreter.is_file():
        report("BLOCKED", "Backend interpreter unavailable; supply --python PATH. No dependencies were installed.")
        return 2
    env = os.environ.copy()
    # Remove account credentials and inherited application configuration before import.
    for key in list(env):
        if key.startswith(("EVOLVE_", "OPENAI_", "ANTHROPIC_", "CLAUDE_")) or key in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(key, None)
    env.update({
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "PYDANTIC_DISABLE_PLUGINS": "__all__",
        # Tests exercise recovery/ticks explicitly; do not launch a real daemon.
        "EVOLVE_COACH_WORKER_ENABLED": "0",
    })
    report("INFO", "Backend smoke: temporary data, dotenv disabled, outbound network blocked, Pydantic plugins disabled.")
    try:
        with tempfile.TemporaryDirectory(prefix="evolve-verify-") as tmp:
            tmp = str(Path(tmp).resolve())
            env.update({
                "EVOLVE_DB": str(Path(tmp) / "owner.db"),
                "EVOLVE_USERS": str(Path(tmp) / "users.json"),
                "EVOLVE_RELEASES": str(Path(tmp) / "releases"),
                "EVOLVE_TOKEN": "offline-test-owner",
                "EVOLVE_VERIFY_CHILD_DIR": tmp,
            })
            result = subprocess.run(
                [str(interpreter), "-B", str(Path(__file__).resolve()), "_backend-tests" if tests else "_backend-smoke"],
                cwd=tmp, env=env, timeout=90,
            )
            return result.returncode if result.returncode in (0, 1, 2) else 1
    except subprocess.TimeoutExpired:
        report("BLOCKED", "Backend smoke exceeded 90 seconds; it did not pass.")
        return 2
    except OSError as exc:
        report("BLOCKED", "Cannot start backend interpreter: {}".format(exc))
        return 2


def _backend_smoke_child(*, tests=False):
    sys.dont_write_bytecode = True
    expected_dir = Path.cwd().resolve()
    # Refuse direct invocation before importing app.main, whose import initializes DBs.
    if (os.environ.get("EVOLVE_VERIFY_CHILD_DIR") != str(expected_dir)
            or not expected_dir.name.startswith("evolve-verify-")
            or os.environ.get("EVOLVE_DB") != str(expected_dir / "owner.db")
            or os.environ.get("EVOLVE_USERS") != str(expected_dir / "users.json")
            or os.environ.get("EVOLVE_RELEASES") != str(expected_dir / "releases")
            or os.environ.get("EVOLVE_TOKEN") != "offline-test-owner"):
        report("BLOCKED", "Private smoke worker requires the isolated parent runner; use backend-smoke.")
        return 2

    def block_network(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.bind"):
            raise RuntimeError("Network access is forbidden in the offline backend smoke")
        if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
            if Path(os.fsdecode(args[0])).name == ".env":
                raise RuntimeError("Reading .env is forbidden in the offline backend smoke")
        if event == "sqlite3.connect" and str(args[0]) != ":memory:":
            database = Path(args[0]).resolve()
            if expected_dir not in database.parents:
                raise RuntimeError("SQLite access outside the temporary directory is forbidden")

    sys.addaudithook(block_network)
    required = ("dotenv", "fastapi", "openai", "httpx")
    missing = [name for name in required if importlib.util.find_spec(name) is None]
    if missing:
        report("BLOCKED", "Missing backend smoke dependencies: {}. Nothing installed.".format(", ".join(missing)))
        return 2

    # This also prevents dotenv reads on versions predating PYTHON_DOTENV_DISABLED.
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False
    sys.path.insert(0, str(ROOT / "backend"))
    report("INFO", "Loading backend runtime dependencies before isolated API checks.")
    try:
        from fastapi.testclient import TestClient
        from app import main, ai, db, users
    except ImportError as exc:
        report("BLOCKED", "Backend dependencies cannot import: {}".format(exc))
        return 2

    def forbidden_model(*args, **kwargs):
        raise AssertionError("Unexpected AI client access during offline smoke")

    ai.client = forbidden_model
    if tests:
        import unittest
        suite = unittest.defaultTestLoader.discover(
            str(ROOT / "backend" / "tests"), pattern="test_*.py", top_level_dir=str(ROOT / "backend")
        )
        if suite.countTestCases() == 0:
            report("BLOCKED", "No backend regression tests found; an empty suite is not a pass.")
            return 2
        report("INFO", "Running isolated backend regressions with mocked model responses.")
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if result.skipped:
            report("FAIL", "Backend regressions skipped required cases; inspect the test output.")
            return 1
        return 0 if result.wasSuccessful() else 1
    owner_path = Path(os.environ["EVOLVE_DB"])
    for path in (Path(db.DB_PATH), Path(users.USERS_FILE), users.DATA_DIR):
        if path.resolve() != expected_dir and expected_dir not in path.resolve().parents:
            raise AssertionError("Backend data path escaped the temporary directory")

    second_token = "offline-test-second"
    users.USERS_FILE.write_text(json.dumps({
        "smoke-second": {"token_sha256": hashlib.sha256(second_token.encode()).hexdigest()}
    }), encoding="utf-8")
    owner = {"Authorization": "Bearer offline-test-owner"}
    second = {"Authorization": "Bearer " + second_token}

    def expect(response, status, payload=None):
        if response.status_code != status:
            raise AssertionError("{} {}: expected HTTP {}, got {}".format(
                response.request.method, response.request.url.path, status, response.status_code))
        if payload is not None and response.json() != payload:
            raise AssertionError("Unexpected payload from {}".format(response.request.url.path))

    with TestClient(main.app) as client:
        expect(client.get("/health"), 200, {"ok": True})
        expect(client.get("/api/profile"), 401)
        expect(client.get("/api/profile", headers={"Authorization": "Bearer wrong"}), 401)
        expect(client.get("/api/profile", headers=owner), 200, {})
        expect(client.put("/api/profile", headers=owner, json={"weight_kg": 70}), 200, {"weight_kg": 70})
        expect(client.get("/api/profile", headers=owner), 200, {"weight_kg": 70})
        expect(client.get("/api/profile", headers=second), 200, {})
        expect(client.put("/api/profile", headers=second, json={"weight_kg": 55}), 200, {"weight_kg": 55})
        expect(client.get("/api/profile", headers=owner), 200, {"weight_kg": 70})
        expect(client.get("/api/profile", headers=second), 200, {"weight_kg": 55})

    for path, weight in ((owner_path, 70), (Path(users.db_path("smoke-second")), 55)):
        with sqlite3.connect(str(path)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise AssertionError("Temporary SQLite integrity check failed")
            stored = json.loads(conn.execute("SELECT data FROM profile WHERE id = 1").fetchone()[0])
            if stored != {"weight_kg": weight}:
                raise AssertionError("Profile was not persisted to the expected user's database")
    report("PASS", "Offline API health, missing/wrong-token rejection, profile persistence, two-user DB isolation and SQLite integrity.")
    report("LIMIT", "Smoke covers these routes only; AI behavior and other application paths need task-specific checks.")
    return 0


def java_major(home):
    try:
        match = re.search(r'^JAVA_VERSION="(\d+)', (home / "release").read_text(encoding="utf-8"), re.MULTILINE)
        return int(match.group(1)) if match else None
    except OSError:
        return None


def select_java():
    configured = os.environ.get("JAVA_HOME")
    if configured:
        home = Path(configured).expanduser()
        if java_major(home) in (17, 21) and (home / "bin" / "java").is_file():
            return home
    if sys.platform == "darwin":
        for version in ("21", "17"):
            result = subprocess.run(["/usr/libexec/java_home", "-v", version], capture_output=True, text=True)
            home = Path(result.stdout.strip())
            if result.returncode == 0 and java_major(home) in (17, 21):
                return home
    return None


def android(gradle_user_home=None, tasks=None):
    home = select_java()
    if home is None:
        report("BLOCKED", "JDK 17 or 21 required. Set JAVA_HOME to an installed supported JDK.")
        return 2
    candidates = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT")]
    if sys.platform == "darwin":
        candidates.append(str(Path.home() / "Library" / "Android" / "sdk"))
    sdk = next((Path(p).expanduser() for p in candidates if p and (Path(p).expanduser() / "platforms" / "android-36" / "android.jar").is_file()), None)
    if sdk is None:
        report("BLOCKED", "An existing Android SDK with platform android-36 is required; nothing downloaded.")
        return 2
    cache = Path(gradle_user_home or os.environ.get("GRADLE_USER_HOME", str(Path.home() / ".gradle"))).expanduser().resolve()
    properties = (ROOT / "gradle" / "wrapper" / "gradle-wrapper.properties").read_text(encoding="utf-8")
    match = re.search(r"gradle-([0-9.]+)-(bin|all)\.zip", properties)
    if not match:
        report("BLOCKED", "Cannot identify the repository's Gradle distribution.")
        return 2
    version, kind = match.groups()
    cached = sorted((cache / "wrapper" / "dists" / ("gradle-" + version + "-" + kind)).glob("*/gradle-" + version + "/bin/gradle"))
    if not cached:
        report("BLOCKED", "Gradle {} is not cached under {}; offline check cannot start.".format(version, cache))
        return 2
    env = os.environ.copy()
    env.update({"JAVA_HOME": str(home), "ANDROID_HOME": str(sdk), "ANDROID_SDK_ROOT": str(sdk), "GRADLE_USER_HOME": str(cache)})
    command = [str(cached[0]), "--offline", "--no-daemon", "--console=plain",
               "-Dorg.gradle.java.installations.auto-download=false", "-Pandroid.builder.sdkDownload=false"]
    command.extend(tasks or ANDROID_TASKS)
    report("INFO", "Android JDK {}, offline Gradle {}; using existing cache {}.".format(java_major(home), version, cache))
    report("LIMIT", "Build/JVM/lint do not run device tests; use android-instrumentation on an isolated emulator. Device and real-model acceptance remain separate.")
    try:
        result = subprocess.run(command, cwd=str(ROOT), env=env)
    except OSError as exc:
        report("BLOCKED", "Cannot start cached Gradle: {}".format(exc))
        return 2
    if result.returncode:
        report("FAIL", "Android checks did not pass (Gradle exit {}). Resolve reported failures or missing cached dependencies.".format(result.returncode))
        return 1
    report("PASS", "Android: {}".format(" ".join(tasks or ANDROID_TASKS)))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=("backend", "backend-syntax", "backend-smoke", "backend-tests", "android", "android-test-apks", "android-instrumentation", "_backend-smoke", "_backend-tests"))
    parser.add_argument("--python", help="Existing backend Python; otherwise EVOLVE_VERIFY_PYTHON, local .venv, then current Python")
    parser.add_argument("--gradle-user-home", help="Existing Gradle cache; no distribution or dependency downloads")
    parser.add_argument("--tasks", nargs="+", choices=ANDROID_TASKS, help="Subset of the three permitted Android checks")
    parser.add_argument("--serial", default="emulator-5554", help="Explicit disposable emulator for android-instrumentation")
    parser.add_argument("--artifacts", type=Path, help="Device evidence parent directory")
    parser.add_argument("--api-level", type=int, default=36, help="Required emulator API")
    args = parser.parse_args()
    if args.check == "backend-syntax":
        return backend_syntax()
    if args.check == "backend-smoke":
        return backend_smoke(args.python)
    if args.check == "backend-tests":
        return backend_smoke(args.python, tests=True)
    if args.check == "backend":
        result = backend_syntax()
        return result if result else backend_smoke(args.python)
    if args.check == "android":
        return android(args.gradle_user_home, args.tasks)
    if args.check == "android-test-apks":
        return android(args.gradle_user_home, ANDROID_TEST_TASKS)
    if args.check == "android-instrumentation":
        from verify_instrumentation import verify
        return verify(args.serial, args.artifacts, args.api_level)
    try:
        return _backend_smoke_child(tests=args.check == "_backend-tests")
    except Exception as exc:
        report("FAIL", "Backend smoke: {}: {}".format(type(exc).__name__, exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
