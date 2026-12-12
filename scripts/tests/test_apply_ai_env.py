"""Synthetic operator-env validation, private transport and failure rollback only."""
import base64
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('apply_ai_env', ROOT/'deploy/apply-ai-env.py')
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
KEY1 = base64.urlsafe_b64encode(bytes(32)).decode()
KEY2 = base64.urlsafe_b64encode(bytes([1])*32).decode()


class EnvTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='synthetic-ai-env-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root/'input.env'
        self.app = self.root/'app'
        self.app.mkdir()
        self.target = self.app/'ai-secrets.env'

    def write(self, path, content):
        path.write_text(content)
        path.chmod(0o600)

    def test_valid_key_ring_and_empty_server_bootstrap(self):
        self.assertEqual((KEY2,KEY1), helper.parse_env('# comment\nEVOLVE_AI_CONFIG_KEYS='+KEY2+','+KEY1+'\n'))
        self.assertEqual((),helper.parse_env('EVOLVE_AI_CONFIG_KEYS=\n',allow_empty=True))

    def test_invalid_and_shell_like_values_do_not_echo_inputs(self):
        for text in ['', 'EVOLVE_AI_CONFIG_KEYS=', 'EVOLVE_AI_CONFIG_KEYS=PRIVATE-SENTINEL',
                     'EVOLVE_AI_CONFIG_KEYS='+KEY1+'\nEVOLVE_TOKEN=PRIVATE-SENTINEL',
                     'EVOLVE_AI_CONFIG_KEYS='+KEY1+'\nEVOLVE_AI_CONFIG_KEYS='+KEY2,
                     'EVOLVE_AI_CONFIG_KEYS="'+KEY1+'"', 'EVOLVE_AI_CONFIG_KEYS=$(PRIVATE-SENTINEL)',
                     'EVOLVE_AI_CONFIG_KEYS='+KEY1+','+KEY1,
                     'EVOLVE_AI_CONFIG_KEYS='+base64.urlsafe_b64encode(bytes(31)).decode(),
                     'EVOLVE_AI_CONFIG_KEYS=中文']:
            with self.subTest(kind=text[:20]),self.assertRaises(helper.ApplyError) as error:
                helper.parse_env(text)
            self.assertNotIn('PRIVATE-SENTINEL',str(error.exception))

    def test_blank_or_malformed_file_performs_no_cloud_operation(self):
        for value in ['', 'PRIVATE-SENTINEL']:
            self.write(self.source,'EVOLVE_AI_CONFIG_KEYS='+value+'\n')
            with mock.patch.object(helper,'cloud') as cloud,contextlib.redirect_stderr(io.StringIO()) as output:
                self.assertEqual(1,helper.main(['--file',str(self.source)]))
            cloud.assert_not_called()
            self.assertNotIn('PRIVATE-SENTINEL',output.getvalue())

    def test_insecure_permissions_and_symlinks_are_rejected(self):
        self.write(self.source,helper.canonical((KEY1,)))
        self.source.chmod(0o644)
        with self.assertRaises(helper.ApplyError):helper.read_private(self.source)
        self.source.chmod(0o600)
        link=self.root/'link';link.symlink_to(self.source)
        with self.assertRaises(OSError):helper.read_private(link)

    def test_apply_keeps_old_keys_and_sets_private_permissions(self):
        self.write(self.source,helper.canonical((KEY2,KEY1)))
        self.write(self.target,helper.canonical((KEY1,)))
        restart=mock.Mock()
        helper.apply_server(self.source,app=self.app,restart=restart,health=lambda:True)
        restart.assert_called_once()
        self.assertEqual((KEY2,KEY1),helper.parse_env(self.target.read_text()))
        self.assertEqual(0o600,self.target.stat().st_mode & 0o777)

    def test_removing_decrypting_key_is_rejected_before_restart(self):
        self.write(self.source,helper.canonical((KEY2,)))
        original=helper.canonical((KEY1,));self.write(self.target,original)
        restart=mock.Mock()
        with self.assertRaises(helper.ApplyError):helper.apply_server(self.source,app=self.app,restart=restart)
        restart.assert_not_called();self.assertEqual(original,self.target.read_text())

    def test_failed_health_restores_exact_previous_blank_file_and_restarts(self):
        self.write(self.source,helper.canonical((KEY1,)))
        original='# operator comments\nEVOLVE_AI_CONFIG_KEYS=\n';self.write(self.target,original)
        restart=mock.Mock();health=mock.Mock(side_effect=[False,True])
        with self.assertRaisesRegex(helper.ApplyError,'已恢复原配置'):
            helper.apply_server(self.source,app=self.app,restart=restart,health=health)
        self.assertEqual(original,self.target.read_text());self.assertEqual(2,restart.call_count)
        self.assertEqual(0o600,self.target.stat().st_mode & 0o777)

    def test_failed_initial_restart_restores_absence(self):
        self.write(self.source,helper.canonical((KEY1,)))
        restart=mock.Mock(side_effect=[subprocess.CalledProcessError(1,['synthetic']),None])
        with self.assertRaisesRegex(helper.ApplyError,'已恢复原配置'):
            helper.apply_server(self.source,app=self.app,restart=restart,health=lambda:True)
        self.assertFalse(self.target.exists());self.assertEqual(2,restart.call_count)

    def test_remote_transfer_uses_private_file_no_key_in_arguments_and_cleans_up(self):
        self.write(self.source,helper.canonical((KEY1,)))
        calls=[]
        def cloud(args):
            calls.append(args)
            self.assertNotIn(KEY1,repr(args))
            if len(calls)==1:return '/tmp/evolve-ai-env.synthetic123'
            if args[0]=='scp':
                staged=Path(args[4]);self.assertEqual(0o600,staged.stat().st_mode & 0o777)
                self.assertEqual((KEY1,),helper.parse_env(staged.read_text()))
            return 'AI_ENV_APPLIED' if '--server' in args[-1] else ''
        with mock.patch.object(helper,'cloud',side_effect=cloud):helper.apply_remote(self.source,'evolve','us-west1-b')
        self.assertEqual(4,len(calls));self.assertIn('shutil.rmtree',calls[-1][-1])

    def test_upload_failure_still_cleans_remote_staging(self):
        self.write(self.source,helper.canonical((KEY1,)))
        cloud=mock.Mock(side_effect=['/tmp/evolve-ai-env.synthetic123',helper.ApplyError('synthetic failure'),''])
        with mock.patch.object(helper,'cloud',cloud),self.assertRaises(helper.ApplyError):
            helper.apply_remote(self.source,'evolve','us-west1-b')
        self.assertEqual(3,cloud.call_count)

    def test_subprocess_failure_never_exposes_remote_stderr(self):
        result=subprocess.CompletedProcess([],1,'PRIVATE-SENTINEL','PRIVATE-SENTINEL')
        with mock.patch.object(helper.subprocess,'run',return_value=result),self.assertRaises(helper.ApplyError) as error:
            helper.cloud(['ssh','synthetic'])
        self.assertNotIn('PRIVATE-SENTINEL',str(error.exception))
