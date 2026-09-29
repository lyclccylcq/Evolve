import json
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from . import ai, equipment, services as svc, stats  # noqa: E402
from .db import DB_PATH, init_db  # noqa: E402

logging.basicConfig(level=logging.INFO)

API_TOKEN = os.environ.get("EVOLVE_TOKEN", "")
# App 安装包：release.sh 上传最新版本的 APK 和 latest.json 到这里
RELEASES_DIR = Path(os.environ.get("EVOLVE_RELEASES", Path(DB_PATH).resolve().parent / "releases"))


def require_token(authorization: str = Header(default="")) -> None:
    if API_TOKEN and authorization != f"Bearer {API_TOKEN}":
        raise HTTPException(401, "token 错误")


init_db()
svc.backfill_strength()

app = FastAPI(title="Evolve")
api = FastAPI(dependencies=[Depends(require_token)])


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@api.exception_handler(svc.NotFound)
def _not_found(_: Request, e: svc.NotFound):
    return JSONResponse({"detail": str(e)}, status_code=404)


@api.exception_handler(ValueError)
def _bad_request(_: Request, e: ValueError):
    return JSONResponse({"detail": str(e)}, status_code=400)


# ---------- 资料 & 规划 ----------

@api.get("/profile")
def get_profile() -> dict:
    return svc.get_profile()


@api.put("/profile")
def put_profile(patch: dict) -> dict:
    return svc.update_profile(patch)


@api.get("/program")
def get_program() -> dict:
    program = svc.get_active_program()
    if not program:
        return {"program": None, "next_day_index": None}
    return {"program": program, "next_day_index": svc.next_day_index(program)}


# ---------- 训练 ----------

@api.get("/today")
def get_today() -> dict:
    program = svc.get_active_program()
    next_day = None
    if program:
        idx = svc.next_day_index(program)
        next_day = {"index": idx, "name": program["days"][idx]["name"]}
    return {
        "session": svc.get_today_session(),
        "has_program": program is not None,
        "next_day": next_day,
    }


@api.post("/today/start")
def start_today(background: BackgroundTasks) -> dict:
    existing = svc.get_today_session()
    if existing and existing["status"] == "active":
        return existing
    # 之前忘了点「完成」的训练自动结束，力量数据和热量照常更新
    stale = [s for s in svc.list_sessions(10) if s["status"] == "active" and s["date"] < svc.today()]
    for s in stale:
        _finish(s["id"], None, background)
    return ai.plan_today()


def _finish(session_id: int, notes: str | None, background: BackgroundTasks) -> dict:
    session = svc.finish_session(session_id, notes)
    svc.sync_strength_from_session(session)
    # 热量估算要调 AI，放到后台，不让用户等
    background.add_task(ai.ensure_calories, [session])
    return session


@api.get("/sessions")
def list_sessions(limit: int = 30) -> list[dict]:
    return svc.list_sessions(limit)


@api.get("/sessions/{session_id}")
def get_session(session_id: int) -> dict:
    return svc.get_session(session_id)


class FinishBody(BaseModel):
    notes: str | None = None


@api.post("/sessions/{session_id}/finish")
def finish_session(session_id: int, background: BackgroundTasks, body: FinishBody | None = None) -> dict:
    return _finish(session_id, body.notes if body else None, background)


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


@api.post("/sessions/{session_id}/exercises")
def add_exercise(session_id: int, body: ExerciseBody) -> dict:
    return svc.add_exercise(session_id, body.model_dump())


@api.delete("/exercises/{exercise_id}")
def remove_exercise(exercise_id: int) -> dict:
    return svc.remove_exercise(exercise_id)


class SetBody(BaseModel):
    weight: float
    reps: int
    rpe: float | None = None


@api.post("/exercises/{exercise_id}/sets")
def log_set(exercise_id: int, body: SetBody) -> dict:
    return svc.log_set(exercise_id, body.weight, body.reps, body.rpe)


@api.delete("/sets/{set_id}")
def delete_set(set_id: int) -> dict:
    return svc.delete_set(set_id)


# ---------- 力量数据 ----------

@api.get("/strength")
def list_strength() -> list[dict]:
    return svc.list_strength()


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
    return svc.list_strength()


@api.delete("/strength")
def delete_strength(exercise: str) -> list[dict]:
    svc.delete_strength(exercise)
    return svc.list_strength()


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
    return stats.summarize(period, offset, sessions)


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
    meal: str
    description: str
    calories: float = 0
    protein_g: float = 0
    carbs_g: float = 0
    fat_g: float = 0
    date: str | None = None


@api.post("/meals")
def add_meal(body: MealBody) -> dict:
    return svc.add_meal(body.model_dump())


@api.delete("/meals/{meal_id}")
def delete_meal(meal_id: int) -> dict:
    svc.delete_meal(meal_id)
    return {"ok": True}


# ---------- App 更新 ----------

def _latest_release() -> dict | None:
    meta = RELEASES_DIR / "latest.json"
    if not meta.exists():
        return None
    info = json.loads(meta.read_text(encoding="utf-8"))
    return info if (RELEASES_DIR / info["file"]).exists() else None


@api.get("/app/latest")
def app_latest() -> dict:
    """最新版本信息；还没有上传过安装包时 version_code 为 0"""
    info = _latest_release()
    if not info:
        return {"version_code": 0}
    return {k: info[k] for k in ("version_code", "version_name", "notes", "size", "sha256")}


@api.get("/app/download")
def app_download() -> FileResponse:
    info = _latest_release()
    if not info:
        raise svc.NotFound("还没有可下载的安装包")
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
    except Exception as e:
        logging.exception("chat failed")
        raise HTTPException(502, f"AI 调用失败：{e}")


@api.delete("/chat/{thread}")
def clear_chat(thread: str) -> dict:
    svc.clear_chat(thread)
    return {"ok": True}


app.mount("/api", api)
