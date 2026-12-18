package com.example.evolve.data;

/** 动作类型：一次训练按「热身 → 力量 → 核心 → 有氧 → 拉伸」的顺序进行。 */
public final class Kinds {
    public static final String[] ORDER = {"warmup", "strength", "core", "cardio", "stretch"};
    public static final String[] LABELS = {"热身", "力量训练", "核心", "有氧", "练后拉伸"};

    private Kinds() {}

    public static int index(String kind) {
        for (int i = 0; i < ORDER.length; i++) {
            if (ORDER[i].equals(kind)) return i;
        }
        return 1; // 未知类型按力量处理
    }

    /** 计时动作每条记录的 reps 是分钟 */
    public static boolean isTimed(Models.SessionExercise ex) {
        return "warmup".equals(ex.kind) || "cardio".equals(ex.kind) || "stretch".equals(ex.kind);
    }

    /** 平板支撑这类按秒计的动作 */
    public static boolean isSeconds(Models.SessionExercise ex) {
        String reps = ex.targetReps == null ? "" : ex.targetReps;
        return !isTimed(ex) && (reps.contains("秒") || reps.matches(".*\\d+\\s*s$"));
    }
}
