package com.example.evolve.timer;

import com.example.evolve.data.Models;
import com.google.gson.Gson;
import java.util.Arrays;
import org.junit.Test;
import static org.junit.Assert.*;

public class RestTargetTest {
    private Models.SessionExercise exercise(long id, String name, String kind, int target, int done) {
        Models.SessionExercise ex = new Models.SessionExercise();
        ex.id = id; ex.name = name; ex.kind = kind; ex.targetSets = target;
        ex.targetWeight = 20; ex.targetReps = "8–12次";
        for (int i = 0; i < done; i++) ex.sets.add(new Models.SetLog());
        return ex;
    }
    private Models.Session session(Models.SessionExercise... exercises) {
        Models.Session session = new Models.Session();
        session.id = 42; session.status = "active"; session.exercises = Arrays.asList(exercises);
        return session;
    }

    @Test public void sameExerciseKeepsExactNameAndNextSet() {
        Models.SessionExercise current = exercise(1, "动作 第 2 组（变式）", "strength", 3, 1);
        RestTarget target = RestTarget.afterRecording(session(current), current);
        assertNotNull(target); assertEquals(1, target.exerciseId); assertEquals(42, target.sessionId);
        assertEquals(current.name, target.name); assertEquals(2, target.nextSet); assertEquals(3, target.totalSets);
        assertEquals(current.name + " 第 2 组", target.label());
    }

    @Test public void finishedExerciseAdvancesInTrainingKindOrderWithoutMutatingSession() {
        Models.SessionExercise current = exercise(1, "动作甲", "strength", 2, 2);
        Models.SessionExercise cardio = exercise(2, "有氧", "cardio", 1, 0);
        Models.SessionExercise core = exercise(3, "核心", "core", 2, 0);
        Models.Session session = session(current, cardio, core);
        RestTarget target = RestTarget.afterRecording(session, current);
        assertEquals(core.id, target.exerciseId); assertEquals(1, target.nextSet);
        assertSame(cardio, session.exercises.get(1));
    }

    @Test public void duplicateNamesUseExerciseIdentityAndReturnedSessionCounts() {
        Models.SessionExercise done = exercise(1, "相同名字", "strength", 2, 2);
        Models.SessionExercise pending = exercise(2, "相同名字", "strength", 3, 1);
        Models.SessionExercise stale = exercise(2, "旧名字", "strength", 3, 0);
        RestTarget target = RestTarget.afterRecording(session(done, pending), stale);
        assertEquals(2, target.exerciseId); assertEquals(2, target.nextSet); assertEquals("相同名字", target.name);
    }

    @Test public void timedActionsHaveOneRecordAndNoArtificialSetLabel() {
        Models.SessionExercise current = exercise(1, "动作甲", "strength", 2, 2);
        Models.SessionExercise timed = exercise(2, "有氧", "cardio", 10, 0);
        RestTarget target = RestTarget.afterRecording(session(current, timed), current);
        assertEquals(1, target.totalSets); assertEquals("有氧", target.label());
        timed.sets.add(new Models.SetLog());
        assertNull(RestTarget.afterRecording(session(current, timed), current));
    }

    @Test public void finishedSessionOrNoPendingActionHasNoGuideTarget() {
        Models.SessionExercise done = exercise(1, "动作甲", "strength", 2, 2);
        assertNull(RestTarget.afterRecording(session(done), done));
        Models.Session completed = session(exercise(2, "动作乙", "strength", 2, 0)); completed.status = "completed";
        assertNull(RestTarget.afterRecording(completed, completed.exercises.get(0)));
        assertNull(RestTarget.afterRecording(null, done));
    }

    @Test public void removedCurrentFallsBackToAnUnfinishedActionAndInvalidMetadataIsRejected() {
        Models.SessionExercise removed = exercise(7, "移除动作", "strength", 2, 0);
        Models.SessionExercise pending = exercise(2, "动作乙", "strength", 2, 0);
        assertEquals(2, RestTarget.afterRecording(session(pending), removed).exerciseId);
        assertFalse(new Gson().fromJson("{\"name\":\"未识别动作\"}", RestTarget.class).isValid());
        pending.name = " "; assertNull(RestTarget.afterRecording(session(pending), pending));
    }

    @Test public void snapshotSurvivesProcessSerializationWithoutDependingOnMutableSession() {
        Models.SessionExercise current = exercise(1, "动作甲", "core", 3, 1);
        current.targetReps = "45秒";
        RestTarget original = RestTarget.afterRecording(session(current), current);
        Gson gson = new Gson(); RestTarget restored = gson.fromJson(gson.toJson(original), RestTarget.class);
        current.name = "之后修改"; current.targetReps = "60秒"; current.sets.add(new Models.SetLog());
        assertTrue(restored.isValid()); assertEquals("动作甲", restored.name); assertEquals(2, restored.nextSet);
        assertEquals("45秒", restored.asExercise().targetReps); assertEquals(original.label(), restored.label());
    }

    @Test public void coreSecondsRetainsGroupsAndCanReturnToEarlierSkippedAction() {
        Models.SessionExercise earlier = exercise(1, "跳过动作", "strength", 3, 0);
        Models.SessionExercise core = exercise(2, "核心", "core", 3, 1); core.targetReps = "40秒";
        assertEquals(2, RestTarget.afterRecording(session(earlier, core), core).exerciseId);
        core.sets.add(new Models.SetLog()); core.sets.add(new Models.SetLog());
        assertEquals(1, RestTarget.afterRecording(session(earlier, core), core).exerciseId);
    }
    @Test public void missingCorruptOrStaleMetadataLeavesTheLegacyCountdownAlone() {
        assertNull(RestTarget.restore("", "旧计时标签"));
        assertNull(RestTarget.restore("{broken", "旧计时标签"));
        assertNull(RestTarget.restore("null", "旧计时标签"));
        assertNull(RestTarget.restore("{\"exerciseId\":1,\"name\":\"动作\"}", "旧计时标签"));
        Models.SessionExercise current = exercise(1, "动作甲", "strength", 3, 1);
        RestTarget target = RestTarget.afterRecording(session(current), current);
        assertNull(RestTarget.restore(new Gson().toJson(target), "其他动作 第 2 组"));
    }

    @Test public void restoredMetadataMatchesTheSavedLabelAndRetainsTargets() {
        Models.SessionExercise current = exercise(1, "动作甲", "strength", 3, 1);
        RestTarget target = RestTarget.afterRecording(session(current), current);
        RestTarget restored = RestTarget.restore(new Gson().toJson(target), target.label());
        assertNotNull(restored); assertEquals(target.exerciseId, restored.exerciseId);
        assertEquals(target.targetWeight, restored.targetWeight, 0.0);
        assertEquals(target.targetReps, restored.targetReps);
    }

}
