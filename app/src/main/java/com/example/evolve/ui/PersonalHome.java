package com.example.evolve.ui;

import android.content.Context;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout;

import com.example.evolve.R;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.LatestRequest;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.ViewPersonalHomeBinding;

import java.util.Calendar;
import java.util.Collections;

import retrofit2.Call;

/** 只在主页可见时刷新。写入完成后采用服务端快照，不在本地累加天数。 */
final class PersonalHome {
    private final Fragment owner;
    private final ViewPersonalHomeBinding b;
    private final SwipeRefreshLayout swipe;
    private final Context context;
    private final String account;
    private final PixelAvatars avatars = new PixelAvatars();
    private final LatestRequest read = new LatestRequest();
    private final Runnable midnight = this::refresh;
    private Models.Personal state;
    private enum Action { READ, CHECK_IN, EQUIP, RENAME }
    private PersonalSheet sheet;
    private DisplayName editor;
    private boolean active;
    private boolean saving;

    PersonalHome(Fragment owner, ViewPersonalHomeBinding binding, SwipeRefreshLayout swipe) {
        this.owner = owner;
        this.b = binding;
        this.swipe = swipe;
        context = owner.requireContext();
        account = ApiClient.accountKey(context);
        b.nickname.setOnClickListener(v -> {
            if (!canEdit()) return;
            editor = new DisplayName(context, state.name, name -> {
                if (canEdit()) submit(ApiClient.get(context).rename(Collections.singletonMap("name", name)), Action.RENAME);
                else closeEditor();
            });
        });
        b.avatarButton.setOnClickListener(v -> chooseAvatar());
        b.goalsButton.setOnClickListener(v -> {
            if (canEdit()) owner.startActivity(GoalsActivity.intent(context));
        });
        b.titleButton.setOnClickListener(v -> openTitles(true));
        b.titles.setOnClickListener(v -> openTitles(false));
        b.checkIn.setOnClickListener(v -> {
            if (state == null) refresh();
            else if (canEdit() && !state.checkedIn()) {
                submit(ApiClient.get(context).checkIn(Collections.emptyMap()), Action.CHECK_IN);
            }
        });
        enableActions(false);
    }

    void refresh() {
        if (!account.equals(ApiClient.accountKey(context))) return;
        active = true;
        if (saving) return;
        if (state != null && !state.today.equals(Format.isoDate(Calendar.getInstance()))) {
            enableActions(false);
        }
        if (state == null) {
            avatars.bind(b.avatar, 0);
            b.total.setText("正在加载…");
            b.checkIn.setEnabled(false);
        }
        swipe.setRefreshing(true);
        read.enqueue(ApiClient.get(context).personal(), callback(Action.READ));
    }

    void pause() {
        active = false;
        closeEditor();
        read.cancel();
        b.getRoot().removeCallbacks(midnight);
        if (sheet != null) {
            sheet.dismiss();
            sheet = null;
        }
        swipe.setRefreshing(false);
    }

    private void closeEditor() {
        if (editor != null) editor.dismiss();
        editor = null;
    }

    private boolean canEdit() {
        return active && state != null && !saving && account.equals(ApiClient.accountKey(context));
    }

    private void openTitles(boolean showCurrent) {
        if (!canEdit()) return;
        owner.startActivity(new Intent(context, TitlesActivity.class)
                .putExtra(TitlesActivity.SERIES, showCurrent ? state.activeSeries() : "days"));
    }

    private void chooseAvatar() {
        if (!canEdit()) return;
        sheet = new PersonalSheet(context, id -> {
            if (canEdit()) submit(ApiClient.get(context).equip(Collections.singletonMap("avatar_id", id)), Action.EQUIP);
        });
        sheet.avatars(avatars, state.avatarId);
    }

    private void enableActions(boolean enabled) {
        b.nickname.setEnabled(enabled);
        b.avatarButton.setEnabled(enabled);
        b.titleButton.setEnabled(enabled);
        b.titles.setEnabled(enabled);
        b.goalsButton.setEnabled(enabled);
        b.checkIn.setEnabled(enabled && state != null && !state.checkedIn());
    }

    private void submit(Call<Models.Personal> call, Action action) {
        saving = true;
        read.cancel();
        enableActions(false);
        if (action == Action.CHECK_IN) b.checkIn.setText("签到中…");
        swipe.setRefreshing(true);
        call.enqueue(callback(action));
    }

    private ApiCallback<Models.Personal> callback(Action action) {
        boolean write = action != Action.READ;
        boolean checkIn = action == Action.CHECK_IN;
        return new ApiCallback<Models.Personal>(owner) {
            @Override public void onFinally() {
                if (write) saving = false;
                if (active) swipe.setRefreshing(false);
            }

            @Override public void onSuccess(Models.Personal body) {
                if (!active) return;
                if (body == null || !body.isComplete()) {
                    onError("未收到完整的个人资料");
                    return;
                }
                Models.PersonalTitle next = state == null ? null : state.nextTitle();
                state = body;
                render();
                if (action == Action.RENAME) {
                    closeEditor();
                    Toast.makeText(context, "用户名已更新", Toast.LENGTH_SHORT).show();
                } else if (checkIn && next != null && next.days <= body.totalDays) {
                    b.nextTitle.setText("已解锁「" + next.name + "」，去佩戴");
                    Toast.makeText(context, "签到成功，解锁「" + next.name + "」", Toast.LENGTH_SHORT).show();
                } else if (write) {
                    Toast.makeText(context, checkIn ? "签到成功" : "已更换", Toast.LENGTH_SHORT).show();
                }
            }

            @Override public void onError(String message) {
                if (!active) return;
                if (action == Action.RENAME && editor != null) {
                    enableActions(true);
                    editor.failed(message);
                    return;
                }
                closeEditor();
                state = null;
                enableActions(false);
                b.getRoot().removeCallbacks(midnight);
                b.nickname.setText("训练者");
                b.nickname.setContentDescription(null);
                avatars.bind(b.avatar, 0);
                b.avatarButton.setContentDescription("选择像素头像");
                b.identity.setBackground(null);
                HonorArt.label(b.titleButton, Honor.of(null), "称号馆");
                b.goalsButton.setVisibility(android.view.View.GONE);
                b.titleButton.setIconResource(R.drawable.ic_pixel_crown);
                b.titleButton.setContentDescription(null);
                b.streak.setText("每日签到");
                b.total.setText(write ? "保存结果待确认" : "暂时无法同步");
                b.week.removeAllViews();
                b.nextTitle.setText("请重试");
                b.checkIn.setText("重新加载");
                b.checkIn.setEnabled(true);
                b.checkIn.setBackgroundTintList(ColorStateList.valueOf(color(R.color.primary)));
                b.checkIn.setTextColor(color(R.color.on_primary));
                if (sheet != null) sheet.dismiss();
                super.onError(message);
            }
        };
    }

    private void render() {
        Models.GoalPlan plan = state.goalPlan;
        b.goalsButton.setVisibility(plan == null ? android.view.View.GONE : android.view.View.VISIBLE);
        if (plan != null) {
            b.goalSummary.setText(plan.mode == null ? "选择减脂或增强力量" : plan.summary);
            b.goalNote.setText(!Format.isBlank(plan.reminder) ? plan.reminder
                    : plan.mode == null ? "设定目标和周期，由教练制定周计划" : plan.note + "  ·  " + plan.progress);
        }
        int index = PixelAvatars.index(state.avatarId);
        avatars.bind(b.avatar, index);
        b.avatarButton.setContentDescription("更换头像，当前为" + PixelAvatars.name(index));
        b.nickname.setText(state.name);
        b.nickname.setContentDescription("修改用户名，当前为" + state.name);
        Honor active = Honor.of(state.currentTitle().id);
        b.identity.setBackground(HonorArt.tile(b.identity, HonorArt.ink(b.identity, active), 18, .12f, .18f));
        HonorArt.label(b.titleButton, active, state.currentTitle().name);
        b.titleButton.setContentDescription("更换称号，当前为" + active.grade.label + "称号" + state.currentTitle().name);
        b.streak.setText("连续签到 " + state.streak + " 天");
        b.total.setText("累计签到 " + state.totalDays + " 天");
        boolean checked = state.checkedIn();
        b.checkIn.setText(checked ? "今日已签" : "今日签到");
        b.checkIn.setBackgroundTintList(ColorStateList.valueOf(checked ? 0x24ffffff : color(R.color.primary)));
        b.checkIn.setTextColor(color(checked ? R.color.training_panel_ink : R.color.on_primary));
        Models.PersonalTitle next = state.nextTitle();
        b.nextTitle.setText(next == null ? "已集齐全部签到称号"
                : "再签 " + (next.days - state.totalDays) + " 天解锁「" + next.name + "」");
        renderWeek();
        enableActions(true);
        Calendar tomorrow = Calendar.getInstance();
        tomorrow.add(Calendar.DATE, 1);
        tomorrow.set(Calendar.HOUR_OF_DAY, 0);
        tomorrow.set(Calendar.MINUTE, 0);
        tomorrow.set(Calendar.SECOND, 1);
        b.getRoot().removeCallbacks(midnight);
        b.getRoot().postDelayed(midnight, tomorrow.getTimeInMillis() - System.currentTimeMillis());
    }

    private void renderWeek() {
        b.week.removeAllViews();
        Calendar day = Format.parseDate(state.today);
        day.add(Calendar.DATE, -state.todayIndex);
        for (int i = 0; i < state.week.length; i++, day.add(Calendar.DATE, 1)) {
            boolean today = i == state.todayIndex;
            boolean signed = state.week[i];
            LinearLayout column = new LinearLayout(context);
            column.setOrientation(LinearLayout.VERTICAL);
            column.setGravity(Gravity.CENTER_HORIZONTAL);
            b.week.addView(column, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
            column.setContentDescription(Format.monthDay(day) + (today ? "，今天" : "")
                    + (signed ? "，已签到" : i <= state.todayIndex ? "，未签到" : ""));
            TextView label = new TextView(context);
            label.setText(today ? "今天" : TrainingCalendar.WEEK[i]);
            label.setTextSize(12);
            label.setTextColor(color(today ? R.color.primary : R.color.training_panel_secondary));
            label.setPadding(0, 0, 0, dp(7));
            column.addView(label);
            GradientDrawable tile = new GradientDrawable();
            tile.setCornerRadius(dp(8));
            tile.setColor(signed ? color(R.color.primary) : 0x19ffffff);
            if (today && !signed) tile.setStroke(dp(2), color(R.color.primary));
            if (signed) {
                ImageView tick = new ImageView(context);
                tick.setImageResource(R.drawable.ic_pixel_stamp);
                tick.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
                tick.setBackground(tile);
                column.addView(tick, dp(30), dp(30));
            } else {
                TextView date = new TextView(context);
                date.setText(String.valueOf(day.get(Calendar.DAY_OF_MONTH)));
                date.setTextColor(color(today ? R.color.primary : R.color.training_panel_ink));
                date.setTextSize(13);
                date.setTypeface(Typeface.DEFAULT_BOLD);
                date.setGravity(Gravity.CENTER);
                date.setBackground(tile);
                column.addView(date, dp(30), dp(30));
            }
        }
    }

    private int color(int id) { return ContextCompat.getColor(context, id); }
    private int dp(int value) { return Math.round(value * context.getResources().getDisplayMetrics().density); }
}
