"""Exercise the actual startup shell with only its helper/launcher paths redirected to temporary fakes."""
import base64
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


class StartupTests(unittest.TestCase):
    def run_start(self, helper, master=""):
        with tempfile.TemporaryDirectory(prefix='evolve-secret-startup-') as directory:
            root = Path(directory); marker=root/'launched'
            fetch=root/'fetch.py';fetch.write_text(helper)
            launcher=root/'launch';launcher.write_text('#!/bin/sh\nset -e\n: "${EVOLVE_TOKEN:?}"\ntest "${EVOLVE_AI_CONFIG_KEYS:-}" = "${EXPECTED_MASTER:-}"\nprintf launched > '+shlex.quote(str(marker))+'\n');launcher.chmod(0o700)
            source=(ROOT/'deploy/server/start.sh').read_text().replace('/usr/bin/python3 /opt/evolve/fetch_secrets.py',shlex.quote(sys.executable)+' '+shlex.quote(str(fetch))).replace('/opt/evolve/.venv/bin/uvicorn',shlex.quote(str(launcher)))
            start=root/'start.sh';start.write_text(source)
            result=subprocess.run(['/bin/sh',str(start)],capture_output=True,text=True,env={'PATH':'/usr/bin:/bin','EVOLVE_SECRETS':'gcp','EVOLVE_AI_CONFIG_KEYS':master,'EXPECTED_MASTER':master})
            return result,marker.exists()

    def test_failed_fetch_never_evaluates_partial_exports_or_launches_server(self):
        result,launched=self.run_start('print("export EVOLVE_TOKEN=synthetic-partial-token")\nraise SystemExit(7)\n')
        self.assertEqual(result.returncode,7);self.assertFalse(launched)
        self.assertNotIn('synthetic-partial-token',result.stdout+result.stderr)

    def test_account_secret_is_required_but_blank_master_can_start_manual_service(self):
        result,launched=self.run_start('print("export EVOLVE_AI_CONFIG_KEYS=synthetic-master")')
        self.assertNotEqual(result.returncode,0);self.assertFalse(launched)
        result,launched=self.run_start('print("export EVOLVE_TOKEN=synthetic-token")')
        self.assertEqual(result.returncode,0);self.assertTrue(launched)

    def test_systemd_master_is_preserved_and_never_printed(self):
        result,launched=self.run_start('print("export EVOLVE_TOKEN=synthetic-token")',master='synthetic-private-master')
        self.assertEqual(result.returncode,0);self.assertTrue(launched)
        self.assertNotIn('synthetic-private-master',result.stdout+result.stderr)

    def test_optional_systemd_env_file_and_blank_template(self):
        dropin=(ROOT/'deploy/server/20-ai-secrets.conf').read_text()
        self.assertIn('EnvironmentFile=-/opt/evolve/ai-secrets.env',dropin)
        template=(ROOT/'deploy/server/ai-secrets.env.example').read_text()
        self.assertEqual(['EVOLVE_AI_CONFIG_KEYS='],[line for line in template.splitlines() if line and not line.startswith('#')])


class SecretFetchTests(unittest.TestCase):
    def load_helper(self):
        spec=importlib.util.spec_from_file_location('synthetic_secret_fetch',ROOT/'deploy/server/fetch_secrets.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

    def test_fetches_only_account_secret_without_master_or_legacy_provider_key(self):
        helper=self.load_helper();requests=[]
        def response(request,**kwargs):
            requests.append(request.full_url)
            return io.BytesIO(json.dumps({'payload':{'data':base64.b64encode(b'synthetic-only').decode()}}).encode())
        def metadata(path):return 'synthetic-project' if path=='project/project-id' else '{"access_token":"synthetic-metadata-token"}'
        output=io.StringIO()
        with mock.patch.object(helper,'metadata',side_effect=metadata),mock.patch.object(helper.urllib.request,'urlopen',side_effect=response),contextlib.redirect_stdout(output):helper.main()
        self.assertNotIn('EVOLVE_AI_CONFIG_KEYS=',output.getvalue());self.assertIn('EVOLVE_TOKEN=',output.getvalue());self.assertEqual(1,len(requests))
        self.assertNotIn('OPENAI_API_KEY',output.getvalue());self.assertFalse(any('evolve-openai-api-key' in url for url in requests))

    def test_empty_required_secret_aborts(self):
        helper=self.load_helper()
        with mock.patch.object(helper,'metadata',side_effect=['synthetic-project','{"access_token":"synthetic-token"}']),mock.patch.object(helper.urllib.request,'urlopen',return_value=io.BytesIO(b'{"payload":{"data":""}}')):
            with self.assertRaises(ValueError):helper.main()
