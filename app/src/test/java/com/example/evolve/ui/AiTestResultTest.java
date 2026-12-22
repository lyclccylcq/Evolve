package com.example.evolve.ui;

import org.junit.Test;

import java.net.SocketTimeoutException;
import static org.junit.Assert.*;

public class AiTestResultTest {
    @Test public void successShowsWhetherConfigurationWasSavedAndPictureWasTried() {
        AiTestResult test = AiTestResult.success(false, true);
        assertTrue(test.passed);
        assertTrue(test.message.contains("未保存"));
        assertTrue(test.message.contains("测试图片"));
        AiTestResult save = AiTestResult.success(true, false);
        assertTrue(save.title.contains("已保存"));
        assertFalse(save.message.contains("图片"));
    }

    @Test public void rejectionAndLostAcknowledgementAreDifferentOutcomes() {
        AiTestResult rejection = AiTestResult.failure(true, CoachIssue.unavailable("ai_tools_required"));
        assertFalse(rejection.passed);
        assertTrue(rejection.title.contains("失败"));
        assertTrue(rejection.message.contains("AI_TOOLS_REQUIRED"));
        assertTrue(rejection.message.contains("原配置保持不变"));
        CoachIssue interrupted = CoachIssue.connection(new SocketTimeoutException("secret-synthetic"));
        AiTestResult unknown = AiTestResult.failure(true, interrupted);
        assertTrue(unknown.title.contains("待确认"));
        assertFalse(unknown.message.contains("原配置保持不变"));
        assertFalse(unknown.message.contains("secret-synthetic"));
        assertTrue(AiTestResult.failure(false, interrupted).title.contains("失败"));
        assertTrue(AiTestResult.invalid("请填写模型名").message.contains("未发送"));
    }
}
