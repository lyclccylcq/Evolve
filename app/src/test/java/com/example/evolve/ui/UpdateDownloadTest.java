package com.example.evolve.ui;

import com.example.evolve.data.Api;

import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import java.io.File;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

import okhttp3.Interceptor;
import okhttp3.OkHttpClient;
import okhttp3.Protocol;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;
import okio.Buffer;
import retrofit2.Retrofit;

import static org.junit.Assert.*;

public class UpdateDownloadTest {
    @Rule public TemporaryFolder folder = new TemporaryFolder();
    private static final String APK = "0123456789";
    private final List<String> ranges = new ArrayList<>();

    private static byte[] bytes(String value) { return value.getBytes(StandardCharsets.UTF_8); }

    private static String digest(String payload) throws Exception {
        StringBuilder out = new StringBuilder();
        for (byte b : MessageDigest.getInstance("SHA-256").digest(bytes(payload))) {
            out.append(String.format(Locale.ROOT, "%02x", b));
        }
        return out.toString();
    }

    private UpdateDownload job(Interceptor fixture) throws Exception {
        OkHttpClient http = new OkHttpClient.Builder()
                .addInterceptor(chain -> {
                    ranges.add(chain.request().header("Range"));
                    assertEquals("identity", chain.request().header("Accept-Encoding"));
                    return fixture.intercept(chain);
                }).build();
        Api api = new Retrofit.Builder().baseUrl("https://example.invalid/api/").client(http).build().create(Api.class);
        return new UpdateDownload(folder.getRoot(), 42, APK.length(), digest(APK), api::downloadApp, 0);
    }

    private static Response response(Request request, int code, String content, String range) {
        Response.Builder result = new Response.Builder().request(request).protocol(Protocol.HTTP_1_1)
                .message("fixture").code(code);
        if (range != null) result.header("Content-Range", range);
        Buffer source = new Buffer().write(bytes(content));
        return result.body(ResponseBody.create(null, content.length(), source)).build();
    }

    private static void succeeds(UpdateDownload job) throws Exception {
        assertNull(job.run());
        assertFalse(job.isPaused());
        assertFalse(job.part.exists());
        assertArrayEquals(bytes(APK), Files.readAllBytes(job.target.toPath()));
    }

    @Test public void rateExcludesCachedBytesAndUpdatesEstimate() {
        UpdateDownload.Rate rate = new UpdateDownload.Rate();
        rate.reset(0, 65536);
        assertTrue(rate.describe(100, 66000, 69632).contains("测量"));
        assertEquals("1.0 KB/s  ·  预计剩余 3 秒", rate.describe(1000, 66560, 69632));
        rate.reset(1000, 66560);
        assertEquals("1.0 MB/s  ·  预计剩余 1 分 2 秒",
                rate.describe(1500, 66560 + 524288, 66560 + 524288 + 62L * 1048576));
    }

    @Test public void interruptionReconnectsAtActualFileLengthEvenAfterTimeout() throws Exception {
        UpdateDownload job = job(chain -> {
            if (ranges.size() == 1) {
                // Chunked response stops early without declaring its length.
                return response(chain.request(), 200, "", null).newBuilder()
                        .body(ResponseBody.create(null, -1, new Buffer().write(bytes("0123")))).build();
            }
            if (ranges.size() == 2) throw new SocketTimeoutException();
            return response(chain.request(), 206, "456789", "bytes 4-9/10");
        });
        succeeds(job);
        assertEquals(Arrays.asList(null, "bytes=4-", "bytes=4-"), ranges);
    }

    @Test public void ignoreRangeReplacesPrefixInsteadOfAppending() throws Exception {
        UpdateDownload job = job(c -> response(c.request(), 200, APK, null));
        Files.write(job.part.toPath(), bytes("bad"));
        succeeds(job);
        assertEquals(Arrays.asList("bytes=3-"), ranges);
        succeeds(job);
        assertEquals(1, ranges.size());
    }

    @Test public void badRangeOr416RestartsOnce() throws Exception {
        for (String bad : new String[]{"bytes 0-9/10", "bytes 4-9/11", "bytes 4-7/10", null}) {
            ranges.clear();
            UpdateDownload job = job(c -> ranges.size() == 1
                    ? response(c.request(), bad == null ? 416 : 206, "xxxxxx", bad)
                    : response(c.request(), 200, APK, null));
            Files.write(job.part.toPath(), bytes("0123"));
            succeeds(job);
            assertEquals(Arrays.asList("bytes=4-", null), ranges);
            Files.delete(job.target.toPath());
        }
    }

    @Test public void failedHashNeverReachesInstallerAndBrokenPrefixIsRepaired() throws Exception {
        UpdateDownload bad = job(c -> response(c.request(), 200, "01234XXXXX", null));
        assertTrue(bad.run().contains("校验失败"));
        assertFalse(bad.target.exists());
        assertFalse(bad.part.exists());
        ranges.clear();
        UpdateDownload good = job(c -> ranges.size() == 1
                ? response(c.request(), 206, "6789", "bytes 6-9/10") : response(c.request(), 200, APK, null));
        Files.write(good.part.toPath(), bytes("broken"));
        succeeds(good);
        assertEquals(Arrays.asList("bytes=6-", null), ranges);
    }

    @Test public void retriesStopAndNextLaunchResumesWithoutMixingVersions() throws Exception {
        UpdateDownload slow = job(c -> { throw new SocketTimeoutException(); });
        Files.write(slow.part.toPath(), bytes("0123"));
        assertTrue(slow.run().contains("重连 3 次"));
        assertEquals(4, ranges.size());
        assertEquals(4, slow.part.length());
        assertFalse(UpdateDownload.obsolete(slow.part.getName(), 41));
        assertTrue(UpdateDownload.obsolete(slow.part.getName(), 42));
        assertTrue(UpdateDownload.obsolete("Evolve-42.apk.part", 41));
        assertTrue(UpdateDownload.obsolete("Evolve-41.apk", 41));
        UpdateDownload other = new UpdateDownload(folder.getRoot(), 42, 10, digest("xxxxxxxxxx"), r -> null, 0);
        assertNotEquals(slow.part, other.part);
        UpdateDownload resumed = job(c -> response(c.request(), 206, "456789", "bytes 4-9/10"));
        assertEquals(4L, resumed.downloaded());
        succeeds(resumed);
    }

    @Test public void pausePreservesPartialAndDoesNotRetry() throws Exception {
        UpdateDownload[] running = new UpdateDownload[1];
        running[0] = job(c -> {
            running[0].pause();
            throw new SocketTimeoutException();
        });
        File prefix = running[0].part;
        Files.write(prefix.toPath(), bytes("012"));
        assertNull(running[0].run());
        assertTrue(running[0].isPaused());
        assertEquals(1, ranges.size());
        assertEquals(3L, prefix.length());
        assertFalse(running[0].target.exists());
    }

    @Test public void completePartIsVerifiedWithoutNetworkAndServerFailuresAreBounded() throws Exception {
        UpdateDownload job = job(c -> response(c.request(), 503, "", null));
        assertTrue(job.run().contains("重连"));
        assertEquals(4, ranges.size());
        UpdateDownload cached = job(c -> { throw new AssertionError(); });
        Files.write(cached.part.toPath(), bytes(APK));
        succeeds(cached);
    }

    @Test public void invalidMetadataAndNonRetryableHttpErrorsFailClosed() throws Exception {
        assertThrows(IllegalArgumentException.class,
                () -> new UpdateDownload(folder.getRoot(), 1, 1, "x", null, 0));
        UpdateDownload missing = job(c -> response(c.request(), 404, "", null));
        assertTrue(missing.run().contains("404"));
        assertEquals(1, ranges.size());
        assertFalse(missing.target.exists());
    }
}
