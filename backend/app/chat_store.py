"""教练文字记录。日常对话按本地业务日隔离，训练内的对话按会话隔离。"""
from . import clock
from .db import connect


def is_daily_thread(thread: str) -> bool:
    return not thread.startswith("session-")


def chat_history(thread: str, limit: int = 40, day: str | None = None) -> list[dict]:
    with connect() as conn:
        if is_daily_thread(thread):
            rows = conn.execute(
                "SELECT id, role, content, created_at, day FROM chat_message WHERE thread = ? AND day = ? "
                "ORDER BY id DESC LIMIT ?",
                (thread, day or clock.today().isoformat(), limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, role, content, created_at, day FROM chat_message WHERE thread = ? "
                "ORDER BY id DESC LIMIT ?",
                (thread, limit),
            ).fetchall()
    return [dict(r) for r in reversed(rows)]


def add_chat_message(thread: str, role: str, content: str, day: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO chat_message (thread, role, content, created_at, day) VALUES (?, ?, ?, ?, ?)",
            (thread, role, content, clock.stamp(), day or clock.today().isoformat()),
        )


def add_chat_exchange(thread: str, message: str, reply: str, day: str) -> None:
    """一次成功的问答原子落库，失败时整对回滚。"""
    stamp = clock.stamp()
    with connect() as conn:
        conn.executemany(
            "INSERT INTO chat_message (thread, role, content, created_at, day) VALUES (?, ?, ?, ?, ?)",
            [(thread, "user", message, stamp, day), (thread, "assistant", reply, stamp, day)],
        )


def clear_chat(thread: str) -> None:
    """日常对话只清今天的，以前的记录保留"""
    with connect() as conn:
        if is_daily_thread(thread):
            conn.execute("DELETE FROM chat_message WHERE thread = ? AND day = ?", (thread, clock.today().isoformat()))
        else:
            conn.execute("DELETE FROM chat_message WHERE thread = ?", (thread,))
