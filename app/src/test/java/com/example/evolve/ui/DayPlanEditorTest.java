package com.example.evolve.ui;

import com.example.evolve.data.Models;
import com.google.gson.FieldNamingPolicy;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;

import org.junit.Test;

import static org.junit.Assert.*;

public class DayPlanEditorTest {
    @Test public void stretchesUseMinutesAndStayLastWhenEditing() {
        Models.ProgramDay day = new Models.ProgramDay();
        Models.ProgramExercise stretch = DayPlanEditor.exercise("拉伸胸肌", 4, "", "2", "", "", "换边");
        DayPlanEditor.put(day, -1, stretch);
        DayPlanEditor.put(day, -1, movement("卧推"));
        assertSame(stretch, day.exercises.get(1));
        assertEquals("2分钟", DayPlanEditor.target(stretch));
        assertEquals(1, stretch.sets);
        assertEquals(0, stretch.weight, 0);
        assertEquals(0, stretch.restSec);
        assertEquals("换边", stretch.notes);
        assertEquals("1分钟", DayPlanEditor.exercise("拉伸", 4, "", "1 分钟", "", "", "").reps);
        for (String invalid : new String[]{"0", "121", "-1", "0.5", "9999999999", "30秒"}) {
            try {
                DayPlanEditor.exercise("拉伸", 4, "", invalid, "", "", "");
                fail(invalid);
            } catch (IllegalArgumentException expected) {
                assertTrue(expected.getMessage().contains("分钟"));
            }
        }
    }

    private final Gson gson = new GsonBuilder()
            .setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES).create();

    private Models.ProgramExercise movement(String name) {
        return DayPlanEditor.exercise(name, 1, "4", "8-10", "22.5", "75", "匀速");
    }

    @Test public void responsesCannotCrossDateOrWeeklyScopes() {
        Models.PlanDetail day = gson.fromJson("{\"date\":\"2026-12-18\",\"revision\":\"version\","
                + "\"session_status\":\"active\",\"day\":{\"name\":\"背部\"}}", Models.PlanDetail.class);
        assertEquals("active", day.sessionStatus);
        assertTrue(DayPlanEditor.matches(day, "2026-12-18", -1));
        assertFalse(DayPlanEditor.matches(day, "2026-12-25", -1));
        assertFalse(DayPlanEditor.matches(day, null, 4));
        day.index = 4;
        assertFalse(DayPlanEditor.matches(day, "2026-12-18", -1));
        day.date = null;
        assertTrue(DayPlanEditor.matches(day, null, 4));
        assertFalse(DayPlanEditor.matches(day, null, 5));
    }

    @Test public void reorderingReplacingAndRemovingOnlyAffectsDraft() {
        Models.ProgramDay saved = new Models.ProgramDay();
        saved.type = "strength";
        saved.name = "背";
        saved.exercises.add(movement("划船"));
        saved.exercises.add(movement("下拉"));
        Models.ProgramDay draft = DayPlanEditor.copy(saved);
        DayPlanEditor.move(draft, 0, 1);
        assertEquals("下拉", draft.exercises.get(0).name);
        draft.exercises.set(1, movement("坐姿划船"));
        draft.exercises.remove(0);
        assertEquals(2, saved.exercises.size());
        assertEquals("划船", saved.exercises.get(0).name);
        String payload = gson.toJson(new Models.PlanChange("v1", draft));
        assertTrue(payload.contains("\"rest_sec\":75"));
        assertTrue(payload.contains("\"revision\":\"v1\""));
        assertFalse(payload.contains("下拉"));
        assertFalse(payload.contains("index"));
        assertFalse(payload.contains("date"));
        Models.ProgramExercise parsed = gson.fromJson(payload, Models.PlanChange.class).day.exercises.get(0);
        assertEquals("匀速", parsed.notes);
        assertEquals("8-10", parsed.reps);
        assertEquals(22.5, parsed.weight, 0);
        assertTrue(DayPlanEditor.target(parsed).contains("75 秒"));
    }

    @Test public void dayTypesAndEmptyPlansAreValidated() {
        Models.ProgramDay day = new Models.ProgramDay();
        day.name = "测试";
        day.type = "rest";
        assertNull(DayPlanEditor.problem(day));
        day.exercises.add(movement("划船"));
        assertNotNull(DayPlanEditor.problem(day));
        day.type = "cardio";
        assertNotNull(DayPlanEditor.problem(day));
        day.exercises.clear();
        assertNotNull(DayPlanEditor.problem(day));
        day.exercises.add(DayPlanEditor.exercise("快走", 3, "1", "20分钟", "0", "0", ""));
        assertNull(DayPlanEditor.problem(day));
        day.type = "strength";
        day.exercises.add(movement("划船"));
        assertNull(DayPlanEditor.problem(day));
    }

    @Test public void badNumbersCannotBecomeDefaults() {
        for (String[] fields : new String[][]{{"0", "5", "0"}, {"21", "0", "90"},
                {"3", "-1", "60"}, {"3", "NaN", "90"}, {"3", "2", "601"}, {"3", "", "0"}}) {
            try {
                DayPlanEditor.exercise("动作", 1, fields[0], "8", fields[1], fields[2], "");
                fail("应拒绝无效输入");
            } catch (IllegalArgumentException expected) {
                assertNotNull(expected.getMessage());
            }
        }
    }
}
