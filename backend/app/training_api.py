"""训练计划、实际训练与训练报告，以及相关的力量、器材和统计接口。"""
import logging
from datetime import datetime, timedelta

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from . import (
    ai, ai_config, ai_dispatcher, chat_store, clock, coach_review, equipment, leaderboard, personal, plan_history,
    services as svc, stats, training, training_review as review, weight_followup,
)

router = APIRouter()


# ---------- 资料 & 规划 ----------

@router.get("/personal")
def personal_home() -> dict:
    return personal.home()


class PersonalNameBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=20)


@router.put("/personal/name")
def rename_personal(body: PersonalNameBody) -> dict:
    return personal.rename(body.name)


class CheckInBody(BaseModel):
    # 客户端只提交签到意图，不接收自选日期或累计数。
    model_config = ConfigDict(extra="forbid")


@router.post("/personal/check-in")
def check_in(body: CheckInBody) -> dict:
    return personal.check_in()


class AppearanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    avatar_id: str | None = Field(default=None, max_length=32)
    title_id: str | None = Field(default=None, max_length=32)


@router.put("/personal/appearance")
def equip(body: AppearanceBody) -> dict:
    return personal.equip(body.avatar_id, body.title_id)


@router.get("/profile")
def get_profile() -> dict:
    return svc.get_profile()


@router.put("/profile")
def put_profile(patch: dict) -> dict:
    return svc.update_profile(patch)


@router.get("/program")
def get_program(month: str | None = None) -> dict:
    """周接口只展示模板和训练状态。单日调整只出现在对应的月历日期和训练页。"""
    return training.program_view(month)


class PlanRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    revision: str = Field(pattern="^[0-9a-f]{64}$")


@router.get("/program/history")
def plan_versions() -> list[dict]:
    return plan_history.history()


@router.post("/program/undo")
def undo_plan(body: PlanRevision) -> dict:
    return coach_review.undo_plan(body.revision)


class DayPlanBody(PlanRevision):
    day: dict


class DaySuggestion(PlanRevision):
    message: str = Field(min_length=1, max_length=1000)


@router.get("/program/days/{index}")
def get_weekly_slot(index: int) -> dict:
    return svc.program_slot(svc.get_active_program(), index)


@router.put("/program/days/{index}")
def put_weekly_slot(index: int, body: DayPlanBody) -> dict:
    program = svc.update_program_day(index, svc.normalize_day_plan(body.day), body.revision)
    review.invalidate_stale_targets()
    return svc.program_slot(program, index)


@router.get("/days/{day}/plan")
def get_day_plan(day: str) -> dict:
    return svc.get_day_plan(day)


@router.put("/days/{day}/plan")
def put_day_plan(day: str, body: DayPlanBody) -> dict:
    return svc.save_day_plan(day, body.day, body.revision)


@router.post("/days/{day}/plan/suggestion")
async def suggest_day_plan(day: str, body: DaySuggestion) -> dict:
    current = await run_in_threadpool(svc.get_day_plan, day)
    svc.check_day_edit(current, body.revision)
    try:
        proposal = await ai_dispatcher.call(ai.suggest_day_plan, current, body.message)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as e:
        logging.warning("day suggestion failed (%s)", type(e).__name__)
        raise HTTPException(502, "教练未能生成有效的单日安排，请换个说法重试") from None
    svc.check_day_edit(await run_in_threadpool(svc.get_day_plan, day), body.revision)
    return proposal


# ---------- 训练 ----------

@router.get("/today")
def get_today() -> dict:
    """分别检查今天的实际安排和每周模板，不把两者的建议混在一起。"""
    return training.today_view()


@router.post("/today/start")
def start_today(plan_revision: str | None = None) -> dict:
    """开始一次新的训练。已经有进行中的训练时直接返回它：一次训练必须点「完成」才算结束，不按日期切换（跨过午夜也是同一次）。
    今天被取消过的，点开始就是明确要练：只清掉今天的取消标记"""
    return training.start(plan_revision)


def _check_day(day: str) -> str:
    return clock.parse_day(day)


@router.post("/days/{day}/cancel")
def cancel_day(day: str, reason: str = "") -> dict:
    """取消某一天的训练（YYYY-MM-DD），重复取消没有影响"""
    return svc.cancel_day(_check_day(day), reason)


@router.delete("/days/{day}/cancel")
def restore_day(day: str) -> dict:
    """恢复某一天，只影响这一天"""
    return svc.restore_day(_check_day(day))


def _finish(session_id: int, notes: str | None, background: BackgroundTasks, stretch_minutes=None) -> dict:
    svc.finish_session(session_id, notes, stretch_minutes)
    # 每组表现、力量数据、本周汇总和下次目标只按实际记录同步，不依赖 AI；失败也不影响已经保存的训练
    review.after_change(session_id)
    coach_review.enqueue_report(session_id)
    # 这次训练结束了，教练的对话从头开始；训练中的对话等报告生成后再清（报告要用）
    chat_store.clear_chat("coach")
    # 热量估算和训练报告要调 AI，放到后台，不让用户等；App 看到 pending 会等报告生成
    background.add_task(ai_dispatcher.report, _after_finish, session_id)
    return svc.get_session(session_id)


def _after_finish(session_id: int) -> None:
    ai.ensure_calories([svc.get_session(session_id)])
    _generate_report(session_id)
    # 训练中的对话已经写进报告了
    chat_store.clear_chat(f"session-{session_id}")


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


@router.get("/sessions")
def list_sessions(limit: int = 30) -> list[dict]:
    return svc.list_sessions(limit)


@router.get("/sessions/{session_id}")
def get_session(session_id: int) -> dict:
    return svc.get_session(session_id)


class FinishBody(BaseModel):
    notes: str | None = None
    stretch_minutes: int | None = Field(default=None, strict=True, ge=0, le=120)


@router.post("/sessions/{session_id}/finish")
def finish_session(session_id: int, background: BackgroundTasks, body: FinishBody | None = None) -> dict:
    return _finish(session_id, body.notes if body else None, background, body.stretch_minutes if body else None)


@router.delete("/sessions/{session_id}")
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


@router.post("/sessions/{session_id}/exercises")
def add_exercise(session_id: int, body: ExerciseBody) -> dict:
    return training.sync_change(svc.add_exercise(session_id, body.model_dump()))


@router.delete("/exercises/{exercise_id}")
def remove_exercise(exercise_id: int) -> dict:
    return training.sync_change(svc.remove_exercise(exercise_id))


class SetBody(BaseModel):
    request_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{16,64}$")
    weight: float
    reps: int
    rpe: float | None = None


@router.post("/exercises/{exercise_id}/sets")
def log_set(exercise_id: int, body: SetBody) -> dict:
    return training.sync_change(svc.log_set(exercise_id, body.weight, body.reps, body.rpe, body.request_id))


@router.delete("/sets/{set_id}")
def delete_set(set_id: int) -> dict:
    return training.sync_change(svc.delete_set(set_id))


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
        checks = report.get("review", {}).get("weight_followups")
        report["content"] = (weight_followup.feedback(checks) if checks
                             else coach_review.short_feedback(svc.get_session(session_id), {}, []))
    return report


def _minutes_ago(minutes: int) -> str:
    return (datetime.now() - timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")


@router.get("/sessions/{session_id}/report")
def get_report(session_id: int) -> dict:
    svc.get_session(session_id)
    return _report_view(session_id)


@router.post("/sessions/{session_id}/report")
def create_report(session_id: int, background: BackgroundTasks, force: bool = False) -> dict:
    """没有报告、报告过期（训练完成后又补记了内容）或要求重新生成时，在后台生成；App 轮询 GET 等结果"""
    svc.get_session(session_id)
    current = _report_view(session_id)
    if current["status"] == "pending" or (current["status"] == "ready" and not force):
        return current
    coach_review.enqueue_report(session_id, manual=True,
                                force=force or current["status"] == "failed")
    background.add_task(ai_dispatcher.report, _generate_report, session_id)
    return _report_view(session_id)


@router.get("/reports")
def list_reports(limit: int = 10) -> list[dict]:
    return [_report_view(r["session_id"]) | {"date": r["date"], "title": r["title"]} for r in svc.list_reports(limit)]


# ---------- 力量数据 ----------

@router.get("/strength")
def list_strength() -> list[dict]:
    # 附上最近一次训练每组的实际表现和按规则采用的下次目标（新增字段，旧版 App 忽略）
    return review.strength_details(svc.list_strength())


class StrengthBody(BaseModel):
    exercise: str
    weight: float
    reps: int
    note: str = ""


@router.put("/strength")
def set_strength(body: StrengthBody) -> list[dict]:
    if not body.exercise.strip() or body.weight < 0 or body.reps <= 0:
        raise ValueError("动作名称、重量和次数都要填")
    svc.set_strength(body.exercise, body.weight, body.reps, body.note)
    return review.strength_details(svc.list_strength())


@router.delete("/strength")
def delete_strength(exercise: str) -> list[dict]:
    svc.delete_strength(exercise)
    return review.strength_details(svc.list_strength())


# ---------- 器材 ----------

@router.get("/equipment")
def get_equipment() -> dict:
    return equipment.catalog(svc.get_equipment_ids())


class EquipmentBody(BaseModel):
    ids: list[str]


@router.put("/equipment")
def put_equipment(body: EquipmentBody) -> dict:
    return equipment.catalog(svc.set_equipment(body.ids))


# ---------- 统计 ----------

@router.get("/stats")
def get_stats(period: str = "week", offset: int = 0) -> dict:
    if offset > 0:
        raise ValueError("不能查看未来")
    sessions = stats.sessions_in(period, offset)
    ai.cached_calories(sessions)
    return stats.summarize(period, offset, sessions) | {"body": stats.body_type(svc.get_profile())}


# One scan populates the short-lived per-account cache. Other requests await
# their turn outside the pool used for login, manual records and task polling.
_board_scans = CapacityLimiter(1)


@router.get("/leaderboard")
async def get_leaderboard(period: str = "week", offset: int = 0) -> dict:
    """只返回昵称与训练汇总；周／月含零训练账号，日榜按记录上榜，沿用请求时区。"""
    try:
        return await to_thread.run_sync(leaderboard.summarize, period, offset, limiter=_board_scans)
    except leaderboard.Unavailable as e:
        raise HTTPException(503, str(e)) from None


@router.get("/stats/activity")
def get_activity() -> dict:
    """训练打卡图：近一年每天的训练情况"""
    return stats.activity()
