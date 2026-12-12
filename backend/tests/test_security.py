"""Fail-closed auth and bounded streams, using synthetic configuration only."""
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from .support import TMP, TOKENS, write_users_file
from app import users
from app.security import BodyLimit


class AuthDefaultsTests(unittest.TestCase):
    def test_missing_auth_fails_closed_by_default(self):
        with mock.patch.object(users,'OWNER_TOKEN',''),mock.patch.object(users,'load',return_value={}),mock.patch.dict(os.environ,{'EVOLVE_DEV_MODE':'0','EVOLVE_AI_CONFIG_KEYS':''}):
            self.assertIsNone(users.resolve(''))
            with self.assertRaises(RuntimeError):users.validate_configuration()

    def test_explicit_development_without_credential_custody_is_available(self):
        with mock.patch.object(users,'OWNER_TOKEN',''),mock.patch.object(users,'load',return_value={}),mock.patch.dict(os.environ,{'EVOLVE_DEV_MODE':'1','EVOLVE_AI_CONFIG_KEYS':''}):
            users.validate_configuration();self.assertEqual(users.DB_PATH,users.resolve(''))
        with mock.patch.object(users,'OWNER_TOKEN',''),mock.patch.object(users,'load',return_value={}),mock.patch.dict(os.environ,{'EVOLVE_DEV_MODE':'1','EVOLVE_AI_CONFIG_KEYS':'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA='}):
            self.assertIsNone(users.resolve(''))
            with self.assertRaises(RuntimeError):users.validate_configuration()

    def test_public_example_tokens_never_authenticate_even_in_development(self):
        for token in ['change-me','CHANGE-ME','password','admin','your-token']:
            with mock.patch.object(users,'OWNER_TOKEN',token),mock.patch.object(users,'load',return_value={}),mock.patch.dict(os.environ,{'EVOLVE_DEV_MODE':'1'}):
                self.assertIsNone(users.resolve(token))
                with self.assertRaisesRegex(RuntimeError,'示例值'):users.validate_configuration()

    def test_member_only_authenticated_deployment_still_works(self):
        import hashlib
        registry={'alice':{'token_sha256':hashlib.sha256(TOKENS['alice'].encode()).hexdigest()}}
        with mock.patch.object(users,'OWNER_TOKEN',''),mock.patch.object(users,'load',return_value=registry):
            users.validate_configuration()
            self.assertEqual(users.db_path('alice'),users.resolve(TOKENS['alice']))
            self.assertIsNone(users.resolve(''))

    def test_invalid_startup_rejects_before_creating_database(self):
        root=Path(__file__).resolve().parents[1]
        for token in ['', 'change-me']:
            with tempfile.TemporaryDirectory(prefix='secure-start-',dir=TMP) as directory:
                env={name:value for name,value in os.environ.items() if not name.startswith(('EVOLVE_','OPENAI_','ANTHROPIC_','CLAUDE_')) and name not in ('PYTHONPATH','PYTHONHOME')}
                env.update(PYTHON_DOTENV_DISABLED='1',EVOLVE_DB=directory+'/owner.db',EVOLVE_USERS=directory+'/users.json',EVOLVE_RELEASES=directory+'/releases',EVOLVE_TOKEN=token,EVOLVE_DEV_MODE='0',EVOLVE_AI_CONFIG_KEYS='',EVOLVE_COACH_WORKER_ENABLED='0')
                source='import sys,socket;sys.path.insert(0,sys.argv[1]);socket.create_connection=lambda *a,**k: (_ for _ in ()).throw(RuntimeError("network forbidden"));from app import main'
                result=subprocess.run([sys.executable,'-I','-B','-c',source,str(root)],capture_output=True,text=True,env=env,timeout=20)
                self.assertNotEqual(0,result.returncode)
                self.assertFalse((Path(directory)/'owner.db').exists())


class RequestBodyTests(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI,Request
        from fastapi.testclient import TestClient
        app=FastAPI();app.add_middleware(BodyLimit,max_bytes=64)
        self.calls=[]
        @app.post('/json')
        async def json_body(body:dict):
            self.calls.append('json');return {'ok':True}
        @app.post('/bytes')
        async def raw_body(request:Request):
            data=await request.body();self.calls.append('bytes');return {'size':len(data)}
        self.client=TestClient(app)

    def test_declared_oversize_is_rejected_before_handler(self):
        response=self.client.post('/json',content=b'x'*65,headers={'Content-Type':'application/json'})
        self.assertEqual(413,response.status_code);self.assertEqual([],self.calls)

    def test_chunked_json_overflow_is_rejected_before_business_handler(self):
        def chunks():
            yield b'{"message":"'+b'x'*35
            yield b'x'*35+b'"}'
        response=self.client.post('/json',content=chunks(),headers={'Content-Type':'application/json'})
        self.assertEqual(413,response.status_code);self.assertEqual([],self.calls)

    def test_exact_limit_and_invalid_lengths(self):
        response=self.client.post('/bytes',content=b'x'*64)
        self.assertEqual(200,response.status_code);self.assertEqual(64,response.json()['size'])
        for size in ['-1','invalid']:
            response=self.client.post('/bytes',content=b'x',headers={'Content-Length':size})
            self.assertEqual(400,response.status_code)
