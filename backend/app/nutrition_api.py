"""饮食记录与统计。照片估算和用户确认写入属于两个请求。"""
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from . import ai, ai_config, ai_dispatcher, chat_photo, meal_photo, nutrition, services as svc, stats

router = APIRouter()


# ---------- 饮食 ----------

@router.get("/diet")
def get_diet(date: str | None = None) -> dict:
    return nutrition.day_view(date or svc.today())


class MealBody(BaseModel):
    meal: str = Field(min_length=1, max_length=32)
    description: str = Field(min_length=1, max_length=4000)
    calories: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)
    protein_g: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)
    carbs_g: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)
    fat_g: float = Field(default=0, ge=0, le=100000, allow_inf_nan=False)
    date: str | None = None
    request_id: str | None = Field(default=None, min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/meals")
def add_meal(body: MealBody) -> dict:
    return nutrition.add_meal(body.model_dump())


class ConfirmedMealBody(MealBody):
    date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    request_id: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/meals/confirm")
def confirm_meal(body: ConfirmedMealBody) -> dict:
    # A dedicated route prevents old servers from silently ignoring request_id.
    return nutrition.add_meal(body.model_dump())


@router.post("/diet/photo/estimate")
async def estimate_meal_photo(request: Request) -> dict:
    body = await chat_photo.read_body(request)
    message, image = await run_in_threadpool(chat_photo.validate, body)
    try:
        return await ai_dispatcher.call(meal_photo.estimate, message, image)
    except (ai.QuotaExceeded, ai_config.AIConfigError):
        raise
    except Exception as error:
        # Never log model output, photo bytes or exception text containing an image.
        logging.warning("meal photo estimate failed (%s)", type(error).__name__)
        raise HTTPException(502, "饮食估算失败，请重试或手动录入") from None


@router.delete("/meals/{meal_id}")
def delete_meal(meal_id: int) -> dict:
    nutrition.delete_meal(meal_id)
    return {"ok": True}


@router.get("/stats/diet")
def get_diet_stats(period: str = "week", offset: int = 0) -> dict:
    if offset > 0:
        raise ValueError("不能查看未来")
    sessions = stats.sessions_in(period, offset)
    ai.cached_calories(sessions)
    return stats.diet_summary(period, offset, stats.meals_in(period, offset), sessions,
                              svc.get_profile(), nutrition.get_diet_plan())
