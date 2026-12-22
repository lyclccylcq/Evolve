package com.example.evolve.ui;

import com.example.evolve.data.Models;
import com.google.gson.FieldNamingPolicy;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;

import org.junit.Test;

import java.net.ConnectException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;

import javax.net.ssl.SSLException;

import okhttp3.MediaType;
import okhttp3.ResponseBody;
import retrofit2.Response;

import static org.junit.Assert.*;

public class CoachIssueTest {
    private static final Gson JSON = new GsonBuilder()
            .setFieldNamingPolicy(FieldNamingPolicy.LOWER_CASE_WITH_UNDERSCORES).create();

    private static CoachIssue http(int status, String body) {
        return CoachIssue.http(Response.error(status, ResponseBody.create(
                MediaType.parse("application/json"), body)));
    }

    private static CoachIssue error(int status, String code) {
        return http(status, "{\"code\":\"" + code + "\",\"detail\":\"private-marker\"}");
    }

    private static CoachIssue receipt(String json) {
        return CoachIssue.receipt(JSON.fromJson(json, Models.ChatReply.class));
    }

    @Test public void same502DistinguishesProviderServerAndUnknownProxy() {
        CoachIssue timeout = http(502, "{\"code\":\"ai_connection_failed\",\"diagnosis\":\"ai_timeout\"}");
        assertEquals("AI_TIMEOUT", timeout.code);
        assertTrue(timeout.offerSettings());
        assertTrue(error(502, "ai_connect_timeout").title.contains("建立连接"));
        assertTrue(error(502, "ai_write_timeout").title.contains("发送超时"));
        assertTrue(timeout.title.contains("等待回复超时"));
        assertTrue(error(502, "coach_server_error").title.contains("Evolve 服务器"));
        assertTrue(error(502, "coach_server_error").result.contains("核对"));
        assertTrue(error(502, "ai_credentials_rejected").title.contains("AI 服务"));
        assertTrue(error(502, "ai_connection_failed").title.contains("AI 连接"));
        assertTrue(http(502, "<html>private-marker</html>").title.contains("来源待确认"));
    }

    @Test public void distinguishesSignInStorageConfigAndQuota() {
        assertTrue(error(401, "ai_credentials_rejected").title.contains("Evolve"));
        assertTrue(error(503, "ai_storage_unavailable").title.contains("服务器"));
        assertFalse(error(503, "ai_storage_unavailable").offerSettings());
        assertTrue(error(400, "ai_key_required").title.contains("AI 设置"));
        assertTrue(error(429, "ai_test_rate_limited").advice.contains("一分钟"));
        assertTrue(error(429, "evolve_daily_limit").title.contains("今日"));
        assertTrue(error(502, "ai_rate_limited").title.contains("AI 服务"));
        assertTrue(error(502, "ai_input_too_long").title.contains("内容过长"));
        assertTrue(error(400, "ai_tools_required").advice.contains("工具"));
        assertTrue(error(413, "").advice.contains("照片"));
        assertTrue(CoachIssue.unavailable("ai_storage_unavailable").title.contains("服务器"));
    }

    @Test public void networkFailureDoesNotAssumeAiFailureOrInviteDuplicateSubmissions() {
        for (Throwable error : new Throwable[]{new SocketTimeoutException("private-marker"),
                new UnknownHostException("private-marker"), new SSLException("private-marker"),
                new ConnectException("private-marker")}) {
            CoachIssue issue = CoachIssue.connection(error);
            assertFalse(issue.title.contains("AI"));
            assertTrue(issue.result.contains("核对"));
            assertFalse(issue.settingsText().contains("private-marker"));
        }
        assertTrue(CoachIssue.http(Response.success(null)).result.contains("核对"));
        assertTrue(CoachIssue.interrupted().result.contains("重复"));
    }

    @Test public void rawResponseAndUnknownIdentifiersNeverReachUserOrClipboard() {
        for (String body : new String[]{"{\"code\":\"private-marker\",\"detail\":\"private-marker\"}",
                "{\"code\":{},\"diagnosis\":[\"private-marker\"]}", "private-marker", "null", "{}"}) {
            CoachIssue issue = http(502, body);
            assertEquals("HTTP_502", issue.code);
            assertFalse(issue.settingsText().contains("private-marker"));
        }
        assertFalse(error(502, "ai_upstream_error").settingsText().contains("private-marker"));
    }

    @Test public void noSpuriousWarningOnSuccessfulOrReadOnlyReply() {
        assertNull(receipt("{\"execution_status\":\"completed\",\"changed\":true}"));
        assertNull(receipt("{\"execution_status\":\"read_only\",\"actions\":null}"));
        assertNull(receipt("{\"reply\":\"ok\"}"));
    }

    @Test public void failedPlanPreservesRuleButReportsInterruptedCorrectionFirst() {
        String failed = "\"execution_status\":\"failed\",\"actions\":[{\"status\":\"failed\","
                + "\"reason_code\":\"duration_limit\"}]}";
        CoachIssue plan = receipt("{" + failed);
        assertTrue(plan.title.contains("时长超限"));
        assertTrue(plan.result.contains("没有保存"));
        assertEquals("AI_TIMEOUT", receipt("{\"diagnosis\":\"ai_timeout\"," + failed).code);
        assertEquals("EVOLVE_DAILY_LIMIT", receipt("{\"diagnosis\":\"evolve_daily_limit\"," + failed).code);
        assertEquals("CONFLICT", receipt("{\"diagnosis\":\"conflict\"," + failed).code);
    }

    @Test public void partialOrUncertainOverridesGenericRetryGuidance() {
        CoachIssue mixed = receipt("{\"execution_status\":\"partial\",\"changed\":true,\"actions\":["
                + "{\"status\":\"verified\"},{\"status\":\"failed\",\"reason_code\":\"execution_error\"}]}");
        assertTrue(mixed.title.contains("服务器"));
        assertTrue(mixed.result.contains("部分步骤已完成"));
        CoachIssue verify = receipt("{\"diagnosis\":\"ai_timeout\",\"actions\":["
                + "{\"status\":\"failed\",\"uncertain\":true}]}");
        assertTrue(verify.result.contains("避免重复"));
        assertTrue(verify.title.contains("待核对"));
    }
}
