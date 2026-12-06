package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Bitmap;
import android.os.ParcelFileDescriptor;

import androidx.test.platform.app.InstrumentationRegistry;

import java.io.File;
import java.io.FileOutputStream;

/** First-failure snapshots from a disposable synthetic device, before teardown hides the UI. */
final class UiTestDiagnostics {
    private UiTestDiagnostics() { }

    static void capture(String scope) {
        try {
            Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
            File directory = context.getExternalFilesDir("photo-test-evidence");
            if (directory == null || (!directory.isDirectory() && !directory.mkdirs())) return;
            File marker = new File(directory, scope + "-first-failure-window.txt");
            if (marker.exists()) return;
            shell(marker, "dumpsys window");
            shell(new File(directory, scope + "-first-failure-activity.txt"), "dumpsys activity activities");
            shell(new File(directory, scope + "-first-failure-power.txt"), "dumpsys power");
            Bitmap bitmap = InstrumentationRegistry.getInstrumentation().getUiAutomation().takeScreenshot();
            if (bitmap != null) {
                try (FileOutputStream out = new FileOutputStream(new File(directory, scope + "-first-failure.png"))) {
                    bitmap.compress(Bitmap.CompressFormat.PNG, 100, out);
                } finally { bitmap.recycle(); }
            }
        } catch (Exception ignored) {
            // The original assertion still fails; diagnostic trouble must never hide it.
        }
    }

    private static void shell(File target, String command) throws Exception {
        try (ParcelFileDescriptor.AutoCloseInputStream in = new ParcelFileDescriptor.AutoCloseInputStream(
                InstrumentationRegistry.getInstrumentation().getUiAutomation().executeShellCommand(command));
             FileOutputStream out = new FileOutputStream(target)) {
            byte[] buffer = new byte[8192];
            int count, remaining = 1024 * 1024;
            while (remaining > 0 && (count = in.read(buffer, 0, Math.min(buffer.length, remaining))) != -1) {
                out.write(buffer, 0, count);
                remaining -= count;
            }
        }
    }
}
