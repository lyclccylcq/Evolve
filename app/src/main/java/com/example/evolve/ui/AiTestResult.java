package com.example.evolve.ui;

/** 手动测试的弹窗只包含本地文案和已分类错误，不展示上游返回的自由文本。 */
final class AiTestResult {
    final String title;
    final String message;
    final boolean passed;

    private AiTestResult(String title, String message, boolean passed) {
        this.title = title;
        this.message = message;
        this.passed = passed;
    }

    static AiTestResult success(boolean saved, boolean imageAccepted) {
        return new AiTestResult(saved ? "测试通过，配置已保存" : "连接测试通过",
                "模型已响应并完成工具调用。" + (imageAccepted ? "已接受测试图片。" : "")
                        + (saved ? "\n\n教练将使用这份配置。" : "\n\n本次仅测试，未保存。要应用这份配置，请点「测试并保存」。"),
                true);
    }

    static AiTestResult invalid(String hint) {
        return new AiTestResult("请检查 AI 配置", hint + "。\n\n本次未发送测试请求。", false);
    }

    static AiTestResult failure(boolean save, CoachIssue issue) {
        if (save && !issue.rejectedBeforeSave()) {
            return new AiTestResult("保存结果待确认",
                    issue.settingsText() + "\n\n请重新打开 AI 设置核对已保存的配置，再决定是否重试。", false);
        }
        return new AiTestResult("连接测试失败", issue.settingsText()
                + (save ? "\n\n未保存本次修改，原配置保持不变。" : "\n\n本次仅测试，未更改配置。"), false);
    }
}
