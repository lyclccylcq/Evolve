package com.example.evolve.data;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.IOException;

import okhttp3.Interceptor;
import okhttp3.MediaType;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;
import okio.BufferedSource;

/** 在原教练请求的网络线程消费进度，最终的 JSON 和错误仍走原 Retrofit 回调。 */
public final class ChatStream implements Interceptor {
    public interface Listener {
        void onProgress(String stage, int attempt, int limit);
    }

    private static final MediaType JSON = MediaType.get("application/json; charset=utf-8");
    private static final String EVENTS = "text/event-stream";
    private static final long MAX_LINE_BYTES = 8L * 1024 * 1024;

    @Override public Response intercept(Chain chain) throws IOException {
        Request request = chain.request();
        Listener listener = request.tag(Listener.class);
        if (listener == null) return chain.proceed(request);
        Response response = chain.proceed(request.newBuilder()
                .header("Accept", EVENTS).header("Accept-Encoding", "identity").build());
        return consume(response, listener);
    }

    static Response consume(Response response, Listener listener) throws IOException {
        ResponseBody body = response.body();
        if (!response.isSuccessful() || body == null || body.contentType() == null
                || !"text".equals(body.contentType().type()) || !"event-stream".equals(body.contentType().subtype())) {
            // 旧服务器返回普通 JSON。认证、输入和照片校验也可以在流开始前直接报错。
            return response;
        }
        try (ResponseBody stream = body) {
            BufferedSource source = stream.source();
            while (!source.exhausted()) {
                String line = source.readUtf8LineStrict(MAX_LINE_BYTES);
                if (line.isEmpty() || line.startsWith(":")) continue;
                if (!line.startsWith("data:")) continue;
                // 双方约定每个事件仅有一行 JSON。必须收齐结束空行，断流不视为成功。
                if (!source.readUtf8LineStrict(1).isEmpty()) break;
                JsonObject frame = JsonParser.parseString(line.substring(5)).getAsJsonObject();
                switch (string(frame, "type")) {
                    case "progress":
                        listener.onProgress(string(frame, "stage"), number(frame, "attempt"), number(frame, "limit"));
                        break;
                    case "result":
                        return json(response, 200, frame.getAsJsonObject("reply"));
                    case "error":
                        int status = number(frame, "status");
                        if (status < 400 || status > 599) throw new IOException("Invalid chat status");
                        JsonObject error = new JsonObject();
                        error.addProperty("code", string(frame, "code"));
                        error.addProperty("diagnosis", string(frame, "diagnosis"));
                        return json(response, status, error);
                }
            }
        } catch (RuntimeException malformed) {
            throw new IOException("Invalid chat event");
        }
        throw new IOException("Incomplete chat response");
    }

    private static String string(JsonObject data, String name) {
        JsonElement field = data.get(name);
        return field != null && field.isJsonPrimitive() && field.getAsJsonPrimitive().isString()
                ? field.getAsString() : "";
    }

    private static int number(JsonObject data, String name) {
        JsonElement field = data.get(name);
        return field != null && field.isJsonPrimitive() && field.getAsJsonPrimitive().isNumber()
                ? field.getAsBigDecimal().intValueExact() : 0;
    }

    private static Response json(Response original, int status, JsonObject data) throws IOException {
        if (data == null) throw new IOException("Missing chat result");
        return original.newBuilder().code(status).message(status == 200 ? "OK" : "Chat error")
                .removeHeader("Transfer-Encoding").removeHeader("Content-Length").removeHeader("Content-Encoding")
                .header("Content-Type", JSON.toString()).body(ResponseBody.create(data.toString(), JSON)).build();
    }
}
