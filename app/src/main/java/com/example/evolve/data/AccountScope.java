package com.example.evolve.data;

import android.content.Context;

import java.nio.charset.StandardCharsets;

import okio.ByteString;

/** 账号标识只用于检查页面和草稿归属。原始 accountKey 仅留在内存。 */
public final class AccountScope {
    private AccountScope() {}

    private static ByteString digest(String key) {
        return ByteString.of(key.getBytes(StandardCharsets.UTF_8)).sha256();
    }

    public static String forIntent(Context context) {
        return intentValue(ApiClient.accountKey(context));
    }

    // 保持已发布版本的两种格式，进程重建时仍可恢复同一账号的页面和草稿。
    static String intentValue(String key) {
        return digest(key).base64();
    }

    public static String forPhotoDraft(String key) {
        return digest(key).hex();
    }
}
