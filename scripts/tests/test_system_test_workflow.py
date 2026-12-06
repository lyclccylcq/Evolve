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


def business_instrumented_classes(directory):
    actual = set()
    for path in directory.rglob('*.java'):
        text = path.read_text()
        if path.name == 'ExampleInstrumentedTest.java':
            continue
        # Utility fixtures are not runner suites. Include runners even when all
        # test methods are inherited, and do not depend on a *Test filename.
        if not re.search(r'^\s*@(?:Test\b|RunWith\s*\()', text, re.MULTILINE):
            continue
        package = re.search(r'^package ([A-Za-z0-9_.]+);', text, re.MULTILINE)[1]
        actual.add(package + '.' + path.stem)
    return actual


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
        actual = business_instrumented_classes(ROOT / 'app/src/androidTest/java/com/example/evolve')
        self.assertNotIn(verify_instrumentation.PREPARATION_CLASS, verify_instrumentation.CORE_CLASSES)
        self.assertEqual(actual, set(verify_instrumentation.CORE_CLASSES) | {verify_instrumentation.PREPARATION_CLASS})

    def test_registry_separates_utilities_from_direct_and_inherited_test_suites(self):
        with tempfile.TemporaryDirectory(prefix='evolve-test-registry-') as directory:
            root = Path(directory)
            fixtures = {
                'UiTestDiagnostics.java': 'final class UiTestDiagnostics {}',
                'Helper.java': '// @Test in a comment is not a test\nfinal class Helper {}',
                'DirectBehavior.java': 'class DirectBehavior {\n @Test public void behavior() {}\n}',
                'InheritedBehavior.java': '@RunWith(AndroidJUnit4.class)\nclass InheritedBehavior extends BaseTest {}',
                'ExampleInstrumentedTest.java': '@RunWith(AndroidJUnit4.class)\nclass ExampleInstrumentedTest {}',
            }
            for name, text in fixtures.items():
                (root / name).write_text('package synthetic;\n' + text + '\n')
            self.assertEqual({'synthetic.DirectBehavior', 'synthetic.InheritedBehavior'},
                             business_instrumented_classes(root))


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
