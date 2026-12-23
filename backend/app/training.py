"""确定性的训练流程。首页、开始训练和补记不需要模型可用。"""
from . import db, goals, plan_constraints as rules, services as svc, training_review as review, workout


def ensure_weekly_program(program: dict | None) -> dict | None:
    """按周使用的计划。旧的循环规划（按顺序轮换的几天）按固定规则排成一周来用：不调用 AI，也不改保存的规划"""
    week = review.weekly_view(program)
    return {**week, "days": [rules.with_stretches(day) for day in week["days"]]} if week else None


def plan_today(plan_revision: str | None = None, *, reuse_active=False) -> dict:
    """开始训练时优先采用单日处方。只有周模板动作会采用规则计算的下次目标。"""
    program = ensure_weekly_program(svc.get_active_program())
    current = svc.get_day_plan(svc.today())
    if plan_revision and current["revision"] != plan_revision:
        raise svc.Conflict("计划或场地有变化，请看一下最新安排再开始")
    if not program and not current["custom"]:
        raise svc.NotFound("今天还没有计划，请点日期安排训练，或请教练制定计划。")
    idx = svc.today_index()
    day = current["day"] if current["custom"] else program["days"][idx]
    done_today = [s["title"] for s in svc.week_overview(program)[idx]["sessions"] if s["status"] == "done"]
    if done_today:
        title, exercises = "加练：有氧（中低强度）", _light_session()
        notes = f"今天已经练过「{'、'.join(done_today)}」，加练按固定安排：热身 + 中低强度有氧 + 核心，不重复今天练过的肌群。"
    elif day["type"] == "rest" or not day["exercises"]:
        title, exercises = "休息日加练：有氧（中低强度）", _light_session()
        notes = "今天是休息日，按固定安排做一次轻松的有氧和核心。想练别的就和教练说。"
    else:
        # 单日明确指定的重量优先，不能再次套用周模板的自动加重。
        title = day["name"]
        exercises = day["exercises"] if current["custom"] else review.prescribe(program, day)
        raised = [f"{e['name']} {workout.targets(t)[2]:g}→{e['weight']:g}kg"
                  for e, t in zip(exercises, day["exercises"]) if e.get("target_source") == "adopted"]
        notes = "；".join(x for x in (day.get("focus", ""), "按规则加重：" + "、".join(raised) if raised else "") if x)
    # 只有点「开始训练」会走到这里，是明确要练今天：建训练和清掉今天的取消标记在同一个事务里
    return svc.create_session(svc.clean_day_name(title), exercises, program["id"] if program else None, idx, notes, restore=True,
                              plan_revision=current["revision"], reuse_active=reuse_active)


def _light_session() -> list[dict]:
    """Keep the fixed extra-session structure while respecting available gear."""
    result = [dict(ex) for ex in review.LIGHT_SESSION]
    if "elliptical" not in (svc.current_equipment() or []):
        result[0]["name"] = "动态热身"
        result[1]["name"] = "快走"
    return rules.planned_moves({"type": "cardio", "exercises": result})


def program_view(month: str | None = None) -> dict:
    program = ensure_weekly_program(svc.get_active_program())
    if not program and month is None:
        return {"program": None, "today_index": None, "week": []}
    result = {"program": program, "today_index": svc.today_index() if program else None,
              "week": svc.week_overview(program, include_plans=False)}
    if month is not None:
        result["month_activity"] = svc.month_activity(month)
    return result


def today_view() -> dict:
    program = ensure_weekly_program(svc.get_active_program())
    week = svc.week_overview(program)
    scheduled = week[svc.today_index()]
    plan_day = scheduled if scheduled["type"] != "unplanned" else None
    day = svc.today()
    override = svc.day_override(day)
    gear = svc.current_equipment()
    current = svc.get_day_plan(day)
    with db.read_snapshot() as conn:
        reminder = goals.view(conn, svc.get_profile(conn))["reminder"]
    return {
        "goal_reminder": reminder,
        "session": svc.get_current_session(),
        "has_program": program is not None,
        "plan_day": plan_day,
        "week": week,
        "date": day,
        # 今天的训练被取消了（只影响今天，周计划不变）；点「开始训练」会恢复今天
        "cancelled": override is not None,
        "cancel_reason": override["reason"] if override else "",
        "plan_conflicts": rules.conflicts(program, gear),
        "equipment_conflicts": current["equipment_conflicts"],
        "plan_revision": current["revision"],
        # 兼容 1.5 及以前的 App
        "next_day": {"index": plan_day["index"], "name": plan_day["name"]} if plan_day else None,
    }


def start(plan_revision: str | None = None) -> dict:
    existing = svc.get_active_session()
    if existing:
        return existing
    was_cancelled = svc.is_cancelled(svc.today())
    session = plan_today(plan_revision, reuse_active=True)
    return session | {"day_restored": was_cancelled}


def sync_change(session: dict) -> dict:
    """训练完成后又补记、删组、改动作：按新的记录同步事实数据，返回最新的训练"""
    if session["status"] == "done":
        review.after_change(session["id"])
    return session
