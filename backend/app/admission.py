"""Persistent per-installation invitation admission; stores no names, codes or tokens."""
import hashlib
import math
import os
from pathlib import Path
import sqlite3
import time
import uuid

from . import users

MAX_FAILURES = 5
LOCK_SECONDS = 600
ID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-4[0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"


class AdmissionBlocked(Exception):
    def __init__(self, seconds):
        self.retry_after = max(1, math.ceil(seconds))
        super().__init__("邀请码连续输错 5 次，请在 " + str(math.ceil(self.retry_after / 60)) + " 分钟后再试")


class AdmissionRejected(Exception):
    def __init__(self, message, remaining):
        self.remaining = remaining
        super().__init__(message + "，还可尝试 " + str(remaining) + " 次")


class Gate:
    def __init__(self, path, *, clock=time.time, max_unlocked=10000):
        self.path = Path(path)
        self.clock = clock
        self.max_unlocked = max_unlocked

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.close(descriptor)
        except FileExistsError:
            if self.path.is_symlink():
                raise OSError("Admission storage must be a regular file")
        os.chmod(self.path, 0o600)
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.execute("""CREATE TABLE IF NOT EXISTS admission_attempt (
            identity TEXT PRIMARY KEY, failures INTEGER NOT NULL,
            locked_until REAL NOT NULL, updated_at REAL NOT NULL)""")
        return connection

    def _clean(self, connection, identity, now):
        # A day without activity starts a fresh chain. An active lock is never evicted.
        connection.execute("DELETE FROM admission_attempt WHERE identity != ? AND updated_at < ? AND locked_until <= ?",
                           (identity, now - 86400, now))
        unlocked = connection.execute("SELECT count(*) FROM admission_attempt WHERE locked_until <= ?", (now,)).fetchone()[0]
        excess = unlocked - self.max_unlocked
        if excess > 0:
            connection.execute("""DELETE FROM admission_attempt WHERE identity IN (
                SELECT identity FROM admission_attempt WHERE identity != ? AND locked_until <= ?
                ORDER BY updated_at LIMIT ?)""", (identity, now, excess))

    def attempt(self, client_id, operation):
        parsed = uuid.UUID(client_id)
        if parsed.version != 4 or str(parsed) != client_id.lower():
            raise ValueError("加入信息无效，请升级 App 后重试")
        identity = hashlib.sha256(str(parsed).encode()).hexdigest()
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            now = self.clock()
            row = connection.execute("SELECT failures, locked_until, updated_at FROM admission_attempt WHERE identity=?", (identity,)).fetchone()
            failures = 0
            if row:
                failures, deadline, updated = row
                if deadline > now:
                    raise AdmissionBlocked(deadline - now)
                if deadline > 0 or updated < now - 86400:
                    failures = 0
            try:
                result = operation()
            except users.InviteError as error:
                failures += 1
                now = self.clock()
                deadline = now + LOCK_SECONDS if failures >= MAX_FAILURES else 0
                connection.execute("""INSERT INTO admission_attempt VALUES (?, ?, ?, ?)
                    ON CONFLICT(identity) DO UPDATE SET failures=excluded.failures,
                    locked_until=excluded.locked_until, updated_at=excluded.updated_at""",
                                   (identity, failures, deadline, now))
                self._clean(connection, identity, now)
                connection.commit()
                if deadline:
                    raise AdmissionBlocked(LOCK_SECONDS) from None
                raise AdmissionRejected(str(error), MAX_FAILURES - failures) from None
            connection.execute("DELETE FROM admission_attempt WHERE identity=?", (identity,))
            self._clean(connection, identity, now)
            connection.commit()
            return result
        finally:
            if connection.in_transaction:
                connection.rollback()
            connection.close()
