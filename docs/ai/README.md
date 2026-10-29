# Evolve 双模型开发工作流

用户在 Codex 提需求，当前 GPT 会话负责指导、审查和验证；本机 Claude Code 通过订阅登录实现和修复。双方通过版本化任务和完整证据包交接，用户无需复制提示词。

```text
用户需求 → GPT 设计 / READY Spec
                 ↓
         Claude 实现（独立工作区）
                 ↓
         宿主检查 → 失败成批修复
                 ↓
          GPT 审查与独立验证
           ↙ REVISE      ↘ PASS
   同一 Claude session     已审实现分支 / 验证结果
```

- [自动调度与恢复](automation.md)：由 Codex 执行的步骤与命令。
- [五小时额度安排](budget.md)：观察值、批次大小、限额时的续接。
- [初始验证结果](verification.md)：实际通过项、环境阻塞与既有 lint 问题。
- [任务模板](templates/task.spec.json)：架构、范围、AC、检查和回滚。
- [GPT 设计提示](prompts/design.md) 与 [审查提示](prompts/review.md)。
- [项目约束](../../CLAUDE.md) 与 [可信检查](../../scripts/ai_dispatch_config.json)。

默认最多 3 轮 Claude 实现，每轮 30 turns、900 秒。调度器只调用 Claude CLI；GPT 使用当前 Codex 会话，不另开 GPT API 或递归会话。该时间上限是单次工程保护，不代表订阅额度。

此配置不启动后台定时任务，不会在聊天结束后自行恢复。当前没有具体业务开发任务，模板保持 DRAFT。新需求到来时由 GPT 建立真实 Spec 并启动。
