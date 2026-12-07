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
        self.assertEqual(len(verify.CORE_CLASSES), result["tests_completed"])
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
        count = len(verify.CORE_CLASSES)
        fixtures = [transcript(verify.CORE_CLASSES[:-1]),
                    transcript(tuple(c for c in verify.CORE_CLASSES if not c.endswith('PlanReviewTest'))),
                    transcript().replace(f"numtests={count}", f"numtests={count + 1}"),
                    transcript().replace(f"OK ({count} tests)", f"OK ({count + 1} tests)"),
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

    def test_current_display_focus_never_uses_stale_last_anr_history(self):
        old = "WINDOW MANAGER LAST ANR\n  mCurrentFocus=Window{old u0 Application Not Responding: com.android.systemui}\n"
        current = "WINDOW MANAGER DISPLAY CONTENTS (dumpsys window displays)\n  mCurrentFocus=Window{new u0 com.synthetic.launcher/.Home}\n"
        footer = "WINDOW MANAGER TOKENS\n  mCurrentFocus=Window{unrelated}\n"
        self.assertEqual("Window{new u0 com.synthetic.launcher/.Home}", verify.focused_window(old + current + footer))
        self.assertEqual("unknown", verify.focused_window(old + "WINDOW MANAGER DISPLAY CONTENTS\n no focus declaration\n" + footer))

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
        self.deep_enabled = options.get("deep_enabled", "1")
        self.systemui_wait_tapped, self.instrumented = False, False
        self.preparation_runs, self.preparation_receipt = 0, None

    def command(self, args, **kwargs):
        self.calls.append(args)
        if args == ["shell", "dumpsys", "deviceidle", "enable", "deep"] and not self.options.get("ignore_deep_enable"):
            self.deep_enabled = "1"
        if args == ["shell", "dumpsys", "deviceidle", "disable", "deep"]:
            if self.options.get("deep_restore_failure"):
                raise verify.CheckError("synthetic deep-idle restoration failure")
            self.deep_enabled = "0"
        if args[:3] == ["shell", "dumpsys", "window"]:
            if self.instrumented and self.options.get("final_window_unavailable"):
                raise verify.CheckError("synthetic final window failure")
            return SimpleNamespace(returncode=0, stdout=self.window_dump().encode(), stderr=b"")
        if args[:3] == ["shell", "input", "tap"]:
            self.systemui_wait_tapped = True
        if args[:3] == ["shell", "am", "instrument"] and verify.PREPARATION_CLASS in args:
            self.preparation_runs += 1
            operation = args[args.index("evolve_ui_prepare_id") + 1]
            if self.options.get("fixture_timeout"):
                raise verify.CheckError("Startup fixture timed out", output=b"partial startup fixture")
            self.preparation_receipt = {"operation_id": operation, "process": "com.android.systemui",
                                        "resource_id": "android:id/aerr_wait", "action_count": 1, "completed": True,
                                        "node_package": "android",
                                        "focus_before": "Window{synthetic u0 Application Not Responding: com.android.systemui}",
                                        "focus_checked": "Window{synthetic u0 Application Not Responding: com.android.systemui}"}
            self.preparation_receipt.update(self.options.get("fixture_receipt_overrides", {}))
            self.systemui_wait_tapped = self.preparation_receipt.get("action_count") == 1
            return SimpleNamespace(returncode=self.options.get("fixture_exit", 0),
                                   stdout=self.options.get("fixture_output", transcript((verify.PREPARATION_CLASS,))).encode(), stderr=b"")
        if args[:3] == ["shell", "am", "instrument"]:
            self.instrumented = True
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

    def window_dump(self):
        if self.instrumented and self.options.get("late_anr"):
            return "mCurrentFocus=Window{synthetic u0 Application Not Responding: " + self.options["late_anr"] + "}"
        target = self.options.get("startup_anr")
        if self.preparation_runs and self.options.get("focus_after_fixture"):
            return "mCurrentFocus=Window{synthetic u0 Application Not Responding: " + self.options["focus_after_fixture"] + "}"
        if target and (not self.systemui_wait_tapped or self.options.get("persistent_startup_anr")):
            process = "com.android.systemui" if target == "systemui" else target
            return "mCurrentFocus=Window{synthetic u0 Application Not Responding: " + process + "}"
        if self.options.get("unknown_startup_focus"):
            return "mCurrentFocus=null"
        return "mCurrentFocus=Window{synthetic u0 com.synthetic.launcher/com.synthetic.launcher.Home}"

    def text(self, args, **kwargs):
        self.calls.append(args)
        if args[:4] == ["shell", "cmd", "package", "resolve-activity"]:
            return "com.synthetic.launcher/.Home"
        if args[:3] == ["shell", "dumpsys", "window"]:
            return self.window_dump()
        if args[:2] == ["shell", "cat"] and "/startup-ui-action-" in args[2]:
            if self.options.get("fixture_receipt_missing"):
                raise verify.CheckError("Startup fixture receipt missing")
            return self.options.get("fixture_receipt_text", json.dumps(self.preparation_receipt))
        if args == ["shell", "dumpsys", "deviceidle", "enabled", "deep"]:
            return self.deep_enabled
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
        poll = mock.patch.object(verify, "UI_POLL_SECONDS", 0)
        poll.start()
        self.addCleanup(poll.stop)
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
        self.assertEqual(len(verify.CORE_CLASSES), result["execution"]["tests_completed"])
        path = Path(result["artifacts"])
        self.assertTrue((path / "instrumentation.txt").is_file())
        self.assertTrue((path / "device.png").is_file())
        self.assertIn(["shell", "settings", "put", "global", "window_animation_scale", "1.0"], adb.calls)
        self.assertIn(["shell", "settings", "delete", "system", "user_rotation"], adb.calls)
        self.assertIn(["shell", "dumpsys", "battery", "reset"], adb.calls)

    def test_disabled_deep_idle_is_enabled_before_suite_and_restored(self):
        adb = FakeAdb(deep_enabled="0");code, result = self.run_check(adb)
        self.assertEqual(0, code)
        self.assertEqual({"original_enabled": False, "enabled_for_suite": True, "restored": True}, result["deep_idle_preparation"])
        enabled = adb.calls.index(["shell", "dumpsys", "deviceidle", "enable", "deep"])
        instrument = next(i for i,c in enumerate(adb.calls) if c[:3] == ["shell", "am", "instrument"])
        disabled = adb.calls.index(["shell", "dumpsys", "deviceidle", "disable", "deep"])
        self.assertLess(enabled, instrument);self.assertLess(instrument, disabled)
        self.assertEqual("0", adb.deep_enabled)

    def test_invalid_or_cannot_enable_deep_idle_blocks_before_business_tests(self):
        for options in [{"deep_enabled": "unknown"}, {"deep_enabled": "0", "ignore_deep_enable": True}]:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as out:
                adb = FakeAdb(**options)
                with mock.patch.object(verify, "source_identity", return_value={}), contextlib.redirect_stdout(io.StringIO()):
                    code = verify.verify(artifacts=Path(out), root=self.root, adb=adb)
                self.assertEqual(2, code)
                self.assertFalse(any(c[:3] == ["shell", "am", "instrument"] for c in adb.calls))

    def test_deep_idle_restore_failure_cannot_turn_success_green(self):
        code, result = self.run_check(FakeAdb(deep_enabled="0", deep_restore_failure=True))
        self.assertEqual(1, code)
        self.assertEqual("PASS", result["execution"]["status"])
        self.assertFalse(result["deep_idle_preparation"]["restored"])
        self.assertIn("Original deep-idle mode was not restored", result["issues"])

    def test_original_enabled_deep_idle_is_restored_after_timeout(self):
        adb = FakeAdb(timeout=True);code, result = self.run_check(adb)
        self.assertEqual(1, code)
        self.assertTrue(result["deep_idle_preparation"]["original_enabled"])
        self.assertTrue(result["deep_idle_preparation"]["restored"])
        self.assertEqual("1", adb.deep_enabled)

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

    def test_startup_fixture_is_reported_separately_before_one_business_suite(self):
        adb = FakeAdb(startup_anr="systemui")
        code, result = self.run_check(adb)
        self.assertEqual(0, code)
        state = result["ui_preparation"]
        self.assertEqual("READY", state["status"])
        self.assertEqual(1, state["systemui_wait_actions"])
        self.assertEqual(1, state["fixture_execution"]["tests_completed"])
        self.assertEqual(len(verify.CORE_CLASSES), result["execution"]["tests_completed"])
        runs = [c for c in adb.calls if c[:3] == ["shell", "am", "instrument"]]
        self.assertEqual(2, len(runs))
        self.assertIn(verify.PREPARATION_CLASS, runs[0])
        self.assertNotIn(verify.PREPARATION_CLASS, runs[1])
        self.assertFalse(any(c[:3] == ["shell", "input", "tap"] for c in adb.calls))
        path = Path(result["artifacts"])
        for name in ["startup-systemui-anr-window.txt", "startup-systemui-anr.png", "startup-fixture-action.json", "startup-fixture-instrumentation.txt"]:
            self.assertTrue((path / name).is_file(), name)

    def test_app_or_other_process_anr_is_never_acknowledged_and_no_suite_starts(self):
        for process in [verify.APP, "com.example.evolve:worker", "org.synthetic.other"]:
            with self.subTest(process=process), tempfile.TemporaryDirectory() as out:
                adb = FakeAdb(startup_anr=process)
                with mock.patch.object(verify, "source_identity", return_value={}), contextlib.redirect_stdout(io.StringIO()):
                    code = verify.verify(artifacts=Path(out), root=self.root, adb=adb)
                self.assertEqual(2, code)
                self.assertEqual(0, adb.preparation_runs)
                self.assertFalse(any(c[:3] in (["shell", "input", "tap"], ["shell", "am", "instrument"]) for c in adb.calls))

    def test_fixture_requires_its_nonce_receipt_and_actual_success(self):
        fixtures = [{"fixture_receipt_missing": True}, {"fixture_receipt_text": "bad JSON"}, {"fixture_timeout": True},
                    {"fixture_receipt_overrides": {"operation_id": "stale"}},
                    {"fixture_receipt_overrides": {"process": verify.APP}},
                    {"fixture_receipt_overrides": {"resource_id": "android:id/aerr_close"}},
                    {"fixture_receipt_overrides": {"action_count": 2}},
                    {"fixture_receipt_overrides": {"action_count": True}},
                    {"fixture_receipt_overrides": {"node_package": verify.APP}},
                    {"fixture_receipt_overrides": {"focus_before": "unknown"}},
                    {"fixture_receipt_overrides": {"focus_checked": "Window{different}"}},
                    {"fixture_output": transcript((verify.PREPARATION_CLASS, verify.PREPARATION_CLASS))},
                    {"fixture_receipt_overrides": {"completed": False}},
                    {"fixture_output": "FAILURES!!!\n"}, {"fixture_exit": 1}]
        for options in fixtures:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as out:
                adb = FakeAdb(startup_anr="systemui", **options)
                with mock.patch.object(verify, "source_identity", return_value={}), contextlib.redirect_stdout(io.StringIO()):
                    code = verify.verify(artifacts=Path(out), root=self.root, adb=adb)
                self.assertEqual(2, code)
                self.assertEqual(1, adb.preparation_runs)
                self.assertFalse(adb.instrumented)

    def test_app_anr_after_startup_fixture_still_blocks_business_execution(self):
        adb = FakeAdb(startup_anr="systemui", focus_after_fixture=verify.APP)
        code, result = self.run_check(adb)
        self.assertEqual(2, code)
        self.assertEqual("BLOCKED", result["ui_preparation"]["status"])
        self.assertEqual(1, adb.preparation_runs)
        self.assertFalse(adb.instrumented)

    def test_persistent_systemui_anr_and_unknown_focus_never_start_or_retry_a_suite(self):
        for options in [{"startup_anr": "systemui", "persistent_startup_anr": True}, {"unknown_startup_focus": True}]:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as out:
                adb = FakeAdb(**options)
                with mock.patch.object(verify, "source_identity", return_value={}), contextlib.redirect_stdout(io.StringIO()):
                    code = verify.verify(artifacts=Path(out), root=self.root, adb=adb)
                self.assertEqual(2, code)
                self.assertLessEqual(adb.preparation_runs, 1)
                self.assertFalse(adb.instrumented)

    def test_startup_deadline_blocks_without_any_dialog_action_or_suite(self):
        adb = FakeAdb(startup_anr="systemui")
        with mock.patch.object(verify.time, "monotonic", side_effect=[0, 100]):
            code, result = self.run_check(adb)
        self.assertEqual(2, code)
        self.assertIn("deadline", " ".join(result["issues"]))
        self.assertFalse(any(c[:3] in (["shell", "input", "tap"], ["shell", "am", "instrument"]) for c in adb.calls))

    def test_post_suite_anr_fails_despite_junit_ok_and_is_never_acknowledged(self):
        options_list = [{"late_anr": verify.APP}, {"late_anr": "com.android.systemui"},
                        {"startup_anr": "systemui", "late_anr": "com.android.systemui"}]
        for options in options_list:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as out:
                adb = FakeAdb(**options)
                with mock.patch.object(verify, "source_identity", return_value={}), contextlib.redirect_stdout(io.StringIO()):
                    code = verify.verify(artifacts=Path(out), root=self.root, adb=adb)
                result = json.loads(next(Path(out).glob("run-*/result.json")).read_text())
                self.assertEqual(1, code)
                self.assertEqual("PASS", result["execution"]["status"])
                self.assertEqual("FAIL", result["status"])
                self.assertIn("ANR window remains", " ".join(result["issues"]))
                self.assertEqual(1 if options.get("startup_anr") else 0, adb.preparation_runs)
                self.assertEqual(1, sum(c[:3] == ["shell", "am", "instrument"] and verify.PREPARATION_CLASS not in c for c in adb.calls))

    def test_unavailable_post_suite_window_evidence_cannot_turn_green(self):
        code, result = self.run_check(FakeAdb(final_window_unavailable=True))
        self.assertEqual(1, code)
        self.assertEqual("PASS", result["execution"]["status"])
        self.assertIn("Post-suite window state was unavailable", result["issues"])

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
