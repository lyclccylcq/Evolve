"""教练复评、动作指导和对话接口。"""
import asyncio
import json
import logging
import threading

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import (
    ai, ai_config, ai_dispatcher, ai_tasks, chat_photo, chat_store, coach_review, guides, services as svc,
    training_review as review,
)

router = APIRouter()


class ReviewPolicyBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    auto_apply: bool


@router.get("/coach/review")
def get_coach_review() -> dict:
    return coach_review.view()


@router.put("/coach/review/settings")
def put_coach_review_settings(body: ReviewPolicyBody) -> dict:
    return coach_review.set_policy(body.enabled, body.auto_apply)


@router.post("/coach/review")
def request_coach_review() -> dict:
    return coach_review.request_review()


@router.get("/coach/review/{job_id}")
def get_coach_review_job(job_id: int) -> dict:
    return coach_review.view(job_id)


@router.post("/coach/review/{job_id}/{action}")
def act_on_coach_review(job_id: int, action: str) -> dict:
    return coach_review.act(job_id, action)


@router.get("/sessions/{session_id}/review")
def get_session_review(session_id: int) -> dict:
    """这次训练按实际记录同步的事实：数据版本、每组表现、下次目标的评估结果和依据"""
    svc.get_session(session_id)
    return review.session_review(session_id)


@router.get("/review/week")
def get_week_review(offset: int = 0) -> dict:
    """本周（offset=0）或之前某一周的汇总：训练次数、容量、各动作组数和最佳组，和上一周比"""
    return review.weekly_summary(offset)


# ---------- 动作指导 ----------

@router.get("/exercise-guide")
async def exercise_guide(name: str, refresh: bool = False) -> dict:
    """第一次查询某个动作时由 AI 生成（十几秒），之后直接返回缓存"""
    if not name.strip():
        raise HTTPException(400, "动作名称不能为空")
    try:
        cached = None if refresh else await run_in_threadpool(guides.get_cached, name.strip())
        if guides._current(cached):
            return cached
        return await ai_dispatcher.call(guides.get_guide, name, refresh)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as e:
        logging.warning("guide generation failed (%s)", type(e).__name__)
        raise HTTPException(502, "动作指导生成失败，请检查 AI 配置或稍后重试") from None


@router.get("/exercise-images/{exercise_id}/{index}")
def exercise_image(exercise_id: str, index: int) -> FileResponse:
    try:
        path = guides.image_path(exercise_id, index)
    except KeyError as e:
        raise svc.NotFound(str(e))
    except Exception as e:
        logging.exception("image download failed")
        raise HTTPException(502, f"图片下载失败：{e}")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=2592000"})


# ---------- AI 聊天 ----------
# thread: "coach" 是日常对话；"session-<id>" 是某次训练中的对话

@router.get("/chat/{thread}")
def get_chat(thread: str) -> list[dict]:
    return chat_store.chat_history(thread, limit=100)


class EnqueueBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=4000)


def receipt(data):
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


@router.post("/chat/{thread}/tasks")
def enqueue_chat(thread: str, body: EnqueueBody,
                 request_id: str = Header(pattern=r"^[A-Za-z0-9_-]{16,64}$")):
    chat_photo.check_thread(thread)
    return receipt(ai_tasks.submit(thread, body.message, request_id))


@router.post("/chat/{thread}/tasks/photo")
async def enqueue_photo(thread: str, request: Request,
                        request_id: str = Header(pattern=r"^[A-Za-z0-9_-]{16,64}$")):
    await run_in_threadpool(chat_photo.check_thread, thread)
    message, image = await run_in_threadpool(chat_photo.validate, await chat_photo.read_body(request))
    return receipt(await run_in_threadpool(ai_tasks.submit, thread, message, request_id, image))


@router.get("/ai/tasks")
def tasks(thread: str | None = None):
    return receipt(ai_tasks.listing(thread))


@router.get("/ai/tasks/{key}")
def task(key: str):
    return receipt(ai_tasks.lookup(key))


@router.post("/ai/tasks/{key}/{action}")
def control_task(key: str, action: str,
                 request_id: str | None = Header(default=None, pattern=r"^[A-Za-z0-9_-]{16,64}$")):
    if action == "retry" and request_id:
        return receipt(ai_tasks.retry(key, request_id))
    return receipt(ai_tasks.control(key, action))


class ChatBody(BaseModel):
    message: str


def _stream_chat(work, *args) -> StreamingResponse:
    """仅在本次已认证的连接中报告阶段。模型与写入仍在同一个工作线程顺序执行。"""
    async def events():
        loop = asyncio.get_running_loop()
        # 每个事件对应一个有限的业务步骤，不按 token 或计时器发送。
        queue = asyncio.Queue()
        disconnected = threading.Event()

        def report(stage: str, attempt: int = 0, limit: int = 0):
            # 已经开始的同步工作可能在手机断开后才返回，不再向旧连接投递。
            if disconnected.is_set():
                return
            frame = {"type": "progress", "stage": stage}
            if attempt:
                frame.update(attempt=attempt, limit=limit)
            try:
                loop.call_soon_threadsafe(queue.put_nowait, frame)
            except RuntimeError:
                # 事件循环已关闭，进度通道不可影响执行和回读。
                disconnected.set()

        async def produce():
            try:
                reply = await ai_dispatcher.call(work, *args, progress=report)
                frame = {"type": "result", "reply": reply}
            except ai.QuotaExceeded:
                frame = {"type": "error", "status": 429, "code": "evolve_daily_limit"}
            except ai_config.AIConfigError as e:
                frame = {"type": "error", "status": e.status, "code": e.code, "diagnosis": e.diagnosis}
            except Exception as e:
                logging.warning("streaming chat failed (%s)", type(e).__name__)
                frame = {"type": "error", "status": 502, "code": "coach_server_error"}
            queue.put_nowait(frame)

        worker = asyncio.create_task(produce())
        try:
            while True:
                frame = await queue.get()
                yield "data: " + json.dumps(frame, ensure_ascii=False, separators=(",", ":")) + "\n\n"
                if frame["type"] != "progress":
                    break
        finally:
            disconnected.set()
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    return StreamingResponse(events(), media_type="text/event-stream", headers={
        "Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no", "Vary": "Accept",
    })


@router.post("/chat/{thread}")
async def post_chat(thread: str, body: ChatBody, request: Request) -> dict:
    if request.headers.get("accept") == "text/event-stream":
        return _stream_chat(ai.chat, thread, body.message)
    try:
        return await ai_dispatcher.call(ai.chat, thread, body.message)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as e:
        logging.warning("chat failed (%s)", type(e).__name__)
        return JSONResponse({"code": "coach_server_error", "detail": "Evolve 处理教练请求时出错，请先核对修改结果。"},
                            status_code=502, headers={"Cache-Control": "no-store"})


@router.post("/chat/{thread}/photo")
async def post_chat_photo(thread: str, request: Request) -> dict:
    await run_in_threadpool(chat_photo.check_thread, thread)
    body = await chat_photo.read_body(request)
    message, image = await run_in_threadpool(chat_photo.validate, body)
    if request.headers.get("accept") == "text/event-stream":
        return _stream_chat(ai.chat_photo, thread, message, image)
    try:
        return await ai_dispatcher.call(ai.chat_photo, thread, message, image)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as e:
        # 上游异常可能包含带图请求，不记录异常文本、堆栈或模型响应。
        logging.warning("photo chat failed (%s)", type(e).__name__)
        return JSONResponse({"code": "coach_server_error", "detail": "Evolve 处理照片时出错，请稍后重试。"},
                            status_code=502, headers={"Cache-Control": "no-store"})


@router.delete("/chat/{thread}")
def clear_chat(thread: str) -> dict:
    ai_tasks.clear(thread)
    return {"ok": True}
