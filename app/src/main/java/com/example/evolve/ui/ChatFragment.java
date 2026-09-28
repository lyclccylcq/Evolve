package com.example.evolve.ui;

import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.FragmentChatBinding;
import com.google.android.material.chip.Chip;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.util.List;

/** 和 AI 教练对话。thread 为 "coach" 时是日常对话，"session-{id}" 时是某次训练中的对话。 */
public class ChatFragment extends Fragment {
    static final String THREAD_COACH = "coach";
    private static final String ARG_THREAD = "thread";

    private static final String[] COACH_SUGGESTIONS = {
            "帮我制定训练规划", "帮我制定饮食计划", "我今天吃了", "最近进步怎么样？", "调整一下训练规划",
    };
    private static final String[] SESSION_SUGGESTIONS = {
            "太累了，减点量", "器械被占了，换个动作", "这个动作有点疼", "时间不够，压缩到 40 分钟", "状态很好，能加重吗？",
    };

    private FragmentChatBinding b;
    private ChatAdapter adapter;
    private String thread;
    private boolean sending;

    static ChatFragment newInstance(String thread) {
        ChatFragment f = new ChatFragment();
        Bundle args = new Bundle();
        args.putString(ARG_THREAD, thread);
        f.setArguments(args);
        return f;
    }

    static String sessionThread(long sessionId) {
        return "session-" + sessionId;
    }

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentChatBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        thread = requireArguments().getString(ARG_THREAD, THREAD_COACH);
        boolean isCoach = THREAD_COACH.equals(thread);

        adapter = new ChatAdapter();
        LinearLayoutManager lm = new LinearLayoutManager(requireContext());
        lm.setStackFromEnd(true);
        b.messageList.setLayoutManager(lm);
        b.messageList.setAdapter(adapter);

        b.emptyHint.setText(isCoach
                ? "我是你的 AI 教练，你的训练和饮食都由我来安排。\n\n先告诉我：目标（增肌 / 减脂 / 力量）、训练经验、身高体重、每周能练几天、每次多长时间、有什么器械、有没有伤病。我会给你制定一个循环训练规划。"
                : "训练中有任何情况都可以跟我说：累了、疼了、器械被占、时间不够……我会直接调整今天的训练。\n\n也可以直接说“卧推 80kg 做了 8 个”，我帮你记录。");

        for (String s : isCoach ? COACH_SUGGESTIONS : SESSION_SUGGESTIONS) {
            Chip chip = new Chip(requireContext());
            chip.setText(s);
            chip.setOnClickListener(v -> {
                b.input.setText(s);
                b.input.setSelection(s.length());
                b.input.requestFocus();
            });
            b.suggestions.addView(chip);
        }

        b.sendButton.setOnClickListener(v -> send());
        load();
    }

    @Override
    public void onDestroyView() {
        b = null;
        super.onDestroyView();
    }

    private Api api() {
        return ApiClient.get(requireContext());
    }

    private void load() {
        api().chatHistory(thread).enqueue(new ApiCallback<List<Models.ChatMessage>>(this) {
            @Override
            public void onSuccess(List<Models.ChatMessage> messages) {
                adapter.setMessages(messages);
                updateEmpty();
                scrollToBottom();
            }
        });
    }

    private void send() {
        String text = b.input.getText() == null ? "" : b.input.getText().toString().trim();
        if (text.isEmpty() || sending) return;
        setSending(true);
        adapter.add(new Models.ChatMessage("user", text));
        b.input.setText("");
        updateEmpty();
        scrollToBottom();

        api().chat(thread, new Models.ChatRequest(text)).enqueue(new ApiCallback<Models.ChatReply>(this) {
            @Override
            public void onFinally() {
                setSending(false);
            }

            @Override
            public void onSuccess(Models.ChatReply reply) {
                adapter.add(new Models.ChatMessage("assistant", reply.reply));
                scrollToBottom();
                if (reply.changed) {
                    Toast.makeText(requireContext(), "教练已更新你的数据", Toast.LENGTH_SHORT).show();
                }
            }

            @Override
            public void onError(String message) {
                super.onError(message);
                // 发送失败：撤回刚显示的消息，把文字放回输入框方便重发
                adapter.removeLast();
                updateEmpty();
                if (b.input.getText() == null || b.input.getText().length() == 0) b.input.setText(text);
            }
        });
    }

    void confirmClear() {
        new MaterialAlertDialogBuilder(requireContext())
                .setMessage("清空这段对话记录？训练和饮食数据不受影响。")
                .setNegativeButton("取消", null)
                .setPositiveButton("清空", (dialog, which) ->
                        api().clearChat(thread).enqueue(new ApiCallback<Models.Ok>(this) {
                            @Override
                            public void onSuccess(Models.Ok body) {
                                adapter.setMessages(null);
                                updateEmpty();
                            }
                        }))
                .show();
    }

    private void setSending(boolean value) {
        sending = value;
        b.sendButton.setEnabled(!value);
        b.thinking.setVisibility(value ? View.VISIBLE : View.INVISIBLE);
    }

    private void updateEmpty() {
        b.emptyHint.setVisibility(adapter.getItemCount() == 0 ? View.VISIBLE : View.GONE);
    }

    private void scrollToBottom() {
        if (adapter.getItemCount() > 0) b.messageList.scrollToPosition(adapter.getItemCount() - 1);
    }
}
