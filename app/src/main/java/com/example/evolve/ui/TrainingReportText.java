package com.example.evolve.ui;

import com.example.evolve.data.Models;
import java.util.ArrayList;
import java.util.List;

/** User-facing conclusions; no model reasoning or partial, ellipsized sentences. */
final class TrainingReportText {
    private TrainingReportText() { }

    static String concise(String text, int limit, int count) {
        if (text == null) return "";
        text = text.replace("**", "").replaceAll("(?m)^\\s*(?:[-*•]|\\d+[.)、])\\s*", "");
        List<String> kept = new ArrayList<>();
        for (String part : text.split("(?<=[。！？])|[\\r\\n]+")) {
            part = part.trim();
            if (!part.isEmpty() && part.length() <= limit && !part.contains("…") && !part.contains("...")) {
                kept.add(part);
                if (kept.size() == count) break;
            }
        }
        return String.join("\n", kept);
    }

    static boolean canConfirm(Models.CoachReview job) {
        return job != null && job.id > 0 && "ready".equals(job.status)
                && "confirmation_required".equals(job.decision) && job.isCurrent && job.canApply;
    }

    static String planStatus(Models.CoachReview job) {
        if (job == null) return "尚未评估计划";
        if ("queued".equals(job.status) || "running".equals(job.status)) return "正在评估是否需要修改";
        if ("superseded".equals(job.status)) return "记录已更新，需重新评估";
        if (!"ready".equals(job.status)) return "暂未完成评估";
        if ("confirmation_required".equals(job.decision))
            return canConfirm(job) ? "建议修改计划" : "建议已过期，需重新评估";
        if ("adjusted".equals(job.decision)) return "计划已修改";
        if ("kept".equals(job.decision)) return "无需修改计划";
        if ("discarded".equals(job.decision)) return "保持原计划";
        if ("undone".equals(job.decision)) return "已撤销计划修改";
        return "暂无法确认是否需要修改";
    }

    static String report(Models.CoachReview job) {
        String assessment = job.briefVersion == 2 ? concise(job.summary, 45, 1) : "";
        String attention = concise(job.attention, 24, 2);
        if (attention.isEmpty()) attention = "暂未形成明确提醒。";
        return (assessment.isEmpty() ? "" : "**训练评价**\n" + assessment + "\n\n")
                + "**需要注意**\n" + attention + "\n\n**计划建议**\n" + planStatus(job) + "。";
    }
}
