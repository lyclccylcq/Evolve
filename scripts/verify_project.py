#!/usr/bin/env python3
"""Offline verification for Evolve; never deploys or calls an AI service.

Exit codes: 0 passed, 1 check failed, 2 blocked by the environment.
The backend smoke uses a temporary database and disables dotenv and network access.
Local Android checks use cached Gradle and dependencies; CI provisions only selected build dependencies.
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


def valid_backend_modules(modules):
    return isinstance(modules, list) and bool(modules) and all(
        isinstance(item, str) and re.fullmatch(r"test_[A-Za-z0-9_]+(?:\.[A-Za-z_]\w*){0,2}", item)
        and (ROOT / "backend/tests" / (item.split(".")[0] + ".py")).is_file()
        for item in modules)


def load_backend_suite(modules=None):
    import unittest
    if modules is not None:
        if not valid_backend_modules(modules):
            raise ValueError("Invalid or empty selected backend suites; full discovery refused.")
        return unittest.defaultTestLoader.loadTestsFromNames(["tests." + item for item in modules])
    return unittest.defaultTestLoader.discover(
        str(ROOT / "backend/tests"), pattern="test_*.py", top_level_dir=str(ROOT / "backend"))


def backend_smoke(python=None, *, tests=False, modules=None):
    if modules is not None and (not tests or not valid_backend_modules(modules)):
        report("BLOCKED", "Selected backend suites must be explicit, nonempty existing test selectors.")
        return 2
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
        # Public all-zero test key; never inherit a real encryption master key.
        "EVOLVE_AI_CONFIG_KEYS": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    })
    if modules is not None:
        env["EVOLVE_VERIFY_MODULES"] = json.dumps(modules)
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
        from app import main, ai, ai_protocol, db, users
    except ImportError as exc:
        report("BLOCKED", "Backend dependencies cannot import: {}".format(exc))
        return 2

    def forbidden_model(*args, **kwargs):
        raise AssertionError("Unexpected AI client access during offline smoke")

    if not tests:
        ai_protocol.create_client = forbidden_model
    if tests:
        import unittest
        selected = os.environ.get("EVOLVE_VERIFY_MODULES")
        try:
            suite = load_backend_suite(json.loads(selected) if selected is not None else None)
        except ValueError as error:
            report("BLOCKED", str(error))
            return 2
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


def android(gradle_user_home=None, tasks=None, *, ci=False):
    if ci and os.environ.get("GITHUB_ACTIONS") != "true":
        report("BLOCKED", "Online wrapper provisioning is restricted to GitHub Actions.")
        return 2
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
    env = os.environ.copy()
    env.update({"JAVA_HOME": str(home), "ANDROID_HOME": str(sdk), "ANDROID_SDK_ROOT": str(sdk), "GRADLE_USER_HOME": str(cache)})
    if ci:
        # One selected build, using the repository wrapper. No full build to warm caches first.
        command = ["bash", str(ROOT / "gradlew"), "--no-daemon", "--console=plain"]
        label = "CI wrapper; downloads limited to selected build dependencies"
    else:
        properties = (ROOT / "gradle/wrapper/gradle-wrapper.properties").read_text(encoding="utf-8")
        match = re.search(r"gradle-([0-9.]+)-(bin|all)\.zip", properties)
        if not match:
            report("BLOCKED", "Cannot identify the repository's Gradle distribution.")
            return 2
        version, kind = match.groups()
        cached = sorted((cache / "wrapper/dists" / ("gradle-" + version + "-" + kind)).glob("*/gradle-" + version + "/bin/gradle"))
        if not cached:
            report("BLOCKED", "Gradle {} is not cached under {}; offline check cannot start.".format(version, cache))
            return 2
        command = [str(cached[0]), "--offline", "--no-daemon", "--console=plain"]
        label = "offline cached Gradle " + version
    command.extend(["-Dorg.gradle.java.installations.auto-download=false", "-Pandroid.builder.sdkDownload=false"])
    command.extend(tasks or ANDROID_TASKS)
    report("INFO", "Android JDK {}; {}; cache {}.".format(java_major(home), label, cache))
    report("LIMIT", "Build/JVM/lint are code checks only. Functional and real-model acceptance belongs to the user on a physical device; no emulator is required.")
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


def run_profile(mode, base=None, head="HEAD", part=None, ci=False, python=None, gradle_user_home=None):
    import verification_plan as selection
    base_sha, head_sha, paths = selection.changed_paths(ROOT, base, head, working=not ci)
    if ci and (selection.git(ROOT, "status", "--porcelain", "--untracked-files=no")
               or head_sha != os.environ.get("GITHUB_SHA")):
        report("BLOCKED", "CI source is dirty or does not match GITHUB_SHA.")
        return 2
    plan = selection.plan_for(paths, mode, ROOT)
    report("INFO", json.dumps(plan, ensure_ascii=False))
    if plan["errors"]:
        report("BLOCKED", "; ".join(plan["errors"]))
        return 2
    result = subprocess.run(["git", "diff", "--check", base_sha, head_sha, "--"], cwd=ROOT)
    if result.returncode:
        return 1
    if not ci:
        result = subprocess.run(["git", "diff", "--check", "HEAD", "--"], cwd=ROOT)
        if result.returncode:
            return 1
    for name in plan["syntax_files"]:
        if part == "android" or (part is not None and (part == "backend") != name.startswith("backend/")):
            continue
        path = ROOT / name
        if path.is_file():
            ast.parse(path.read_text(encoding="utf-8"), filename=name)
    if part in (None, "host") and plan["host"]:
        if plan["host_all"]:
            command = [sys.executable, "-m", "unittest", "discover", "-s", "scripts/tests", "-v"]
            cwd = ROOT
        elif plan["host_tests"]:
            command = [sys.executable, "-m", "unittest", "-v", *plan["host_tests"]]
            cwd = ROOT / "scripts/tests"
        else:
            command = None
        if command:
            result = subprocess.run(command, cwd=cwd)
            if result.returncode: return 1
    if part in (None, "backend") and plan["backend"]:
        if plan["backend_all"]:
            code = backend_syntax()
            if code: return code
        if plan["backend_smoke"]:
            code = backend_smoke(python)
            if code: return code
        if plan["backend_all"] or plan["backend_tests"]:
            code = backend_smoke(python, tests=True, modules=None if plan["backend_all"] else plan["backend_tests"])
            if code: return code
    if part in (None, "android") and plan["android"]:
        tasks = list(ANDROID_TASKS) if plan["android_all"] else [":app:assembleDebug"]
        if not plan["android_all"] and plan["jvm_tests"]:
            tasks.append(":app:testDebugUnitTest")
            for test in plan["jvm_tests"]:
                tasks.extend(("--tests", test))
        code = android(gradle_user_home, tasks, ci=True) if ci else android(gradle_user_home, tasks)
        if code: return code
    report("PASS", mode + " selected code checks completed. Unselected suites NOT RUN; emulator NOT RUN; functional acceptance " + plan["user_acceptance"] + ".")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=("minimal", "major", "backend", "backend-syntax", "backend-smoke", "backend-tests", "android", "android-test-apks", "android-instrumentation", "_backend-smoke", "_backend-tests"))
    parser.add_argument("--base", help="Task diff base; otherwise EVOLVE_VERIFY_BASE or merge-base with origin/main")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--part", choices=("host", "backend", "android"))
    parser.add_argument("--ci", action="store_true")
    parser.add_argument("--backend-test", action="append", help="Explicit backend module/class/method selector")
    parser.add_argument("--allow-emulator", action="store_true", help="Explicit optional diagnostic only, never required for delivery")
    parser.add_argument("--python", help="Existing backend Python; otherwise EVOLVE_VERIFY_PYTHON, local .venv, then current Python")
    parser.add_argument("--gradle-user-home", help="Existing Gradle cache; no distribution or dependency downloads")
    parser.add_argument("--tasks", nargs="+", choices=ANDROID_TASKS, help="Subset of the three permitted Android checks")
    parser.add_argument("--serial", default="emulator-5554", help="Explicit disposable emulator for android-instrumentation")
    parser.add_argument("--artifacts", type=Path, help="Device evidence parent directory")
    parser.add_argument("--api-level", type=int, default=36, help="Required emulator API")
    args = parser.parse_args()
    if args.check in ("minimal", "major"):
        try:
            return run_profile(args.check, args.base, args.head, args.part, args.ci, args.python, args.gradle_user_home)
        except SyntaxError as error:
            report("FAIL", str(error))
            return 1
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            report("BLOCKED", str(error))
            return 2
    if args.check == "backend-syntax":
        return backend_syntax()
    if args.check == "backend-smoke":
        return backend_smoke(args.python)
    if args.check == "backend-tests":
        return backend_smoke(args.python, tests=True, modules=args.backend_test)
    if args.check == "backend":
        result = backend_syntax()
        return result if result else backend_smoke(args.python)
    if args.check == "android":
        return android(args.gradle_user_home, args.tasks)
    if args.check == "android-test-apks":
        return android(args.gradle_user_home, ANDROID_TEST_TASKS)
    if args.check == "android-instrumentation":
        if not args.allow_emulator:
            report("BLOCKED", "Emulator diagnostics are disabled by default; require explicit user request and --allow-emulator.")
            return 2
        from verify_instrumentation import verify
        return verify(args.serial, args.artifacts, args.api_level)
    try:
        return _backend_smoke_child(tests=args.check == "_backend-tests")
    except Exception as exc:
        report("FAIL", "Backend smoke: {}: {}".format(type(exc).__name__, exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
