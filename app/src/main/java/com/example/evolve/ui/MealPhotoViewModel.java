package com.example.evolve.ui;

import android.app.Application;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;

import androidx.annotation.NonNull;
import androidx.lifecycle.AndroidViewModel;
import androidx.lifecycle.LiveData;
import androidx.lifecycle.MutableLiveData;
import androidx.lifecycle.SavedStateHandle;

import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Models;
import com.google.gson.Gson;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Calendar;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** One account-bound draft, with explicit AI requests and an immutable pending save. */
public class MealPhotoViewModel extends AndroidViewModel {
    private final SavedStateHandle saved;
    private final Gson gson = new Gson();
    private final MutableLiveData<Integer> updates = new MutableLiveData<>(0);
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService images = Executors.newSingleThreadExecutor();
    private final String account;
    private final List<Models.FoodEstimate> foods = new ArrayList<>();
    private File photo;
    private File capture;
    private Bitmap preview;
    private Call<?> network;
    private Models.MealRequest pending;
    private boolean active = true;
    private boolean busy;
    private boolean complete;
    private String status = "";
    private String notes = "照片无法精确判断重量、用油和配方，以下数值仅供估算。";

    public MealPhotoViewModel(@NonNull Application app, SavedStateHandle state) {
        super(app);
        saved = state;
        account = ApiClient.accountKey(app); // Memory only. Persist a non-reversible fingerprint.
        String scope = fingerprint(account);
        String oldScope = saved.get("account_scope");
        if (oldScope != null && !scope.equals(oldScope)) {
            for (String key : new ArrayList<>(saved.keys())) saved.remove(key);
        }
        saved.set("account_scope", scope);
        try {
            String stored = saved.get("foods");
            if (stored != null) {
                Models.FoodEstimate[] restored = gson.fromJson(stored, Models.FoodEstimate[].class);
                if (restored != null && restored.length <= 12) {
                    for (Models.FoodEstimate food : restored) if (!MealEstimate.valid(food)) throw new IllegalArgumentException();
                    foods.addAll(Arrays.asList(restored));
                }
            }
            String request = saved.get("pending_meal");
            if (request != null) pending = gson.fromJson(request, Models.MealRequest.class);
        } catch (RuntimeException error) {
            foods.clear(); pending = null; saved.remove("pending_meal"); saved.remove("foods");
        }
        complete = Boolean.TRUE.equals(saved.get("complete"));
        String storedNotes = saved.get("notes");
        if (storedNotes != null) notes = storedNotes;
        if (pending != null) status = "上次保存结果待确认，请重试核对；不会重复记录。";
        else if ("estimating".equals(saved.get("stage"))) status = "上次估算已中断，可重新估算。";
        photo = ChatPhoto.restore(app, saved.get("photo_file"));
        capture = ChatPhoto.restore(app, saved.get("capture_file"));
        String stage = saved.get("stage");
        if ("copying".equals(stage)) {
            ChatPhoto.delete(capture); capture = null; saveFiles();
            status = "照片导入已中断，请重新选择。";
        }
        saved.set("stage", capture != null && "camera".equals(stage) ? "camera" : "idle");
        File keptPhoto = photo, keptCapture = capture;
        images.execute(() -> ChatPhoto.prune(app, keptPhoto, keptCapture));
        if (capture != null && "preparing".equals(stage)) prepareCapture();
        else if (photo != null) restorePreview();
    }

    private static String fingerprint(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder result = new StringBuilder();
            for (byte item : digest) result.append(String.format(Locale.US, "%02x", item & 255));
            return result.toString();
        } catch (NoSuchAlgorithmException error) { throw new IllegalStateException(error); }
    }

    void initialize(String day) {
        if (!MealEstimate.validDate(saved.get("date"))) saved.set("date", day);
        if (saved.get("meal") == null) {
            int hour = Calendar.getInstance().get(Calendar.HOUR_OF_DAY);
            saved.set("meal", hour < 10 ? "早餐" : hour < 15 ? "午餐" : hour < 21 ? "晚餐" : "加餐");
        }
    }
    LiveData<Integer> updates() { return updates; }
    List<Models.FoodEstimate> foods() { return foods; }
    String date() { return saved.get("date"); }
    String meal() { return saved.get("meal"); }
    String note() { String value = saved.get("note"); return value == null ? "" : value; }
    String notes() { return notes; }
    String status() { return status; }
    Bitmap preview() { return preview; }
    boolean hasPhoto() { return photo != null; }
    boolean busy() { return busy || capture != null || "gallery".equals(saved.get("stage")); }
    boolean editable() { return validAccount() && !busy() && pending == null && !complete; }
    boolean complete() { return complete; }
    int estimateRevision() { Integer value = saved.get("estimate_revision"); return value == null ? 0 : value; }
    boolean uncertain() { return pending != null; }
    boolean hasDraft() { return hasPhoto() || capture != null || !foods.isEmpty() || !note().isEmpty() || pending != null; }
    boolean validAccount() { return active && account.equals(ApiClient.accountKey(getApplication())); }

    void setNote(String value) { if (editable()) saved.set("note", value); }
    void setDate(String value) { if (editable() && MealEstimate.validDate(value)) { saved.set("date", value); publish(); } }
    void setMeal(String value) { if (editable()) { saved.set("meal", value); publish(); } }
    void notifyUser(String value) { status = value; publish(); }
    private void publish() { if (validAccount()) updates.setValue(updates.getValue() + 1); }
    private void saveFoods() { saved.set("foods", gson.toJson(foods)); }
    private void saveFiles() {
        saved.set("photo_file", photo == null ? null : photo.getName());
        saved.set("capture_file", capture == null ? null : capture.getName());
    }

    void updateFood(int index, Models.FoodEstimate food) {
        if (!editable() || !MealEstimate.valid(food)) return;
        if (index < 0) { if (foods.size() >= 12) return; foods.add(food); }
        else if (index < foods.size()) foods.set(index, food);
        saveFoods(); status = "份量与营养已更新，请核对合计。"; publish();
    }
    void removeFood(int index) {
        if (!editable() || index < 0 || index >= foods.size()) return;
        foods.remove(index); saveFoods(); publish();
    }

    File beginCapture() throws IOException {
        if (!editable()) return null;
        capture = ChatPhoto.create(getApplication(), "capture-");
        saved.set("stage", "camera"); saveFiles(); publish(); return capture;
    }
    void captured(boolean success) {
        if (!validAccount() || capture == null) return;
        if (success) prepareCapture();
        else { ChatPhoto.delete(capture); capture = null; saved.set("stage", "idle"); saveFiles(); publish(); }
    }
    boolean beginGallery() {
        if (!editable()) return false;
        saved.set("stage", "gallery"); publish(); return true;
    }
    void selected(Uri uri) {
        if (!validAccount()) return;
        if (uri == null) { saved.set("stage", "idle"); publish(); return; }
        try { capture = ChatPhoto.create(getApplication(), "capture-"); }
        catch (IOException error) { saved.set("stage", "idle"); notifyUser("无法导入照片，请重试"); return; }
        File target = capture;
        saved.set("stage", "copying"); busy = true; saveFiles(); publish();
        images.execute(() -> {
            boolean copied = false;
            try (InputStream input = getApplication().getContentResolver().openInputStream(uri);
                 FileOutputStream output = new FileOutputStream(target)) {
                if (input == null) throw new IOException();
                byte[] buffer = new byte[8192]; int count; long total = 0;
                while ((count = input.read(buffer)) != -1) {
                    total += count;
                    if (total > 50L * 1024 * 1024) throw new IOException();
                    output.write(buffer, 0, count);
                }
                copied = total > 0;
            } catch (IOException | SecurityException error) { /* Keep the previous ready photo on failure. */ }
            boolean success = copied;
            main.post(() -> {
                if (!validAccount()) { ChatPhoto.delete(target); return; }
                busy = false;
                if (success) prepareCapture();
                else { captured(false); notifyUser("照片无法读取，请重新选择或拍摄"); }
            });
        });
    }
    private void prepareCapture() {
        busy = true; saved.set("stage", "preparing"); publish();
        File source = capture;
        images.execute(() -> {
            File result = null; Bitmap thumbnail = null;
            try { result = ChatPhoto.prepare(getApplication(), source); thumbnail = ChatPhoto.preview(result); }
            catch (IOException | OutOfMemoryError error) { ChatPhoto.delete(result); result = null; }
            File ready = result; Bitmap bitmap = thumbnail;
            main.post(() -> {
                ChatPhoto.delete(source);
                if (!validAccount()) { ChatPhoto.delete(ready); if (bitmap != null) bitmap.recycle(); return; }
                capture = null; busy = false; saved.set("stage", "idle");
                if (ready != null) {
                    ChatPhoto.delete(photo); photo = ready; preview = bitmap;
                    foods.clear(); saveFoods(); notes = "请点击估算营养，确认前不会记录这一餐。";
                    saved.set("notes", notes); status = "照片已准备好，可补充份量后估算。";
                } else status = "照片处理失败，请重新拍摄或选择。";
                saveFiles(); publish();
            });
        });
    }
    private void restorePreview() {
        busy = true; File source = photo;
        images.execute(() -> {
            Bitmap bitmap = null;
            try { bitmap = ChatPhoto.preview(source); }
            catch (IOException | OutOfMemoryError ignored) { /* Cache may have been reclaimed. */ }
            Bitmap result = bitmap;
            main.post(() -> {
                if (!validAccount()) { if (result != null) result.recycle(); return; }
                busy = false; preview = result;
                if (result == null) { ChatPhoto.delete(photo); photo = null; saveFiles(); status = "照片已失效，请重新拍摄；候选食物仍可核对。"; }
                publish();
            });
        });
    }
    void removePhoto() {
        if (!editable()) return;
        ChatPhoto.delete(photo); photo = null; preview = null; saveFiles(); publish();
    }

    void estimate() {
        if (!editable() || photo == null) return;
        busy = true; status = "正在估算食物和营养…"; saved.set("stage", "estimating"); publish();
        File source = photo; String message = note(); Api api = ApiClient.get(getApplication());
        images.execute(() -> {
            String encoded;
            try { encoded = ChatPhoto.base64(source); }
            catch (IOException error) { main.post(() -> estimateFailure("照片无法读取，请重新拍摄")); return; }
            main.post(() -> {
                if (!validAccount()) return;
                Call<Models.MealPhotoEstimate> call = api.estimateMealPhoto(new Models.PhotoChatRequest(message, encoded));
                network = call;
                call.enqueue(new Callback<Models.MealPhotoEstimate>() {
                    @Override public void onResponse(@NonNull Call<Models.MealPhotoEstimate> request, @NonNull Response<Models.MealPhotoEstimate> response) {
                        if (!validAccount() || request.isCanceled()) return;
                        if (!response.isSuccessful()) {
                            estimateFailure(response.code() == 404 || response.code() == 405 ? "服务器尚未支持拍照估算，请更新服务器或手动录入" : ApiCallback.errorMessage(response)); return;
                        }
                        Models.MealPhotoEstimate result = response.body();
                        if (result == null || !result.estimated || result.foods == null || result.foods.size() > 12) { estimateFailure("估算结果无法读取，请重试或手动录入"); return; }
                        for (Models.FoodEstimate food : result.foods) if (!MealEstimate.valid(food)) { estimateFailure("估算结果无法读取，请重试或手动录入"); return; }
                        foods.clear(); foods.addAll(result.foods); saveFoods();
                        saved.set("estimate_revision", estimateRevision() + 1);
                        notes = result.notes == null ? "份量和营养仅为估算，请核对。" : result.notes;
                        saved.set("notes", notes); saved.set("stage", "idle"); busy = false;
                        status = foods.isEmpty() ? "没有可用的食物候选，可补拍或手动添加。" : "估算完成，请编辑核对后确认保存。"; publish();
                    }
                    @Override public void onFailure(@NonNull Call<Models.MealPhotoEstimate> request, @NonNull Throwable error) {
                        if (validAccount() && !request.isCanceled()) estimateFailure("连接失败，照片和输入已保留，可重试估算。");
                    }
                });
            });
        });
    }
    private void estimateFailure(String message) {
        if (!validAccount()) return;
        busy = false; saved.set("stage", "idle"); status = message; publish();
    }

    void confirm() {
        if (!validAccount() || busy() || complete) return;
        if (pending == null) {
            try { pending = MealEstimate.request(date(), meal(), foods, UUID.randomUUID().toString()); }
            catch (IllegalArgumentException error) { notifyUser(error.getMessage()); return; }
            saved.set("pending_meal", gson.toJson(pending));
        }
        busy = true; saved.set("stage", "saving"); status = "正在保存这一餐…"; publish();
        Call<Models.Meal> call = ApiClient.get(getApplication()).confirmMeal(pending);
        network = call;
        call.enqueue(new Callback<Models.Meal>() {
            @Override public void onResponse(@NonNull Call<Models.Meal> request, @NonNull Response<Models.Meal> response) {
                if (!validAccount() || request.isCanceled()) return;
                if (response.isSuccessful() && response.body() != null && response.body().id > 0) {
                    busy = false; complete = true; saved.set("complete", true); pending = null; saved.remove("pending_meal");
                    clearPhotos(); status = "这一餐已保存"; publish();
                } else saveFailure(response.code() == 404 || response.code() == 405 ? "服务器尚未支持确认记餐，请更新服务器" : ApiCallback.errorMessage(response));
            }
            @Override public void onFailure(@NonNull Call<Models.Meal> request, @NonNull Throwable error) {
                if (validAccount() && !request.isCanceled()) saveFailure("连接失败");
            }
        });
    }
    private void saveFailure(String message) {
        busy = false; saved.set("stage", "idle");
        status = message + "。保存结果待确认，重试会核对同一条记录。"; publish();
    }
    private void clearPhotos() {
        ChatPhoto.delete(photo); ChatPhoto.delete(capture); photo = null; capture = null; preview = null; saveFiles();
    }
    void discard() {
        active = false;
        if (network != null) network.cancel();
        clearPhotos();
        for (String key : new ArrayList<>(saved.keys())) saved.remove(key);
    }
    @Override protected void onCleared() {
        active = false;
        if (network != null) network.cancel();
        clearPhotos(); images.shutdownNow();
    }
}
