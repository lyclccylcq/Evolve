"""Keep the system-test gate connected to required checks and device suites."""
import json
from pathlib import Path
import re
import unittest
import sys
import os
import subprocess
import tempfile
import textwrap

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))


class CoreGateTests(unittest.TestCase):
    def test_every_required_check_is_a_real_workflow_job_and_device_gate_is_required(self):
        config = json.loads((ROOT / 'scripts/ai_dispatch_config.json').read_text())
        workflow = (ROOT / '.github/workflows/checks.yml').read_text()
        jobs = set(re.findall(r'^  ([a-z][a-z0-9-]*):$', workflow, re.MULTILINE))
        required = set(config['completion_policy']['required_checks'])
        self.assertTrue(required <= jobs)
        self.assertIn('android-instrumentation', required)
        self.assertFalse(config['completion_policy']['merge_authorized'])

    def test_core_registry_covers_all_business_instrumented_classes(self):
        import verify_instrumentation
        actual = set()
        for path in (ROOT / 'app/src/androidTest/java/com/example/evolve').rglob('*.java'):
            text = path.read_text()
            if 'ExampleInstrumentedTest' in path.name:
                continue
            package = re.search(r'^package ([A-Za-z0-9_.]+);', text, re.MULTILINE)[1]
            actual.add(package + '.' + path.stem)
        self.assertEqual(actual, set(verify_instrumentation.CORE_CLASSES))


class SummaryGateTests(unittest.TestCase):
    def test_missing_failed_empty_or_foreign_source_artifact_cannot_turn_green(self):
        workflow = (ROOT / '.github/workflows/checks.yml').read_text()
        block = workflow.split('      - name: Report device check separately\n', 1)[1]
        script = textwrap.dedent(block.split("          python3 - <<'PY'\n", 1)[1].rsplit('          PY', 1)[0])
        valid = {'status': 'PASS', 'execution': {'tests_completed': 3},
                 'source': {'checkout_commit': 'a' * 40, 'tracked_dirty': False}, 'issues': []}
        cases = [(None, 1), (valid, 0), ({**valid, 'status': 'FAIL'}, 1),
                 ({**valid, 'status': 'BLOCKED'}, 1),
                 ({**valid, 'execution': {'tests_completed': 0}}, 1),
                 ({**valid, 'source': {'checkout_commit': 'b' * 40, 'tracked_dirty': False}}, 1),
                 ({**valid, 'source': {'checkout_commit': 'a' * 40, 'tracked_dirty': True}}, 1)]
        for value, expected in cases:
            with self.subTest(value=value), tempfile.TemporaryDirectory(prefix='evolve-ci-summary-') as directory:
                root = Path(directory)
                if value is not None:
                    target = root / 'AI_WORK/ci-instrumentation/run-test/result.json'
                    target.parent.mkdir(parents=True)
                    target.write_text(json.dumps(value))
                env = os.environ.copy()
                env.update(GITHUB_STEP_SUMMARY=str(root / 'summary.md'), GITHUB_SHA='a' * 40)
                result = subprocess.run([sys.executable, '-c', script], cwd=root, env=env,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(expected, result.returncode, result.stderr)
                self.assertTrue((root / 'summary.md').is_file())
