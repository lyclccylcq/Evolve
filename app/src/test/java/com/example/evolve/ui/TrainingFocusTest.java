package com.example.evolve.ui;

import static org.junit.Assert.assertEquals;

import com.example.evolve.data.Models;

import org.junit.Test;

public class TrainingFocusTest {
    @Test public void headlineAndDayUseTheSameFocusWithoutChangingThePlan() {
        Models.Today today = new Models.Today();
        Models.PlanDay plan = today.planDay = new Models.PlanDay();
        plan.date = "2026-12-16";
        plan.name = "周三 · 上肢B（背＋二头）";
        TrainingCalendar.Day day = new TrainingCalendar.Day(plan);
        assertEquals("背部", TrainingCalendar.headline(today, plan.date));
        assertEquals("背部", day.title);
        assertEquals("背部", day.label);
        assertEquals(TrainingFocus.BACK, TrainingFocus.of(day.title));
        assertEquals("周三 · 上肢B（背＋二头）", day.name);
        assertEquals(day.name, plan.name);

        today.session = new Models.Session();
        today.session.date = plan.date;
        today.session.title = "下肢训练 ( 腿部 + 臀 )";
        assertEquals("腿部", TrainingCalendar.headline(today, plan.date));
        assertEquals("下肢训练 ( 腿部 + 臀 )", today.session.title);
        assertEquals("胸部", TrainingCalendar.title("上肢（胸肌、三头）", "力量"));
        assertEquals("臀部", TrainingCalendar.title("下肢（臀/腿）", "力量"));
    }

    @Test public void lowerBodyCoachTitlesUseTheSpecificArea() {
        assertEquals("腿部", TrainingCalendar.title("下肢（股四头为主）", "力量"));
        assertEquals("腿部", TrainingCalendar.title("下肢（股四头肌为主）", "力量"));
        assertEquals("臀部", TrainingCalendar.title("下肢（臀+腿后侧）", "力量"));
        assertEquals("下肢", TrainingCalendar.title("下肢（股四头放松）", "力量"));
    }

    @Test public void noGuessingFromNotesOrMixedTitles() {
        for (String name : new String[]{"上肢（轻量）", "上肢（背部不适）", "上肢（腿）", "上肢(肩", "上肢"}) {
            assertEquals("上肢", TrainingCalendar.title(name, "力量"));
        }
        assertEquals("下肢", TrainingCalendar.title("下肢（胸）", "力量"));
        assertEquals("胸+背", TrainingCalendar.title("胸+背训练", "力量"));
        assertEquals("自选", TrainingCalendar.title("自选（胸）", "力量"));
        assertEquals(TrainingFocus.NONE, TrainingFocus.of("胸+背"));
        assertEquals(TrainingFocus.NONE, TrainingFocus.of("背包徒步"));
        assertEquals(TrainingFocus.NONE, TrainingFocus.of("休息"));
    }
}
