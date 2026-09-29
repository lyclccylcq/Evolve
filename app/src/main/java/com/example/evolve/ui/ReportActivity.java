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
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable poll = this::load;

    public static Intent intent(Context context, long sessionId) {
        return new Intent(context, ReportActivity.class).putExtra(EXTRA_SESSION, sessionId);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        b = ActivityReportBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        sessionId = getIntent().getLongExtra(EXTRA_SESSION, -1);

        b.backButton.setOnClickListener(v -> finish());
        b.retryButton.setOnClickListener(v -> generate(false));
        b.regenerateButton.setOnClickListener(v -> generate(true));
        b.chatButton.setOnClickListener(v -> startActivity(
                ChatActivity.intent(this, ChatFragment.sessionThread(sessionId), sessionTitle)));

        api().session(sessionId).enqueue(new ApiCallback<Models.Session>(this) {
            @Override
            public void onSuccess(Models.Session s) {
                sessionTitle = s.title;
                String caption = Format.friendlyDate(s.date) + " · " + s.title;
                if (s.minutes > 0) caption += " · " + s.minutes + " 分钟";
                b.caption.setText(caption);
            }
        });
        load();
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
        api().report(sessionId).enqueue(new ApiCallback<Models.Report>(this) {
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
        showState("pending");
        api().createReport(sessionId, force).enqueue(new ApiCallback<Models.Report>(this) {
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
        if ("ready".equals(r.status)) {
            b.contentText.setText(Markdown.render(r.content,
                    (int) b.contentText.getPaint().measureText(Markdown.BULLET_PREFIX)));
        } else if ("pending".equals(r.status)) {
            handler.postDelayed(poll, POLL_MS);
        }
    }

    private void showState(String status) {
        b.loadingBlock.setVisibility("pending".equals(status) ? View.VISIBLE : View.GONE);
        b.failedBlock.setVisibility("failed".equals(status) ? View.VISIBLE : View.GONE);
        b.contentCard.setVisibility("ready".equals(status) ? View.VISIBLE : View.GONE);
        b.actions.setVisibility("ready".equals(status) ? View.VISIBLE : View.GONE);
    }
}
