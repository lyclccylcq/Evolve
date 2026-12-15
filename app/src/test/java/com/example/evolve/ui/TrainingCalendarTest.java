package com.example.evolve.ui;

import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.google.gson.FieldNamingPolicy;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;

import org.junit.Test;

import java.util.Calendar;
import java.util.Collections;
import java.util.List;

import static org.junit.Assert.*;

public class TrainingCalendarTest {
    private static final Gson JSON = new GsonBuilder()
            .setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES).create();

    private Models.ProgramResponse week() {
        Models.ProgramResponse response = new Models.ProgramResponse();
        String[] names = {"上肢（胸+三头）", "背部训练", "腿部", "恢复日", "肩+手臂", "慢跑", "休息"};
        Calendar date = Format.parseDate("2026-12-14");
        for (int i = 0; i < names.length; i++) {
            Models.PlanDay day = new Models.PlanDay();
            day.date = Format.isoDate(date);
            day.index = i;
            day.name = names[i];
            day.type = i == 3 || i == 6 ? "rest" : i == 5 ? "cardio" : "strength";
            day.focus = "不应出现在标题中的教练说明";
            response.week.add(day);
            date.add(Calendar.DAY_OF_MONTH, 1);
        }
        return response;
    }

    @Test public void headlineKeepsTargetsWithoutNotesOrChangingSavedNames() {
        Models.Today today = new Models.Today();
        assertEquals("暂无训练计划", TrainingCalendar.headline(today, "2026-12-14"));
        today.hasProgram = true;
        today.planDay = week().week.get(0);
        assertEquals("上肢", TrainingCalendar.headline(today, today.planDay.date));
        assertEquals("上肢（胸+三头）", today.planDay.name);
        assertEquals("腿部", TrainingCalendar.title("腿部力量训练 (主项)\n教练说明", "力量"));
        assertEquals("胸+三头", TrainingCalendar.title("胸+三头训练", "力量"));
        assertEquals("背部", TrainingCalendar.title("周三 · 背部训练｜控制节奏", "力量"));
        assertEquals("有氧", TrainingCalendar.title("有氧（中低强度）", "训练"));
        assertEquals("背部", TrainingCalendar.title("背部A（上背）", "力量"));
        assertEquals("训练", TrainingCalendar.title(null, "训练"));
        today.planDay = week().week.get(3);
        assertEquals("休息", TrainingCalendar.headline(today, today.planDay.date));
        today.planDay.cancelled = true;
        assertEquals("训练已取消", TrainingCalendar.headline(today, today.planDay.date));
    }

    @Test public void overnightSessionOnlyOverridesTodaysHeadlineWhileActive() {
        Models.Today today = new Models.Today();
        today.hasProgram = true;
        today.planDay = week().week.get(2);
        today.session = new Models.Session();
        today.session.date = "2026-12-15";
        today.session.title = "背部训练（划船）";
        today.session.notes = "训练记录与说明";
        today.session.status = "active";
        assertEquals("背部", TrainingCalendar.headline(today, "2026-12-16"));
        today.session.status = "done";
        assertEquals("腿部", TrainingCalendar.headline(today, "2026-12-16"));
        assertEquals("背部", TrainingCalendar.headline(today, "2026-12-15"));
    }

    @Test public void monthCoversLeapDaysYearBoundaryAndSixWeekGrids() {
        Models.ProgramResponse response = week();
        assertEquals("2027-01-01", TrainingCalendar.shiftMonth("2026-12-31", 1));
        assertEquals("2026-12-01", TrainingCalendar.shiftMonth("2027-01-31", -1));
        assertEquals("2024-02-01", TrainingCalendar.shiftMonth("2024-03-31", -1));
        List<TrainingCalendar.Day> days = TrainingCalendar.month("2024-02-12", response);
        assertEquals(29, days.size());
        assertEquals("2024-02-29", days.get(28).date);
        assertEquals("休息", days.get(28).label);
        assertEquals(28, TrainingCalendar.month("2025-02-01", response).size());
        assertEquals(30, TrainingCalendar.month("2026-11-12", response).size());
        days = TrainingCalendar.month("2026-03-29", response);
        assertEquals(31, days.size());
        assertEquals(6, TrainingCalendar.column(Format.parseDate(days.get(0).date)));
        assertEquals("休息", days.get(0).label);
        assertEquals("上肢", days.get(1).label);
        assertEquals("背部", days.get(30).label);
    }

    @Test public void oldServerRepeatsOnlyTemplateAndUsesExactDatesForFacts() {
        Models.ProgramResponse response = week();
        Models.PlanDay monday = response.week.get(0);
        monday.sessions.add(JSON.fromJson("{\"title\":\"胸部训练\",\"status\":\"done\"}", Models.SessionBrief.class));
        response.week.get(1).cancelled = true;
        List<TrainingCalendar.Day> days = TrainingCalendar.month("2026-12-14", response);
        assertEquals("胸部", days.get(13).label);
        assertTrue(days.get(13).completed);
        assertEquals("取消", days.get(14).label);
        assertEquals("上肢", days.get(20).label);
        assertFalse(days.get(20).completed);
        assertEquals("背部", days.get(21).label);
        assertEquals("有氧", days.get(18).label);
        assertEquals("慢跑", days.get(18).name);
        assertTrue(monday.trained());
        Models.Today today = JSON.fromJson("{\"has_program\":true,\"plan_day\":"
                + JSON.toJson(monday) + "}", Models.Today.class);
        assertEquals("胸部", TrainingCalendar.headline(today, monday.date));
    }

    @Test public void monthFactsOverrideWeekOnlyForTheirOwnDate() {
        Models.ProgramResponse response = JSON.fromJson("{\"month_activity\":{"
                + "\"2026-12-01\":{\"cancelled\":true,\"sessions\":[]},"
                + "\"2026-12-02\":{\"sessions\":[{\"title\":\"背部\",\"status\":\"done\"}]},"
                + "\"2026-12-06\":{\"sessions\":[{\"title\":\"晨跑\",\"status\":\"active\"}]}}}",
                Models.ProgramResponse.class);
        response.week = week().week;
        response.week.get(0).cancelled = true;
        List<TrainingCalendar.Day> days = TrainingCalendar.month("2026-12-14", response);
        assertEquals("已取消", days.get(0).status);
        assertEquals("背部训练", days.get(0).name);
        assertEquals("背部", days.get(1).label);
        assertTrue(days.get(1).completed);
        assertEquals("晨跑", days.get(5).label);
        assertEquals("训练中", days.get(5).status);
        assertFalse(days.get(5).completed);
        assertEquals("腿部", days.get(8).label);
        assertFalse(days.get(8).completed);
        assertEquals("上肢", days.get(13).label);
        response.monthActivity = Collections.emptyMap();
        assertEquals("周计划", TrainingCalendar.month("2026-12-14", response).get(13).status);
    }

    @Test public void noWeeklyProgramStillAllowsAnIndependentEntry() {
        Models.ProgramResponse response = week();
        for (Models.PlanDay item : response.week) {
            item.name = "";
            item.type = "unplanned";
        }
        response.monthActivity = JSON.fromJson("{\"month_activity\":{"
                + "\"2026-12-14\":{\"plan\":{\"name\":\"腿部训练\",\"type\":\"strength\"}}}}",
                Models.ProgramResponse.class).monthActivity;
        List<TrainingCalendar.Day> days = TrainingCalendar.month("2026-12-14", response);
        assertEquals("腿部", days.get(13).label);
        assertEquals("—", days.get(20).label);
        Models.Today today = new Models.Today();
        today.planDay = response.week.get(0);
        today.planDay.type = "strength";
        today.planDay.name = "腿部训练";
        today.planDay.custom = true;
        assertEquals("腿部", TrainingCalendar.headline(today, today.planDay.date));
    }

    @Test public void customMondayNeverReplacesOtherMondaysOrTemplate() {
        Models.ProgramResponse response = week();
        response.program = new Models.Program();
        for (Models.PlanDay day : response.week) {
            Models.ProgramDay template = new Models.ProgramDay();
            template.type = day.type;
            template.name = day.name;
            response.program.days.add(template);
        }
        response.week.get(0).custom = true;
        response.week.get(0).name = "背部";
        response.monthActivity = JSON.fromJson("{\"month_activity\":{"
                + "\"2026-12-14\":{\"plan\":{\"name\":\"背部\",\"type\":\"strength\"}},"
                + "\"2026-12-28\":{\"plan\":{\"name\":\"休息\",\"type\":\"rest\"}}}}",
                Models.ProgramResponse.class).monthActivity;
        List<TrainingCalendar.Day> days = TrainingCalendar.month("2026-12-14", response);
        assertEquals("上肢", days.get(6).label);
        assertEquals("背部", days.get(13).label);
        assertEquals("单日安排", days.get(13).status);
        assertEquals("上肢", days.get(20).label);
        assertEquals("休息", days.get(27).label);
        assertEquals("上肢", TrainingCalendar.month("2027-01-01", response).get(3).label);
        assertEquals("上肢（胸+三头）", response.program.days.get(0).name);
    }

    @Test public void incompleteWeeksAreNotShownAsValidSchedules() {
        Models.ProgramResponse response = week();
        assertTrue(TrainingCalendar.hasWeek(response.week));
        assertFalse(TrainingCalendar.hasWeek(null));
        assertFalse(TrainingCalendar.hasWeek(response.week.subList(0, 6)));
        response.week.set(4, null);
        assertFalse(TrainingCalendar.hasWeek(response.week));
    }

    @Test public void additionalSessionDoesNotHideTheMainWorkout() {
        Models.PlanDay plan = week().week.get(1);
        plan.sessions.add(JSON.fromJson("{\"title\":\"背部训练\",\"status\":\"done\"}", Models.SessionBrief.class));
        plan.sessions.add(JSON.fromJson("{\"title\":\"加练有氧\",\"status\":\"done\"}", Models.SessionBrief.class));
        TrainingCalendar.Day day = new TrainingCalendar.Day(plan);
        assertEquals("背部", day.label);
        assertEquals("背部训练、加练有氧", day.name);
        assertTrue(day.completed);
        plan.sessions.get(1).status = "active";
        day = new TrainingCalendar.Day(plan);
        assertEquals("加练", day.label);
        assertEquals("训练中", day.status);
    }
}
