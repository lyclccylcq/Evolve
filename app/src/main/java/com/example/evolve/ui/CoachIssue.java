package com.example.evolve.ui;

import com.example.evolve.data.Models;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.IOException;
import java.net.ConnectException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.util.Locale;

import javax.net.ssl.SSLException;

import okhttp3.ResponseBody;
import retrofit2.Response;

/** 仅使用固定错误码。上游正文、异常信息和地址都不能进入提示或复制内容。 */
final class CoachIssue {
    private static final String CHECK = "保存结果还不能确认。请先核对最新记录，避免重复提交。";
    private static final String NONE = "本次没有保存修改。";
    private static final String PARTIAL = "部分步骤已完成。请核对回复，只处理未完成的部分。";
    final String title;
    final String advice;
    final String code;
    final String result;

    private CoachIssue(String title, String advice, String code, String result) {
        this.title = title;
        this.advice = advice;
        this.code = code.toUpperCase(Locale.ROOT);
        this.result = result;
    }

    String settingsText() {
        return title + "\n" + advice + "\n错误码 " + code;
    }

    boolean rejectedBeforeSave() {
        return NONE.equals(result);
    }

    boolean offerSettings() {
        return code.startsWith("AI_") && !code.equals("AI_STORAGE_UNAVAILABLE");
    }

    private static CoachIssue rejected(String title, String advice, String code) {
        return new CoachIssue(title, advice, code, NONE);
    }

    static CoachIssue interrupted() {
        return new CoachIssue("发送中断 · 结果待核对", "请查看最近的教练回复。", "SEND_INTERRUPTED", CHECK);
    }

    static CoachIssue photoRead() {
        return rejected("手机 · 照片无法读取", "请重新拍摄后再发送。", "PHOTO_READ");
    }

    static CoachIssue connection(Throwable error) {
        if (error instanceof SocketTimeoutException)
            return new CoachIssue("连接超时 · 来源待确认", "手机没有及时收到 Evolve 的回复。请检查网络，稍后查看最新消息。", "CLIENT_TIMEOUT", CHECK);
        if (error instanceof UnknownHostException)
            return new CoachIssue("连接问题 · 找不到服务器", "请检查手机网络、服务器地址和域名解析。", "DNS_FAILED", CHECK);
        if (error instanceof SSLException)
            return new CoachIssue("连接问题 · 安全连接失败", "请核对设备时间和服务器地址。如仍失败，请联系维护者检查证书。", "TLS_FAILED", CHECK);
        if (error instanceof ConnectException)
            return new CoachIssue("连接问题 · 无法连接 Evolve", "请检查手机网络和服务器地址。若其他页面也打不开，请联系维护者。", "CONNECT_FAILED", CHECK);
        if (error instanceof IOException)
            return new CoachIssue("连接中断 · 来源待确认", "手机和 Evolve 之间的通信未完成。请检查网络并刷新页面。", "IO_FAILED", CHECK);
        return new CoachIssue("Evolve · 无法读取回复", "请检查客户端与服务器版本，必要时联系维护者。", "INVALID_RESPONSE", CHECK);
    }

    static CoachIssue http(Response<?> response) {
        String code = "";
        try (ResponseBody body = response.errorBody()) {
            if (body != null) {
                JsonObject data = JsonParser.parseString(body.string()).getAsJsonObject();
                code = field(data, "diagnosis");
                if (code.isEmpty()) code = field(data, "code");
            }
        } catch (IOException | RuntimeException ignored) {
            // 代理可能返回 HTML 或空响应。仅按 HTTP 状态给出有依据的提示。
        }
        return classify(response.code(), code);
    }

    private static String field(JsonObject data, String name) {
        JsonElement value = data.get(name);
        return value != null && value.isJsonPrimitive() && value.getAsJsonPrimitive().isString()
                ? value.getAsString() : "";
    }

    static CoachIssue unavailable(String code) {
        if (code == null || code.isEmpty())
            return rejected("Evolve · 无法读取 AI 配置", "请稍后重试或联系维护者。", "CONFIG_UNAVAILABLE");
        return classify(200, code);
    }

    private static CoachIssue classify(int status, String code) {
        if (status == 401 || status == 403)
            return rejected("Evolve · 登录验证失败", "请检查 Evolve 账号和访问口令，重新登录。", "HTTP_" + status);
        switch (code) {
            case "ai_configuration_required":
                return rejected("AI 设置 · 尚未配置", "请填写服务地址、模型名和 API Key，测试并保存。", code);
            case "ai_credentials_rejected":
                return rejected("AI 服务 · 密钥或权限被拒绝", "请在 AI 设置中测试连接，核对密钥、模型权限及服务余额。", code);
            case "ai_key_required":
                return rejected("AI 设置 · 需要新密钥", "更换服务地址后，请填写该服务对应的 API Key。", code);
            case "ai_invalid_endpoint":
            case "ai_invalid_config":
            case "ai_invalid_provider_config":
                return rejected("AI 设置 · 配置未通过", "请核对 HTTPS 根地址、接口类型、模型名和密钥格式，再测试连接。", code);
            case "ai_vision_disabled":
                return rejected("AI 设置 · 未启用图片", "请启用图片能力并测试，或改用文字提问。", code);
            case "ai_tools_required":
            case "ai_protocol_error":
                return rejected("AI 服务 · 回复格式不符合要求", "请检查模型和接口类型是否支持工具调用。发送照片时还需要图片能力。", code);
            case "ai_rate_limited":
                return rejected("AI 服务 · 限流或额度不足", "请稍后重试，或到 AI 服务商处检查调用额度和余额。", code);
            case "ai_input_too_long":
                return rejected("AI 服务 · 内容过长", "请缩短问题或拆分任务，必要时选择支持更长上下文的模型。", code);
            case "ai_timeout":
                return rejected("AI 服务 · 等待回复超时", "未在时限内取得 AI 回复。可稍后重试，或将多天计划分开调整。", code);
            case "ai_connect_timeout":
                return rejected("AI 连接 · 建立连接超时", "Evolve 未能及时连上 AI 服务。请核对服务地址并测试连接。", code);
            case "ai_write_timeout":
                return rejected("AI 连接 · 发送超时", "Evolve 向 AI 服务发送内容时超时。请稍后重试或缩短输入。", code);
            case "ai_connection_failed":
                return rejected("AI 连接 · 请求未完成", "请在 AI 设置中核对服务地址并测试连接。若仍失败，请排查服务器到 AI 服务的网络。", code);
            case "ai_upstream_error":
                return rejected("AI 服务 · 请求未完成", "请稍后测试连接，查看 AI 服务商的服务状态和额度。", code);
            case "ai_test_rate_limited":
                return rejected("Evolve · 测试过于频繁", "请等待一分钟再测试连接。", code);
            case "queue_full":
                return rejected("教练任务已排满", "请在任务列表中取消等待项，或等前面的任务完成。", code);
            case "queue_timeout":
                return rejected("排队时间过长", "本次没有执行，请核对最新计划后重试。", code);
            case "evolve_daily_limit":
                return rejected("Evolve · 今日 AI 次数已用完", "请明天再试，或先手动记录。", code);
            case "ai_storage_unavailable":
                return rejected("Evolve 服务器 · 配置存储不可用", "请联系维护者检查服务器的 AI 配置存储。", code);
            case "coach_server_error":
                return new CoachIssue("Evolve 服务器 · 处理失败", "请把错误码和发生时间提供给维护者。", code, CHECK);
        }
        String http = "HTTP_" + status;
        if (status >= 200 && status < 300) return connection(null);
        if (status == 400 || status == 413 || status == 422)
            return rejected("请求内容 · 未通过检查", "请检查输入内容和照片大小，再试一次。", http);
        if (status == 404)
            return rejected("Evolve · 未找到请求的内容", "请确认记录仍存在，并核对服务器地址与版本。", http);
        if (status == 429)
            return rejected("请求受限 · 来源待确认", "请稍后重试，检查 Evolve 和 AI 服务的额度。", http);
        if (status == 500 || status == 503)
            return new CoachIssue("Evolve 服务器 · 暂时不可用", "请稍后刷新页面。若持续出现，请联系维护者。", http, CHECK);
        return new CoachIssue("请求失败 · 来源待确认", "没有收到明确的错误来源。请检查其他页面是否可用，再测试 AI 连接。", http, CHECK);
    }

    /** HTTP 200 也可能仅部分执行。始终以实际写入和回读状态为准。 */
    static CoachIssue receipt(Models.ChatReply reply) {
        boolean changed = reply.changed;
        String reason = "";
        boolean failed = "failed".equals(reply.executionStatus) || "partial".equals(reply.executionStatus);
        if (reply.actions != null) for (Models.ActionReceipt action : reply.actions) {
            if (action == null) continue;
            if (action.uncertain || (action.changed && "failed".equals(action.status)))
                return new CoachIssue("Evolve · 保存结果待核对", "服务器未能确认修改后的内容。", "VERIFY_FAILED", CHECK);
            changed |= action.changed;
            if ("failed".equals(action.status)) {
                failed = true;
                if (reason.isEmpty() && action.reasonCode != null) reason = action.reasonCode;
            }
        }
        String result = changed || "partial".equals(reply.executionStatus) ? PARTIAL : NONE;
        String cause = reply.diagnosis;
        if (cause != null && !cause.isEmpty()) {
            if ("conflict".equals(cause)) reason = cause;
            else {
                CoachIssue problem = classify(200, cause);
                return new CoachIssue(problem.title, problem.advice, problem.code, result);
            }
        }
        if (!failed) return null;
        String title;
        String advice = "请查看教练回复中标出的步骤和处理建议。";
        switch (reason) {
            case "duration_limit":
                title = "训练规则 · 预计时长超限";
                advice = "请核对单次训练时长。预计时间包括组间休息、动作转换和拉伸。";
                break;
            case "equipment_missing":
                title = "训练规则 · 所需器材不可用";
                advice = "请检查当前场地的器材，或指定可以替换的动作。";
                break;
            case "empty_day": case "day_type": case "day_format": case "rest_day":
            case "move_limit": case "stretch_format": case "weekday_range": case "no_weekly_plan":
                title = "训练规则 · 计划未通过检查";
                break;
            case "conflict": case "record_missing":
                title = "记录状态 · 数据已变化";
                advice = "请刷新并核对当前记录，再决定是否继续修改。";
                break;
            case "preflight": case "storage_busy": case "execution_error": case "verification_failed":
                title = "Evolve 服务器 · 处理失败";
                break;
            default:
                title = "教练 · 有步骤未完成";
                reason = "ACTION_FAILED";
        }
        return new CoachIssue(title, advice, reason, result);
    }
}
