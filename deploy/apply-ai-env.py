#!/usr/bin/env python3
"""Apply the operator-owned encryption key ring; never print key/file contents.

Local: python3 deploy/apply-ai-env.py --file /private/path/ai-secrets.env
Only comments, blank lines and one unquoted EVOLVE_AI_CONFIG_KEYS= assignment
are accepted. Uses existing gcloud login; no additional Python dependencies.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

VARIABLE = 'EVOLVE_AI_CONFIG_KEYS'
APP = Path('/opt/evolve')


class ApplyError(Exception):
    """Messages contain no supplied values or subprocess output."""


def parse_env(content, *, allow_empty=False):
    values = []
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        name, separator, value = line.partition('=')
        if not separator or name.strip() != VARIABLE or values:
            raise ApplyError('配置格式不正确：只允许一行 EVOLVE_AI_CONFIG_KEYS=。')
        values.append(value.strip())
    if len(values) != 1 or (not values[0] and not allow_empty):
        raise ApplyError('请先在文件中填写加密主密钥；尚未上传或重启。')
    if not values[0]:
        return ()
    keys = tuple(key.strip() for key in values[0].split(','))
    for key in keys:
        try:
            raw = base64.b64decode(key.encode('ascii'), altchars=b'-_', validate=True)
            valid = len(raw) == 32 and base64.urlsafe_b64encode(raw).decode() == key
        except (ValueError, UnicodeError):
            valid = False
        if not valid:
            raise ApplyError('主密钥格式不正确：需要 URL-safe Base64 编码的 32 字节随机密钥。')
    if len(set(keys)) != len(keys):
        raise ApplyError('密钥环中不能重复填写同一密钥。')
    return keys


def read_private(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, 'r', encoding='utf-8') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > 65536:
            raise ApplyError('配置必须是仅本人可读写的小型普通文件（权限 600）。')
        return source.read(65537)


def canonical(keys):
    return VARIABLE + '=' + ','.join(keys) + '\n'


def replace_private(target, content):
    descriptor, name = tempfile.mkstemp(prefix='.ai-secrets.', dir=target.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(name, 0o600)
        os.replace(name, target)
        parent = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def restart_service():
    subprocess.run(['systemctl', 'restart', 'evolve'], check=True,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40)


def healthy():
    for _ in range(25):
        try:
            active = subprocess.run(['systemctl', 'is-active', '--quiet', 'evolve'],
                                    capture_output=True, timeout=5).returncode == 0
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open('http://127.0.0.1:8000/health', timeout=2) as response:
                if active and response.status == 200 and json.load(response) == {'ok': True}:
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False


def apply_server(source, *, app=APP, restart=restart_service, health=healthy):
    keys = parse_env(read_private(source))
    target = app / 'ai-secrets.env'
    existed = os.path.lexists(target)
    previous = read_private(target) if existed else None
    old_keys = parse_env(previous, allow_empty=True) if previous is not None else ()
    if not set(old_keys).issubset(keys):
        raise ApplyError('为保留现有配置的解密能力，请保留旧密钥，并将新密钥放在首位。')
    replace_private(target, canonical(keys))
    try:
        restart()
        if not health():
            raise ApplyError('健康检查未通过。')
    except Exception:
        try:
            if existed:
                replace_private(target, previous)
            else:
                target.unlink()
            restart()
            recovered = health()
        except Exception:
            recovered = False
        if recovered:
            raise ApplyError('应用失败，已恢复原配置并重新启动。') from None
        raise ApplyError('应用失败；已尝试恢复原配置，需要检查服务状态。') from None


def cloud(arguments):
    try:
        result = subprocess.run(['gcloud', 'compute', *arguments], capture_output=True,
                                text=True, timeout=180)
    except Exception:
        raise ApplyError('连接服务器失败；请检查本机 gcloud 登录和网络。') from None
    if result.returncode:
        raise ApplyError('服务器操作失败；未显示私密配置或云凭据。')
    return result.stdout.strip()


def apply_remote(path, vm, zone):
    # Validate before the first network operation. Never pass keys as arguments.
    keys = parse_env(read_private(path))
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,62}', vm) or not re.fullmatch(r'[a-z0-9-]+', zone):
        raise ApplyError('服务器名称或区域格式不正确。')
    stage = None
    with tempfile.TemporaryDirectory(prefix='evolve-ai-env-') as directory:
        env_path = Path(directory) / 'ai-secrets.env'
        replace_private(env_path, canonical(keys))
        try:
            script = 'import os,tempfile; os.umask(0o077); print(tempfile.mkdtemp(prefix="evolve-ai-env.", dir="/tmp"))'
            stage = cloud(['ssh', vm, '--zone', zone, '--quiet', '--command',
                           'python3 -c ' + shlex.quote(script)])
            if not re.fullmatch(r'/tmp/evolve-ai-env\.[a-zA-Z0-9_-]{6,32}', stage):
                stage = None
                raise ApplyError('服务器未返回有效的私有临时目录。')
            cloud(['scp', '--zone', zone, '--quiet', str(env_path), str(Path(__file__).resolve()),
                   vm + ':' + stage + '/'])
            command = ['sudo', 'python3', stage + '/' + Path(__file__).name,
                       '--server', '--file', stage + '/ai-secrets.env']
            result = cloud(['ssh', vm, '--zone', zone, '--quiet', '--command', shlex.join(command)])
            if result != 'AI_ENV_APPLIED':
                raise ApplyError('服务器未确认配置生效；请检查服务状态。')
        finally:
            if stage is not None:
                cleanup = 'import shutil; shutil.rmtree(' + repr(stage) + ')'
                try:
                    cloud(['ssh', vm, '--zone', zone, '--quiet', '--command',
                           'sudo python3 -c ' + shlex.quote(cleanup)])
                except ApplyError:
                    print('私有临时文件清理未确认，请联系维护者。', file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(description='填写主密钥后安全同步并重启 Evolve 后端。')
    parser.add_argument('--file', type=Path, default=Path(__file__).with_name('ai-secrets.env'))
    parser.add_argument('--vm', default='evolve')
    parser.add_argument('--zone', default='us-west1-b')
    parser.add_argument('--server', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.server:
            if os.geteuid() != 0:
                raise ApplyError('服务器配置需要管理员权限。')
            apply_server(args.file)
            print('AI_ENV_APPLIED')
        else:
            apply_remote(args.file, args.vm, args.zone)
            print('主密钥已生效，后端健康检查通过。现在可在 App 内配置个人 AI API。')
        return 0
    except ApplyError as error:
        print(str(error), file=sys.stderr)
    except Exception:
        print('配置未成功应用；未输出文件内容或私密错误信息。', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
