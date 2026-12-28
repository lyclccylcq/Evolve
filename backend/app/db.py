"""SQLite 存储层。每个用户一个独立的数据库文件，所以表里不需要 user_id。

当前请求用哪个文件由 use() 设置（main.py 按口令选择），connect() 都连到它。
"""
import os
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar

# 主数据库：EVOLVE_TOKEN 对应的用户（也是升级前唯一的那份数据），也用来定位数据目录
DB_PATH = os.environ.get(
    "EVOLVE_DB", os.path.join(os.path.dirname(os.path.dirname(__file__)), "evolve.db")
)

_current: ContextVar[str] = ContextVar("evolve_db", default=DB_PATH)


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


def write_lock(conn) -> None:
    """立即拿到数据库写锁，之后的「先查再写」在同一个事务里完成"""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")


def use(path: str) -> None:
    """之后这个请求（包括它的后台任务）里的 connect() 都连到 path"""
    _current.set(path)


def current_path() -> str:
    """当前请求绑定的数据库路径；跨用户只读统计用它识别自己，不切换请求上下文。"""
    return _current.get()


# The worker binds a receipt key only while processing a queued conversation.
active_job: ContextVar[str | None] = ContextVar("active_job", default=None)


def check_job(conn):
    key = active_job.get()
    if key and not conn.execute("SELECT 1 FROM ai_task WHERE request_id=? AND state='running'", (key,)).fetchone():
        raise Conflict("对话已清除，本次任务已停止")


SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_task (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT UNIQUE NOT NULL,
    thread TEXT NOT NULL, message TEXT NOT NULL, photo INTEGER NOT NULL, fingerprint TEXT NOT NULL,
    zone TEXT NOT NULL, day TEXT NOT NULL, state TEXT NOT NULL, stage TEXT NOT NULL DEFAULT '',
    attempt INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, started REAL, finished REAL,
    detail TEXT NOT NULL DEFAULT '', code TEXT NOT NULL DEFAULT '', result TEXT, timing TEXT, retry_of TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS ai_task_pending ON ai_task(state, seq);
CREATE TABLE IF NOT EXISTS set_submission (
    request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, set_id INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS profile (
    id   INTEGER PRIMARY KEY CHECK (id = 1),
    data TEXT NOT NULL DEFAULT '{}'
);

-- AI 制定的固定训练规划：days 是一个循环，按顺序轮换
CREATE TABLE IF NOT EXISTS program (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    days        TEXT NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- 某一天实际进行的训练
CREATE TABLE IF NOT EXISTS session (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    date       TEXT NOT NULL,
    title      TEXT NOT NULL,
    program_id INTEGER,
    day_index  INTEGER,
    status     TEXT NOT NULL DEFAULT 'active',
    notes      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS session_exercise (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
    position      INTEGER NOT NULL,
    name          TEXT NOT NULL,
    target_sets   INTEGER NOT NULL DEFAULT 3,
    target_reps   TEXT NOT NULL DEFAULT '',
    target_weight REAL NOT NULL DEFAULT 0,
    rest_sec      INTEGER NOT NULL DEFAULT 90,
    notes         TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS set_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    exercise_id INTEGER NOT NULL REFERENCES session_exercise(id) ON DELETE CASCADE,
    weight      REAL NOT NULL,
    reps        INTEGER NOT NULL,
    rpe         REAL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS diet_plan (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    data       TEXT NOT NULL,
    active     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS meal_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    meal        TEXT NOT NULL,
    description TEXT NOT NULL,
    calories    REAL NOT NULL DEFAULT 0,
    protein_g   REAL NOT NULL DEFAULT 0,
    carbs_g     REAL NOT NULL DEFAULT 0,
    fat_g       REAL NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- Persistent per-account meal write deduplication; retain tombstones after deletion.
CREATE TABLE IF NOT EXISTS meal_submission (
    request_id  TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    meal_id     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_message (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    thread     TEXT NOT NULL,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_chat_thread ON chat_message(thread, id);

-- 旧版的手动 1RM 记录，启动时会迁移到 strength 表
CREATE TABLE IF NOT EXISTS lift_record (
    exercise   TEXT PRIMARY KEY,
    one_rm     REAL NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- 力量数据：每个动作 / 器械的当前工作重量。完成训练后自动更新为这次的最佳组，也可以手动修改
CREATE TABLE IF NOT EXISTS strength (
    exercise    TEXT PRIMARY KEY,
    weight      REAL NOT NULL,
    reps        INTEGER NOT NULL,
    prev_weight REAL,
    prev_reps   INTEGER,
    source      TEXT NOT NULL DEFAULT 'session',  -- session | manual
    date        TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT ''
);

-- 用户拥有 / 可用的器材（id 见 equipment.py）
CREATE TABLE IF NOT EXISTS equipment_owned (
    id TEXT PRIMARY KEY
);

-- 动作属于哪个肌群（规则或 AI 判断后缓存）
CREATE TABLE IF NOT EXISTS exercise_muscle (
    exercise       TEXT PRIMARY KEY,
    primary_muscle TEXT NOT NULL,
    secondary      TEXT NOT NULL DEFAULT '[]',
    source         TEXT NOT NULL DEFAULT 'rule'
);

-- 训练报告：完成训练后 AI 生成的分析
CREATE TABLE IF NOT EXISTS session_report (
    session_id INTEGER PRIMARY KEY REFERENCES session(id) ON DELETE CASCADE,
    status     TEXT NOT NULL DEFAULT 'pending',  -- pending | ready | failed
    content    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- 动作指导缓存：中文做法 + 对应的 free-exercise-db 动作（图片）
CREATE TABLE IF NOT EXISTS exercise_guide (
    name       TEXT PRIMARY KEY,
    source_id  TEXT,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- 每天调用 AI 的次数，用于每日上限；「删除数据」不会清掉它
CREATE TABLE IF NOT EXISTS ai_usage (
    date  TEXT PRIMARY KEY,
    calls INTEGER NOT NULL DEFAULT 0
);

-- 体重变化，每天一条
CREATE TABLE IF NOT EXISTS body_weight (
    date   TEXT PRIMARY KEY,
    weight REAL NOT NULL
);

-- 单日处方和取消标记互相独立。取消后恢复训练仍沿用原先编辑的动作。
CREATE TABLE IF NOT EXISTS day_plan (
    date TEXT PRIMARY KEY,
    plan TEXT NOT NULL,
    updated_ns INTEGER NOT NULL
);

-- 保存一次计划变更涉及的原始处方，撤销按后进先出执行。
CREATE TABLE IF NOT EXISTS plan_snapshot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    revision TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    previous TEXT NOT NULL,
    expected TEXT NOT NULL,
    review_id INTEGER
);

CREATE TABLE IF NOT EXISTS day_override (
    date       TEXT PRIMARY KEY,
    status     TEXT NOT NULL DEFAULT 'cancelled',
    reason     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 每组的实际表现：只从 set_log 来，训练完成或之后补记时按这次训练当前的记录重写，revision 是那时的数据版本
CREATE TABLE IF NOT EXISTS set_performance (
    set_id        INTEGER PRIMARY KEY,
    session_id    INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
    exercise_id   INTEGER NOT NULL,
    exercise      TEXT NOT NULL,
    set_index     INTEGER NOT NULL,
    date          TEXT NOT NULL,
    weight        REAL NOT NULL,
    reps          INTEGER NOT NULL,
    rpe           REAL,
    target_weight REAL,
    target_reps   TEXT,
    revision      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_performance_exercise ON set_performance(exercise, date);

-- 每次训练的复盘：事实同步到了哪个数据版本、每个动作下次目标的评估结果
CREATE TABLE IF NOT EXISTS session_review (
    session_id INTEGER PRIMARY KEY REFERENCES session(id) ON DELETE CASCADE,
    revision   TEXT NOT NULL,
    synced_at  TEXT NOT NULL,
    adoption   TEXT NOT NULL DEFAULT 'none',  -- adopted：这次训练让某个动作采用了新的下次目标 | none
    detail     TEXT NOT NULL DEFAULT '{}'
);

-- 每周汇总（week_start 是那一周的周一）：次数、容量、各动作的组数和最佳组，和上一周比
CREATE TABLE IF NOT EXISTS weekly_review (
    week_start TEXT PRIMARY KEY,
    revision   TEXT NOT NULL,
    data       TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 按规则采用的下次目标重量，和实际表现、历史训练分开存；只用于之后新建的、处方签名相同的训练
CREATE TABLE IF NOT EXISTS next_target (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    exercise        TEXT NOT NULL,
    template_sig    TEXT NOT NULL,
    weight          REAL NOT NULL,
    previous_weight REAL NOT NULL,
    rule            TEXT NOT NULL,
    iso_week        TEXT NOT NULL,
    sources         TEXT NOT NULL,                   -- [{session_id, revision}]：依据的两次训练和当时的数据版本
    status          TEXT NOT NULL DEFAULT 'active',  -- active | superseded | revoked | invalidated
    created_at      TEXT NOT NULL,
    UNIQUE (exercise, iso_week)
);

-- 个人签到只记录业务日期，不创建训练记录
CREATE TABLE IF NOT EXISTS daily_check_in (
    day TEXT PRIMARY KEY NOT NULL
);

-- 简单的键值设置，例如用户设备的时区
CREATE TABLE IF NOT EXISTS app_setting (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

COACH_SCHEMA = """
CREATE TABLE IF NOT EXISTS coach_job (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 kind TEXT NOT NULL,
 source_id INTEGER NOT NULL DEFAULT 0,
 event_key TEXT NOT NULL,
 input_hash TEXT NOT NULL,
 snapshot TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'queued',
 attempts INTEGER NOT NULL DEFAULT 0,
 available_at REAL NOT NULL,
 lease_until REAL NOT NULL DEFAULT 0,
 claim_token TEXT NOT NULL DEFAULT '',
 manual INTEGER NOT NULL DEFAULT 0,
 trigger TEXT NOT NULL,
 result TEXT NOT NULL DEFAULT '{}',
 error TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL,
 updated_at REAL NOT NULL DEFAULT 0,
 UNIQUE(kind, source_id, input_hash, event_key)
);
CREATE INDEX IF NOT EXISTS idx_coach_job_pending ON coach_job(status, available_at);
CREATE TABLE IF NOT EXISTS coach_plan_version (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 job_id INTEGER NOT NULL UNIQUE,
 event_key TEXT NOT NULL UNIQUE,
 evidence_key TEXT UNIQUE,
 program_id INTEGER NOT NULL,
 before_plan TEXT NOT NULL,
 after_plan TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'applied',
 created_at TEXT NOT NULL,
 undone_at TEXT
);
-- 每次确认的相同处方只有一条跟进。训练、版本或账号证据删除时一并清除。
CREATE TABLE IF NOT EXISTS coach_weight_followup (
 version_id INTEGER NOT NULL REFERENCES coach_plan_version(id) ON DELETE CASCADE,
 template_sig TEXT NOT NULL,
 decision TEXT NOT NULL,
 after_session_id INTEGER NOT NULL,
 source_id INTEGER REFERENCES session(id) ON DELETE CASCADE,
 source_revision TEXT,
 session_id INTEGER REFERENCES session(id) ON DELETE CASCADE,
 revision TEXT,
 observation TEXT,
 state TEXT NOT NULL DEFAULT 'waiting',
 PRIMARY KEY(version_id,template_sig)
);
CREATE INDEX IF NOT EXISTS idx_weight_followup_session ON coach_weight_followup(session_id);
CREATE INDEX IF NOT EXISTS idx_weight_followup_state ON coach_weight_followup(state);
CREATE TABLE IF NOT EXISTS coach_usage (
 date TEXT PRIMARY KEY,
 calls INTEGER NOT NULL DEFAULT 0
);
"""


# 旧数据库升级：给已有表补列
MIGRATIONS = {
    "coach_job": {
        "updated_at": "REAL NOT NULL DEFAULT 0",
    },
    "session": {
        "calories": "REAL",       # AI 估算的消耗热量
        "finished_at": "TEXT",
        "stretch_minutes": "INTEGER NOT NULL DEFAULT 0",
    },
    "session_exercise": {
        # warmup 热身 | strength 力量 | core 核心 | cardio 有氧 | stretch 拉伸
        "kind": "TEXT NOT NULL DEFAULT 'strength'",
        # 按周计划原样复制时的处方签名（见 training_review.template_sig）；教练改过、临时加的动作为空
        "prescription_sig": "TEXT",
        # template：按周计划；adopted：用了按规则采用的下次目标（next_target_id）；edited：之后改过目标；空：教练 / 手动安排
        "target_source": "TEXT NOT NULL DEFAULT ''",
        "next_target_id": "INTEGER",
    },
    "session_report": {
        # 生成报告时这次训练的数据版本；生成期间记录又变了，报告标记为过期
        "revision": "TEXT",
        "generated_date": "TEXT",
        "details": "TEXT NOT NULL DEFAULT ''",
        "coach_job_id": "INTEGER",
    },
    "chat_message": {
        # 日常对话属于哪一天（用户时区的业务日期）；旧记录为空，保留但不出现在「今天」的对话里
        "day": "TEXT",
    },
}


def init_db() -> set[str]:
    """建表并补列，返回这次新加的列（"表.列"），用于只执行一次的数据回填"""
    added: set[str] = set()
    with connect() as conn:
        conn.executescript(SCHEMA + COACH_SCHEMA)
        for table, columns in MIGRATIONS.items():
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, decl in columns.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                    added.add(f"{table}.{name}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_day ON chat_message(thread, day, id)")
        # 旧版手动录入的 1RM 转成力量数据（按 1 次记）
        conn.execute(
            "INSERT OR IGNORE INTO strength (exercise, weight, reps, source, date, note) "
            "SELECT exercise, one_rm, 1, 'manual', substr(updated_at, 1, 10), note FROM lift_record"
        )
        conn.execute("DELETE FROM lift_record")
    return added


_batch: ContextVar[tuple[str, sqlite3.Connection] | None] = ContextVar("write_batch", default=None)


@contextmanager
def write_batch():
    """只包围本地执行。使同一条指令的写入、回读和整批快照共享一次提交。"""
    with connect() as conn:
        write_lock(conn)
        check_job(conn)
        token = _batch.set((current_path(), conn))
        try:
            yield conn
        finally:
            _batch.reset(token)


@contextmanager
def connect():
    batch = _batch.get()
    if batch is not None:
        path, conn = batch
        if path != current_path():
            raise Conflict("账号已切换，请重新打开计划")
        # 执行器可捕获单个工具的错误。回滚这一项后仍允许独立的其他步骤执行。
        conn.execute("SAVEPOINT tool_step")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK TO tool_step")
            raise
        finally:
            conn.execute("RELEASE tool_step")
        return
    conn = sqlite3.connect(_current.get())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


@contextmanager
def read_snapshot():
    """同一请求中用多条 SELECT 构造一个结果时，让它们看到同一版数据。
    已持有写事务的调用者应直接传现有连接，避免跨连接读取尚未提交的内容。
    """
    with connect() as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN")
        yield conn
