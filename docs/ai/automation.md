# 自动调度与恢复

用户直接向 Codex 提开发需求。当前 GPT 完成设计和任务边界，通过本机 Claude Code 实现，再独立审查与验证。双方订阅登录复用现有账户，不需要新增 API Key。

## 开始任务

1. 读取 `AGENTS.md`、`CLAUDE.md` 和相关代码，确认需求与 Git 基线。首次保存本工作流后，须让相关工作流文件进入正确的已提交基线；start 会检查这些前提，避免从缺少脚本的旧 HEAD 启动。不要自动把用户无关改动一起提交。
2. GPT 从模板创建 `docs/ai/tasks/TASK-NNNN.json`，写目标、架构、非目标、允许路径、AC、检查、风险和回滚。具备真实执行授权时设 READY；仅讨论时保持 DRAFT。已有 Spec 变更须提升版本。
3. 查看额度及记录的快照，确保留下 GPT 复核余量。主动执行 doctor 与 start，不把命令交给用户代办：

```sh
python3 scripts/ai_dispatch.py doctor
python3 scripts/ai_workflow.py validate --task docs/ai/tasks/TASK-NNNN.json
python3 scripts/ai_dispatch.py start --task docs/ai/tasks/TASK-NNNN.json --base HEAD
```

`--base` 使用实际确认的已提交基线。面向远端 PR 时先 fetch 并使用最新 `origin/main`；不能无声排除需求依赖的未提交内容。

start 在 `.ai-workflow/runs/<task>-<unique>/` 建立独立 Git worktree 和 `codex/` 分支，冻结 Spec 和可信配置。默认最多 3 轮、每轮 30 turns、900 秒；可用 `--max-rounds`、`--max-turns`、`--timeout` 按任务调整。这些值不等于账户用量。

CLI 退出码：0 为操作成功，1 为阻塞/失败，2 为可恢复暂停；退出 2 后读取 state 的具体原因并保留检查点。

Claude safe-mode 禁用自动加载的扩展和 Hooks，但**不会隔离认证和 settings.env**。本项目配置的 `claude_config_dir=~/.claude-personal` 复用已登录的个人账户，与用户终端的 `claude-personal` 一致；学校账户和默认目录不作为回退。其他机器应明确选择自己的个人账户目录，不需要复制凭据。选定目录写入 run，续接保持同一账户。

调度器同时使用 `--setting-sources ''` 排除 user/project/local 设置，清除继承的 API 凭据、供应商选择与代理变量，并固定官方 API 地址。预检、新调用和续接使用同一套参数；不修改用户原来的学校代理配置。发现 managed 文件、选定目录的远端策略缓存或 macOS 管理偏好时先停止核查，不绕过组织策略。

隔离后必须实际报告 firstParty 订阅认证（当前 CLI 的 `authMethod=claude.ai`）和个人 Pro/Max 订阅；缓存账户资料不足以通过。先检查选定的账户目录，已登录则直接复用；仅在确实缺少有效登录时，宿主运行以下命令，由用户在浏览器完成订阅授权；此命令不发送模型请求：

```sh
python3 scripts/ai_dispatch.py login
```

宿主明确要求读取 CLAUDE.md 和冻结 Spec。只提供 Read/Glob/Grep/Edit/Write，不开放 Bash、MCP、GitHub，也不使用权限绕过。文件工具限制不是完整 OS 文件隔离，仍须避免将凭据或真实数据放入上下文。

Codex 的受限 shell 可能阻止 Git 元数据写入、Claude 本机会话保存或 Gradle 缓存/原生库访问。遇到这类真实错误时，GPT 使用执行工具现有的审批机制取得必要访问；不要反复调用模型或改用权限绕过参数。初始真实 CLI 验证证明了文件实现能力，但后来发现全局学校代理，不能作为订阅链路通过的证据，见 [验证更正](verification.md)。

## 宿主检查与 GPT 审查

宿主在 Claude 返回后执行 `scripts/ai_dispatch_config.json` 中精确映射的 argv，不 shell 执行 Spec 字符串。必要检查失败时，把全部最少诊断成批交回原 Claude session；通过后提交并生成完整 packet。

验证器返回 exit 2 表示环境受限，调度器保存为 PAUSED_ENVIRONMENT，交 GPT 处理环境。恢复时只重新执行宿主检查，保留已完成实现，不消耗新的 Claude 调用或实现轮次。

后端检查优先复用宿主已有 venv；可通过 `EVOLVE_VERIFY_PYTHON` 指向已有解释器。工作副本不复制 `.venv`、真实数据库或本地配置。Android 使用已有 JDK 17/21、SDK 36 与 Gradle 缓存，不自动安装依赖。环境缺口由 GPT 处理，不能把跳过当通过。

```sh
python3 scripts/ai_dispatch.py status --run <RUN_DIR>
```

`AWAITING_REVIEW` 时 GPT 读取 packet 中的 Spec、report、manifest、摘要和完整 Diff，核对原始检查日志并按风险独立验证。然后按 [审查提示](prompts/review.md) 写真实 review JSON：

```sh
python3 scripts/ai_dispatch.py review --run <RUN_DIR> --review <REVIEW_JSON>
```

REVISE 自动交回原 session，重跑必要检查，产生新 head 和新 packet 后再审。PASS 后状态为 READY_TO_PUBLISH，表示本地实现通过技术审查。用户验收、远端 CI 和生产行为须有各自证据。

| 状态 | 当前 GPT 的下一步 |
| --- | --- |
| AWAITING_REVIEW | 审查完整稳定批次，记录真实结论 |
| READY_TO_PUBLISH | 交付已审分支及验证结果；按当前授权决定是否发布 PR |
| PAUSED_LIMIT | 保留现场，核对实际重置时间，额度恢复后显式 resume |
| PAUSED_INTERRUPTED | 查看部分日志与修改，解决中断原因后 resume |
| PAUSED_ENVIRONMENT | GPT 解决依赖/运行环境后 resume，只重跑宿主检查 |
| BLOCKED | 处理真实工程缺口；仅缺少必要决定、权限或容量时集中说明 |
| AWAITING_CI / AWAITING_MAIN_CI | 若已授权发布/合并，继续核验当前提交的 CI |
| COMPLETE | 已授权的合并及合并后检查完成；仍不代表用户产品验收 |

## 限额与中断恢复

显式 Claude 限额信号导致 PAUSED_LIMIT，不连发重试、不新开 session 绕限额、不切换付费 API。超时/可捕获中断会保存部分输出、head、session ID、反馈及未提交文件。原始日志仅定位故障时读取，不反复灌入 GPT。

```sh
python3 scripts/ai_dispatch.py status --run <RUN_DIR>
python3 scripts/ai_dispatch.py resume --run <RUN_DIR>
```

resume 按记录的 UUID 续接，不用全局 `--continue`。恢复前重核隔离后的订阅认证、基线、Spec 与修改范围。缺少 `personal-subscription-v1` 路由记录的历史 run 不能再调用模型；保留已有代码与日志，经审查后从保留的成果建立新任务和订阅会话，不重新标记历史调用。宿主检查仍可独立恢复。若已消耗有限轮数，先审查原因，再显式增加合理轮数，例如 `--additional-rounds 1`；总上限 10。增加轮数不是恢复额度。

PAUSED_ENVIRONMENT 的恢复先检查保留的实现和证据，直接重跑宿主检查；仅后续确实发现代码问题、需要 Claude 修复时，才检查 OAuth 和剩余实现轮数。

不可捕获的终止、机器关机或锁残留需要 GPT 检查实际进程、state 和工作区，不能直接双重启动。当前活跃会话结束后不自动唤醒；以后从记录继续即可。

## PR、CI 与交付

仓库包含三个 CI job 模板：workflow-contract、backend-smoke、android-debug。推送后才会运行；未设置服务器分支保护，不能声称它已有强制门禁。CI 不调用真实模型。

当前 `completion_policy.merge_authorized=false`。只有本次任务获得真实发布或合并授权后，GPT 才执行相应操作；不得复制 Closure 的授权记录。获得持续合并授权时，先如实更新策略与依据，再启动新 run，因为旧 run 配置已冻结。

```sh
python3 scripts/ai_dispatch.py publish --run <RUN_DIR>
python3 scripts/ai_dispatch.py finalize --run <RUN_DIR>
```

publish 生成绑定受审 head/base 的 draft PR，成功后附加 PR 到当前聊天。finalize 要求真实授权、当前 PASS、精确 PR head/base 与必要 CI，通过后再合并并验证实际合并版本。它不部署后端、不发布正式 APK。

普通修复或远端诊断可用 `repair --run <RUN_DIR> --feedback <JSON>`，反馈必须含当前完整 `head_sha` 和具体 `message`。任何提交、基线或证据变化都要重新审查，不能复用旧 PASS。

## 证据与限制

所有运行记录保存在被忽略的 `.ai-workflow/`，不提交私人日志。包绑定完整 Diff、Spec、报告和 head/base 哈希；原始宿主日志也有校验。Diff 超预算明确停止，不能截断后宣称全面审查。

认证、工程审查和用户验收不同：本地 JSON 是证据记录，不认证模型身份；自动检查不替代真机、真实服务和用户验收。交付说明实际检查、未覆盖范围和可复现启动方式即可。

认证隔离依据：[Claude CLI 参数](https://code.claude.com/docs/en/cli-reference)、[认证优先级](https://code.claude.com/docs/en/authentication)、[设置优先级](https://code.claude.com/docs/en/settings)。`doctor` 只做认证预检，不发送模型请求，也不证明订阅 Usage 已实际增加。
