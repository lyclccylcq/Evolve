#!/usr/bin/env python3
"""Run Evolve's synthetic core suite on an explicitly selected isolated emulator.

Never selects a phone, starts an emulator, downloads dependencies or contacts AI.
Exit codes: 0 passed, 1 failed, 2 unavailable environment.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
APP = "com.example.evolve"
TEST_APP = APP + ".test"
RUNNER = TEST_APP + "/androidx.test.runner.AndroidJUnitRunner"
CORE_CLASSES = (
    APP + ".ui.AccountOnboardingTest",
    APP + ".ui.MealPhotoTest",
    APP + ".ui.PlanReviewTest",
    APP + ".timer.RestAlarmInstrumentedTest",
)
APK_PATHS = (
    "app/build/outputs/apk/debug/app-debug.apk",
    "app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk",
)
OUTPUT_LIMIT = 8 * 1024 * 1024


class CheckError(Exception):
    def __init__(self, message, blocked=False, output=b""):
        super().__init__(message)
        self.blocked = blocked
        self.output = output


def parse_instrumentation(output, classes=CORE_CLASSES):
    """Require completed identities, a consistent inventory and a final result."""
    fields, started, finished, totals, cases, issues = {}, set(), set(), set(), [], []
    for raw in output.splitlines():
        line = raw.strip()
        field = re.fullmatch(r"INSTRUMENTATION_STATUS: ([A-Za-z0-9_]+)=(.*)", line)
        if field:
            fields[field[1]] = field[2]
            continue
        code = re.fullmatch(r"INSTRUMENTATION_STATUS_CODE: (-?\d+)", line)
        if not code:
            continue
        status = int(code[1])
        identity = (fields.get("class", ""), fields.get("test", ""))
        if "numtests" in fields:
            try:
                totals.add(int(fields["numtests"]))
            except ValueError:
                issues.append("Invalid reported test inventory")
        if status not in (0, 1):
            issues.append("Failed, skipped or unsupported test status {}: {}#{}".format(status, *identity))
        elif not all(identity):
            issues.append("Test event has no class/method identity")
        elif status == 1:
            if identity in started:
                issues.append("Duplicate test start: {}#{}".format(*identity))
            started.add(identity)
        else:
            if identity not in started or identity in finished:
                issues.append("Missing start or duplicate completion: {}#{}".format(*identity))
            finished.add(identity)
            cases.append({"class": identity[0], "name": identity[1], "status": "PASS"})
        fields = {}
    summaries = re.findall(r"^OK \((\d+) tests?\)\s*$", output, re.MULTILINE)
    overall = re.findall(r"^INSTRUMENTATION_CODE: (-?\d+)\s*$", output, re.MULTILINE)
    count = len(finished)
    if count == 0 or started != finished:
        issues.append("Empty or incomplete test execution")
    if totals != {count}:
        issues.append("Reported inventory does not match completed tests")
    if summaries != [str(count)] or overall != ["-1"]:
        issues.append("Missing or inconsistent final instrumentation result")
    if {identity[0] for identity in finished} != set(classes):
        issues.append("Required core classes were not all executed, or unexpected classes ran")
    if re.search(r"INSTRUMENTATION_(?:FAILED|ABORTED)|INSTRUMENTATION_RESULT: shortMsg=|FAILURES!!!|Process crashed", output):
        issues.append("Instrumentation reported failure or process termination")
    return {"status": "FAIL" if issues else "PASS", "tests_completed": count,
            "classes": sorted({c[0] for c in finished}), "cases": cases, "issues": issues}


def app_crash_lines(output):
    package = re.escape(APP) + r"(?:[.:][A-Za-z0-9_.]+)?(?=[\s,<]|$)"
    return [line for line in output.splitlines()
            if re.search(r"(?:Process:|Cmdline:|>>>)\s*" + package, line)]


class Adb:
    def __init__(self, executable, serial):
        self.executable, self.serial = str(executable), serial

    def command(self, args, timeout=30, check=True):
        try:
            result = subprocess.run([self.executable, "-s", self.serial, *args],
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise CheckError("ADB command timed out: " + " ".join(args[:3]),
                             output=((error.stdout or b"") + (error.stderr or b""))[:OUTPUT_LIMIT]) from error
        except OSError as error:
            raise CheckError("ADB is unavailable", blocked=True) from error
        if len(result.stdout) + len(result.stderr) > OUTPUT_LIMIT:
            raise CheckError("ADB output exceeded the bounded evidence size")
        if check and result.returncode:
            raise CheckError("ADB command failed: " + " ".join(args[:3]))
        return result

    def text(self, args, **kwargs):
        return self.command(args, **kwargs).stdout.decode("utf-8", errors="replace").strip()


def find_adb():
    homes = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT")]
    if sys.platform == "darwin":
        homes.append(str(Path.home() / "Library/Android/sdk"))
    for home in homes:
        path = Path(home).expanduser() / "platform-tools/adb" if home else None
        if path and path.is_file():
            return path
    return shutil.which("adb")


def device_guard(adb, serial, expected_api):
    # Finish every read-only preflight before installation, clearing logs or prefs.
    if not re.fullmatch(r"emulator-\d+", serial):
        raise CheckError("Only an explicitly selected isolated emulator is supported", blocked=True)
    if adb.text(["get-state"]) != "device":
        raise CheckError("Selected emulator is unavailable", blocked=True)
    if adb.text(["shell", "getprop", "ro.kernel.qemu"]) != "1":
        raise CheckError("Selected target is not an emulator", blocked=True)
    api = adb.text(["shell", "getprop", "ro.build.version.sdk"])
    if api != str(expected_api):
        raise CheckError("Emulator API does not match the requested API", blocked=True)
    if adb.text(["shell", "getprop", "sys.boot_completed"]) != "1":
        raise CheckError("Emulator boot has not completed", blocked=True)
    return {"serial": serial, "api": int(api), "emulator": True,
            "abi": adb.text(["shell", "getprop", "ro.product.cpu.abi"])}


def source_identity(root):
    def git(*args):
        try:
            return subprocess.check_output(["git", *args], cwd=root, text=True,
                                           stderr=subprocess.DEVNULL, timeout=10).strip()
        except (OSError, subprocess.SubprocessError):
            return "unknown"
    return {"checkout_commit": git("rev-parse", "HEAD"),
            "tracked_dirty": git("status", "--porcelain", "--untracked-files=no") != "",
            "github_sha": os.environ.get("GITHUB_SHA", ""),
            "github_run_id": os.environ.get("GITHUB_RUN_ID", "")}


def verify(serial="emulator-5554", artifacts=None, api_level=36, *, root=ROOT, adb=None):
    base = Path(artifacts or root / "AI_WORK/instrumentation").resolve()
    directory = base / ("run-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    directory.mkdir(parents=True)
    result = {"status": "BLOCKED", "source": source_identity(root), "requested_api": api_level,
              "requested_classes": list(CORE_CLASSES), "artifacts": str(directory),
              "issues": [], "diagnostic_warnings": []}
    restore, prepared, execution, crash_collected = [], False, None, False
    instrument_started = False
    original_deep_idle = None
    try:
        executable = find_adb() if adb is None else None
        if adb is None:
            if not executable:
                raise CheckError("Android platform-tools/adb is unavailable", blocked=True)
            adb = Adb(executable, serial)
        try:
            result["device"] = device_guard(adb, serial, api_level)
        except CheckError as error:
            raise CheckError(str(error), blocked=True) from error
        apks = [root / p for p in APK_PATHS]
        if any(not p.is_file() or p.stat().st_size == 0 for p in apks):
            raise CheckError("Build both debug and androidTest APKs before running device checks", blocked=True)
        result["apks"] = [{"file": p.name, "size": p.stat().st_size,
                           "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in apks]
        prepared = True
        for apk in apks:
            adb.command(["install", "-r", "-t", str(apk)], timeout=90)
        # This verifier is deliberately restricted to a disposable synthetic emulator.
        adb.command(["shell", "pm", "clear", APP])
        if api_level >= 33:
            adb.command(["shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS"])
        original_deep_idle = adb.text(["shell", "dumpsys", "deviceidle", "enabled", "deep"])
        if original_deep_idle not in ("0", "1"):
            raise CheckError("Cannot determine deep-idle mode on the isolated emulator", blocked=True)
        result["deep_idle_preparation"] = {"original_enabled": original_deep_idle == "1",
                                           "enabled_for_suite": False, "restored": False}
        if original_deep_idle == "0":
            adb.command(["shell", "dumpsys", "deviceidle", "enable", "deep"])
        if adb.text(["shell", "dumpsys", "deviceidle", "enabled", "deep"]) != "1":
            raise CheckError("Deep-idle mode could not be enabled; business tests not started", blocked=True)
        result["deep_idle_preparation"]["enabled_for_suite"] = True
        for namespace, name, value in [("global", n, "0") for n in
                ("window_animation_scale", "transition_animation_scale", "animator_duration_scale")] + [
                ("system", "accelerometer_rotation", "0"), ("system", "user_rotation", "0")]:
            previous = adb.text(["shell", "settings", "get", namespace, name])
            restore.append((namespace, name, previous))
            adb.command(["shell", "settings", "put", namespace, name, value])
        adb.command(["shell", "input", "keyevent", "KEYCODE_WAKEUP"])
        adb.command(["shell", "wm", "dismiss-keyguard"])
        adb.command(["logcat", "-b", "crash", "-c"])
        instrument_started = True
        run = adb.command(["shell", "am", "instrument", "-w", "-r", "-e", "class",
                           ",".join(CORE_CLASSES), RUNNER], timeout=600, check=False)
        output = (run.stdout + b"\n" + run.stderr).decode("utf-8", errors="replace")
        (directory / "instrumentation.txt").write_bytes(run.stdout + run.stderr)
        execution = parse_instrumentation(output)
        result["execution"] = execution
        result["issues"].extend(execution["issues"])
        if run.returncode:
            result["issues"].append("ADB instrumentation exited with a failure status")
        result["status"] = "FAIL" if result["issues"] else "PASS"
    except CheckError as error:
        result["status"] = "BLOCKED" if error.blocked else "FAIL"
        result["issues"].append(str(error))
        if instrument_started and error.output:
            (directory / "instrumentation.txt").write_bytes(error.output)
    except Exception as error:
        # Exception strings from unknown subprocess/test outputs are not echoed.
        result["status"] = "FAIL"
        result["issues"].append("Unexpected verifier error: " + type(error).__name__)
    finally:
        if prepared:
            def evidence(name, command, binary=False):
                try:
                    data = adb.command(command).stdout
                    (directory / name).write_bytes(data)
                    return data if binary else data.decode("utf-8", errors="replace")
                except CheckError as error:
                    result["diagnostic_warnings"].append(name + ": " + str(error))
                    return None
            evidence("logcat.txt", ["logcat", "-d", "-t", "4000", "-v", "threadtime"])
            screenshot = evidence("device.png", ["exec-out", "screencap", "-p"], binary=True)
            if not screenshot or not screenshot.startswith(b"\x89PNG\r\n\x1a\n"):
                result["issues"].append("Diagnostic screenshot could not be collected")
            try:
                adb.command(["pull", "/sdcard/Android/data/" + APP + "/files/photo-test-evidence",
                             str(directory / "photo-test-evidence")])
            except CheckError:
                result["diagnostic_warnings"].append("Photo UI evidence unavailable; inspect device.png and test output")
            # Stop a timed-out instrumentation before restoring global emulator state.
            cleanup = [["shell", "am", "force-stop", TEST_APP], ["shell", "am", "force-stop", APP],
                       ["shell", "dumpsys", "deviceidle", "unforce"], ["shell", "dumpsys", "battery", "reset"],
                       ["shell", "input", "keyevent", "KEYCODE_WAKEUP"]]
            if original_deep_idle in ("0", "1"):
                cleanup.append(["shell", "dumpsys", "deviceidle",
                                "enable" if original_deep_idle == "1" else "disable", "deep"])
            for namespace, name, previous in reversed(restore):
                cleanup.append(["shell", "settings", "delete", namespace, name] if previous == "null"
                               else ["shell", "settings", "put", namespace, name, previous])
            for command in cleanup:
                try:
                    adb.command(command)
                except CheckError:
                    result["issues"].append("Emulator state cleanup failed: " + " ".join(command[:4]))
            if original_deep_idle in ("0", "1"):
                try:
                    restored = adb.text(["shell", "dumpsys", "deviceidle", "enabled", "deep"]) == original_deep_idle
                    result["deep_idle_preparation"]["restored"] = restored
                    if not restored:
                        result["issues"].append("Original deep-idle mode was not restored")
                except CheckError:
                    result["issues"].append("Deep-idle mode restoration could not be verified")
            crash = evidence("crash.txt", ["logcat", "-b", "crash", "-d", "-v", "threadtime"])
            if crash is not None:
                crash_collected = True
                result["app_crashes"] = app_crash_lines(crash)
                if result["app_crashes"]:
                    result["issues"].append("Application process crashed during the suite")
            if not crash_collected:
                result["issues"].append("Crash evidence was unavailable; success cannot be established")
        if result["status"] == "PASS" and result["issues"]:
            result["status"] = "FAIL"
        result["crash_evidence_collected"] = crash_collected
        result["finished_at"] = datetime.now(timezone.utc).isoformat()
        (directory / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"status": result["status"], "tests_completed":
                          execution["tests_completed"] if execution else 0, "artifacts": str(directory),
                          "issues": result["issues"]}, ensure_ascii=False), flush=True)
    return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}[result["status"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", default="emulator-5554", help="Explicit disposable emulator serial; phones are refused")
    parser.add_argument("--artifacts", type=Path, help="Parent directory for a fresh evidence run")
    parser.add_argument("--api-level", type=int, default=36)
    args = parser.parse_args()
    return verify(args.serial, args.artifacts, args.api_level)


if __name__ == "__main__":
    sys.exit(main())
