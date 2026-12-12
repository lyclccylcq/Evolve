"""Keep selected code checks strict and optional device tools out of default CI."""
import json
from pathlib import Path
import re
import unittest
import sys
import tempfile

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
    def test_required_gate_tracks_selected_checks_and_never_requires_emulator(self):
        config = json.loads((ROOT / 'scripts/ai_dispatch_config.json').read_text())
        workflow = (ROOT / '.github/workflows/checks.yml').read_text()
        jobs = set(re.findall(r'^  ([a-z][a-z0-9-]*):$', workflow, re.MULTILINE))
        required = set(config['completion_policy']['required_checks'])
        self.assertTrue(required <= jobs)
        self.assertEqual({'verification'}, required)
        self.assertNotIn('android-instrumentation', jobs)
        self.assertNotIn('emulator-runner', workflow)
        self.assertNotIn('android-test-apks', workflow)
        self.assertIn('default: minimal', workflow)
        self.assertIn('options: [minimal, major]', workflow)
        self.assertEqual(['git diff --check'], config['completion_policy']['delivery_checks'])
        self.assertNotIn('python3 scripts/verify_project.py android-instrumentation', config['allowed_checks'])
        self.assertEqual({'python3 scripts/verify_project.py minimal','python3 scripts/verify_project.py major','python3 scripts/ai_workflow.py validate','git diff --check'},set(config['allowed_checks']))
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
    def test_selected_failure_missing_output_or_required_skip_cannot_turn_green(self):
        from verification_plan import ci_problems
        valid = {'verification-plan': {'result': 'success', 'outputs': {'backend':'false','android':'false','host':'true'}},
                 'backend': {'result':'skipped'}, 'android': {'result':'skipped'},
                 'workflow-tools': {'result':'success'}}
        self.assertEqual([], ci_problems(valid))
        for status in ('failure','cancelled','skipped'):
            with self.subTest(status=status):
                self.assertTrue(ci_problems({**valid,'workflow-tools':{'result':status}}))
        self.assertTrue(ci_problems({**valid,'verification-plan':{'result':'failure'}}))
        self.assertTrue(ci_problems({**valid,'verification-plan':{'result':'success','outputs':{}}}))
        self.assertTrue(ci_problems({**valid,'backend':{'result':'success'}}),
                        'Running an unselected subsystem violates the minimal scope')
