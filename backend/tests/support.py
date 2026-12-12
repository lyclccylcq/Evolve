"""测试公用：临时数据库、固定时钟、假的 Responses 输出。不读 .env、不联网、不调用真实模型。"""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 测试运行器已经给了隔离的临时目录（EVOLVE_DB 所在目录），所有测试数据都放在它下面，不改它的环境变量。
# 单独运行这些测试、没有运行器时，才自己建一个临时目录并补上环境变量（只补没有的）
if "EVOLVE_DB" not in os.environ:
    os.environ["EVOLVE_DB"] = str(Path(tempfile.mkdtemp(prefix="evolve-tests-")) / "main.db")
for key, value in (("EVOLVE_AI_DAILY_LIMIT", "0"), ("OPENAI_API_KEY", "sk-test-not-used"),
                   ("OPENAI_BASE_URL", "http://127.0.0.1:9/never-called")):
    os.environ.setdefault(key, value)
os.environ["EVOLVE_AI_CONFIG_KEYS"] = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
RUNNER_ROOT = Path(os.environ["EVOLVE_DB"]).resolve().parent
RUNNER_ROOT.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp(prefix="evolve-tests-", dir=RUNNER_ROOT))

if "app" not in sys.modules:
    import dotenv

    dotenv.load_dotenv = lambda *a, **k: False  # 不读真实的 .env

TOKENS = {"alice": "token-alice", "bob": "token-bob"}


def write_users_file() -> Path:
    """HTTP 测试用的两个合成用户，文件放在运行器目录下"""
    path = TMP / "users.json"
    path.write_text(json.dumps(
        {name: {"token_sha256": hashlib.sha256(t.encode()).hexdigest()} for name, t in TOKENS.items()}))
    return path


from app import ai, ai_config, clock, db, services as svc  # noqa: E402

_counter = [0]


def fresh_db() -> str:
    """每个测试一个新的临时数据库"""
    _counter[0] += 1
    path = str(TMP / f"case-{_counter[0]}.db")
    db.use(path)
    db.init_db()
    ai_config.save(ai_config.Config("https://api.example.com/v1/", "test-model", "responses", "test-key-" + str(_counter[0])))
    return path


def fc(name: str, args, call_id: str):
    return SimpleNamespace(type="function_call", name=name, call_id=call_id,
                           arguments=args if isinstance(args, str) else json.dumps(args, ensure_ascii=False))


def reasoning(tag: str = "r"):
    return SimpleNamespace(type="reasoning", id=f"rs_{tag}", encrypted_content=f"enc-{tag}")


def resp(*items, text: str = ""):
    return SimpleNamespace(output=list(items), output_text=text)


def say(text: str):
    return resp(SimpleNamespace(type="message", content=text), text=text)


def plan(mode: str, actions=(), question: str = "", call_id: str = "plan-1"):
    return resp(reasoning("plan"), fc("plan_actions", {"mode": mode, "actions": list(actions), "question": question}, call_id))


class Script:
    """按顺序返回预先写好的模型输出；元素是异常时抛出。记录每次调用的输入"""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.calls: list[dict] = []

    def __call__(self, messages, **kwargs):
        self.calls.append({"input": list(messages), **kwargs})
        if not self.steps:
            raise AssertionError("模型被多调用了一次")
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


def table_counts() -> dict:
    """所有业务表的行数和内容摘要（不含 AI 次数和聊天记录）"""
    out = {}
    with db.connect() as conn:
        tables = [r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for t in tables:
            if t in ("ai_usage", "chat_message", "sqlite_sequence"):
                continue
            rows = [tuple(r) for r in conn.execute(f"SELECT * FROM {t}")]
            out[t] = sorted(map(repr, rows))
    return out


WEEK = [
    {"name": "上肢（胸+三头）", "type": "strength", "focus": "胸",
     "exercises": [{"name": "杠铃卧推", "kind": "strength", "sets": 3, "reps": "8", "weight": 60}]},
    {"name": "有氧（中低强度）", "type": "cardio", "focus": "恢复",
     "exercises": [{"name": "椭圆机", "kind": "cardio", "sets": 1, "reps": "30分钟", "weight": 0}]},
    {"name": "下肢（股四头为主）", "type": "strength", "focus": "腿",
     "exercises": [{"name": "深蹲", "kind": "strength", "sets": 3, "reps": "5", "weight": 80}]},
    {"name": "休息", "type": "rest", "focus": "休息", "exercises": []},
    {"name": "上肢（胸+三头）", "type": "strength", "focus": "胸",
     "exercises": [{"name": "杠铃卧推", "kind": "strength", "sets": 3, "reps": "8", "weight": 60}]},
    {"name": "有氧（中低强度）", "type": "cardio", "focus": "恢复",
     "exercises": [{"name": "椭圆机", "kind": "cardio", "sets": 1, "reps": "30分钟", "weight": 0}]},
    {"name": "休息", "type": "rest", "focus": "休息", "exercises": []},
]


def make_program() -> dict:
    return svc.set_program("测试计划", "说明", json.loads(json.dumps(WEEK, ensure_ascii=False)))


class FakeResponseClient:
    """Only the SDK seam is replaced; real account selection/quota/vision gates still execute."""
    def __init__(self, create):
        self.responses = SimpleNamespace(create=create)
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
