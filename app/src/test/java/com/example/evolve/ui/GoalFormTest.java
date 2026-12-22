package com.example.evolve.ui;

import com.example.evolve.data.Models.GoalPlan;

import org.junit.Test;

import java.util.Collections;
import java.util.Map;

import static org.junit.Assert.*;

public class GoalFormTest {
    private final GoalPlan before = new GoalPlan();
    private final GoalForm form = new GoalForm();

    public GoalFormTest() {
        before.age = 28;
        before.currentKg = 80;
        before.heightCm = 170;
        form.age = "28";
        form.current = "80";
        form.height = "170";
        form.target = "72";
        form.weeks = "16";
        form.exercise = "杠铃卧推";
        form.reps = "5";
    }

    @Test public void editingGoalDoesNotFakeAWeighIn() {
        Map<String, String> data = form.patch(before, false);
        assertEquals("fat_loss", data.get("plan_mode"));
        assertEquals("72", data.get("plan_target_kg"));
        assertEquals("16", data.get("plan_weeks"));
        assertEquals(3, data.size());
        assertEquals(Collections.singletonMap("weight_kg", "80"), form.patch(before, true));
        before.updateDue = true;
        assertEquals("80", form.patch(before, false).get("weight_kg"));
    }

    @Test public void strengthTargetsAreNotBodyWeight() {
        form.strength = true;
        form.target = "100";
        Map<String, String> data = form.patch(before, false);
        assertEquals("strength", data.get("plan_mode"));
        assertEquals("杠铃卧推", data.get("plan_exercise"));
        assertEquals("5", data.get("plan_reps"));
        assertFalse(data.containsKey("weight_kg"));
        form.target = "0";
        assertEquals("0", form.patch(before, false).get("plan_target_kg"));
        form.reps = "-1";
        assertThrows(IllegalArgumentException.class, () -> form.patch(before, false));
    }

    @Test public void rejectUnrealisticAndInvalidTargets() {
        for (String invalid : new String[]{"NaN", "100", "50", "63", "0", ""}) {
            form.target = invalid;
            assertThrows(IllegalArgumentException.class, () -> form.patch(before, false));
        }
        form.target = "72";
        form.age = "17";
        assertThrows(IllegalArgumentException.class, () -> form.patch(before, false));
        form.current = "NaN";
        assertThrows(IllegalArgumentException.class, () -> form.patch(before, true));
    }
}
