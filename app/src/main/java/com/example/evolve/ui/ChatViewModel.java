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
    private Call<Models.ChatTask> sendCall;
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
        owner = AccountScope.forIntent(getApplication());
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
    List<Models.ChatMessage> messages() {
        List<Models.ChatMessage> visibleMessages = new ArrayList<>(messages);
        for (Models.ChatTask t : tasks) {
            if (ChatTasks.pending(t))
                visibleMessages.add(new Models.ChatMessage("user", ChatTasks.text(t) + "\n" + ChatTasks.title(t)));
        }
        return visibleMessages;
    }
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
                if (!sameAccount() || gen != generation) return;
                loading = false;
                if (response.isSuccessful() && response.body() != null) {
                    historyIssue = null;
                    messages.clear();
                    messages.addAll(response.body());
                } else historyIssue = CoachIssue.http(response);
                publish();
            }

            @Override public void onFailure(@NonNull Call<List<Models.ChatMessage>> request, @NonNull Throwable error) {
                if (!sameAccount() || gen != generation) return;
                loading = false;
                historyIssue = CoachIssue.connection(error);
                publish();
            }
        });
    }

    private final List<Models.ChatTask> tasks = new ArrayList<>();
    private Call<List<Models.ChatTask>> poll;
    private boolean visible;
    private String owner;
    private String progressKey;
    private boolean queueLoaded;
    private final Runnable checkQueue = this::pollTasks;

    List<Models.ChatTask> tasks() { return ChatTasks.ordered(tasks); }

    int pendingCount() {
        int n = 0;
        for (Models.ChatTask task : tasks) if (ChatTasks.pending(task)) n++;
        return n;
    }

    private boolean sameAccount() {
        return active && owner != null && owner.equals(AccountScope.forIntent(getApplication()));
    }

    void watch(boolean enabled) {
        visible = enabled;
        stopPolling();
        if (enabled) pollTasks();
    }

    private void stopPolling() {
        main.removeCallbacks(checkQueue);
        if (poll != null) poll.cancel();
        poll = null;
    }

    private void pollTasks() {
        main.removeCallbacks(checkQueue);
        if (!visible || !sameAccount() || sending || poll != null || !ApiClient.isConfigured(getApplication())) return;
        poll = api().tasks(thread);
        poll.enqueue(new Callback<List<Models.ChatTask>>() {
            @Override public void onResponse(@NonNull Call<List<Models.ChatTask>> call,
                                             @NonNull Response<List<Models.ChatTask>> response) {
                if (!sameAccount() || poll != call) return;
                poll = null;
                if (response.isSuccessful() && response.body() != null) {
                    updateQueue(response.body());
                    main.postDelayed(checkQueue, pendingCount() > 0 ? 1500 : 15000);
                } else unavailable();
            }

            @Override public void onFailure(@NonNull Call<List<Models.ChatTask>> call, @NonNull Throwable e) {
                if (!sameAccount() || poll != call) return;
                poll = null;
                unavailable();
            }

            private void unavailable() {
                if (pendingCount() > 0) {
                    progressKey = null;
                    progress.setValue(ChatProgress.waiting("连接中断 · 正在重新获取进度", SystemClock.elapsedRealtime()));
                }
                main.postDelayed(checkQueue, 5000);
            }
        });
    }

    private void updateQueue(List<Models.ChatTask> latest) {
        boolean changed = !ChatTasks.signature(latest).equals(ChatTasks.signature(tasks));
        boolean syncHistory = false;
        Models.ChatTask newest = null;
        for (Models.ChatTask t : latest)
            if (!ChatTasks.pending(t) && !"cancelled".equals(t.state)) newest = t;
        for (Models.ChatTask t : latest) {
            boolean acknowledged = t.requestId.equals(saved.get("request_key"));
            if (acknowledged) {
                // A timed-out POST can still have reached the server. Recover its receipt
                // without overwriting a new draft typed since the network interruption.
                String pending = saved.get("request_payload");
                String current = text.trim() + "\n" + (photo == null ? "" : photo.getName());
                if (current.equals(pending) && accountKey().equals(saved.get("request_account"))) {
                    setText("");
                    if (photo != null) removePhoto();
                    sendIssue = null;
                    changed = true;
                }
                saved.set("request_key", null);
                saved.set("request_payload", null);
            }
            if (ChatTasks.pending(t) || "cancelled".equals(t.state)) continue;
            boolean known = false, wasPending = false;
            for (Models.ChatTask old : tasks) {
                if (!t.requestId.equals(old.requestId)) continue;
                wasPending = ChatTasks.pending(old);
                known = !wasPending;
            }
            if (!known) {
                syncHistory |= queueLoaded || wasPending || acknowledged;
                if ((wasPending || acknowledged) && t.result != null && t.result.changed)
                    notice = "教练已更新你的数据";
                if ((t == newest || wasPending) && !"done".equals(t.state)
                        && !t.requestId.equals(saved.get("shown_error"))) {
                    saved.set("shown_error", t.requestId);
                    elapsedMs = t.elapsedMs;
                    sendIssue = t.result == null ? ("interrupted".equals(t.state)
                            ? CoachIssue.interrupted() : CoachIssue.unavailable(t.code)) : CoachIssue.receipt(t.result);
                }
            }
        }
        queueLoaded = true;
        tasks.clear();
        tasks.addAll(latest);
        updateProgress();
        if (syncHistory && !sending) load();
        else if (changed) publish();
    }

    private void updateProgress() {
        Models.ChatTask first = null;
        for (Models.ChatTask t : tasks) {
            if (!ChatTasks.pending(t)) continue;
            if (first == null || "paused".equals(first.state)) first = t;
            if ("running".equals(t.state)) { first = t; break; }
        }
        if (first == null || "paused".equals(first.state)) {
            progressKey = null;
            if (progress.getValue() != null) progress.setValue(null);
            return;
        }
        long now = SystemClock.elapsedRealtime();
        ChatProgress step = progress.getValue();
        if (!first.requestId.equals(progressKey) || step == null || !"running".equals(first.state))
            step = ChatProgress.waiting(ChatTasks.title(first), now - first.elapsedMs);
        else step = step.next(first.stage, first.attempt, 2, now);
        progressKey = first.requestId;
        if (step != progress.getValue()) progress.setValue(step);
    }

    void control(Models.ChatTask task, String action) {
        if (!sameAccount()) return;
        api().controlTask(task.requestId, action, java.util.UUID.randomUUID().toString())
                .enqueue(new Callback<Models.ChatTask>() {
            @Override public void onResponse(@NonNull Call<Models.ChatTask> call,
                                             @NonNull Response<Models.ChatTask> response) {
                if (!sameAccount()) return;
                if (!response.isSuccessful()) notifyUser("任务状态已变化，请刷新后核对");
                else if ("retry".equals(action)) sendIssue = null;
                stopPolling();
                pollTasks();
            }
            @Override public void onFailure(@NonNull Call<Models.ChatTask> call, @NonNull Throwable error) {
                if (sameAccount()) notifyUser("暂时无法确认操作，请稍后查看任务");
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
        if (question.length() > 4000) {
            notifyUser("每次最多发送 4000 字");
            return;
        }
        if (!sameAccount()) return;
        stopPolling();
        progressKey = null;
        String payload = question + "\n" + (attachment == null ? "" : attachment.getName());
        String existing = saved.get("request_key");
        String key = existing != null && payload.equals(saved.get("request_payload"))
                && accountKey().equals(saved.get("request_account")) ? existing : java.util.UUID.randomUUID().toString();
        saved.set("request_key", key);
        saved.set("request_payload", payload);
        saved.set("request_account", accountKey());
        sending = true;
        sendIssue = historyIssue = null;
        startedMs = SystemClock.elapsedRealtime();
        int sequence = ++sendSequence;
        String account = AccountScope.forIntent(getApplication());
        progress.setValue(ChatProgress.start(startedMs, attachment != null));
        sendingDay = day;
        saved.set("uploading", true);
        saved.set("retry_text", question);
        setText("");
        String displayed = attachment == null ? question : "[照片]" + (question.isEmpty() ? "" : "\n" + question);
        Models.ChatMessage optimistic = new Models.ChatMessage("user", displayed);
        messages.add(optimistic);
        publish();
        if (attachment == null) {
            enqueue(api().queueChat(thread, key, new Models.ChatRequest(question)),
                    question, null, optimistic, sequence, account);
        } else {
            images.execute(() -> {
                try {
                    String encoded = ChatPhoto.base64(attachment);
                    main.post(() -> {
                        if (!currentSend(sequence, account)) return;
                        ChatProgress current = progress.getValue();
                        if (current != null) progress.setValue(current.sendingPhoto(SystemClock.elapsedRealtime()));
                        enqueue(api().queuePhoto(thread, key, new Models.PhotoChatRequest(question, encoded)),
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

    private String accountKey() { return owner + "/" + thread; }

    private boolean currentSend(int sequence, String account) {
        return active && sending && sequence == sendSequence && account.equals(AccountScope.forIntent(getApplication()));
    }

    private void enqueue(Call<Models.ChatTask> call, String question, File attachment, Models.ChatMessage optimistic,
                         int sequence, String account) {
        sendCall = call;
        call.enqueue(new Callback<Models.ChatTask>() {
            @Override public void onResponse(@NonNull Call<Models.ChatTask> request,
                                             @NonNull Response<Models.ChatTask> response) {
                if (!currentSend(sequence, account)) return;
                Models.ChatTask receipt = response.body();
                if (!response.isSuccessful() || receipt == null || receipt.requestId == null) {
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
                saved.set("request_key", null);
                saved.set("request_payload", null);
                messages.remove(optimistic);
                tasks.removeIf(old -> receipt.requestId.equals(old.requestId));
                if (ChatTasks.pending(receipt)) tasks.add(receipt);
                else load();
                updateProgress();
                pollTasks();
                publish();
            }

            @Override public void onFailure(@NonNull Call<Models.ChatTask> request, @NonNull Throwable error) {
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
        pollTasks();
        if (!checkDay() && !sendingDay.equals(day)) load();
        publish();
    }

    void clear() {
        if (!canClear()) return;
        stopPolling();
        if (historyCall != null) historyCall.cancel();
        int gen = ++generation;
        loading = true;
        publish();
        Call<Models.Ok> call = api().clearChat(thread);
        historyCall = call;
        call.enqueue(new Callback<Models.Ok>() {
            @Override public void onResponse(@NonNull Call<Models.Ok> request, @NonNull Response<Models.Ok> response) {
                if (!sameAccount() || gen != generation) return;
                loading = false;
                if (response.isSuccessful()) {
                    messages.clear();
                    tasks.clear();
                    saved.set("request_key", null);
                    saved.set("request_payload", null);
                    updateProgress();
                    sendIssue = historyIssue = null;
                } else historyIssue = CoachIssue.http(response);
                pollTasks();
                publish();
            }

            @Override public void onFailure(@NonNull Call<Models.Ok> request, @NonNull Throwable error) {
                if (!sameAccount() || gen != generation) return;
                loading = false;
                historyIssue = CoachIssue.connection(error);
                pollTasks();
                publish();
            }
        });
    }

    @Override protected void onCleared() {
        active = false;
        stopPolling();
        if (historyCall != null) historyCall.cancel();
        if (sendCall != null) sendCall.cancel();
        images.execute(() -> {
            ChatPhoto.delete(photo);
            ChatPhoto.delete(capture);
        });
        images.shutdown();
    }
}
