"""Related-scope, explicit-major and fail-closed execution checks; never a device test."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verification_plan as plans
import verify_project as verify


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='evolve-scope-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for package, name in [('ui','TrainingReportTextTest'),('ui','MealEstimateTest'),
                              ('data','ModelsJsonTest'),('timer','RestDeadlineTest'),
                              ('timer','RestAlarmManifestTest')]:
            p = self.root/'app/src/test/java/com/example/evolve'/package/(name+'.java')
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('package com.example.evolve.'+package+';\nclass '+name+' {}')

    def plan(self, paths, mode='minimal'):
        return plans.plan_for(paths, mode, self.root)

    def test_docs_do_not_select_product_checks_or_require_phone_acceptance(self):
        p = self.plan(['README.md','docs/ai/tasks/TASK-1234.json'])
        self.assertFalse(p['backend'] or p['android'] or p['host'])
        self.assertEqual('NOT_APPLICABLE', p['user_acceptance'])

    def test_report_change_selects_report_only_and_never_photos_or_timer(self):
        p = self.plan(['backend/app/coach_review.py','app/src/main/java/com/example/evolve/ui/ReportActivity.java'])
        self.assertEqual(['test_coach_review'], p['backend_tests'])
        self.assertEqual(['com.example.evolve.ui.TrainingReportTextTest'], p['jvm_tests'])
        self.assertFalse(p['backend_all'] or p['android_all'] or p['emulator'])

    def test_photo_and_timer_changes_select_their_own_existing_tests(self):
        photo = self.plan(['backend/app/meal_photo.py','app/src/main/java/com/example/evolve/ui/MealEstimate.java'])
        self.assertEqual(['test_meal_photo'], photo['backend_tests'])
        self.assertEqual(['com.example.evolve.ui.MealEstimateTest'], photo['jvm_tests'])
        timer = self.plan(['app/src/main/java/com/example/evolve/timer/RestAlarm.java'])
        self.assertEqual({'com.example.evolve.timer.RestDeadlineTest','com.example.evolve.timer.RestAlarmManifestTest'},set(timer['jvm_tests']))
        self.assertFalse(timer['backend'])

    def test_router_changes_keep_auth_smoke_and_domain_tests(self):
        for module, suite in [('training_api', 'test_day_plan'), ('coach_api', 'test_chat_photo'),
                              ('nutrition_api', 'test_nutrition')]:
            with self.subTest(module=module):
                p = self.plan(['backend/app/' + module + '.py'])
                self.assertEqual([], p['errors'])
                self.assertTrue(p['backend_smoke'])
                self.assertIn('test_architecture', p['backend_tests'])
                self.assertIn(suite, p['backend_tests'])
                self.assertFalse(p['backend_all'] or p['android'])

    def test_new_modules_select_storage_and_client_regressions(self):
        for name in ('LatestRequestTest', 'AccountScopeTest', 'ApiContractTest'):
            path = self.root / 'app/src/test/java/com/example/evolve/data' / (name + '.java')
            path.write_text('package com.example.evolve.data;\nclass ' + name + ' {}')
        ui = 'app/src/main/java/com/example/evolve/ui/'
        p = self.plan(['backend/app/session_reader.py', ui + 'DayPlanActivity.java', ui + 'StatsFragment.java'])
        self.assertIn('test_session_reader', p['backend_tests'])
        self.assertIn('test_coach_review', p['backend_tests'])
        self.assertEqual({'LatestRequestTest', 'AccountScopeTest', 'ApiContractTest', 'ModelsJsonTest'},
                         {name.split('.')[-1] for name in p['jvm_tests']})
        self.assertFalse(p['backend_all'] or p['android_all'] or p['emulator'])

    def test_layout_without_existing_unit_suite_compiles_and_leaves_effect_to_user(self):
        p = self.plan(['app/src/main/res/layout/fragment_profile.xml'])
        self.assertTrue(p['android'])
        self.assertEqual([],p['jvm_tests'])
        self.assertEqual('PENDING_USER_DEVICE',p['user_acceptance'])
        self.assertFalse(p['emulator'])

    def test_dependency_change_uses_isolated_smoke_without_full_backend(self):
        p = self.plan(['backend/requirements.txt'])
        self.assertTrue(p['backend_smoke'] and p['backend_runtime'])
        self.assertFalse(p['backend_all'])
        self.assertEqual([],p['backend_tests'])

    def test_personal_ai_modules_select_related_contracts_not_leaderboard(self):
        p = self.plan(['backend/app/ai_config.py', 'backend/app/ai_protocol.py', 'backend/app/ai_transport.py'])
        self.assertFalse(p['backend_all'] or p['emulator'])
        for name in ['test_ai_config', 'test_ai_config_api', 'test_ai_protocol', 'test_ai_transport']:
            self.assertIn(name, p['backend_tests'])
        self.assertNotIn('test_leaderboard', p['backend_tests'])

    def test_env_helper_and_startup_changes_select_operational_contracts(self):
        p=self.plan(['deploy/apply-ai-env.py','deploy/server/20-ai-secrets.conf','deploy/create-vm.sh'])
        self.assertEqual(['test_ai_secrets_startup','test_apply_ai_env'],p['host_tests'])
        self.assertFalse(p['backend'] or p['android'] or p['emulator'])

    def test_admission_and_auth_changes_select_isolation_body_and_image_regressions(self):
        p=self.plan(['backend/app/admission.py','backend/app/security.py','backend/app/users.py'])
        for suite in ['test_admission','test_security','test_day_lifecycle','test_chat_photo','test_meal_photo']:
            self.assertIn(suite,p['backend_tests'])
        self.assertFalse(p['backend_all'] or p['emulator'])

    def test_security_workflow_and_tool_have_meaningful_host_contracts(self):
        p=self.plan(['scripts/security_scan.py','.github/workflows/security.yml'])
        self.assertIn('test_security_scan',p['host_tests'])
        self.assertFalse(p['backend'] or p['android'])

    def test_unknown_backend_is_blocked_instead_of_expanding_to_full(self):
        p = self.plan(['backend/app/not_mapped.py'])
        self.assertTrue(p['errors'])
        self.assertFalse(p['backend_all'])
        self.assertEqual([],p['backend_tests'])

    def test_explicit_major_selects_full_code_checks_but_no_emulator(self):
        p = self.plan([], 'major')
        self.assertTrue(p['backend_all'] and p['host_all'] and p['android_all'])
        self.assertFalse(p['emulator'])
        changed = self.plan(['backend/app/main.py','backend/app/db.py','app/build.gradle.kts']*50)
        self.assertEqual('minimal',changed['mode'])
        self.assertFalse(changed['backend_all'] or changed['host_all'] or changed['android_all'])

    def test_workflow_changes_do_not_start_application_checks(self):
        p = self.plan(['.github/workflows/checks.yml','scripts/verification_plan.py'])
        self.assertTrue(p['host'])
        self.assertFalse(p['backend'] or p['android'])
        self.assertEqual(['test_system_test_workflow','test_verification_plan'],p['host_tests'])

    def test_full_module_and_its_class_are_not_run_twice(self):
        p = self.plan(['backend/app/main.py','backend/app/coach_review.py'])
        self.assertIn('test_coach_review',p['backend_tests'])
        self.assertNotIn('test_coach_review.ReviewApiTests',p['backend_tests'])

    def test_path_traversal_is_not_a_verification_target(self):
        self.assertTrue(self.plan(['../private.py'])['errors'])


class ExecutionTests(unittest.TestCase):
    def fake_plan(self, **update):
        p = plans.plan_for(['README.md'])
        p.update(update)
        return p

    def run_plan(self, p, part=None):
        with mock.patch.object(plans,'changed_paths',return_value=('a'*40,'b'*40,[])), \
             mock.patch.object(plans,'plan_for',return_value=p), \
             mock.patch.object(verify.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run, \
             mock.patch.object(verify,'android',return_value=0) as android, \
             mock.patch.object(verify,'backend_smoke',return_value=0) as backend, \
             contextlib.redirect_stdout(io.StringIO()):
            code = verify.run_profile('minimal',part=part)
        return code,run,android,backend

    def test_selected_jvm_runner_has_filters_and_no_instrumentation(self):
        code,run,android,backend = self.run_plan(self.fake_plan(android=True,jvm_tests=['com.example.evolve.ui.TrainingReportTextTest']))
        self.assertEqual(0,code)
        android.assert_called_once_with(None,[':app:assembleDebug',':app:testDebugUnitTest','--tests','com.example.evolve.ui.TrainingReportTextTest'])
        backend.assert_not_called()
        self.assertNotIn('connectedAndroidTest',str(android.call_args))

    def test_backend_runner_passes_only_explicit_modules_into_isolation(self):
        code,run,android,backend = self.run_plan(self.fake_plan(backend=True,backend_tests=['test_coach_review.ReviewApiTests']))
        self.assertEqual(0,code)
        backend.assert_called_once_with(None,tests=True,modules=['test_coach_review.ReviewApiTests'])
        android.assert_not_called()

    def test_failed_needed_job_stops_instead_of_starting_unrelated_checks(self):
        p = self.fake_plan(backend=True,backend_tests=['test_meal_photo'],android=True)
        with mock.patch.object(plans,'changed_paths',return_value=('a'*40,'b'*40,[])), \
             mock.patch.object(plans,'plan_for',return_value=p), \
             mock.patch.object(verify.subprocess,'run',return_value=SimpleNamespace(returncode=0)), \
             mock.patch.object(verify,'backend_smoke',return_value=1), \
             mock.patch.object(verify,'android') as android:
            self.assertEqual(1,verify.run_profile('minimal'))
        android.assert_not_called()

    def test_unknown_scope_executes_nothing(self):
        code,run,android,backend = self.run_plan(self.fake_plan(errors=['missing scope']))
        self.assertEqual(2,code)
        run.assert_not_called(); android.assert_not_called(); backend.assert_not_called()

    def test_dispatcher_preserves_task_base_for_minimum_scope(self):
        import ai_dispatch
        with mock.patch.object(ai_dispatch,'clean_env',return_value={}):
            env = ai_dispatch.verification_env({'verify_python':sys.executable,'base_sha':'a'*40})
        self.assertEqual('a'*40,env['EVOLVE_VERIFY_BASE'])

    def test_explicit_major_routes_all_code_groups_without_any_device_execution(self):
        p = plans.plan_for([], 'major')
        with mock.patch.object(plans,'changed_paths',return_value=('a'*40,'b'*40,[])), \
             mock.patch.object(plans,'plan_for',return_value=p), \
             mock.patch.object(verify.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as host, \
             mock.patch.object(verify,'backend_syntax',return_value=0), \
             mock.patch.object(verify,'backend_smoke',return_value=0) as backend, \
             mock.patch.object(verify,'android',return_value=0) as android:
            self.assertEqual(0,verify.run_profile('major'))
        self.assertEqual([mock.call(None),mock.call(None,tests=True,modules=None)],backend.call_args_list)
        android.assert_called_once_with(None,list(verify.ANDROID_TASKS))
        self.assertTrue(any('discover' in call.args[0] for call in host.call_args_list))
        self.assertNotIn('connectedAndroidTest',str(android.call_args))

    def test_foreign_or_dirty_ci_source_is_blocked_before_running_checks(self):
        import os
        for status, sha in [('', 'c'*40),(' M changed.py','b'*40)]:
            with mock.patch.object(plans,'changed_paths',return_value=('a'*40,'b'*40,[])), \
                 mock.patch.object(plans,'git',return_value=status), \
                 mock.patch.dict(os.environ,{'GITHUB_SHA':sha}), \
                 mock.patch.object(verify.subprocess,'run') as run:
                self.assertEqual(2,verify.run_profile('minimal',ci=True))
            run.assert_not_called()

    def test_invalid_source_syntax_is_failure_not_environment_skip(self):
        with mock.patch.object(sys,'argv',['verify_project.py','minimal']), \
             mock.patch.object(verify,'run_profile',side_effect=SyntaxError('synthetic syntax error')):
            self.assertEqual(1,verify.main())

    def test_ci_uses_one_selected_wrapper_build_without_requiring_local_cache(self):
        import os
        with tempfile.TemporaryDirectory(prefix='evolve-ci-wrapper-') as tmp:
            root = Path(tmp); sdk = root/'sdk'
            jar = sdk/'platforms/android-36/android.jar'
            jar.parent.mkdir(parents=True); jar.touch()
            with mock.patch.object(verify,'ROOT',root), \
                 mock.patch.object(verify,'select_java',return_value=root/'jdk'), \
                 mock.patch.object(verify,'java_major',return_value=17), \
                 mock.patch.dict(os.environ,{'GITHUB_ACTIONS':'true','ANDROID_HOME':str(sdk)},clear=True), \
                 mock.patch.object(verify.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run:
                self.assertEqual(0,verify.android(str(root/'empty-cache'),[':app:assembleDebug'],ci=True))
            command = run.call_args[0][0]
            self.assertEqual(['bash',str(root/'gradlew')],command[:2])
            self.assertEqual(':app:assembleDebug',command[-1])
            self.assertNotIn(':app:testDebugUnitTest',command)
            self.assertNotIn('--offline',command)
            self.assertEqual(1,run.call_count)

    def test_local_selected_build_keeps_cached_offline_wrapper_behavior(self):
        import os
        with tempfile.TemporaryDirectory(prefix='evolve-local-wrapper-') as tmp:
            root = Path(tmp); sdk = root/'sdk'; cache = root/'cache'
            jar = sdk/'platforms/android-36/android.jar'
            jar.parent.mkdir(parents=True); jar.touch()
            props = root/'gradle/wrapper/gradle-wrapper.properties'
            props.parent.mkdir(parents=True)
            props.write_text('distributionUrl=https://example.invalid/gradle-8.13-bin.zip')
            binary = cache/'wrapper/dists/gradle-8.13-bin/hash/gradle-8.13/bin/gradle'
            binary.parent.mkdir(parents=True); binary.touch()
            with mock.patch.object(verify,'ROOT',root), \
                 mock.patch.object(verify,'select_java',return_value=root/'jdk'), \
                 mock.patch.object(verify,'java_major',return_value=17), \
                 mock.patch.dict(os.environ,{'ANDROID_HOME':str(sdk)},clear=True), \
                 mock.patch.object(verify.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run:
                self.assertEqual(0,verify.android(str(cache),[':app:assembleDebug']))
            command = run.call_args[0][0]
            self.assertEqual(str(binary.resolve()),command[0])
            self.assertIn('--offline',command)
            self.assertEqual(':app:assembleDebug',command[-1])

    def test_ci_provisioning_cannot_enable_automatic_local_downloads(self):
        import os
        with mock.patch.dict(os.environ,{},clear=True), \
             mock.patch.object(verify,'select_java') as java:
            self.assertEqual(2,verify.android(ci=True))
        java.assert_not_called()

    def test_empty_or_invalid_backend_selection_never_falls_back_to_discovery(self):
        with tempfile.TemporaryDirectory(prefix='evolve-suite-') as tmp:
            root = Path(tmp)
            p = root/'backend/tests/test_selected.py';p.parent.mkdir(parents=True);p.touch()
            with mock.patch.object(verify,'ROOT',root), \
                 mock.patch.object(unittest.defaultTestLoader,'discover') as discover, \
                 mock.patch.object(unittest.defaultTestLoader,'loadTestsFromNames',return_value='selected') as selected:
                self.assertEqual('selected',verify.load_backend_suite(['test_selected']))
                selected.assert_called_once_with(['tests.test_selected'])
                for value in ([],['../private'],['test_missing'],[None]):
                    with self.assertRaises(ValueError):verify.load_backend_suite(value)
                discover.assert_not_called()
