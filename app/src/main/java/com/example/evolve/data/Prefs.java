package com.example.evolve.data;

import android.content.Context;
import android.content.SharedPreferences;

import androidx.appcompat.app.AppCompatDelegate;

import com.example.evolve.BuildConfig;

public final class Prefs {
    private static final String NAME = "evolve";
    /** 口令单独存一个文件，不参与云备份和换机迁移（见 backup_rules / data_extraction_rules） */
    private static final String AUTH_NAME = "evolve_auth";
    private static final String KEY_URL = "server_url";
    private static final String KEY_TOKEN = "token";
    private static final String KEY_NIGHT_MODE = "night_mode";
    private static final String KEY_FLOATING_TIMER = "floating_timer";
    private static final String KEY_FLOATING_ASKED = "floating_timer_asked";
    private static final String KEY_FLOATING_X = "floating_x";
    private static final String KEY_FLOATING_Y = "floating_y";

    private Prefs() {}

    private static SharedPreferences prefs(Context context) {
        return context.getApplicationContext().getSharedPreferences(NAME, Context.MODE_PRIVATE);
    }

    /** 用户在设置里填过就用填的，否则用打包时内置的服务器 */
    public static String serverUrl(Context context) {
        String saved = prefs(context).getString(KEY_URL, "");
        return saved.trim().isEmpty() ? BuildConfig.DEFAULT_SERVER_URL : saved;
    }

    private static SharedPreferences auth(Context context) {
        return context.getApplicationContext().getSharedPreferences(AUTH_NAME, Context.MODE_PRIVATE);
    }

    public static String token(Context context) {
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

    /** 地址和内置的一样时不保存，这样以后安装包换了内置服务器也会跟着换 */
    public static void save(Context context, String url, String token) {
        String u = url.trim();
        if (u.equals(BuildConfig.DEFAULT_SERVER_URL)) u = "";
        prefs(context).edit().putString(KEY_URL, u).remove(KEY_TOKEN).apply();
        auth(context).edit().putString(KEY_TOKEN, token.trim()).apply();
    }
}
