package com.example.evolve.ui;

import android.os.Bundle;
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
import com.example.evolve.databinding.FragmentHistoryBinding;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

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
        adapter = new HistoryAdapter(new HistoryAdapter.Listener() {
            @Override
            public void onClick(Models.Session s) {
                // 打开这次训练的对话，可以回顾或让 AI 点评
                startActivity(ChatActivity.intent(requireContext(), ChatFragment.sessionThread(s.id),
                        s.title + " · " + Format.friendlyDate(s.date)));
            }

            @Override
            public void onLongPress(Models.Session s) {
                confirmDelete(s);
            }
        });
        b.list.setLayoutManager(new LinearLayoutManager(requireContext()));
        b.list.setAdapter(adapter);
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

    private void refresh() {
        b.swipe.setRefreshing(true);
        ApiClient.get(requireContext()).sessions(60).enqueue(new ApiCallback<List<Models.Session>>(this) {
            @Override
            public void onFinally() {
                b.swipe.setRefreshing(false);
            }

            @Override
            public void onSuccess(List<Models.Session> sessions) {
                adapter.submit(sessions);
                b.emptyText.setVisibility(adapter.getItemCount() == 0 ? View.VISIBLE : View.GONE);
            }
        });
    }

    private void confirmDelete(Models.Session s) {
        new MaterialAlertDialogBuilder(requireContext())
                .setMessage("删除 " + Format.friendlyDate(s.date) + " 的「" + s.title + "」？所有组数记录都会删除，无法恢复。")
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
