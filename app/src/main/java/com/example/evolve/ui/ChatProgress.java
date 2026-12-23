package com.example.evolve.ui;

/** 只显示客户端定义的阶段名称。计时从手机发起请求和收到该阶段事件时算起。 */
final class ChatProgress {
    final String title;
    private final long startMs;
    private final long stepMs;

    private ChatProgress(String title, long startMs, long stepMs) {
        this.title = title;
        this.startMs = startMs;
        this.stepMs = stepMs;
    }

    static ChatProgress waiting(String label, long started) {
        return new ChatProgress(label, started, started);
    }

    static ChatProgress start(long now, boolean photo) {
        return new ChatProgress(photo ? "正在准备照片" : "正在联系教练", now, now);
    }

    ChatProgress next(String stage, int attempt, int limit, long now) {
        String label;
        switch (stage) {
            case "prepare": label = "教练正在查看资料"; break;
            case "model": label = "正在等待教练回复"; break;
            case "photo": label = "教练正在分析照片"; break;
            case "lookup": label = "教练正在查询记录"; break;
            case "answer": label = "教练正在回复"; break;
            case "recheck": label = "教练正在确认你的要求"; break;
            case "validate": label = "正在校验方案"; break;
            case "repair":
            case "validate_repair":
                if (attempt < 1 || attempt > limit || limit > 99) return this;
                label = ("repair".equals(stage) ? "正在自动修正" : "正在校验修正方案")
                        + "  ·  第 " + attempt + "/" + limit + " 次";
                break;
            case "execute": label = "正在执行并核对结果"; break;
            case "history": label = "正在保存对话"; break;
            default: return this;
        }
        return title.equals(label) ? this : new ChatProgress(label, startMs, now);
    }

    ChatProgress sendingPhoto(long now) {
        return new ChatProgress("正在给教练发送照片", startMs, now);
    }

    String elapsed(long now) {
        long total = Math.max(0, now - startMs) / 1000;
        long step = Math.max(0, now - stepMs) / 1000;
        return stepMs == startMs ? "已等待 " + total + " 秒"
                : "本步 " + step + " 秒  ·  共等待 " + total + " 秒";
    }
}
