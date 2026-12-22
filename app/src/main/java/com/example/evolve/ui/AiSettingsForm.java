package com.example.evolve.ui;

import com.example.evolve.data.Models;
import java.net.URI;
import java.util.Locale;

/** Presentation validation; the server authoritatively validates DNS and credentials. */
public final class AiSettingsForm {
    private AiSettingsForm() {}

    static Models.AiConfigRequest deepSeekExample() {
        return request("https://api.deepseek.com", "deepseek-flash", "", true, false);
    }

    public static String endpoint(String value) {
        try {
            URI uri = new URI(value.trim());
            String host = uri.getHost();
            if (!"https".equalsIgnoreCase(uri.getScheme()) || host == null || uri.getUserInfo() != null
                    || uri.getRawQuery() != null || uri.getFragment() != null || value.contains("\\")) return null;
            String path = uri.getRawPath() == null ? "" : uri.getRawPath();
            while (path.endsWith("/")) path = path.substring(0, path.length() - 1);
            if (path.contains("%") || path.contains("//") || path.matches(".*(?:^|/)\\.\\.?(?:/|$).*")) return null;
            if (path.endsWith("/responses") || path.endsWith("/chat/completions") || path.endsWith("/models")) return null;
            int port = uri.getPort();
            if (port == 0 || port > 65535 || port < -1) return null;
            return "https://" + host.toLowerCase(Locale.ROOT) + (port == -1 || port == 443 ? "" : ":" + port) + path + "/";
        } catch (Exception ignored) { return null; }
    }

    public static String error(String url, String model, String key, boolean saved, String savedUrl) {
        String normalized = endpoint(url);
        if (normalized == null) return "请填写 HTTPS API 根地址，不含账号、参数或 /responses、/chat/completions";
        if (model.trim().isEmpty() || model.trim().length() > 150) return "请填写服务商提供的模型名";
        if (key.trim().isEmpty() && (!saved || !normalized.equals(endpoint(savedUrl == null ? "" : savedUrl)))) {
            return saved ? "更换 API 地址时，请重新填写该服务的 Key" : "请填写自己的 API Key";
        }
        if (key.length() > 2048 || key.trim().matches(".*\\s+.*")) return "API Key 格式不正确";
        return null;
    }

    public static Models.AiConfigRequest request(String url, String model, String key, boolean chat, boolean vision) {
        return new Models.AiConfigRequest(endpoint(url), model.trim(), chat ? "chat_completions" : "responses",
                key.trim().isEmpty() ? null : key.trim(), vision);
    }
}
