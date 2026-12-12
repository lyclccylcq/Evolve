"""Synthetic encrypted storage, isolation and missing-shared-key regressions."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
import os
import unittest
from pathlib import Path
from unittest import mock

from .support import ai, ai_config, db, fresh_db, svc
from cryptography.fernet import Fernet


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.path = fresh_db()

    def test_storage_is_ciphertext_and_public_response_never_contains_key(self):
        config = ai_config.Config("https://api.example.com/v1/", "model-a", "responses", "synthetic-secret-a")
        result = ai_config.save(config)
        encoded = svc.get_setting(ai_config.SETTING)
        self.assertNotIn(config.api_key, encoded)
        self.assertNotIn(config.api_key, json.dumps(result))
        self.assertNotIn(config.api_key, repr(config))
        self.assertTrue(result['api_key_saved'])
        self.assertEqual(ai_config.current(), config)

    def test_copying_ciphertext_to_another_account_does_not_grant_its_key(self):
        encoded = svc.get_setting(ai_config.SETTING)
        other = fresh_db()
        self.assertNotEqual(other, self.path)
        svc.set_setting(ai_config.SETTING, encoded)
        with self.assertRaises(ai_config.AIConfigError) as error:
            ai_config.current()
        self.assertEqual(error.exception.code, 'ai_storage_unavailable')

    def test_different_account_configs_remain_distinct(self):
        first = ai_config.current()
        fresh_db(); second = ai_config.current()
        self.assertNotEqual(first.api_key, second.api_key)
        db.use(self.path)
        self.assertEqual(ai_config.current(), first)

    def test_missing_config_never_uses_shared_environment_key_or_consumes_quota(self):
        ai_config.delete()
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY':'shared-synthetic-not-used','OPENAI_MODEL':'shared-model'}), \
                mock.patch.object(ai.ai_protocol, 'complete') as complete, mock.patch.object(svc, 'take_ai_call') as quota:
            with self.assertRaises(ai_config.AIConfigError):
                ai._complete([{'role':'user','content':'synthetic'}])
        complete.assert_not_called(); quota.assert_not_called()

    def test_missing_or_wrong_master_key_fails_closed_and_does_not_erase_ciphertext(self):
        before = svc.get_setting(ai_config.SETTING)
        for key in ('', 'invalid', Fernet.generate_key().decode()):
            with self.subTest(key_kind=bool(key)), mock.patch.dict(os.environ, {'EVOLVE_AI_CONFIG_KEYS':key}):
                self.assertFalse(ai_config.public_status()['available'])
                with self.assertRaises(ai_config.AIConfigError): ai_config.current()
        self.assertEqual(svc.get_setting(ai_config.SETTING), before)

    def test_rotation_reads_old_ciphertext_and_new_saves_use_first_key(self):
        old = os.environ['EVOLVE_AI_CONFIG_KEYS']; new = Fernet.generate_key().decode()
        config = ai_config.current()
        with mock.patch.dict(os.environ, {'EVOLVE_AI_CONFIG_KEYS':new + ',' + old}):
            self.assertEqual(ai_config.current(), config)
            ai_config.save(config)
        with mock.patch.dict(os.environ, {'EVOLVE_AI_CONFIG_KEYS':new}):
            self.assertEqual(ai_config.current(), config)

    def test_blank_key_retained_only_for_exact_same_api_root(self):
        original = ai_config.current()
        data = {'base_url':original.base_url.rstrip('/'),'model':'model-b','protocol':'chat_completions'}
        self.assertEqual(ai_config.build(data).api_key, original.api_key)
        data['base_url'] = 'https://another.example.com/v1/'
        with self.assertRaises(ai_config.AIConfigError) as error: ai_config.build(data)
        self.assertEqual(error.exception.code, 'ai_key_required')
        self.assertEqual(ai_config.current(), original)

    def test_delete_and_all_reset_remove_credentials_but_delete_keeps_profile(self):
        svc.update_profile({'name':'Synthetic'})
        result = ai_config.delete()
        self.assertFalse(result['configured']); self.assertTrue(result['available'])
        self.assertEqual(svc.get_profile()['name'], 'Synthetic')
        fresh_db(); svc.reset('all')
        self.assertIsNone(svc.get_setting(ai_config.SETTING))

    def test_tampering_is_not_treated_as_a_valid_configuration(self):
        svc.set_setting(ai_config.SETTING, 'not-an-authenticated-configuration')
        with self.assertRaises(ai_config.AIConfigError): ai_config.current()
        self.assertFalse(ai_config.public_status()['available'])

    def test_endpoint_rejects_embedded_keys_private_addresses_and_operation_paths(self):
        for url in ['http://api.example.com/v1','https://user:synthetic-key@api.example.com',
                    'https://api.example.com?key=synthetic-key','https://api.example.com/#secret',
                    'https://127.0.0.1','https://[::1]','https://169.254.169.254','https://localhost',
                    'https://api.example.com/v1/responses','https://api.example.com/v1/chat/completions',
                    'https://api.example.com/v1/../admin','https://api.example.com/%2e%2e']:
            with self.subTest(url=url), self.assertRaises(ai_config.AIConfigError) as error:
                ai_config.normalize_url(url)
            self.assertNotIn('synthetic-key', str(error.exception))
        self.assertEqual(ai_config.normalize_url('https://API.EXAMPLE.COM:443/v1'), 'https://api.example.com/v1/')

    def test_routing_uses_current_account_key_model_and_protocol(self):
        config = ai_config.current()
        with mock.patch.object(ai.ai_protocol, 'complete', return_value='synthetic-reply') as complete:
            self.assertEqual(ai._complete([{'role':'user','content':'synthetic'}]), 'synthetic-reply')
        self.assertEqual(complete.call_args.args[0], config)

    def test_concurrent_accounts_keep_separate_provider_keys_and_database_context(self):
        first_path=self.path; first=ai_config.current(); second_path=fresh_db(); second=ai_config.current()
        outside=db.current_path(); barrier=threading.Barrier(2)
        def provider(config,messages,**kwargs):
            barrier.wait(timeout=3)
            return config.api_key
        def call(path):
            db.use(path)
            return ai._complete([{'role':'user','content':'synthetic'}])
        with mock.patch.object(ai.ai_protocol,'complete',side_effect=provider):
            with ThreadPoolExecutor(max_workers=2) as pool:
                values=list(pool.map(call,[first_path,second_path]))
        self.assertEqual(values,[first.api_key,second.api_key]);self.assertEqual(db.current_path(),outside)

    def test_disabled_images_fail_before_provider_or_daily_quota(self):
        with mock.patch.object(ai.ai_protocol, 'complete') as complete, mock.patch.object(svc, 'take_ai_call') as quota:
            with self.assertRaises(ai_config.AIConfigError):
                ai._complete([{'role':'user','content':[{'type':'input_image','image_url':'data:image/png;base64,synthetic'}]}])
        complete.assert_not_called(); quota.assert_not_called()
