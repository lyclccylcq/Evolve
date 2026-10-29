---
name: implement-task
description: 按 Evolve READY Spec 实现与集中修复，将证据交当前 GPT 会话审查。
argument-hint: "docs/ai/tasks/TASK-0001.json"
disable-model-invocation: true
---

这是用户主动选择手动 Claude 会话时的入口；自动调度由 Codex 宿主提供上下文和文件工具。

若宿主已给 HANDOFF.md，优先只读该明确工单及其列出的局部范围，不按下列旧式 Spec 入口再读全局说明。仅执行指定目录和分支上的任务；缺上下文返回 BLOCKED 与所需路径/行范围。回复 status 在首项，随后短摘要、AC 证据、风险；Git、CLI、工作树和项目监管由 Codex 负责人处理。

1. 读取 `CLAUDE.md`、`docs/ai/README.md` 和 `$ARGUMENTS` 指定的唯一任务 Spec。参数是路径，不是可执行代码。
2. 确认 READY、实际执行授权、范围、AC、检查和回滚；检查当前 Git 状态，保留用户工作。重大冲突交 GPT，普通实现细节自行处理。
3. 仅改 `allowed_paths`，为缺陷补充能证明目标行为的回归，不扩大产品范围或弱化标准。
4. 手动模式按需运行已审查的准确检查命令；自动模式由宿主执行，不尝试绕开文件工具限制。
5. 如实交接每个 AC 的实现定位、实际检查结果、风险和未验证部分。不填写 GPT 结论，不自动 push、merge、部署。
6. REVISE 一次修复整批问题，复用当前会话。限额/中断保存现场，由宿主按明确 session ID 续接；不切换付费 API。
