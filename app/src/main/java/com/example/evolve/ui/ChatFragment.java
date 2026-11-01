package com.example.evolve.ui;

import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.appcompat.widget.PopupMenu;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.data.Api;
import com.example.evolve.data.ApiCallback;
import com.example.evolve.data.ApiClient;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.FragmentChatBinding;
import com.google.android.material.chip.Chip;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;

/** 和 AI 教练对话。thread 为 "coach" 时是日常对话，"session-{id}" 时是某次训练中的对话。 */
public class ChatFragment extends Fragment {
    static final String THREAD_COACH = "coach";
    private static final String ARG_THREAD = "thread";
    private static final String ARG_TITLE = "title";

    private static final String[] COACH_SUGGESTIONS = {
            "帮我制定训练规划", "帮我制定饮食计划", "我今天吃了", "最近进步怎么样？", "调整一下训练规划",
    };
    private static final String[] SESSION_SUGGESTIONS = {
            "太累了，减点量", "器械被占了，换个动作", "这个动作有点疼", "时间不够，压缩到 40 分钟", "状态很好，能加重吗？",
    };

    /** 日常对话按天分开：每分钟看一次本地日期 / 时区有没有变 */
    private static final long DAY_CHECK_MS = 60_000;

    private FragmentChatBinding b;
    private ChatAdapter adapter;
    private String thread;
    private boolean sending;
    /** 现在显示的是哪一天的日常对话（日期 + 时区） */
    private String shownDay;
    /** 每次重新加载 / 换天加一；回来的旧请求对不上就丢掉，不让前一天的回复出现在新的一天 */
    private int generation;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable dayCheck = new Runnable() {
        @Override
        public void run() {
            if (b != null && !isHidden()) checkDay();
            handler.postDelayed(this, DAY_CHECK_MS);
        }
    };

    static ChatFragment newInstance(String thread, @Nullable String title) {
        ChatFragment f = new ChatFragment();
        Bundle args = new Bundle();
        args.putString(ARG_THREAD, thread);
        args.putString(ARG_TITLE, title);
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

        if (isCoach) {
            b.headerCaption.setText("AI 教练");
            b.headerTitle.setText("教练");
            b.emptyTitle.setText("你的训练和饮食，交给我安排");
            b.emptyText.setText("我会直接读取你在「我的」里填的身体数据和力量数据。告诉我你的目标，我来制定训练规划和饮食计划。");
        } else {
            b.backButton.setVisibility(View.VISIBLE);
            b.backButton.setOnClickListener(v -> requireActivity().finish());
            b.headerCaption.setText("训练对话");
            b.headerTitle.setText(requireArguments().getString(ARG_TITLE, "训练"));
            b.emptyTitle.setText("训练中有情况，随时告诉我");
            b.emptyText.setText("累了、疼了、器械被占、时间不够，我会直接调整今天的训练。\n也可以说「卧推 80kg 做了 8 个」，我帮你记录。");
        }

        adapter = new ChatAdapter();
        LinearLayoutManager lm = new LinearLayoutManager(requireContext());
        lm.setStackFromEnd(true);
        b.messageList.setLayoutManager(lm);
        b.messageList.setAdapter(adapter);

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

        b.input.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence s, int start, int before, int count) {}

            @Override
            public void afterTextChanged(Editable s) {
                updateSendButton();
            }
        });
        updateSendButton();
        b.sendButton.setOnClickListener(v -> send());
        b.moreButton.setOnClickListener(this::showMenu);
    }

    @Override
    public void onResume() {
        super.onResume();
        // 每次回到这页都重新加载：训练完成后服务器会清空对话；过了午夜或换了时区就换成新一天的对话
        if (!isHidden() && !checkDay() && !sending) load();
        handler.postDelayed(dayCheck, DAY_CHECK_MS);
    }

    @Override
    public void onPause() {
        handler.removeCallbacks(dayCheck);
        super.onPause();
    }

    @Override
    public void onHiddenChanged(boolean hidden) {
        if (!hidden && b != null && !checkDay() && !sending) load();
    }

    @Override
    public void onDestroyView() {
        handler.removeCallbacks(dayCheck);
        generation++;
        b = null;
        super.onDestroyView();
    }

    /** 本地日期 + 时区，例如 2026-10-30|Australia/Sydney */
    static String dayKey() {
        TimeZone zone = TimeZone.getDefault();
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.US);
        format.setTimeZone(zone);
        return format.format(new Date()) + "|" + zone.getID();
    }

    /** 日常对话换天了：清掉旧的显示、作废还没回来的请求，重新加载。返回是否换了天。
     *  训练中的对话跟着那次训练，不按日期切换 */
    private boolean checkDay() {
        if (b == null || !THREAD_COACH.equals(thread)) return false;
        String day = dayKey();
        if (day.equals(shownDay)) return false;
        boolean changed = shownDay != null;
        if (changed) {
            generation++;
            adapter.setTyping(false);
            adapter.setMessages(null);
            setSending(false);
            updateEmpty();
        }
        load();
        return true;
    }

    private Api api() {
        return ApiClient.get(requireContext());
    }

    private String inputText() {
        return b.input.getText() == null ? "" : b.input.getText().toString().trim();
    }

    private void updateSendButton() {
        b.sendButton.setEnabled(!sending && !inputText().isEmpty());
    }

    private void load() {
        if (!ApiClient.isConfigured(requireContext())) return;
        shownDay = dayKey();
        final int gen = ++generation;
        api().chatHistory(thread).enqueue(new ApiCallback<List<Models.ChatMessage>>(this) {
            @Override
            public void onSuccess(List<Models.ChatMessage> messages) {
                if (b == null || gen != generation) return;
                adapter.setMessages(messages);
                updateEmpty();
                scrollToBottom();
            }
        });
    }

    private void send() {
        String text = inputText();
        if (text.isEmpty() || sending) return;
        setSending(true);
        adapter.add(new Models.ChatMessage("user", text));
        adapter.setTyping(true);
        b.input.setText("");
        updateEmpty();
        scrollToBottom();

        // 发出时是哪一次加载：回复回来时已经换了天（或重新加载过），就不往现在的列表里加
        final int gen = generation;
        api().chat(thread, new Models.ChatRequest(text)).enqueue(new ApiCallback<Models.ChatReply>(this) {
            private boolean stale() {
                return b == null || gen != generation;
            }

            @Override
            public void onFinally() {
                if (stale()) return;
                adapter.setTyping(false);
                setSending(false);
            }

            @Override
            public void onSuccess(Models.ChatReply reply) {
                if (stale()) return;
                if (THREAD_COACH.equals(thread) && !dayKey().equals(shownDay)) {
                    // 等回复的时候过了午夜：这条属于前一天，换成新一天的对话
                    checkDay();
                    return;
                }
                adapter.add(new Models.ChatMessage("assistant", reply.reply));
                scrollToBottom();
                if (reply.changed) {
                    Toast.makeText(requireContext(), "教练已更新你的数据", Toast.LENGTH_SHORT).show();
                }
            }

            @Override
            public void onError(String message) {
                if (stale()) return;
                super.onError(message);
                // 发送失败：撤回刚显示的消息，把文字放回输入框方便重发
                adapter.removeLast();
                updateEmpty();
                if (inputText().isEmpty()) b.input.setText(text);
            }
        });
    }

    private void showMenu(View anchor) {
        PopupMenu menu = new PopupMenu(requireContext(), anchor);
        menu.getMenu().add("清空对话记录");
        menu.setOnMenuItemClickListener(item -> {
            confirmClear();
            return true;
        });
        menu.show();
    }

    private void confirmClear() {
        new MaterialAlertDialogBuilder(requireContext())
                .setTitle("清空对话记录？")
                .setMessage("训练和饮食数据不受影响。")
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
        updateSendButton();
    }

    private void updateEmpty() {
        b.emptyView.setVisibility(adapter.messageCount() == 0 ? View.VISIBLE : View.GONE);
    }

    private void scrollToBottom() {
        if (adapter.getItemCount() > 0) b.messageList.scrollToPosition(adapter.getItemCount() - 1);
    }
}
