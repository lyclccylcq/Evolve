package com.example.evolve.ui;

import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.Editable;
import android.text.TextWatcher;
import android.util.TypedValue;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.appcompat.widget.PopupMenu;
import androidx.core.content.FileProvider;
import androidx.fragment.app.Fragment;
import androidx.lifecycle.ViewModelProvider;
import androidx.recyclerview.widget.LinearLayoutManager;

import com.example.evolve.R;
import com.example.evolve.data.Models;
import com.example.evolve.databinding.FragmentChatBinding;
import com.google.android.material.chip.Chip;
import com.google.android.material.dialog.MaterialAlertDialogBuilder;

import java.io.File;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;

/** 日常教练与某次训练共用的聊天、拍照入口。 */
public class ChatFragment extends Fragment {
    static final String THREAD_COACH = "coach";
    private static final String ARG_THREAD = "thread";
    private static final String ARG_TITLE = "title";
    private static final long DAY_CHECK_MS = 60_000;

    private static final String[] COACH_SUGGESTIONS = {
            "帮我排个训练计划", "帮我安排饮食", "我今天吃了", "最近有进步吗？", "调整训练计划",
    };
    private static final String[] SESSION_SUGGESTIONS = {
            "太累了，减点量", "器械被占了，换个动作", "这个动作有点疼", "时间不够，压缩到 40 分钟", "状态很好，能加重吗？",
    };

    private FragmentChatBinding b;
    private ChatAdapter adapter;
    private ChatViewModel model;
    private boolean compactLayout;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable progressTick = new Runnable() {
        @Override public void run() {
            if (b == null || !isResumed() || isHidden()) return;
            ChatProgress step = model.progress().getValue();
            if (step == null) return;
            b.progressTime.setText(step.elapsed(SystemClock.elapsedRealtime()));
            handler.postDelayed(this, 1000);
        }
    };
    private final ActivityResultLauncher<android.net.Uri> camera = registerForActivityResult(
            new ActivityResultContracts.TakePicture(), success -> model.captured(success));
    private final Runnable dayCheck = new Runnable() {
        @Override public void run() {
            if (b != null && !isHidden()) model.checkDay();
            handler.postDelayed(this, DAY_CHECK_MS);
        }
    };

    static ChatFragment newInstance(String thread, @Nullable String title) {
        ChatFragment fragment = new ChatFragment();
        Bundle args = new Bundle();
        args.putString(ARG_THREAD, thread);
        args.putString(ARG_TITLE, title);
        fragment.setArguments(args);
        return fragment;
    }

    static String sessionThread(long sessionId) { return "session-" + sessionId; }

    void requestFirstPlan() {
        if (model.busy() || !model.text().isEmpty()) return;
        model.setText("请结合我的计划模式、目标期限、身体资料、近期训练和可用器材，"
                + "为我制定并保存以后每周执行的七天周计划。仅在还没有周计划时创建，已有计划请保留。");
        model.send();
    }

    @Override public void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        model = new ViewModelProvider(this).get(ChatViewModel.class);
        model.initialize(requireArguments().getString(ARG_THREAD, THREAD_COACH));
    }

    @Override public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        b = FragmentChatBinding.inflate(inflater, container, false);
        return b.getRoot();
    }

    @Override public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        boolean isCoach = THREAD_COACH.equals(requireArguments().getString(ARG_THREAD, THREAD_COACH));
        if (isCoach) {
            if (requireActivity() instanceof ChatActivity) {
                b.backButton.setVisibility(View.VISIBLE);
                b.backButton.setOnClickListener(v -> requireActivity().finish());
            }
            b.headerCaption.setVisibility(View.GONE);
            b.headerTitle.setText("教练");
            b.emptyTitle.setText("今天想聊什么？");
            b.emptyText.setText("吃的、器械、营养标签，都可以拍给我。");
        } else {
            b.backButton.setVisibility(View.VISIBLE);
            b.backButton.setOnClickListener(v -> requireActivity().finish());
            b.headerCaption.setText("训练对话");
            b.headerTitle.setText(requireArguments().getString(ARG_TITLE, "训练"));
            b.emptyTitle.setText("练得怎么样？");
            b.emptyText.setText("想换动作，或者时间不够了？跟我说。");
        }
        b.aiSettingsButton.setOnClickListener(v -> openSettings());
        b.issueDetails.setOnClickListener(v -> showIssue());
        b.issueClose.setOnClickListener(v -> model.dismissIssue());
        adapter = new ChatAdapter();
        LinearLayoutManager layout = new LinearLayoutManager(requireContext());
        layout.setStackFromEnd(true);
        b.messageList.setLayoutManager(layout);
        b.messageList.setAdapter(adapter);
        for (String suggestion : isCoach ? COACH_SUGGESTIONS : SESSION_SUGGESTIONS) {
            Chip chip = new Chip(requireContext());
            chip.setText(suggestion);
            chip.setOnClickListener(v -> {
                if (model.sending()) return;
                b.input.setText(suggestion);
                b.input.setSelection(suggestion.length());
                b.input.requestFocus();
            });
            b.suggestions.addView(chip);
        }
        b.input.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable text) {
                model.setText(text.toString());
                b.sendButton.setEnabled(model.canSend());
            }
        });
        b.sendButton.setOnClickListener(v -> model.send());
        b.cameraButton.setOnClickListener(v -> takePhoto());
        b.retakePhoto.setOnClickListener(v -> takePhoto());
        b.removePhoto.setOnClickListener(v -> model.removePhoto());
        b.moreButton.setOnClickListener(this::showMenu);
        b.taskButton.setOnClickListener(v -> showTasks());
        b.progressPanel.setOnClickListener(v -> showTasks());
        compactLayout = false;
        b.getRoot().addOnLayoutChangeListener((root, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom) ->
                updateCompactLayout(bottom - top));
        model.updates().observe(getViewLifecycleOwner(), ignored -> render());
        model.progress().observe(getViewLifecycleOwner(), ignored -> renderProgress());
    }

    private void renderProgress() {
        handler.removeCallbacks(progressTick);
        ChatProgress step = model.progress().getValue();
        b.progressPanel.setVisibility(step == null ? View.GONE : View.VISIBLE);
        if (step == null) return;
        b.progressTitle.setText(step.title);
        progressTick.run();
    }

    private void updateSuggestions() {
        b.suggestionStrip.setVisibility(compactLayout || model.sending() || model.issue() != null
                ? View.GONE : View.VISIBLE);
    }

    private void updateCompactLayout(int height) {
        boolean compact = height / getResources().getDisplayMetrics().density < 420;
        if (compact == compactLayout) return;
        compactLayout = compact;
        b.headerCaption.setVisibility(compact || b.headerCaption.length() == 0 ? View.GONE : View.VISIBLE);
        b.headerTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, compact ? 20 : 30);
        b.chatHeader.setPaddingRelative(b.chatHeader.getPaddingStart(), dp(compact ? 0 : 20),
                b.chatHeader.getPaddingEnd(), dp(compact ? 0 : 8));
        updateSuggestions();
        b.photoUsage.setVisibility(compact ? View.GONE : View.VISIBLE);
        ViewGroup.LayoutParams previewSize = b.photoPreview.getLayoutParams();
        previewSize.width = dp(compact ? 48 : 80);
        previewSize.height = previewSize.width;
        b.photoPreview.setLayoutParams(previewSize);
        b.input.setMaxLines(compact ? 2 : 5);
        b.emptyView.setVisibility(!compact && adapter.getItemCount() == 0 && !model.sending() ? View.VISIBLE : View.GONE);
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }

    private void openSettings() {
        startActivity(new Intent(requireContext(), AiSettingsActivity.class));
    }

    private void showIssue() {
        CoachIssue issue = model.issue();
        if (issue == null) return;
        long ms = model.elapsedMs();
        String time = ms > 0 ? String.format(Locale.CHINA, "  ·  等待 %.1f 秒", ms / 1000.0) : "";
        MaterialAlertDialogBuilder dialog = new MaterialAlertDialogBuilder(requireContext())
                .setTitle(issue.title)
                .setMessage(model.issueResult() + "\n\n" + issue.advice + "\n\n错误码 " + issue.code + time)
                .setNeutralButton("复制错误码", (d, which) -> {
                    ClipboardManager clipboard = requireContext().getSystemService(ClipboardManager.class);
                    if (clipboard != null) clipboard.setPrimaryClip(ClipData.newPlainText("Evolve 错误码", issue.code));
                })
                .setPositiveButton("知道了", null);
        if (issue.offerSettings()) {
            dialog.setNegativeButton("AI 设置", (d, which) -> openSettings());
        }
        dialog.show();
    }

    private void render() {
        CoachIssue issue = model.issue();
        b.issuePanel.setVisibility(issue == null ? View.GONE : View.VISIBLE);
        updateSuggestions();
        if (issue != null) {
            b.issueTitle.setText(issue.title);
            b.issueHint.setText("查看详情  ·  " + model.issueResult());
        }
        int count = model.pendingCount();
        b.taskButton.setText(count == 0 ? "任务" : "任务 " + count);
        adapter.setMessages(model.messages());
        b.emptyView.setVisibility(!compactLayout && adapter.getItemCount() == 0 && !model.sending() ? View.VISIBLE : View.GONE);
        if (!b.input.getText().toString().equals(model.text())) {
            b.input.setText(model.text());
            b.input.setSelection(b.input.length());
        }
        b.input.setEnabled(!model.sending());
        b.input.setHint(model.hasPhoto() ? R.string.chat_photo_question : R.string.chat_question);
        b.sendButton.setEnabled(model.canSend());
        b.cameraButton.setEnabled(!model.busy());
        b.moreButton.setEnabled(model.canClear());
        b.retakePhoto.setEnabled(!model.busy());
        b.removePhoto.setEnabled(!model.busy());
        b.photoPanel.setVisibility(model.hasPhoto() ? View.VISIBLE : View.GONE);
        b.photoPreview.setImageBitmap(model.preview());
        b.photoProcessing.setVisibility(model.processing() ? View.VISIBLE : View.GONE);
        String notice = model.takeNotice();
        if (notice != null) Toast.makeText(requireContext(), notice, Toast.LENGTH_LONG).show();
        if (adapter.getItemCount() > 0) b.messageList.scrollToPosition(adapter.getItemCount() - 1);
    }

    private void takePhoto() {
        try {
            File file = model.beginCapture();
            if (file != null) camera.launch(FileProvider.getUriForFile(requireContext(),
                    requireContext().getPackageName() + ".updates", file));
        } catch (ActivityNotFoundException error) {
            model.captured(false);
            model.notifyUser("没有可用的相机应用");
        } catch (IOException | SecurityException | IllegalArgumentException error) {
            model.captured(false);
            model.notifyUser("无法打开相机，请稍后重试");
        }
    }

    @Override public void onResume() {
        super.onResume();
        model.watch(!isHidden());
        if (!isHidden()) model.refresh();
        renderProgress();
        handler.postDelayed(dayCheck, DAY_CHECK_MS);
    }

    @Override public void onPause() {
        model.watch(false);
        handler.removeCallbacks(progressTick);
        handler.removeCallbacks(dayCheck);
        super.onPause();
    }

    @Override public void onHiddenChanged(boolean hidden) {
        if (model != null) model.watch(!hidden && isResumed());
        if (hidden) handler.removeCallbacks(progressTick);
        else if (b != null) {
            model.refresh();
            renderProgress();
        }
    }

    @Override public void onDestroyView() {
        handler.removeCallbacks(progressTick);
        handler.removeCallbacks(dayCheck);
        model.watch(false);
        b = null;
        super.onDestroyView();
    }

    static String dayKey() {
        TimeZone zone = TimeZone.getDefault();
        SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd", Locale.US);
        format.setTimeZone(zone);
        return format.format(new Date()) + "|" + zone.getID();
    }

    private void showTasks() {
        java.util.List<Models.ChatTask> tasks = model.tasks();
        MaterialAlertDialogBuilder dialog = new MaterialAlertDialogBuilder(requireContext())
                .setTitle("教练任务").setNegativeButton("关闭", null);
        if (tasks.isEmpty()) {
            dialog.setMessage("暂时没有任务。可以连续发送指令，教练会按顺序处理。");
        } else {
            String[] rows = new String[tasks.size()];
            for (int i = 0; i < tasks.size(); i++) {
                Models.ChatTask t = tasks.get(i);
                String question = ChatTasks.text(t).replace('\n', ' ');
                if (question.length() > 24) question = question.substring(0, 23) + "…";
                rows[i] = ChatTasks.title(t) + "  ·  " + t.day + "\n" + question;
            }
            dialog.setItems(rows, (d, index) -> showTask(tasks.get(index)));
        }
        dialog.show();
    }

    private void showTask(Models.ChatTask item) {
        Models.ChatTask selected = item;
        for (Models.ChatTask latest : model.tasks())
            if (item.requestId.equals(latest.requestId)) selected = latest;
        final Models.ChatTask task = selected;
        MaterialAlertDialogBuilder dialog = new MaterialAlertDialogBuilder(requireContext())
                .setTitle(ChatTasks.title(task)).setMessage(ChatTasks.detail(task))
                .setNegativeButton("返回", (d, which) -> showTasks());
        if ("queued".equals(task.state) || "paused".equals(task.state))
            dialog.setNeutralButton("取消任务", (d, which) -> model.control(task, "cancel"));
        if ("paused".equals(task.state))
            dialog.setPositiveButton("确认继续", (d, which) -> model.control(task, "resume"));
        else if (ChatTasks.retryable(task))
            dialog.setPositiveButton("重新执行", (d, which) -> model.control(task, "retry"));
        dialog.show();
    }

    private void showMenu(View anchor) {
        PopupMenu menu = new PopupMenu(requireContext(), anchor);
        menu.getMenu().add("清空对话记录");
        menu.setOnMenuItemClickListener(item -> {
            new MaterialAlertDialogBuilder(requireContext())
                    .setTitle("清空对话记录？")
                    .setMessage("将清除此对话及关联任务，已保存的训练和饮食记录会保留。")
                    .setNegativeButton("取消", null)
                    .setPositiveButton("清空", (dialog, which) -> model.clear())
                    .show();
            return true;
        });
        menu.show();
    }
}
