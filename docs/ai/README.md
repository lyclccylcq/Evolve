# Evolve 双模型开发工作流

用户在 Codex 提需求，当前 GPT 会话负责指导、审查和验证；Claude 在桌面客户端的 Code 会话与独立 Git 工作树中实现和修复。GPT 交接任务与反馈，运行过程由用户观察；Claude 完成或需要处理问题时，GPT 再看界面，集中检查和审查。用户无需复制提示词，GPT 不持续截图或轮询界面。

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

默认最多 3 轮实现批次。桌面模式通过官方任务链接预填工作目录与提示词，由当前 GPT 操作真实 Code UI，不启动隐藏模型进程，也不要求 CLI 另行登录。可选 CLI 模式才有每轮 30 turns、900 秒限制，这些限制不能用于声称控制了桌面会话。GPT 使用当前 Codex 会话，不另开 GPT API 或递归会话。

此配置不启动后台定时任务，不会在聊天结束后自行调度。新需求由 GPT 建立真实 READY Spec；模板保持 DRAFT。任务在 Claude 桌面中保留可见记录，额度与中断按真实界面记录后续接。
