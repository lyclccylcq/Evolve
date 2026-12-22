package com.example.evolve.data;

import org.junit.Test;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Protocol;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;
import okio.Buffer;
import okio.BufferedSource;
import okio.Okio;
import okio.Source;
import okio.Timeout;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;

import static org.junit.Assert.*;

public class ChatStreamTest {
    private static final String BASE = "https://fixture.invalid/api/";
    private static final MediaType SSE = MediaType.get("text/event-stream; charset=utf-8");

    private static Response response(Request request, int code, ResponseBody body) {
        return new Response.Builder().request(request).protocol(Protocol.HTTP_1_1).code(code)
                .message("Synthetic").header("Content-Type", body.contentType().toString()).body(body).build();
    }

    private static Api api(okhttp3.Interceptor fakeServer) {
        OkHttpClient http = new OkHttpClient.Builder().addInterceptor(new ChatStream()).addInterceptor(fakeServer).build();
        return new Retrofit.Builder().baseUrl(BASE).client(http)
                .addConverterFactory(GsonConverterFactory.create()).build().create(Api.class);
    }

    @Test public void reportsBeforeReadingTheNextChunkAndDeliversExactlyOneResult() throws IOException {
        List<String> steps = new ArrayList<>();
        AtomicInteger calls = new AtomicInteger();
        Source chunks = new Source() {
            int next;
            @Override public long read(Buffer sink, long count) {
                switch (next++) {
                    case 0:
                        sink.writeUtf8("data: {\"type\":\"progress\",\"stage\":\"model\"}\n\n");
                        break;
                    case 1:
                        assertEquals("model:0/0", steps.get(0));
                        sink.writeUtf8("data: {\"type\":\"progress\",\"stage\":\"repair\",\"attempt\":2,\"limit\":2}\n\n");
                        break;
                    case 2:
                        assertEquals("repair:2/2", steps.get(1));
                        sink.writeUtf8("data: {\"type\":\"result\",\"reply\":{\"reply\":\"第一行\\n第二行\",\"changed\":true}}\n\n");
                        break;
                    default: return -1;
                }
                return sink.size();
            }
            @Override public Timeout timeout() { return Timeout.NONE; }
            @Override public void close() {}
        };
        Api api = api(chain -> {
            calls.incrementAndGet();
            assertEquals("text/event-stream", chain.request().header("Accept"));
            assertEquals("/api/chat/coach", chain.request().url().encodedPath());
            BufferedSource source = Okio.buffer(chunks);
            return response(chain.request(), 200, ResponseBody.create(source, SSE, -1));
        });
        Models.ChatReply reply = api.chat("coach", new Models.ChatRequest("test"),
                (stage, attempt, limit) -> steps.add(stage + ":" + attempt + "/" + limit)).execute().body();
        assertEquals("第一行\n第二行", reply.reply);
        assertTrue(reply.changed);
        assertEquals(1, calls.get());
        assertEquals(2, steps.size());
    }

    @Test public void photoErrorRetainsDiagnosisAndDropsRawText() throws IOException {
        Api api = api(chain -> {
            assertEquals("text/event-stream", chain.request().header("Accept"));
            assertEquals("/api/chat/session-1/photo", chain.request().url().encodedPath());
            return response(chain.request(), 200, ResponseBody.create(
                    "data: {\"type\":\"error\",\"status\":502,\"code\":\"ai_connection_failed\","
                            + "\"diagnosis\":\"ai_timeout\",\"detail\":\"private\"}\r\n\r\n", SSE));
        });
        retrofit2.Response<Models.ChatReply> result = api.chatPhoto("session-1",
                new Models.PhotoChatRequest("test", "fixture"), (s, a, l) -> fail()).execute();
        assertEquals(502, result.code());
        String error = result.errorBody().string();
        assertTrue(error.contains("ai_timeout"));
        assertFalse(error.contains("private"));
    }

    @Test public void acceptsLegacyJsonAndEarlyHttpErrorsWithoutResending() throws IOException {
        MediaType json = MediaType.get("application/json");
        AtomicInteger count = new AtomicInteger();
        Api api = api(chain -> count.incrementAndGet() == 1
                ? response(chain.request(), 200, ResponseBody.create("{\"reply\":\"old\"}", json))
                : response(chain.request(), 401, ResponseBody.create("{}", json)));
        ChatStream.Listener noSteps = (s, a, l) -> fail();
        assertEquals("old", api.chat("coach", new Models.ChatRequest("test"), noSteps).execute().body().reply);
        assertEquals(401, api.chat("coach", new Models.ChatRequest("test"), noSteps).execute().code());
        assertEquals(2, count.get());
    }

    @Test public void incompleteFramesFailWithoutRetryOrSuccess() {
        for (String frame : new String[]{"", "data: {\"type\":\"progress\",\"stage\":\"prepare\"}\n\n",
                "data: {\"type\":\"result\",\"reply\":{\"reply\":\"partial\"}}\n",
                "data: {bad}\n\n", "data: {\"type\":\"error\",\"status\":200}\n\n"}) {
            AtomicInteger calls = new AtomicInteger();
            Api api = api(chain -> {
                calls.incrementAndGet();
                return response(chain.request(), 200, ResponseBody.create(frame, SSE));
            });
            assertThrows(IOException.class, () -> api.chat("coach", new Models.ChatRequest("test"),
                    (s, a, l) -> {}).execute());
            assertEquals(1, calls.get());
        }
    }

    @Test public void normalRequestsDoNotNegotiateEvents() throws IOException {
        Api api = api(chain -> {
            assertNull(chain.request().header("Accept"));
            assertNull(chain.request().tag(ChatStream.Listener.class));
            return response(chain.request(), 200, ResponseBody.create("[]", MediaType.get("application/json")));
        });
        assertTrue(api.chatHistory("coach").execute().body().isEmpty());
    }
}
