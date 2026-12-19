package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;

import androidx.appcompat.app.AppCompatActivity;

import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.AccountScope;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.LatestRequest;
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
    private long reviewJobId;
    private boolean detailsExpanded;
    private boolean foreground;
    private boolean generating;
    private final LatestRequest reportRead = new LatestRequest();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable poll = this::load;

    public static Intent intent(Context context, long sessionId) {
        return new Intent(context, ReportActivity.class).putExtra(EXTRA_SESSION, sessionId)
                .putExtra("account_scope", AccountScope.forIntent(context));
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        b = ActivityReportBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        sessionId = getIntent().getLongExtra(EXTRA_SESSION, -1);
        account = ApiClient.accountKey(this);
        accountScope = AccountScope.forIntent(this);
        String expectedScope = savedInstanceState == null ? getIntent().getStringExtra("account_scope") : savedInstanceState.getString("account_scope");
        if (expectedScope != null && !expectedScope.equals(accountScope)) { finish(); return; }
        detailsExpanded = savedInstanceState != null && savedInstanceState.getBoolean("details_expanded");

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
            if (validAccount()) startActivity(PlanReviewActivity.intent(this, reviewJobId));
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
        reportRead.cancel();
        handler.removeCallbacks(poll);
        super.onStop();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putBoolean("details_expanded", detailsExpanded);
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
        super.onDestroy();
    }

    private Api api() {
        return ApiClient.get(this);
    }

    private void load() {
        if (!validAccount() || !foreground || generating) return;
        reportRead.enqueue(api().report(sessionId), new ApiCallback<Models.Report>(this) {
            @Override
            public void onSuccess(Models.Report r) {
                if ("none".equals(r.status) || "outdated".equals(r.status)) {
                    // 还没有报告（例如以前的训练），或者训练完成后又补记了内容：点进来就重新生成
                    generate(false);
                } else {
                    render(r);
                }
            }

            @Override
            public void onError(String message) {
                super.onError(message);
                showState("failed");
            }
        });
    }

    private void generate(boolean force) {
        if (!validAccount() || generating) return;
        handler.removeCallbacks(poll);
        reportRead.cancel();
        generating = true;
        showState("pending");
        api().createReport(sessionId, force).enqueue(new ApiCallback<Models.Report>(this) {
            @Override public void onFinally() {
                generating = false;
            }

            @Override
            public void onSuccess(Models.Report r) {
                render(r);
            }

            @Override
            public void onError(String message) {
                super.onError(message);
                showState("failed");
            }
        });
    }

    private void render(Models.Report r) {
        handler.removeCallbacks(poll);
        showState(r.status);
        if ("failed".equals(r.status) && r.content != null && !r.content.isEmpty()) {
            b.contentCard.setVisibility(View.VISIBLE);
            b.contentText.setText(r.content);
            b.detailsButton.setVisibility(View.GONE);
            b.detailsText.setVisibility(View.GONE);
            b.reviewButton.setVisibility(View.GONE);
        }
        if ("ready".equals(r.status)) {
            b.contentText.setText(Markdown.render(r.content,
                    (int) b.contentText.getPaint().measureText(Markdown.BULLET_PREFIX)));
            boolean hasDetails = r.details != null && !r.details.isEmpty();
            b.detailsButton.setVisibility(hasDetails ? View.VISIBLE : View.GONE);
            b.detailsText.setText(hasDetails ? Markdown.render(r.details,
                    (int) b.detailsText.getPaint().measureText(Markdown.BULLET_PREFIX)) : "");
            if (!hasDetails) detailsExpanded = false;
            showDetails();
            reviewJobId = r.review == null ? 0 : r.review.id;
            b.reviewButton.setVisibility(reviewJobId > 0 ? View.VISIBLE : View.GONE);
            b.reviewButton.setText(r.review != null && r.review.canApply ? "有调整建议 · 去看看" : "看计划建议");
        } else if ("pending".equals(r.status)) {
            if (foreground) handler.postDelayed(poll, POLL_MS);
        }
    }

    private void showDetails() {
        b.detailsText.setVisibility(detailsExpanded ? View.VISIBLE : View.GONE);
        b.detailsButton.setText(detailsExpanded ? "收起记录" : "看训练记录");
    }

    private void showState(String status) {
        b.loadingBlock.setVisibility("pending".equals(status) ? View.VISIBLE : View.GONE);
        b.failedBlock.setVisibility("failed".equals(status) ? View.VISIBLE : View.GONE);
        b.contentCard.setVisibility("ready".equals(status) ? View.VISIBLE : View.GONE);
        b.actions.setVisibility("ready".equals(status) ? View.VISIBLE : View.GONE);
    }
}
