package com.example.evolve.data;

import android.content.Context;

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
    /** Android 模拟器访问宿主机 localhost 的地址 */
    public static final String DEFAULT_URL = "http://10.0.2.2:8000";

    private static final Gson GSON = new GsonBuilder()
            .setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES)
            .create();

    private static Api cached;
    private static String cachedKey;

    private ApiClient() {}

    /** 还没在设置里填服务器地址时，页面不发请求，避免首次打开就弹连接失败 */
    public static boolean isConfigured(Context context) {
        return !Prefs.serverUrl(context).trim().isEmpty();
    }

    public static synchronized Api get(Context context) {
        String baseUrl = baseUrl(Prefs.serverUrl(context));
        if (baseUrl == null) baseUrl = baseUrl(DEFAULT_URL);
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
        if (url.isEmpty()) url = DEFAULT_URL;
        if (!url.startsWith("http://") && !url.startsWith("https://")) url = "http://" + url;
        while (url.endsWith("/")) url = url.substring(0, url.length() - 1);
        url = url + "/api/";
        return HttpUrl.parse(url) == null ? null : url;
    }

    public static Api build(String baseUrl, String token) {
        OkHttpClient http = new OkHttpClient.Builder()
                .connectTimeout(10, TimeUnit.SECONDS)
                // AI 规划和聊天可能要几十秒
                .readTimeout(120, TimeUnit.SECONDS)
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
