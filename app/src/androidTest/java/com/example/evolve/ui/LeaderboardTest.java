package com.example.evolve.ui;

import static org.junit.Assert.*;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.graphics.Bitmap;
import android.os.SystemClock;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.appcompat.app.AppCompatDelegate;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry;
import androidx.test.runner.lifecycle.Stage;

import com.example.evolve.R;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Prefs;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;

/** Run only on a clean isolated emulator. Every account and response is synthetic. */
@RunWith(AndroidJUnit4.class)
public class LeaderboardTest {
    private Context context;
    private Fixture server;

    @Before public void setUp() throws Exception {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        server = new Fixture();
        main(() -> {
            finishActivities();
            Prefs.saveAccount(context, "http://127.0.0.1:" + server.port(), "synthetic-leaderboard", false);
            ApiClient.clearSession();
        });
    }

    @After public void tearDown() throws Exception {
        server.dayGate.countDown();
        main(() -> { finishActivities(); AccountSession.signOut(context); });
        server.close();
        assertNull(server.failure.get());
    }

    @Test public void statsEntryOpensLeaderboard() throws Exception {
        InstrumentationRegistry.getInstrumentation().getUiAutomation()
                .grantRuntimePermission(context.getPackageName(), "android.permission.POST_NOTIFICATIONS");
        context.startActivity(new Intent(context, MainActivity.class).putExtra(MainActivity.EXTRA_TAB, 3)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        AtomicReference<MainActivity> home = new AtomicReference<>();
        await(() -> {
            main(() -> {
                for (Activity current : ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED))
                    if (current instanceof MainActivity) home.set((MainActivity) current);
            });
            return home.get() != null;
        });
        main(() -> assertEquals(View.VISIBLE, home.get().findViewById(R.id.leaderboard_button).getVisibility()));
        screenshot("leaderboard-stats-entry.png");
        main(() -> home.get().findViewById(R.id.leaderboard_button).performClick());
        loaded(resumed(), "week", 0);
    }

    @Test public void showsExactCapacityTiesAndOwnRank() throws Exception {
        LeaderboardActivity activity = start();
        loaded(activity, "week", 0);
        main(() -> {
            assertEquals("第 1 名", text(activity, R.id.my_rank));
            assertEquals("30.75 kg · 1 组", text(activity, R.id.my_summary));
            LinearLayout rows = activity.findViewById(R.id.entries_container);
            assertEquals(3, rows.getChildCount());
            assertEquals("1", text(rows.getChildAt(0), R.id.entry_rank));
            assertEquals("1", text(rows.getChildAt(1), R.id.entry_rank));
            assertEquals("3", text(rows.getChildAt(2), R.id.entry_rank));
            assertEquals("30.75", text(rows.getChildAt(0), R.id.entry_volume));
            assertEquals(View.VISIBLE, rows.getChildAt(1).findViewById(R.id.entry_me).getVisibility());
            assertFalse(activity.findViewById(R.id.next_button).isEnabled());
        });
        screenshot("leaderboard-portrait.png");
    }

    @Test public void periodsHistoryRefreshAndRecreationPreserveSelection() throws Exception {
        LeaderboardActivity activity = start();
        loaded(activity, "week", 0);
        main(() -> activity.findViewById(R.id.chip_day).performClick());
        loaded(activity, "day", 0);
        main(() -> activity.findViewById(R.id.prev_button).performClick());
        loaded(activity, "day", -1);
        main(activity::recreate);
        LeaderboardActivity recreated = resumedAfter(activity);
        assertNotSame(activity, recreated);
        loaded(recreated, "day", -1);
        main(() -> recreated.findViewById(R.id.chip_month).performClick());
        loaded(recreated, "month", 0);
        int requests = server.requests.size();
        androidx.test.espresso.Espresso.onView(androidx.test.espresso.matcher.ViewMatchers.withId(R.id.swipe))
                .perform(androidx.test.espresso.action.ViewActions.swipeDown());
        await(() -> server.requests.size() > requests);
        loaded(recreated, "month", 0);
        main(() -> recreated.findViewById(R.id.prev_button).performClick());
        loaded(recreated, "month", -1);
        main(() -> recreated.findViewById(R.id.next_button).performClick());
        loaded(recreated, "month", 0);
        assertTrue(server.requests.size() >= requests + 3);
    }

    @Test public void emptyErrorAndRetryNeverLeaveOldRowsVisible() throws Exception {
        LeaderboardActivity activity = start();
        loaded(activity, "week", 0);
        server.empty = true;
        main(() -> activity.findViewById(R.id.chip_day).performClick());
        loaded(activity, "day", 0);
        main(() -> {
            assertEquals(View.VISIBLE, activity.findViewById(R.id.empty_text).getVisibility());
            assertEquals("暂未上榜", text(activity, R.id.my_rank));
            assertEquals(0, ((LinearLayout) activity.findViewById(R.id.entries_container)).getChildCount());
        });
        screenshot("leaderboard-empty.png");
        server.fail = true;
        main(() -> activity.findViewById(R.id.chip_month).performClick());
        await(() -> visible(activity, R.id.failed_block));
        main(() -> {
            assertEquals(View.GONE, activity.findViewById(R.id.content_block).getVisibility());
            assertEquals("synthetic-unavailable", text(activity, R.id.error_text));
        });
        screenshot("leaderboard-error.png");
        server.fail = false;
        server.empty = false;
        main(() -> activity.findViewById(R.id.retry_button).performClick());
        loaded(activity, "month", 0);
    }

    @Test public void delayedOldPeriodCannotReplaceLatestSelection() throws Exception {
        LeaderboardActivity activity = start();
        loaded(activity, "week", 0);
        server.dayGate = new CountDownLatch(1);
        main(() -> activity.findViewById(R.id.chip_day).performClick());
        assertTrue(server.dayStarted.await(5, TimeUnit.SECONDS));
        main(() -> {
            assertEquals(View.GONE, activity.findViewById(R.id.content_block).getVisibility());
            activity.findViewById(R.id.chip_month).performClick();
        });
        loaded(activity, "month", 0);
        server.dayGate.countDown();
        SystemClock.sleep(250);
        loaded(activity, "month", 0);
    }

    @Test public void darkLandscapeAndLargeFontRemainUsable() throws Exception {
        LeaderboardActivity first = start();
        loaded(first, "week", 0);
        main(() -> first.getDelegate().setLocalNightMode(AppCompatDelegate.MODE_NIGHT_YES));
        LeaderboardActivity dark = resumedAfter(first);
        loaded(dark, "week", 0);
        screenshot("leaderboard-dark.png");
        main(() -> dark.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE));
        await(() -> context.getResources().getConfiguration().orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE);
        LeaderboardActivity landscape = resumedAfter(dark);
        loaded(landscape, "week", 0);
        screenshot("leaderboard-landscape.png");
        main(() -> landscape.setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT));
        await(() -> context.getResources().getConfiguration().orientation == android.content.res.Configuration.ORIENTATION_PORTRAIT);
        LeaderboardActivity portrait = resumedAfter(landscape);
        loaded(portrait, "week", 0);
        try {
            shell("settings put system font_scale 1.5");
            await(() -> context.getResources().getConfiguration().fontScale > 1.4f);
            LeaderboardActivity large = resumedAfter(portrait);
            loaded(large, "week", 0);
            screenshot("leaderboard-large-font.png");
        } finally {
            shell("settings put system font_scale 1.0");
        }
    }

    private LeaderboardActivity start() {
        context.startActivity(new Intent(context, LeaderboardActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        return resumed();
    }

    private static LeaderboardActivity resumed() {
        AtomicReference<LeaderboardActivity> result = new AtomicReference<>();
        await(() -> {
            main(() -> {
                result.set(null);
                for (Activity activity : ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED))
                    if (activity instanceof LeaderboardActivity) result.set((LeaderboardActivity) activity);
            });
            return result.get() != null;
        });
        return result.get();
    }

    private static LeaderboardActivity resumedAfter(Activity previous) {
        AtomicReference<LeaderboardActivity> result = new AtomicReference<>();
        await(() -> {
            main(() -> {
                for (Activity activity : ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED))
                    if (activity instanceof LeaderboardActivity && activity != previous) result.set((LeaderboardActivity) activity);
            });
            return result.get() != null;
        });
        return result.get();
    }

    private void loaded(Activity activity, String period, int offset) {
        await(() -> visible(activity, R.id.content_block)
                && textOnMain(activity, R.id.participants_text).startsWith(title(period, offset) + " ·"));
    }

    private static String title(String period, int offset) {
        return "day".equals(period) ? (offset == 0 ? "今天" : "昨天")
                : "month".equals(period) ? (offset == 0 ? "本月" : "上个月") : (offset == 0 ? "本周" : "上周");
    }

    private static String text(Activity activity, int id) { return ((TextView) activity.findViewById(id)).getText().toString(); }
    private static String text(View view, int id) { return ((TextView) view.findViewById(id)).getText().toString(); }
    private static String textOnMain(Activity activity, int id) {
        AtomicReference<String> result = new AtomicReference<>();
        main(() -> result.set(text(activity, id)));
        return result.get();
    }
    private static boolean visible(Activity activity, int id) {
        AtomicReference<Boolean> result = new AtomicReference<>(false);
        main(() -> result.set(activity.findViewById(id).getVisibility() == View.VISIBLE));
        return result.get();
    }
    private static void main(Runnable action) { InstrumentationRegistry.getInstrumentation().runOnMainSync(action); }
    private static void await(BooleanSupplier condition) {
        long until = SystemClock.uptimeMillis() + 12000;
        do {
            if (condition.getAsBoolean()) return;
            SystemClock.sleep(40);
        } while (SystemClock.uptimeMillis() < until);
        fail("Timed out waiting for synthetic leaderboard UI");
    }
    private static void finishActivities() {
        for (Stage stage : new Stage[]{Stage.RESUMED, Stage.STARTED, Stage.PAUSED, Stage.STOPPED})
            for (Activity activity : new ArrayList<>(ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(stage))) activity.finish();
    }
    private void screenshot(String name) throws Exception {
        InstrumentationRegistry.getInstrumentation().waitForIdleSync();
        InstrumentationRegistry.getInstrumentation().getUiAutomation().waitForIdle(300, 5000);
        SystemClock.sleep(700); // 等窗口的旋转 / 进入动画完全结束，再核对实际绘制的页面。
        Bitmap bitmap = InstrumentationRegistry.getInstrumentation().getUiAutomation().takeScreenshot();
        assertNotNull(bitmap);
        try (FileOutputStream out = new FileOutputStream(new File(context.getExternalFilesDir(null), name))) {
            assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, out));
        }
        bitmap.recycle();
    }
    private static void shell(String command) throws IOException {
        try (android.os.ParcelFileDescriptor result = InstrumentationRegistry.getInstrumentation().getUiAutomation().executeShellCommand(command);
             java.io.InputStream input = new android.os.ParcelFileDescriptor.AutoCloseInputStream(result)) {
            while (input.read() != -1) { /* consume */ }
        }
    }

    private static class Fixture implements AutoCloseable {
        private final ServerSocket listener;
        private final ExecutorService pool = Executors.newCachedThreadPool();
        final AtomicReference<Throwable> failure = new AtomicReference<>();
        final List<String> requests = java.util.Collections.synchronizedList(new ArrayList<>());
        volatile boolean closed, empty, fail;
        volatile CountDownLatch dayGate = new CountDownLatch(0);
        final CountDownLatch dayStarted = new CountDownLatch(1);

        Fixture() throws IOException {
            listener = new ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"));
            pool.submit(() -> {
                while (!closed) {
                    try { Socket socket = listener.accept(); pool.submit(() -> serve(socket)); }
                    catch (IOException error) { if (!closed) failure.compareAndSet(null, error); }
                }
            });
        }
        int port() { return listener.getLocalPort(); }
        private void serve(Socket socket) {
            boolean delayed = false;
            try (Socket connection = socket) {
                connection.setSoTimeout(5000);
                BufferedInputStream input = new BufferedInputStream(connection.getInputStream());
                String request = line(input);
                String header;
                do { header = line(input); } while (!header.isEmpty());
                String target = request.split(" ")[1];
                android.net.Uri targetUri = android.net.Uri.parse(target);
                String path = targetUri.getPath();
                if (!path.equals("/api/leaderboard")) {
                    String result;
                    if (path.equals("/api/app/latest")) result = "{\"version_code\":0}";
                    else if (path.equals("/api/today")) result = "{\"date\":\"2026-12-11\",\"has_program\":false,\"week\":[],\"session\":null}";
                    else if (path.equals("/api/profile")) result = "{}";
                    else if (path.equals("/api/program")) result = "{\"program\":null,\"week\":[]}";
                    else if (path.equals("/api/equipment")) result = "{\"categories\":[],\"presets\":[],\"selected\":[]}";
                    else if (path.equals("/api/stats")) result = "{\"period\":\"week\",\"offset\":0,\"subtitle\":\"12月7日 – 12月13日\",\"buckets\":[],\"totals\":{},\"weeks\":1,\"muscles\":[],\"sessions\":[],\"body\":\"male\"}";
                    else if (path.equals("/api/stats/activity")) result = "{\"start\":\"2026-01-05\",\"end\":\"2026-12-11\",\"days\":[],\"trained_days\":0,\"streak_weeks\":0}";
                    else if (path.startsWith("/api/diet")) result = "{\"date\":\"2026-12-11\",\"plan\":null,\"meals\":[],\"totals\":{}}";
                    else if (path.startsWith("/api/strength") || path.startsWith("/api/chat/") || path.startsWith("/api/reports")) result = "[]";
                    else throw new AssertionError("Unexpected synthetic request: " + path);
                    send(connection, 200, result);
                    return;
                }
                if (!target.startsWith("/api/leaderboard?")) throw new AssertionError("Unexpected synthetic request: " + target);
                requests.add(target);
                android.net.Uri uri = android.net.Uri.parse(target);
                String period = uri.getQueryParameter("period");
                int offset = Integer.parseInt(uri.getQueryParameter("offset"));
                if ("day".equals(period)) {
                    delayed = dayGate.getCount() > 0;
                    dayStarted.countDown();
                    dayGate.await(10, TimeUnit.SECONDS);
                }
                String entries = empty ? "[]" : "[{\"rank\":1,\"name\":\"训练者阿梨\",\"volume\":30.75,\"sets\":1,\"sessions\":1,\"is_me\":false},"
                        + "{\"rank\":1,\"name\":\"我的训练昵称很长用于检查文字显示\",\"volume\":30.75,\"sets\":1,\"sessions\":1,\"is_me\":true},"
                        + "{\"rank\":3,\"name\":\"主用户\",\"volume\":30,\"sets\":1,\"sessions\":1,\"is_me\":false}]";
                String start = "day".equals(period) ? (offset == 0 ? "2026-12-11" : "2026-12-10")
                        : "month".equals(period) ? (offset == 0 ? "2026-12-01" : "2026-11-01")
                        : (offset == 0 ? "2026-12-07" : "2026-11-30");
                String end = "day".equals(period) ? start
                        : "month".equals(period) ? (offset == 0 ? "2026-12-31" : "2026-11-30")
                        : (offset == 0 ? "2026-12-13" : "2026-12-06");
                String body = fail ? "{\"detail\":\"synthetic-unavailable\"}"
                        : "{\"period\":\"" + period + "\",\"offset\":" + offset + ",\"title\":\"" + title(period, offset)
                        + "\",\"start\":\"" + start + "\",\"end\":\"" + end + "\",\"timezone\":\"Asia/Shanghai\",\"participants\":"
                        + (empty ? "0" : "3") + ",\"my_rank\":" + (empty ? "null" : "1") + ",\"entries\":" + entries + "}";
                send(connection, fail ? 503 : 200, body);
            } catch (Throwable error) {
                if (!closed && !(delayed && error instanceof IOException)) failure.compareAndSet(null, error);
            }
        }
        private static void send(Socket connection, int status, String body) throws IOException {
            byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
            String response = "HTTP/1.1 " + status + " OK\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: "
                    + bytes.length + "\r\nConnection: close\r\n\r\n";
            connection.getOutputStream().write(response.getBytes(StandardCharsets.US_ASCII));
            connection.getOutputStream().write(bytes);
            connection.getOutputStream().flush();
        }

        private static String line(BufferedInputStream input) throws IOException {
            ByteArrayOutputStream bytes = new ByteArrayOutputStream();
            int value;
            while ((value = input.read()) != -1 && value != '\n') if (value != '\r') bytes.write(value);
            return bytes.toString("US-ASCII");
        }
        @Override public void close() throws IOException {
            closed = true;
            dayGate.countDown();
            listener.close();
            pool.shutdownNow();
        }
    }
}
