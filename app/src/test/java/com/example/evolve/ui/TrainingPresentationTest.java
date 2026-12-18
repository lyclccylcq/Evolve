package com.example.evolve.ui;

import com.example.evolve.data.Models;
import org.junit.Test;
import java.util.Arrays;
import java.util.Collections;
import static org.junit.Assert.*;

public class TrainingPresentationTest {
    @Test public void stretchFollowsCardioButNeverInflatesWorkingSets() {
        Models.Session s = new Models.Session();
        Models.SessionExercise stretch = ex(4, "stretch", 1, 0), cardio = ex(3, "cardio", 1, 1);
        stretch.targetReps = "2分钟";
        s.exercises = Arrays.asList(stretch, cardio);
        assertSame(stretch, TrainingPresentation.afterRecording(s.exercises, 3));
        assertFalse(TrainingPresentation.complete(stretch));
        assertEquals("2 分钟", TrainingPresentation.targetSummary(stretch));
        stretch.sets.add(new Models.SetLog());
        assertTrue(TrainingPresentation.complete(stretch));
        assertEquals(1, com.example.evolve.data.Stats.doneSets(s));
        assertEquals(1, com.example.evolve.data.Stats.targetSets(s));
    }

    private Models.SessionExercise ex(long id, String kind, int target, int done) {
        Models.SessionExercise ex = new Models.SessionExercise();
        ex.id = id; ex.kind = kind; ex.targetSets = target; ex.targetReps = "8–12 次";
        for (int i = 0; i < done; i++) ex.sets.add(new Models.SetLog());
        return ex;
    }

    @Test public void initialFocusFollowsTrainingOrderWithoutMutatingServerOrder() {
        Models.SessionExercise strength = ex(1, "strength", 3, 0), warmup = ex(2, "warmup", 8, 0);
        java.util.List<Models.SessionExercise> source = Arrays.asList(strength, warmup);
        assertSame(warmup, TrainingPresentation.focus(source, -1));
        assertSame(strength, source.get(0));
    }

    @Test public void manualFocusSurvivesRefreshEvenForCompletedExercise() {
        Models.SessionExercise first = ex(1, "strength", 3, 0), done = ex(2, "strength", 2, 2);
        assertSame(done, TrainingPresentation.focus(Arrays.asList(first, done), 2));
    }

    @Test public void recordingAdvancesOnlyWhenTheCurrentExerciseIsComplete() {
        Models.SessionExercise first = ex(1, "strength", 2, 1), second = ex(2, "core", 3, 0);
        assertSame(first, TrainingPresentation.afterRecording(Arrays.asList(first, second), 1));
        first.sets.add(new Models.SetLog());
        assertSame(second, TrainingPresentation.afterRecording(Arrays.asList(first, second), 1));
    }

    @Test public void removedSelectionFallsBackAndAllDoneStaysReachable() {
        Models.SessionExercise done = ex(1, "strength", 2, 2), pending = ex(2, "core", 2, 1);
        assertSame(pending, TrainingPresentation.focus(Arrays.asList(done, pending), 99));
        pending.sets.add(new Models.SetLog());
        assertSame(pending, TrainingPresentation.focus(Arrays.asList(done, pending), 99));
        assertNull(TrainingPresentation.focus(Collections.emptyList(), -1));
    }

    @Test public void timedExerciseNeedsOneRecordAndNextCanReturnToSkippedExercise() {
        Models.SessionExercise warmup = ex(1, "warmup", 10, 1), first = ex(2, "strength", 3, 0);
        Models.SessionExercise last = ex(3, "cardio", 9, 0);
        assertTrue(TrainingPresentation.complete(warmup));
        assertSame(first, TrainingPresentation.next(Arrays.asList(warmup, first, last), 3));
        assertSame(last, TrainingPresentation.next(Arrays.asList(warmup, first, last), 2));
    }

    @Test public void targetsKeepRangesAndCorrectTimeUnits() {
        Models.SessionExercise strength = ex(1, "strength", 3, 0);
        strength.targetWeight = 12.5;
        assertEquals("12.5", TrainingPresentation.weightValue(strength));
        assertEquals("8–12", TrainingPresentation.repsValue(strength));
        assertEquals("次", TrainingPresentation.repsUnit(strength));
        strength.kind = "core"; strength.targetReps = "45 秒"; strength.targetWeight = 0;
        assertEquals("自重", TrainingPresentation.weightValue(strength));
        assertEquals("45 秒", TrainingPresentation.targetSummary(strength));
        strength.kind = "cardio"; strength.targetReps = "30分钟";
        assertEquals("30 分钟", TrainingPresentation.targetSummary(strength));
    }

    @Test public void missingOrNonNumericTargetDoesNotInventRepetitions() {
        Models.SessionExercise ex = ex(1, "strength", 3, 0);
        ex.targetReps = null;
        assertEquals("—", TrainingPresentation.repsValue(ex));
        assertEquals("", TrainingPresentation.repsUnit(ex));
        ex.targetReps = "力竭";
        assertEquals("力竭", TrainingPresentation.repsValue(ex));
        assertEquals("", TrainingPresentation.repsUnit(ex));
    }

    @Test public void historyDisplaysActualValuesAndExerciseUnits() {
        Models.SessionExercise ex = ex(1, "strength", 3, 0);
        Models.SetLog actual = new Models.SetLog(); actual.weight = 57.5; actual.reps = 9;
        assertEquals("57.5 kg × 9 次", TrainingPresentation.recordSummary(ex, actual));
        ex.kind = "core"; ex.targetReps = "45秒"; actual.weight = 0; actual.reps = 37;
        assertEquals("37 秒", TrainingPresentation.recordSummary(ex, actual));
        ex.kind = "warmup"; actual.reps = 6;
        assertEquals("6 分钟", TrainingPresentation.recordSummary(ex, actual));
    }
}
