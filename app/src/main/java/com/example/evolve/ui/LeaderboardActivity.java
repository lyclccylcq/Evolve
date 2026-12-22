package com.example.evolve.ui;

import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.text.SpannableString;
import android.text.Spanned;
import android.text.style.RelativeSizeSpan;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.app.AlertDialog;
import androidx.core.widget.TextViewCompat;

import com.example.evolve.R;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.LatestRequest;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.data.Models.LeaderboardEntry;
import com.example.evolve.databinding.ItemPodiumBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;
import com.google.android.material.imageview.ShapeableImageView;
import com.example.evolve.databinding.ActivityLeaderboardBinding;
import com.example.evolve.databinding.ItemLeaderboardBinding;

/** 日 / 周 / 月训练容量榜；旧请求不会覆盖新周期或新账号的内容。 */
public class LeaderboardActivity extends AppCompatActivity {
    private ActivityLeaderboardBinding b;
    private String period = "week";
    private int offset;
    private Boolean expanded;
    private String rules;
    private AlertDialog detailsDialog;
    private final PixelAvatars avatars = new PixelAvatars();
    private final LatestRequest request = new LatestRequest();

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (!ApiClient.isConfigured(this)) {
            AccountSession.openWelcome(this);
            return;
        }
        if (state != null) {
            if (state.containsKey("expanded")) expanded = state.getBoolean("expanded");
            period = state.getString("period", "week");
            if (!"day".equals(period) && !"month".equals(period)) period = "week";
            offset = Math.max(-3650, Math.min(0, state.getInt("offset", 0)));
        }
        b = ActivityLeaderboardBinding.inflate(getLayoutInflater());
        setContentView(b.getRoot());
        InsetsUtil.apply(b.root, null);
        b.backButton.setOnClickListener(v -> finish());
        rules = getString(R.string.leaderboard_rules);
        b.rulesButton.setOnClickListener(v -> showDetails("榜单规则", rules));
        b.periodGroup.check("day".equals(period) ? R.id.chip_day
                : "month".equals(period) ? R.id.chip_month : R.id.chip_week);
        b.periodGroup.addOnButtonCheckedListener((group, id, checked) -> {
            if (!checked) return;
            expanded = null;
            period = id == R.id.chip_day ? "day" : id == R.id.chip_month ? "month" : "week";
            offset = 0;
            load();
        });
        b.prevButton.setOnClickListener(v -> { if (offset > -3650) { offset--; expanded = null; load(); } });
        b.nextButton.setOnClickListener(v -> { if (offset < 0) { offset++; expanded = null; load(); } });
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
        if (expanded != null) state.putBoolean("expanded", expanded);
        state.putString("period", period);
        state.putInt("offset", offset);
        super.onSaveInstanceState(state);
    }

    @Override protected void onPause() {
        cancelRequest();
        if (detailsDialog != null) detailsDialog.dismiss();
        super.onPause();
    }

    @Override protected void onDestroy() {
        cancelRequest();
        super.onDestroy();
    }

    private void cancelRequest() {
        request.cancel();
        if (b != null) b.swipe.setRefreshing(false);
    }

    private void load() {
        cancelRequest();
        b.loading.setVisibility(View.VISIBLE);
        b.failedBlock.setVisibility(View.GONE);
        b.contentBlock.setVisibility(View.GONE);
        b.entriesContainer.removeAllViews();
        b.idleContainer.removeAllViews();
        b.idleFaces.removeAllViews();
        b.podium.removeAllViews();
        b.idleToggle.setOnClickListener(null);
        b.rangeText.setText(R.string.leaderboard_loading);
        b.prevButton.setEnabled(offset > -3650);
        b.nextButton.setEnabled(offset < 0);
        b.nextButton.setAlpha(offset < 0 ? 1f : .3f);
        b.prevButton.setAlpha(offset > -3650 ? 1f : .3f);
        request.enqueue(ApiClient.get(this).leaderboard(period, offset), new ApiCallback<Models.Leaderboard>(this) {
            @Override public void onFinally() {
                b.loading.setVisibility(View.GONE);
                b.swipe.setRefreshing(false);
            }

            @Override public void onSuccess(Models.Leaderboard data) {
                if (data == null || data.entries == null || data.start == null || data.end == null
                        || !period.equals(data.period) || data.offset != offset) {
                    showError(getString(R.string.leaderboard_incomplete));
                    return;
                }
                render(data);
            }

            @Override public void onError(String message) {
                showError(message);
            }
        });
    }

    private void showError(String message) {
        b.rangeText.setText("");
        b.contentBlock.setVisibility(View.GONE);
        b.failedBlock.setVisibility(View.VISIBLE);
        b.errorText.setText(message);
    }

    private int dp(int value) { return HonorArt.dp(b.root, value); }

    private void render(Models.Leaderboard data) {
        String range = data.start.equals(data.end) ? data.start : data.start + " – "
                + (data.start.length() == 10 && data.end.length() == 10 && data.start.regionMatches(0, data.end, 0, 5)
                ? data.end.substring(5) : data.end);
        b.rangeText.setText(range);
        b.contentBlock.setVisibility(View.VISIBLE);
        rules = getString(R.string.leaderboard_rules) + "\n\n" + getString(R.string.leaderboard_timezone, data.timezone);

        Configuration screen = getResources().getConfiguration();
        int width = screen.screenWidthDp;
        boolean columns = width >= 360 && screen.fontScale <= 1.15f
                && (width - 44) / 3 >= 38 + 64 * screen.fontScale;
        LeaderboardPresentation board = new LeaderboardPresentation(data, columns);
        int count = board.active.size();
        b.participantsText.setText(data.title + " · " + count + " 人训练"
                + (board.idle.isEmpty() ? "" : " / 共 " + data.participants + " 人"));
        b.podium.setVisibility(board.podium.isEmpty() ? View.GONE : View.VISIBLE);
        for (LeaderboardEntry entry : board.podium) addMedalist(entry, board.podium.size());
        b.emptyText.setVisibility(count == 0 ? View.VISIBLE : View.GONE);
        b.standing.setVisibility(count > 0 && (!board.progress.isEmpty() || !board.gap.isEmpty()) ? View.VISIBLE : View.GONE);
        b.standing.setOrientation(width < 380 || screen.fontScale > 1.1f ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rankSize = (LinearLayout.LayoutParams) b.myRank.getLayoutParams();
        boolean vertical = b.standing.getOrientation() == LinearLayout.VERTICAL;
        rankSize.width = vertical ? ViewGroup.LayoutParams.WRAP_CONTENT : 0;
        rankSize.weight = vertical ? 0 : 1;
        b.standing.setBackground(HonorArt.tile(b.standing, getColor(R.color.primary), 12, .055f, 0));
        b.myRank.setText(board.progress);
        b.myGap.setText(board.gap);
        b.myGap.setVisibility(board.gap.isEmpty() ? View.GONE : View.VISIBLE);
        for (LeaderboardEntry entry : board.active) {
            if (!board.podium.contains(entry)) addRow(entry, b.entriesContainer);
        }
        boolean hasIdle = !board.idle.isEmpty();
        b.idleToggle.setVisibility(hasIdle ? View.VISIBLE : View.GONE);
        b.idleContainer.setVisibility(View.GONE);
        if (!hasIdle) return;
        if (expanded == null) expanded = count <= 1 && board.idle.size() <= 5
                && screen.screenHeightDp >= 760 && screen.fontScale <= 1.1f;
        String group = "未训练 · " + board.idle.size() + " 人"
                + (board.idle.contains(board.mine) ? "（含我）" : "");
        b.idleCount.setText(group);
        for (int i = 0; i < Math.min(3, board.idle.size()); i++) {
            ShapeableImageView face = new ShapeableImageView(this);
            face.setShapeAppearanceModel(face.getShapeAppearanceModel().withCornerSize(dp(9)));
            LinearLayout.LayoutParams size = new LinearLayout.LayoutParams(dp(26), dp(26));
            if (i > 0) size.setMarginStart(dp(-6));
            face.setPadding(dp(1), dp(1), dp(1), dp(1));
            face.setStrokeColor(ColorStateList.valueOf(getColor(R.color.bg)));
            face.setStrokeWidth(dp(2));
            avatars.bind(face, PixelAvatars.index(board.idle.get(i).avatarId));
            b.idleFaces.addView(face, size);
        }
        b.idleToggle.setOnClickListener(v -> {
            expanded = !expanded;
            showIdle(board);
        });
        showIdle(board);
    }

    private void showIdle(LeaderboardPresentation board) {
        if (expanded && b.idleContainer.getChildCount() == 0) {
            for (LeaderboardEntry entry : board.idle) addRow(entry, b.idleContainer);
        }
        b.idleContainer.setVisibility(expanded ? View.VISIBLE : View.GONE);
        b.idleFaces.setVisibility(expanded ? View.GONE : View.VISIBLE);
        b.idleAction.setText(expanded ? "收起" : "展开");
        b.idleChevron.setRotation(expanded ? -90 : 90);
        b.idleToggle.setContentDescription(b.idleCount.getText() + "，" + b.idleAction.getText());
    }

    private void addMedalist(LeaderboardEntry entry, int count) {
        ItemPodiumBinding slot = ItemPodiumBinding.inflate(getLayoutInflater(), b.podium, false);
        LinearLayout tile = slot.getRoot();
        int shade = HonorArt.medal(tile, entry.rank);
        boolean gold = entry.rank == 1;
        boolean solo = count == 1;
        LinearLayout.LayoutParams params = (LinearLayout.LayoutParams) tile.getLayoutParams();
        if (b.podium.getChildCount() > 0) params.setMarginStart(dp(6));
        tile.setBackground(HonorArt.tile(tile, shade, 16, gold ? .19f : .12f, gold ? .36f : .20f));
        slot.crown.setVisibility(gold ? View.VISIBLE : View.GONE);
        if (gold) HonorArt.crown(slot.crown);
        if (solo) slot.stage.setBackground(HonorArt.laurels(shade));
        int size = dp(solo ? 72 : gold ? 62 : 52);
        slot.avatar.getLayoutParams().width = size;
        slot.avatar.getLayoutParams().height = size;
        slot.avatar.setStrokeColor(ColorStateList.valueOf(shade));
        slot.entryRank.setText(solo ? "第 1 名" : String.valueOf(entry.rank));
        GradientDrawable rank = new GradientDrawable();
        rank.setCornerRadius(dp(6));
        rank.setColor(shade);
        slot.entryRank.setBackground(rank);
        slot.entryRank.setTextColor(getColor(R.color.bg));
        if (count < 3) {
            slot.entryName.setTextSize(17);
            TextViewCompat.setAutoSizeTextTypeUniformWithConfiguration(slot.entryVolume, 12,
                    solo ? 24 : 20, 1, TypedValue.COMPLEX_UNIT_SP);
        }
        slot.entryVolume.setTextColor(shade);
        bindEntry(entry, tile, slot.avatar, slot.entryName, slot.entryMe, slot.entryTitle,
                slot.entryVolume, slot.entryMeta);
        b.podium.addView(tile);
    }

    private void addRow(LeaderboardEntry entry, LinearLayout list) {
        ItemLeaderboardBinding row = ItemLeaderboardBinding.inflate(getLayoutInflater(), list, false);
        LinearLayout tile = row.getRoot();
        if (list.getChildCount() > 0) {
            View line = new View(this);
            line.setBackgroundColor(getColor(R.color.line));
            LinearLayout.LayoutParams divider = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(1));
            divider.setMarginStart(dp(80));
            divider.setMarginEnd(dp(12));
            list.addView(line, divider);
        }
        row.entryRank.setText(String.valueOf(entry.rank));
        boolean idle = entry.sets == 0;
        if (!idle && entry.rank <= 3 && entry.volume > 0) {
            int shade = HonorArt.medal(tile, entry.rank);
            row.entryRank.setTextColor(shade);
            row.entryRank.setBackground(HonorArt.tile(tile, shade, 9, .16f, .4f));
        } else row.entryRank.setTextColor(getColor(R.color.ink3));
        if (entry.isMe) {
            row.avatar.setStrokeColor(ColorStateList.valueOf(getColor(R.color.primary)));
            row.avatar.setStrokeWidth(dp(2));
        }
        bindEntry(entry, tile, row.avatar, row.entryName, row.entryMe, row.entryTitle,
                row.entryVolume, row.entryMeta);
        if (idle) {
            // 同一组的 0 kg 和 0 次不逐行重复。保留原始名次和身份。
            row.numbers.setVisibility(View.GONE);
            Configuration config = getResources().getConfiguration();
            if (config.screenWidthDp >= 350 && config.fontScale <= 1.15f) {
                // 空闲行只保留一行。窄屏和大字号仍将称号放在用户名下面。
                tile.setMinimumHeight(dp(52));
                row.avatar.getLayoutParams().height = row.avatar.getLayoutParams().width = dp(34);
                row.identityBlock.setOrientation(LinearLayout.HORIZONTAL);
                row.identityBlock.setGravity(Gravity.CENTER_VERTICAL);
                LinearLayout.LayoutParams name = (LinearLayout.LayoutParams) row.nameLine.getLayoutParams();
                name.width = 0;
                name.weight = 1;
                LinearLayout.LayoutParams badge = (LinearLayout.LayoutParams) row.entryTitle.getLayoutParams();
                badge.topMargin = 0;
                badge.setMarginStart(dp(6));
            }
        } else {
            int limit = dp(Math.min(140, getResources().getConfiguration().screenWidthDp / 3));
            row.entryVolume.setMaxWidth(limit);
            row.entryMeta.setMaxWidth(limit);
        }
        list.addView(tile);
    }

    private void bindEntry(LeaderboardEntry entry, View tile, ImageView avatar, TextView name, TextView me,
                           TextView badge, TextView volume, TextView meta) {
        avatars.bind(avatar, PixelAvatars.index(entry.avatarId));
        name.setText(entry.name);
        me.setVisibility(entry.isMe ? View.VISIBLE : View.GONE);
        boolean titled = !Format.isBlank(entry.title);
        badge.setVisibility(titled ? View.VISIBLE : View.GONE);
        Honor honor = Honor.of(entry.titleId);
        if (titled) HonorArt.label(badge, honor, entry.title);
        String weight = LeaderboardPresentation.kg(entry.volume);
        SpannableString amount = new SpannableString(weight);
        amount.setSpan(new RelativeSizeSpan(.69f), weight.length() - 2, weight.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        volume.setText(amount);
        meta.setText(entry.sessions + " 次 · " + entry.sets + " 组");
        String records = weight + "  ·  " + entry.sessions + " 次训练  ·  " + entry.sets + " 组";
        String heading = entry.name + (entry.isMe ? "（我）" : "");
        String title = titled ? (entry.titleId == null ? "" : honor.grade.label + " · ") + entry.title : "";
        String details = "第 " + entry.rank + " 名\n" + records + (titled ? "\n\n佩戴称号    " + title : "");
        tile.setContentDescription(heading + "，" + details);
        tile.setOnClickListener(v -> showDetails(heading, details));
    }

    private void showDetails(String heading, String message) {
        if (detailsDialog != null) detailsDialog.dismiss();
        detailsDialog = new MaterialAlertDialogBuilder(this).setTitle(heading)
                .setMessage(message).setPositiveButton("知道了", null).show();
    }
}
