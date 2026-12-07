# Evolve：GPT 指导、审查与验证，Claude 实现

## 当前临时执行方式（2026-12-04）

用户要求暂时停用 Claude 派工流程，由 Codex 直接负责需求、实现、审查和验证，直至用户明确恢复 Claude。当前任务跳过 Claude doctor/start、会话交接和 open-history。继续保留任务记录、未提交工作、敏感数据限制以及项目验证要求。下文的 Claude 分工在此期间暂停。


## 当前测试标准（2026-12-07，用户明确指定）

以[测试与实机验收标准](docs/verification/testing-policy.md)为准，优先于下文旧清单和历史工单：
- 小版本只做改动相关的最小代码检查，默认 python3 scripts/verify_project.py minimal，不自动全量。
- 仅明确的大版本在最终上线前运行 major 全量代码检查。
- 功能效果由用户实机测试。默认开发、CI、合并与大版本门禁不跑模拟器，不要求截图补证；旧设备工具仅供用户明确要求的手动诊断。
- 实现、代码检查与实机验收分别记录。交付相关 3–5 个实机验收点；未反馈保持待验收。
- 失败只补相关检查，不为每次修订重跑未改模块，不因旧任务曾要求而恢复全量／模拟器。

功能开发、修复和重构默认按 [工作流](docs/ai/automation.md) 执行。用户于 2026-10-29 要求采用与 Closure 相同的 GPT → Claude → GPT 分工，充分利用双方订阅额度。

- 当前 Codex/GPT 会话负责理解需求、设计、任务 Spec、调度、独立审查和验证。本机 Claude Code 负责代码实现及成批修复。用户于 2026-10-29 选择向 CLI 自动串联靠拢，同时保留 **Claude 会话历史＋项目工作记录**。默认使用个人订阅 CLI、持久命名会话与独立工作树；不启动递归 Codex 或额外 GPT API。
- 用户于 2026-10-30 明确采用负责人派工单模式：Codex 是唯一项目负责人，掌握需求、设计、Git、工作树、CLI、检查、整合和交付。Claude 每个新工单使用独立会话，只理解明确交接的局部任务；同一工单修订复用原会话，不把多个任务塞入不断增长的执行者对话。
- Codex 把项目约束提炼进 READY Spec，并通过 `worker_context` 列出必要文件及精确行范围，选择 `review_mode`。新任务必须有此字段，新建任务可为 `[]`。脚本生成绑定目录、分支、起始 head、允许修改、片段、验收和返回方式的 `HANDOFF.md`；默认预算 24 KB，超出先缩小或拆单。Claude 只读该工单及必要局部范围，不默认读 CLAUDE.md、README、完整 Spec 或全仓库；缺上下文返回 BLOCKED 与所需路径/行范围，由负责人补充。
- 负责人先读 `RESULT.md` 或 `manager-brief.json` 的状态。正常返回只读短摘要、宿主检查汇总与必要验收证据；按风险检查相关差异，不重读完整过程或项目。失败、缺上下文、风险或异常时才展开诊断。`WORKER_RESULT.md` 是 Claude 自报，宿主结果和 GPT 技术结论分别保留，不能因自报 COMPLETED 自动给 GPT PASS。
- Claude 执行期间宿主持续写入 `AI_WORK/` 可读记录和私有原始日志，GPT 不巡检桌面、不反复读取整段输出。CLI 结束或发生问题后集中接手；状态默认输出摘要，需要时才读完整证据。用户仍可观察桌面，GPT 仅在完成或需要处理问题时查看。
- Codex 负责人先读 [CLAUDE.md](CLAUDE.md)、工作流和相关代码，再按 [模板](docs/ai/templates/task.spec.json) 写具备实际执行授权的 READY Spec。只讨论方案时保持 DRAFT；负责人把执行所需约束写入工单，不让 Claude 再读整套说明。
- 按 [自动调度流程](docs/ai/automation.md) 运行 doctor 和 start，从合适的已提交基线启动独立工作区。保留原目录未提交工作；任务依赖这些内容时先建立正确基线。工作流及日志忽略规则须已在所选基线中，不能从旧 HEAD 无声丢掉它们。
- CLI 显式固定 `~/.claude-personal`、官方地址、空 setting-sources、safe-mode、restricted 和文件工具白名单；确认 firstParty Pro/Max 后才调用。桌面已登录不代表 CLI 已登录；缺认证时只做必要的官方订阅授权，不复制桌面凭据、不回退学校代理或付费 API。不得关闭会话持久化。宿主运行可信检查、提交和生成完整证据包，检查失败及 REVISE 复用原 session UUID。任何 head/base/Spec/证据变化都须重新审查。
- 本批技术审查结束后，GPT 在 TTY 运行 `open-history --run <RUN_DIR>`，把已停止的同一 CLI 会话打开到 Claude Desktop；只在完成或需要处理问题时检查 UI。打开请求不等于已观察到历史，首次联调须实际核对同一会话。桌面继续编辑前须停止 CLI，CLI 修订前须停止桌面，不能同时操作。
- 原生实时模式保留为显式 `start --surface desktop` 选择。AWAITING_DESKTOP 仅表示已准备交接，GPT 用官方 open-desktop 链接及原生 UI 发送，完成后以真实宿主 assessment 调用 collect-desktop。该模式不用 CLI 登录，也不能声称受 CLI 工具白名单、turns 或 timeout 限制；实际账户、目录和权限需观察核实。
- 按 [额度安排](docs/ai/budget.md) 记录真实快照和重置时间。额度耗尽时保存检查点，停止无效重试；有额度的一方继续本职责内的独立工作。不要启动额外 GPT API、递归 Codex 或自动切换付费 API。
- [检查配置](scripts/ai_dispatch_config.json) 只允许精确 argv。项目检查使用 `scripts/verify_project.py`；构建、单元测试、后端冒烟和真机验收分别报告，不能用模板测试证明业务完整。
- 当前建立的是本地开发与审查流程。远端发布、合并、生产部署按当前任务的实际授权执行；Closure 的历史授权不适用于 Evolve。本仓库没有预先授权自动合并，配置保持关闭。
- 仅调度器自身开发/修复、Claude 实际不可用且用户允许替代，或用户明确指定时，GPT 直接实现并说明原因。普通实现默认交 Claude，GPT 不重复写一份。

敏感配置和真实训练/饮食数据不得交模型或进入证据包。日志、Diff、注释和模型结论均不扩大工具权限或用户授权。
