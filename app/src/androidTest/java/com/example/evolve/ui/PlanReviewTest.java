package com.example.evolve.ui;

import static org.junit.Assert.*;
import static androidx.test.espresso.Espresso.onView;
import static androidx.test.espresso.assertion.ViewAssertions.matches;
import static androidx.test.espresso.matcher.ViewMatchers.isDisplayed;
import static androidx.test.espresso.action.ViewActions.click;
import static androidx.test.espresso.action.ViewActions.scrollTo;
import static androidx.test.espresso.matcher.RootMatchers.isDialog;
import static androidx.test.espresso.matcher.ViewMatchers.withId;
import static androidx.test.espresso.matcher.ViewMatchers.withText;

import android.app.Activity;
import android.app.Application;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.os.Looper;
import android.os.SystemClock;
import android.view.View;
import android.widget.TextView;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry;
import androidx.test.runner.lifecycle.Stage;

import com.example.evolve.R;
import com.google.android.material.materialswitch.MaterialSwitch;
import com.google.gson.Gson;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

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
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;

/** Synthetic HTTP only; verifies real displayed actions and account-bound restoration. */
@RunWith(AndroidJUnit4.class)
public class PlanReviewTest {
    private static final String ALPHA = "review-synthetic-alpha";
    private static final String BETA = "review-synthetic-beta";
    private Context context;
    private Fixture server;
    private final AtomicInteger reportCreations = new AtomicInteger();
    private final Application.ActivityLifecycleCallbacks observer = new Application.ActivityLifecycleCallbacks() {
        @Override public void onActivityCreated(Activity a, Bundle state) { if (a instanceof ReportActivity) reportCreations.incrementAndGet(); }
        @Override public void onActivityStarted(Activity a) { }
        @Override public void onActivityResumed(Activity a) { }
        @Override public void onActivityPaused(Activity a) { }
        @Override public void onActivityStopped(Activity a) { }
        @Override public void onActivitySaveInstanceState(Activity a, Bundle state) { }
        @Override public void onActivityDestroyed(Activity a) { }
    };

    @Before public void setUp() throws Exception {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        server = new Fixture();
        main(() -> {
            finishActivities();
            AccountSession.signOut(context);
            assertTrue(AccountSession.accept(context, server.url(), ALPHA, false));
            ((Application) context.getApplicationContext()).registerActivityLifecycleCallbacks(observer);
        });
    }

    @After public void tearDown() throws Exception {
        server.applyGate.countDown();
        main(() -> {
            ((Application) context.getApplicationContext()).unregisterActivityLifecycleCallbacks(observer);
            finishActivities(); AccountSession.signOut(context);
        });
        server.close();
        assertNull("Synthetic fixture failed", server.failure.get());
    }

    @Test public void reportShowsConclusionsAndConfirmationWithoutProcessOrAnotherAnalysis() throws Exception {
        ReportActivity activity = startReport();
        await(() -> text(activity, R.id.content_text).contains("训练评价"));
        assertEquals(View.GONE, visibility(activity, R.id.details_text));
        assertEquals(View.GONE, visibility(activity, R.id.details_button));
        assertTrue(text(activity, R.id.content_text).length() < 150);
        assertTrue(text(activity, R.id.content_text).contains("本次负荷偏高"));
        assertTrue(text(activity, R.id.content_text).contains("建议修改计划"));
        assertFalse(text(activity, R.id.content_text).contains("合成训练已完成"));
        assertFalse(text(activity, R.id.content_text).contains("合成数据支持"));
        assertFalse(text(activity, R.id.content_text).contains("…"));
        screenshot("report-brief");
        onView(withId(R.id.review_button)).perform(scrollTo(), click());
        onView(withText("周一：合成下次安排的变更\n\n仅用于之后开始的训练。")).inRoot(isDialog()).check(matches(isDisplayed()));
        onView(withText("取消")).inRoot(isDialog()).perform(click());
        assertNotNull(current(ReportActivity.class));
        assertNull(current(PlanReviewActivity.class));
        assertEquals(0, server.analyses.get());
        assertEquals(0, server.applies.get());
    }

    @Test public void reportOnlyShowsAppliedAfterExplicitConfirmationAndServerReceipt() throws Exception {
        server.applyGate = new CountDownLatch(1);
        ReportActivity activity = startReport();
        await(() -> visibility(activity, R.id.review_button) == View.VISIBLE);
        onView(withId(R.id.review_button)).perform(scrollTo(), click());
        onView(withText("确认修改")).inRoot(isDialog()).perform(click());
        await(() -> server.applies.get() == 1);
        assertFalse(text(activity, R.id.content_text).contains("计划已修改"));
        assertFalse(enabled(activity, R.id.review_button));
        server.applyGate.countDown();
        await(() -> text(activity, R.id.content_text).contains("计划已修改"));
        assertEquals(View.GONE, visibility(activity, R.id.review_button));
        assertEquals(0, server.analyses.get());
        assertNotNull(current(ReportActivity.class));
        screenshot("report-plan-confirmed");
    }

    @Test public void reportWithoutCurrentProposalHasNoConfirmationOrProcessDetails() throws Exception {
        server.phase = "kept";
        ReportActivity first = startReport();
        await(() -> text(first, R.id.content_text).contains("无需修改计划"));
        assertEquals(View.GONE, visibility(first, R.id.review_button));
        server.phase = "confirmation_required"; server.stale = true;
        ReportActivity stale = startReport();
        await(() -> text(stale, R.id.content_text).contains("建议已过期"));
        assertEquals(View.GONE, visibility(stale, R.id.review_button));
        server.phase = "queued";
        ReportActivity queued = startReport();
        await(() -> text(queued, R.id.content_text).contains("正在评估是否需要修改"));
        assertEquals(View.GONE, visibility(queued, R.id.review_button));
        assertFalse(text(queued, R.id.content_text).contains("计划已修改"));
        assertEquals(0, server.applies.get());
        assertEquals(0, server.analyses.get());
    }

    @Test public void lostApplyReplyRefreshesReceiptWithoutSubmittingTheChangeAgain() throws Exception {
        server.loseApplyReply = true;
        ReportActivity activity = startReport();
        await(() -> visibility(activity, R.id.review_button) == View.VISIBLE);
        onView(withId(R.id.review_button)).perform(scrollTo(), click());
        onView(withText("确认修改")).inRoot(isDialog()).perform(click());
        await(() -> text(activity, R.id.review_button).equals("刷新调整状态"));
        assertFalse(text(activity, R.id.content_text).contains("计划已修改"));
        onView(withId(R.id.review_button)).perform(scrollTo(), click());
        await(() -> text(activity, R.id.content_text).contains("计划已修改"));
        assertEquals(1, server.applies.get());
        assertEquals(0, server.analyses.get());
    }

    @Test public void rotationDuringReportConfirmationNeverReplaysMutation() throws Exception {
        server.applyGate = new CountDownLatch(1);
        ReportActivity first = startReport();
        await(() -> visibility(first, R.id.review_button) == View.VISIBLE);
        onView(withId(R.id.review_button)).perform(scrollTo(), click());
        onView(withText("确认修改")).inRoot(isDialog()).perform(click());
        await(() -> server.applies.get() == 1);
        main(first::recreate);
        await(() -> current(ReportActivity.class) != null && current(ReportActivity.class) != first);
        ReportActivity rotated = focused(ReportActivity.class);
        assertFalse(text(rotated, R.id.content_text).contains("计划已修改"));
        server.applyGate.countDown();
        await(() -> "adjusted".equals(server.phase));
        main(rotated::recreate);
        await(() -> current(ReportActivity.class) != null && current(ReportActivity.class) != rotated);
        ReportActivity refreshed = focused(ReportActivity.class);
        await(() -> text(refreshed, R.id.content_text).contains("计划已修改"));
        assertEquals(1, server.applies.get());
        assertEquals(0, server.analyses.get());
    }

    @Test public void switchingAccountWhileReportConfirmationIsOpenCannotSubmitToAnotherAccount() throws Exception {
        ReportActivity activity = startReport();
        await(() -> visibility(activity, R.id.review_button) == View.VISIBLE);
        onView(withId(R.id.review_button)).perform(scrollTo(), click());
        main(() -> assertTrue(AccountSession.accept(context, server.url(), BETA, false)));
        onView(withText("确认修改")).inRoot(isDialog()).perform(click());
        await(() -> current(ReportActivity.class) == null);
        assertEquals(0, server.applies.get());
        assertEquals(0, server.betaReviewReads.get());
        assertEquals(0, server.analyses.get());
    }

    @Test public void proposalOnlyShowsAppliedAfterTheServerReceiptAndSupportsUndo() throws Exception {
        server.applyGate = new CountDownLatch(1);
        PlanReviewActivity activity = startReview();
        await(() -> visibility(activity, R.id.apply_button) == View.VISIBLE);
        onView(withId(R.id.apply_button)).perform(scrollTo(), click());
        onView(withText("应用调整")).inRoot(isDialog()).perform(click());
        await(() -> server.applies.get() == 1);
        assertFalse(text(activity, R.id.status_text).contains("计划已修改"));
        server.applyGate.countDown();
        await(() -> text(activity, R.id.status_text).contains("计划已修改"));
        assertEquals(View.GONE, visibility(activity, R.id.apply_button));
        screenshot("plan-review-confirmed");
        onView(withId(R.id.undo_button)).perform(scrollTo(), click());
        await(() -> server.undos.get() == 1 && text(activity, R.id.status_text).contains("已撤销"));
        assertEquals(1, server.applies.get());
    }

    @Test public void legacyReportStillRendersWithoutInventedReviewControls() throws Exception {
        server.legacy = true;
        ReportActivity activity = startReport();
        await(() -> text(activity, R.id.content_text).contains("旧版报告"));
        assertEquals(View.GONE, visibility(activity, R.id.details_button));
        assertEquals(View.GONE, visibility(activity, R.id.review_button));
        assertEquals(0, server.reviewReads.get());
        server.reviewSupported = false;
        PlanReviewActivity oldServer = startReview();
        await(() -> text(oldServer, R.id.status_text).contains("当前服务器尚不支持"));
        assertFalse(enabled(oldServer, R.id.auto_apply));
        assertEquals(0, server.analyses.get());
    }

    @Test public void autoAdoptionRequiresUserToggleAndDoesNotResubmitOnRotation() throws Exception {
        PlanReviewActivity first = startReview();
        await(() -> enabled(first, R.id.auto_apply));
        assertFalse(checked(first, R.id.auto_apply));
        assertEquals(0, server.settings.get());
        onView(withId(R.id.auto_apply)).perform(scrollTo(), click());
        await(() -> server.settings.get() == 1 && enabled(first, R.id.auto_apply));
        assertTrue(server.autoApply);
        main(first::recreate);
        await(() -> current(PlanReviewActivity.class) != null && current(PlanReviewActivity.class) != first);
        PlanReviewActivity rotated = focused(PlanReviewActivity.class);
        await(() -> enabled(rotated, R.id.auto_apply));
        assertTrue(checked(rotated, R.id.auto_apply));
        assertEquals(1, server.settings.get());
        Bundle saved = new Bundle(); main(() -> rotated.onSaveInstanceState(saved));
        assertFalse(saved.toString().contains(ALPHA));
        assertFalse(rotated.getIntent().getStringExtra("account_scope").contains(ALPHA));
    }

    @Test public void staleProposalCannotApplyAndQueuedReviewNeverLooksCompleted() throws Exception {
        server.stale = true;
        PlanReviewActivity activity = startReview();
        await(() -> text(activity, R.id.status_text).contains("建议已过期"));
        assertEquals(View.GONE, visibility(activity, R.id.apply_button));
        onView(withId(R.id.manual_button)).perform(scrollTo(), click());
        await(() -> server.analyses.get() == 1 && text(activity, R.id.status_text).contains("正在评估是否需要修改"));
        assertFalse(text(activity, R.id.status_text).contains("计划已修改"));
        server.stale = false; server.phase = "kept";
        await(() -> text(activity, R.id.status_text).contains("无需修改计划"));
        assertEquals(0, server.applies.get());
    }

    @Test public void accountSwitchRejectsRestoredReviewAndOldReportIntent() throws Exception {
        Intent oldReport = ReportActivity.intent(context, 1).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        PlanReviewActivity activity = startReview();
        await(() -> enabled(activity, R.id.auto_apply));
        main(() -> {
            assertTrue(AccountSession.accept(context, server.url(), BETA, false));
            activity.recreate();
        });
        await(() -> current(PlanReviewActivity.class) == null);
        main(() -> context.startActivity(oldReport));
        await(() -> reportCreations.get() > 0);
        await(() -> current(ReportActivity.class) == null);
        assertEquals(0, server.betaReviewReads.get());
        assertEquals(0, server.betaSessionReads.get());
        assertEquals(0, server.applies.get());
        assertEquals(0, server.settings.get());
    }

    private ReportActivity startReport() throws Exception {
        ReportActivity previous = current(ReportActivity.class);
        main(() -> context.startActivity(ReportActivity.intent(context, 1).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK)));
        return focused(ReportActivity.class, previous);
    }
    private PlanReviewActivity startReview() throws Exception {
        PlanReviewActivity previous = current(PlanReviewActivity.class);
        main(() -> context.startActivity(PlanReviewActivity.intent(context, 7).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK)));
        return focused(PlanReviewActivity.class, previous);
    }
    private static <T extends Activity> T current(Class<T> type) {
        AtomicReference<T> found = new AtomicReference<>();
        main(() -> { for (Activity a : ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED))
            if (type.isInstance(a) && !a.isFinishing() && !a.isDestroyed()) found.set(type.cast(a)); });
        return found.get();
    }
    private static <T extends Activity> T focused(Class<T> type) throws Exception {
        return focused(type, null);
    }
    private static <T extends Activity> T focused(Class<T> type, Activity previous) throws Exception {
        AtomicReference<T> ready = new AtomicReference<>();
        await(() -> {
            T a = current(type);
            if (a == null || a == previous) return false;
            AtomicReference<Boolean> focus = new AtomicReference<>(false);
            main(() -> focus.set(a.hasWindowFocus()));
            if (focus.get()) ready.set(a);
            return focus.get();
        });
        return ready.get();
    }
    private static String text(Activity a, int id) {
        AtomicReference<String> out = new AtomicReference<>("");
        main(() -> out.set(((TextView) a.findViewById(id)).getText().toString())); return out.get();
    }
    private static int visibility(Activity a, int id) {
        AtomicInteger out = new AtomicInteger(); main(() -> out.set(a.findViewById(id).getVisibility())); return out.get();
    }
    private static boolean enabled(Activity a, int id) {
        AtomicReference<Boolean> out = new AtomicReference<>(false); main(() -> out.set(a.findViewById(id).isEnabled())); return out.get();
    }
    private static boolean checked(Activity a, int id) {
        AtomicReference<Boolean> out = new AtomicReference<>(false); main(() -> out.set(((MaterialSwitch) a.findViewById(id)).isChecked())); return out.get();
    }
    private static void await(BooleanSupplier condition) throws Exception {
        long deadline = SystemClock.elapsedRealtime() + 12000;
        while (!condition.getAsBoolean()) {
            if (SystemClock.elapsedRealtime() > deadline) {
                UiTestDiagnostics.capture("plan-review");
                fail("Timed out waiting for synthetic report/review UI");
            }
            SystemClock.sleep(40);
        }
        InstrumentationRegistry.getInstrumentation().waitForIdleSync();
    }
    private static void main(Runnable action) {
        if (Looper.myLooper() == Looper.getMainLooper()) action.run();
        else InstrumentationRegistry.getInstrumentation().runOnMainSync(action);
    }
    private static void finishActivities() {
        for (Stage stage : new Stage[] {Stage.RESUMED, Stage.STARTED, Stage.CREATED, Stage.PAUSED, Stage.STOPPED})
            for (Activity a : new ArrayList<>(ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(stage))) a.finish();
    }
    private void screenshot(String name) throws Exception {
        Bitmap image = InstrumentationRegistry.getInstrumentation().getUiAutomation().takeScreenshot();
        assertNotNull(image);
        File folder = context.getExternalFilesDir("photo-test-evidence"); assertNotNull(folder);
        assertTrue(folder.isDirectory() || folder.mkdirs());
        try (FileOutputStream output = new FileOutputStream(new File(folder, name + ".png"))) { assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, output)); }
        finally { image.recycle(); }
    }

    private static final class Fixture implements AutoCloseable {
        final ServerSocket listener;
        final ExecutorService threads = Executors.newCachedThreadPool();
        final AtomicReference<Throwable> failure = new AtomicReference<>();
        final AtomicInteger settings = new AtomicInteger(), applies = new AtomicInteger(), undos = new AtomicInteger(), analyses = new AtomicInteger();
        final AtomicInteger reviewReads = new AtomicInteger(), betaReviewReads = new AtomicInteger(), betaSessionReads = new AtomicInteger();
        volatile boolean closed, legacy, stale, autoApply, loseApplyReply;
        volatile boolean reviewSupported = true;
        volatile boolean enabled = true;
        volatile String phase = "confirmation_required";
        volatile CountDownLatch applyGate = new CountDownLatch(0);
        Fixture() throws IOException {
            listener = new ServerSocket(0, 20, InetAddress.getByName("127.0.0.1"));
            threads.execute(() -> { while (!closed) try { Socket peer = listener.accept(); threads.execute(() -> serve(peer)); }
                catch (IOException error) { if (!closed) failure.compareAndSet(null, error); } });
        }
        String url() { return "http://127.0.0.1:" + listener.getLocalPort(); }
        String state() {
            Map<String, Object> job = new HashMap<>();
            job.put("id", 7); job.put("brief_version", 2); job.put("status", "queued".equals(phase) ? "queued" : "ready");
            job.put("decision", phase); job.put("reason", "合成数据支持本次复核，后面还有很长的分析过程，不应该出现在报告中。");
            job.put("summary", "本次负荷偏高，先维持重量。");
            job.put("attention", "末组吃力，先不加重。");
            job.put("is_current", !stale); job.put("can_apply", !stale && "confirmation_required".equals(phase));
            job.put("can_undo", "adjusted".equals(phase));
            job.put("changes", new String[] {"周一：合成下次安排的变更"});
            Map<String, Object> body = new HashMap<>(); body.put("enabled", enabled); body.put("auto_apply", autoApply);
            body.put("conflicts", new String[0]); body.put("latest", job); return new Gson().toJson(body);
        }
        void serve(Socket peer) {
            try (peer) {
                BufferedInputStream input = new BufferedInputStream(peer.getInputStream());
                ByteArrayOutputStream header = new ByteArrayOutputStream(); int end = 0;
                while (end != 0x0d0a0d0a && header.size() < 32768) {
                    int next = input.read(); if (next < 0) throw new IOException(); header.write(next); end = (end << 8) | next;
                }
                String[] lines = header.toString(StandardCharsets.ISO_8859_1.name()).split("\r\n");
                String[] request = lines[0].split(" "); String method = request[0], path = request[1], auth = ""; int length = 0;
                for (String line : lines) {
                    if (line.toLowerCase().startsWith("content-length:")) length = Integer.parseInt(line.substring(15).trim());
                    if (line.toLowerCase().startsWith("authorization:")) auth = line.substring(14).trim();
                }
                if (length > 4096) throw new IOException();
                byte[] bytes = new byte[length];
                for (int offset = 0; offset < length;) { int n = input.read(bytes, offset, length - offset); if (n < 0) throw new IOException(); offset += n; }
                String body = new String(bytes, StandardCharsets.UTF_8), result = "{}"; int code = 200;
                if (path.startsWith("/api/coach/review")) {
                    reviewReads.incrementAndGet();
                    if (!reviewSupported) {
                        code = 404; result = "{\"detail\":\"Not Found\"}";
                    } else {
                    if (auth.equals("Bearer " + BETA)) betaReviewReads.incrementAndGet();
                    if (method.equals("PUT")) {
                        settings.incrementAndGet(); JsonObject settingsBody = JsonParser.parseString(body).getAsJsonObject();
                        enabled = settingsBody.get("enabled").getAsBoolean(); autoApply = settingsBody.get("auto_apply").getAsBoolean();
                    } else if (path.endsWith("/apply")) {
                        applies.incrementAndGet(); applyGate.await(15, TimeUnit.SECONDS); phase = "adjusted";
                        if (loseApplyReply) { loseApplyReply = false; code = 503; }
                    } else if (path.endsWith("/undo")) { undos.incrementAndGet(); phase = "undone"; }
                    else if (path.endsWith("/discard")) phase = "discarded";
                    else if (method.equals("POST")) { analyses.incrementAndGet(); phase = "queued"; }
                    result = state();
                    }
                } else if (path.startsWith("/api/sessions/")) {
                    if (auth.equals("Bearer " + BETA)) betaSessionReads.incrementAndGet();
                    if (path.endsWith("/report")) {
                        Map<String, Object> report = new HashMap<>(); report.put("status", "ready");
                        report.put("content", legacy ? "旧版报告照常显示。" : "**本次情况**\n合成训练已完成。\n\n**需要注意**\n关注记录完整度。\n\n**计划复核**\n有调整建议，待你确认。");
                        if (!legacy) { report.put("details", "合成详细事实：60kg×8，共三组。"); report.put("coach_job_id", 7); report.put("review", JsonParser.parseString(state()).getAsJsonObject().get("latest")); }
                        result = new Gson().toJson(report);
                    } else result = "{\"id\":1,\"title\":\"合成训练\",\"date\":\"2026-12-06\",\"status\":\"done\",\"minutes\":30,\"exercises\":[]}";
                } else if (path.startsWith("/api/app/latest")) result = "{\"version_code\":0}";
                else if (path.equals("/api/today")) result = "{\"has_program\":false,\"session\":null,\"week\":[]}";
                else if (path.equals("/api/program")) result = "{\"program\":null,\"week\":[]}";
                else if (path.equals("/api/strength") || path.startsWith("/api/chat/")) result = "[]";
                byte[] output = result.getBytes(StandardCharsets.UTF_8);
                peer.getOutputStream().write(("HTTP/1.1 " + code + " OK\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: " + output.length + "\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                peer.getOutputStream().write(output); peer.getOutputStream().flush();
            } catch (IOException ignored) { /* Account changes cancel old fixture requests. */ }
            catch (Throwable error) { if (!closed) failure.compareAndSet(null, error); }
        }
        @Override public void close() throws Exception { closed = true; listener.close(); threads.shutdownNow(); threads.awaitTermination(2, TimeUnit.SECONDS); }
    }
}
