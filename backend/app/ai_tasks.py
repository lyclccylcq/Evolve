"""Account-local chat receipts. The request key identifies one gesture across reconnects."""
import hashlib
import json
import logging
import threading
import time

from . import ai, ai_config, ai_dispatcher as lanes, chat_store, clock, db

log = logging.getLogger("evolve.tasks")
# Serialize receipt changes with publication to the in-memory scheduler. No model
# call (or wait for a worker) happens under these short admission locks.
_stripes = [threading.RLock() for _ in range(64)]
PENDING = "('queued','running','paused')"
PAUSE = "前面的指令未完成。请核对最新记录，再决定继续或取消。"


def _lock():
    return _stripes[hash(db.current_path()) % len(_stripes)]


def _get(conn, key):
    return conn.execute("SELECT * FROM ai_task WHERE request_id=?", (key,)).fetchone()


def _view(row, position=0):
    elapsed = (row["finished"] or time.time()) - row["created"]
    return {**{k: row[k] for k in ("request_id", "thread", "message", "state", "stage", "attempt",
                                    "detail", "code", "day")},
            "photo": bool(row["photo"]), "position": position, "elapsed_ms": max(0, int(elapsed*1000)),
            "result": json.loads(row["result"]) if row["result"] else None,
            "timing": json.loads(row["timing"]) if row["timing"] else {}}


def listing(thread=None):
    since = clock.today().isoformat() if thread and chat_store.is_daily_thread(thread) else None
    with db.read_snapshot() as conn:
        rows = conn.execute(f"""SELECT * FROM ai_task WHERE state IN {PENDING} OR seq IN (
            SELECT seq FROM ai_task WHERE (? IS NULL OR thread=?) AND state NOT IN {PENDING}
            AND (? IS NULL OR day=?) ORDER BY seq DESC LIMIT 30) ORDER BY seq""",
            (thread, thread, since, since)).fetchall()
    result, place = [], 0
    for row in rows:
        if row["state"] == "queued":
            place += 1
        if thread is None or row["thread"] == thread:
            result.append(_view(row, place if row["state"] == "queued" else 0))
    return result


def lookup(key):
    with db.connect() as conn:
        row = _get(conn, key)
        if not row:
            raise db.NotFound("未找到这条任务")
        return _view(row)


def _pause(conn, row):
    # The service cannot infer the dependency of a free-form continuation safely.
    # Only subsequent text commands in this conversation require confirmation.
    ids = [r[0] for r in conn.execute("""SELECT request_id FROM ai_task
        WHERE thread=? AND seq>? AND photo=0 AND state='queued'""", (row["thread"], row["seq"]))]
    conn.executemany("UPDATE ai_task SET state='paused',detail=? WHERE request_id=?",
                     [(PAUSE, key) for key in ids])
    return ids


def clear(thread):
    with _lock():
        with db.write_batch() as conn:
            chat_store.clear_chat(thread)
            sql = "thread=?"
            params = [thread]
            if chat_store.is_daily_thread(thread):
                sql += " AND day=?"
                params.append(clock.today().isoformat())
            keys = [r[0] for r in conn.execute("SELECT request_id FROM ai_task WHERE " + sql, params)]
            conn.execute("DELETE FROM ai_task WHERE " + sql, params)
        lanes.dispatcher.remove(keys)


def _schedule(key, image=None):
    try:
        lanes.dispatcher.submit(_execute, key, image, key=key, photo=image is not None)
    except lanes.Full:
        with db.write_batch() as conn:
            conn.execute("UPDATE ai_task SET state='failed',code='queue_full',detail=?,finished=? "
                         "WHERE request_id=? AND state='queued'", ("队列已满，请稍后重试", time.time(), key))
        raise


def retry(key, new_key):
    with _lock():
        with db.connect() as conn:
            retry_row = conn.execute("SELECT * FROM ai_task WHERE retry_of=?", (key,)).fetchone()
            if retry_row:
                return _view(retry_row)
        task = lookup(key)
        if (task["state"] != "failed" or task["photo"] or (task["result"] or {}).get("changed")
                or task["day"] != clock.today().isoformat()):
            raise db.Conflict("请核对记录后重新发送")
        return submit(task["thread"], task["message"], new_key, retry_of=key)


def submit(thread, message, key, image=None, *, retry_of=None):
    digest = hashlib.sha256(json.dumps([thread, message, image, retry_of], ensure_ascii=False).encode()).hexdigest()
    with _lock():
        with db.write_batch() as conn:
            old = _get(conn, key)
            if old:
                if old["fingerprint"] != digest:
                    raise db.Conflict("这次发送的内容已变化，请核对任务")
                return _view(old)
            waiting = conn.execute("SELECT count(*) FROM ai_task WHERE state IN ('queued','paused')").fetchone()[0]
            if waiting >= lanes.MAX_WAITING:
                raise lanes.Full()
            paused = not image and not retry_of and conn.execute(
                "SELECT 1 FROM ai_task WHERE thread=? AND state='paused'", (thread,)).fetchone()
            conn.execute("""INSERT INTO ai_task
                (request_id,thread,message,photo,fingerprint,zone,day,state,created,detail,retry_of)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (key, thread, message, bool(image), digest, clock.zone().key, clock.today().isoformat(),
                 "paused" if paused else "queued", time.time(), PAUSE if paused else "", retry_of))
        if not paused:
            _schedule(key, image)
        return lookup(key)


def control(key, action):
    with _lock():
        withdrawn = []
        with db.write_batch() as conn:
            row = _get(conn, key)
            if not row:
                raise db.NotFound("未找到这条任务")
            if action == "cancel" and row["state"] in ("queued", "paused"):
                conn.execute("UPDATE ai_task SET state='cancelled',finished=?,detail='已取消' WHERE request_id=?",
                             (time.time(), key))
                withdrawn = [key, *_pause(conn, row)]
            elif action == "resume" and row["state"] == "paused":
                if conn.execute("SELECT 1 FROM ai_task WHERE thread=? AND seq<? AND state='paused'",
                                (row["thread"], row["seq"])).fetchone():
                    raise db.Conflict("请先处理前面暂停的任务")
                conn.execute("UPDATE ai_task SET state='queued',created=?,detail='',"
                             "seq=(SELECT max(seq)+1 FROM ai_task) WHERE request_id=?",
                             (time.time(), key))
            else:
                raise db.Conflict("任务状态已变化，请刷新后核对")
        if withdrawn:
            lanes.dispatcher.remove(withdrawn)
        else:
            lanes.dispatcher.remove([key])
            _schedule(key)
        return lookup(key)


def recover():
    """Only run on cold start under the service lock, before accepting requests."""
    with _lock():
        with db.write_batch() as conn:
            rows = conn.execute(f"SELECT * FROM ai_task WHERE state IN {PENDING} ORDER BY seq").fetchall()
            for row in rows:
                if row["state"] == "running" or row["photo"]:
                    detail = "请重新选择照片" if row["photo"] else "服务重启，执行结果未知。请核对记录，未自动重发。"
                    conn.execute("UPDATE ai_task SET state='interrupted',finished=?,detail=? WHERE request_id=?",
                                 (time.time(), detail, row["request_id"]))
                    _pause(conn, row)
            keys = [r[0] for r in conn.execute("SELECT request_id FROM ai_task WHERE state='queued' ORDER BY seq")]
        for key in keys:
            try:
                _schedule(key)
            except lanes.Full:
                log.warning("recovery admission full")


def _finish(key, state, detail, code, result, timing):
    with _lock():
        with db.write_batch() as conn:
            row = _get(conn, key)
            if not row or row["state"] != "running":
                return
            conn.execute("""UPDATE ai_task SET state=?,detail=?,code=?,result=?,finished=?,timing=?
                WHERE request_id=?""", (state, detail, code, json.dumps(result, ensure_ascii=False),
                                        time.time(), json.dumps(timing), key))
            if state != "done":
                withdrawn = _pause(conn, row)
            else:
                withdrawn = []
        lanes.dispatcher.remove(withdrawn)
    log.info("coach_task state=%s duration_ms=%s", state, timing)


def _execute(key, image):
    with db.write_batch() as conn:
        row = _get(conn, key)
        if not row or row["state"] != "queued":
            return
        conn.execute("UPDATE ai_task SET state='running',started=?,stage='prepare' WHERE request_id=?",
                     (time.time(), key))
    queue_time = max(0, time.time() - row["created"])
    timing = {"queue": round(queue_time * 1000)}
    last, start = time.monotonic(), time.monotonic()
    current = "prepare"

    def progress(stage, attempt=0, limit=0):
        nonlocal last, current
        now = time.monotonic()
        timing[current] = timing.get(current, 0) + round((now - last)*1000)
        last, current = now, stage
        if stage != "end":
            with db.connect() as conn:
                if not conn.execute("""UPDATE ai_task SET stage=?,attempt=? WHERE request_id=?
                                    AND state='running'""", (stage, attempt, key)).rowcount:
                    raise db.Conflict("任务已清除")

    result, state, detail, code = None, "failed", "", ""
    token = db.active_job.set(key)
    try:
        with clock.using(row["zone"]):
            if row["day"] != clock.today().isoformat() or queue_time > lanes.MAX_WAIT:
                detail, code = "排队超时或日期已变化，请核对后重新发送", "queue_timeout"
            else:
                if row["photo"]:
                    result = ai.chat_photo(row["thread"], row["message"], image, progress=progress)
                else:
                    result = ai.chat(row["thread"], row["message"], progress=progress)
                if result.get("execution_status") in ("failed", "partial") or result.get("interrupted"):
                    state = "partial" if result.get("changed") else "failed"
                    detail, code = result["reply"], result.get("diagnosis") or "execution_failed"
                else:
                    state = "done"
    except ai.QuotaExceeded:
        detail, code = "今天的 AI 调用次数已用完", "evolve_daily_limit"
    except ai_config.AIConfigError as error:
        # Persist only fixed diagnostics. No provider-generated message text.
        code = error.diagnosis
        detail = {
            "ai_timeout": "模型回复超时，请稍后再试。",
            "ai_rate_limited": "模型服务请求过多，请稍后重试。",
            "ai_configuration_required": "请先在 AI 设置中完成配置。",
            "ai_vision_disabled": "模型尚未开启图片能力，请在 AI 设置中核对。",
            "ai_credentials_rejected": "模型服务拒绝了凭据，请核对 AI 设置。",
            "ai_protocol_error": "模型回复格式不符合要求，请核对模型和协议。",
        }.get(code, "教练调用失败，请在 AI 设置中测试连接并核对错误码。")
    except Exception as error:
        state, detail, code = "interrupted", "服务执行中断，结果未知。请先核对记录。", "coach_server_error"
        log.warning("task interrupted (%s)", type(error).__name__)
    finally:
        db.active_job.reset(token)
    progress("end")
    timing["total"] = timing["queue"] + round((time.monotonic()-start)*1000)
    _finish(key, state, detail, code, result, timing)
