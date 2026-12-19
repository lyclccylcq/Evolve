package com.example.evolve.ui;

import com.example.evolve.data.Models;

/** 首页展示的判断只依赖这次响应和用户当地日期，不能按手机当前时间重算跨日训练。 */
final class TodayState {
    enum Action {
        NONE("", false),
        PLAN("找教练制定计划", false),
        START("开始今天的训练", false),
        CARDIO("开始今天的有氧", false),
        EXTRA("加练有氧和核心", true),
        RESTORE("恢复并开始训练", true),
        LIGHT("加练轻松有氧", true);

        final String label;
        final boolean secondary;

        Action(String label, boolean secondary) {
            this.label = label;
            this.secondary = secondary;
        }
    }

    final boolean active;
    final boolean previous;
    final boolean completed;
    final boolean dayConflict;
    final boolean weekConflict;
    final Action action;

    TodayState(Models.Today today, String date) {
        Models.Session session = today.session;
        Models.PlanDay plan = today.planDay;
        active = session != null && session.isActive();
        previous = session != null && !active && !date.equals(session.date);
        completed = (session != null && !active && !previous) || (plan != null && plan.trained());
        dayConflict = !active && !completed && equipmentConflict(today);
        weekConflict = today.planConflicts != null && !today.planConflicts.isEmpty();
        action = actionFor(plan);
    }

    static boolean equipmentConflict(Models.Today today) {
        return today != null && today.equipmentConflicts != null && !today.equipmentConflicts.isEmpty();
    }

    private Action actionFor(Models.PlanDay plan) {
        if (active) return Action.NONE;
        if (plan == null) return Action.PLAN;
        if (completed) return Action.EXTRA;
        if (plan.cancelled) return Action.RESTORE;
        if (plan.isRest()) return Action.LIGHT;
        return plan.isCardio() ? Action.CARDIO : Action.START;
    }
}
