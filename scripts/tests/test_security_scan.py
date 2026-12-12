"""Fail-closed advisory/scanner contracts and safe CI boundaries, all synthetic."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts'))
import security_scan as security

ANDROID='''releaseRuntimeClasspath
+--- com.squareup.okhttp3:okhttp:3.14.9 -> 4.12.0
|    \\--- com.squareup.okio:okio:3.6.0
\\--- com.squareup.okhttp3:okhttp:4.12.0 (*)
'''
PYTHON=[{'package':{'name':'synthetic-public-package','ecosystem':'PyPI'},'version':'1.0'}]


class AdvisoryTests(unittest.TestCase):
    def test_resolved_version_wins_and_duplicate_packages_are_deduplicated(self):
        packages=security.parse_android_report(ANDROID)
        self.assertEqual(2,len(packages))
        self.assertEqual('4.12.0',next(x['version'] for x in packages if x['package']['name'].endswith(':okhttp')))

    def test_missing_failed_or_conflicting_dependencies_do_not_produce_green(self):
        for text in ['',ANDROID+'\n+--- example:broken:1.0 FAILED',ANDROID+'\n+--- com.squareup.okio:okio:1.17.2']:
            with self.assertRaises(security.ScanError):security.parse_android_report(text)

    def test_all_advisory_results_are_required_for_a_pass(self):
        result=security.scan_dependencies(ANDROID,python_inventory=PYTHON,query=lambda packages:{'results':[{} for _ in packages]})
        self.assertTrue(result['passed']);self.assertEqual(3,result['packages_checked'])
        for response in [{}, {'results':[]},{'results':[{},{}]},{'results':[{}, {}, {'next_page_token':'more'}]},{'results':[{}, {}, {'vulns':'invalid'}]}, {'results':[{}, {}, {'error':'lookup incomplete'}]}, {'results':[{}, {}, {'code':503,'message':'unavailable'}]}, {'results':[{}, {}, {'vulns':[{'id':''}]}]}]:
            with self.assertRaises(security.ScanError):security.scan_dependencies(ANDROID,python_inventory=PYTHON,query=lambda packages,r=response:r)

    def test_known_advisory_fails_without_suppressing_findings(self):
        result=security.scan_dependencies(ANDROID,python_inventory=PYTHON,query=lambda packages:{'results':[{}, {'vulns':[{'id':'GHSA-synthetic'}]}, {}]})
        self.assertFalse(result['passed']);self.assertEqual(['GHSA-synthetic'],result['findings'][0]['advisories'])

    def test_advisory_service_error_is_not_treated_as_no_vulnerabilities(self):
        with mock.patch.object(security,'opener',side_effect=OSError('PRIVATE-SENTINEL')):
            with self.assertRaises(security.ScanError) as caught:security.query_advisories(PYTHON)
        self.assertNotIn('PRIVATE-SENTINEL',str(caught.exception))


class SecretScanTests(unittest.TestCase):
    def test_secret_and_matched_line_are_never_returned(self):
        def runner(args,**kwargs):
            self.assertIn('--redact=100',args);self.assertIn('--log-opts=--all',args)
            target=Path(next(x.split('=',1)[1] for x in args if x.startswith('--report-path=')))
            target.write_text(json.dumps([{'RuleID':'synthetic-rule','File':'safe.py','StartLine':4,'Commit':'a'*40,'Secret':'SENSITIVE','Match':'SENSITIVE'}]))
            return SimpleNamespace(returncode=1)
        result=security.scan_secrets('/synthetic/gitleaks',runner=runner)
        self.assertFalse(result['passed']);self.assertNotIn('SENSITIVE',json.dumps(result))
        self.assertEqual('safe.py',result['findings'][0]['path'])

    def test_incomplete_scanner_or_empty_failure_report_fails_closed(self):
        def failed(args,**kwargs):return SimpleNamespace(returncode=2,stderr=b'PRIVATE-SENTINEL')
        with self.assertRaises(security.ScanError) as caught:security.scan_secrets('/synthetic/tool',runner=failed)
        self.assertNotIn('PRIVATE-SENTINEL',str(caught.exception))
        def inconsistent(args,**kwargs):
            Path(next(x.split('=',1)[1] for x in args if x.startswith('--report-path='))).write_text('[]')
            return SimpleNamespace(returncode=1)
        with self.assertRaises(security.ScanError):security.scan_secrets('/synthetic/tool',runner=inconsistent)

    def test_bad_download_digest_never_extracts_an_executable(self):
        with tempfile.TemporaryDirectory(prefix='synthetic-security-download-') as directory:
            with mock.patch.object(security.platform,'system',return_value='Linux'),mock.patch.object(security.platform,'machine',return_value='x86_64'),mock.patch.object(security,'opener',return_value=SimpleNamespace(open=lambda *a,**k:io.BytesIO(b'untrusted archive'))):
                with self.assertRaisesRegex(security.ScanError,'checksum'):security.download_scanner(directory)
            self.assertFalse((Path(directory)/'gitleaks').exists())

    def test_downloads_never_follow_a_downgrade_to_plain_http(self):
        request=security.urllib.request.Request('https://github.com/example')
        with self.assertRaises(security.ScanError):security.SecureRedirect().redirect_request(request,None,302,'',{},'http://example.com/tool')


class ScopeAndWorkflowTests(unittest.TestCase):
    def test_manual_or_initial_runs_check_dependencies_and_docs_only_changes_skip(self):
        self.assertTrue(security.scope_needed(''));self.assertTrue(security.scope_needed('0'*40))
        for paths,expected in [(b'README.md\0',False),(b'gradle/libs.versions.toml\0',True),(b'scripts/security_scan.py\0',True)]:
            with mock.patch.object(security.subprocess,'check_output',side_effect=['a'*40,paths]) as run:
                self.assertEqual(expected,security.scope_needed('b'*40))
                self.assertIn('--end-of-options',run.call_args_list[0].args[0])
        with mock.patch.object(security.subprocess,'check_output',side_effect=OSError('PRIVATE-SENTINEL')):
            with self.assertRaises(security.ScanError):security.scope_needed('b'*40)

    def test_workflow_pins_actions_has_no_privileged_pr_trigger_or_error_bypass(self):
        text=(ROOT/'.github/workflows/security.yml').read_text()
        self.assertIn('contents: read',text)
        self.assertNotIn('pull_request_target',text);self.assertNotIn('continue-on-error',text);self.assertNotIn('|| true',text)
        self.assertNotIn('emulator',text);self.assertNotIn('secrets.',text)
        import re
        actions=re.findall(r'uses:\s*(\S+)',text)
        self.assertGreater(len(actions),3)
        self.assertTrue(all(re.fullmatch(r'[A-Za-z0-9_./-]+@[0-9a-f]{40}',value) for value in actions))
        self.assertGreaterEqual(text.count('fetch-depth: 0'),2)
        self.assertIn('security_scan.py secrets',text);self.assertIn('releaseRuntimeClasspath',text)
        self.assertIn('pip>=26.2.0',text)
        self.assertIn('pip>=26.2.0',(ROOT/'.github/workflows/checks.yml').read_text())

    def test_private_envs_are_ignored_and_public_example_has_no_working_default(self):
        result=subprocess.run(['git','check-ignore','--quiet','--no-index','.env.production'],cwd=ROOT,capture_output=True)
        self.assertEqual(0,result.returncode)
        result=subprocess.run(['git','check-ignore','--quiet','--no-index','backend/.env.example'],cwd=ROOT,capture_output=True)
        self.assertNotEqual(0,result.returncode)
        sample=(ROOT/'backend/.env.example').read_text()
        self.assertIn('EVOLVE_TOKEN=\n',sample)
        self.assertNotIn('EVOLVE_TOKEN=change-me',sample)
        self.assertNotIn('OPENAI_API_KEY=sk-',sample)

    def test_dependabot_updates_dependencies_without_auto_merge_authority(self):
        text=(ROOT/'.github/dependabot.yml').read_text()
        for ecosystem in ('gradle','pip','github-actions'):self.assertIn('package-ecosystem: '+ecosystem,text)
        config=json.loads((ROOT/'scripts/ai_dispatch_config.json').read_text())
        self.assertFalse(config['completion_policy']['merge_authorized'])
