"""Authenticated per-account setup APIs over temporary DBs and mocked probes only."""
import asyncio
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
from fastapi.testclient import TestClient
from .support import TMP, TOKENS, ai_config, db, svc
from app import main, users, ai_protocol


class ConfigApiTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp(prefix='ai-config-api-',dir=TMP))
        registry=self.root/'users.json'
        registry.write_text(json.dumps({name:{'token_sha256':hashlib.sha256(token.encode()).hexdigest()} for name,token in TOKENS.items()}))
        self.patches=[mock.patch.object(users,'USERS_FILE',registry),mock.patch.object(users,'USERS_DIR',self.root/'users'),
                      mock.patch.object(users,'OWNER_TOKEN','synthetic-owner'),mock.patch.object(users,'_cache',(-1.0,{}))]
        for patch in self.patches:patch.start();self.addCleanup(patch.stop)
        self.client=TestClient(main.app);self.addCleanup(self.client.close)
        self.body={'base_url':'https://api.example.com/v1','model':'user-model','protocol':'responses','api_key':'synthetic-personal-key','vision':False}

    def headers(self,user='alice'):return {'Authorization':'Bearer '+TOKENS[user]}
    def request(self,method,path='/api/ai/config',user='alice',body=None):
        return self.client.request(method,path,headers=self.headers(user),**({'json':body} if body is not None else {}))

    def test_same_http_status_distinguishes_ai_from_server_without_raw_errors(self):
        cases = [
            (ai_protocol.response_timeout(), 502, "ai_connection_failed", "ai_timeout"),
            (ai_config.AIConfigError("限流", "ai_upstream_error", 502, diagnosis="ai_rate_limited"),
             502, "ai_upstream_error", "ai_rate_limited"),
            (main.ai.QuotaExceeded("已达上限"), 429, "evolve_daily_limit", None),
            (RuntimeError("sensitive-marker"), 502, "coach_server_error", None),
        ]
        for error, status, code, diagnosis in cases:
            with self.subTest(code=code), mock.patch.object(main.ai, "chat", side_effect=error):
                response = self.request("POST", "/api/chat/coach", body={"message":"sensitive-marker"})
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["code"], code)
                self.assertEqual(response.json().get("diagnosis"), diagnosis)
                self.assertTrue(response.json()["detail"])
                self.assertNotIn("sensitive-marker", response.text)
                self.assertEqual(response.headers["cache-control"], "no-store")

        with mock.patch.object(ai_protocol, "probe", side_effect=ai_protocol.response_timeout()):
            response = self.request("POST", "/api/ai/config/test", body=self.body)
            self.assertEqual(response.json()["diagnosis"], "ai_timeout")
            self.assertNotIn(self.body["api_key"], response.text)

    def test_probes_do_not_flood_workers_or_retain_excess_setup_requests(self):
        started, release, lock = threading.Event(), threading.Event(), threading.Lock()
        calls = []

        def hold(i):
            with lock:
                calls.append(i)
                if len(calls) == 2:
                    started.set()
            release.wait(4)
            return i

        async def run():
            pending = [asyncio.create_task(main._probe(i)) for i in range(8)]
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                self.assertEqual(len(calls), 2)
                with self.assertRaises(ai_config.AIConfigError) as rejected:
                    await main._probe(8)
                self.assertEqual(rejected.exception.status, 429)
            finally:
                release.set()
            self.assertEqual(await asyncio.gather(*pending), list(range(8)))
            self.assertEqual(await main._probe(9), 9)

        with mock.patch.object(ai_protocol, "probe", side_effect=hold):
            asyncio.run(run())

    def test_every_configuration_operation_requires_authentication(self):
        for method,path in [('GET','/api/ai/config'),('DELETE','/api/ai/config'),('PUT','/api/ai/config'),('POST','/api/ai/config/test')]:
            self.assertEqual(self.client.request(method,path,json=self.body).status_code,401)

    def test_encrypted_credentials_disable_anonymous_development_fallback(self):
        with mock.patch.object(users, 'OWNER_TOKEN', ''), mock.patch.object(users, 'load', return_value={}):
            for path in ['/api/ai/config', '/api/profile', '/api/chat/coach']:
                self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(self.client.post('/api/chat/coach', json={'message':'synthetic'}).status_code, 401)

    def test_public_status_starts_empty_and_never_returns_key(self):
        response=self.request('GET');self.assertEqual(response.status_code,200)
        self.assertFalse(response.json()['configured']);self.assertTrue(response.json()['available'])
        self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertNotIn('api_key',response.json())

    def test_test_only_does_not_persist_and_save_returns_redacted_account_status(self):
        with mock.patch.object(ai_protocol,'probe',return_value={'ok':True,'message':'synthetic probe'}) as probe:
            self.assertEqual(self.request('POST','/api/ai/config/test',body=self.body).status_code,200)
            self.assertFalse(self.request('GET').json()['configured'])
            response=self.request('PUT',body=self.body)
        self.assertEqual(probe.call_count,2);self.assertTrue(response.json()['api_key_saved'])
        self.assertNotIn(self.body['api_key'],response.text)
        self.assertNotIn(self.body['api_key'],self.request('GET').text)
        self.assertFalse(self.request('GET',user='bob').json()['configured'])
        db.use(users.db_path('alice'));self.assertEqual(ai_config.current().api_key,self.body['api_key'])
        self.assertNotIn(self.body['api_key'],svc.get_setting(ai_config.SETTING))

    def test_failed_test_or_save_does_not_replace_existing_credentials(self):
        with mock.patch.object(ai_protocol,'probe',return_value={'ok':True}):self.request('PUT',body=self.body)
        changed={**self.body,'model':'another-model','api_key':'another-synthetic-key'}
        with mock.patch.object(ai_protocol,'probe',side_effect=ai_config.AIConfigError('synthetic safe failure','ai_connection_failed',502)):
            self.assertEqual(self.request('PUT',body=changed).status_code,502)
        self.assertEqual(self.request('GET').json()['model'],self.body['model'])
        db.use(users.db_path('alice'));self.assertEqual(ai_config.current().api_key,self.body['api_key'])

    def test_invalid_request_does_not_echo_secret_input_in_422_detail(self):
        for changed in [{**self.body,'protocol':123},{**self.body,'api_key':{'secret':'synthetic-personal-key'}},
                        {**self.body,'model':'','api_key':'synthetic-personal-key'},{**self.body,'unexpected':'synthetic-personal-key'}]:
            for method,path in [('PUT','/api/ai/config'),('POST','/api/ai/config/test')]:
                response=self.request(method,path,body=changed)
                self.assertEqual(response.status_code,422);self.assertNotIn('synthetic-personal-key',response.text)

    def test_validation_redaction_also_applies_under_a_reverse_proxy_prefix(self):
        from fastapi import FastAPI
        outer=FastAPI();outer.mount('/fitness',main.app)
        with TestClient(outer) as client:
            response=client.put('/fitness/api/ai/config',headers=self.headers(),json={**self.body,'model':''})
        self.assertEqual(response.status_code,422)
        self.assertNotIn('synthetic-personal-key',response.text)
        self.assertEqual(response.json()['code'],'ai_invalid_config')

    def test_changing_host_without_key_never_tests_or_forwards_previous_key(self):
        with mock.patch.object(ai_protocol,'probe',return_value={'ok':True}):self.request('PUT',body=self.body)
        changed={**self.body,'base_url':'https://another.example.com/v1/','api_key':''}
        with mock.patch.object(ai_protocol,'probe') as probe:
            self.assertEqual(self.request('PUT',body=changed).status_code,400)
        probe.assert_not_called()
        self.assertEqual(self.request('GET').json()['base_url'],'https://api.example.com/v1/')

    def test_blank_key_retains_only_own_saved_key(self):
        with mock.patch.object(ai_protocol,'probe',return_value={'ok':True}) as probe:
            self.request('PUT',body=self.body)
            response=self.request('PUT',body={**self.body,'model':'changed-model','api_key':None})
            self.assertEqual(response.status_code,200)
            self.assertEqual(probe.call_args.args[0].api_key,self.body['api_key'])
        self.assertFalse(self.request('GET',user='bob').json()['configured'])

    def test_guide_model_validation_error_cannot_echo_provider_credentials(self):
        with mock.patch.object(main.guides,'get_guide',side_effect=ValueError('upstream-synthetic-personal-key')):
            response=self.client.get('/api/exercise-guide?name=Synthetic',headers=self.headers())
        self.assertEqual(response.status_code,502);self.assertNotIn('synthetic-personal-key',response.text)
        self.assertEqual(self.client.get('/api/exercise-guide?name=',headers=self.headers()).status_code,400)

    def test_delete_only_removes_current_account_configuration_and_keeps_records(self):
        with mock.patch.object(ai_protocol,'probe',return_value={'ok':True}):
            self.request('PUT',body=self.body)
            self.request('PUT',user='bob',body={**self.body,'api_key':'synthetic-bob-key'})
        db.use(users.db_path('alice'));svc.update_profile({'name':'Synthetic profile'})
        session=svc.create_session('Synthetic workout',[{'name':'杠铃卧推','kind':'strength','sets':1,'reps':'5','weight':20}])
        exercise=session['exercises'][0];svc.log_set(exercise['id'],20,5,None)
        meal=svc.add_meal({'meal':'午餐','description':'Synthetic meal','calories':100,'protein_g':5,'carbs_g':10,'fat_g':4})
        self.assertEqual(self.request('DELETE').status_code,200)
        self.assertFalse(self.request('GET').json()['configured'])
        self.assertTrue(self.request('GET',user='bob').json()['configured'])
        db.use(users.db_path('alice'));self.assertEqual(svc.get_profile()['name'],'Synthetic profile')
        self.assertEqual(svc.get_session(session['id'])['exercises'][0]['sets'][0]['reps'],5)
        self.assertEqual(svc.get_meal(meal['id'])['description'],'Synthetic meal')
