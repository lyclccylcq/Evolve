package com.example.evolve.data;

import android.content.Context;
import android.content.SharedPreferences;

import androidx.appcompat.app.AppCompatDelegate;

import com.example.evolve.BuildConfig;

public final class Prefs {
    private static final String NAME = "evolve";
    private static final String KEY_URL = "server_url";
    private static final String KEY_TOKEN = "token";
    private static final String KEY_NIGHT_MODE = "night_mode";

    private Prefs() {}

    private static SharedPreferences prefs(Context context) {
        return context.getApplicationContext().getSharedPreferences(NAME, Context.MODE_PRIVATE);
    }

    /** 用户在设置里填过就用填的，否则用打包时内置的服务器 */
    public static String serverUrl(Context context) {
        String saved = prefs(context).getString(KEY_URL, "");
        return saved.trim().isEmpty() ? BuildConfig.DEFAULT_SERVER_URL : saved;
    }

    public static String token(Context context) {
        String saved = prefs(context).getString(KEY_TOKEN, "");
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

    public static void save(Context context, String url, String token) {
        prefs(context).edit().putString(KEY_URL, url.trim()).putString(KEY_TOKEN, token.trim()).apply();
    }
}
