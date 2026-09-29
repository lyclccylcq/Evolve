package com.example.evolve.ui;

import android.os.Bundle;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.RelativeSizeSpan;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Format;
import com.example.evolve.data.Models;
import com.example.evolve.data.Stats;
import com.example.evolve.databinding.FragmentHistoryBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.Calendar;
import java.util.List;

public class HistoryFragment extends Fragment {
    private FragmentHistoryBinding b;
    private HistoryAdapter adapter;

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentHistoryBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        SessionSheet.Listener sheetListener = new SessionSheet.Listener() {
            @Override
            public void onReview(Models.Session s) {
                startActivity(ChatActivity.intent(requireContext(), ChatFragment.sessionThread(s.id), s.title));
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
        b.swipe.setOnRefreshListener(this::refresh);

        b.statWeek.label.setText("本周训练");
        b.statMonth.label.setText("近 30 天");
        b.statVolume.label.setText("30 天容量");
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

    private void refresh() {
        if (!ApiClient.isConfigured(requireContext())) return;
        b.swipe.setRefreshing(true);
        ApiClient.get(requireContext()).sessions(60).enqueue(new ApiCallback<List<Models.Session>>(this) {
            @Override
            public void onFinally() {
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(List<Models.Session> sessions) {
                adapter.submit(sessions);
                b.emptyText.setVisibility(sessions.isEmpty() ? View.VISIBLE : View.GONE);
                renderStats(sessions);
            }
        });
    }

    private void renderStats(List<Models.Session> sessions) {
        Calendar weekStart = Calendar.getInstance();
        weekStart.setFirstDayOfWeek(Calendar.MONDAY);
        weekStart.set(Calendar.DAY_OF_WEEK, Calendar.MONDAY);
        if (weekStart.after(Calendar.getInstance())) weekStart.add(Calendar.WEEK_OF_YEAR, -1);
        String weekFrom = Format.isoDate(weekStart);
        Calendar monthStart = Calendar.getInstance();
        monthStart.add(Calendar.DAY_OF_MONTH, -29);
        String monthFrom = Format.isoDate(monthStart);

        int week = 0;
        int month = 0;
        double volume = 0;
        for (Models.Session s : sessions) {
            // ISO 日期字符串可以直接比较大小
            if (s.date.compareTo(weekFrom) >= 0) week++;
            if (s.date.compareTo(monthFrom) >= 0) {
                month++;
                volume += Stats.volume(s);
            }
        }
        b.statWeek.value.setText(withUnit(String.valueOf(week), "次"));
        b.statMonth.value.setText(withUnit(String.valueOf(month), "次"));
        String v = Format.volume(volume);
        int space = v.lastIndexOf(' ');
        b.statVolume.value.setText(withUnit(v.substring(0, space), v.substring(space + 1)));
    }

    private static CharSequence withUnit(String value, String unit) {
        SpannableStringBuilder sb = new SpannableStringBuilder(value).append(' ');
        int start = sb.length();
        sb.append(unit);
        sb.setSpan(new RelativeSizeSpan(0.6f), start, sb.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        return sb;
    }

    private void confirmDelete(Models.Session s) {
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("删除这次训练？")
                .setMessage(Format.friendlyDate(s.date) + "「" + s.title + "」的所有记录都会删除，无法恢复。")
                .setNegativeButton("取消", null)
                .setPositiveButton("删除", (dialog, which) ->
                        ApiClient.get(requireContext()).deleteSession(s.id).enqueue(new ApiCallback<Models.Ok>(this) {
                            @Override
                            public void onSuccess(Models.Ok body) {
                                refresh();
                            }
                        }))
                .show();
    }
}
