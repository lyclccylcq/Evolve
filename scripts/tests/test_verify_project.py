"""Offline checks for verification isolation and interpreter selection."""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_project as verify


@contextlib.contextmanager
def working(path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


class ParentRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="evolve-verify-tests-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.current = self.root / "current-python"
        self.current.touch()
        self.explicit = self.root / "explicit-python"
        self.explicit.touch()
        self.environment = self.root / "environment-python"
        self.environment.touch()

    def run_parent(self, explicit=None, environment=None, local=False):
        local_python = self.root / "backend" / ".venv" / "bin" / "python"
        if local:
            local_python.parent.mkdir(parents=True)
            local_python.touch()
        supplied = {
            "OPENAI_API_KEY": "fake-openai-secret",
            "EVOLVE_AI_CONFIG_KEYS": "fake-inherited-master-must-not-be-used",
            "ANTHROPIC_API_KEY": "fake-anthropic-secret",
            "CLAUDE_CONFIG_DIR": "fake-claude-config",
            "EVOLVE_DB": str(self.root / "live.db"),
            "EVOLVE_USERS": str(self.root / "live-users.json"),
            "EVOLVE_TOKEN": "fake-live-token",
            "EVOLVE_CUSTOM": "live-config",
            "PYTHONPATH": "untrusted-module-path",
            "PYTHONHOME": "untrusted-python-home",
        }
        if environment:
            supplied["EVOLVE_VERIFY_PYTHON"] = str(environment)
        captured = {}

        def child(command, **kwargs):
            captured.update(command=command, **kwargs)
            child_dir = Path(kwargs["cwd"])
            env = kwargs["env"]
            self.assertTrue(child_dir.is_dir())
            self.assertEqual(env["EVOLVE_VERIFY_CHILD_DIR"], str(child_dir))
            self.assertEqual(env["EVOLVE_DB"], str(child_dir / "owner.db"))
            self.assertEqual(env["EVOLVE_USERS"], str(child_dir / "users.json"))
            self.assertEqual(env["EVOLVE_RELEASES"], str(child_dir / "releases"))
            self.assertEqual(env["EVOLVE_TOKEN"], "offline-test-owner")
            self.assertEqual(env["PYTHON_DOTENV_DISABLED"], "1")
            self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
            self.assertEqual(env["EVOLVE_COACH_WORKER_ENABLED"], "0")
            self.assertEqual(env["EVOLVE_AI_CONFIG_KEYS"], "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
            for key in supplied:
                if key not in ("EVOLVE_DB", "EVOLVE_USERS", "EVOLVE_TOKEN", "EVOLVE_AI_CONFIG_KEYS"):
                    self.assertNotIn(key, env)
            return SimpleNamespace(returncode=0)

        with (mock.patch.object(verify, "ROOT", self.root),
              mock.patch.object(sys, "executable", str(self.current)),
              mock.patch.dict(os.environ, supplied, clear=True),
              mock.patch.object(verify.subprocess, "run", side_effect=child),
              contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(verify.backend_smoke(str(explicit) if explicit else None), 0)
        self.assertFalse(Path(captured["cwd"]).exists(), "Temporary data should be cleaned up")
        self.assertEqual(captured["command"][1], "-B")
        self.assertEqual(captured["command"][-1], "_backend-smoke")
        return captured["command"][0], local_python

    def test_explicit_python_takes_precedence_over_env_and_local(self):
        actual, _ = self.run_parent(self.explicit, self.environment, local=True)
        self.assertEqual(actual, str(self.explicit))

    def test_environment_python_takes_precedence_over_local(self):
        actual, _ = self.run_parent(environment=self.environment, local=True)
        self.assertEqual(actual, str(self.environment))

    def test_local_venv_takes_precedence_over_current_python(self):
        actual, local = self.run_parent(local=True)
        self.assertEqual(actual, str(local))

    def test_current_python_used_without_worker_venv(self):
        actual, _ = self.run_parent()
        self.assertEqual(actual, str(self.current))


class ChildIsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="evolve-verify-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.env = {
            "EVOLVE_VERIFY_CHILD_DIR": str(self.root),
            "EVOLVE_DB": str(self.root / "owner.db"),
            "EVOLVE_USERS": str(self.root / "users.json"),
            "EVOLVE_RELEASES": str(self.root / "releases"),
            "EVOLVE_TOKEN": "offline-test-owner",
        }

    def test_direct_or_misdirected_child_rejected_before_import_or_mutation(self):
        sentinel = self.root / ".env"
        sentinel.write_text("fake-live-config")
        before = {path.name: path.read_bytes() for path in self.root.iterdir()}
        for env in ({}, {**self.env, "EVOLVE_DB": str(self.root.parent / "live.db")}):
            with (self.subTest(env=env), working(self.root),
                  mock.patch.dict(os.environ, env, clear=True),
                  mock.patch.object(sys, "dont_write_bytecode", True),
                  mock.patch.object(sys, "addaudithook") as audit,
                  mock.patch.object(verify.importlib.util, "find_spec") as find,
                  mock.patch.object(verify.sqlite3, "connect") as connect,
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(verify._backend_smoke_child(), 2)
                audit.assert_not_called()
                find.assert_not_called()
                connect.assert_not_called()
        after = {path.name: path.read_bytes() for path in self.root.iterdir()}
        self.assertEqual(before, after)

    def test_worker_audit_blocks_network_dotenv_and_external_sqlite(self):
        with (working(self.root), mock.patch.dict(os.environ, self.env, clear=True),
              mock.patch.object(sys, "dont_write_bytecode", True),
              mock.patch.object(sys, "addaudithook") as audit,
              mock.patch.object(verify.importlib.util, "find_spec", return_value=None),
              contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(verify._backend_smoke_child(), 2, "Missing dependencies must be blocked")
            audit.assert_called_once()
            guard = audit.call_args.args[0]
            for event in ("socket.connect", "socket.getaddrinfo", "socket.bind"):
                with self.subTest(event=event), self.assertRaisesRegex(RuntimeError, "Network access"):
                    guard(event, ())
            with self.assertRaisesRegex(RuntimeError, "Reading .env"):
                guard("open", (str(self.root / ".env"), "r", 0))
            with self.assertRaisesRegex(RuntimeError, "SQLite access"):
                guard("sqlite3.connect", (str(self.root.parent / "live.db"),))
            guard("open", (str(self.root / "source.py"), "r", 0))
            guard("sqlite3.connect", (str(self.root / "owner.db"),))
            guard("sqlite3.connect", (":memory:",))


class DeviceCommandDispatchTests(unittest.TestCase):
    def test_test_apks_command_builds_both_application_and_runner_offline(self):
        with (mock.patch.object(sys, "argv", ["verify_project.py", "android-test-apks"]),
              mock.patch.object(verify, "android", return_value=0) as android):
            self.assertEqual(0, verify.main())
        android.assert_called_once_with(None, (":app:assembleDebug", ":app:assembleDebugAndroidTest"))

    def test_emulator_is_blocked_by_default_without_touching_device_tools(self):
        import verify_instrumentation
        with mock.patch.object(sys, "argv", ["verify_project.py", "android-instrumentation"]), \
                mock.patch.object(verify_instrumentation, "verify") as device:
            self.assertEqual(2, verify.main())
        device.assert_not_called()

    def test_instrumentation_command_propagates_selected_emulator_and_failure(self):
        import verify_instrumentation
        with (mock.patch.object(sys, "argv", ["verify_project.py", "android-instrumentation", "--allow-emulator",
                                             "--serial", "emulator-5556", "--api-level", "36",
                                             "--artifacts", "AI_WORK/test-evidence"]),
              mock.patch.object(verify_instrumentation, "verify", return_value=1) as device):
            self.assertEqual(1, verify.main())
        device.assert_called_once_with("emulator-5556", Path("AI_WORK/test-evidence"), 36)


if __name__ == "__main__":
    unittest.main()
