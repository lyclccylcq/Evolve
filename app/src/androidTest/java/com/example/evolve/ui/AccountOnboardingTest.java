package com.example.evolve.ui;

import static androidx.test.espresso.Espresso.onView;
import static androidx.test.espresso.action.ViewActions.click;
import static androidx.test.espresso.assertion.ViewAssertions.matches;
import static androidx.test.espresso.matcher.ViewMatchers.isEnabled;
import static androidx.test.espresso.matcher.ViewMatchers.withId;
import static androidx.test.espresso.matcher.RootMatchers.isDialog;
import static org.hamcrest.CoreMatchers.not;
import static org.junit.Assert.*;

import android.app.Activity;
import android.app.AlarmManager;
import android.app.Application;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;
import android.os.Looper;
import android.widget.EditText;
import android.widget.TextView;

import androidx.appcompat.app.AppCompatActivity;
import androidx.lifecycle.SavedStateHandle;
import androidx.lifecycle.ViewModelProvider;
import androidx.recyclerview.widget.RecyclerView;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry;
import androidx.test.runner.lifecycle.Stage;

import com.example.evolve.R;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Prefs;
import com.example.evolve.timer.WorkoutTimer;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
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
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;

import retrofit2.Response;

/** Isolated device only. All credentials, accounts and HTTP responses below are synthetic. */
@RunWith(AndroidJUnit4.class)
public class AccountOnboardingTest {
    private Context context;
    private Fixture server;
    private static final String ALPHA = "synthetic-alpha";
    private static final String BETA = "synthetic-beta";
    private static final String JOINED = "synthetic-joined";

    @Before public void setUp() throws Exception {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        server = new Fixture();
        main(() -> {
            finishActivities();
            context.getSharedPreferences("evolve_auth", Context.MODE_PRIVATE).edit().clear().commit();
            context.getSharedPreferences("evolve", Context.MODE_PRIVATE).edit().clear().commit();
            Prefs.save(context, server.url(), "");
            AccountSession.signOut(context);
        });
    }

    @After public void tearDown() throws Exception {
        server.joinGate.countDown();
        server.profileGate.countDown();
        main(() -> { finishActivities(); AccountSession.signOut(context); });
        server.close();
        assertNull("Unexpected local fixture failure", server.failure.get());
    }

    @Test public void signedOutEntryShowsWelcomeWithoutProtectedRequests() throws Exception {
        start(MainActivity.class);
        WelcomeActivity welcome = activity(WelcomeActivity.class);
        main(() -> {
            assertNotNull(welcome.findViewById(R.id.join_mode));
            assertNotNull(welcome.findViewById(R.id.login_mode));
            assertTrue(welcome.findViewById(R.id.submit_button).isEnabled());
        });
        SystemClock.sleep(250);
        assertEquals(0, server.protectedCalls.get());
    }

    @Test public void invalidLoginPreservesSessionThenValidLoginRestoresOriginalAccount() throws Exception {
        account(ALPHA, false);
        WelcomeActivity welcome = welcome(true);
        main(() -> {
            ((EditText) welcome.findViewById(R.id.token_input)).setText("wrong-synthetic-token");
            welcome.findViewById(R.id.submit_button).performClick();
        });
        await(() -> model(welcome).error != null);
        assertEquals(ALPHA, Prefs.token(context));
        assertEquals(0, server.joins.get());
        main(() -> {
            ((EditText) welcome.findViewById(R.id.token_input)).setText(ALPHA);
            welcome.findViewById(R.id.submit_button).performClick();
        });
        activity(MainActivity.class);
        assertEquals("alpha goal", ApiClient.get(context).profile().execute().body().get("goal"));
        assertEquals(0, server.joins.get());
        assertFalse(Prefs.quickStartPending(context));
    }

    @Test public void signOutRequiresAcknowledgementAndOriginalTokenRestoresServerData() throws Exception {
        account(ALPHA, false);
        start(SettingsActivity.class);
        SettingsActivity settings = activity(SettingsActivity.class);
        main(() -> {
            WorkoutTimer.get().startRest(context, 60, "synthetic rest");
            settings.findViewById(R.id.sign_out_button).performClick();
        });
        onView(withId(android.R.id.button1)).inRoot(isDialog()).check(matches(not(isEnabled())));
        onView(withId(R.id.saved_token_check)).inRoot(isDialog()).perform(click());
        onView(withId(android.R.id.button1)).inRoot(isDialog()).perform(click());
        WelcomeActivity welcome = activity(WelcomeActivity.class);
        assertTrue(model(welcome).login);
        assertTrue(Prefs.isSignedOut(context));
        assertEquals("", Prefs.token(context));
        assertFalse(ApiClient.isConfigured(context));
        main(() -> {
            assertEquals(WorkoutTimer.Mode.IDLE, WorkoutTimer.get().mode());
            assertNull(context.getSystemService(AlarmManager.class).getNextAlarmClock());
            ((EditText) welcome.findViewById(R.id.token_input)).setText(ALPHA);
            welcome.findViewById(R.id.submit_button).performClick();
        });
        activity(MainActivity.class);
        assertEquals("alpha goal", ApiClient.get(context).profile().execute().body().get("goal"));
        assertEquals(0, server.deletes.get());
        assertEquals(0, server.joins.get());
    }

    @Test public void signupSurvivesRotationWithoutCreatingAnotherAccountAndOpensGuide() throws Exception {
        server.joinGate = new CountDownLatch(1);
        WelcomeActivity first = welcome(false);
        fillInvite(first, "GOOD-CODE");
        main(() -> {
            first.findViewById(R.id.submit_button).performClick();
            first.findViewById(R.id.submit_button).performClick();
        });
        await(() -> server.joins.get() == 1);
        main(first::recreate);
        await(() -> current(WelcomeActivity.class) != null && current(WelcomeActivity.class) != first);
        WelcomeActivity rotated = activity(WelcomeActivity.class);
        main(() -> {
            assertTrue(model(rotated).busy);
            assertFalse(rotated.findViewById(R.id.submit_button).isEnabled());
            assertEquals("Synthetic Friend", ((EditText) rotated.findViewById(R.id.name_input)).getText().toString());
        });
        server.joinGate.countDown();
        QuickStartActivity guide = activity(QuickStartActivity.class);
        assertEquals(1, server.joins.get());
        assertEquals(JOINED, Prefs.token(context));
        assertTrue(Prefs.quickStartPending(context));
        main(() -> {
            guide.findViewById(R.id.copy_token).performClick();
            ClipboardManager clipboard = context.getSystemService(ClipboardManager.class);
            assertEquals(JOINED, clipboard.getPrimaryClip().getItemAt(0).coerceToText(context).toString());
        });
    }

    @Test public void expiredInviteStaysOnFormAndCanBeCorrected() throws Exception {
        WelcomeActivity welcome = welcome(false);
        fillInvite(welcome, "BAD-CODE");
        main(() -> welcome.findViewById(R.id.submit_button).performClick());
        await(() -> model(welcome).error != null);
        assertTrue(model(welcome).error.contains("过期"));
        assertEquals("", Prefs.token(context));
        fillInvite(welcome, "GOOD-CODE");
        main(() -> welcome.findViewById(R.id.submit_button).performClick());
        activity(QuickStartActivity.class);
        assertEquals(2, server.joins.get());
        assertEquals(JOINED, Prefs.token(context));
    }

    @Test public void guideButtonsOpenActualProfileEquipmentCoachAndTodayPages() throws Exception {
        int[] buttons = {R.id.profile_button, R.id.equipment_button, R.id.coach_button, R.id.start_button};
        String[] tags = {"profile", "profile", "coach", "today"};
        for (int i = 0; i < buttons.length; i++) {
            account(ALPHA, true);
            start(QuickStartActivity.class);
            QuickStartActivity guide = activity(QuickStartActivity.class);
            int button = buttons[i];
            main(() -> guide.findViewById(button).performClick());
            MainActivity home = activity(MainActivity.class);
            String tag = tags[i];
            main(() -> {
                assertFalse(home.getSupportFragmentManager().findFragmentByTag(tag).isHidden());
                if (button == R.id.equipment_button) {
                    assertTrue(((com.google.android.material.chip.Chip) home.findViewById(R.id.chip_gear)).isChecked());
                }
            });
            assertFalse(Prefs.quickStartPending(context));
        }
        start(SettingsActivity.class);
        SettingsActivity settings = activity(SettingsActivity.class);
        main(() -> settings.findViewById(R.id.guide_button).performClick());
        activity(QuickStartActivity.class);
    }

    @Test public void callbacksFromPreviousAccountCannotRenderIntoCurrentAccount() throws Exception {
        account(ALPHA, false);
        WelcomeActivity owner = welcome(true);
        AtomicInteger applied = new AtomicInteger();
        main(() -> {
            ApiCallback<Map<String, String>> callback = new ApiCallback<Map<String, String>>(owner) {
                @Override public void onSuccess(Map<String, String> value) { applied.incrementAndGet(); }
            };
            assertTrue(AccountSession.accept(context, server.url(), BETA, false));
            callback.onResponse(null, Response.success(new HashMap<>()));
        });
        assertEquals(0, applied.get());
        assertEquals(BETA, Prefs.token(context));
    }

    @Test public void leavingSettingsCancelsValidationAndKeepsOriginalAccount() throws Exception {
        account(ALPHA, false);
        server.profileGate = new CountDownLatch(1);
        start(SettingsActivity.class);
        SettingsActivity settings = activity(SettingsActivity.class);
        main(() -> {
            ((EditText) settings.findViewById(R.id.token_input)).setText(BETA);
            settings.findViewById(R.id.save_button).performClick();
            assertFalse(settings.findViewById(R.id.join_button).isEnabled());
        });
        await(() -> server.betaProfiles.get() == 1);
        main(() -> settings.startActivity(new Intent(context, WelcomeActivity.class)));
        activity(WelcomeActivity.class);
        server.profileGate.countDown();
        SystemClock.sleep(350);
        assertEquals(ALPHA, Prefs.token(context));
        assertNotNull(current(WelcomeActivity.class));
    }

    @Test public void pendingEquipmentSelectionNeverSavesToNextAccount() throws Exception {
        account(ALPHA, false);
        start(new Intent(context, MainActivity.class).putExtra(MainActivity.EXTRA_TAB, MainActivity.TAB_PROFILE)
                .putExtra(MainActivity.EXTRA_EQUIPMENT, true));
        MainActivity home = activity(MainActivity.class);
        await(() -> {
            AtomicReference<Boolean> ready = new AtomicReference<>(false);
            main(() -> ready.set(((RecyclerView) home.findViewById(R.id.gear_list)).findViewHolderForAdapterPosition(1) != null));
            return ready.get();
        });
        main(() -> {
            RecyclerView list = home.findViewById(R.id.gear_list);
            list.findViewHolderForAdapterPosition(1).itemView.performClick();
            assertTrue(AccountSession.accept(context, server.url(), BETA, false));
            AccountSession.openHome(home, MainActivity.TAB_TODAY, false);
        });
        activity(MainActivity.class);
        SystemClock.sleep(900);
        assertEquals(0, server.betaEquipmentWrites.get());
    }

    @Test public void processRestorationOfPendingSignupOffersRecoveryWithoutRetry() {
        main(() -> {
            SavedStateHandle state = new SavedStateHandle();
            state.set("joining", true);
            WelcomeViewModel restored = new WelcomeViewModel((Application) context.getApplicationContext(), state);
            assertTrue(restored.login);
            assertFalse(restored.busy);
            assertTrue(restored.error.contains("恢复"));
        });
        assertEquals(0, server.joins.get());
    }

    @Test public void legacyAccountKeepsItsCredentialAndSkipsFirstUseGuide() throws Exception {
        main(() -> {
            context.getSharedPreferences("evolve_auth", Context.MODE_PRIVATE).edit().clear().commit();
            context.getSharedPreferences("evolve", Context.MODE_PRIVATE).edit()
                    .putString("server_url", server.url()).putString("token", ALPHA).commit();
        });
        start(MainActivity.class);
        activity(MainActivity.class);
        assertEquals(ALPHA, Prefs.token(context));
        assertFalse(Prefs.quickStartPending(context));
        assertEquals(0, server.joins.get());
        main(() -> {
            assertTrue(Prefs.save(context, server.url(), ALPHA));
            assertEquals(server.url(), context.getSharedPreferences("evolve", Context.MODE_PRIVATE).getString("server_url", ""));
            assertFalse(context.getSharedPreferences("evolve", Context.MODE_PRIVATE).contains("token"));
        });
    }

    private void account(String token, boolean guide) {
        main(() -> assertTrue(AccountSession.accept(context, server.url(), token, guide)));
    }

    private WelcomeActivity welcome(boolean login) throws Exception {
        start(new Intent(context, WelcomeActivity.class).putExtra(WelcomeActivity.EXTRA_LOGIN, login));
        return activity(WelcomeActivity.class);
    }

    private void fillInvite(WelcomeActivity welcome, String code) {
        main(() -> {
            ((EditText) welcome.findViewById(R.id.name_input)).setText("Synthetic Friend");
            ((EditText) welcome.findViewById(R.id.code_input)).setText(code);
        });
    }

    private WelcomeViewModel model(WelcomeActivity activity) {
        AtomicReference<WelcomeViewModel> value = new AtomicReference<>();
        main(() -> value.set(new ViewModelProvider(activity).get(WelcomeViewModel.class)));
        return value.get();
    }

    private void start(Class<? extends Activity> type) { start(new Intent(context, type)); }
    private void start(Intent intent) {
        main(() -> context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK)));
    }
    private static <T extends Activity> T current(Class<T> type) {
        AtomicReference<T> found = new AtomicReference<>();
        main(() -> {
            for (Activity a : ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)) {
                if (type.isInstance(a) && !a.isFinishing() && !a.isDestroyed()) found.set(type.cast(a));
            }
        });
        return found.get();
    }
    private static <T extends Activity> T activity(Class<T> type) throws Exception {
        AtomicReference<T> ready = new AtomicReference<>();
        await(() -> {
            T candidate = current(type);
            if (!focused(candidate)) return false;
            ready.set(candidate);
            return true;
        });
        UiTestDiagnostics.captureReady("account");
        return ready.get();
    }
    private static boolean focused(Activity activity) {
        AtomicBoolean ready = new AtomicBoolean();
        main(() -> ready.set(activity != null && !activity.isFinishing()
                && !activity.isDestroyed() && activity.hasWindowFocus()));
        return ready.get();
    }
    private static void main(Runnable work) {
        if (Looper.myLooper() == Looper.getMainLooper()) work.run();
        else InstrumentationRegistry.getInstrumentation().runOnMainSync(work);
    }
    private static void await(BooleanSupplier condition) throws Exception {
        long deadline = SystemClock.elapsedRealtime() + 9000;
        while (!condition.getAsBoolean()) {
            if (SystemClock.elapsedRealtime() > deadline) { UiTestDiagnostics.capture("account"); fail("Timed out waiting for synthetic account UI"); }
            SystemClock.sleep(40);
        }
        InstrumentationRegistry.getInstrumentation().waitForIdleSync();
    }
    private static void finishActivities() {
        for (Stage stage : new Stage[]{Stage.RESUMED, Stage.STARTED, Stage.CREATED, Stage.PAUSED, Stage.STOPPED}) {
            for (Activity activity : new ArrayList<>(ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(stage))) activity.finish();
        }
    }

    private static final class Fixture implements AutoCloseable {
        final ServerSocket listener;
        final ExecutorService threads = Executors.newCachedThreadPool();
        final AtomicInteger joins = new AtomicInteger();
        final AtomicInteger protectedCalls = new AtomicInteger();
        final AtomicInteger deletes = new AtomicInteger();
        final AtomicInteger betaEquipmentWrites = new AtomicInteger();
        final AtomicInteger betaProfiles = new AtomicInteger();
        final AtomicReference<Throwable> failure = new AtomicReference<>();
        volatile CountDownLatch joinGate = new CountDownLatch(0);
        volatile CountDownLatch profileGate = new CountDownLatch(0);
        volatile boolean closed;
        Fixture() throws IOException {
            listener = new ServerSocket(0, 20, InetAddress.getByName("127.0.0.1"));
            threads.execute(() -> {
                while (!closed) {
                    try { Socket socket = listener.accept(); threads.execute(() -> serve(socket)); }
                    catch (IOException e) { if (!closed) failure.compareAndSet(null, e); }
                }
            });
        }
        String url() { return "http://127.0.0.1:" + listener.getLocalPort(); }
        void serve(Socket socket) {
            try (Socket peer = socket) {
                peer.setSoTimeout(6000);
                BufferedInputStream input = new BufferedInputStream(peer.getInputStream());
                ByteArrayOutputStream header = new ByteArrayOutputStream();
                int b; String text;
                do {
                    b = input.read(); if (b < 0) return; header.write(b);
                    text = header.toString("ISO-8859-1");
                } while (!text.endsWith("\r\n\r\n") && header.size() < 65536);
                String[] first = text.split("\r\n", 2)[0].split(" ");
                String method = first[0], path = first[1], auth = "";
                int size = 0;
                for (String line : text.split("\r\n")) {
                    if (line.toLowerCase().startsWith("authorization:")) auth = line.substring(14).trim();
                    if (line.toLowerCase().startsWith("content-length:")) size = Integer.parseInt(line.substring(15).trim());
                }
                byte[] body = new byte[size];
                for (int offset = 0; offset < size;) {
                    int read = input.read(body, offset, size - offset); if (read < 0) throw new IOException("Incomplete fixture body"); offset += read;
                }
                int status = 200;
                String result;
                if (path.equals("/api/app/latest")) result = "{\"version_code\":0}";
                else if (path.equals("/api/join")) {
                    joins.incrementAndGet();
                    joinGate.await(6, TimeUnit.SECONDS);
                    if (new String(body, StandardCharsets.UTF_8).contains("BAD-CODE")) {
                        status = 400; result = "{\"detail\":\"邀请码已过期\"}";
                    } else result = "{\"token\":\"" + JOINED + "\"}";
                } else {
                    protectedCalls.incrementAndGet();
                    boolean alpha = auth.equals("Bearer " + ALPHA), beta = auth.equals("Bearer " + BETA);
                    boolean joined = auth.equals("Bearer " + JOINED);
                    if (method.equals("DELETE")) deletes.incrementAndGet();
                    if (!alpha && !beta && !joined) { status = 401; result = "{\"detail\":\"token 错误\"}"; }
                    else if (path.equals("/api/profile")) {
                        if (beta) { betaProfiles.incrementAndGet(); profileGate.await(6, TimeUnit.SECONDS); }
                        result = joined ? "{}" : "{\"goal\":\"" + (alpha ? "alpha goal" : "beta goal") + "\"}";
                    }
                    else if (path.equals("/api/today")) result = "{\"date\":\"2026-12-05\",\"has_program\":false,\"week\":[],\"session\":null,\"plan_day\":null}";
                    else if (path.equals("/api/equipment")) {
                        if (method.equals("PUT") && beta) betaEquipmentWrites.incrementAndGet();
                        result = "{\"categories\":[{\"name\":\"Synthetic equipment\",\"items\":[{\"id\":\"dumbbell\",\"name\":\"Synthetic dumbbell\"}]}],\"presets\":[],\"selected\":[]}";
                    } else if (path.equals("/api/program")) result = "{\"program\":null,\"week\":[]}";
                    else if (path.startsWith("/api/strength") || path.startsWith("/api/chat/") || path.startsWith("/api/reports")) result = "[]";
                    else if (path.startsWith("/api/diet")) result = "{\"date\":\"2026-12-05\",\"plan\":null,\"meals\":[],\"totals\":{}}";
                    else { status = 400; result = "{\"detail\":\"Outside synthetic fixture\"}"; }
                }
                byte[] output = result.getBytes(StandardCharsets.UTF_8);
                peer.getOutputStream().write(("HTTP/1.1 " + status + " OK\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: "
                        + output.length + "\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                peer.getOutputStream().write(output);
                peer.getOutputStream().flush();
            } catch (IOException e) {
                // Session switches cancel old HTTP sockets. The client assertions verify the behavior.
            } catch (Exception e) { if (!closed) failure.compareAndSet(null, e); }
        }
        @Override public void close() throws Exception {
            closed = true;
            listener.close();
            threads.shutdownNow();
            threads.awaitTermination(2, TimeUnit.SECONDS);
        }
    }
}
