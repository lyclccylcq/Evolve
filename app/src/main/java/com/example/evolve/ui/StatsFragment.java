package com.example.evolve.ui;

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
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.FragmentStatsBinding;
import com.example.evolve.databinding.ItemMenuRowBinding;
import com.example.evolve.databinding.ItemMuscleBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.List;

/** 周 / 月 / 年的训练统计，下面是这段时间的训练记录。 */
public class StatsFragment extends Fragment {
    private FragmentStatsBinding b;
    private HistoryAdapter adapter;
    private String period = "week";
    private int offset;

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentStatsBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        SessionSheet.Listener sheetListener = new SessionSheet.Listener() {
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

        b.statSessions.label.setText("训练次数");
        b.statMinutes.label.setText("训练时长");
        b.statVolume.label.setText("总容量");
        b.statCalories.label.setText("消耗热量");

        b.volumeChart.setFormatter(v -> Format.volume(v));
        b.caloriesChart.setFormatter(v -> Math.round(v) + " kcal");
        b.caloriesChart.setBarColor(ContextCompat.getColor(requireContext(), R.color.accent));

        b.periodGroup.check(R.id.chip_week);
        b.periodGroup.setOnCheckedStateChangeListener((group, ids) -> {
            if (ids.isEmpty()) return;
            int id = ids.get(0);
            period = id == R.id.chip_month ? "month" : id == R.id.chip_year ? "year" : "week";
            offset = 0;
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
        b = null;
        super.onDestroyView();
    }

    private Api api() {
        return ApiClient.get(requireContext());
    }

    private void refresh() {
        if (!ApiClient.isConfigured(requireContext())) return;
        b.nextButton.setEnabled(offset < 0);
        b.nextButton.setAlpha(offset < 0 ? 1f : 0.3f);
        b.swipe.setRefreshing(true);
        api().stats(period, offset).enqueue(new ApiCallback<Models.Stats>(this) {
            @Override
            public void onFinally() {
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(Models.Stats stats) {
                render(stats);
            }
        });
        api().reports(3).enqueue(new ApiCallback<List<Models.Report>>(this) {
            @Override
            public void onSuccess(List<Models.Report> reports) {
                renderReports(reports);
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
            if (i > 0) {
                View line = new View(requireContext());
                int inset = (int) (18 * getResources().getDisplayMetrics().density);
                ViewGroup.MarginLayoutParams lp = new ViewGroup.MarginLayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 1);
                lp.setMarginStart(inset);
                lp.setMarginEnd(inset);
                line.setLayoutParams(lp);
                line.setBackgroundColor(ContextCompat.getColor(requireContext(), R.color.line));
                b.reportContainer.addView(line);
            }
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
        b.periodTitle.setText(s.title);
        b.rangeText.setText("统计 · " + s.subtitle);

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

        renderMuscles(s);
        adapter.submit(s.sessions);
        b.emptyText.setVisibility(s.sessions.isEmpty() ? View.VISIBLE : View.GONE);
    }

    /** 每个肌群一行：按周看显示组数，按月 / 年看显示每周平均组数；标出每周 10–20 组的建议区间 */
    private void renderMuscles(Models.Stats s) {
        boolean weekly = "week".equals(s.period);
        b.muscleLabel.setText(weekly ? "肌群训练量 · 本周组数" : "肌群训练量 · 每周平均组数");
        b.muscleHint.setText("横条中间标出的区间是增肌建议的每周 10–20 组。每组训练给主要发力肌群计 1 组、辅助肌群计 0.5 组。"
                + (weekly ? "" : "按这段时间已经过去的 " + Format.num(Math.round(s.weeks * 10) / 10.0) + " 周折算。"));

        b.muscleContainer.removeAllViews();
        LayoutInflater inflater = getLayoutInflater();
        for (Models.MuscleStat m : s.muscles) {
            double value = weekly ? m.sets : m.weeklySets;
            ItemMuscleBinding row = ItemMuscleBinding.inflate(inflater, b.muscleContainer, true);
            row.name.setText(m.name);
            row.bar.setRange(10, 20, 25);
            row.bar.setValue((float) value);
            row.value.setText(value > 0 ? Format.num(value) + " 组" : "—");
        }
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
