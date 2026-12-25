import fcntl
import json
import logging
import os
import re
import sqlite3
import threading
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from anyio import CapacityLimiter, WouldBlock, to_thread  # noqa: E402
from fastapi import Depends, FastAPI, Header, HTTPException, Request  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field, SecretStr  # noqa: E402

from . import (  # noqa: E402
    admission, ai, ai_config, ai_dispatcher, ai_protocol, ai_tasks, clock, coach_api, coach_review, db, guides,
    nutrition_api, security, services as svc, training_api, users,
)

logging.basicConfig(level=logging.INFO)

# App 安装包：release.sh 上传最新版本的 APK 和 latest.json 到这里
RELEASES_DIR = Path(os.environ.get("EVOLVE_RELEASES", users.DATA_DIR / "releases"))

_ready: set[str] = set()
_ready_lock = threading.Lock()


def _prepare(path: str) -> None:
    """每个数据库在这次启动后第一次用到时：建表、升级、回填"""
    if path in _ready:
        return
    with _ready_lock:
        if path in _ready:
            return
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        added = db.init_db()
        if "session_exercise.kind" in added:
            svc.backfill_kinds()
        svc.backfill_strength()
        svc.normalize_program_names()
        _ready.add(path)


TIMEZONE_SETTING = "timezone"


def _resolve_zone(header: str) -> clock.ZoneInfo:
    """App 每次请求都带设备的 IANA 时区（X-Timezone），记下来；旧版 App 不带时，用这个用户上次保存的时区，
    都没有时用默认时区。时区无效时返回 400"""
    if header.strip():
        try:
            zone = clock.parse_zone(header)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if svc.get_setting(TIMEZONE_SETTING) != zone.key:
            svc.set_setting(TIMEZONE_SETTING, zone.key)
        return zone
    saved = svc.get_setting(TIMEZONE_SETTING)
    if saved:
        try:
            return clock.parse_zone(saved)
        except ValueError:
            pass
    return clock.parse_zone(clock.DEFAULT_TZ)


async def require_user(authorization: str = Header(default=""), x_timezone: str = Header(default="")) -> None:
    """按口令选择这个用户的数据库，再绑定这个请求的时区和「现在」。用 async 依赖是为了在请求本身的上下文里设置，
    之后在线程池里跑的接口和后台任务都能继承到；不改进程的时区，不同用户的请求互不影响"""
    token = authorization.removeprefix("Bearer ").strip()
    path = users.resolve(token)
    if path is None:
        raise HTTPException(401, "token 错误")
    db.use(path)
    await run_in_threadpool(_prepare, path)
    zone = await run_in_threadpool(_resolve_zone, x_timezone)
    clock.bind(zone)


users.validate_configuration()
db.use(db.DB_PATH)
_prepare(db.DB_PATH)

@asynccontextmanager
async def lifespan(_app):
    worker = coach_review.Worker(_prepare)
    # One dispatcher owns the account files. Fail closed if a second service
    # tries to recover or dispatch the same queue during a rolling restart.
    with open(Path(db.DB_PATH).parent / ".ai-dispatch.lock", "a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for path in worker.paths():
            if path.is_file():
                token = db._current.set(str(path))
                try:
                    _prepare(str(path))
                    ai_tasks.recover()
                except sqlite3.Error as error:
                    # One unavailable account cannot prevent the rest from signing in.
                    logging.warning("queue unavailable at startup (%s)", type(error).__name__)
                finally:
                    db._current.reset(token)
        worker.start()
        ai_dispatcher.log.info("ai_dispatch_ready limit=%d", ai_dispatcher.dispatcher.limit)
        try:
            yield
        finally:
            await run_in_threadpool(worker.stop)


app = FastAPI(title="Evolve", lifespan=lifespan)
app.add_middleware(security.BodyLimit)
api = FastAPI(version="1.39", dependencies=[Depends(require_user)])


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@api.exception_handler(svc.NotFound)
def _not_found(_: Request, e: svc.NotFound):
    return JSONResponse({"detail": str(e)}, status_code=404)


@api.exception_handler(svc.Conflict)
def _conflict(_: Request, e: svc.Conflict):
    return JSONResponse({"detail": str(e)}, status_code=409)


@api.exception_handler(ai.QuotaExceeded)
def _quota(_: Request, e: ai.QuotaExceeded):
    return JSONResponse({"detail": str(e), "code": "evolve_daily_limit"}, status_code=429,
                        headers={"Cache-Control": "no-store"})


@api.exception_handler(ValueError)
def _bad_request(_: Request, e: ValueError):
    return JSONResponse({"detail": str(e)}, status_code=400)


# ---------- 用户自有 AI API ----------

@api.exception_handler(ai_config.AIConfigError)
def _ai_configuration_error(_: Request, error: ai_config.AIConfigError):
    return JSONResponse({"detail": str(error), "code": error.code, "diagnosis": error.diagnosis},
                        status_code=error.status,
                        headers={"Cache-Control": "no-store"})


@app.exception_handler(RequestValidationError)
@api.exception_handler(RequestValidationError)
async def _validation_error(request: Request, error: RequestValidationError):
    if request.url.path.rstrip("/").endswith(("/ai/config", "/ai/config/test")):
        # Default validation payloads may echo a submitted credential, even for a wrong field type.
        return JSONResponse({"detail": "AI 配置格式不正确，请检查地址、模型和 Key", "code": "ai_invalid_config"},
                            status_code=422, headers={"Cache-Control": "no-store"})
    if request.url.path.rstrip('/').endswith('/join'):
        return JSONResponse({'detail': '加入信息格式不正确，请检查邀请码、名字并使用新版 App'}, status_code=422)
    return await request_validation_exception_handler(request, error)


class AIConfigBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_url: str = Field(min_length=1, max_length=500)
    model: str = Field(min_length=1, max_length=150)
    protocol: str
    api_key: SecretStr | None = None
    vision: bool = False

    def configuration(self):
        data = self.model_dump(exclude={"api_key"})
        data["api_key"] = self.api_key.get_secret_value() if self.api_key is not None else ""
        return ai_config.build(data)


@api.get("/ai/config")
def get_ai_config():
    return JSONResponse(ai_config.public_status(), headers={"Cache-Control": "no-store"})


# Setup has its own budget so an onboarding burst cannot occupy the coach
# or HTTP workers. Bound the number of callers retaining unverified settings.
_probe_requests = CapacityLimiter(8)
_probe_workers = CapacityLimiter(2)


async def _probe(config):
    try:
        _probe_requests.acquire_nowait()
    except WouldBlock:
        raise ai_config.AIConfigError("同时测试连接的人较多，请稍后重试", "ai_test_rate_limited", 429) from None
    try:
        return await to_thread.run_sync(ai_protocol.probe, config, limiter=_probe_workers)
    finally:
        _probe_requests.release()


@api.post("/ai/config/test")
async def test_ai_config(body: AIConfigBody):
    return JSONResponse(await _probe(body.configuration()), headers={"Cache-Control": "no-store"})


@api.put("/ai/config")
async def put_ai_config(body: AIConfigBody):
    config = body.configuration()
    await _probe(config)  # Failure leaves the prior ciphertext untouched.
    return JSONResponse(await run_in_threadpool(ai_config.save, config), headers={"Cache-Control": "no-store"})


@api.delete("/ai/config")
def delete_ai_config():
    return JSONResponse(ai_config.delete(), headers={"Cache-Control": "no-store"})


# ---------- 删除数据 ----------

@api.delete("/data/{scope}")
def reset_data(scope: str) -> dict:
    svc.reset(scope)
    return {"ok": True}


# ---------- 邀请码加入 ----------
# Each installation has independent, persistent admission state; no shared IP lock.
_admission = admission.Gate(users.DATA_DIR / 'admission.db')


class JoinBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=20)
    client_id: str | None = Field(default=None, min_length=36, max_length=36,
                                pattern=admission.ID_PATTERN)


@app.post('/api/join')
def join(body: JoinBody) -> dict:
    if body.client_id is None:
        raise HTTPException(426, '请升级至 1.24 或更新版本后使用邀请码加入；原账号仍可用口令登录')
    try:
        token = _admission.attempt(body.client_id, lambda: users.join(body.code, body.name))
    except admission.AdmissionBlocked as error:
        raise HTTPException(429, str(error), headers={'Retry-After': str(error.retry_after)}) from None
    except admission.AdmissionRejected as error:
        return JSONResponse({'detail': str(error), 'remaining_attempts': error.remaining}, status_code=400)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    except (OSError, sqlite3.Error):
        raise HTTPException(503, '加入服务暂不可用，请稍后重试') from None
    return {'token': token}


# ---------- App 更新 ----------
# 不需要口令：没填口令、口令被换掉的手机也能更新，也可以把下载地址直接发给新用户。
# 1.9（versionCode 11）以前的安装包里内置了口令，这些版本仍然要口令才能下载。

PUBLIC_RELEASE_MIN_CODE = 11


def _latest_release(authorization: str | None) -> dict | None:
    meta = RELEASES_DIR / "latest.json"
    if not meta.exists():
        return None
    info = json.loads(meta.read_text(encoding="utf-8"))
    if not (RELEASES_DIR / info["file"]).is_file():
        return None
    if info["version_code"] < PUBLIC_RELEASE_MIN_CODE:
        if authorization is None:  # The public landing page never uses account credentials.
            return None
        if users.resolve(authorization.removeprefix("Bearer ").strip()) is None:
            raise HTTPException(401, "token 错误")
    return info


def _public_package() -> tuple[str, str, str] | None:
    """Expose display fields only. A release in transit must not break the invitation page."""
    try:
        info = _latest_release(None)
        if not info or type(info["version_code"]) is not int:
            return None
        name, size, digest = info["version_name"], info["size"], info["sha256"]
        if not isinstance(name, str) or not name.strip() or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            return None
        if type(size) is not int or size <= 0 or (RELEASES_DIR / info["file"]).stat().st_size != size:
            return None
        return escape(name), f"{size / 1048576:.1f} MB", digest
    except (OSError, KeyError, TypeError, ValueError):
        return None


@app.head("/", response_class=HTMLResponse)
@app.head("/download", response_class=HTMLResponse)
@app.head("/invite", response_class=HTMLResponse)
@app.get("/", response_class=HTMLResponse)
@app.get("/download", response_class=HTMLResponse)
@app.get("/invite", response_class=HTMLResponse)
def download_page() -> HTMLResponse:
    """同一下载入口。邀请码仅由浏览器从链接片段读取，注册仍在 App 内完成。"""
    page = Path(__file__).with_name("invite.html").read_text(encoding="utf-8")
    package = _public_package()
    version, size, digest = package or ("", "", "")
    page = page.replace("{{available}}", "" if package else "hidden")
    page = page.replace("{{unavailable}}", "hidden" if package else "")
    page = page.replace("{{digest}}", digest).replace("{{size}}", size).replace("{{version}}", version)
    return HTMLResponse(page, headers={
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": (
            "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
            "script-src 'sha256-VUbANv2thHwKrpnVPz0fEF/1IBB2CtSa7eX0Azzcto8='; "
            "style-src 'sha256-ZZ8X+cEKK0E4PyDVKXG3z8uNnFgzD7ZOnFfDB+PLR/U='"
        ),
    })


@app.get("/api/app/latest")
def app_latest(authorization: str = Header(default="")) -> dict:
    """最新版本信息；还没有上传过安装包时 version_code 为 0"""
    info = _latest_release(authorization)
    if not info:
        return {"version_code": 0}
    return {k: info[k] for k in ("version_code", "version_name", "notes", "size", "sha256")}


@app.get("/api/app/download")
def app_download(authorization: str = Header(default="")) -> FileResponse:
    info = _latest_release(authorization)
    if not info:
        raise HTTPException(404, "还没有可下载的安装包")
    return FileResponse(
        RELEASES_DIR / info["file"],
        media_type="application/vnd.android.package-archive",
        filename=info["file"],
    )


# 所有业务路由只经统一认证、用户数据库和时区依赖进入。公开入口留在外层 app。
api.include_router(training_api.router)
api.include_router(coach_api.router)
api.include_router(nutrition_api.router)
app.mount("/api", api)
