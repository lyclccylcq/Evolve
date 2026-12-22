package com.example.evolve.data;

import android.content.Context;

import com.example.evolve.BuildConfig;
import com.google.gson.FieldNamingPolicy;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;

import java.util.TimeZone;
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
    private static OkHttpClient cachedHttp;

    private ApiClient() {}

    /** 有可用的服务器地址；检查和下载更新不需要口令 */
    public static boolean hasServer(Context context) {
        return baseUrl(Prefs.serverUrl(context)) != null;
    }

    /** 还没填好服务器地址和口令时，页面不发请求，避免首次打开就弹连接失败。
     *  调试包允许不填口令（本地后端可以不设口令） */
    public static boolean isConfigured(Context context) {
        return hasServer(context)
                && !Prefs.isSignedOut(context)
                && (BuildConfig.DEBUG || !Prefs.token(context).trim().isEmpty());
    }

    public static synchronized Api get(Context context) {
        String baseUrl = baseUrl(Prefs.serverUrl(context));
        if (baseUrl == null) baseUrl = UNSET_URL;
        String token = Prefs.token(context);
        String key = baseUrl + "|" + token;
        if (cached == null || !key.equals(cachedKey)) {
            clearSession();
            cachedHttp = httpClient(token);
            cached = build(baseUrl, cachedHttp);
            cachedKey = key;
        }
        return cached;
    }

    /** 只用于内存中的身份比较，不能写日志、Bundle 或证据。 */
    public static String accountKey(Context context) {
        return baseUrl(Prefs.serverUrl(context)) + "\n" + Prefs.token(context);
    }

    public static synchronized void clearSession() {
        if (cachedHttp != null) cachedHttp.dispatcher().cancelAll();
        cached = null;
        cachedKey = null;
        cachedHttp = null;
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

    /** 公开安装包使用独立读取超时，既不附带账号口令，也不改变教练等接口。 */
    public static Api updates(Context context) {
        String base = baseUrl(Prefs.serverUrl(context));
        OkHttpClient client = new OkHttpClient.Builder()
                .connectTimeout(10, TimeUnit.SECONDS)
                .readTimeout(12, TimeUnit.SECONDS)
                .retryOnConnectionFailure(false)
                .followSslRedirects(false)
                .build();
        return build(base == null ? UNSET_URL : base, client);
    }

    public static Api build(String baseUrl, String token) {
        return build(baseUrl, httpClient(token));
    }

    private static OkHttpClient httpClient(String token) {
        return new OkHttpClient.Builder()
                .connectTimeout(10, TimeUnit.SECONDS)
                // AI 规划和聊天可能要几十秒；改训练要连续调用好几次工具，超时太短的话
                // 服务器其实改完了、App 却显示失败，用户重发又改一遍
                .readTimeout(180, TimeUnit.SECONDS)
                .addInterceptor(chain -> {
                    Request.Builder req = chain.request().newBuilder();
                    if (!token.isEmpty()) req.header("Authorization", "Bearer " + token);
                    // 服务器按设备时区算「今天」；每次请求现取，换了时区马上生效
                    String zone = timezoneId();
                    if (zone != null) req.header("X-Timezone", zone);
                    return chain.proceed(req.build());
                })
                .addInterceptor(new ChatStream())
                .build();
    }

    private static Api build(String baseUrl, OkHttpClient http) {
        return new Retrofit.Builder()
                .baseUrl(baseUrl)
                .client(http)
                .addConverterFactory(GsonConverterFactory.create(GSON))
                .build()
                .create(Api.class);
    }

    /** 设备当前的 IANA 时区，例如 Australia/Sydney；手动设置的「GMT+10:00」这类不是 IANA 名称，
     *  返回 null 不发，服务器用上次保存的时区 */
    public static String timezoneId() {
        return ianaOrNull(TimeZone.getDefault().getID());
    }

    static String ianaOrNull(String id) {
        if (id == null) return null;
        id = id.trim();
        if (id.equals("UTC") || id.matches("[A-Za-z][A-Za-z0-9_+\\-]*(/[A-Za-z0-9_+\\-]+)+")) return id;
        return null;
    }
}
