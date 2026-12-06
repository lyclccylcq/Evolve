"""Failure injection for emulator isolation and trustworthy instrumentation results."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_instrumentation as verify


def transcript(classes=verify.CORE_CLASSES):
    lines = []
    for i, cls in enumerate(classes, 1):
        fields = ["INSTRUMENTATION_STATUS: class=" + cls,
                  "INSTRUMENTATION_STATUS: test=case" + str(i),
                  "INSTRUMENTATION_STATUS: numtests=" + str(len(classes))]
        lines += fields + ["INSTRUMENTATION_STATUS_CODE: 1"]
        lines += fields + ["INSTRUMENTATION_STATUS_CODE: 0"]
    return "\n".join(lines + ["OK ({} tests)".format(len(classes)), "INSTRUMENTATION_CODE: -1", ""])


class TranscriptTests(unittest.TestCase):
    def test_complete_named_core_inventory_passes_without_a_fixed_count(self):
        result = verify.parse_instrumentation(transcript())
        self.assertEqual("PASS", result["status"])
        self.assertEqual(3, result["tests_completed"])
        self.assertEqual(set(verify.CORE_CLASSES), set(result["classes"]))

    def test_ok_alone_empty_suite_and_partial_stream_cannot_pass(self):
        for text in ["OK (30 tests)\nINSTRUMENTATION_CODE: -1\n",
                     "OK (0 tests)\nINSTRUMENTATION_CODE: -1\n",
                     transcript().split("OK (")[0], transcript().replace("INSTRUMENTATION_CODE: -1", "")]:
            with self.subTest(text=text[-80:]):
                self.assertEqual("FAIL", verify.parse_instrumentation(text)["status"])

    def test_skipped_assumed_failed_and_error_cases_cannot_be_hidden_by_ok(self):
        for code in [-1, -2, -3, -4]:
            with self.subTest(code=code):
                text = transcript().replace("INSTRUMENTATION_STATUS_CODE: 0", "INSTRUMENTATION_STATUS_CODE: " + str(code), 1)
                self.assertEqual("FAIL", verify.parse_instrumentation(text)["status"])

    def test_missing_required_class_wrong_count_duplicate_or_unpaired_result_fails(self):
        fixtures = [transcript(verify.CORE_CLASSES[:-1]),
                    transcript().replace("numtests=3", "numtests=30"),
                    transcript().replace("OK (3 tests)", "OK (30 tests)"),
                    transcript().replace("INSTRUMENTATION_STATUS_CODE: 1", "INSTRUMENTATION_STATUS_CODE: 0", 1),
                    transcript() + transcript(),
                    transcript().replace(verify.CORE_CLASSES[0], "com.example.evolve.ExampleInstrumentedTest")]
        for text in fixtures:
            with self.subTest(text=text[-80:]):
                self.assertEqual("FAIL", verify.parse_instrumentation(text)["status"])

    def test_process_termination_and_short_message_override_ok(self):
        for suffix in ["INSTRUMENTATION_FAILED: failed", "INSTRUMENTATION_ABORTED: stopped",
                       "INSTRUMENTATION_RESULT: shortMsg=Process crashed", "FAILURES!!!"]:
            self.assertEqual("FAIL", verify.parse_instrumentation(transcript() + suffix)["status"])

    def test_java_native_and_child_process_crashes_are_detected_without_substring_confusion(self):
        for line in ["F AndroidRuntime: Process: com.example.evolve, PID: 3",
                     "F DEBUG: Cmdline: com.example.evolve:timer",
                     "F DEBUG: >>> com.example.evolve.test <<<"]:
            self.assertTrue(verify.app_crash_lines(line))
        self.assertFalse(verify.app_crash_lines("Process: com.example.evolvex, PID: 3"))
        self.assertFalse(verify.app_crash_lines("Process: com.android.systemui, PID: 3"))


class FakeAdb:
    def __init__(self, **options):
        self.options, self.calls, self.stopped = options, [], False

    def command(self, args, **kwargs):
        self.calls.append(args)
        if args[:3] == ["shell", "am", "instrument"]:
            if self.options.get("timeout"):
                raise verify.CheckError("ADB command timed out: shell am instrument", output=b"partial synthetic result")
            return SimpleNamespace(returncode=self.options.get("instrument_exit", 0),
                                   stdout=self.options.get("output", transcript()).encode(),
                                   stderr=self.options.get("stderr", "").encode())
        if args[:3] == ["shell", "am", "force-stop"]:
            self.stopped = True
        if args[:4] == ["logcat", "-b", "crash", "-d"]:
            if self.options.get("crash_unavailable"):
                raise verify.CheckError("crash buffer unavailable")
            text = "Process: com.example.evolve, PID: 55" if self.options.get("late_crash") and self.stopped else ""
            return SimpleNamespace(returncode=0, stdout=text.encode(), stderr=b"")
        if args[:2] == ["exec-out", "screencap"]:
            data = b"bad image" if self.options.get("screenshot_failure") else b"\x89PNG\r\n\x1a\nfake-synthetic-png"
            return SimpleNamespace(returncode=0, stdout=data, stderr=b"")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    def text(self, args, **kwargs):
        self.calls.append(args)
        if args == ["get-state"]:
            if self.options.get("offline"):
                raise verify.CheckError("selected emulator unavailable")
            return "device"
        props = {"ro.kernel.qemu": self.options.get("qemu", "1"),
                 "ro.build.version.sdk": self.options.get("api", "36"),
                 "sys.boot_completed": self.options.get("boot", "1"), "ro.product.cpu.abi": "test-abi"}
        if args[:2] == ["shell", "getprop"]:
            return props[args[2]]
        if args[:3] == ["shell", "settings", "get"]:
            if args[4] == "screen_off_timeout":
                return self.options.get("screen_timeout", "null")
            return "1.0" if args[3] == "global" else "null"
        return ""


class DeviceRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="evolve-instrumentation-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for relative in verify.APK_PATHS:
            p = self.root / relative
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"synthetic APK fixture")

    def run_check(self, adb, serial="emulator-5554"):
        with (mock.patch.object(verify, "source_identity", return_value={"checkout_commit": "synthetic"}),
              contextlib.redirect_stdout(io.StringIO())):
            code = verify.verify(serial, self.root / "evidence", root=self.root, adb=adb)
        result = json.loads(next((self.root / "evidence").glob("run-*/result.json")).read_text())
        return code, result

    def test_phone_spoofed_emulator_wrong_api_unbooted_and_offline_are_refused_before_mutation(self):
        for serial, opts in [("physical-serial", {}), ("emulator-5554", {"qemu": "0"}),
                             ("emulator-5554", {"api": "35"}), ("emulator-5554", {"boot": "0"}),
                             ("emulator-5554", {"offline": True})]:
            with self.subTest(serial=serial, opts=opts), tempfile.TemporaryDirectory() as out:
                adb = FakeAdb(**opts)
                with mock.patch.object(verify, "source_identity", return_value={}), contextlib.redirect_stdout(io.StringIO()):
                    code = verify.verify(serial, Path(out), root=self.root, adb=adb)
                self.assertEqual(2, code)
                self.assertFalse(any(c[0] in ("install", "logcat", "exec-out", "pull") or
                                     c[:2] == ["shell", "pm"] for c in adb.calls))

    def test_missing_apk_blocks_without_installing_or_clearing_data(self):
        (self.root / verify.APK_PATHS[1]).unlink()
        adb = FakeAdb();code, result = self.run_check(adb)
        self.assertEqual(2, code)
        self.assertEqual("BLOCKED", result["status"])
        self.assertFalse(any(c[0] == "install" or c[:2] == ["shell", "pm"] for c in adb.calls))

    def test_success_captures_evidence_and_restores_settings(self):
        adb = FakeAdb();code, result = self.run_check(adb)
        self.assertEqual(0, code)
        self.assertTrue(result["crash_evidence_collected"])
        self.assertEqual(3, result["execution"]["tests_completed"])
        path = Path(result["artifacts"])
        self.assertTrue((path / "instrumentation.txt").is_file())
        self.assertTrue((path / "device.png").is_file())
        self.assertIn(["shell", "settings", "put", "global", "window_animation_scale", "1.0"], adb.calls)
        self.assertIn(["shell", "settings", "delete", "system", "user_rotation"], adb.calls)
        self.assertIn(["shell", "dumpsys", "battery", "reset"], adb.calls)

    def test_screen_timeout_is_bounded_and_restored_after_success_or_timeout(self):
        for previous, timeout in [("60000", False), ("null", False), ("60000", True), ("null", True)]:
            with self.subTest(previous=previous, timeout=timeout), tempfile.TemporaryDirectory() as out:
                adb = FakeAdb(screen_timeout=previous, timeout=timeout)
                with mock.patch.object(verify, "source_identity", return_value={}), contextlib.redirect_stdout(io.StringIO()):
                    code = verify.verify(artifacts=Path(out), root=self.root, adb=adb)
                self.assertEqual(1 if timeout else 0, code)
                extend = ["shell", "settings", "put", "system", "screen_off_timeout", "1800000"]
                restore = (["shell", "settings", "delete", "system", "screen_off_timeout"] if previous == "null"
                           else ["shell", "settings", "put", "system", "screen_off_timeout", previous])
                instrument_index = next(i for i, args in enumerate(adb.calls) if args[:3] == ["shell", "am", "instrument"])
                self.assertLess(adb.calls.index(extend), instrument_index)
                self.assertGreater(adb.calls.index(restore), instrument_index)
                self.assertIn("com.example.evolve.timer.RestAlarmInstrumentedTest", adb.calls[instrument_index][-2])

    def test_late_app_crash_fails_even_after_junit_ok(self):
        code, result = self.run_check(FakeAdb(late_crash=True))
        self.assertEqual(1, code)
        self.assertEqual("PASS", result["execution"]["status"])
        self.assertTrue(result["app_crashes"])
        self.assertEqual("FAIL", result["status"])

    def test_timeout_is_failure_with_partial_log_and_cleanup(self):
        adb = FakeAdb(timeout=True);code, result = self.run_check(adb)
        self.assertEqual(1, code)
        self.assertIn("timed out", " ".join(result["issues"]))
        self.assertEqual(b"partial synthetic result", (Path(result["artifacts"]) / "instrumentation.txt").read_bytes())
        self.assertIn(["shell", "dumpsys", "deviceidle", "unforce"], adb.calls)

    def test_nonzero_adb_crash_capture_failure_or_invalid_screenshot_cannot_pass(self):
        for options in [{"instrument_exit": 1}, {"crash_unavailable": True}, {"screenshot_failure": True},
                        {"stderr": "INSTRUMENTATION_FAILED: synthetic runner failure"}]:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as out:
                with mock.patch.object(verify, "source_identity", return_value={}), contextlib.redirect_stdout(io.StringIO()):
                    code = verify.verify(artifacts=Path(out), root=self.root, adb=FakeAdb(**options))
                self.assertEqual(1, code)


class SubprocessTests(unittest.TestCase):
    def test_real_adb_wrapper_timeout_preserves_bounded_partial_output(self):
        error = subprocess.TimeoutExpired(["adb"], 2, output=b"partial", stderr=b"diagnostic")
        with mock.patch.object(verify.subprocess, "run", side_effect=error):
            with self.assertRaises(verify.CheckError) as caught:
                verify.Adb("adb", "emulator-5554").command(["shell", "am", "instrument"])
        self.assertEqual(b"partialdiagnostic", caught.exception.output)


if __name__ == "__main__":
    unittest.main()
