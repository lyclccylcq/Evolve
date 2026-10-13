"""用户和口令。每个用户一个口令、一个独立的数据库文件。

- EVOLVE_TOKEN 对应主数据库 EVOLVE_DB（自己用的那份，也是升级前的全部数据）
- 其他用户记在数据目录的 users.json 里，只存口令的 SHA-256；数据库是 users/<名字>.db
- 两者都没配置时不校验口令，所有请求用主数据库（本地开发）

管理用户（在后端目录运行，服务器上用 deploy/user.sh）：
    python -m app.users add <名字>      新建用户，输出口令（只显示这一次）
    python -m app.users rotate <名字>   换一个新口令，旧口令立即失效
    python -m app.users remove <名字>   删除用户（数据库文件保留）
    python -m app.users list            所有用户和今天的 AI 次数
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from .db import DB_PATH  # noqa: E402

DATA_DIR = Path(DB_PATH).resolve().parent
USERS_FILE = Path(os.environ.get("EVOLVE_USERS", DATA_DIR / "users.json"))
USERS_DIR = DATA_DIR / "users"
OWNER_TOKEN = os.environ.get("EVOLVE_TOKEN", "")

_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

_lock = threading.Lock()
_cache: tuple[float, dict[str, dict]] = (-1.0, {})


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


def resolve(token: str) -> str | None:
    """口令对应的数据库文件；口令不对返回 None"""
    users = load()
    if not OWNER_TOKEN and not users:
        return DB_PATH
    if OWNER_TOKEN and hmac.compare_digest(token, OWNER_TOKEN):
        return DB_PATH
    digest = _hash(token)
    for name, info in users.items():
        if hmac.compare_digest(digest, info["token_sha256"]):
            return db_path(name)
    return None


# ---------- 命令行 ----------

def _save(users: dict[str, dict]) -> None:
    USERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = USERS_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(users, f, ensure_ascii=False, indent=2)
    tmp.replace(USERS_FILE)


def _new_token(users: dict[str, dict], name: str) -> str:
    token = secrets.token_urlsafe(24)
    users[name] = {"token_sha256": _hash(token), "created": users.get(name, {}).get("created", date.today().isoformat())}
    _save(users)
    return token


def _calls_today(path: str) -> int:
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
            row = conn.execute("SELECT calls FROM ai_usage WHERE date = ?", (date.today().isoformat(),)).fetchone()
    except sqlite3.Error:  # 还没用过 / 旧版本数据库
        return 0
    return row[0] if row else 0


def main(argv: list[str]) -> int:
    cmd, name = (argv + [None, None])[:2]
    users = dict(load())
    if cmd == "list":
        print(f"（主用户）\t今天 AI {_calls_today(DB_PATH)} 次")
        for n, info in sorted(users.items()):
            print(f"{n}\t今天 AI {_calls_today(db_path(n))} 次\t创建于 {info.get('created', '?')}")
        return 0
    if cmd not in ("add", "rotate", "remove") or not name:
        print(__doc__)
        return 2
    if not _NAME.match(name):
        print("名字只能用小写字母、数字、- 和 _，最长 32 个字符")
        return 2
    if cmd == "add":
        if name in users:
            print(f"{name} 已经存在；要换口令用 rotate")
            return 1
        print(_new_token(users, name))
    elif cmd == "rotate":
        if name not in users:
            print(f"没有用户 {name}")
            return 1
        print(_new_token(users, name))
    else:
        if users.pop(name, None) is None:
            print(f"没有用户 {name}")
            return 1
        _save(users)
        print(f"已删除 {name}，数据保留在 {db_path(name)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
