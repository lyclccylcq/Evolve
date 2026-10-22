package com.example.evolve.data;

import android.content.Context;

import com.example.evolve.BuildConfig;
import com.google.gson.FieldNamingPolicy;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;

import java.util.concurrent.TimeUnit;

import okhttp3.HttpUrl;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;

public final class ApiClient {
    /** 没有可用地址时的占位，请求会直接失败（isConfigured 为 false 时页面本来也不发请求） */
    private static final String UNSET_URL = "https://unset.invalid/api/";

    private static final Gson GSON = new GsonBuilder()
            .setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES)
            .create();

    private static Api cached;
    private static String cachedKey;

    private ApiClient() {}

    /** 有可用的服务器地址；检查和下载更新不需要口令 */
    public static boolean hasServer(Context context) {
        return baseUrl(Prefs.serverUrl(context)) != null;
    }

    /** 还没填好服务器地址和口令时，页面不发请求，避免首次打开就弹连接失败。
     *  调试包允许不填口令（本地后端可以不设口令） */
    public static boolean isConfigured(Context context) {
        return hasServer(context)
                && (BuildConfig.DEBUG || !Prefs.token(context).trim().isEmpty());
    }

    public static synchronized Api get(Context context) {
        String baseUrl = baseUrl(Prefs.serverUrl(context));
        if (baseUrl == null) baseUrl = UNSET_URL;
        String token = Prefs.token(context);
        String key = baseUrl + "|" + token;
        if (cached == null || !key.equals(cachedKey)) {
            cached = build(baseUrl, token);
            cachedKey = key;
        }
        return cached;
    }

    /** 把用户输入的地址规范成 ".../api/"，无效时返回 null。 */
    public static String baseUrl(String input) {
        String url = input == null ? "" : input.trim();
        if (url.isEmpty()) return null;
        if (!url.startsWith("http://") && !url.startsWith("https://")) url = "http://" + url;
        while (url.endsWith("/")) url = url.substring(0, url.length() - 1);
        url = url + "/api/";
        return HttpUrl.parse(url) == null ? null : url;
    }

    public static Api build(String baseUrl, String token) {
        OkHttpClient http = new OkHttpClient.Builder()
                .connectTimeout(10, TimeUnit.SECONDS)
                // AI 规划和聊天可能要几十秒；改训练要连续调用好几次工具，超时太短的话
                // 服务器其实改完了、App 却显示失败，用户重发又改一遍
                .readTimeout(180, TimeUnit.SECONDS)
                .addInterceptor(chain -> {
                    Request.Builder req = chain.request().newBuilder();
                    if (!token.isEmpty()) req.header("Authorization", "Bearer " + token);
                    return chain.proceed(req.build());
                })
                .build();
        return new Retrofit.Builder()
                .baseUrl(baseUrl)
                .client(http)
                .addConverterFactory(GsonConverterFactory.create(GSON))
                .build()
                .create(Api.class);
    }
}
