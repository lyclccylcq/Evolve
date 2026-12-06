package com.example.evolve.ui;

import static org.junit.Assert.*;
import static androidx.test.espresso.Espresso.onView;
import static androidx.test.espresso.matcher.RootMatchers.isDialog;
import static androidx.test.espresso.matcher.ViewMatchers.withId;

import android.app.Activity;
import android.app.Application;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Looper;
import android.os.SystemClock;
import android.widget.EditText;
import android.widget.TextView;

import androidx.appcompat.app.AlertDialog;
import androidx.lifecycle.SavedStateHandle;
import androidx.lifecycle.ViewModelProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry;
import androidx.test.runner.lifecycle.Stage;

import com.example.evolve.R;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Models;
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
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.BooleanSupplier;

/** Emulator only: synthetic photos, credentials and a local HTTP fixture. */
@RunWith(AndroidJUnit4.class)
public class MealPhotoTest {
    private static final String ALPHA = "photo-synthetic-alpha";
    private static final String BETA = "photo-synthetic-beta";
    private Context context;
    private Fixture server;
    private android.view.View editorRoot;
    private final ArrayList<MealPhotoViewModel> detached = new ArrayList<>();

    @Before public void setUp() throws Exception {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        server = new Fixture();
        main(() -> { finishActivities(); AccountSession.signOut(context); assertTrue(AccountSession.accept(context, server.url(), ALPHA, false)); });
    }
    @After public void tearDown() throws Exception {
        server.estimateGate.countDown(); server.saveGate.countDown();
        main(() -> { for (MealPhotoViewModel model : detached) model.onCleared(); finishActivities(); AccountSession.signOut(context); });
        server.close();
        assertNull("Unexpected fixture error", server.failure.get());
    }

    @Test public void estimateEditAndConfirmSavesOnlyReviewedMealOnce() throws Exception {
        MealPhotoActivity activity = start(); MealPhotoViewModel model = model(activity);
        photo(model); main(() -> activity.findViewById(R.id.estimate_button).performClick());
        await(() -> model.foods().size() == 1 && !model.busy());
        assertEquals(0, server.writes.get());
        main(() -> activity.findViewById(R.id.edit_food).performClick());
        EditText grams = dialogField(R.id.edit_food_grams);
        main(() -> { grams.setText("200"); positive(); });
        main(() -> {
            assertEquals("约 232 kcal", ((TextView) activity.findViewById(R.id.estimated_calories)).getText().toString());
            model.setDate("2026-12-04"); activity.findViewById(R.id.photo_dinner).performClick();
        });
        main(() -> ((androidx.core.widget.NestedScrollView) activity.findViewById(R.id.scroll)).fullScroll(android.view.View.FOCUS_DOWN));
        screenshot("photo-meal-candidates");
        server.saveGate = new CountDownLatch(1);
        main(() -> { activity.findViewById(R.id.confirm_meal).performClick(); activity.findViewById(R.id.confirm_meal).performClick(); });
        await(() -> server.saveCalls.get() == 1);
        server.saveGate.countDown(); await(model::complete);
        JsonObject saved = server.lastSave.get();
        assertEquals("2026-12-04", saved.get("date").getAsString());
        assertEquals("晚餐", saved.get("meal").getAsString());
        assertEquals(232, saved.get("calories").getAsDouble(), 0.001);
        assertEquals(5.2, saved.get("protein_g").getAsDouble(), 0.001);
        assertTrue(saved.get("description").getAsString().contains("200g"));
        assertEquals(1, server.writes.get()); assertEquals(0, server.legacyPosts.get());
        assertFalse(model.hasPhoto());
    }

    @Test public void estimateSurvivesRotationWithoutAnotherRequest() throws Exception {
        MealPhotoActivity first = start(); MealPhotoViewModel model = model(first); photo(model);
        server.estimateGate = new CountDownLatch(1);
        main(() -> { ((EditText) first.findViewById(R.id.meal_photo_note)).setText("合成米饭 150g"); first.findViewById(R.id.estimate_button).performClick(); });
        await(() -> server.estimates.get() == 1); main(first::recreate);
        MealPhotoActivity rotated = another(first);
        assertSame(model, model(rotated)); assertTrue(model.hasPhoto());
        assertEquals(1, server.estimates.get()); server.estimateGate.countDown();
        await(() -> model.foods().size() == 1 && !model.busy());
        assertEquals("合成米饭 150g", model.note()); assertEquals(0, server.writes.get());
    }

    @Test public void lostSaveResponseRetainsImmutableIntentAcrossRotation() throws Exception {
        server.failSaveOnce.set(true);
        MealPhotoActivity first = start(); MealPhotoViewModel model = model(first); addRice(model);
        main(() -> first.findViewById(R.id.confirm_meal).performClick());
        await(() -> server.writes.get() == 1 && !model.busy());
        assertTrue(model.uncertain()); assertFalse(model.editable());
        String intent = server.lastSave.get().get("request_id").getAsString();
        main(first::recreate); MealPhotoActivity rotated = another(first);
        main(() -> {
            assertFalse(rotated.findViewById(R.id.meal_date).isEnabled());
            rotated.findViewById(R.id.confirm_meal).performClick();
        });
        await(model::complete);
        assertEquals(2, server.saveCalls.get()); assertEquals(1, server.writes.get());
        assertEquals(intent, server.lastSave.get().get("request_id").getAsString());
    }

    @Test public void failedEstimateKeepsPhotoAndTextAndRetryIsExplicit() throws Exception {
        server.failEstimate = true;
        MealPhotoActivity activity = start(); MealPhotoViewModel model = model(activity); photo(model);
        main(() -> { ((EditText) activity.findViewById(R.id.meal_photo_note)).setText("少油，参考份量"); activity.findViewById(R.id.estimate_button).performClick(); });
        await(() -> server.estimates.get() == 1 && !model.busy());
        assertTrue(model.hasPhoto()); assertEquals("少油，参考份量", model.note()); assertTrue(model.foods().isEmpty());
        main(activity::recreate); MealPhotoActivity rotated = another(activity);
        assertEquals(1, server.estimates.get());
        server.failEstimate = false; main(() -> rotated.findViewById(R.id.estimate_button).performClick());
        await(() -> model.foods().size() == 1 && !model.busy()); assertEquals(2, server.estimates.get());
    }

    @Test public void cameraAndGalleryCancelKeepPreviousPhotoAndDiscardCleansIt() throws Exception {
        MealPhotoActivity activity = start(); MealPhotoViewModel model = model(activity); photo(model);
        AtomicReference<File> cancelled = new AtomicReference<>();
        main(() -> {
            try { cancelled.set(model.beginCapture()); } catch (IOException error) { throw new RuntimeException(error); }
            model.captured(false); assertTrue(model.hasPhoto()); assertTrue(model.beginGallery()); model.selected(null);
            assertFalse(model.busy()); assertTrue(model.hasPhoto());
        });
        assertFalse(cancelled.get().exists());
        main(() -> { model.removePhoto(); assertFalse(model.hasPhoto()); });
        photo(model); main(model::discard);
        File[] remaining = ChatPhoto.directory(context).listFiles();
        assertTrue(remaining == null || remaining.length == 0);
        assertEquals(0, server.estimates.get()); assertEquals(0, server.writes.get());
    }

    @Test public void nonFoodHasManualCorrectionPathWithoutImplicitSave() throws Exception {
        server.nonFood = true;
        MealPhotoActivity activity = start(); MealPhotoViewModel model = model(activity); photo(model);
        main(() -> activity.findViewById(R.id.estimate_button).performClick());
        await(() -> server.estimates.get() == 1 && !model.busy());
        main(() -> { assertFalse(activity.findViewById(R.id.confirm_meal).isEnabled()); activity.findViewById(R.id.add_food).performClick(); });
        EditText name = dialogField(R.id.edit_food_name);
        EditText grams = dialogField(R.id.edit_food_grams);
        EditText calories = dialogField(R.id.edit_food_calories);
        main(() -> { name.setText("合成苹果"); grams.setText("200"); calories.setText("52"); positive(); });
        assertEquals(0, server.writes.get());
        main(() -> activity.findViewById(R.id.confirm_meal).performClick()); await(model::complete);
        assertEquals(104, server.lastSave.get().get("calories").getAsDouble(), 0.001);
    }

    @Test public void foodEditorRetainsUnappliedInputAcrossRotation() throws Exception {
        MealPhotoActivity first = start(); MealPhotoViewModel model = model(first); addRice(model);
        main(() -> first.findViewById(R.id.edit_food).performClick());
        EditText grams = dialogField(R.id.edit_food_grams); main(() -> grams.setText("220"));
        main(first::recreate); another(first);
        EditText restored = dialogField(R.id.edit_food_grams);
        main(() -> { assertEquals("220", restored.getText().toString()); positive(); });
        assertEquals(220, model.foods().get(0).grams, 0.001); assertEquals(0, server.writes.get());
    }

    @Test public void savedStateRestoresPendingIntentWithoutAutomaticNetworkAndRejectsOtherAccount() throws Exception {
        SavedStateHandle saved = new SavedStateHandle(); AtomicReference<MealPhotoViewModel> reference = new AtomicReference<>();
        main(() -> { MealPhotoViewModel vm = new MealPhotoViewModel((Application) context.getApplicationContext(), saved); vm.initialize("2026-12-04"); reference.set(vm); detached.add(vm); });
        MealPhotoViewModel original = reference.get(); addRice(original); server.failSaveOnce.set(true);
        main(original::confirm); await(() -> server.writes.get() == 1 && !original.busy());
        Map<String, Object> snapshot = new HashMap<>(); main(() -> { for (String key : saved.keys()) snapshot.put(key, saved.get(key)); });
        assertFalse(snapshot.toString().contains(ALPHA));
        main(() -> { MealPhotoViewModel vm = new MealPhotoViewModel((Application) context.getApplicationContext(), new SavedStateHandle(snapshot)); vm.initialize("2026-12-05"); reference.set(vm); detached.add(vm); });
        MealPhotoViewModel restored = reference.get(); assertTrue(restored.uncertain()); assertEquals("2026-12-04", restored.date());
        assertEquals(1, server.saveCalls.get()); assertEquals(0, server.estimates.get());
        main(restored::confirm); await(restored::complete); assertEquals(1, server.writes.get());
        main(() -> { assertTrue(AccountSession.accept(context, server.url(), BETA, false)); MealPhotoViewModel vm = new MealPhotoViewModel((Application) context.getApplicationContext(), new SavedStateHandle(snapshot)); reference.set(vm); detached.add(vm); });
        assertTrue(reference.get().foods().isEmpty()); assertFalse(reference.get().uncertain());
        main(original::confirm); assertEquals(2, server.saveCalls.get());
    }

    @Test public void oldServerNeverFallsBackToNonDeduplicatingLegacySave() throws Exception {
        server.confirmSupported = false;
        MealPhotoActivity activity = start(); MealPhotoViewModel model = model(activity); addRice(model);
        main(() -> activity.findViewById(R.id.confirm_meal).performClick());
        await(() -> server.saveCalls.get() == 1 && !model.busy());
        assertEquals(0, server.writes.get()); assertEquals(0, server.legacyPosts.get());
        assertTrue(model.status().contains("更新服务器"));
        server.confirmSupported = true; main(() -> activity.findViewById(R.id.confirm_meal).performClick());
        await(model::complete); assertEquals(1, server.writes.get());
    }

    @Test public void galleryContentUriIsImportedWithoutDeletingTheOriginal() throws Exception {
        MealPhotoActivity activity = start(); MealPhotoViewModel model = model(activity);
        File source = ChatPhoto.create(context, "capture-"); writePhoto(source);
        android.net.Uri uri = androidx.core.content.FileProvider.getUriForFile(context, context.getPackageName() + ".updates", source);
        main(() -> { assertTrue(model.beginGallery()); model.selected(uri); });
        await(() -> model.hasPhoto() && !model.busy());
        assertTrue(source.exists());
        main(() -> { assertTrue(model.beginGallery()); model.selected(android.net.Uri.parse("content://invalid.synthetic/photo")); });
        await(() -> !model.busy()); assertTrue(model.hasPhoto());
        main(model::discard); assertTrue(source.exists()); assertTrue(source.delete());
        assertEquals(0, server.estimates.get()); assertEquals(0, server.writes.get());
    }

    @Test public void accountSwitchDropsDelayedEstimateAndClearsPhotoDraft() throws Exception {
        MealPhotoActivity first = start(); MealPhotoViewModel previous = model(first); photo(previous);
        server.estimateGate = new CountDownLatch(1); main(previous::estimate);
        await(() -> server.estimates.get() == 1);
        main(() -> assertTrue(AccountSession.accept(context, server.url(), BETA, false)));
        MealPhotoActivity next = start(); MealPhotoViewModel current = model(next);
        server.estimateGate.countDown();
        await(() -> server.finishedEstimates.get() == 1);
        main(() -> { assertFalse(previous.validAccount()); assertTrue(current.foods().isEmpty()); assertFalse(current.hasPhoto()); });
        assertEquals(1, server.estimates.get()); assertEquals(0, server.writes.get());
    }

    @Test public void dietEntryReturnsToTheReviewedMealDate() throws Exception {
        AtomicReference<MainActivity> parent = new AtomicReference<>();
        main(() -> context.startActivity(new Intent(context, MainActivity.class).putExtra(MainActivity.EXTRA_TAB, 1)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK)));
        await(() -> {
            main(() -> { for (Activity activity : ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED))
                if (activity instanceof MainActivity) parent.set((MainActivity) activity); });
            return parent.get() != null;
        });
        main(() -> parent.get().findViewById(R.id.photo_meal_button).performClick());
        MealPhotoActivity review = activity(); MealPhotoViewModel model = model(review); addRice(model);
        main(() -> { model.setDate("2026-12-04"); review.findViewById(R.id.confirm_meal).performClick(); });
        await(model::complete);
        await(() -> server.lastDiet.get() != null && server.lastDiet.get().contains("date=2026-12-04"));
        assertEquals(1, server.writes.get());
    }

    private void addRice(MealPhotoViewModel model) {
        Models.FoodEstimate food = new Models.FoodEstimate(); food.name = "合成米饭"; food.grams = 150;
        food.caloriesPer100g = 116; food.proteinPer100g = 2.6; food.carbsPer100g = 25.9; food.fatPer100g = 0.3;
        main(() -> model.updateFood(-1, food));
    }
    private void photo(MealPhotoViewModel model) throws Exception {
        AtomicReference<File> file = new AtomicReference<>();
        main(() -> { try { file.set(model.beginCapture()); } catch (IOException error) { throw new RuntimeException(error); } });
        writePhoto(file.get()); main(() -> model.captured(true)); await(() -> model.hasPhoto() && !model.busy());
    }
    private static void writePhoto(File file) throws Exception {
        Bitmap bitmap = Bitmap.createBitmap(64, 48, Bitmap.Config.ARGB_8888); bitmap.eraseColor(Color.rgb(230, 180, 100));
        try (FileOutputStream output = new FileOutputStream(file)) { assertTrue(bitmap.compress(Bitmap.CompressFormat.JPEG, 85, output)); }
        bitmap.recycle();
    }
    private MealPhotoActivity start() throws Exception {
        MealPhotoActivity previous = current();
        main(() -> context.startActivity(MealPhotoActivity.intent(context, "2026-12-05").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK)));
        // A queued same-class launch can leave the previous instance RESUMED briefly.
        await(() -> current() != null && current() != previous);
        MealPhotoActivity opened = activity();
        if ("landscape".equals(InstrumentationRegistry.getArguments().getString("photo_orientation"))) {
            main(() -> opened.setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE));
            await(() -> current() != null && current().getResources().getConfiguration().orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE);
            return current();
        }
        return opened;
    }
    private MealPhotoViewModel model(MealPhotoActivity activity) {
        AtomicReference<MealPhotoViewModel> value = new AtomicReference<>(); main(() -> value.set(new ViewModelProvider(activity).get(MealPhotoViewModel.class))); return value.get();
    }
    private static MealPhotoActivity current() {
        AtomicReference<MealPhotoActivity> value = new AtomicReference<>();
        main(() -> { for (Activity activity : ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)) if (activity instanceof MealPhotoActivity && !activity.isFinishing() && !activity.isDestroyed()) value.set((MealPhotoActivity) activity); });
        return value.get();
    }
    private static MealPhotoActivity activity() throws Exception {
        AtomicReference<MealPhotoActivity> ready = new AtomicReference<>();
        await(() -> {
            MealPhotoActivity candidate = current();
            AtomicBoolean focused = new AtomicBoolean();
            main(() -> focused.set(candidate != null && !candidate.isFinishing()
                    && !candidate.isDestroyed() && candidate.hasWindowFocus()));
            if (!focused.get()) return false;
            ready.set(candidate);
            return true;
        });
        UiTestDiagnostics.captureReady("meal");
        return ready.get();
    }
    private static MealPhotoActivity another(MealPhotoActivity old) throws Exception { await(() -> current() != null && current() != old); return current(); }
    private EditText dialogField(int id) {
        AtomicReference<EditText> result = new AtomicReference<>();
        onView(withId(id)).inRoot(isDialog()).check((view, error) -> {
            if (error != null) throw error;
            result.set((EditText) view); editorRoot = view.getRootView();
        });
        assertNotNull(result.get()); return result.get();
    }
    private void positive() { editorRoot.findViewById(android.R.id.button1).performClick(); }
    private void screenshot(String name) throws Exception {
        InstrumentationRegistry.getInstrumentation().waitForIdleSync(); Bitmap bitmap = InstrumentationRegistry.getInstrumentation().getUiAutomation().takeScreenshot();
        assertNotNull(bitmap); File directory = context.getExternalFilesDir("photo-test-evidence"); assertNotNull(directory); assertTrue(directory.isDirectory() || directory.mkdirs());
        try (FileOutputStream output = new FileOutputStream(new File(directory, name + ".png"))) { assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, output)); }
        bitmap.recycle();
    }
    private static void main(Runnable action) { if (Looper.myLooper() == Looper.getMainLooper()) action.run(); else InstrumentationRegistry.getInstrumentation().runOnMainSync(action); }
    private static void await(BooleanSupplier condition) throws Exception {
        long deadline = SystemClock.elapsedRealtime() + 12000;
        while (!condition.getAsBoolean()) { if (SystemClock.elapsedRealtime() > deadline) { UiTestDiagnostics.capture("meal"); fail("Timed out waiting for synthetic photo-meal UI"); } SystemClock.sleep(40); }
        InstrumentationRegistry.getInstrumentation().waitForIdleSync();
    }
    private static void finishActivities() {
        for (Stage stage : new Stage[] {Stage.RESUMED, Stage.STARTED, Stage.CREATED, Stage.PAUSED, Stage.STOPPED})
            for (Activity activity : new ArrayList<>(ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(stage))) activity.finish();
    }

    private static final class Fixture implements AutoCloseable {
        final ServerSocket listener;
        final ExecutorService threads = Executors.newCachedThreadPool();
        final AtomicInteger finishedEstimates = new AtomicInteger();
        final AtomicInteger estimates = new AtomicInteger(), saveCalls = new AtomicInteger(), writes = new AtomicInteger(), legacyPosts = new AtomicInteger();
        final AtomicReference<Throwable> failure = new AtomicReference<>();
        final AtomicReference<String> lastDiet = new AtomicReference<>();
        final AtomicReference<JsonObject> lastSave = new AtomicReference<>();
        final AtomicBoolean failSaveOnce = new AtomicBoolean();
        final Map<String, JsonObject> records = new ConcurrentHashMap<>();
        volatile CountDownLatch estimateGate = new CountDownLatch(0), saveGate = new CountDownLatch(0);
        volatile boolean failEstimate, nonFood, confirmSupported = true, closed;
        Fixture() throws IOException {
            listener = new ServerSocket(0, 20, InetAddress.getByName("127.0.0.1"));
            threads.execute(() -> { while (!closed) try { Socket peer = listener.accept(); threads.execute(() -> serve(peer)); } catch (IOException error) { if (!closed) failure.compareAndSet(null, error); } });
        }
        String url() { return "http://127.0.0.1:" + listener.getLocalPort(); }
        void serve(Socket socket) {
            try (Socket peer = socket) {
                peer.setSoTimeout(10000); BufferedInputStream input = new BufferedInputStream(peer.getInputStream());
                ByteArrayOutputStream header = new ByteArrayOutputStream(); int next; String text;
                do { next = input.read(); if (next < 0) return; header.write(next); text = header.toString("ISO-8859-1"); } while (!text.endsWith("\r\n\r\n") && header.size() < 65536);
                String[] first = text.split("\r\n", 2)[0].split(" "); String path = first[1], auth = ""; int length = 0;
                for (String line : text.split("\r\n")) {
                    if (line.toLowerCase().startsWith("content-length:")) length = Integer.parseInt(line.substring(15).trim());
                    if (line.toLowerCase().startsWith("authorization:")) auth = line.substring(14).trim();
                }
                byte[] bytes = new byte[length]; for (int offset = 0; offset < length;) { int count = input.read(bytes, offset, length-offset); if (count < 0) throw new IOException(); offset += count; }
                String body = new String(bytes, StandardCharsets.UTF_8); int code = 200; String result = "{}";
                if (path.equals("/api/app/latest")) result = "{\"version_code\":0}";
                else if (!auth.equals("Bearer " + ALPHA) && !auth.equals("Bearer " + BETA)) { code = 401; result = "{\"detail\":\"Synthetic invalid token\"}"; }
                else if (path.equals("/api/diet/photo/estimate")) {
                    estimates.incrementAndGet(); estimateGate.await(12, TimeUnit.SECONDS);
                    finishedEstimates.incrementAndGet();
                    JsonObject payload = JsonParser.parseString(body).getAsJsonObject();
                    if (!payload.has("image_base64")) throw new AssertionError("Photo was not submitted");
                    if (failEstimate) { code = 502; result = "{\"detail\":\"合成估算暂时失败\"}"; }
                    else result = nonFood ? "{\"estimated\":true,\"foods\":[],\"notes\":\"无法识别食物，可补拍或手动添加。\"}"
                            : "{\"estimated\":true,\"foods\":[{\"name\":\"米饭\",\"grams\":150,\"calories_per_100g\":116,\"protein_per_100g\":2.6,\"carbs_per_100g\":25.9,\"fat_per_100g\":0.3}],\"notes\":\"按熟米饭参考份量估算，请核对重量和用油。\"}";
                } else if (path.equals("/api/meals/confirm")) {
                    saveCalls.incrementAndGet(); saveGate.await(12, TimeUnit.SECONDS);
                    if (!confirmSupported) { code = 404; result = "{\"detail\":\"Not Found\"}"; }
                    else {
                        JsonObject payload = JsonParser.parseString(body).getAsJsonObject(); lastSave.set(payload);
                        String key = auth + payload.get("request_id").getAsString();
                        JsonObject record = records.computeIfAbsent(key, ignored -> { JsonObject item = new Gson().fromJson(payload, JsonObject.class); item.addProperty("id", writes.incrementAndGet()); return item; });
                        if (failSaveOnce.getAndSet(false)) { code = 500; result = "{\"detail\":\"合成响应丢失\"}"; }
                        else result = record.toString();
                    }
                } else if (path.equals("/api/meals")) { legacyPosts.incrementAndGet(); code = 400; }
                else if (path.startsWith("/api/diet")) { lastDiet.set(path); result = "{\"date\":\"2026-12-05\",\"plan\":null,\"meals\":[],\"totals\":{}}"; }
                else if (path.equals("/api/today")) result = "{\"date\":\"2026-12-05\",\"has_program\":false,\"week\":[],\"session\":null}";
                else if (path.equals("/api/program")) result = "{\"program\":null,\"week\":[]}";
                else if (path.startsWith("/api/chat/") || path.equals("/api/strength")) result = "[]";
                else if (!path.equals("/api/profile")) { code = 400; result = "{\"detail\":\"Outside synthetic fixture\"}"; }
                byte[] output = result.getBytes(StandardCharsets.UTF_8);
                peer.getOutputStream().write(("HTTP/1.1 " + code + " OK\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: " + output.length + "\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
                peer.getOutputStream().write(output); peer.getOutputStream().flush();
            } catch (IOException error) { /* Account switches cancel old synthetic HTTP calls. */ }
            catch (Throwable error) { if (!closed) failure.compareAndSet(null, error); }
        }
        @Override public void close() throws Exception { closed = true; listener.close(); threads.shutdownNow(); threads.awaitTermination(2, TimeUnit.SECONDS); }
    }
}
