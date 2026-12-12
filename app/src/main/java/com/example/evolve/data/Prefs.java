package com.example.evolve.data;

import android.content.Context;
import android.content.SharedPreferences;

import androidx.annotation.Nullable;
import androidx.appcompat.app.AppCompatDelegate;

import com.example.evolve.BuildConfig;

public final class Prefs {
    private static final String NAME = "evolve";
    /** 口令单独存一个文件，不参与云备份和换机迁移（见 backup_rules / data_extraction_rules） */
    private static final String AUTH_NAME = "evolve_auth";
    private static final String KEY_URL = "server_url";
    private static final String KEY_TOKEN = "token";
    private static final String KEY_SIGNED_OUT = "signed_out";
    private static final String KEY_QUICK_START = "quick_start_pending";
    private static final String KEY_NIGHT_MODE = "night_mode";
    private static final String KEY_FLOATING_TIMER = "floating_timer";
    private static final String KEY_FLOATING_ASKED = "floating_timer_asked";
    private static final String KEY_FLOATING_X = "floating_x";
    private static final String KEY_FLOATING_Y = "floating_y";
    private static final String KEY_STALL_AT = "timer_stall_at";
    private static final String KEY_STALL_COUNT = "timer_stall_count";
    private static final String KEY_STALL_MAX = "timer_stall_max_ms";
    /** 隔了这么久再被暂停，算新的一次训练，重新计数 */
    private static final long STALL_GROUP_MS = 12 * 3600_000L;

    private Prefs() {}

    private static SharedPreferences prefs(Context context) {
        return context.getApplicationContext().getSharedPreferences(NAME, Context.MODE_PRIVATE);
    }

    /** 用户在设置里填过就用填的，否则用打包时内置的服务器 */
    public static String serverUrl(Context context) {
        String saved = auth(context).contains(KEY_URL) ? auth(context).getString(KEY_URL, "")
                : prefs(context).getString(KEY_URL, "");
        return saved.trim().isEmpty() ? BuildConfig.DEFAULT_SERVER_URL : saved;
    }

    private static SharedPreferences auth(Context context) {
        return context.getApplicationContext().getSharedPreferences(AUTH_NAME, Context.MODE_PRIVATE);
    }

    /** Stable across names, screens and restarts; auth preferences are excluded from backups. */
    public static String admissionIdentity(Context context) {
        return com.example.evolve.ui.AdmissionIdentity.getOrCreate(
                () -> auth(context).getString("admission_identity", null),
                value -> auth(context).edit().putString("admission_identity", value).commit());
    }

    public static String token(Context context) {
        if (isSignedOut(context)) return "";
        String saved = auth(context).getString(KEY_TOKEN, "");
        if (saved.trim().isEmpty()) {
            // 旧版本把口令和其他设置存在一起（会被备份），搬过来
            String old = prefs(context).getString(KEY_TOKEN, "");
            if (!old.trim().isEmpty()) {
                auth(context).edit().putString(KEY_TOKEN, old).apply();
                prefs(context).edit().remove(KEY_TOKEN).apply();
                saved = old;
            }
        }
        return saved.trim().isEmpty() ? BuildConfig.DEFAULT_TOKEN : saved;
    }

    public static boolean isSignedOut(Context context) {
        return auth(context).getBoolean(KEY_SIGNED_OUT, false);
    }

    public static boolean quickStartPending(Context context) {
        return auth(context).getBoolean(KEY_QUICK_START, false);
    }

    public static boolean finishQuickStart(Context context) {
        return auth(context).edit().putBoolean(KEY_QUICK_START, false).commit();
    }

    public static boolean signOut(Context context) {
        boolean saved = auth(context).edit().remove(KEY_TOKEN).putBoolean(KEY_SIGNED_OUT, true)
                .putBoolean(KEY_QUICK_START, false).commit();
        if (saved) prefs(context).edit().remove(KEY_TOKEN).apply();
        return saved;
    }

    /** 某个动作上次用的重量加减步长，没设置过返回 0 */
    public static float weightStep(Context context, String exercise) {
        return prefs(context).getFloat("step:" + exercise, 0f);
    }

    public static void setWeightStep(Context context, String exercise, float step) {
        prefs(context).edit().putFloat("step:" + exercise, step).apply();
    }

    /** AppCompatDelegate.MODE_NIGHT_*，默认跟随系统 */
    public static int nightMode(Context context) {
        return prefs(context).getInt(KEY_NIGHT_MODE, AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM);
    }

    public static void setNightMode(Context context, int mode) {
        prefs(context).edit().putInt(KEY_NIGHT_MODE, mode).apply();
        AppCompatDelegate.setDefaultNightMode(mode);
    }

    /** 计时时在其他 App 上层显示悬浮窗倒计时（还要系统授权才会真正显示），默认开 */
    public static boolean floatingTimer(Context context) {
        return prefs(context).getBoolean(KEY_FLOATING_TIMER, true);
    }

    public static void setFloatingTimer(Context context, boolean on) {
        prefs(context).edit().putBoolean(KEY_FLOATING_TIMER, on).apply();
    }

    /** 第一次组间休息时是否已经问过要不要开悬浮窗 */
    public static boolean floatingTimerAsked(Context context) {
        return prefs(context).getBoolean(KEY_FLOATING_ASKED, false);
    }

    public static void setFloatingTimerAsked(Context context) {
        prefs(context).edit().putBoolean(KEY_FLOATING_ASKED, true).apply();
    }

    /** 悬浮窗拖到的位置 {x, y}：x 是相对屏幕中线的偏移，y 从状态栏下方算起；没拖过是顶部居中 */
    public static int[] floatingPosition(Context context, int defaultY) {
        SharedPreferences p = prefs(context);
        return new int[]{p.getInt(KEY_FLOATING_X, 0), p.getInt(KEY_FLOATING_Y, defaultY)};
    }

    public static void setFloatingPosition(Context context, int x, int y) {
        prefs(context).edit().putInt(KEY_FLOATING_X, x).putInt(KEY_FLOATING_Y, y).apply();
    }

    /** 计时期间手机醒着、Evolve 却有 ms 毫秒没能运行（被系统冻结），这段时间悬浮窗停住不动。设置页用它说明原因 */
    public static void recordTimerStall(Context context, long ms) {
        SharedPreferences p = prefs(context);
        long now = System.currentTimeMillis();
        boolean fresh = now - p.getLong(KEY_STALL_AT, 0) > STALL_GROUP_MS;
        p.edit().putLong(KEY_STALL_AT, now)
                .putInt(KEY_STALL_COUNT, (fresh ? 0 : p.getInt(KEY_STALL_COUNT, 0)) + 1)
                .putLong(KEY_STALL_MAX, Math.max(fresh ? 0 : p.getLong(KEY_STALL_MAX, 0), ms))
                .apply();
    }

    /** 最近一次训练里被暂停的情况 {最后一次的时间, 次数, 最长毫秒}；没有记录是 null */
    @Nullable
    public static long[] timerStalls(Context context) {
        SharedPreferences p = prefs(context);
        long at = p.getLong(KEY_STALL_AT, 0);
        if (at == 0) return null;
        return new long[]{at, p.getInt(KEY_STALL_COUNT, 0), p.getLong(KEY_STALL_MAX, 0)};
    }

    /** 地址和内置的一样时不保存，这样以后安装包换了内置服务器也会跟着换 */
    public static boolean save(Context context, String url, String token) {
        return saveAccount(context, url, token, false);
    }

    /** 地址与口令必须一起落盘，避免进程中断后把新地址和旧口令拼成一个会话。 */
    public static boolean saveAccount(Context context, String url, String token, boolean quickStart) {
        String u = url.trim();
        if (u.equals(BuildConfig.DEFAULT_SERVER_URL)) u = "";
        boolean saved = auth(context).edit().putString(KEY_URL, u).putString(KEY_TOKEN, token.trim())
                .putBoolean(KEY_SIGNED_OUT, false).putBoolean(KEY_QUICK_START, quickStart).commit();
        // 旧版和换机备份仍可读取非敏感的服务器地址；本版的活动会话以 auth 中的原子记录为准。
        if (saved) prefs(context).edit().putString(KEY_URL, u).remove(KEY_TOKEN).apply();
        return saved;
    }
}
