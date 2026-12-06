package com.example.evolve.timer;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import android.app.AlarmManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.ParcelFileDescriptor;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.nio.charset.StandardCharsets;

/** Run on an isolated test device. No server connection or workout records are used. */
@RunWith(AndroidJUnit4.class)
public class RestAlarmInstrumentedTest {
    private Context context;
    private AlarmManager alarms;
    private PowerManager power;
    private boolean leaveArmedForHost;

    @Before public void setUp() throws Exception {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        alarms = context.getSystemService(AlarmManager.class);
        power = context.getSystemService(PowerManager.class);
        shell("dumpsys deviceidle unforce");
        shell("input keyevent KEYCODE_WAKEUP");
        main(() -> {
            WorkoutTimer.get().skipRest(context);
            RestAlarm.sync(context, false, 0, "");
        });
        InstrumentationRegistry.getInstrumentation().waitForIdleSync();
        if (Build.VERSION.SDK_INT >= 31) {
            boolean expected = Boolean.parseBoolean(InstrumentationRegistry.getArguments()
                    .getString("expectExact", "true"));
            assertEquals(expected, alarms.canScheduleExactAlarms());
        }
    }

    @After public void tearDown() throws Exception {
        if (leaveArmedForHost) return;
        main(() -> {
            WorkoutTimer.get().skipRest(context);
            RestAlarm.sync(context, false, 0, "");
        });
        shell("dumpsys deviceidle unforce");
        shell("dumpsys battery reset");
        shell("input keyevent KEYCODE_WAKEUP");
    }

    @Test public void registersAndCancelsSystemAlarmClock() {
        long deadline = arm(60_000);
        AlarmManager.AlarmClockInfo info = alarms.getNextAlarmClock();
        assertNotNull(info);
        assertNotNull(info.getShowIntent());
        assertTrue(Math.abs(info.getTriggerTime() - RestDeadline.alarmClockTime(deadline,
                SystemClock.elapsedRealtime(), System.currentTimeMillis())) < 500);
        main(() -> RestAlarm.sync(context, false, 0, ""));
        assertNull(alarms.getNextAlarmClock());
    }

    @Test public void immediatelySkippingANewRestDoesNotLeaveAStartingForegroundService() throws Exception {
        main(() -> {
            WorkoutTimer.get().startRest(context, 60, "synthetic next set");
            WorkoutTimer.get().skipRest(context);
        });
        InstrumentationRegistry.getInstrumentation().waitForIdleSync();
        Thread.sleep(1000);
        assertEquals(WorkoutTimer.Mode.IDLE, WorkoutTimer.get().mode());
        assertFalse(TimerService.isRunning());
        assertNull(alarms.getNextAlarmClock());
    }

    @Test public void deliversScreenOffWithoutTimerService() throws Exception {
        long deadline = arm(7000);
        assertFalse(TimerService.isRunning());
        screenOff(false);
        awaitDelivery(deadline);
        assertFalse("The reminder must not require an interactive screen", power.isInteractive());
        assertTrue(prefs().getBoolean("delivered_by_alarm", false));
        String locks = shell("dumpsys power");
        assertTrue("Alert wake lock must cover asynchronous vibration", locks.contains("Evolve:restAlert"));
    }

    @Test public void consecutiveRestsDeliverAcrossForcedDoze() throws Exception {
        for (int rest = 0; rest < 2; rest++) {
            screenOff(true);
            String idle = shell("dumpsys deviceidle");
            assertTrue("Forced Doze was not entered", idle.contains("mForceIdle=true"));
            assertTrue("Deep-idle state was not reached", idle.contains("mState=IDLE"));
            Log.i("EvolveRestTest", "deep idle confirmed before rest=" + rest);
            // A nearby alarm-clock event can immediately leave Doze. Enter idle first, then arm it.
            long deadline = arm(8000);
            awaitDelivery(deadline);
            assertTrue(prefs().getBoolean("delivered_by_alarm", false));
            assertFalse(power.isInteractive());
            Log.i("EvolveRestTest", "consecutive rest=" + rest + " delivered screenOff=true");
        }
    }

    @Test public void extensionRejectsOldDeliveryAndSkipCancelsAlarm() throws Exception {
        long oldDeadline = arm(7000);
        long oldGeneration = prefs().getLong("generation", -1);
        main(() -> RestAlarm.sync(context, true, oldDeadline + 7000, "synthetic next set"));
        screenOff(true);
        awaitTime(oldDeadline + 300);
        main(() -> RestAlarm.deliver(context, oldGeneration));
        assertEquals("ARMED", prefs().getString("state", ""));
        main(() -> RestAlarm.sync(context, false, 0, ""));
        assertNull(alarms.getNextAlarmClock());
        awaitTime(oldDeadline + 7500);
        assertEquals("IDLE", prefs().getString("state", ""));
    }

    @Test public void timeAndPackageChangesRearmTheSameMonotonicDeadline() throws Exception {
        long deadline = arm(60_000);
        long generation = prefs().getLong("generation", -1);
        for (String action : new String[]{Intent.ACTION_TIME_CHANGED, Intent.ACTION_MY_PACKAGE_REPLACED}) {
            main(() -> new RestAlarmReceiver().onReceive(context, new Intent(action)));
        }
        AlarmManager.AlarmClockInfo info = alarms.getNextAlarmClock();
        assertNotNull(info);
        assertEquals(generation, prefs().getLong("generation", -1));
        assertEquals(deadline, prefs().getLong("end_at", -1));
        assertTrue(Math.abs(info.getTriggerTime() - RestDeadline.alarmClockTime(deadline,
                SystemClock.elapsedRealtime(), System.currentTimeMillis())) < 500);
    }

    /** Host can leave the timer armed, kill the process and observe delivery while still locked. */
    @Test public void normalEntryPersistsTimerForProcessRecovery() {
        int seconds = Integer.parseInt(InstrumentationRegistry.getArguments().getString("restSeconds", "30"));
        main(() -> WorkoutTimer.get().startRest(context, seconds, "synthetic next set"));
        assertEquals("ARMED", prefs().getString("state", ""));
        assertEquals("REST", context.getSharedPreferences("workout_timer", Context.MODE_PRIVATE)
                .getString("mode", ""));
        leaveArmedForHost = "true".equals(InstrumentationRegistry.getArguments().getString("hostProcessDeath"));
        Log.i("EvolveRestTest", "host handoff deadline=" + prefs().getLong("end_at", -1)
                + " generation=" + prefs().getLong("generation", -1));
    }

    private long arm(long duration) {
        long deadline = SystemClock.elapsedRealtime() + duration;
        main(() -> RestAlarm.sync(context, true, deadline, "synthetic next set"));
        return deadline;
    }

    private SharedPreferences prefs() { return context.getSharedPreferences("rest_alarm", Context.MODE_PRIVATE); }

    private void screenOff(boolean doze) throws Exception {
        shell("dumpsys battery unplug");
        shell("input keyevent KEYCODE_SLEEP");
        assertFalse(power.isInteractive());
        if (doze) shell("dumpsys deviceidle force-idle");
    }

    private void awaitDelivery(long deadline) throws Exception {
        long timeout = deadline + 4000;
        long generation = prefs().getLong("generation", -1);
        while (SystemClock.elapsedRealtime() < timeout && (!"CONSUMED".equals(prefs().getString("state", ""))
                || prefs().getLong("delivered_generation", -2) != generation)) {
            Thread.sleep(100);
        }
        assertEquals("CONSUMED", prefs().getString("state", ""));
        assertEquals(generation, prefs().getLong("delivered_generation", -2));
        long late = prefs().getLong("delivered_late_ms", Long.MAX_VALUE);
        assertTrue("Alarm delivered late by " + late + " ms", late >= 0 && late < 2000);
        Log.i("EvolveRestTest", "delivered lateMs=" + late + " screenOff=" + !power.isInteractive());
        // Instrumentation can terminate the process at test completion. Let the 480 ms effect finish first.
        Thread.sleep(650);
    }

    private void awaitTime(long deadline) throws Exception {
        while (SystemClock.elapsedRealtime() < deadline) Thread.sleep(100);
    }

    private void main(Runnable action) {
        InstrumentationRegistry.getInstrumentation().runOnMainSync(action);
    }

    private String shell(String command) throws Exception {
        try (ParcelFileDescriptor descriptor = InstrumentationRegistry.getInstrumentation()
                .getUiAutomation().executeShellCommand(command);
             FileInputStream input = new FileInputStream(descriptor.getFileDescriptor());
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int length;
            while ((length = input.read(buffer)) != -1) output.write(buffer, 0, length);
            return output.toString(StandardCharsets.UTF_8.name());
        }
    }
}
