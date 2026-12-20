package com.example.evolve.ui;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;

import java.util.ArrayList;
import java.util.Calendar;
import java.util.List;
import java.util.Map;

/** 周一为首列。仅重复周计划，实际训练与取消始终按完整日期匹配。 */
final class TrainingCalendar {
    static final String[] WEEK = {"一", "二", "三", "四", "五", "六", "日"};

    private TrainingCalendar() {}

    static boolean hasWeek(List<Models.PlanDay> week) {
        if (week == null || week.size() != WEEK.length) return false;
        for (Models.PlanDay day : week) {
            if (day == null || Format.isBlank(day.date)) return false;
        }
        return true;
    }

    static String headline(Models.Today today, String date) {
        Models.Session session = today.session;
        if (session != null && (session.isActive() || date.equals(session.date))) {
            return title(session.title, "训练");
        }
        Models.PlanDay plan = today.planDay;
        if (plan == null) return "暂无训练计划";
        return new Day(plan).title;
    }

    /** 保留自定义名称里的并列部位。只在展示时收起编号、括号内补充和训练后缀。 */
    static String title(String name, String fallback) {
        if (Format.isBlank(name)) return fallback;
        String first = name.trim().split("[\r\n。；;|｜]", 2)[0].trim();
        if (first.isEmpty()) return fallback;
        first = first.replaceFirst("^(?:星期|周)[一二三四五六日天]\\s*[·:：-]\\s*(?=\\S)", "");
        String main = first.split("[（(]", 2)[0].trim();
        if (main.isEmpty() || main.equals("力量") || main.equals("训练") || main.equals("力量训练")) {
            return first;
        }
        String shortName = main.replaceFirst("(?<=[\\u4e00-\\u9fff])\\s*[AB12]$", "")
                .replaceFirst("(?:力量训练|训练日|训练)$", "").trim();
        return TrainingFocus.refine(shortName.isEmpty() ? main : shortName, first);
    }

    private static String label(String title) {
        if (title.startsWith("休息日加练") || title.startsWith("加练")) return "加练";
        String part = title.split("[ +＋、·（(：:]", 2)[0];
        if (part.isEmpty()) part = title;
        return part.codePointCount(0, part.length()) <= 2 ? part : part.substring(0, part.offsetByCodePoints(0, 2));
    }

    static final class Day {
        final String date;
        final int number;
        final int weekday;
        final String friendlyDate;
        final String name;
        final String title;
        final String label;
        final String status;
        final boolean completed;
        final boolean muted;

        Day(Models.PlanDay plan) {
            this(Format.parseDate(plan.date), plan, null);
        }

        private Day(Calendar cal, Models.PlanDay plan, Map<String, Models.DayActivity> month) {
            date = Format.isoDate(cal);
            number = cal.get(Calendar.DAY_OF_MONTH);
            weekday = column(cal);
            friendlyDate = Format.monthDay(cal) + " " + Format.weekday(cal);
            // 未按月查询或旧服务端忽略 month 参数时，只能确认周计划中七个日期的状态。
            Models.DayActivity activity = month == null ? (date.equals(plan.date) ? plan : null) : month.get(date);
            Models.SessionBrief actual = null;
            StringBuilder sessions = new StringBuilder();
            if (activity != null) {
                for (Models.SessionBrief s : activity.sessions) {
                    if (!"active".equals(s.status) && !"done".equals(s.status)) continue;
                    // 加练不覆盖当天主项。选中日期后可看到每一场的名称。
                    if (actual == null || "active".equals(s.status)) actual = s;
                    if (Format.isBlank(s.title)) continue;
                    if (sessions.length() > 0) sessions.append("、");
                    sessions.append(s.title);
                }
            }
            completed = activity != null && activity.trained();
            boolean cancelled = activity != null && activity.cancelled;
            boolean empty = "unplanned".equals(plan.type);
            muted = actual == null && (cancelled || plan.isRest() || empty);
            String fallback = plan.isRest() ? "休息" : plan.isCardio() ? "有氧" : "力量";
            String planned = Format.isBlank(plan.name) ? fallback : plan.name;
            if (actual != null) {
                name = sessions.length() == 0 ? planned : sessions.toString();
                title = TrainingCalendar.title(Format.isBlank(actual.title) ? planned : actual.title, fallback);
                label = TrainingCalendar.label(title);
                status = "active".equals(actual.status) ? "训练中" : "已完成";
            } else if (empty && !cancelled) {
                name = title = "暂无安排";
                label = "—";
                status = "可添加计划";
            } else {
                name = planned;
                title = cancelled ? "训练已取消" : plan.isRest() ? "休息" : TrainingCalendar.title(name, fallback);
                label = cancelled ? "取消" : plan.isCardio() ? "有氧" : TrainingCalendar.label(title);
                status = cancelled ? "已取消" : plan.custom ? "单日安排" : plan.isRest() ? "休息日" : "周计划";
            }
        }
    }

    static int column(Calendar date) {
        return (date.get(Calendar.DAY_OF_WEEK) - Calendar.MONDAY + 7) % 7;
    }

    static String shiftMonth(String date, int offset) {
        Calendar first = Format.parseDate(date);
        first.set(Calendar.DAY_OF_MONTH, 1);
        first.add(Calendar.MONTH, offset);
        return Format.isoDate(first);
    }

    static List<Day> month(String selected, Models.ProgramResponse source) {
        Calendar date = Format.parseDate(selected);
        date.set(Calendar.DAY_OF_MONTH, 1);
        int count = date.getActualMaximum(Calendar.DAY_OF_MONTH);
        List<Day> days = new ArrayList<>(count);
        for (int i = 0; i < count; i++) {
            int weekday = column(date);
            String iso = Format.isoDate(date);
            Models.PlanDay plan = source.week.get(weekday);
            Models.DayActivity activity = source.monthActivity == null ? null : source.monthActivity.get(iso);
            Models.ProgramDay custom = activity == null ? null : activity.plan;
            // 新服务端的 week 仅有模板，兼容混有本周单日安排的响应。
            if (custom != null || (plan.custom && !iso.equals(plan.date))) {
                Models.ProgramDay actual = custom;
                if (actual == null && source.program != null && source.program.days.size() == 7) {
                    actual = source.program.days.get(weekday);
                }
                plan = new Models.PlanDay();
                plan.name = actual == null ? "" : actual.name;
                plan.type = actual == null ? "unplanned" : actual.type;
                plan.custom = custom != null;
            }
            days.add(new Day(date, plan, source.monthActivity));
            date.add(Calendar.DAY_OF_MONTH, 1);
        }
        return days;
    }
}
