package com.example.evolve.data;

import android.content.Context;
import android.content.SharedPreferences;

public final class Prefs {
    private static final String NAME = "evolve";
    private static final String KEY_URL = "server_url";
    private static final String KEY_TOKEN = "token";

    private Prefs() {}

    private static SharedPreferences prefs(Context context) {
        return context.getApplicationContext().getSharedPreferences(NAME, Context.MODE_PRIVATE);
    }

    public static String serverUrl(Context context) {
        return prefs(context).getString(KEY_URL, "");
    }

    public static String token(Context context) {
        return prefs(context).getString(KEY_TOKEN, "");
    }

    public static void save(Context context, String url, String token) {
        prefs(context).edit().putString(KEY_URL, url.trim()).putString(KEY_TOKEN, token.trim()).apply();
    }
}
