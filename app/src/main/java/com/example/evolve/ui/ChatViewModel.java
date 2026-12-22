package com.example.evolve.ui;

import android.app.Application;
import android.graphics.Bitmap;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

import androidx.annotation.NonNull;
import androidx.lifecycle.AndroidViewModel;
import androidx.lifecycle.LiveData;
import androidx.lifecycle.MutableLiveData;
import androidx.lifecycle.SavedStateHandle;

import com.example.evolve.data.AccountScope;
import com.example.evolve.data.Api;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.ChatStream;
import com.example.evolve.data.Models;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

/** 对话请求和照片草稿跟随 Fragment，旋转或切换标签后继续接收同一次请求。 */
public class ChatViewModel extends AndroidViewModel {
    private final SavedStateHandle saved;
    private final MutableLiveData<Integer> updates = new MutableLiveData<>(0);
    private final MutableLiveData<ChatProgress> progress = new MutableLiveData<>();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService images = Executors.newSingleThreadExecutor();
    private final List<Models.ChatMessage> messages = new ArrayList<>();
    private String thread;
    private String day;
    private String text;
    private String notice;
    private CoachIssue sendIssue;
    private CoachIssue historyIssue;
    private long startedMs;
    private long elapsedMs;
    private File photo;
    private File capture;
    private Bitmap preview;
    private boolean processing;
    private boolean sending;
    private boolean loading;
    private boolean active = true;
    private int generation;
    private String sendingDay;
    private Call<?> historyCall;
    private Call<Models.ChatReply> sendCall;
    private int sendSequence;

    public ChatViewModel(@NonNull Application application, SavedStateHandle savedState) {
        super(application);
        saved = savedState;
        text = saved.get("draft_text");
        if (text == null) text = "";
        if (Boolean.TRUE.equals(saved.get("uploading"))) {
            String retry = saved.get("retry_text");
            if (retry != null) text = retry;
            sendIssue = CoachIssue.interrupted();
            saved.set("uploading", false);
            saved.set("draft_text", text);
        }
    }

    void initialize(String value) {
        if (thread != null) return;
        thread = value;
        day = ChatFragment.dayKey();
        photo = ChatPhoto.restore(getApplication(), saved.get("photo_file"));
        capture = ChatPhoto.restore(getApplication(), saved.get("capture_file"));
        File keptPhoto = photo;
        File keptCapture = capture;
        images.execute(() -> ChatPhoto.prune(getApplication(), keptPhoto, keptCapture));
        if (capture != null && Boolean.TRUE.equals(saved.get("capture_complete"))) {
            prepareCapture();
        } else if (photo != null) {
            restorePreview();
        }
    }

    LiveData<Integer> updates() { return updates; }
    LiveData<ChatProgress> progress() { return progress; }
    List<Models.ChatMessage> messages() { return messages; }
    Bitmap preview() { return preview; }
    boolean hasPhoto() { return photo != null; }
    boolean processing() { return processing; }
    boolean sending() { return sending; }
    boolean busy() { return sending || processing || capture != null; }
    boolean canClear() { return !sending && !loading; }
    boolean canSend() { return !busy() && !loading && (!text.trim().isEmpty() || hasPhoto()); }
    String text() { return text; }
    CoachIssue issue() { return sendIssue != null ? sendIssue : historyIssue; }
    String issueResult() { return sendIssue == null ? "聊天记录未能同步。" : sendIssue.result; }
    long elapsedMs() { return sendIssue == null ? 0 : elapsedMs; }

    void dismissIssue() {
        if (sendIssue != null) sendIssue = null;
        else historyIssue = null;
        publish();
    }

    void setText(String value) {
        text = value;
        saved.set("draft_text", text);
    }

    String takeNotice() {
        String value = notice;
        notice = null;
        return value;
    }

    void notifyUser(String value) {
        notice = value;
        publish();
    }

    private void publish() {
        if (active) updates.setValue(updates.getValue() + 1);
    }

    private Api api() { return ApiClient.get(getApplication()); }

    private void saveFiles() {
        saved.set("photo_file", photo == null ? null : photo.getName());
        saved.set("capture_file", capture == null ? null : capture.getName());
    }

    File beginCapture() throws IOException {
        if (busy()) return null;
        capture = ChatPhoto.create(getApplication(), "capture-");
        saved.set("capture_complete", false);
        saveFiles();
        publish();
        return capture;
    }

    void captured(boolean success) {
        if (capture == null) {
            if (success) notifyUser("照片已失效，请重新拍摄");
            return;
        }
        if (success) {
            saved.set("capture_complete", true);
            prepareCapture();
        } else {
            ChatPhoto.delete(capture);
            capture = null;
            saveFiles();
            publish();
        }
    }

    private void prepareCapture() {
        processing = true;
        File source = capture;
        publish();
        images.execute(() -> {
            File ready = null;
            Bitmap thumbnail = null;
            try {
                ready = ChatPhoto.prepare(getApplication(), source);
                thumbnail = ChatPhoto.preview(ready);
            } catch (IOException | OutOfMemoryError error) {
                ChatPhoto.delete(ready);
                ready = null;
            }
            File result = ready;
            Bitmap resultPreview = thumbnail;
            main.post(() -> {
                ChatPhoto.delete(source);
                if (!active) {
                    ChatPhoto.delete(result);
                    return;
                }
                capture = null;
                processing = false;
                saved.set("capture_complete", false);
                if (result != null) {
                    ChatPhoto.delete(photo);
                    photo = result;
                    preview = resultPreview;
                } else {
                    notice = "照片处理失败，请重新拍摄";
                }
                saveFiles();
                publish();
            });
        });
    }

    private void restorePreview() {
        processing = true;
        File file = photo;
        images.execute(() -> {
            Bitmap bitmap = null;
            try {
                bitmap = ChatPhoto.preview(file);
            } catch (IOException | OutOfMemoryError ignored) {
                // 缓存被系统回收后，把草稿恢复成可重新拍摄的状态。
            }
            Bitmap result = bitmap;
            main.post(() -> {
                if (!active) return;
                processing = false;
                preview = result;
                if (result == null) {
                    ChatPhoto.delete(photo);
                    photo = null;
                    saveFiles();
                    notice = "照片已失效，请重新拍摄";
                }
                publish();
            });
        });
    }

    void removePhoto() {
        if (busy()) return;
        ChatPhoto.delete(photo);
        photo = null;
        preview = null;
        saveFiles();
        publish();
    }

    boolean checkDay() {
        if (!ChatFragment.THREAD_COACH.equals(thread)) return false;
        String now = ChatFragment.dayKey();
        if (now.equals(day)) return false;
        day = now;
        generation++;
        messages.clear();
        publish();
        if (!sending) load();
        return true;
    }

    void refresh() {
        if (!checkDay() && !sending) load();
    }

    private void load() {
        if (!ApiClient.isConfigured(getApplication())) return;
        if (historyCall != null) historyCall.cancel();
        int gen = ++generation;
        loading = true;
        publish();
        Call<List<Models.ChatMessage>> call = api().chatHistory(thread);
        historyCall = call;
        call.enqueue(new Callback<List<Models.ChatMessage>>() {
            @Override public void onResponse(@NonNull Call<List<Models.ChatMessage>> request,
                                             @NonNull Response<List<Models.ChatMessage>> response) {
                if (!active || gen != generation) return;
                loading = false;
                if (response.isSuccessful() && response.body() != null) {
                    historyIssue = null;
                    messages.clear();
                    messages.addAll(response.body());
                } else historyIssue = CoachIssue.http(response);
                publish();
            }

            @Override public void onFailure(@NonNull Call<List<Models.ChatMessage>> request, @NonNull Throwable error) {
                if (!active || gen != generation) return;
                loading = false;
                historyIssue = CoachIssue.connection(error);
                publish();
            }
        });
    }

    void send() {
        if (!canSend()) return;
        if (!ApiClient.isConfigured(getApplication())) {
            notifyUser("请先在服务器设置中完成连接");
            return;
        }
        String question = text.trim();
        File attachment = photo;
        if (attachment != null && question.length() > 4000) {
            notifyUser("照片问题最多 4000 字");
            return;
        }
        sending = true;
        sendIssue = historyIssue = null;
        startedMs = SystemClock.elapsedRealtime();
        int sequence = ++sendSequence;
        String account = AccountScope.forIntent(getApplication());
        progress.setValue(ChatProgress.start(startedMs, attachment != null));
        ChatStream.Listener listener = (stage, attempt, limit) -> {
            long received = SystemClock.elapsedRealtime();
            main.post(() -> {
                if (!currentSend(sequence, account)) return;
                ChatProgress step = progress.getValue();
                if (step == null) return;
                ChatProgress next = step.next(stage, attempt, limit, received);
                if (step != next) progress.setValue(next);
            });
        };
        sendingDay = day;
        saved.set("uploading", true);
        saved.set("retry_text", question);
        setText("");
        String displayed = attachment == null ? question : "[照片]" + (question.isEmpty() ? "" : "\n" + question);
        Models.ChatMessage optimistic = new Models.ChatMessage("user", displayed);
        messages.add(optimistic);
        publish();
        if (attachment == null) {
            enqueue(api().chat(thread, new Models.ChatRequest(question), listener),
                    question, null, optimistic, sequence, account);
        } else {
            images.execute(() -> {
                try {
                    String encoded = ChatPhoto.base64(attachment);
                    main.post(() -> {
                        if (!currentSend(sequence, account)) return;
                        ChatProgress current = progress.getValue();
                        if (current != null) progress.setValue(current.sendingPhoto(SystemClock.elapsedRealtime()));
                        enqueue(api().chatPhoto(thread, new Models.PhotoChatRequest(question, encoded), listener),
                                question, attachment, optimistic, sequence, account);
                    });
                } catch (IOException error) {
                    main.post(() -> {
                        if (currentSend(sequence, account)) failed(question, optimistic, CoachIssue.photoRead());
                    });
                }
            });
        }
    }

    private boolean currentSend(int sequence, String account) {
        return active && sending && sequence == sendSequence && account.equals(AccountScope.forIntent(getApplication()));
    }

    private void enqueue(Call<Models.ChatReply> call, String question, File attachment, Models.ChatMessage optimistic,
                         int sequence, String account) {
        sendCall = call;
        call.enqueue(new Callback<Models.ChatReply>() {
            @Override public void onResponse(@NonNull Call<Models.ChatReply> request,
                                             @NonNull Response<Models.ChatReply> response) {
                if (!currentSend(sequence, account)) return;
                Models.ChatReply reply = response.body();
                if (!response.isSuccessful() || reply == null || reply.reply == null || reply.reply.trim().isEmpty()) {
                    failed(question, optimistic, CoachIssue.http(response));
                    return;
                }
                finishSending();
                if (attachment != null && attachment.equals(photo)) {
                    ChatPhoto.delete(photo);
                    photo = null;
                    preview = null;
                    saveFiles();
                }
                sendIssue = CoachIssue.receipt(reply);
                if (reply.changed && sendIssue == null) notice = "教练已更新你的数据";
                if (!checkDay()) {
                    if (!sendingDay.equals(day)) load();
                    else messages.add(new Models.ChatMessage("assistant", reply.reply));
                }
                publish();
            }

            @Override public void onFailure(@NonNull Call<Models.ChatReply> request, @NonNull Throwable error) {
                if (currentSend(sequence, account)) failed(question, optimistic, CoachIssue.connection(error));
            }
        });
    }

    private void finishSending() {
        elapsedMs = SystemClock.elapsedRealtime() - startedMs;
        sending = false;
        progress.setValue(null);
        sendCall = null;
        saved.set("uploading", false);
        saved.set("retry_text", null);
    }

    private void failed(String question, Models.ChatMessage optimistic, CoachIssue error) {
        if (!active) return;
        finishSending();
        messages.remove(optimistic);
        setText(question);
        sendIssue = error;
        if (!checkDay() && !sendingDay.equals(day)) load();
        publish();
    }

    void clear() {
        if (!canClear()) return;
        if (historyCall != null) historyCall.cancel();
        int gen = ++generation;
        loading = true;
        publish();
        Call<Models.Ok> call = api().clearChat(thread);
        historyCall = call;
        call.enqueue(new Callback<Models.Ok>() {
            @Override public void onResponse(@NonNull Call<Models.Ok> request, @NonNull Response<Models.Ok> response) {
                if (!active || gen != generation) return;
                loading = false;
                if (response.isSuccessful()) {
                    messages.clear();
                    sendIssue = historyIssue = null;
                } else historyIssue = CoachIssue.http(response);
                publish();
            }

            @Override public void onFailure(@NonNull Call<Models.Ok> request, @NonNull Throwable error) {
                if (!active || gen != generation) return;
                loading = false;
                historyIssue = CoachIssue.connection(error);
                publish();
            }
        });
    }

    @Override protected void onCleared() {
        active = false;
        if (historyCall != null) historyCall.cancel();
        if (sendCall != null) sendCall.cancel();
        images.execute(() -> {
            ChatPhoto.delete(photo);
            ChatPhoto.delete(capture);
        });
        images.shutdown();
    }
}
