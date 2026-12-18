import json
import logging
import os
import sqlite3
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request  # noqa: E402
from fastapi.concurrency import run_in_threadpool  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field, SecretStr  # noqa: E402

from . import admission, security, ai, ai_config, ai_protocol, chat_photo, clock, coach_review, db, equipment, guides, leaderboard, meal_photo, services as svc, stats, training_review as review, users  # noqa: E402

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
    worker.start()
    try:
        yield
    finally:
        await run_in_threadpool(worker.stop)


app = FastAPI(title="Evolve", lifespan=lifespan)
app.add_middleware(security.BodyLimit)
api = FastAPI(version="1.28", dependencies=[Depends(require_user)])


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
    return JSONResponse({"detail": str(e)}, status_code=429)


@api.exception_handler(ValueError)
def _bad_request(_: Request, e: ValueError):
    return JSONResponse({"detail": str(e)}, status_code=400)


# ---------- 用户自有 AI API ----------

@api.exception_handler(ai_config.AIConfigError)
def _ai_configuration_error(_: Request, error: ai_config.AIConfigError):
    return JSONResponse({"detail": str(error), "code": error.code}, status_code=error.status,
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


@api.post("/ai/config/test")
def test_ai_config(body: AIConfigBody):
    return JSONResponse(ai_protocol.probe(body.configuration()), headers={"Cache-Control": "no-store"})


@api.put("/ai/config")
def put_ai_config(body: AIConfigBody):
    config = body.configuration()
    ai_protocol.probe(config)  # Failure leaves the prior ciphertext untouched.
    return JSONResponse(ai_config.save(config), headers={"Cache-Control": "no-store"})


@api.delete("/ai/config")
def delete_ai_config():
    return JSONResponse(ai_config.delete(), headers={"Cache-Control": "no-store"})


# ---------- 资料 & 规划 ----------

@api.get("/profile")
def get_profile() -> dict:
    return svc.get_profile()


@api.put("/profile")
def put_profile(patch: dict) -> dict:
    return svc.update_profile(patch)


@api.get("/program")
def get_program(month: str | None = None) -> dict:
    """周接口只展示模板和训练状态。单日调整只出现在对应的月历日期和训练页。"""
    program = ai.ensure_weekly_program(svc.get_active_program())
    if not program and month is None:
        return {"program": None, "today_index": None, "week": []}
    result = {"program": program, "today_index": svc.today_index() if program else None,
              "week": svc.week_overview(program, include_plans=False)}
    if month is not None:
        result["month_activity"] = svc.month_activity(month)
    return result


class PlanRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    revision: str = Field(pattern="^[0-9a-f]{64}$")


class DayPlanBody(PlanRevision):
    day: dict


class DaySuggestion(PlanRevision):
    message: str = Field(min_length=1, max_length=1000)


@api.get("/program/days/{index}")
def get_weekly_slot(index: int) -> dict:
    return svc.program_slot(svc.get_active_program(), index)


@api.put("/program/days/{index}")
def put_weekly_slot(index: int, body: DayPlanBody) -> dict:
    program = svc.update_program_day(index, svc.normalize_day_plan(body.day), body.revision)
    review.invalidate_stale_targets()
    return svc.program_slot(program, index)


@api.get("/days/{day}/plan")
def get_day_plan(day: str) -> dict:
    return svc.get_day_plan(day)


@api.put("/days/{day}/plan")
def put_day_plan(day: str, body: DayPlanBody) -> dict:
    return svc.save_day_plan(day, body.day, body.revision)


@api.post("/days/{day}/plan/suggestion")
def suggest_day_plan(day: str, body: DaySuggestion) -> dict:
    current = svc.get_day_plan(day)
    svc.check_day_edit(current, body.revision)
    try:
        proposal = ai.suggest_day_plan(current, body.message)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as e:
        logging.warning("day suggestion failed (%s)", type(e).__name__)
        raise HTTPException(502, "教练未能生成有效的单日安排，请换个说法重试") from None
    svc.check_day_edit(svc.get_day_plan(day), body.revision)
    return proposal


# ---------- 训练 ----------

@api.get("/today")
def get_today() -> dict:
    """分别检查今天的实际安排和每周模板，不把两者的建议混在一起。"""
    program = ai.ensure_weekly_program(svc.get_active_program())
    week = svc.week_overview(program)
    scheduled = week[svc.today_index()]
    plan_day = scheduled if scheduled["type"] != "unplanned" else None
    day = svc.today()
    override = svc.day_override(day)
    gear = svc.current_equipment()
    current = svc.get_day_plan(day)
    return {
        "session": svc.get_current_session(),
        "has_program": program is not None,
        "plan_day": plan_day,
        "week": week,
        "date": day,
        # 今天的训练被取消了（只影响今天，周计划不变）；点「开始训练」会恢复今天
        "cancelled": override is not None,
        "cancel_reason": override["reason"] if override else "",
        "plan_conflicts": coach_review.rules.conflicts(program, gear),
        "equipment_conflicts": current["equipment_conflicts"],
        "plan_revision": current["revision"],
        # 兼容 1.5 及以前的 App
        "next_day": {"index": plan_day["index"], "name": plan_day["name"]} if plan_day else None,
    }


@api.post("/today/start")
def start_today(plan_revision: str | None = None) -> dict:
    """开始一次新的训练。已经有进行中的训练时直接返回它：一次训练必须点「完成」才算结束，不按日期切换（跨过午夜也是同一次）。
    今天被取消过的，点开始就是明确要练：只清掉今天的取消标记"""
    existing = svc.get_active_session()
    if existing:
        return existing
    was_cancelled = svc.is_cancelled(svc.today())
    session = ai.plan_today(plan_revision) if plan_revision else ai.plan_today()
    return session | {"day_restored": was_cancelled}


def _check_day(day: str) -> str:
    return clock.parse_day(day)


@api.post("/days/{day}/cancel")
def cancel_day(day: str, reason: str = "") -> dict:
    """取消某一天的训练（YYYY-MM-DD），重复取消没有影响"""
    return svc.cancel_day(_check_day(day), reason)


@api.delete("/days/{day}/cancel")
def restore_day(day: str) -> dict:
    """恢复某一天，只影响这一天"""
    return svc.restore_day(_check_day(day))


def _finish(session_id: int, notes: str | None, background: BackgroundTasks, stretch_minutes=None) -> dict:
    svc.finish_session(session_id, notes, stretch_minutes)
    # 每组表现、力量数据、本周汇总和下次目标只按实际记录同步，不依赖 AI；失败也不影响已经保存的训练
    review.after_change(session_id)
    coach_review.enqueue_report(session_id)
    # 这次训练结束了，教练的对话从头开始；训练中的对话等报告生成后再清（报告要用）
    svc.clear_chat("coach")
    # 热量估算和训练报告要调 AI，放到后台，不让用户等；App 看到 pending 会等报告生成
    background.add_task(_after_finish, session_id)
    return svc.get_session(session_id)


def _after_finish(session_id: int) -> None:
    ai.ensure_calories([svc.get_session(session_id)])
    _generate_report(session_id)
    # 训练中的对话已经写进报告了
    svc.clear_chat(f"session-{session_id}")


def _generate_report(session_id: int) -> None:
    try:
        session = svc.get_session(session_id)
        if session["status"] == "done":
            # 训练完成后补记过内容时，事实数据和热量也跟着更新（同一个数据版本不会重复同步）
            review.after_change(session_id)
            ai.ensure_calories([session])
        ai.generate_report(session_id)
    except Exception:
        logging.exception("report generation failed")


@api.get("/sessions")
def list_sessions(limit: int = 30) -> list[dict]:
    return svc.list_sessions(limit)


@api.get("/sessions/{session_id}")
def get_session(session_id: int) -> dict:
    return svc.get_session(session_id)


class FinishBody(BaseModel):
    notes: str | None = None
    stretch_minutes: int | None = Field(default=None, strict=True, ge=0, le=120)


@api.post("/sessions/{session_id}/finish")
def finish_session(session_id: int, background: BackgroundTasks, body: FinishBody | None = None) -> dict:
    return _finish(session_id, body.notes if body else None, background, body.stretch_minutes if body else None)


@api.delete("/sessions/{session_id}")
def delete_session(session_id: int) -> dict:
    svc.delete_session(session_id)
    return {"ok": True}


class ExerciseBody(BaseModel):
    name: str
    sets: int = 3
    reps: str = "8-12"
    weight: float = 0
    rest_sec: int = 90
    notes: str = ""


def _synced(session: dict) -> dict:
    """训练完成后又补记、删组、改动作：按新的记录同步事实数据，返回最新的训练"""
    if session["status"] == "done":
        review.after_change(session["id"])
    return session


@api.post("/sessions/{session_id}/exercises")
def add_exercise(session_id: int, body: ExerciseBody) -> dict:
    return _synced(svc.add_exercise(session_id, body.model_dump()))


@api.delete("/exercises/{exercise_id}")
def remove_exercise(exercise_id: int) -> dict:
    return _synced(svc.remove_exercise(exercise_id))


class SetBody(BaseModel):
    weight: float
    reps: int
    rpe: float | None = None


@api.post("/exercises/{exercise_id}/sets")
def log_set(exercise_id: int, body: SetBody) -> dict:
    return _synced(svc.log_set(exercise_id, body.weight, body.reps, body.rpe))


@api.delete("/sets/{set_id}")
def delete_set(set_id: int) -> dict:
    return _synced(svc.delete_set(set_id))


# ---------- 训练报告 ----------

def _report_view(session_id: int) -> dict:
    report = svc.get_report(session_id)
    if not report:
        return {"session_id": session_id, "status": "none", "content": ""}
    # 服务重启等原因导致一直停在 pending，超过 5 分钟就当作失败，允许重新生成
    if report.get("coach_job_id"):
        try:
            report["review"] = coach_review.view(report["coach_job_id"])["latest"]
            old = report["content"] or ""
            first = old.partition("\n")[0]
            if report["status"] == "ready" and (old.startswith("**本次情况**") or
                    any(word in first for word in ("每组都练到了目标", "组都做完了", "今天记了", "也做满了"))):
                # Older briefs can be condensed on read without a paid call or changing the stored record.
                original = report["content"]
                report["content"] = coach_review.short_feedback(svc.get_session(session_id), report["review"], [])
                report["details"] = original + "\n\n" + (report.get("details") or "")
        except svc.NotFound:
            report["status"] = "outdated"
    elif report["status"] == "pending" and report["created_at"] < _minutes_ago(5):
        report["status"] = "failed"
    if report["status"] == "failed":
        report["content"] = coach_review.short_feedback(svc.get_session(session_id), {}, [])
    return report


def _minutes_ago(minutes: int) -> str:
    return (datetime.now() - timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")


@api.get("/sessions/{session_id}/report")
def get_report(session_id: int) -> dict:
    svc.get_session(session_id)
    return _report_view(session_id)


@api.post("/sessions/{session_id}/report")
def create_report(session_id: int, background: BackgroundTasks, force: bool = False) -> dict:
    """没有报告、报告过期（训练完成后又补记了内容）或要求重新生成时，在后台生成；App 轮询 GET 等结果"""
    svc.get_session(session_id)
    current = _report_view(session_id)
    if current["status"] == "pending" or (current["status"] == "ready" and not force):
        return current
    coach_review.enqueue_report(session_id, manual=True,
                                force=force or current["status"] == "failed")
    background.add_task(_generate_report, session_id)
    return _report_view(session_id)


class ReviewPolicyBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    auto_apply: bool


@api.get("/coach/review")
def get_coach_review() -> dict:
    return coach_review.view()


@api.put("/coach/review/settings")
def put_coach_review_settings(body: ReviewPolicyBody) -> dict:
    return coach_review.set_policy(body.enabled, body.auto_apply)


@api.post("/coach/review")
def request_coach_review() -> dict:
    return coach_review.request_review()


@api.get("/coach/review/{job_id}")
def get_coach_review_job(job_id: int) -> dict:
    return coach_review.view(job_id)


@api.post("/coach/review/{job_id}/{action}")
def act_on_coach_review(job_id: int, action: str) -> dict:
    return coach_review.act(job_id, action)


@api.get("/sessions/{session_id}/review")
def get_session_review(session_id: int) -> dict:
    """这次训练按实际记录同步的事实：数据版本、每组表现、下次目标的评估结果和依据"""
    svc.get_session(session_id)
    return review.session_review(session_id)


@api.get("/review/week")
def get_week_review(offset: int = 0) -> dict:
    """本周（offset=0）或之前某一周的汇总：训练次数、容量、各动作组数和最佳组，和上一周比"""
    return review.weekly_summary(offset)


@api.get("/reports")
def list_reports(limit: int = 10) -> list[dict]:
    return [_report_view(r["session_id"]) | {"date": r["date"], "title": r["title"]} for r in svc.list_reports(limit)]


# ---------- 动作指导 ----------

@api.get("/exercise-guide")
def exercise_guide(name: str, refresh: bool = False) -> dict:
    """第一次查询某个动作时由 AI 生成（十几秒），之后直接返回缓存"""
    if not name.strip():
        raise HTTPException(400, "动作名称不能为空")
    try:
        return guides.get_guide(name, refresh)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as e:
        logging.warning("guide generation failed (%s)", type(e).__name__)
        raise HTTPException(502, "动作指导生成失败，请检查 AI 配置或稍后重试") from None


@api.get("/exercise-images/{exercise_id}/{index}")
def exercise_image(exercise_id: str, index: int) -> FileResponse:
    try:
        path = guides.image_path(exercise_id, index)
    except KeyError as e:
        raise svc.NotFound(str(e))
    except Exception as e:
        logging.exception("image download failed")
        raise HTTPException(502, f"图片下载失败：{e}")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=2592000"})


# ---------- 力量数据 ----------

@api.get("/strength")
def list_strength() -> list[dict]:
    # 附上最近一次训练每组的实际表现和按规则采用的下次目标（新增字段，旧版 App 忽略）
    return review.strength_details(svc.list_strength())


class StrengthBody(BaseModel):
    exercise: str
    weight: float
    reps: int
    note: str = ""


@api.put("/strength")
def set_strength(body: StrengthBody) -> list[dict]:
    if not body.exercise.strip() or body.weight < 0 or body.reps <= 0:
        raise ValueError("动作名称、重量和次数都要填")
    svc.set_strength(body.exercise, body.weight, body.reps, body.note)
    return review.strength_details(svc.list_strength())


@api.delete("/strength")
def delete_strength(exercise: str) -> list[dict]:
    svc.delete_strength(exercise)
    return review.strength_details(svc.list_strength())


# ---------- 器材 ----------

@api.get("/equipment")
def get_equipment() -> dict:
    return equipment.catalog(svc.get_equipment_ids())


class EquipmentBody(BaseModel):
    ids: list[str]


@api.put("/equipment")
def put_equipment(body: EquipmentBody) -> dict:
    return equipment.catalog(svc.set_equipment(body.ids))


# ---------- 统计 ----------

@api.get("/stats")
def get_stats(period: str = "week", offset: int = 0) -> dict:
    if offset > 0:
        raise ValueError("不能查看未来")
    sessions = stats.sessions_in(period, offset)
    ai.ensure_calories(sessions)
    return stats.summarize(period, offset, sessions) | {"body": stats.body_type(svc.get_profile())}


@api.get("/leaderboard")
def get_leaderboard(period: str = "week", offset: int = 0) -> dict:
    """只返回昵称与训练汇总；周／月含零训练账号，日榜按记录上榜，沿用请求时区。"""
    try:
        return leaderboard.summarize(period, offset)
    except leaderboard.Unavailable as e:
        raise HTTPException(503, str(e)) from None


@api.get("/stats/activity")
def get_activity() -> dict:
    """训练打卡图：近一年每天的训练情况"""
    return stats.activity()


@api.get("/stats/diet")
def get_diet_stats(period: str = "week", offset: int = 0) -> dict:
    if offset > 0:
        raise ValueError("不能查看未来")
    sessions = stats.sessions_in(period, offset)
    ai.ensure_calories(sessions)
    return stats.diet_summary(period, offset, stats.meals_in(period, offset), sessions,
                              svc.get_profile(), svc.get_diet_plan())


# ---------- 删除数据 ----------

@api.delete("/data/{scope}")
def reset_data(scope: str) -> dict:
    svc.reset(scope)
    return {"ok": True}


# ---------- 饮食 ----------

@api.get("/diet")
def get_diet(date: str | None = None) -> dict:
    day = date or svc.today()
    meals = svc.list_meals(day)
    return {
        "date": day,
        "plan": svc.get_diet_plan(),
        "meals": meals,
        "totals": svc.meal_totals(meals),
    }


class MealBody(BaseModel):
    meal: str = Field(min_length=1, max_length=32)
    description: str = Field(min_length=1, max_length=4000)
    calories: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)
    protein_g: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)
    carbs_g: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)
    fat_g: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)
    date: str | None = None
    request_id: str | None = Field(default=None, min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


@api.post("/meals")
def add_meal(body: MealBody) -> dict:
    return svc.add_meal(body.model_dump())


class ConfirmedMealBody(MealBody):
    date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    request_id: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


@api.post("/meals/confirm")
def confirm_meal(body: ConfirmedMealBody) -> dict:
    # A dedicated route prevents old servers from silently ignoring request_id.
    return svc.add_meal(body.model_dump())


@api.post("/diet/photo/estimate")
async def estimate_meal_photo(request: Request) -> dict:
    body = await chat_photo.read_body(request)
    message, image = await run_in_threadpool(chat_photo.validate, body)
    try:
        return await run_in_threadpool(meal_photo.estimate, message, image)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as error:
        # Never log model output, photo bytes or exception text containing an image.
        logging.warning("meal photo estimate failed (%s)", type(error).__name__)
        raise HTTPException(502, "饮食估算失败，请重试或手动录入") from None


@api.delete("/meals/{meal_id}")
def delete_meal(meal_id: int) -> dict:
    svc.delete_meal(meal_id)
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


def _latest_release(authorization: str) -> dict | None:
    meta = RELEASES_DIR / "latest.json"
    if not meta.exists():
        return None
    info = json.loads(meta.read_text(encoding="utf-8"))
    if not (RELEASES_DIR / info["file"]).exists():
        return None
    if info["version_code"] < PUBLIC_RELEASE_MIN_CODE and users.resolve(authorization.removeprefix("Bearer ").strip()) is None:
        raise HTTPException(401, "token 错误")
    return info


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


# ---------- AI 聊天 ----------
# thread: "coach" 是日常对话；"session-<id>" 是某次训练中的对话

@api.get("/chat/{thread}")
def get_chat(thread: str) -> list[dict]:
    return svc.chat_history(thread, limit=100)


class ChatBody(BaseModel):
    message: str


@api.post("/chat/{thread}")
def post_chat(thread: str, body: ChatBody) -> dict:
    try:
        return ai.chat(thread, body.message)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as e:
        logging.warning("chat failed (%s)", type(e).__name__)
        raise HTTPException(502, "AI 调用失败，请检查配置或稍后重试") from None


@api.post("/chat/{thread}/photo")
async def post_chat_photo(thread: str, request: Request) -> dict:
    await run_in_threadpool(chat_photo.check_thread, thread)
    body = await chat_photo.read_body(request)
    message, image = await run_in_threadpool(chat_photo.validate, body)
    try:
        return await run_in_threadpool(ai.chat_photo, thread, message, image)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as e:
        # 上游异常可能包含带图请求，不记录异常文本、堆栈或模型响应。
        logging.warning("photo chat failed (%s)", type(e).__name__)
        raise HTTPException(502, "照片分析失败，请稍后重试") from None


@api.delete("/chat/{thread}")
def clear_chat(thread: str) -> dict:
    svc.clear_chat(thread)
    return {"ok": True}


app.mount("/api", api)
