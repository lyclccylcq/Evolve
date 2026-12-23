"""Single-process, fair admission for all model work. Never park a web worker in the queue."""
import asyncio
import logging
import os
import threading
from collections import OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from functools import partial
from time import monotonic

from . import ai_config, db

MAX_WAITING = 5
MAX_WAIT = 15 * 60
log = logging.getLogger("evolve.dispatch")


in_lane = ContextVar("ai_worker", default=False)


def _invoke(fn, *args, **kwargs):
    token = in_lane.set(True)
    try:
        return fn(*args, **kwargs)
    finally:
        in_lane.reset(token)


class Full(ai_config.AIConfigError):
    def __init__(self):
        super().__init__("AI 任务队列已满，请等待或取消排队任务再试", "queue_full", 429)


@dataclass
class Work:
    call: object
    result: Future
    queued: float
    key: str | None


class Dispatcher:
    def __init__(self, limit=5):
        self.limit = limit
        self.pool = ThreadPoolExecutor(limit, thread_name_prefix="evolve-ai")
        self.lock = threading.Lock()
        self.ready = OrderedDict()
        self.background = OrderedDict()
        self.running = set()
        self.low_active = False

    def submit(self, fn, *args, background=False, key=None, **kwargs):
        path = db.current_path()
        work = Work(partial(copy_context().run, _invoke, fn, *args, **kwargs), Future(), monotonic(), key)
        with self.lock:
            waiting = self.background if background else self.ready
            if background and path in waiting:
                raise Full()
            if not background and len(waiting.get(path, ())) >= MAX_WAITING:
                raise Full()
            waiting.setdefault(path, deque()).append(work)
            self._dispatch()
        return work.result

    def remove(self, keys):
        """Withdraw unclaimed jobs. A worker already dispatched must still claim its DB row."""
        with self.lock:
            path = db.current_path()
            if path in self.ready:
                kept = deque(w for w in self.ready[path] if w.key not in keys)
                if kept:
                    self.ready[path] = kept
                else:
                    del self.ready[path]

    def _dispatch(self):
        while len(self.running) < self.limit:
            for background, waiting in ((False, self.ready), (True, self.background)):
                if background and self.low_active:
                    continue
                path = next((p for p in waiting if p not in self.running), None)
                if path is None:
                    continue
                queue = waiting.pop(path)
                work = queue.popleft()
                if queue:
                    waiting[path] = queue
                self.running.add(path)
                if background:
                    self.low_active = True
                self.pool.submit(self._execute, path, work, background)
                break
            else:
                return

    def _execute(self, path, work, background):
        try:
            if not work.result.set_running_or_notify_cancel():
                return
            start = monotonic()
            if work.key is None and start - work.queued > MAX_WAIT:
                raise ai_config.AIConfigError("等待超时，请重新提交", "queue_timeout", 503)
            work.result.set_result(work.call())
            log.info("ai_lane background=%s queue_ms=%d run_ms=%d",
                     background, (start - work.queued) * 1000, (monotonic() - start) * 1000)
        except Exception as exc:
            work.result.set_exception(exc)
            if work.key is not None:
                log.warning("job dispatch failed (%s)", type(exc).__name__)
        finally:
            with self.lock:
                self.running.remove(path)
                if background:
                    self.low_active = False
                if path in self.ready:
                    self.ready.move_to_end(path)
                self._dispatch()


dispatcher = Dispatcher(max(1, min(32, int(os.getenv("EVOLVE_AI_CONCURRENCY", "5")))))


async def call(fn, *args, **kwargs):
    """Compatibility routes still return their original synchronous result."""
    job = dispatcher.submit(fn, *args, **kwargs)
    wrapped = asyncio.wrap_future(job)
    try:
        return await asyncio.wait_for(asyncio.shield(wrapped), timeout=MAX_WAIT if kwargs.get("background") else 160)
    except asyncio.TimeoutError:
        if job.cancel():
            raise ai_config.AIConfigError("排队超时，任务未执行", "queue_timeout", 503) from None
        return await wrapped


def defer(fn, *args):
    """Optional statistics enrichment. Always serve the immediately available facts."""
    try:
        dispatcher.submit(fn, *args, background=True)
    except Full:
        pass  # A later stats refresh can retry missing entries.


async def report(fn, *args):
    try:
        await call(fn, *args, background=True)
    except ai_config.AIConfigError:
        # The report is already durable in coach_job. The periodic sweep will claim it.
        log.info("report deferred to review worker")
