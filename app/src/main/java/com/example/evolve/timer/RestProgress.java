package com.example.evolve.timer;

import java.util.Locale;

/** Display math only. WorkoutTimer continues to own the authoritative deadline. */
public final class RestProgress {
    private RestProgress() {}

    public static long duration(long stored, long endAt, long savedAt, long now) {
        long remaining = Math.max(0, endAt - now);
        long legacy = savedAt >= 0 && savedAt <= endAt ? endAt - savedAt : remaining;
        return Math.max(1, Math.max(remaining, stored > 0 ? stored : legacy));
    }

    public static long extendedDuration(long duration, long remaining, long addedMs) {
        return Math.max(0, Math.max(duration, remaining)) + Math.max(0, addedMs);
    }

    public static float fraction(long remaining, long duration) {
        if (duration <= 0) return 0;
        return Math.max(0f, Math.min(1f, (float) remaining / duration));
    }

    public static String time(long remainingMs) {
        long seconds = (Math.max(0, remainingMs) + 999) / 1000;
        return seconds >= 3600
                ? String.format(Locale.US, "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60)
                : String.format(Locale.US, "%02d:%02d", seconds / 60, seconds % 60);
    }
}
