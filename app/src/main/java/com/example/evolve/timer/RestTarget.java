package com.example.evolve.timer;

import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import com.google.gson.Gson;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

/** Immutable presentation snapshot; never changes a training record or the rest deadline. */
public final class RestTarget {
    public final long sessionId;
    public final long exerciseId;
    public final String name;
    public final String kind;
    public final String targetReps;
    public final double targetWeight;
    public final int nextSet;
    public final int totalSets;

    private RestTarget(long sessionId, Models.SessionExercise ex) {
        this.sessionId = sessionId;
        exerciseId = ex.id;
        name = ex.name;
        kind = ex.kind;
        targetReps = ex.targetReps;
        targetWeight = ex.targetWeight;
        nextSet = done(ex) + 1;
        totalSets = target(ex);
    }

    public static RestTarget afterRecording(Models.Session session, Models.SessionExercise recorded) {
        if (session == null || !session.isActive() || session.exercises == null) return null;
        List<Models.SessionExercise> ordered = new ArrayList<>();
        Models.SessionExercise current = null;
        for (Models.SessionExercise ex : session.exercises) {
            if (ex == null) continue;
            ordered.add(ex);
            if (recorded != null && ex.id == recorded.id) current = ex;
        }
        if (current != null && done(current) < target(current)) return snapshot(session.id, current);
        ordered.sort(Comparator.comparingInt(ex -> Kinds.index(ex.kind)));
        for (Models.SessionExercise ex : ordered) {
            if (done(ex) < target(ex)) return snapshot(session.id, ex);
        }
        return null;
    }

    private static RestTarget snapshot(long sessionId, Models.SessionExercise ex) {
        RestTarget result = new RestTarget(sessionId, ex);
        return result.isValid() ? result : null;
    }

    /** Missing/corrupt optional metadata cannot invalidate an otherwise restorable countdown. */
    public static RestTarget restore(String encoded, String expectedLabel) {
        try {
            RestTarget target = new Gson().fromJson(encoded, RestTarget.class);
            return target != null && target.isValid() && target.label().equals(expectedLabel) ? target : null;
        } catch (RuntimeException ignored) { return null; }
    }

    private static int target(Models.SessionExercise ex) {
        return Kinds.isTimed(ex) ? 1 : Math.max(1, ex.targetSets);
    }

    private static int done(Models.SessionExercise ex) {
        return ex.sets == null ? 0 : ex.sets.size();
    }

    /** Also validates optional snapshots restored from older or incomplete preferences. */
    public boolean isValid() {
        return exerciseId > 0 && name != null && !name.trim().isEmpty()
                && nextSet > 0 && totalSets >= nextSet;
    }

    public String label() {
        return Kinds.isTimed(asExercise()) ? name : name + " 第 " + nextSet + " 组";
    }

    public Models.SessionExercise asExercise() {
        Models.SessionExercise ex = new Models.SessionExercise();
        ex.id = exerciseId;
        ex.name = name;
        ex.kind = kind;
        ex.targetSets = totalSets;
        ex.targetReps = targetReps;
        ex.targetWeight = targetWeight;
        return ex;
    }
}
