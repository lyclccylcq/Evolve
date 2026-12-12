"""Synthetic invitation isolation, persistence and API compatibility contracts."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import unittest
import uuid
from unittest import mock

from .support import TMP
from app import admission, users


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='admission-', dir=TMP)
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'admission.db'
        self.now = 1000.0
        self.gate = admission.Gate(self.path, clock=lambda: self.now)
        self.identity = str(uuid.uuid4())

    @staticmethod
    def invalid():
        raise users.InviteError('邀请码不对')

    def lock(self):
        for index in range(4):
            with self.assertRaises(admission.AdmissionRejected) as result:
                self.gate.attempt(self.identity, self.invalid)
            self.assertEqual(4-index, result.exception.remaining)
        with self.assertRaises(admission.AdmissionBlocked) as result:
            self.gate.attempt(self.identity, self.invalid)
        self.assertEqual(600, result.exception.retry_after)

    def test_fifth_failure_locks_only_this_identity_before_invite_is_used(self):
        self.lock()
        operation = mock.Mock(return_value='synthetic-token')
        with self.assertRaises(admission.AdmissionBlocked):
            self.gate.attempt(self.identity, operation)
        operation.assert_not_called()
        self.assertEqual('synthetic-token', self.gate.attempt(str(uuid.uuid4()), operation))
        operation.assert_called_once()

    def test_new_gate_after_restart_retains_lock(self):
        self.lock()
        other = admission.Gate(self.path, clock=lambda: self.now)
        with self.assertRaises(admission.AdmissionBlocked):
            other.attempt(self.identity, lambda: self.fail('Locked operation must not run'))

    def test_locked_requests_never_extend_deadline_and_exact_expiry_resets(self):
        self.lock()
        self.now = 1599.999
        with self.assertRaises(admission.AdmissionBlocked) as result:
            self.gate.attempt(self.identity, self.invalid)
        self.assertEqual(1, result.exception.retry_after)
        self.now = 1600.0
        with self.assertRaises(admission.AdmissionRejected) as result:
            self.gate.attempt(self.identity, self.invalid)
        self.assertEqual(4, result.exception.remaining)

    def test_success_resets_chain_and_unrelated_validation_failure_does_not(self):
        for _ in range(3):
            with self.assertRaises(admission.AdmissionRejected):self.gate.attempt(self.identity, self.invalid)
        self.assertEqual('synthetic-token', self.gate.attempt(self.identity, lambda: 'synthetic-token'))
        with self.assertRaises(admission.AdmissionRejected) as result:self.gate.attempt(self.identity, self.invalid)
        self.assertEqual(4, result.exception.remaining)
        with self.assertRaises(ValueError):self.gate.attempt(self.identity, lambda: (_ for _ in ()).throw(ValueError('synthetic name validation')))
        with self.assertRaises(admission.AdmissionRejected) as result:self.gate.attempt(self.identity, self.invalid)
        self.assertEqual(3, result.exception.remaining)

    def test_concurrent_failures_are_atomic(self):
        def attempt(_):
            try:admission.Gate(self.path, clock=lambda: self.now).attempt(self.identity, self.invalid)
            except admission.AdmissionRejected:return 'rejected'
            except admission.AdmissionBlocked:return 'locked'
        with ThreadPoolExecutor(max_workers=5) as pool:results=list(pool.map(attempt, range(5)))
        self.assertEqual(4, results.count('rejected'))
        self.assertEqual(1, results.count('locked'))
        with sqlite3.connect(self.path) as connection:
            self.assertEqual(5, connection.execute('SELECT failures FROM admission_attempt').fetchone()[0])

    def test_private_storage_has_only_hashed_identity_and_bounded_inactive_state(self):
        with self.assertRaises(admission.AdmissionRejected):self.gate.attempt(self.identity, self.invalid)
        with sqlite3.connect(self.path) as connection:
            rows=connection.execute('SELECT * FROM admission_attempt').fetchall()
        self.assertNotIn(self.identity, str(rows))
        self.assertEqual(64, len(rows[0][0]))
        self.assertEqual(0o600, self.path.stat().st_mode & 0o777)
        self.lock_another = str(uuid.uuid4())
        bounded = admission.Gate(self.path, clock=lambda: self.now, max_unlocked=2)
        for _ in range(5):
            with self.assertRaises(admission.AdmissionRejected):bounded.attempt(str(uuid.uuid4()), self.invalid)
        with sqlite3.connect(self.path) as connection:
            self.assertLessEqual(connection.execute('SELECT count(*) FROM admission_attempt').fetchone()[0],2)

    def test_stale_unlocked_chain_expires_without_weakening_active_locks(self):
        with self.assertRaises(admission.AdmissionRejected):self.gate.attempt(self.identity, self.invalid)
        self.now += 86401
        with self.assertRaises(admission.AdmissionRejected) as result:self.gate.attempt(self.identity, self.invalid)
        self.assertEqual(4, result.exception.remaining)


class AdmissionApiTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from app import main
        self.main = main
        self.tmp = tempfile.TemporaryDirectory(prefix='admission-api-', dir=TMP)
        self.addCleanup(self.tmp.cleanup)
        self.now = 1000.0
        self.gate = admission.Gate(Path(self.tmp.name)/'gate.db', clock=lambda: self.now)
        patch = mock.patch.object(main, '_admission', self.gate);patch.start();self.addCleanup(patch.stop)
        self.identity = str(uuid.uuid4())
        def join(code,name):
            if code=='VALID-CODE':return 'synthetic-admission-token'
            raise users.InviteError('邀请码不对')
        self.join = mock.Mock(side_effect=join)
        patch=mock.patch.object(users,'join',self.join);patch.start();self.addCleanup(patch.stop)
        self.client=TestClient(main.app)

    def request(self,identity=None,code='BAD-CODE',name='audit'):
        return self.client.post('/api/join',json={'client_id':identity or self.identity,'code':code,'name':name})

    def test_five_failures_name_or_code_changes_do_not_reset_other_client_same_ip_can_join(self):
        for attempt in range(4):
            response=self.request(code='BAD-'+str(attempt),name='name-'+str(attempt))
            self.assertEqual(400,response.status_code)
            self.assertEqual(4-attempt,response.json()['remaining_attempts'])
        response=self.request()
        self.assertEqual(429,response.status_code);self.assertEqual('600',response.headers['retry-after'])
        before=self.join.call_count
        self.assertEqual(429,self.request(code='VALID-CODE',name='another-name').status_code)
        self.assertEqual(before,self.join.call_count)
        self.assertEqual(200,self.request(str(uuid.uuid4()),code='VALID-CODE').status_code)
        self.now += 600
        self.assertEqual(200,self.request(code='VALID-CODE').status_code)

    def test_legacy_clients_are_guided_to_upgrade_without_consuming_invites(self):
        response=self.client.post('/api/join',json={'code':'VALID-CODE','name':'audit'})
        self.assertEqual(426,response.status_code);self.assertIn('1.24',response.json()['detail'])
        self.join.assert_not_called()

    def test_input_bounds_and_errors_do_not_echo_submitted_values(self):
        for patch in [{'client_id':'PRIVATE-SENTINEL'},{'name':'PRIVATE-SENTINEL'*3},{'code':'PRIVATE-SENTINEL'*5},{'api_key':'PRIVATE-SENTINEL'}]:
            response=self.client.post('/api/join',json={'client_id':self.identity,'code':'BAD','name':'audit',**patch})
            self.assertEqual(422,response.status_code)
            self.assertNotIn('PRIVATE-SENTINEL',response.text)
        self.join.assert_not_called()

    def test_storage_failure_is_sanitized(self):
        for error in [OSError('PRIVATE-SENTINEL'),sqlite3.OperationalError('PRIVATE-SENTINEL')]:
            with mock.patch.object(self.gate,'_connect',side_effect=error):
                response=self.request()
            self.assertEqual(503,response.status_code);self.assertNotIn('PRIVATE-SENTINEL',response.text)
