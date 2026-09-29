import logging
import os

from dotenv import load_dotenv

load_dotenv()

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from . import ai, services as svc, stats  # noqa: E402
from .db import init_db  # noqa: E402

logging.basicConfig(level=logging.INFO)

API_TOKEN = os.environ.get("EVOLVE_TOKEN", "")


def require_token(authorization: str = Header(default="")) -> None:
    if API_TOKEN and authorization != f"Bearer {API_TOKEN}":
        raise HTTPException(401, "token 错误")


init_db()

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
def start_today() -> dict:
    existing = svc.get_today_session()
    if existing and existing["status"] == "active":
        return existing
    return ai.plan_today()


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
    session = svc.finish_session(session_id, body.notes if body else None)
    # 热量估算要调 AI，放到后台，不让用户等
    background.add_task(ai.ensure_calories, [session])
    return session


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

@api.get("/lifts")
def list_lifts() -> list[dict]:
    return svc.list_lifts()


class LiftBody(BaseModel):
    exercise: str
    one_rm: float
    note: str = ""


@api.put("/lifts")
def set_lift(body: LiftBody) -> list[dict]:
    if not body.exercise.strip() or body.one_rm <= 0:
        raise ValueError("动作名称和重量都要填")
    svc.set_lift(body.exercise, body.one_rm, body.note)
    return svc.list_lifts()


@api.delete("/lifts")
def delete_lift(exercise: str) -> list[dict]:
    svc.delete_lift(exercise)
    return svc.list_lifts()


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
