"""用户、口令和邀请码。每个用户一个口令、一个独立的数据库文件。

- EVOLVE_TOKEN 对应主数据库 EVOLVE_DB（自己用的那份，也是升级前的全部数据）
- 其他用户记在数据目录的 users.json 里，只存口令的 SHA-256；数据库是 users/<编号>.db
- 默认需要账号认证；仅 EVOLVE_DEV_MODE=1 且未启用密钥托管时允许本地匿名开发
- 邀请码记在 invites.json：一个码可以给几个人用，到期或人数满了就失效。
  朋友在 App 里填邀请码和名字，服务器建好用户、把口令直接发给 App

管理（在后端目录运行，服务器上用 deploy/user.sh）：
    python -m app.users invite [天数] [人数]  生成邀请码，默认 7 天内有效、最多 10 人
    python -m app.users invites               所有邀请码和使用情况
    python -m app.users revoke <邀请码>       提前作废邀请码（已经加入的人不受影响）
    python -m app.users add <编号>            直接新建用户，输出口令（只显示这一次）
    python -m app.users rotate <编号>         换一个新口令，旧口令立即失效（用户重装 App 丢了口令时用）
    python -m app.users remove <编号>         删除用户（数据库文件保留）
    python -m app.users list                  所有用户和今天的 AI 次数
"""
import fcntl
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from .db import DB_PATH  # noqa: E402

DATA_DIR = Path(DB_PATH).resolve().parent
USERS_FILE = Path(os.environ.get("EVOLVE_USERS", DATA_DIR / "users.json"))
INVITES_FILE = DATA_DIR / "invites.json"
LOCK_FILE = DATA_DIR / ".users.lock"
USERS_DIR = DATA_DIR / "users"
OWNER_TOKEN = os.environ.get("EVOLVE_TOKEN", "")

_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
# 邀请码去掉了容易看错的 0 O 1 I L，8 位约 40 bit，在线猜不出来
_CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_TIME = "%Y-%m-%d %H:%M"

_lock = threading.Lock()
_cache: tuple[float, dict[str, dict]] = (-1.0, {})


class InviteError(ValueError):
    pass


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def load() -> dict[str, dict]:
    """users.json 改了（加了人）不用重启，按修改时间重新读取"""
    global _cache
    try:
        mtime = USERS_FILE.stat().st_mtime
    except FileNotFoundError:
        return {}
    with _lock:
        if mtime != _cache[0]:
            _cache = (mtime, json.loads(USERS_FILE.read_text(encoding="utf-8")))
        return _cache[1]


def db_path(name: str) -> str:
    return str(USERS_DIR / f"{name}.db")


_UNSAFE_OWNER_TOKENS = frozenset({'change-me', 'changeme', 'password', '123456', 'admin',
                                  'secret', 'token', 'your-token', 'your_token'})


def unsafe_owner_token(value):
    return value.strip().lower() in _UNSAFE_OWNER_TOKENS


def development_mode():
    return os.environ.get('EVOLVE_DEV_MODE', '') == '1'


def validate_configuration():
    if OWNER_TOKEN and unsafe_owner_token(OWNER_TOKEN):
        raise RuntimeError('账号口令仍是公开示例值，请生成独立随机口令')
    if not OWNER_TOKEN and not load():
        if not development_mode() or os.environ.get('EVOLVE_AI_CONFIG_KEYS', '').strip():
            raise RuntimeError('请配置账号口令；无密钥托管的本地开发可显式设置 EVOLVE_DEV_MODE=1')


def resolve(token: str) -> str | None:
    """口令对应的数据库文件；口令不对返回 None"""
    users = load()
    if not OWNER_TOKEN and not users:
        # Credential custody cannot share the anonymous local-development database.
        return DB_PATH if development_mode() and not os.environ.get("EVOLVE_AI_CONFIG_KEYS", "").strip() else None
    if OWNER_TOKEN and not unsafe_owner_token(OWNER_TOKEN) and hmac.compare_digest(token, OWNER_TOKEN):
        return DB_PATH
    digest = _hash(token)
    for name, info in users.items():
        if hmac.compare_digest(digest, info["token_sha256"]):
            return db_path(name)
    return None


# ---------- 读写（后端和命令行可能同时改，用文件锁） ----------

@contextmanager
def _locked():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK_FILE, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def _set_token(users: dict[str, dict], name: str, **extra) -> str:
    token = secrets.token_urlsafe(24)
    old = users.get(name, {})
    users[name] = {**old, **extra, "token_sha256": _hash(token), "created": old.get("created", date.today().isoformat())}
    _write(USERS_FILE, users)
    return token


# ---------- 邀请码 ----------

def normalize_code(code: str) -> str:
    raw = re.sub(r"[\s-]", "", code).upper()
    return f"{raw[:4]}-{raw[4:]}" if len(raw) == 8 else raw


def _new_code(invites: dict) -> str:
    while True:
        code = normalize_code("".join(secrets.choice(_CODE_CHARS) for _ in range(8)))
        if code not in invites:
            return code


def create_invite(days: int, uses: int) -> dict:
    with _locked():
        invites = _read(INVITES_FILE)
        code = _new_code(invites)
        invites[code] = {
            "expires": (datetime.now() + timedelta(days=days)).strftime(_TIME),
            "max_uses": uses,
            "used": 0,
            "created": datetime.now().strftime(_TIME),
        }
        _write(INVITES_FILE, invites)
    return {"code": code, **invites[code]}


def share_invites(codes: list[str]) -> dict:
    """管理端合并同一期限的单人名额，重试同一批次不会多发邀请码。"""
    keys = [normalize_code(c) for c in codes]
    if len(keys) < 2 or len(set(keys)) != len(keys):
        raise InviteError("至少需要两个不同的单人邀请码")
    with _locked():
        invites = _read(INVITES_FILE)
        now = datetime.now().strftime(_TIME)
        members = [invites.get(k) for k in keys]
        if any(not m or m["max_uses"] != 1 or m["expires"] <= now for m in members):
            raise InviteError("只能合并未过期的单人邀请")
        if len({m["expires"] for m in members}) != 1:
            raise InviteError("单人邀请码到期时间不同")
        if any("group_code" in m for m in members):
            group = members[0].get("group_code")
            parent = invites.get(group)
            if (not parent or parent["expires"] <= now or parent["max_uses"] != len(keys)
                    or any(m.get("group_code") != group for m in members)):
                raise InviteError("邀请码已关联其他批次或群邀请已失效")
            return {"code": group, **parent}
        used = sum(m["used"] for m in members)
        if used >= len(keys):
            raise InviteError("这批名额已用完")
        group = _new_code(invites)
        invites[group] = {"max_uses": len(keys), "used": used, "created": now,
                          "expires": members[0]["expires"]}
        for member in members:
            member["group_code"] = group
        _write(INVITES_FILE, invites)
        return {"code": group, **invites[group]}


def _invite_limits(invites: dict, code: str, now: str) -> list[dict]:
    invite = invites.get(code)
    if not invite:
        raise InviteError("邀请码不对")
    limits = [invite]
    if "group_code" in invite:
        group = invites.get(invite["group_code"])
        if not group or "group_code" in group:
            raise InviteError("关联的群邀请已失效")
        limits.append(group)
    for limit in limits:
        if now >= limit["expires"]:
            raise InviteError("邀请码已过期，找管理员要个新的")
        if limit["used"] >= limit["max_uses"]:
            raise InviteError("这个邀请码的名额用完了，找管理员要个新的")
    return limits


def join(code: str, label: str) -> str:
    """用邀请码新建用户，返回口令。邀请码不对、过期或人数满了抛 InviteError"""
    code = normalize_code(code)
    label = re.sub(r"[\x00-\x1f\x7f]", "", label).strip()
    if not label or len(label) > 20:
        raise ValueError("名字要填，最多 20 个字")
    with _locked():
        invites = _read(INVITES_FILE)
        limits = _invite_limits(invites, code, datetime.now().strftime(_TIME))
        users = _read(USERS_FILE)
        while True:
            name = "u-" + secrets.token_hex(3)
            if name not in users:
                break
        token = _set_token(users, name, label=label, invite=code)
        for limit in limits:
            limit["used"] += 1
        _write(INVITES_FILE, invites)
    return token


# ---------- 命令行 ----------

def _calls_today(path: str) -> int:
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
            row = conn.execute("SELECT calls FROM ai_usage WHERE date = ?", (date.today().isoformat(),)).fetchone()
    except sqlite3.Error:  # 还没用过 / 旧版本数据库
        return 0
    return row[0] if row else 0


def _int(value: str | None, default: int, label: str) -> int:
    if value is None:
        return default
    if not value.isdigit() or int(value) <= 0:
        raise SystemExit(f"{label}要是正整数")
    return int(value)


def main(argv: list[str]) -> int:
    cmd, arg, arg2 = (argv + [None, None, None])[:3]
    if cmd == "list":
        print(f"（主用户）\t今天 AI {_calls_today(DB_PATH)} 次")
        for n, info in sorted(load().items(), key=lambda x: x[1].get("created", "")):
            via = f"\t邀请码 {info['invite']}" if info.get("invite") else ""
            print(f"{n}\t{info.get('label', '')}\t今天 AI {_calls_today(db_path(n))} 次\t创建于 {info.get('created', '?')}{via}")
        return 0
    if cmd == "invite":
        inv = create_invite(_int(arg, 7, "天数"), _int(arg2, 10, "人数"))
        print(f"邀请码：{inv['code']}\n有效期到 {inv['expires']}，最多 {inv['max_uses']} 人使用")
        return 0
    if cmd == "invites":
        now = datetime.now().strftime(_TIME)
        invites = _read(INVITES_FILE)
        for code, inv in sorted(invites.items(), key=lambda x: x[1]["created"]):
            try:
                limits = _invite_limits(invites, code, now)
                state = "有效" if len(limits) == 1 else "有效（占用群名额）"
            except InviteError as error:
                state = str(error).split("，")[0]
            print(f"{code}\t{state}\t已用 {inv['used']}/{inv['max_uses']}\t到 {inv['expires']}")
        return 0
    if cmd == "revoke" and arg:
        code = normalize_code(arg)
        with _locked():
            invites = _read(INVITES_FILE)
            if code not in invites:
                print(f"没有邀请码 {code}")
                return 1
            invites[code]["expires"] = datetime.now().strftime(_TIME)
            _write(INVITES_FILE, invites)
        print(f"已作废 {code}（已经加入的人不受影响）")
        return 0
    if cmd not in ("add", "rotate", "remove") or not arg:
        print(__doc__)
        return 2
    name = arg
    if not _NAME.match(name):
        print("编号只能用小写字母、数字、- 和 _，最长 32 个字符")
        return 2
    with _locked():
        users = _read(USERS_FILE)
        if cmd == "add":
            if name in users:
                print(f"{name} 已经存在；要换口令用 rotate")
                return 1
            print(_set_token(users, name))
        elif cmd == "rotate":
            if name not in users:
                print(f"没有用户 {name}")
                return 1
            print(_set_token(users, name))
        else:
            if users.pop(name, None) is None:
                print(f"没有用户 {name}")
                return 1
            _write(USERS_FILE, users)
            print(f"已删除 {name}，数据保留在 {db_path(name)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
