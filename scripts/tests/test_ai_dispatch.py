"""Offline dispatcher tests: quota checkpoints, exact sessions and trusted execution."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai_dispatch as dispatch
from test_ai_workflow import TASK, spec


class AuthAndConfigTests(unittest.TestCase):
    def auth_capabilities(self, auth):
        help_raw = b"--safe-mode --json-schema --permission-prompts --tools --allowedTools --session-id --resume"
        responses = [(0, help_raw, b""), (0, json.dumps(auth).encode(), b""), (0, b"Claude Test", b"")]
        with mock.patch.object(dispatch.shutil, "which", return_value="/tmp/fake-claude"), \
                mock.patch.object(dispatch, "run", side_effect=responses):
            return dispatch.capabilities()

    def test_subscription_oauth_is_accepted_without_guessing_quota(self):
        for method in ("oauth", "oauth_token"):
            with self.subTest(method=method):
                result = self.auth_capabilities({"loggedIn": True, "authMethod": method, "apiProvider": "firstParty"})
                self.assertTrue(result["logged_in"])
                self.assertIsNone(result["claude_usage_remaining_percent"])

    def test_api_or_external_provider_cannot_consume_alternative_billing(self):
        for method, provider in (("api_key", "firstParty"), ("oauth", "bedrock")):
            with self.subTest(method=method, provider=provider), \
                    self.assertRaisesRegex(dispatch.DispatchError, "subscription OAuth"):
                self.auth_capabilities({"loggedIn": True, "authMethod": method, "apiProvider": provider})

    def test_credentials_are_removed_from_child_environment(self):
        environment = {"PATH": "/bin", "HOME": "/tmp/example", "OPENAI_API_KEY": "example",
                       "ANTHROPIC_API_KEY": "example", "CLAUDE_CODE_OAUTH_TOKEN": "example",
                       "AWS_PROFILE": "example", "GIT_CONFIG_COUNT": "1", "GIT_DIR": "/tmp/elsewhere"}
        with mock.patch.dict(os.environ, environment, clear=True):
            cleaned = dispatch.clean_env()
        self.assertEqual(cleaned, {"PATH": "/bin", "HOME": "/tmp/example"})

    def test_frozen_spec_cannot_inject_unapproved_shell_check(self):
        with tempfile.TemporaryDirectory(prefix="evolve-check-map-") as temporary:
            location = Path(temporary)
            workspace = location / "worktree"
            target = workspace / TASK
            target.parent.mkdir(parents=True)
            value = spec()
            value["checks"][0]["command"] = "git diff --check; arbitrary-command"
            raw = json.dumps(value).encode()
            target.write_bytes(raw)
            (location / "spec.json").write_bytes(raw)
            (location / "config.json").write_text(json.dumps({"schema_version": 1,
                "allowed_checks": {"git diff --check": ["git", "diff", "--check"]}}))
            with self.assertRaisesRegex(dispatch.DispatchError, "not in trusted"):
                dispatch.frozen({"run_dir": temporary, "workspace": str(workspace), "task_path": TASK})

    def test_unrecorded_merge_authorization_is_rejected(self):
        with mock.patch.object(dispatch, "frozen", return_value=(spec(), {"completion_policy": {"merge_authorized": False}})):
            with self.assertRaisesRegex(dispatch.DispatchError, "merging is not authorized"):
                dispatch.completion_policy({})


class QuotaCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="evolve-checkpoint-")
        self.addCleanup(self.temp.cleanup)
        location = Path(self.temp.name)
        worker = location / "worktree"
        worker.mkdir()
        (worker / "unfinished.txt").write_text("preserve this work")
        self.state = {"run_dir": str(location), "workspace": str(worker), "head_sha": "a" * 40,
                      "session_id": "12345678-1234-1234-1234-123456789abc", "session_started": False,
                      "claude_path": "/tmp/fake-claude", "round": 0, "max_rounds": 3,
                      "max_turns": 30, "timeout": 900, "task_path": TASK, "status": "RUNNING"}
        self.config = {"allowed_checks": {"git diff --check": ["git", "diff", "--check"]}}

    @contextlib.contextmanager
    def model_call(self, response=None, side_effect=None):
        with mock.patch.object(dispatch, "frozen", return_value=(spec(), self.config)), \
                mock.patch.object(dispatch, "current") as current, \
                mock.patch.object(dispatch, "changed", return_value=["unfinished.txt"]) as changed, \
                mock.patch.object(dispatch, "run", return_value=response, side_effect=side_effect) as run:
            yield run, current, changed

    def test_rejected_quota_stops_after_one_call_and_preserves_checkpoint(self):
        raw = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 123}}).encode()
        with self.model_call((1, raw, b"")) as (run, _, _):
            result = dispatch.implement(self.state, "Repair all review findings")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(result["status"], "PAUSED_LIMIT")
        self.assertEqual(result["round"], 1)
        self.assertEqual(result["pending_feedback"], "Repair all review findings")
        self.assertEqual(result["checkpoint"]["session_id"], self.state["session_id"])
        self.assertEqual((Path(self.state["workspace"]) / "unfinished.txt").read_text(), "preserve this work")
        self.assertTrue((Path(self.temp.name) / "round-1/claude.json").is_file())
        self.assertIn("--session-id", run.call_args.args[0])
        self.assertNotIn("--continue", run.call_args.args[0])

    def test_interruption_preserves_partial_logs_instead_of_retrying(self):
        interruption = dispatch.ProcessInterrupted("timed out", b"partial output", b"partial error")
        with self.model_call(side_effect=interruption) as (run, _, _):
            result = dispatch.implement(self.state)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(result["status"], "PAUSED_INTERRUPTED")
        self.assertEqual((Path(self.temp.name) / "round-1/claude.json").read_bytes(), b"partial output")
        self.assertEqual((Path(self.temp.name) / "round-1/claude.stderr").read_bytes(), b"partial error")

    def test_resume_targets_same_session_and_rechecks_preserved_scope(self):
        self.state.update(status="PAUSED_LIMIT", round=1, session_started=True, pending_feedback="Repair previous findings")
        raw = json.dumps({"type": "result", "is_error": True, "error": {"type": "rate_limit_error"}}).encode()
        caps = {"claude_path": self.state["claude_path"]}
        with self.model_call((1, raw, b"")) as (run, current, changed), \
                mock.patch.object(dispatch, "capabilities", return_value=caps) as capabilities:
            result = dispatch.resume(self.state, SimpleNamespace(additional_rounds=0))
        self.assertEqual(result["status"], "PAUSED_LIMIT")
        argv = run.call_args.args[0]
        self.assertEqual(argv[argv.index("--resume") + 1], self.state["session_id"])
        self.assertNotIn("--continue", argv)
        self.assertNotIn("--session-id", argv)
        capabilities.assert_called_once()
        changed.assert_called_once()
        self.assertGreaterEqual(current.call_count, 2)
        self.assertIn("Repair previous findings", result["pending_feedback"])

    def test_exhausted_attempt_budget_requires_explicit_bounded_extension(self):
        self.state.update(status="PAUSED_LIMIT", round=3, session_started=True)
        with self.model_call((1, b"", b"")) as (run, _, _), \
                mock.patch.object(dispatch, "capabilities", return_value={"claude_path": self.state["claude_path"]}):
            with self.assertRaisesRegex(dispatch.DispatchError, "attempt budget exhausted"):
                dispatch.resume(self.state, SimpleNamespace(additional_rounds=0))
            run.assert_not_called()
            with self.assertRaisesRegex(dispatch.DispatchError, "10 total"):
                dispatch.resume(self.state, SimpleNamespace(additional_rounds=8))

    def test_resume_preflight_failure_keeps_recoverable_pause(self):
        for status in ("PAUSED_LIMIT", "PAUSED_INTERRUPTED", "PAUSED_ENVIRONMENT"):
            with self.subTest(status=status):
                self.state.update(status=status, checkpoint={"session_id": self.state["session_id"]})
                checkpoint = dict(self.state["checkpoint"])
                with mock.patch.object(dispatch, "load_state", return_value=self.state), \
                        mock.patch.object(dispatch, "resume", side_effect=dispatch.DispatchError("temporary auth failure")):
                    result = dispatch.operate(SimpleNamespace(command="resume", run=self.temp.name))
                self.assertEqual(result["status"], status)
                self.assertEqual(result["checkpoint"], checkpoint)
                self.assertEqual(result["resume_error"], "temporary auth failure")

    def test_rate_limit_warning_is_not_treated_as_rejection(self):
        event = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed_warning", "utilization": 0.9}}
        self.assertIsNone(dispatch.quota_limit([event], json.dumps(event).encode()))

    def test_error_message_is_detected_in_jsonl_and_stderr(self):
        raw = b'{"type":"system","subtype":"init"}\n{"type":"result","is_error":true,"error":{"type":"rate_limit_error"}}\n'
        result, events = dispatch.decode_claude_output(raw)
        self.assertTrue(result["is_error"])
        self.assertIsNotNone(dispatch.quota_limit(events, raw))
        self.assertIsNotNone(dispatch.quota_limit([], stderr=b"You've hit your limit; resets later"))

    def test_successful_description_of_rate_limit_fix_is_not_a_quota_error(self):
        event = {"type": "result", "is_error": False,
                 "structured_output": {"summary": "Handled usage limit exceeded errors in the parser"}}
        self.assertIsNone(dispatch.quota_limit([event], json.dumps(event).encode()))


class ManualBudgetTests(unittest.TestCase):
    def test_snapshots_require_timezone_and_do_not_reset_themselves(self):
        with tempfile.TemporaryDirectory(prefix="evolve-budget-") as temporary, \
                mock.patch.object(dispatch, "root", return_value=Path(temporary)):
            args = SimpleNamespace(provider="claude", remaining_percent=0, resets_at="2000-01-01T00:00:00+11:00")
            recorded = dispatch.budget(args)
            row = recorded["providers"]["claude"]
            self.assertTrue(row["reported_reset_has_passed"])
            self.assertFalse(row["live_quota_known"])
            self.assertEqual(row["remaining_percent"], 0)
            self.assertEqual(dispatch.budget(SimpleNamespace())["providers"]["claude"]["remaining_percent"], 0)
            with self.assertRaisesRegex(dispatch.DispatchError, "timezone"):
                dispatch.budget(SimpleNamespace(provider="codex", remaining_percent=50, resets_at="2026-10-29T12:00:00"))
            with self.assertRaisesRegex(dispatch.DispatchError, "0 to 100"):
                dispatch.budget(SimpleNamespace(provider="codex", remaining_percent=101, resets_at="2026-10-29T12:00:00+11:00"))
            self.assertEqual((Path(temporary) / ".ai-workflow/budget.json").stat().st_mode & 0o777, 0o600)


class LocalPipelineTests(unittest.TestCase):
    """Exercise real temp worktrees/checks/packets with a fake executable, never a model."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="evolve-pipeline-")
        self.addCleanup(self.temp.cleanup)
        self.location = Path(self.temp.name).resolve()
        self.repo = self.location / "checkout"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Workflow Test")
        self.git("config", "user.email", "test@example.invalid")
        self.write(".gitignore", ".ai-workflow/\n__pycache__/\n")
        self.write("CLAUDE.md", "Implement only the scoped task; the host owns all checks.\n")
        source = Path(dispatch.__file__).resolve().parent
        for path in source.rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                target = self.repo / "scripts" / path.relative_to(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        self.write("docs/ai/templates/task.spec.json", json.dumps(spec()))
        self.write("scripts/ai_dispatch_config.json", json.dumps({
            "schema_version": 1,
            "allowed_checks": {"python3 verify_value.py": [sys.executable, "verify_value.py"]},
            "completion_policy": {"merge_authorized": False},
        }))
        self.write("src/value.py", "def value():\n    return 1\n")
        self.write("verify_value.py", "import os\nfrom src.value import value\nassert value() in (2, 3)\n"
                   "print('VERIFIED_VALUE', value())\nprint('VERIFY_PYTHON', os.environ['EVOLVE_VERIFY_PYTHON'])\n")
        self.git("add", ".")
        self.git("commit", "-qm", "Workflow baseline")
        self.base = self.git("rev-parse", "HEAD")
        task = spec()
        task["checks"][0]["command"] = "python3 verify_value.py"
        self.write(TASK, json.dumps(task))
        self.calls = self.location / "calls.jsonl"
        self.fake = self.location / "fake-claude"
        self.fake.write_text("#!" + sys.executable + "\n" +
            "import json, pathlib, sys\n"
            "args = sys.argv[1:]\n"
            "flag = '--resume' if '--resume' in args else '--session-id'\n"
            "session = args[args.index(flag) + 1]\n"
            "value = 3 if flag == '--resume' else 2\n"
            "pathlib.Path('src/value.py').write_text('def value():\\n    return ' + str(value) + '\\n')\n"
            "with pathlib.Path(" + repr(str(self.calls)) + ").open('a') as output:\n"
            "    output.write(json.dumps({'args': args, 'session': session}) + '\\n')\n"
            "print(json.dumps({'type': 'result', 'session_id': session, 'is_error': False, 'structured_output': {"
            "'status': 'COMPLETED', 'summary': 'Changed the value', 'acceptance': [{"
            "'id': 'AC-1', 'status': 'PASS', 'evidence': 'src/value.py:2 returns the requested value'}], 'risks': []}}))\n")
        self.fake.chmod(0o700)
        self.caps = {"claude_path": str(self.fake), "claude_version": "Offline test fake"}

    def write(self, name, text):
        target = self.repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def git(self, *args):
        return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=self.repo,
                              capture_output=True, text=True, check=True).stdout.strip()

    def start(self, max_rounds=3):
        with dispatch.working(self.repo), mock.patch.object(dispatch, "capabilities", return_value=self.caps), \
                mock.patch.dict(os.environ, {"EVOLVE_VERIFY_PYTHON": sys.executable}):
            return dispatch.start(SimpleNamespace(task=TASK, base=self.base, max_rounds=max_rounds, max_turns=30, timeout=20))

    def review(self, state, verdict):
        manifest_raw = (Path(state["packet_dir"]) / "manifest.json").read_bytes()
        manifest = json.loads(manifest_raw)
        review = {field: manifest[field] for field in ("schema_version", "task_id", "spec_version", "head_sha", "base_sha", "spec_sha256")}
        review.update(manifest_sha256=dispatch.workflow.digest(manifest_raw), verdict=verdict,
                      reviewed_by="Offline integration reviewer", acceptance=[{
                          "id": "AC-1", "status": "PASS" if verdict == "PASS" else "FAIL",
                          "evidence": "Reviewed exact implementation and host check log"}],
                      findings=[] if verdict == "PASS" else ["Change the requested return value to 3"])
        filename = Path(state["run_dir"]) / ("review-input-" + str(state["round"]) + ".json")
        filename.write_text(json.dumps(review))
        with dispatch.working(self.repo):
            return dispatch.apply_review(state, SimpleNamespace(review=str(filename)))

    def test_start_edits_only_worker_checks_and_accepts_bound_review(self):
        state = self.start()
        self.assertEqual(state["status"], "AWAITING_REVIEW", state.get("reason"))
        self.assertEqual((self.repo / "src/value.py").read_text(), "def value():\n    return 1\n")
        self.assertTrue(state["controller_changes_excluded"])
        report = json.loads(Path(state["report_path"]).read_bytes())
        self.assertEqual(report["checks"][0]["status"], "PASS")
        log = Path(state["check_artifacts"][0]["path"]).read_text()
        self.assertIn("VERIFIED_VALUE 2", log)
        self.assertIn(sys.executable, log)
        with dispatch.working(self.repo):
            self.assertEqual(dispatch.load_state(state["run_dir"])["head_sha"], state["head_sha"])
        self.assertEqual(self.review(state, "PASS")["status"], "READY_TO_PUBLISH")

    def test_revise_reuses_exact_session_and_rebuilds_evidence(self):
        state = self.start()
        self.assertEqual(state["status"], "AWAITING_REVIEW", state.get("reason"))
        previous_head, previous_packet = state["head_sha"], state["packet_dir"]
        state = self.review(state, "REVISE")
        self.assertEqual(state["status"], "AWAITING_REVIEW", state.get("reason"))
        self.assertNotEqual(state["head_sha"], previous_head)
        self.assertNotEqual(state["packet_dir"], previous_packet)
        self.assertEqual(state["round"], 2)
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["session"], calls[1]["session"])
        self.assertIn("--session-id", calls[0]["args"])
        self.assertIn("--resume", calls[1]["args"])
        self.assertNotIn("--continue", calls[1]["args"])
        self.assertEqual(self.review(state, "PASS")["status"], "READY_TO_PUBLISH")

    def test_environment_block_resumes_host_checks_without_another_model_round(self):
        marker = self.location / "host-environment-ready"
        self.write("scripts/verify_project.py", "import pathlib, sys\n"
                   "ready = pathlib.Path(" + repr(str(marker)) + ").is_file()\n"
                   "print('[PASS] Host ready' if ready else '[BLOCKED] Host dependency unavailable')\n"
                   "sys.exit(0 if ready else 2)\n")
        command = "python3 scripts/verify_project.py backend-smoke"
        self.write("scripts/ai_dispatch_config.json", json.dumps({"schema_version": 1,
            "allowed_checks": {command: [sys.executable, "scripts/verify_project.py", "backend-smoke"]},
            "completion_policy": {"merge_authorized": False}}))
        task = spec()
        task["checks"][0]["command"] = command
        self.write(TASK, json.dumps(task))
        self.git("add", ".")
        self.git("commit", "-qm", "Trusted environment-blocking verifier")
        self.base = self.git("rev-parse", "HEAD")

        state = self.start(max_rounds=1)
        self.assertEqual(state["status"], "PAUSED_ENVIRONMENT", state.get("reason"))
        self.assertEqual(state["round"], 1)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        self.assertEqual((Path(state["workspace"]) / "src/value.py").read_text(), "def value():\n    return 2\n")
        checkpoint = dict(state["checkpoint"])

        # Failed resume preflight must leave the environment checkpoint recoverable.
        with dispatch.working(self.repo), \
                mock.patch.object(dispatch, "current", side_effect=dispatch.DispatchError("host prerequisite still unavailable")):
            paused = dispatch.operate(SimpleNamespace(command="resume", run=state["run_dir"], additional_rounds=0))
        self.assertEqual(paused["status"], "PAUSED_ENVIRONMENT")
        self.assertEqual(paused["checkpoint"], checkpoint)
        self.assertIn("prerequisite", paused["resume_error"])
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)

        marker.touch()
        with dispatch.working(self.repo), mock.patch.object(dispatch, "capabilities") as capabilities:
            resumed = dispatch.operate(SimpleNamespace(command="resume", run=state["run_dir"], additional_rounds=0))
        self.assertEqual(resumed["status"], "AWAITING_REVIEW", resumed.get("reason"))
        self.assertEqual(resumed["round"], 1)
        self.assertEqual(resumed["max_rounds"], 1)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        capabilities.assert_not_called()
        report = json.loads(Path(resumed["report_path"]).read_bytes())
        self.assertEqual(report["checks"][0]["status"], "PASS")
        self.assertEqual(self.review(resumed, "PASS")["status"], "READY_TO_PUBLISH")

    def test_optional_environment_block_is_reported_without_pausing_or_retrying(self):
        self.write("scripts/verify_project.py", "import sys\nprint('[BLOCKED] Optional host dependency unavailable')\nsys.exit(2)\n")
        command = "python3 scripts/verify_project.py backend-smoke"
        self.write("scripts/ai_dispatch_config.json", json.dumps({"schema_version": 1,
            "allowed_checks": {command: [sys.executable, "scripts/verify_project.py", "backend-smoke"]},
            "completion_policy": {"merge_authorized": False}}))
        task = spec()
        task["checks"][0].update(command=command, required=False)
        self.write(TASK, json.dumps(task))
        self.git("add", ".")
        self.git("commit", "-qm", "Optional environment verifier")
        self.base = self.git("rev-parse", "HEAD")

        state = self.start(max_rounds=1)
        self.assertEqual(state["status"], "AWAITING_REVIEW", state.get("reason"))
        self.assertEqual(state["round"], 1)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        report = json.loads(Path(state["report_path"]).read_bytes())
        self.assertEqual(report["checks"][0]["status"], "BLOCKED")
        self.assertTrue((Path(state["packet_dir"]) / "manifest.json").is_file())

    def test_missing_baseline_stops_before_any_model_call(self):
        self.write("CLAUDE.md", "Uncommitted workflow changes\n")
        with dispatch.working(self.repo), mock.patch.object(dispatch, "capabilities") as capabilities:
            with self.assertRaisesRegex(dispatch.DispatchError, "committed baseline"):
                dispatch.start(SimpleNamespace(task=TASK, base=self.base, max_rounds=3, max_turns=30, timeout=20))
        capabilities.assert_not_called()
        self.assertFalse(self.calls.exists())

    def test_changed_check_helpers_require_reviewed_baseline(self):
        for name in ("scripts/verify_project.py", "docs/ai/templates/task.spec.json", "scripts/tests/test_ai_dispatch.py"):
            with self.subTest(path=name):
                filename = self.repo / name
                original = filename.read_bytes()
                filename.write_bytes(original + b"\n")
                try:
                    with dispatch.working(self.repo), mock.patch.object(dispatch, "capabilities") as capabilities:
                        with self.assertRaisesRegex(dispatch.DispatchError, "committed baseline"):
                            dispatch.start(SimpleNamespace(task=TASK, base=self.base, max_rounds=3, max_turns=30, timeout=20))
                    capabilities.assert_not_called()
                    self.assertFalse(self.calls.exists())
                finally:
                    filename.write_bytes(original)

    def test_verification_interpreter_falls_back_without_copying_venv(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(dispatch.verification_python(self.repo), str(Path(sys.executable).absolute()))
        with mock.patch.dict(os.environ, {"EVOLVE_VERIFY_PYTHON": str(self.repo / "missing-python")}):
            with self.assertRaisesRegex(dispatch.DispatchError, "existing absolute executable"):
                dispatch.verification_python(self.repo)


if __name__ == "__main__":
    unittest.main()
