package com.example.evolve.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import com.example.evolve.data.Models;
import com.example.evolve.ui.TodayState.Action;

import org.junit.Test;

public class TodayStateTest {
    private final Models.Today today = new Models.Today();

    private TodayState state() {
        return new TodayState(today, "2026-12-19");
    }

    private void plan(String type) {
        today.planDay = new Models.PlanDay();
        today.planDay.type = type;
    }

    private void session(String date, String status) {
        today.session = new Models.Session();
        today.session.date = date;
        today.session.status = status;
    }

    @Test public void noPlanRestCardioAndCancelledKeepTheirOwnActions() {
        assertEquals(Action.PLAN, state().action);
        plan("strength");
        assertEquals(Action.START, state().action);
        plan("cardio");
        assertEquals(Action.CARDIO, state().action);
        plan("rest");
        assertEquals(Action.LIGHT, state().action);
        today.planDay.cancelled = true;
        assertEquals(Action.RESTORE, state().action);
    }

    @Test public void crossingMidnightDoesNotFinishTheActiveWorkout() {
        plan("strength");
        session("2026-12-18", "active");
        today.equipmentConflicts.add("fixture");
        TodayState active = state();
        assertTrue(active.active);
        assertFalse(active.previous || active.completed || active.dayConflict);
        assertEquals(Action.NONE, active.action);

        today.session.status = "done";
        TodayState lastNight = state();
        assertTrue(lastNight.previous);
        assertFalse(lastNight.completed);
        assertTrue(lastNight.dayConflict);
        assertEquals(Action.START, lastNight.action);
    }

    @Test public void todaysCompletionTakesPriorityOverOtherPlanFlags() {
        plan("rest");
        today.planDay.cancelled = true;
        today.equipmentConflicts.add("fixture");
        today.planConflicts.add("other");
        session("2026-12-19", "done");
        assertEquals(Action.EXTRA, state().action);
        assertFalse(state().dayConflict);
        assertTrue(state().weekConflict);
        today.session = null;
        Models.SessionBrief done = new Models.SessionBrief();
        done.status = "done";
        today.planDay.sessions.add(done);
        assertEquals(Action.EXTRA, state().action);
    }

    @Test public void stretchIsPartOfProgressAndCountsOnce() {
        session("2026-12-19", "active");
        Models.Session session = today.session;
        assertFalse(TrainingPresentation.progress(session).promptFinish);
        Models.SessionExercise main = new Models.SessionExercise();
        main.targetSets = 2;
        main.sets.add(new Models.SetLog());
        main.sets.add(new Models.SetLog());
        session.exercises.add(main);
        Models.SessionExercise stretch = new Models.SessionExercise();
        stretch.kind = "stretch";
        stretch.targetSets = 3;
        session.exercises.add(stretch);
        TrainingPresentation.Progress progress = TrainingPresentation.progress(session);
        assertEquals(50, progress.percent());
        assertEquals(1, progress.remaining());
        assertFalse(progress.promptFinish);
        stretch.sets.add(new Models.SetLog());
        assertTrue(TrainingPresentation.progress(session).promptFinish);
        session.status = "done";
        progress = TrainingPresentation.progress(session);
        assertFalse(progress.promptFinish);
        assertEquals(0, progress.remaining());
        assertEquals(100, progress.percent());
    }
}
