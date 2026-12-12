#!/usr/bin/env python3
"""Redacted secret scanning and public-package advisory checks. No provider calls."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
GITLEAKS_VERSION = '8.30.1'
GITLEAKS_SHA256 = {
    ('Linux', 'x86_64'): ('linux_x64', '551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb'),
    ('Darwin', 'arm64'): ('darwin_arm64', 'b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5'),
}
DEPENDENCY_FILES = frozenset({
    'backend/requirements.txt', 'gradle/libs.versions.toml', 'app/build.gradle.kts',
    'build.gradle.kts', 'settings.gradle.kts', 'gradle.properties',
    'scripts/security_scan.py', '.github/workflows/security.yml', '.github/dependabot.yml',
})


class ScanError(Exception):
    pass


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != 'https':
            raise ScanError('Security downloads require HTTPS')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), SecureRedirect())


def scope_needed(base, *, root=ROOT):
    if not base or base == '0' * 40:
        return True
    try:
        resolved = subprocess.check_output(['git', 'rev-parse', '--verify', '--end-of-options', base + '^{commit}'],
                                           cwd=root, stderr=subprocess.PIPE, text=True, timeout=20).strip()
        data = subprocess.check_output(['git', 'diff', '--name-only', '--no-renames', '-z', resolved, 'HEAD', '--'],
                                       cwd=root, stderr=subprocess.PIPE, timeout=20)
    except Exception:
        raise ScanError('Dependency scope could not be verified') from None
    paths = set(filter(None, data.decode().split('\0')))
    return any(path in DEPENDENCY_FILES or path.startswith('gradle/') for path in paths)


def download_scanner(directory):
    target = GITLEAKS_SHA256.get((platform.system(), platform.machine()))
    if not target:
        raise ScanError('Install Gitleaks locally or use the supported CI runner')
    suffix, expected = target
    name = 'gitleaks_' + GITLEAKS_VERSION + '_' + suffix + '.tar.gz'
    url = 'https://github.com/gitleaks/gitleaks/releases/download/v' + GITLEAKS_VERSION + '/' + name
    archive = Path(directory) / 'gitleaks.tar.gz'
    digest = hashlib.sha256()
    total = 0
    try:
        with opener().open(url, timeout=90) as source, archive.open('wb') as output:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > 20 * 1024 * 1024:
                    raise ScanError('Scanner download exceeded its size bound')
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != expected:
            raise ScanError('Scanner checksum verification failed')
        binary = Path(directory) / 'gitleaks'
        with tarfile.open(archive, 'r:gz') as package:
            entry = package.getmember('gitleaks')
            if not entry.isfile() or entry.issym():
                raise ScanError('Scanner archive entry is invalid')
            with package.extractfile(entry) as source, binary.open('wb') as output:
                shutil.copyfileobj(source, output)
        binary.chmod(0o700)
        return binary
    except ScanError:
        raise
    except Exception:
        raise ScanError('Verified scanner download failed; no unverified binary was run') from None


def scan_secrets(binary=None, *, runner=None, root=ROOT):
    runner = runner or subprocess.run
    with tempfile.TemporaryDirectory(prefix='evolve-security-scan-') as directory:
        binary = Path(binary) if binary else download_scanner(directory)
        report = Path(directory) / 'redacted.json'
        result = runner([str(binary), 'git', '--log-opts=--all', '--redact=100', '--no-banner',
                         '--log-level=error', '--report-format=json', '--report-path=' + str(report), str(root)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=180)
        if result.returncode not in (0, 1) or not report.is_file():
            raise ScanError('Secret scanner did not complete; error output withheld')
        try:
            rows = json.loads(report.read_text())
            if not isinstance(rows, list):
                raise ValueError()
            findings = [{'rule': row['RuleID'], 'path': row['File'], 'line': row['StartLine'],
                         'commit': row.get('Commit', '')} for row in rows]
        except Exception:
            raise ScanError('Secret scanner report could not be validated') from None
        if result.returncode == 1 and not findings:
            raise ScanError('Secret scanner returned inconsistent results')
        return {'check': 'secrets', 'passed': not findings, 'findings': findings,
                'secret_values_in_output': False}


def parse_android_report(text):
    if ' FAILED' in text or 'Could not resolve' in text:
        raise ScanError('Android dependency resolution is incomplete')
    packages = {}
    pattern = r'([A-Za-z0-9_.-]+):([A-Za-z0-9_.-]+):([0-9][^\s()]+)(?: -> ([^ ()\n]+))?'
    for group, artifact, declared, selected in re.findall(pattern, text):
        version = (selected or declared).rsplit(':', 1)[-1]
        if not re.fullmatch(r'[0-9][A-Za-z0-9._+\-]*', version):
            raise ScanError('Android dependency version is not resolved')
        name = group + ':' + artifact
        if name in packages and packages[name] != version:
            raise ScanError('Android dependency report contains conflicting resolved versions')
        packages[name] = version
    required = {'com.squareup.okhttp3:okhttp', 'com.squareup.okio:okio'}
    if not required <= packages.keys():
        raise ScanError('Resolved Android network dependencies are missing')
    return [{'package': {'ecosystem': 'Maven', 'name': name}, 'version': version}
            for name, version in sorted(packages.items())]


def python_packages():
    packages = {}
    for distribution in importlib.metadata.distributions():
        name = distribution.metadata['Name']
        if not name or not re.fullmatch(r'[A-Za-z0-9_.-]+', name):
            raise ScanError('Python package metadata is invalid')
        canonical = re.sub(r'[-_.]+', '-', name).lower()
        if canonical in packages and packages[canonical] != distribution.version:
            raise ScanError('Python package metadata has conflicting installed versions')
        packages[canonical] = distribution.version
    if not packages:
        raise ScanError('Python dependency inventory is empty')
    return [{'package': {'ecosystem': 'PyPI', 'name': name}, 'version': version}
            for name, version in sorted(packages.items())]


def query_advisories(queries):
    request = urllib.request.Request('https://api.osv.dev/v1/querybatch',
                                     data=json.dumps({'queries': queries}).encode(),
                                     headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with opener().open(request, timeout=45) as response:
            raw = response.read(5 * 1024 * 1024 + 1)
            if len(raw) > 5 * 1024 * 1024:
                raise ScanError('Advisory response exceeded its size bound')
            return json.loads(raw)
    except ScanError:
        raise
    except Exception:
        raise ScanError('Advisory service unavailable; security status is unknown') from None


def scan_dependencies(android_text, *, python_inventory=None, query=None):
    queries = (python_packages() if python_inventory is None else python_inventory) + parse_android_report(android_text)
    response = (query or query_advisories)(queries)
    results = response.get('results') if isinstance(response, dict) else None
    if not isinstance(results, list) or len(results) != len(queries):
        raise ScanError('Advisory response does not cover every queried package')
    findings = []
    for package, result in zip(queries, results):
        if not isinstance(result, dict) or result.get('next_page_token') or any(key in result for key in ('error', 'code', 'message')):
            raise ScanError('Advisory lookup is incomplete')
        advisories = result.get('vulns', [])
        if not isinstance(advisories, list) or any(not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'].strip() for row in advisories):
            raise ScanError('Advisory response format is invalid')
        if advisories:
            findings.append({**package, 'advisories': [row['id'] for row in advisories]})
    return {'check': 'dependencies', 'passed': not findings, 'packages_checked': len(queries),
            'findings': findings, 'source': 'OSV', 'code_or_credentials_uploaded': False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    secret = commands.add_parser('secrets'); secret.add_argument('--gitleaks')
    dependency = commands.add_parser('dependencies'); dependency.add_argument('--android-report', type=Path, required=True)
    scope = commands.add_parser('scope'); scope.add_argument('--base', default=''); scope.add_argument('--github-output', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'secrets':
            report = scan_secrets(args.gitleaks)
        elif args.command == 'dependencies':
            report = scan_dependencies(args.android_report.read_text())
        else:
            needed = scope_needed(args.base)
            if args.github_output:
                with args.github_output.open('a') as output:
                    output.write('needed=' + str(needed).lower() + '\n')
            report = {'check': 'scope', 'passed': True, 'dependencies_needed': needed}
        print(json.dumps(report))
        return 0 if report['passed'] else 1
    except Exception as error:
        message = str(error) if isinstance(error, ScanError) else 'Security check failed; private error output withheld'
        print(json.dumps({'passed': False, 'error': message}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
