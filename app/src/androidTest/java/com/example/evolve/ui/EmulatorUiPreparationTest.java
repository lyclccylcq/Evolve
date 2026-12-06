package com.example.evolve.ui;

import static org.junit.Assert.*;

import android.accessibilityservice.AccessibilityServiceInfo;
import android.app.UiAutomation;
import android.content.Context;
import android.graphics.Rect;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Host-guarded startup fixture, reported separately from all 30 business cases. */
@RunWith(AndroidJUnit4.class)
public class EmulatorUiPreparationTest {
    private static final String WAIT = "android:id/aerr_wait";

    @Test public void acknowledgeOnlyCurrentSystemUiStartupAnr() throws Exception {
        String operation = InstrumentationRegistry.getArguments().getString("evolve_ui_prepare_id", "");
        assertTrue("Use the guarded host verifier; a startup nonce is required", operation.matches("[0-9a-f]{32}"));
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        File directory = context.getExternalFilesDir("photo-test-evidence");
        assertNotNull(directory);
        assertTrue(directory.isDirectory() || directory.mkdirs());
        JSONObject receipt = new JSONObject().put("operation_id", operation).put("process", "com.android.systemui")
                .put("resource_id", WAIT).put("action_count", 0).put("completed", false);
        long actionDeadline = SystemClock.elapsedRealtime() + 15000;
        try {
            UiAutomation ui = InstrumentationRegistry.getInstrumentation().getUiAutomation();
            assertNotNull(ui);
            UiTestDiagnostics.capture("startup-" + operation);
            String before = focus(ui);
            receipt.put("focus_before", before);
            if (!systemUiAnr(before)) {
                assertFalse("Another process ANR must not be acknowledged", before.contains("Application Not Responding:"));
                receipt.put("completed", true).put("reason", "already_clear");
                return;
            }
            AccessibilityServiceInfo info = ui.getServiceInfo();
            assertNotNull(info);
            info.flags |= AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS
                    | AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS
                    | AccessibilityServiceInfo.FLAG_INCLUDE_NOT_IMPORTANT_VIEWS;
            ui.setServiceInfo(info);
            Set<AccessibilityNodeInfo> controls = new HashSet<>();
            StringBuilder observed = new StringBuilder();
            long deadline = Math.min(actionDeadline, SystemClock.elapsedRealtime() + 12000);
            do {
                controls.clear();
                collect(controls, ui.getRootInActiveWindow());
                List<AccessibilityWindowInfo> windows = ui.getWindows();
                if (windows != null) for (AccessibilityWindowInfo window : windows) {
                    if (observed.length() < 16384) observed.append("type=").append(window.getType())
                            .append(" focused=").append(window.isFocused()).append(" active=").append(window.isActive()).append('\n');
                    if (window.isFocused() || window.isActive()) collect(controls, window.getRoot());
                }
                if (!controls.isEmpty()) break;
                SystemClock.sleep(100);
            } while (SystemClock.elapsedRealtime() < deadline);
            receipt.put("candidate_count", controls.size()).put("window_observations", observed.toString());
            assertEquals("Exactly one visible enabled system Wait control is required", 1, controls.size());
            AccessibilityNodeInfo control = controls.iterator().next();
            assertEquals("android", String.valueOf(control.getPackageName()));
            assertEquals(WAIT, control.getViewIdResourceName());
            assertTrue(control.isClickable() && control.isEnabled() && control.isVisibleToUser());
            Rect bounds = new Rect(); control.getBoundsInScreen(bounds);
            receipt.put("node_package", String.valueOf(control.getPackageName())).put("bounds", bounds.flattenToString());
            String checked = focus(ui);
            receipt.put("focus_checked", checked);
            if (!before.equals(checked)) {
                assertFalse("Changed ANR focus must not be acknowledged", checked.contains("Application Not Responding:"));
                receipt.put("completed", true).put("reason", "cleared_before_action");
                return;
            }
            assertTrue("Startup control action deadline exceeded", SystemClock.elapsedRealtime() < actionDeadline);
            receipt.put("action_attempted", true);
            assertTrue("System Wait action was rejected", control.performAction(AccessibilityNodeInfo.ACTION_CLICK));
            receipt.put("action_count", 1).put("completed", true).put("reason", "systemui_wait");
        } finally {
            File target = new File(directory, "startup-ui-action-" + operation + ".json");
            try (FileOutputStream out = new FileOutputStream(target)) {
                out.write(receipt.toString().getBytes(StandardCharsets.UTF_8));
            }
        }
    }

    private static void collect(Set<AccessibilityNodeInfo> controls, AccessibilityNodeInfo root) {
        if (root == null) return;
        List<AccessibilityNodeInfo> matches = root.findAccessibilityNodeInfosByViewId(WAIT);
        if (matches != null) for (AccessibilityNodeInfo node : matches) {
            if ("android".equals(String.valueOf(node.getPackageName())) && WAIT.equals(node.getViewIdResourceName())
                    && node.isEnabled() && node.isClickable() && node.isVisibleToUser()) controls.add(node);
        }
    }

    private static boolean systemUiAnr(String focus) {
        return focus.matches("Window\\{[^}\\n]* Application Not Responding: com\\.android\\.systemui\\}");
    }

    private static String focus(UiAutomation ui) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (ParcelFileDescriptor.AutoCloseInputStream in = new ParcelFileDescriptor.AutoCloseInputStream(
                ui.executeShellCommand("dumpsys window"))) {
            byte[] buffer = new byte[8192]; int count, remaining = 1024 * 1024;
            while (remaining > 0 && (count = in.read(buffer, 0, Math.min(buffer.length, remaining))) != -1) {
                out.write(buffer, 0, count); remaining -= count;
            }
        }
        String text = out.toString(StandardCharsets.UTF_8.name());
        int display = text.indexOf("WINDOW MANAGER DISPLAY CONTENTS");
        if (display >= 0) {
            text = text.substring(display);
            int next = text.indexOf("\nWINDOW MANAGER ");
            if (next >= 0) text = text.substring(0, next);
        } else if (text.contains("WINDOW MANAGER ")) return "unknown";
        Matcher match = Pattern.compile("(?m)^\\s*mCurrentFocus=(.+)$").matcher(text);
        return match.find() ? match.group(1).trim() : "unknown";
    }
}
