package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.util.Base64;
import android.view.View;

import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;

import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ActivityPlanReviewBinding;

import retrofit2.Call;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/** Review proposals are scoped to the account that opened this screen. */
public class PlanReviewActivity extends AppCompatActivity {
    private ActivityPlanReviewBinding b;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable poll = this::load;
    private String account;
    private String accountScope;
    private long requestedJob;
    private long shownJob;
    private int generation;
    private boolean rendering;
    private boolean loaded;
    private boolean busy;
    private boolean resumed;
    private boolean changesExpanded;
    private Call<Models.CoachReviewState> pending;

    public static Intent intent(Context context, long jobId) {
        return new Intent(context, PlanReviewActivity.class).putExtra("job_id", jobId)
                .putExtra("account_scope", scope(context));
    }

    static String scope(Context context) {
        try {
            byte[] value = MessageDigest.getInstance("SHA-256")
                    .digest(ApiClient.accountKey(context).getBytes(StandardCharsets.UTF_8));
            return Base64.encodeToString(value, Base64.NO_WRAP);
        } catch (java.security.NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        account = ApiClient.accountKey(this);
        accountScope = scope(this);
        String expected = state == null ? getIntent().getStringExtra("account_scope") : state.getString("account_scope");
        if (expected != null && !expected.equals(accountScope)) { finish(); return; }
        requestedJob = state == null ? getIntent().getLongExtra("job_id", 0) : state.getLong("requested_job");
        changesExpanded = state != null && state.getBoolean("changes_expanded");
        b = ActivityPlanReviewBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        b.backButton.setOnClickListener(v -> finish());
        b.refreshButton.setOnClickListener(v -> load());
        b.changesButton.setOnClickListener(v -> {
            changesExpanded = !changesExpanded;
            showChanges();
        });
        b.manualButton.setOnClickListener(v -> {
            if (!valid() || busy) return;
            requestedJob = 0;
            send(api().requestCoachReview(), true);
        });
        b.reviewEnabled.setOnCheckedChangeListener((button, checked) -> settings());
        b.autoApply.setOnCheckedChangeListener((button, checked) -> settings());
        b.applyButton.setOnClickListener(v -> {
            if (!valid() || busy || !loaded) return;
            new AlertDialog.Builder(this).setTitle("应用这项计划调整？")
                    .setMessage(b.changesText.getText() + "\n\n用于之后开始的训练，已经记录的训练保持不变。")
                    .setNegativeButton("取消", null)
                    .setPositiveButton("应用调整", (dialog, which) -> action("apply")).show();
        });
        b.discardButton.setOnClickListener(v -> action("discard"));
        b.undoButton.setOnClickListener(v -> action("undo"));
        controls();
    }

    @Override protected void onResume() {
        super.onResume();
        resumed = true;
        if (valid()) load();
    }

    @Override protected void onStop() {
        resumed = false;
        handler.removeCallbacks(poll);
        generation++;
        if (pending != null) pending.cancel();
        pending = null;
        busy = false;
        super.onStop();
    }

    @Override protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        super.onDestroy();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putString("account_scope", accountScope);
        state.putLong("requested_job", requestedJob);
        state.putBoolean("changes_expanded", changesExpanded);
        super.onSaveInstanceState(state);
    }

    private boolean valid() {
        if (isFinishing() || isDestroyed()) return false;
        if (!account.equals(ApiClient.accountKey(this))) {
            finish();
            return false;
        }
        return true;
    }

    private Api api() { return ApiClient.get(this); }

    private void load() {
        if (!valid() || busy || !resumed) return;
        send(requestedJob > 0 ? api().coachReviewJob(requestedJob) : api().coachReview(), false);
    }

    private void settings() {
        if (rendering || !loaded || busy || !valid()) return;
        requestedJob = 0;
        send(api().setCoachReviewSettings(new Models.CoachReviewSettingsRequest(
                b.reviewEnabled.isChecked(), b.reviewEnabled.isChecked() && b.autoApply.isChecked())), true);
    }

    private void action(String action) {
        if (!valid() || busy || !loaded || shownJob <= 0) return;
        requestedJob = shownJob;
        send(api().coachReviewAction(shownJob, action), true);
    }

    private void send(Call<Models.CoachReviewState> call, boolean mutating) {
        if (!valid()) return;
        handler.removeCallbacks(poll);
        if (pending != null) pending.cancel();
        int requestGeneration = ++generation;
        pending = call;
        busy = mutating;
        controls();
        call.enqueue(new ApiCallback<Models.CoachReviewState>(this) {
            @Override public void onFinally() {
                if (requestGeneration == generation) { pending = null; busy = false; }
            }
            @Override public void onSuccess(Models.CoachReviewState state) {
                if (requestGeneration != generation || !valid() || state == null) return;
                loaded = true;
                render(state);
            }
            @Override public void onError(String message) {
                if (requestGeneration != generation || !valid()) return;
                if (requestedJob > 0 && (message.contains("复评不存在") || "Not Found".equals(message))) {
                    requestedJob = 0;
                    load();
                    return;
                }
                loaded = false;
                controls();
                b.statusText.setText(message.contains("404") || "Not Found".equals(message)
                        ? "当前服务器尚不支持计划复核，请更新服务器后重试。"
                        : "未能确认最新状态，请刷新核对。\n" + message);
                b.applyButton.setVisibility(View.GONE);
                b.discardButton.setVisibility(View.GONE);
                b.undoButton.setVisibility(View.GONE);
            }
        });
    }

    private void controls() {
        boolean ready = loaded && !busy;
        b.reviewEnabled.setEnabled(ready);
        b.autoApply.setEnabled(ready && b.reviewEnabled.isChecked());
        b.manualButton.setEnabled(ready);
        b.applyButton.setEnabled(ready);
        b.discardButton.setEnabled(ready);
        b.undoButton.setEnabled(ready);
        b.refreshButton.setEnabled(!busy);
        b.loading.setVisibility(busy ? View.VISIBLE : View.GONE);
    }

    private void render(Models.CoachReviewState state) {
        rendering = true;
        b.reviewEnabled.setChecked(state.enabled);
        b.autoApply.setChecked(state.autoApply);
        rendering = false;
        controls();
        b.conflictsText.setText(state.conflicts == null ? "" : TextUtils.join("\n", state.conflicts));
        b.conflictsText.setVisibility(state.conflicts == null || state.conflicts.isEmpty() ? View.GONE : View.VISIBLE);
        Models.CoachReview job = state.latest;
        if (shownJob != 0 && job != null && shownJob != job.id) changesExpanded = false;
        shownJob = job == null ? 0 : job.id;
        b.applyButton.setVisibility(View.GONE);
        b.discardButton.setVisibility(View.GONE);
        b.undoButton.setVisibility(View.GONE);
        b.changesText.setText("");
        b.changesText.setVisibility(View.GONE);
        b.changesButton.setVisibility(View.GONE);
        if (job != null && "superseded".equals(job.status) && requestedJob > 0) {
            requestedJob = 0;
            handler.post(poll);
            return;
        }
        if (job == null) {
            b.statusText.setText("暂无计划评估结果。");
            return;
        }
        b.statusText.setText(TrainingReportText.planStatus(job));
        if ("ready".equals(job.status)) {
            b.changesText.setText(job.changes == null ? "" : TextUtils.join("\n\n", job.changes));
            b.changesButton.setVisibility(job.changes == null || job.changes.isEmpty() ? View.GONE : View.VISIBLE);
            showChanges();
            b.applyButton.setVisibility(TrainingReportText.canConfirm(job) ? View.VISIBLE : View.GONE);
            b.discardButton.setVisibility(TrainingReportText.canConfirm(job) ? View.VISIBLE : View.GONE);
            b.undoButton.setVisibility(job.canUndo ? View.VISIBLE : View.GONE);
        }
        if (resumed && ("queued".equals(job.status) || "running".equals(job.status))) handler.postDelayed(poll, 3000);
    }

    private void showChanges() {
        b.changesText.setVisibility(changesExpanded && b.changesButton.getVisibility() == View.VISIBLE ? View.VISIBLE : View.GONE);
        b.changesButton.setText(changesExpanded ? "收起修改内容" : "查看修改内容");
    }
}
