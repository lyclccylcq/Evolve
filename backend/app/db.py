"""SQLite 存储层。单用户应用，所以不需要 user 表。"""
import os
import sqlite3
from contextlib import contextmanager

DB_PATH = os.environ.get(
    "EVOLVE_DB", os.path.join(os.path.dirname(os.path.dirname(__file__)), "evolve.db")
)

SCHEMA = """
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

CREATE TABLE IF NOT EXISTS chat_message (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    thread     TEXT NOT NULL,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_chat_thread ON chat_message(thread, id);

-- 用户手动录入的力量数据（例如用 App 之前就知道的 1RM）；自动估算的部分从训练记录实时计算
CREATE TABLE IF NOT EXISTS lift_record (
    exercise   TEXT PRIMARY KEY,
    one_rm     REAL NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- 体重变化，每天一条
CREATE TABLE IF NOT EXISTS body_weight (
    date   TEXT PRIMARY KEY,
    weight REAL NOT NULL
);
"""

# 旧数据库升级：给已有表补列
MIGRATIONS = {
    "session": {
        "calories": "REAL",       # AI 估算的消耗热量
        "finished_at": "TEXT",
    },
}


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        for table, columns in MIGRATIONS.items():
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, decl in columns.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
