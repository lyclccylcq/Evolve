package com.example.evolve.ui;

import com.example.evolve.data.Models;
import org.junit.Test;
import static org.junit.Assert.*;

public class TrainingReportTextTest {
    private Models.CoachReview proposal() {
        Models.CoachReview job = new Models.CoachReview();
        job.id = 7; job.briefVersion = 2; job.status = "ready"; job.decision = "confirmation_required";
        job.isCurrent = true; job.canApply = true;
        job.summary = "本次负荷偏高，先维持重量。";
        job.attention = "末组吃力，先不加重。";
        job.reason = "内部复核步骤：综合资料、器材和训练，分析了很长的过程。";
        return job;
    }

    @Test public void reportShowsJudgmentAndDecisionWithoutProcessReason() {
        Models.CoachReview job = proposal();
        String text = TrainingReportText.report(job);
        assertTrue(text.contains("本次负荷偏高"));
        assertTrue(text.contains("末组吃力，先不加重。"));
        assertTrue(text.contains("建议修改计划"));
        assertFalse(text.contains("内部复核步骤"));
        assertFalse(text.contains("综合资料"));
        assertFalse(text.contains("…"));
        assertTrue(TrainingReportText.canConfirm(job));
    }

    @Test public void staleAndPendingReceiptsCannotExposeAConfirmationOrFalseSuccess() {
        Models.CoachReview job = proposal();
        job.isCurrent = false;
        assertFalse(TrainingReportText.canConfirm(job));
        assertTrue(TrainingReportText.planStatus(job).contains("过期"));
        job.isCurrent = true; job.status = "queued"; job.decision = "adjusted";
        assertFalse(TrainingReportText.canConfirm(job));
        assertFalse(TrainingReportText.report(job).contains("计划已修改"));
        job.status = "ready"; job.decision = "kept";
        assertFalse(TrainingReportText.canConfirm(job));
        assertEquals("无需修改计划", TrainingReportText.planStatus(job));
    }

    @Test public void oldLongOutputKeepsOnlyCompleteShortReminders() {
        Models.CoachReview job = proposal();
        job.attention = "旧版很长的说明与训练过程，需要反复解释为什么进行这样的复核，所以这里超过了提醒允许的长度。末组吃力，先不加重。注意补记余力。还有第三项。";
        String text = TrainingReportText.report(job);
        assertTrue(text.contains("末组吃力，先不加重。\n注意补记余力。"));
        assertFalse(text.contains("第三项"));
        assertFalse(text.contains("旧版很长"));
        assertFalse(text.contains("…"));
    }

    @Test public void unusableOutputIsUnknownRatherThanNoProblems() {
        Models.CoachReview job = proposal();
        job.attention = "这段内容已经被旧版截断…";
        String text = TrainingReportText.report(job);
        assertTrue(text.contains("暂未形成明确提醒"));
        assertFalse(text.contains("暂无需要特别注意的问题"));
        assertFalse(text.contains("…"));
    }

    @Test public void legacySummaryIsOmittedInsteadOfRepeatingTheWorkoutInventory() {
        Models.CoachReview job = proposal(); job.briefVersion = 0;
        job.summary = "完成了卧推三组和跑步。";
        String text = TrainingReportText.report(job);
        assertFalse(text.contains("卧推三组"));
        assertFalse(text.contains("训练评价"));
        assertTrue(text.contains("需要注意"));
        assertTrue(text.contains("建议修改计划"));
    }

    @Test public void absentAssessmentDoesNotAddAnEmptyOrInventorySection() {
        Models.CoachReview job = proposal(); job.summary = "";
        job.attention = "暂无需要特别注意的问题。";
        String text = TrainingReportText.report(job);
        assertFalse(text.contains("训练评价"));
        assertTrue(text.contains("暂无需要特别注意的问题。"));
    }
}
