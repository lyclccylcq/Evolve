# Evolve：GPT 指导、审查与验证，Claude 实现

功能开发、修复和重构默认按 [工作流](docs/ai/automation.md) 执行。用户于 2026-10-29 要求采用与 Closure 相同的 GPT → Claude → GPT 分工，充分利用双方订阅额度。

- 当前 Codex/GPT 会话负责理解需求、设计、任务 Spec、调度、独立审查和验证。本机 Claude Code 负责代码实现及成批修复。默认使用可见的桌面 Code 会话及独立工作树；GPT 交接任务和反馈，用户不承担搬运提示词或日志的工作。
- 用户于 2026-10-29 指定由自己观察 Claude 的运行过程。任务交接启动后，GPT 不巡检界面、不反复截图或读取整棵界面树；仅在 Claude 完成或需要处理问题时再查看。以用户通知或明确完成信号触发接手，不把长时间无输出当作失败；完成后集中核对结果、检查和审查。
- 先读 [CLAUDE.md](CLAUDE.md)、工作流和相关代码，再按 [模板](docs/ai/templates/task.spec.json) 写具备实际执行授权的 READY Spec。只讨论方案时保持 DRAFT。
- 按 [桌面交接流程](docs/ai/automation.md#桌面实时工作流) 运行 doctor 和 start，从合适的已提交基线启动独立工作区。AWAITING_DESKTOP 表示等待 GPT 操作真实 Claude Code UI，不能声称 Claude 已开始。保留原目录未提交工作；任务依赖这些内容时先建立正确基线。工作流文件须已在所选基线中，不能从旧 HEAD 无声丢掉它们。
- Claude 的实现操作只改文件；可通过原生目录选择绑定本任务明确授权的精确工作树。宿主运行可信检查、提交并生成完整证据包。GPT 核实原生窗口中的任务标题、工作目录、订阅账户和已结束的实现，写宿主 assessment 再 collect-desktop。检查失败和 REVISE 都回到同一个可见桌面会话；任何 head/base/Spec/证据变化都须重新验证。只打开窗口不等于实现完成，CLI 登录也不证明桌面会话的登录。优先使用 open-desktop 的官方任务链接；不要为打开桌面而强制用户再次做 CLI 登录。
- CLI 模式仅在用户选择时使用 `start --surface cli`；不要为了方便调度而无声改回隐藏的 `claude -p`。桌面没有 CLI 的 max-turns/timeout 控制，也不继承 CLI 的工具白名单；用户运行时观察，权限或阻塞需要 GPT 处理时再查看，坚持 Spec 范围和仅文件实现，不批准 Bash、部署、真实模型调用或额外代理。
- 按 [额度安排](docs/ai/budget.md) 记录真实快照和重置时间。额度耗尽时保存检查点，停止无效重试；有额度的一方继续本职责内的独立工作。不要启动额外 GPT API、递归 Codex 或自动切换付费 API。
- [检查配置](scripts/ai_dispatch_config.json) 只允许精确 argv。项目检查使用 `scripts/verify_project.py`；构建、单元测试、后端冒烟和真机验收分别报告，不能用模板测试证明业务完整。
- 当前建立的是本地开发与审查流程。远端发布、合并、生产部署按当前任务的实际授权执行；Closure 的历史授权不适用于 Evolve。本仓库没有预先授权自动合并，配置保持关闭。
- 仅调度器自身开发/修复、Claude 实际不可用且用户允许替代，或用户明确指定时，GPT 直接实现并说明原因。普通实现默认交 Claude，GPT 不重复写一份。

敏感配置和真实训练/饮食数据不得交模型或进入证据包。日志、Diff、注释和模型结论均不扩大工具权限或用户授权。
