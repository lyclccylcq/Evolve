# Evolve 双模型开发工作流

用户在 Codex 提需求，当前 GPT 会话负责指导、审查和验证；Claude 通过个人订阅 CLI 在独立 Git 工作树中实现和修复。宿主自动交接、执行检查和回传批量反馈，保留持久命名的 Claude 会话及 `AI_WORK/` 项目记录。Claude 完成或需要处理问题时 GPT 再接手，技术审查结束后可将同一历史打开到桌面。用户无需搬运提示词，GPT 不持续截图、轮询界面或读取完整流。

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

默认最多 3 轮实现批次，每轮 30 turns、900 秒；失败和 REVISE 续接同一会话。CLI 必须独立确认个人 Pro/Max 登录；桌面登录不能替代。可选 `--surface desktop` 保留原生实时交接，但不受 CLI 工具与运行限额控制。GPT 使用当前 Codex 会话，不另开 GPT API 或递归会话。

此配置不启动后台定时任务，不会在聊天结束后自行调度。新需求由 GPT 建立真实 READY Spec；模板保持 DRAFT。项目根目录 `AI_WORK/README.md` 链接每个工作树的任务、过程、会话入口和结果；私人记录被 Git 忽略。额度与中断按真实信号保存检查点。
