#!/usr/bin/env python3
"""Select related code checks. Full checks require explicit major mode; no emulator."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BACKEND = {
    'admission': ('test_admission',), 'security': ('test_security', 'test_chat_photo', 'test_meal_photo'),
    'ai': ('test_coach_execution', 'test_stable_training', 'test_coach_review', 'test_chat_photo', 'test_meal_photo'),
    'ai_config': ('test_ai_config', 'test_ai_config_api', 'test_coach_review'),
    'ai_protocol': ('test_ai_protocol', 'test_ai_config', 'test_chat_photo', 'test_meal_photo', 'test_coach_execution'),
    'ai_transport': ('test_ai_transport', 'test_ai_protocol'),
    'main': ('test_day_lifecycle', 'test_coach_review.ReviewApiTests', 'test_admission', 'test_security', 'test_ai_config_api', 'test_chat_photo', 'test_meal_photo'),
    'services': ('test_day_lifecycle', 'test_stable_training', 'test_coach_review'),
    'db': ('test_day_lifecycle', 'test_stable_training'), 'users': ('test_day_lifecycle', 'test_security', 'test_admission'),
    '__init__': (), 'agent_execution': ('test_coach_execution',),
    'coach_review': ('test_coach_review',), 'plan_constraints': ('test_coach_review',),
    'training_review': ('test_stable_training', 'test_coach_review'),
    'clock': ('test_day_lifecycle', 'test_stable_training'),
    'equipment': ('test_coach_review', 'test_stable_training'),
    'meal_photo': ('test_meal_photo',), 'chat_photo': ('test_chat_photo',),
    'guides': ('test_coach_execution',), 'muscles': ('test_coach_execution',),
    'stats': ('test_coach_execution',),
}
HOST = {
    'security_scan': ('test_security_scan',),
    'verify_project': ('test_verify_project', 'test_verification_plan'),
    'verification_plan': ('test_verification_plan', 'test_system_test_workflow'),
    'ai_workflow': ('test_ai_workflow',),
    'ai_dispatch': ('test_ai_dispatch.AuthAndConfigTests', 'test_ai_dispatch.LocalPipelineTests'),
    'ai_handoff': ('test_ai_handoff',), 'ai_trace': ('test_ai_trace',),
    'verify_instrumentation': ('test_verify_instrumentation',),
}
JVM = {
    'AdmissionIdentity': ('AdmissionIdentityTest',), 'WelcomeViewModel': ('AdmissionIdentityTest', 'ModelsJsonTest'),
    'Prefs': ('AdmissionIdentityTest',),
    'AiSettingsForm': ('AiSettingsFormTest',),
    'ReportActivity': ('TrainingReportTextTest',), 'TrainingReportText': ('TrainingReportTextTest',),
    'MealPhotoActivity': ('MealEstimateTest',), 'MealEstimate': ('MealEstimateTest',),
    'Models': ('ModelsJsonTest',), 'ApiClient': ('ApiClientTimezoneTest', 'ModelsJsonTest'),
    'RestDeadline': ('RestDeadlineTest',), 'RestAlarm': ('RestAlarmManifestTest', 'RestDeadlineTest'),
    'RestAlarmReceiver': ('RestAlarmManifestTest',), 'BackgroundAccess': ('RestAlarmManifestTest',),
    'TimerService': ('RestDeadlineTest',), 'WorkoutTimer': ('RestDeadlineTest',),
    'activity_report': ('TrainingReportTextTest',), 'activity_meal_photo': ('MealEstimateTest',),
    'AndroidManifest': ('RestAlarmManifestTest',),
}


def git(root, *args):
    return subprocess.check_output(['git', *args], cwd=root, text=True,
                                   stderr=subprocess.PIPE, timeout=20).strip()


def revision(root, ref):
    return git(root, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}')


def changed_paths(root, base=None, head='HEAD', working=False):
    resolved_head = revision(root, head)
    base = base or os.environ.get('EVOLVE_VERIFY_BASE')
    resolved_base = revision(root, base) if base else git(root, 'merge-base', 'origin/main', resolved_head)
    names = git(root, 'diff', '--name-only', '--no-renames', '-z', resolved_base, resolved_head, '--').split('\0')
    if working:
        names += git(root, 'diff', '--name-only', '--no-renames', '-z', resolved_head, '--').split('\0')
        names += git(root, 'ls-files', '--others', '--exclude-standard', '-z').split('\0')
    return resolved_base, resolved_head, sorted(set(filter(None, names)))


def jvm_inventory(root):
    classes = {}
    for path in (root/'app/src/test').rglob('*.java'):
        package = re.search(r'^package\s+([\w.]+);', path.read_text(), re.MULTILINE)
        if package:
            classes[path.stem] = package[1] + '.' + path.stem
    return classes


def plan_for(paths, mode='minimal', root=ROOT):
    if mode not in ('minimal', 'major'):
        raise ValueError('Unknown verification mode')
    root = Path(root)
    backend, host, jvm, syntax, errors, notes = set(), set(), set(), set(), [], []
    android, smoke = False, False
    available = jvm_inventory(root)
    if mode == 'major':
        return {'mode': mode, 'paths': sorted(paths), 'backend': True, 'host': True, 'android': True,
                'backend_all': True, 'host_all': True, 'android_all': True,
                'backend_tests': [], 'host_tests': [], 'jvm_tests': [], 'syntax_files': [],
                'backend_smoke': True, 'backend_runtime': True, 'errors': [],
                'notes': ['Explicit major: full code checks; no emulator.'],
                'emulator': False, 'user_acceptance': 'PENDING_USER_DEVICE'}
    for name in paths:
        path = Path(name)
        if path.is_absolute() or '..' in path.parts:
            errors.append('Invalid changed path: ' + name); continue
        if name.startswith('backend/app/') and path.suffix == '.py':
            syntax.add(name)
            targets = BACKEND.get(path.stem)
            if targets is None:
                matching = 'test_' + path.stem
                targets = (matching,) if (root/'backend/tests'/(matching+'.py')).is_file() else ()
                if not targets: errors.append('Add related backend coverage/map for ' + name)
            backend.update(targets)
            smoke |= path.stem in ('main', 'db', 'users', '__init__')
        elif name.startswith('backend/tests/') and re.fullmatch(r'test_\w+\.py', path.name):
            backend.add(path.stem); syntax.add(name)
        elif name.startswith('backend/tests/') and path.suffix == '.py':
            syntax.add(name)
            notes.append('Shared test support: select the affected test files in this change.')
        elif name.startswith('backend/app/data/'):
            backend.add('test_coach_execution')
        elif name == 'backend/.env.example':
            backend.add('test_security')
        elif name == 'backend/requirements.txt':
            smoke = True
            notes.append('Dependency change: isolated startup/auth smoke, not the full backend suite.')
        elif name.startswith('scripts/tests/') and re.fullmatch(r'test_\w+\.py', path.name):
            host.add(path.stem); syntax.add(name)
        elif name.startswith('scripts/') and path.suffix == '.py':
            syntax.add(name); host.update(HOST.get(path.stem, ()))
        elif name == 'scripts/ai_dispatch_config.json':
            host.update(('test_ai_dispatch.AuthAndConfigTests', 'test_system_test_workflow'))
        elif name in ('.github/workflows/security.yml', '.github/dependabot.yml'):
            host.update(('test_security_scan', 'test_system_test_workflow', 'test_verification_plan'))
        elif name.startswith('.github/workflows/'):
            host.update(('test_system_test_workflow', 'test_verification_plan'))
        elif name == 'docs/ai/templates/task.spec.json':
            host.add('test_ai_workflow')
        elif name.startswith('app/src/androidTest/'):
            notes.append('Instrumented fixture changed: excluded from automatic tests; no emulator.')
        elif name.startswith('app/src/test/') and path.suffix == '.java':
            android = True
            if path.stem in available: jvm.add(available[path.stem])
        elif name.startswith('app/src/main/') or name in ('app/build.gradle.kts', 'build.gradle.kts', 'settings.gradle.kts', 'gradle.properties') or name.startswith('gradle/'):
            android = True
            jvm.update(available[key] for key in JVM.get(path.stem, ()) if key in available)
        elif name == 'deploy/apply-ai-env.py':
            host.add('test_apply_ai_env'); syntax.add(name)
        elif name in ('deploy/server/start.sh', 'deploy/server/fetch_secrets.py',
                      'deploy/server/install.sh', 'deploy/server/20-ai-secrets.conf',
                      'deploy/server/ai-secrets.env.example', 'deploy/server/evolve.service',
                      'deploy/create-vm.sh'):
            host.add('test_ai_secrets_startup')
            if path.suffix == '.py': syntax.add(name)
        elif path.suffix == '.py':
            syntax.add(name)
    host = {item for item in host if item.split('.')[0] not in host or '.' not in item}
    backend = {item for item in backend if item.split('.')[0] not in backend or '.' not in item}
    backend_needed = bool(backend or smoke or any(p.startswith('backend/') for p in syntax))
    return {'mode': mode, 'paths': sorted(paths), 'backend': backend_needed,
            'host': bool(host or any(not p.startswith('backend/') for p in syntax)),
            'android': android, 'backend_all': False, 'host_all': False, 'android_all': False,
            'backend_tests': sorted(backend), 'host_tests': sorted(host), 'jvm_tests': sorted(jvm),
            'syntax_files': sorted(syntax), 'backend_smoke': smoke,
            'backend_runtime': bool(backend or smoke), 'errors': errors,
            'notes': notes, 'emulator': False,
            'user_acceptance': 'PENDING_USER_DEVICE' if backend_needed or android else 'NOT_APPLICABLE'}


def ci_problems(needs):
    planner = needs.get('verification-plan', {})
    if planner.get('result') != 'success':
        return ['Verification planning did not succeed']
    issues = []
    for flag, job in [('backend', 'backend'), ('android', 'android'), ('host', 'workflow-tools')]:
        selected = planner.get('outputs', {}).get(flag)
        if selected not in ('true', 'false'):
            issues.append('Missing/invalid plan output: ' + flag)
        elif selected == 'true' and needs.get(job, {}).get('result') != 'success':
            issues.append('Required selected job did not pass: ' + job)
        elif selected == 'false' and needs.get(job, {}).get('result') != 'skipped':
            issues.append('Unselected job had unexpected result: ' + job)
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('minimal', 'major'), default='minimal')
    parser.add_argument('--base')
    parser.add_argument('--head', default='HEAD')
    parser.add_argument('--ci', action='store_true')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--github-output', type=Path)
    parser.add_argument('--summary', type=Path)
    parser.add_argument('--check-results', help='JSON needs object from CI aggregator')
    args = parser.parse_args()
    if args.check_results is not None:
        issues = ci_problems(json.loads(args.check_results))
        print('\n'.join(issues) if issues else 'Selected code checks PASS; user device acceptance remains separate.')
        return 1 if issues else 0
    base, head, paths = changed_paths(ROOT, args.base, args.head, working=not args.ci)
    if args.ci and (git(ROOT, 'status', '--porcelain', '--untracked-files=no') or head != os.environ.get('GITHUB_SHA')):
        raise ValueError('CI checkout is dirty or does not match GITHUB_SHA')
    plan = plan_for(paths, args.mode)
    plan.update(base=base, head=head)
    raw = json.dumps(plan, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True); args.output.write_text(raw)
    if args.github_output:
        with args.github_output.open('a') as out:
            for key in ('backend', 'host', 'android', 'backend_runtime'):
                out.write(key + '=' + str(plan[key]).lower() + '\n')
    if args.summary:
        with args.summary.open('a') as out:
            out.write('### Verification · ' + args.mode + '\n\n')
            out.write('Emulator: **NOT RUN**. Functional acceptance: **' + plan['user_acceptance'] + '**.\n\n')
            fence = chr(96) * 3
            out.write(fence + 'json\n' + raw + fence + '\n')
    print(raw, end='')
    return 2 if plan['errors'] else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print('BLOCKED: ' + str(error), file=sys.stderr); sys.exit(2)
