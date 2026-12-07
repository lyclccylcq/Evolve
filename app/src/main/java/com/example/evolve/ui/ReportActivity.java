package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;

import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.app.AlertDialog;
import android.text.TextUtils;

import retrofit2.Call;

import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ActivityReportBinding;

/** 一次训练的 AI 分析报告。还没有报告时开始生成，生成中每 3 秒查一次。 */
public class ReportActivity extends AppCompatActivity {
    private static final String EXTRA_SESSION = "session_id";
    private static final long POLL_MS = 3000;

    private ActivityReportBinding b;
    private long sessionId;
    private String sessionTitle = "训练";
    private String account;
    private String accountScope;
    private Models.Report shownReport;
    private boolean reviewUncertain;
    private boolean actionBusy;
    private int generation;
    private Call<Models.Report> pendingReport;
    private Call<Models.CoachReviewState> pendingAction;
    private boolean detailsExpanded;
    private boolean foreground;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable poll = this::load;

    public static Intent intent(Context context, long sessionId) {
        return new Intent(context, ReportActivity.class).putExtra(EXTRA_SESSION, sessionId)
                .putExtra("account_scope", PlanReviewActivity.scope(context));
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        b = ActivityReportBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        sessionId = getIntent().getLongExtra(EXTRA_SESSION, -1);
        account = ApiClient.accountKey(this);
        accountScope = PlanReviewActivity.scope(this);
        String expectedScope = savedInstanceState == null ? getIntent().getStringExtra("account_scope") : savedInstanceState.getString("account_scope");
        if (expectedScope != null && !expectedScope.equals(accountScope)) { finish(); return; }
        detailsExpanded = savedInstanceState != null && savedInstanceState.getBoolean("details_expanded");
        reviewUncertain = savedInstanceState != null && savedInstanceState.getBoolean("review_uncertain");

        b.backButton.setOnClickListener(v -> finish());
        b.retryButton.setOnClickListener(v -> generate(false));
        b.regenerateButton.setOnClickListener(v -> generate(true));
        b.chatButton.setOnClickListener(v -> {
            if (validAccount()) startActivity(ChatActivity.intent(this, ChatFragment.sessionThread(sessionId), sessionTitle));
        });
        b.detailsButton.setOnClickListener(v -> {
            detailsExpanded = !detailsExpanded;
            showDetails();
        });
        b.reviewButton.setOnClickListener(v -> {
            if (!validAccount() || actionBusy) return;
            if (reviewUncertain) { load(); return; }
            Models.CoachReview job = shownReport == null ? null : shownReport.review;
            if (!TrainingReportText.canConfirm(job)) return;
            String changes = job.changes == null ? "" : TextUtils.join("\n\n", job.changes);
            new AlertDialog.Builder(this).setTitle("确认修改计划？")
                    .setMessage(changes + "\n\n仅用于之后开始的训练。")
                    .setNegativeButton("取消", null)
                    .setPositiveButton("确认修改", (dialog, which) -> applyReview(job.id)).show();
        });

        api().session(sessionId).enqueue(new ApiCallback<Models.Session>(this) {
            @Override
            public void onSuccess(Models.Session s) {
                sessionTitle = s.title;
                String caption = Format.friendlyDate(s.date) + " · " + s.title;
                if (s.minutes > 0) caption += " · " + s.minutes + " 分钟";
                b.caption.setText(caption);
            }
        });
    }

    @Override protected void onResume() {
        super.onResume();
        foreground = true;
        if (validAccount()) load();
    }

    @Override protected void onStop() {
        foreground = false;
        handler.removeCallbacks(poll);
        super.onStop();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putBoolean("details_expanded", detailsExpanded);
        state.putBoolean("review_uncertain", reviewUncertain || actionBusy);
        state.putString("account_scope", accountScope);
        super.onSaveInstanceState(state);
    }

    private boolean validAccount() {
        if (account != null && account.equals(ApiClient.accountKey(this))) return !isFinishing() && !isDestroyed();
        finish();
        return false;
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacks(poll);
        if (pendingReport != null) pendingReport.cancel();
        if (pendingAction != null) pendingAction.cancel();
        super.onDestroy();
    }

    private Api api() {
        return ApiClient.get(this);
    }

    private void load() {
        if (!validAccount() || !foreground || actionBusy) return;
        fetch(api().report(sessionId));
    }

    private void generate(boolean force) {
        if (!validAccount() || actionBusy) return;
        showState("pending");
        fetch(api().createReport(sessionId, force));
    }

    private void fetch(Call<Models.Report> call) {
        if (pendingReport != null) pendingReport.cancel();
        int request = ++generation;
        pendingReport = call;
        call.enqueue(new ApiCallback<Models.Report>(this) {
            @Override public void onFinally() {
                if (request == generation) pendingReport = null;
            }
            @Override public void onSuccess(Models.Report r) {
                if (request != generation || !validAccount() || r == null) return;
                reviewUncertain = false;
                if ("none".equals(r.status) || "outdated".equals(r.status)) generate(false);
                else render(r);
            }
            @Override public void onError(String message) {
                if (request != generation || !validAccount()) return;
                super.onError(message);
                if (reviewUncertain && shownReport != null) render(shownReport);
                else showState("failed");
            }
        });
    }

    private void applyReview(long jobId) {
        if (!validAccount() || actionBusy || reviewUncertain || shownReport == null
                || shownReport.review == null || shownReport.review.id != jobId
                || !TrainingReportText.canConfirm(shownReport.review)) return;
        handler.removeCallbacks(poll);
        if (pendingReport != null) { pendingReport.cancel(); pendingReport = null; }
        int request = ++generation;
        actionBusy = true;
        render(shownReport);
        pendingAction = api().coachReviewAction(jobId, "apply");
        pendingAction.enqueue(new ApiCallback<Models.CoachReviewState>(this) {
            @Override public void onFinally() {
                if (request == generation) { pendingAction = null; actionBusy = false; }
            }
            @Override public void onSuccess(Models.CoachReviewState state) {
                if (request != generation || !validAccount()) return;
                if (state == null || state.latest == null || state.latest.id != jobId
                        || !"ready".equals(state.latest.status) || !"adjusted".equals(state.latest.decision)) {
                    uncertain();
                    return;
                }
                shownReport.review = state.latest;
                reviewUncertain = false;
                render(shownReport);
            }
            @Override public void onError(String message) {
                if (request == generation && validAccount()) uncertain();
            }
        });
    }

    private void uncertain() {
        reviewUncertain = true;
        render(shownReport);
        android.widget.Toast.makeText(this, "修改结果尚未确认，请刷新状态。", android.widget.Toast.LENGTH_LONG).show();
    }

    private void render(Models.Report r) {
        handler.removeCallbacks(poll);
        shownReport = r;
        showState(r.status);
        b.regenerateButton.setEnabled(!actionBusy);
        if ("ready".equals(r.status)) {
            b.contentText.setText(Markdown.render(r.review == null ? r.content : TrainingReportText.report(r.review),
                    (int) b.contentText.getPaint().measureText(Markdown.BULLET_PREFIX)));
            boolean hasDetails = r.review == null && r.details != null && !r.details.isEmpty();
            b.detailsButton.setVisibility(hasDetails ? View.VISIBLE : View.GONE);
            b.detailsText.setText(hasDetails ? Markdown.render(r.details,
                    (int) b.detailsText.getPaint().measureText(Markdown.BULLET_PREFIX)) : "");
            if (!hasDetails) detailsExpanded = false;
            showDetails();
            b.reviewButton.setVisibility(reviewUncertain || TrainingReportText.canConfirm(r.review) ? View.VISIBLE : View.GONE);
            b.reviewButton.setEnabled(!actionBusy);
            b.reviewButton.setText(actionBusy ? "正在提交修改…" : reviewUncertain ? "刷新调整状态" : "确认修改计划");
        } else if ("pending".equals(r.status)) {
            if (foreground) handler.postDelayed(poll, POLL_MS);
        }
    }

    private void showDetails() {
        b.detailsText.setVisibility(detailsExpanded ? View.VISIBLE : View.GONE);
        b.detailsButton.setText(detailsExpanded ? "收起详细记录与依据" : "展开详细记录与依据");
    }

    private void showState(String status) {
        b.loadingBlock.setVisibility("pending".equals(status) ? View.VISIBLE : View.GONE);
        b.failedBlock.setVisibility("failed".equals(status) ? View.VISIBLE : View.GONE);
        b.contentCard.setVisibility("ready".equals(status) ? View.VISIBLE : View.GONE);
        b.actions.setVisibility("ready".equals(status) ? View.VISIBLE : View.GONE);
    }
}
