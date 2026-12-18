package com.example.evolve.data;

/** 训练的统计量。 */
public final class Stats {
    private Stats() {}

    public static double volume(Models.Session s) {
        double total = 0;
        for (Models.SessionExercise ex : s.exercises) {
            if ("stretch".equals(ex.kind)) continue;
            for (Models.SetLog set : ex.sets) total += set.weight * set.reps;
        }
        return total;
    }

    public static int doneSets(Models.Session s) {
        int n = 0;
        for (Models.SessionExercise ex : s.exercises) if (!"stretch".equals(ex.kind)) n += ex.sets.size();
        return n;
    }

    public static int targetSets(Models.Session s) {
        int n = 0;
        for (Models.SessionExercise ex : s.exercises)
            if (!"stretch".equals(ex.kind)) n += Math.max(ex.targetSets, ex.sets.size());
        return n;
    }
}
