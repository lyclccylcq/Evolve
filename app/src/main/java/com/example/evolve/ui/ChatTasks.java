package com.example.evolve.ui;

import com.example.evolve.data.Models;
import java.util.ArrayList;
import java.util.List;

/** Pure presentation rules shared by the conversation and the task list. */
final class ChatTasks {
    private ChatTasks() {}

    static boolean pending(Models.ChatTask t) {
        return "running".equals(t.state) || "queued".equals(t.state) || "paused".equals(t.state);
    }

    static boolean retryable(Models.ChatTask t) {
        return "failed".equals(t.state) && !t.photo && (t.result == null || !t.result.changed);
    }

    static String title(Models.ChatTask t) {
        if ("running".equals(t.state)) {
            return ChatProgress.start(0, t.photo).next(t.stage == null ? "" : t.stage, t.attempt, 2, 0).title;
        }
        if ("queued".equals(t.state)) return t.position > 0 ? "排队中 · 第 " + t.position + " 位" : "等待执行";
        if ("paused".equals(t.state)) return "需要你确认";
        if ("done".equals(t.state)) return "已完成";
        if ("cancelled".equals(t.state)) return "已取消";
        if ("partial".equals(t.state)) return "部分完成 · 请核对";
        if ("interrupted".equals(t.state)) return "结果待核对";
        return "未完成";
    }

    static String text(Models.ChatTask t) {
        return (t.photo ? "[照片] " : "") + (t.message == null ? "" : t.message);
    }

    static String detail(Models.ChatTask t) {
        String why = t.detail == null ? "" : t.detail;
        if (why.isEmpty() && t.result != null && t.result.reply != null) why = t.result.reply;
        if (why.isEmpty() && pending(t)) why = "可以离开此页，稍后回来查看结果。";
        return text(t) + "\n\n" + why + "\n\n" + (pending(t) ? "已等待 " : "用时 ")
                + t.elapsedMs / 1000 + " 秒" + (t.code == null || t.code.isEmpty() ? "" : "  ·  " + t.code);
    }

    static List<Models.ChatTask> ordered(List<Models.ChatTask> tasks) {
        List<Models.ChatTask> result = new ArrayList<>();
        for (Models.ChatTask t : tasks) if (pending(t)) result.add(t);
        for (int i = tasks.size() - 1; i >= 0; i--)
            if (!pending(tasks.get(i))) result.add(tasks.get(i));
        return result;
    }

    static String signature(List<Models.ChatTask> tasks) {
        StringBuilder s = new StringBuilder();
        for (Models.ChatTask t : tasks)
            s.append(t.requestId).append('/').append(t.state).append('/').append(t.position)
                    .append('/').append(t.stage).append('/').append(t.attempt).append('|');
        return s.toString();
    }
}
