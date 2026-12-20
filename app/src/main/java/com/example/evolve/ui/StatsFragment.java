package com.example.evolve.ui;

import android.content.Intent;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.R;
import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.LatestRequest;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.FragmentStatsBinding;
import com.example.evolve.databinding.ItemMenuRowBinding;
import com.example.evolve.databinding.ItemMuscleBinding;
import com.example.evolve.databinding.ViewDietStatsBinding;
import com.example.evolve.databinding.ViewMacroBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.Calendar;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 日 / 周 / 月 / 年的统计，顶部切换「训练」和「饮食」：
 * 训练看近一年的打卡图（和选的时间段无关）、次数、容量、消耗热量、肌群图和组数、训练记录；
 * 饮食看摄入、基础代谢、热量缺口、营养素和饮食记录。
 */
public class StatsFragment extends Fragment {
    /** 1 kg 脂肪约 7700 kcal */
    private static final double KCAL_PER_KG_FAT = 7700;

    private FragmentStatsBinding b;
    private final LatestRequest periodRead = new LatestRequest();
    private final LatestRequest activityRead = new LatestRequest();
    private final LatestRequest reportsRead = new LatestRequest();
    private final LatestRequest sessionRead = new LatestRequest();
    private HistoryAdapter adapter;
    private MealAdapter mealAdapter;
    private SessionSheet.Listener sheetListener;
    private boolean dietMode;
    private String period = "week";
    private int offset;
    /** 从饮食记录点进某一天时，切到「日」后要用的 offset */
    private int pendingOffset;

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentStatsBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        sheetListener = new SessionSheet.Listener() {
            @Override
            public void onReview(Models.Session s) {
                startActivity(ReportActivity.intent(requireContext(), s.id));
            }

            @Override
            public void onDelete(Models.Session s) {
                confirmDelete(s);
            }
        };
        adapter = new HistoryAdapter(new HistoryAdapter.Listener() {
            @Override
            public void onClick(Models.Session s) {
                SessionSheet.show(requireContext(), s, sheetListener);
            }

            @Override
            public void onLongPress(Models.Session s) {
                confirmDelete(s);
            }
        });
        b.list.setLayoutManager(new LinearLayoutManager(requireContext()));
        b.list.setAdapter(adapter);
        b.activityMap.setListener(this::openDay);
        b.activityWeekdays.setWeekdayLabels(true);

        b.statSessions.label.setText("训练次数");
        b.statMinutes.label.setText("训练时长");
        b.statVolume.label.setText("总容量");
        b.statCalories.label.setText("消耗热量");

        b.volumeChart.setFormatter(v -> Format.volume(v));
        b.caloriesChart.setFormatter(v -> Math.round(v) + " kcal");
        b.caloriesChart.setBarColor(ContextCompat.getColor(requireContext(), R.color.accent));

        ViewDietStatsBinding d = b.diet;
        d.statIntake.label.setText("摄入");
        d.statBmr.label.setText("基础代谢");
        d.statBurned.label.setText("训练消耗");
        d.protein.name.setText("蛋白质");
        d.carbs.name.setText("碳水");
        d.fat.name.setText("脂肪");
        d.protein.bar.setIndicatorColor(ContextCompat.getColor(requireContext(), R.color.accent));
        d.carbs.bar.setIndicatorColor(ContextCompat.getColor(requireContext(), R.color.carbs));
        d.fat.bar.setIndicatorColor(ContextCompat.getColor(requireContext(), R.color.fat));
        d.intakeChart.setFormatter(v -> Math.round(v) + " kcal");
        d.intakeChart.setBarColor(ContextCompat.getColor(requireContext(), R.color.accent));
        d.gapChart.setFormatter(v -> (v >= 0 ? "缺口 " : "盈余 ") + Math.round(Math.abs(v)) + " kcal");
        d.gapChart.setBarColor(ContextCompat.getColor(requireContext(), R.color.fat));
        d.gapChart.setNegativeColor(ContextCompat.getColor(requireContext(), R.color.accent));
        mealAdapter = new MealAdapter(meal -> { });
        d.mealList.setLayoutManager(new LinearLayoutManager(requireContext()));
        d.mealList.setAdapter(mealAdapter);

        b.leaderboardButton.setOnClickListener(v -> startActivity(
                new Intent(requireContext(), LeaderboardActivity.class)));
        b.tabTraining.setOnClickListener(v -> setDietMode(false));
        b.tabDiet.setOnClickListener(v -> setDietMode(true));
        styleTabs();

        b.periodGroup.check(R.id.chip_week);
        b.periodGroup.setOnCheckedStateChangeListener((group, ids) -> {
            if (ids.isEmpty()) return;
            int id = ids.get(0);
            period = id == R.id.chip_day ? "day" : id == R.id.chip_month ? "month" : id == R.id.chip_year ? "year" : "week";
            offset = pendingOffset;
            pendingOffset = 0;
            refresh();
        });
        b.prevButton.setOnClickListener(v -> {
            offset--;
            refresh();
        });
        b.nextButton.setOnClickListener(v -> {
            if (offset < 0) offset++;
            refresh();
        });
        b.swipe.setOnRefreshListener(this::refresh);
    }

    @Override
    public void onResume() {
        super.onResume();
        if (!isHidden()) refresh();
    }

    @Override
    public void onHiddenChanged(boolean hidden) {
        if (!hidden && b != null) refresh();
    }

    @Override
    public void onDestroyView() {
        periodRead.cancel();
        activityRead.cancel();
        reportsRead.cancel();
        sessionRead.cancel();
        b = null;
        super.onDestroyView();
    }

    private Api api() {
        return ApiClient.get(requireContext());
    }

    private void setDietMode(boolean diet) {
        if (dietMode == diet) return;
        dietMode = diet;
        styleTabs();
        refresh();
    }

    /** 选中的标签用主文字颜色，另一个用浅色 */
    private void styleTabs() {
        int on = ContextCompat.getColor(requireContext(), R.color.ink);
        int off = ContextCompat.getColor(requireContext(), R.color.ink3);
        b.tabTraining.setTextColor(dietMode ? off : on);
        b.tabDiet.setTextColor(dietMode ? on : off);
        b.tabTraining.setTextSize(dietMode ? 21 : 30);
        b.tabDiet.setTextSize(dietMode ? 30 : 21);
        b.tabTraining.setSelected(!dietMode);
        b.tabDiet.setSelected(dietMode);
        b.trainingContent.setVisibility(dietMode ? View.GONE : View.VISIBLE);
        b.diet.getRoot().setVisibility(dietMode ? View.VISIBLE : View.GONE);
    }

    private void refresh() {
        if (!ApiClient.isConfigured(requireContext())) return;
        b.nextButton.setEnabled(offset < 0);
        b.nextButton.setAlpha(offset < 0 ? 1f : 0.3f);
        b.swipe.setRefreshing(true);
        if (dietMode) {
            activityRead.cancel();
            reportsRead.cancel();
            sessionRead.cancel();
            periodRead.enqueue(api().dietStats(period, offset), new ApiCallback<Models.DietStats>(this) {
                @Override
                public void onFinally() {
                    b.swipe.setRefreshing(false);
                }

                @Override
                public void onSuccess(Models.DietStats stats) {
                    // 切换得快时，丢掉不是当前这段时间的旧结果
                    if (dietMode && stats.period.equals(period) && stats.offset == offset) renderDiet(stats);
                }
            });
            return;
        }
        periodRead.enqueue(api().stats(period, offset), new ApiCallback<Models.Stats>(this) {
            @Override
            public void onFinally() {
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(Models.Stats stats) {
                if (!dietMode && stats.period.equals(period) && stats.offset == offset) render(stats);
            }
        });
        activityRead.enqueue(api().activity(), new ApiCallback<Models.Activity>(this) {
            @Override
            public void onSuccess(Models.Activity activity) {
                renderActivity(activity);
            }
        });
        reportsRead.enqueue(api().reports(3), new ApiCallback<List<Models.Report>>(this) {
            @Override
            public void onSuccess(List<Models.Report> reports) {
                renderReports(reports);
            }
        });
    }

    // ---------- 训练打卡 ----------

    private void renderActivity(Models.Activity a) {
        String summary = a.trainedDays == 0 ? "还没有训练记录"
                : "练了 " + a.trainedDays + " 天" + (a.streakWeeks > 1 ? " · 已经连续 " + a.streakWeeks + " 周" : "");
        b.activitySummary.setText(summary);
        b.activityMap.setContentDescription("训练打卡，" + summary);
        b.activityMap.setData(a);
        // 默认看最近几周
        b.activityScroll.post(() -> {
            if (b != null) b.activityScroll.fullScroll(View.FOCUS_RIGHT);
        });
    }

    /** 点打卡图上练过的一天：打开那天的训练（一天练了几次就打开最后一次） */
    private void openDay(Models.ActivityDay day) {
        if (day.sessionIds.isEmpty()) return;
        long id = day.sessionIds.get(day.sessionIds.size() - 1);
        sessionRead.enqueue(api().session(id), new ApiCallback<Models.Session>(this) {
            @Override
            public void onSuccess(Models.Session s) {
                SessionSheet.show(requireContext(), s, sheetListener);
            }
        });
    }

    /** 最近几份训练报告，点开看全文 */
    private void renderReports(List<Models.Report> reports) {
        boolean any = reports != null && !reports.isEmpty();
        b.reportLabel.setVisibility(any ? View.VISIBLE : View.GONE);
        b.reportCard.setVisibility(any ? View.VISIBLE : View.GONE);
        b.reportContainer.removeAllViews();
        if (!any) return;
        for (int i = 0; i < reports.size(); i++) {
            Models.Report r = reports.get(i);
            if (i > 0) b.reportContainer.addView(divider());
            ItemMenuRowBinding row = ItemMenuRowBinding.inflate(getLayoutInflater(), b.reportContainer, true);
            row.title.setText(Format.friendlyDate(r.date) + " · " + r.title);
            row.subtitle.setText("ready".equals(r.status) ? summaryOf(r.content)
                    : "pending".equals(r.status) ? "正在生成…"
                    : "outdated".equals(r.status) ? "训练记录有更新，点开重新生成"
                    : "生成失败，点开重试");
            row.subtitle.setMaxLines(2);
            row.getRoot().setOnClickListener(v -> startActivity(ReportActivity.intent(requireContext(), r.sessionId)));
        }
    }

    /** 报告的第一句要点：去掉小标题和列表符号 */
    private static String summaryOf(String content) {
        if (content == null) return "";
        for (String line : content.split("\n")) {
            String text = line.replace("**", "").replaceFirst("^\\s*[-*•]\\s*", "").trim();
            if (!text.isEmpty() && !text.equals("一句话总结") && !text.endsWith("：") && text.length() > 6) return text;
        }
        return "";
    }

    private void render(Models.Stats s) {
        b.rangeText.setText(s.subtitle);

        Models.StatsTotals t = s.totals;
        b.statSessions.value.setText(Spans.withUnit(String.valueOf(t.sessions), "次"));
        b.statMinutes.value.setText(t.minutes >= 60
                ? Spans.withUnit(Format.num(Math.round(t.minutes / 6.0) / 10.0), "小时")
                : Spans.withUnit(String.valueOf(t.minutes), "分钟"));
        b.statVolume.value.setText(Spans.splitUnit(Format.volume(t.volume)));
        b.statCalories.value.setText(Spans.withUnit(String.valueOf(Math.round(t.calories)), "kcal"));

        int n = s.buckets.size();
        String[] labels = new String[n];
        float[] volume = new float[n];
        float[] calories = new float[n];
        for (int i = 0; i < n; i++) {
            Models.Bucket bucket = s.buckets.get(i);
            labels[i] = bucket.label;
            volume[i] = (float) bucket.volume;
            calories[i] = (float) bucket.calories;
        }
        int current = s.currentIndex == null ? -1 : s.currentIndex;
        b.volumeChart.setData(labels, volume, current);
        b.caloriesChart.setData(labels, calories, current);
        b.trainingCharts.setVisibility("day".equals(s.period) ? View.GONE : View.VISIBLE);

        renderMuscles(s);
        adapter.submit(s.sessions);
        b.emptyText.setText("day".equals(s.period) ? "这天没有训练记录。" : "这段时间没有训练记录。");
        b.emptyText.setVisibility(s.sessions.isEmpty() ? View.VISIBLE : View.GONE);
    }

    /** 每个肌群一行：按周看显示组数，按月 / 年看显示每周平均组数；标出每周 10–20 组的建议区间 */
    private void renderMuscles(Models.Stats s) {
        boolean day = "day".equals(s.period);
        boolean weekly = day || "week".equals(s.period);
        b.muscleLabel.setText(day ? "肌群训练量 · 当天组数" : weekly ? "肌群训练量 · 这周组数" : "肌群训练量 · 每周平均组数");
        b.muscleHint.setText("横条中间标出的区间是增肌建议的每周 10–20 组。每组训练给主要发力肌群计 1 组、辅助肌群计 0.5 组。"
                + (weekly ? "" : "按这段时间已经过去的 " + Format.num(Math.round(s.weeks * 10) / 10.0) + " 周折算。")
                + (day ? "人体图颜色由浅到深：当天 1–2、3–5、6–9、10 组以上。"
                : "人体图颜色由浅到深：每周 1–4、5–9、10–14、15 组以上。"));

        b.muscleContainer.removeAllViews();
        LayoutInflater inflater = getLayoutInflater();
        Map<String, Integer> levels = new HashMap<>();
        for (Models.MuscleStat m : s.muscles) {
            double value = weekly ? m.sets : m.weeklySets;
            levels.put(m.name, muscleLevel(value, day));
            ItemMuscleBinding row = ItemMuscleBinding.inflate(inflater, b.muscleContainer, true);
            row.name.setText(m.name);
            row.bar.setRange(10, 20, 25);
            row.bar.setValue((float) value);
            row.value.setText(value > 0 ? Format.num(value) + " 组" : "—");
        }
        b.bodyMap.setData(s.body, levels);
        b.bodyMap.setContentDescription("肌群图：" + trainedMuscles(s, weekly));
    }

    /**
     * 肌群图的深浅：按周 / 月 / 年看是每周组数，1–4、5–9、10–14、15 组以上（增肌建议每周 10–20 组，第 3、4 档就是够了）；
     * 按日看是当天组数，1–2、3–5、6–9、10 组以上
     */
    private static int muscleLevel(double sets, boolean day) {
        if (sets <= 0) return 0;
        double[] steps = day ? new double[]{3, 6, 10} : new double[]{5, 10, 15};
        int level = 1;
        for (double step : steps) if (sets >= step) level++;
        return level;
    }

    private static String trainedMuscles(Models.Stats s, boolean weekly) {
        StringBuilder sb = new StringBuilder();
        for (Models.MuscleStat m : s.muscles) {
            double value = weekly ? m.sets : m.weeklySets;
            if (value <= 0) continue;
            if (sb.length() > 0) sb.append("，");
            sb.append(m.name).append(" ").append(Format.num(value)).append(" 组");
        }
        return sb.length() == 0 ? "这段时间没有练到" : sb.toString();
    }

    // ---------- 饮食 ----------

    /**
     * 只按天算：按日看这一天的摄入、消耗和缺口；按周 / 月 / 年只给出有饮食记录那几天的缺口总量，
     * 不算日均（经常有漏记的天，平均出来不准）。
     */
    private void renderDiet(Models.DietStats s) {
        ViewDietStatsBinding d = b.diet;
        b.rangeText.setText(s.subtitle);
        boolean day = "day".equals(s.period);
        boolean yearly = "year".equals(s.period);
        Models.DietTotals t = s.totals;
        Double daily = s.bmr == null ? null : s.bmr.daily;
        boolean logged = t.days > 0;
        Double gap = t.gap;

        d.gapLabel.setText((day ? "" : "有记录的") + (gap != null && gap < 0 ? "热量盈余" : "热量缺口") + (day ? "" : "总量"));
        if (daily == null) {
            setGapEmpty("在「我的 → 身体」填写" + String.join("、", s.bmr.missing) + "后，才能算基础代谢和热量缺口。");
        } else if (!logged || gap == null) {
            setGapEmpty(day ? "这天没有饮食记录。" : "这段时间没有饮食记录。");
        } else {
            d.gapValue.setText(Spans.withUnit(Format.num(Math.round(Math.abs(gap))), "kcal"));
            d.gapValue.setTextColor(ContextCompat.getColor(requireContext(), gap >= 0 ? R.color.fat : R.color.accent));
            StringBuilder text = new StringBuilder();
            if (day) {
                text.append("日常消耗 ").append(Math.round(daily))
                        .append(" + 训练消耗 ").append(Math.round(t.burned))
                        .append(" − 摄入 ").append(Math.round(t.calories));
                if (s.offset == 0) text.append("\n今天还没结束，之后吃的记上以后缺口会变小。");
            } else {
                text.append(t.days).append(" 天有饮食记录，把这几天每天的缺口相加，约等于 ")
                        .append(Format.num(Math.round(Math.abs(gap) / KCAL_PER_KG_FAT * 100) / 100.0))
                        .append(" kg 脂肪。没记录的天不计入。");
            }
            d.gapFormula.setText(text);
        }

        if (day) {
            d.statIntake.label.setText("摄入");
            d.statBmr.label.setText("日常消耗");
            d.statBurned.label.setText("训练消耗");
            d.statIntake.value.setText(logged ? Spans.withUnit(String.valueOf(Math.round(t.calories)), "kcal") : "—");
            d.statBmr.value.setText(daily != null ? Spans.withUnit(String.valueOf(Math.round(daily)), "kcal") : "—");
            d.statBurned.value.setText(Spans.withUnit(String.valueOf(Math.round(t.burned)), "kcal"));
        } else {
            // 多天只数天数：有记录的天里，几天是缺口、几天是盈余
            int deficit = 0;
            int surplus = 0;
            for (Models.DietDay row : s.days) {
                if (row.gap == null) continue;
                if (row.gap >= 0) deficit++;
                else surplus++;
            }
            d.statIntake.label.setText("有记录");
            d.statBmr.label.setText("缺口的天");
            d.statBurned.label.setText("盈余的天");
            d.statIntake.value.setText(Spans.withUnit(t.days + " / " + t.elapsedDays, "天"));
            d.statBmr.value.setText(daily != null ? Spans.withUnit(String.valueOf(deficit), "天") : "—");
            d.statBurned.value.setText(daily != null ? Spans.withUnit(String.valueOf(surplus), "天") : "—");
        }

        // 营养素只在按日看时显示，和饮食计划的每日目标比
        Models.Totals plan = s.plan;
        d.macroSection.setVisibility(day ? View.VISIBLE : View.GONE);
        macro(d.protein, t.proteinG, plan == null ? 0 : plan.proteinG);
        macro(d.carbs, t.carbsG, plan == null ? 0 : plan.carbsG);
        macro(d.fat, t.fatG, plan == null ? 0 : plan.fatG);
        d.coverageText.setText(plan != null && plan.calories > 0 ? "饮食计划每天 " + Math.round(plan.calories) + " kcal。" : "");
        d.coverageText.setVisibility(day && plan != null && plan.calories > 0 ? View.VISIBLE : View.GONE);

        // 图表：按周 / 月每根柱子是一天；按年每根是那个月有记录的天的缺口总量，不画摄入
        d.charts.setVisibility(day ? View.GONE : View.VISIBLE);
        d.intakeChartLabel.setVisibility(yearly ? View.GONE : View.VISIBLE);
        d.intakeChartCard.setVisibility(yearly ? View.GONE : View.VISIBLE);
        d.gapChartLabel.setText(yearly ? "热量缺口 · 每月有记录的总量" : "热量缺口");
        int n = s.buckets.size();
        String[] labels = new String[n];
        float[] intakeValues = new float[n];
        float[] gapValues = new float[n];
        for (int i = 0; i < n; i++) {
            Models.DietBucket bucket = s.buckets.get(i);
            labels[i] = bucket.label;
            intakeValues[i] = (float) bucket.calories;
            if (bucket.gap != null) gapValues[i] = bucket.gap.floatValue();
        }
        int current = s.currentIndex == null ? -1 : s.currentIndex;
        d.intakeChart.setData(labels, intakeValues, current);
        d.gapChart.setData(labels, gapValues, current);
        d.gapChartLabel.setVisibility(daily == null ? View.GONE : View.VISIBLE);
        d.gapChartCard.setVisibility(daily == null ? View.GONE : View.VISIBLE);

        renderDietRecords(s, day, yearly);

        d.bmrHint.setText((daily != null
                ? "日常消耗 = 基础代谢约 " + Math.round(s.bmr.value) + " kcal × 活动系数 " + Format.num(s.bmr.activityFactor)
                  + "（按久坐保守估计，不含训练）。基础代谢" + s.bmr.method + "，资料在「我的 → 身体」修改。"
                : "")
                + "热量缺口 = 日常消耗 + 训练消耗 − 摄入，逐天计算，只算有饮食记录的天。训练消耗由 AI 估算。");
    }

    private void setGapEmpty(String message) {
        b.diet.gapValue.setText("—");
        b.diet.gapValue.setTextColor(ContextCompat.getColor(requireContext(), R.color.ink3));
        b.diet.gapFormula.setText(message);
    }

    /** 按日看列出这天吃的每一餐；按周 / 月看每天一行，点开看那一天；按年不列 */
    private void renderDietRecords(Models.DietStats s, boolean day, boolean yearly) {
        ViewDietStatsBinding d = b.diet;
        d.recordsLabel.setVisibility(yearly ? View.GONE : View.VISIBLE);
        d.recordsCard.setVisibility(yearly ? View.GONE : View.VISIBLE);
        mealAdapter.submit(day ? s.meals : null);
        d.mealList.setVisibility(day ? View.VISIBLE : View.GONE);
        d.dayContainer.removeAllViews();
        d.dayContainer.setVisibility(day ? View.GONE : View.VISIBLE);
        boolean empty = day ? s.meals.isEmpty() : s.days.isEmpty();
        d.recordsEmpty.setText(day ? "这天没有饮食记录。" : "这段时间没有饮食记录。");
        d.recordsEmpty.setVisibility(empty ? View.VISIBLE : View.GONE);
        if (day || yearly) return;
        for (int i = 0; i < s.days.size(); i++) {
            Models.DietDay row = s.days.get(i);
            if (i > 0) d.dayContainer.addView(divider());
            ItemMenuRowBinding item = ItemMenuRowBinding.inflate(getLayoutInflater(), d.dayContainer, true);
            item.title.setText(Format.friendlyDate(row.date) + (row.isToday ? " · 今天" : ""));
            String gap = row.gap == null ? ""
                    : (row.gap >= 0 ? " · 缺口 " : " · 盈余 ") + Math.round(Math.abs(row.gap)) + " kcal";
            item.subtitle.setText("摄入 " + Math.round(row.calories) + " kcal · " + row.meals + " 餐" + gap);
            item.getRoot().setOnClickListener(v -> openDay(row.date));
        }
    }

    /** 切到「日」看某一天 */
    private void openDay(String iso) {
        Calendar today = Calendar.getInstance();
        Calendar target = Format.parseDate(iso);
        for (Calendar c : new Calendar[]{today, target}) {
            c.set(Calendar.HOUR_OF_DAY, 12);
            c.set(Calendar.MINUTE, 0);
            c.set(Calendar.SECOND, 0);
            c.set(Calendar.MILLISECOND, 0);
        }
        int days = (int) Math.round((target.getTimeInMillis() - today.getTimeInMillis()) / 86_400_000.0);
        pendingOffset = Math.min(0, days);
        b.periodGroup.check(R.id.chip_day);
    }

    private void macro(ViewMacroBinding m, double value, double goal) {
        m.value.setText(goal > 0 ? Format.num(Math.round(value)) + " / " + Format.num(goal) + " g"
                : Format.num(Math.round(value)) + " g");
        m.bar.setProgressCompat(goal > 0 ? (int) Math.min(100, Math.round(value * 100 / goal)) : 0, true);
    }

    private View divider() {
        View line = new View(requireContext());
        int inset = (int) (18 * getResources().getDisplayMetrics().density);
        ViewGroup.MarginLayoutParams lp = new ViewGroup.MarginLayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 1);
        lp.setMarginStart(inset);
        lp.setMarginEnd(inset);
        line.setLayoutParams(lp);
        line.setBackgroundColor(ContextCompat.getColor(requireContext(), R.color.line));
        return line;
    }

    private void confirmDelete(Models.Session s) {
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("删除这次训练？")
                .setMessage(Format.friendlyDate(s.date) + "「" + s.title + "」的所有记录都会删除，无法恢复。")
                .setNegativeButton("取消", null)
                .setPositiveButton("删除", (dialog, which) ->
                        api().deleteSession(s.id).enqueue(new ApiCallback<Models.Ok>(this) {
                            @Override
                            public void onSuccess(Models.Ok body) {
                                refresh();
                            }
                        }))
                .show();
    }
}
