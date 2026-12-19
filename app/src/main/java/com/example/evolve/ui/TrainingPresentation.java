package com.example.evolve.ui;

import com.example.evolve.data.Kinds;
import com.example.evolve.data.Models;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

/** Presentation only: never changes training records or timer state. */
public final class TrainingPresentation {
    private TrainingPresentation() {}

    public static List<Models.SessionExercise> ordered(List<Models.SessionExercise> source) {
        List<Models.SessionExercise> result = new ArrayList<>();
        if (source != null) for (Models.SessionExercise ex : source) if (ex != null) result.add(ex);
        result.sort(Comparator.comparingInt(ex -> Kinds.index(ex.kind)));
        return result;
    }

    public static int targetSets(Models.SessionExercise ex) {
        return Kinds.isTimed(ex) ? 1 : Math.max(1, ex.targetSets);
    }

    public static boolean complete(Models.SessionExercise ex) {
        return ex.sets.size() >= targetSets(ex);
    }

    /** 计时动作（包括拉伸）记录一次即完成。进度、结束提示和确认框使用同一个口径。 */
    static Progress progress(Models.Session session) {
        int done = 0;
        for (Models.SessionExercise ex : session.exercises) if (complete(ex)) done++;
        return new Progress(done, session.exercises.size(), session.isActive());
    }

    static final class Progress {
        final int done;
        final int total;
        final boolean promptFinish;

        private Progress(int done, int total, boolean active) {
            this.done = done;
            this.total = total;
            promptFinish = active && total > 0 && done == total;
        }

        int remaining() { return total - done; }
        int percent() { return total == 0 ? 0 : done * 100 / total; }
    }

    public static Models.SessionExercise focus(List<Models.SessionExercise> source, long preferredId) {
        List<Models.SessionExercise> exercises = ordered(source);
        for (Models.SessionExercise ex : exercises) if (ex.id == preferredId) return ex;
        for (Models.SessionExercise ex : exercises) if (!complete(ex)) return ex;
        return exercises.isEmpty() ? null : exercises.get(exercises.size() - 1);
    }

    public static Models.SessionExercise afterRecording(List<Models.SessionExercise> source, long currentId) {
        Models.SessionExercise current = focus(source, currentId);
        if (current != null && current.id == currentId && !complete(current)) return current;
        for (Models.SessionExercise ex : ordered(source)) if (!complete(ex)) return ex;
        return current;
    }

    public static Models.SessionExercise next(List<Models.SessionExercise> source, long currentId) {
        List<Models.SessionExercise> exercises = ordered(source);
        boolean passed = false;
        for (Models.SessionExercise ex : exercises) {
            if (passed && !complete(ex)) return ex;
            if (ex.id == currentId) passed = true;
        }
        for (Models.SessionExercise ex : exercises) if (ex.id != currentId && !complete(ex)) return ex;
        return null;
    }

    public static String weightValue(Models.SessionExercise ex) {
        return hasWeight(ex.targetWeight) ? number(ex.targetWeight) : "自重";
    }

    public static String weightUnit(Models.SessionExercise ex) {
        return hasWeight(ex.targetWeight) ? "kg" : "";
    }

    public static String repsValue(Models.SessionExercise ex) {
        String value = ex.targetReps == null ? "" : ex.targetReps.trim();
        return value.isEmpty() ? "—" : value.replaceFirst("\\s*(分钟|分|秒|次|[sS])\\s*$", "").trim();
    }

    public static String repsUnit(Models.SessionExercise ex) {
        if (ex.targetReps == null || !ex.targetReps.matches(".*\\d.*")) return "";
        return Kinds.isTimed(ex) ? "分钟" : Kinds.isSeconds(ex) ? "秒" : "次";
    }

    public static String targetSummary(Models.SessionExercise ex) {
        String target = (repsValue(ex) + " " + repsUnit(ex)).trim();
        return hasWeight(ex.targetWeight) ? number(ex.targetWeight) + " kg × " + target : target;
    }

    public static String recordSummary(Models.SessionExercise ex, Models.SetLog set) {
        String unit = Kinds.isTimed(ex) ? "分钟" : Kinds.isSeconds(ex) ? "秒" : "次";
        return (!Kinds.isTimed(ex) && hasWeight(set.weight) ? number(set.weight) + " kg × " : "")
                + set.reps + " " + unit;
    }

    private static boolean hasWeight(double weight) {
        return Double.isFinite(weight) && weight > 0;
    }

    private static String number(double value) {
        return BigDecimal.valueOf(value).stripTrailingZeros().toPlainString();
    }
}
