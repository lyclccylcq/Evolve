package com.example.evolve.ui;

import android.os.Bundle;
import android.view.View;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;

import com.example.evolve.R;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ActivityLeaderboardBinding;
import com.example.evolve.databinding.ItemLeaderboardBinding;

import retrofit2.Call;

/** 日 / 周 / 月训练容量榜；旧请求不会覆盖新周期或新账号的内容。 */
public class LeaderboardActivity extends AppCompatActivity {
    private ActivityLeaderboardBinding b;
    private String period = "week";
    private int offset;
    private int generation;
    private Call<Models.Leaderboard> request;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (!ApiClient.isConfigured(this)) {
            AccountSession.openWelcome(this);
            return;
        }
        if (state != null) {
            period = state.getString("period", "week");
            if (!"day".equals(period) && !"month".equals(period)) period = "week";
            offset = Math.max(-3650, Math.min(0, state.getInt("offset", 0)));
        }
        b = ActivityLeaderboardBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        b.backButton.setOnClickListener(v -> finish());
        b.periodGroup.check("day".equals(period) ? R.id.chip_day
                : "month".equals(period) ? R.id.chip_month : R.id.chip_week);
        b.periodGroup.setOnCheckedStateChangeListener((group, ids) -> {
            if (ids.isEmpty()) return;
            int id = ids.get(0);
            period = id == R.id.chip_day ? "day" : id == R.id.chip_month ? "month" : "week";
            offset = 0;
            load();
        });
        b.prevButton.setOnClickListener(v -> { if (offset > -3650) { offset--; load(); } });
        b.nextButton.setOnClickListener(v -> { if (offset < 0) { offset++; load(); } });
        b.retryButton.setOnClickListener(v -> load());
        b.swipe.setOnRefreshListener(this::load);
    }

    @Override protected void onResume() {
        super.onResume();
        if (b == null) return;
        if (!ApiClient.isConfigured(this)) { AccountSession.openWelcome(this); return; }
        load();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putString("period", period);
        state.putInt("offset", offset);
        super.onSaveInstanceState(state);
    }

    @Override protected void onPause() {
        cancelRequest();
        super.onPause();
    }

    @Override protected void onDestroy() {
        cancelRequest();
        super.onDestroy();
    }

    private void cancelRequest() {
        generation++;
        if (request != null) request.cancel();
        request = null;
        if (b != null) b.swipe.setRefreshing(false);
    }

    private void load() {
        cancelRequest();
        final int expected = generation;
        b.loading.setVisibility(View.VISIBLE);
        b.failedBlock.setVisibility(View.GONE);
        b.contentBlock.setVisibility(View.GONE);
        b.entriesContainer.removeAllViews();
        b.rangeText.setText(R.string.leaderboard_loading);
        b.prevButton.setEnabled(offset > -3650);
        b.nextButton.setEnabled(offset < 0);
        request = ApiClient.get(this).leaderboard(period, offset);
        request.enqueue(new ApiCallback<Models.Leaderboard>(this) {
            @Override public void onFinally() {
                if (expected != generation) return;
                request = null;
                b.loading.setVisibility(View.GONE);
                b.swipe.setRefreshing(false);
            }

            @Override public void onSuccess(Models.Leaderboard data) {
                if (expected != generation) return;
                if (data == null || data.entries == null || data.start == null || data.end == null
                        || !period.equals(data.period) || data.offset != offset) {
                    showError(getString(R.string.leaderboard_incomplete));
                    return;
                }
                render(data);
            }

            @Override public void onError(String message) {
                if (expected == generation) showError(message);
            }
        });
    }

    private void showError(String message) {
        b.rangeText.setText("");
        b.contentBlock.setVisibility(View.GONE);
        b.failedBlock.setVisibility(View.VISIBLE);
        b.errorText.setText(message);
    }

    private void render(Models.Leaderboard data) {
        b.rangeText.setText(data.start.equals(data.end) ? data.start : data.start + " – " + data.end);
        b.contentBlock.setVisibility(View.VISIBLE);
        b.participantsText.setText(getString(R.string.leaderboard_people, data.title, data.participants));
        b.timezoneText.setText(getString(R.string.leaderboard_timezone, data.timezone));
        boolean empty = data.entries.isEmpty();
        b.emptyText.setVisibility(empty ? View.VISIBLE : View.GONE);
        b.entriesCard.setVisibility(empty ? View.GONE : View.VISIBLE);
        b.myRank.setText(R.string.leaderboard_unranked);
        b.mySummary.setText(R.string.leaderboard_unranked_hint);
        for (Models.LeaderboardEntry entry : data.entries) {
            ItemLeaderboardBinding row = ItemLeaderboardBinding.inflate(getLayoutInflater(), b.entriesContainer, true);
            row.entryRank.setText(String.valueOf(entry.rank));
            row.entryName.setText(entry.name);
            row.entryMeta.setText(getString(R.string.leaderboard_records, entry.sessions, entry.sets));
            row.entryVolume.setText(Format.num(entry.volume));
            row.entryMe.setVisibility(entry.isMe ? View.VISIBLE : View.GONE);
            if (entry.isMe) {
                row.getRoot().setBackgroundColor(ContextCompat.getColor(this, R.color.accent_soft));
                b.myRank.setText(getString(R.string.leaderboard_rank_number, entry.rank));
                b.mySummary.setText(getString(R.string.leaderboard_my_records, Format.num(entry.volume), entry.sets));
            }
        }
    }
}
