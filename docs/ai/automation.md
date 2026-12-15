# 自动调度与恢复

> 2026-12-04 用户要求暂停本页的 Claude 调度流程，由 Codex 直接实现、审查和运行项目检查，直至用户明确恢复。已有运行和会话记录保留。


## 当前测试范围（2026-12-07）

用户最新标准优先：[测试与实机验收](../verification/testing-policy.md)。小版本默认 minimal，仅执行相关检查；明确的大版本才用 major 全量代码检查。两种模式均不跑模拟器，功能效果交用户实机验收。新模板和调度器采用此默认；下文旧命令及已冻结历史工单说明当时流程。继续旧任务时先按新标准更新清单并绑定新证据，不为旧门禁补跑全量／模拟器。可信检查入口仅保留 minimal、major、元数据和差异检查；旧的全套别名不再由调度器自动执行。

正常任务只读一次摘要，失败才展开必要片段，不默认下载整批日志和截图。合并后交付不重复全量，优先复用相同源码树的有效结果。

用户直接向 Codex 提开发需求。当前 GPT 完成设计和任务边界，CLI 自动交接 Claude 实现及批量修订，再由 GPT 独立审查与验证。保留 Claude 会话历史和项目工作记录，复用双方订阅账户，不启动额外 GPT 会话或 API。

## 开始任务

1. 读取 `AGENTS.md`、`CLAUDE.md` 和相关代码，确认需求与 Git 基线。首次保存本工作流后，须让相关工作流文件进入正确的已提交基线；start 会检查这些前提，避免从缺少脚本的旧 HEAD 启动。不要自动把用户无关改动一起提交。
2. Codex 负责人从模板创建 `docs/ai/tasks/TASK-NNNN.json`，写目标、实现要求、非目标、允许路径、AC、可信检查、风险和回滚；把项目必需约束提炼进去。`worker_context` 只列所需文件和 `start_line/end_line`，新建任务可为 `[]`。`review_mode=focused` 适用于边界清楚且检查充分的小任务；数据写入、模型工具、认证、跨层或不确定改动使用 `full`。具备真实执行授权时设 READY；仅讨论时保持 DRAFT。已有 Spec 变更须提升版本。
3. 查看额度及记录的快照，确保留下 GPT 复核余量。主动执行 doctor 与 start，不把命令交给用户代办：

```sh
python3 scripts/ai_dispatch.py doctor
python3 scripts/ai_workflow.py validate --task docs/ai/tasks/TASK-NNNN.json
python3 scripts/ai_dispatch.py start --task docs/ai/tasks/TASK-NNNN.json --base HEAD
```

`--base` 使用实际确认的已提交基线。面向远端 PR 时先 fetch 并使用最新 `origin/main`；不能无声排除需求依赖的未提交内容。

start 在 `.ai-workflow/runs/<task>-<unique>/` 保存冻结 Spec、可信配置和交接记录，创建独立 `codex/` 分支。新任务通过 `worktree_root` 把实际 Git 工作树放在 `~/.claude-worktrees/Evolve/<task>-<unique>/`，避免 iCloud 桌面配额；原项目不移动。路径由冻结配置绑定，不能改 state 指向其他目录。旧 run 继续按自己的冻结配置解析位置，不迁移历史工作树。

默认 `claude_surface=cli`、`workspace_trace=true`：命名会话保留原始 UUID 和持久历史；`stream-json --verbose` 将过程持续写盘，最多 3 轮，每轮 30 turns、900 秒。GPT 用执行工具启动并等待进程完成，不重复读取长输出。命令默认返回精简交接；需要完整状态时加 `--full`。显式 `--surface desktop` 保留下一节的原生实时模式，返回 AWAITING_DESKTOP；CLI 工具白名单及运行限制不控制桌面执行。

CLI 退出码：0 为操作成功，1 为阻塞/失败，2 为可恢复暂停；退出 2 后读取 state 的具体原因并保留检查点。

## 负责人派工单与最小上下文

Codex 管理整个项目、Git、CLI、工作树和验收；Claude 只实现当前工单。脚本在该工作树的 `AI_WORK/<run-id>/HANDOFF.md` 写明准确目录、分支、起始 head、目标、允许修改、必要代码片段、约束、验收与返回协议，并在私有轮次目录归档、绑定哈希。默认总预算 24 KB，超限先缩小上下文或拆单，不无声截断。新 start 必须明确 `worker_context`；历史冻结 run 保持原模式。

CLI 只收到读取该工单的短启动指令，不再内嵌整份 Spec、完整源文件或项目历史，也不要求再读 CLAUDE.md、README 和全局说明。Claude 需要继续读取时限定于列出的文件或允许修改的路径，并采用必要行范围；其他上下文不足时返回 BLOCKED，给出路径、行范围和原因，由 Codex 补单。此读取范围是工单约定；文件工具本身仍由 restricted 限制到工作目录，不声称实现逐文件 OS ACL。

每个新工单新会话，同一工单的集中修订才续接原 UUID。完成回复包含 `status`（首项）、短摘要、每个 AC 一条证据和剩余风险，避免长篇工作复述。宿主独立执行检查、范围核验与证据生成：

1. `WORKER_RESULT.md` 首行为 `STATUS: COMPLETED|BLOCKED`，只表示 Claude 的实现交接。
2. `RESULT.md` 首行为宿主状态，随后负责人下一步及检查汇总；`manager-brief.json` 是相同的精简机器入口。长摘要裁为预览，全文仍在原始记录中。
3. Codex 先看该回执。正常任务按工单风险读取必要 AC 证据和相关差异，不读完整过程；失败、缺上下文、风险或异常时再展开对应片段。宿主通过不会自动生成 GPT PASS。完整证据仍绑定当前 head/Spec，可随时展开。

## 项目记录与 Claude 历史

项目根目录 `AI_WORK/README.md` 是入口，链接每个独立工作树的 `AI_WORK/<run-id>/README.md`。任务运行时自动更新：

- `HANDOFF.md`：执行者唯一初始交接；`task.json`：完整冻结任务，供负责人核查；`progress.json`：宿主当前状态、轮次、会话和证据位置。
- `WORKER_RESULT.md`：Claude 交接；`RESULT.md` / `manager-brief.json`：负责人先读的宿主回执。
- `activity.log` / `events.jsonl`：实时文件工具名称、相对路径、宿主检查与状态；不复制代码参数、工具返回内容或模型思考。
- `SESSION.md`：会话名称、原始 UUID、账户配置目录和打开历史的命令。
- README 链接各轮完整 prompt、原始 JSONL 流、stderr、实现方交接、宿主检查报告、完整 Diff 包及 GPT 审查。原始流沿用 `claude.json` 文件名，内容为逐行 JSON。

完整原始记录在 `.ai-workflow/`；可读目录是宿主生成的便捷镜像，不作为 PASS 权威来源。两者被 Git 忽略，文件按私有权限写入；不把日志或真实数据提交到仓库。`RUNNING`、`CHECKING`、`AWAITING_REVIEW`、`READY_TO_PUBLISH` 分别表示执行中、宿主检查中、等待 GPT 审查、技术审查通过；Claude 说完成不等于验证通过。

保留 CLI 默认会话持久化，禁止 `--no-session-persistence`。修订继续使用原 UUID。技术审查结束后，GPT 在 TTY 运行：

```sh
python3 scripts/ai_dispatch.py open-history --run <RUN_DIR>
```

该命令预检同一订阅配置，使用官方 `claude --desktop --resume <session-id>` 打开已结束的同一会话，不发送实现提示词。打开失败保留已有结果和审查状态；成功只记录请求打开，首次联调仍须实际观察桌面历史。官方也支持在 Desktop 输入 `/resume`。不要在 CLI 运行时打开或在桌面与 CLI 同时继续编辑；后续 CLI 修订前先停止桌面继续执行。GPT 不在运行期间巡检桌面，只在完成或问题需要处理时查看。

**实际验证边界：** 流式落盘、相同 UUID 修订、打开历史的参数和失败保留均有离线回归；个人 CLI 当前未登录，新的真实订阅调用和桌面导入仍待一次官方 CLI 授权后的联调。桌面已登录 Pro 不等于 CLI 已登录。依据：[CLI 会话与输出参数](https://code.claude.com/docs/en/cli-reference)、[CLI 历史转到 Desktop](https://code.claude.com/docs/en/desktop)。

## 可选桌面实时工作流

1. GPT 读取 start 返回的工作目录、分支、`desktop_session_title` 和 `desktop_prompt_path`，运行以下命令。它通过官方 `claude://code/new` 接口打开原生 Code 页，并预填完整冻结提示词与工作目录；不依赖另一份 CLI 登录，也不自动发送。原始提示词哈希必须一致，超过 12,000 字符时停止并由 GPT 经原生 UI 完整粘贴，不截断：

```sh
python3 scripts/ai_dispatch.py open-desktop --run <RUN_DIR>
```

2. GPT 用原生 UI 工具确认目标目录的工作区提示、实际 Code 工作目录与分支、完整预填内容，以及预期的订阅账户；设置明确的任务标题，再发送。用户在 Claude 中实时看到读取、编辑与回复。启动器只记录“请求打开”；必须实际检查 UI，不能将 exit 0 当成已就绪。桌面执行使用应用自身的登录，doctor/start 不检查或更改 CLI 认证，不能因 CLI 未登录而要求已登录桌面的用户再授权。应用若先创建临时会话，可用原生目录选择工具绑定此次明确授权的精确工作树；这属于目录交接，不能扩大文件实现权限。切换工作区后重新观察实际权限模式；宿主同时核对 Git 分支，不能只相信 UI 初始显示的 main。
3. 实现只使用文件工具。交接启动后，由用户观察 Claude；GPT 不定时打开窗口、不轮询截图或整棵界面树，不反复读取长会话。用户通知已完成、卡住、报错、限额或有待处理权限时，GPT 再查看相关界面；也可利用已有的明确完成信号接手，不增加常驻界面监控。长时间无输出本身不证明失败。桌面端没有 CLI `--tools` 白名单的等效开关，需要 GPT 处理权限时，只处理实际请求，不批准命令、部署、真实模型测试、额外代理或超出范围的读取。修订和修复继续使用同一个可见会话，不对仍运行的会话执行 `--desktop --resume`，也不再打开第二个会话。
4. Claude 停止工作后，GPT 核实文件和会话输出，并在工作树以外写宿主 assessment。assessment 是待宿主检查完成的评估输入，不冒充 Claude 结构化输出；其中包含当前完整 `head_sha`、`round`、`summary`、`acceptance`、`risks`，以及 `desktop_observation` 的精确标题、工作目录、带时区的 `observed_at`、`implementation_finished=true` 和 `subscription_account_confirmed=true`。没有看到的内容不能填写为已确认。
5. GPT 执行以下命令。宿主重新核对工作树、范围和 assessment 所属轮次，运行所有可信检查，只有实际通过后才提交并生成 packet。检查失败会产生下一轮桌面反馈；GPT 将其送回原可见会话。原始宿主 assessment 单独留档，不伪装为模型日志。

```sh
python3 scripts/ai_dispatch.py collect-desktop --run <RUN_DIR> --assessment <HOST_ASSESSMENT_JSON>
```

之后按下节执行 GPT 独立审查。REVISE 返回 AWAITING_DESKTOP，反馈写入新一轮 desktop-prompt.md，仍使用同一会话与工作树。`open-desktop` 会拒绝重复打开。

用户报告桌面出现限额或中断时，GPT 再查看界面并记录具体原因，不进行隐藏重试：

```sh
python3 scripts/ai_dispatch.py pause-desktop --run <RUN_DIR> --kind limit --reason '<实际界面限额说明>'
python3 scripts/ai_dispatch.py resume --run <RUN_DIR>
```

resume 恢复当前桌面交接轮次，不调用 CLI 模型、不生成虚假的 Claude session UUID、不切换计费方式。环境暂停仍只重跑宿主检查。聊天结束后没有额外进程自动操纵桌面；下一次由 GPT 按记录接续。

官方依据：[桌面任务链接](https://support.claude.com/en/articles/14729294-open-claude-desktop-with-a-link)、[桌面 Code、工作树与会话](https://code.claude.com/docs/en/desktop)。工作区确认和发送由 GPT 在真实原生 UI 完成；原生桌面执行满足工作中实时可见。

## 默认 CLI 模式与订阅认证

Claude safe-mode 禁用自动加载的扩展和 Hooks，但**不会隔离认证和 settings.env**。本项目固定 `claude_config_dir=~/.claude-personal`，与用户终端的 `claude-personal` 一致；学校账户和默认目录不作为回退。其他机器应明确选择自己的个人账户目录，不复制凭据。选定目录写入 run，续接保持同一账户；不能假设历史上登录过就始终有效。

调度器同时使用 `--setting-sources ''` 排除 user/project/local 设置，清除继承的 API 凭据、供应商选择与代理变量，并固定官方 API 地址。预检、新调用和续接使用同一套参数；不修改用户原来的学校代理配置。发现 managed 文件、选定目录的远端策略缓存或 macOS 管理偏好时先停止核查，不绕过组织策略。

隔离后必须实际报告 firstParty 订阅认证（当前 CLI 的 `authMethod=claude.ai`）和个人 Pro/Max 订阅；缓存账户资料不足以通过。先检查选定的账户目录，已登录则直接复用；仅在确实缺少有效登录时，宿主运行以下命令，由用户在浏览器完成订阅授权；此命令不发送模型请求：

```sh
python3 scripts/ai_dispatch.py login
```

新工单只要求读取 HANDOFF.md；项目约束由 Codex 提炼到工单。启用 restricted，并只提供 Read/Glob/Grep/Edit/Write，把内置文件工具限于工作目录；不开放 Bash、MCP、GitHub，也不使用权限绕过。仍须避免将凭据或真实数据放入上下文。宿主负责写 `AI_WORK/`，Claude 只改任务允许的实现文件。

Codex 的受限 shell 可能阻止 Git 元数据写入、Claude 本机会话保存或 Gradle 缓存/原生库访问。遇到这类真实错误时，GPT 使用执行工具现有的审批机制取得必要访问；不要反复调用模型或改用权限绕过参数。初始真实 CLI 验证证明了文件实现能力，但后来发现全局学校代理，不能作为订阅链路通过的证据，见 [验证更正](verification.md)。

## 宿主检查与 GPT 审查

宿主在 Claude 返回后执行 `scripts/ai_dispatch_config.json` 中精确映射的 argv，不 shell 执行 Spec 字符串。必要检查失败时，把全部最少诊断成批交回原 Claude session；通过后提交并生成完整 packet。

验证器返回 exit 2 表示环境受限，调度器保存为 PAUSED_ENVIRONMENT，交 GPT 处理环境。恢复时只重新执行宿主检查，保留已完成实现，不消耗新的 Claude 调用或实现轮次。

后端检查优先复用宿主已有 venv；可通过 `EVOLVE_VERIFY_PYTHON` 指向已有解释器。工作副本不复制 `.venv`、真实数据库或本地配置。Android 使用已有 JDK 17/21、SDK 36 与 Gradle 缓存，不自动安装依赖。环境缺口由 GPT 处理，不能把跳过当通过。

```sh
python3 scripts/ai_dispatch.py status --run <RUN_DIR>
```

`AWAITING_REVIEW` 时 Codex 先读 RESULT/manager-brief，再核对 packet 的身份与证据绑定，按工单风险读取必要 AC 证据和相关差异。`focused` 不回读完整过程，`full` 展开完整 Diff 和必要调用链；失败或异常才读相关原始日志，不能把没看的材料说成已审查。然后按 [审查提示](prompts/review.md) 写真实 review JSON：

```sh
python3 scripts/ai_dispatch.py review --run <RUN_DIR> --review <REVIEW_JSON>
```

REVISE 自动交回原 session，重跑必要检查，产生新 head 和新 packet 后再审。PASS 后状态为 READY_TO_PUBLISH，表示本地实现通过技术审查。用户验收、远端 CI 和生产行为须有各自证据。

| 状态 | 当前 GPT 的下一步 |
| --- | --- |
| RUNNING / CHECKING | 等待执行完成；仅异常时读取相关片段，不巡检桌面或反复读取完整流 |
| AWAITING_DESKTOP | 完成交接后由用户观察；收到完成信号或问题通知再看界面，核对完成后 collect-desktop |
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

CLI 的 `error_max_turns` 是每轮工具调用预算耗尽，不代表订阅限额：宿主保存为 `PAUSED_INTERRUPTED`，由负责人检查后显式续接原会话。旧版误记为 `BLOCKED` 的 run，仅在当前轮原始结果含同一 session ID 的明确 `error_max_turns` 且没有额度拒绝信号时允许恢复；不放宽其他阻塞，也不自动增加轮数。

```sh
python3 scripts/ai_dispatch.py status --run <RUN_DIR>
python3 scripts/ai_dispatch.py resume --run <RUN_DIR>
```

CLI 模式的 resume 按记录 UUID 续接，不用全局 `--continue`；桌面模式继续同一个可见会话。恢复前重核相应认证、基线、Spec 与修改范围。缺少 `personal-subscription-v1` 路由记录的历史 CLI run 不能再调用模型；保留已有代码与日志，经审查后从保留成果建立新任务和订阅会话，不重新标记历史调用。宿主检查仍可独立恢复。若已消耗有限轮数，先审查原因，再显式增加合理轮数，例如 `--additional-rounds 1`；总上限 10。增加轮数不是恢复额度。

PAUSED_ENVIRONMENT 的恢复先检查保留的实现和证据，直接重跑宿主检查；仅后续确实发现代码问题、需要 Claude 修复时，才检查 OAuth 和剩余实现轮数。

不可捕获的终止、机器关机或锁残留需要 GPT 检查实际进程、state 和工作区，不能直接双重启动。当前活跃会话结束后不自动唤醒；以后从记录继续即可。

## PR、CI 与交付

CI 以 verification-plan 选择相关的 workflow-tools、backend 和 android，verification 汇总选中结果。普通触发只用 minimal，大版本须手动 major。推送后才会运行；未设置服务器分支保护，不能声称它已有强制门禁。CI 不调用真实模型。

2026-12-15 起，用户授权 Codex 在完成受托的 Evolve 修改后默认发布、合并并部署。当前由 Codex 直接执行，依据 `AGENTS.md` 的默认交付约定及配置中的 `codex_delivery`。用户指定只改本地、只开 PR 或暂停发布时按当次指示执行。

提交前核对测试范围、改动文件和回退条件。客户端发布需增版、签名并核对证书。发起 PR 后等待项目和安全检查，核对合并预览及实际文件树。合并至 `main` 并通过主线检查后，备份上一版，仅部署变更的组件。核实服务和接口后再发布 APK、切换更新元数据并校验完整下载。仅文档变动合并后无需重启服务或发布空版本。

下方命令属于暂停的 Claude 派工流程。`completion_policy.merge_authorized=false` 继续限制该调度器及其旧 run。默认交付也不替其他项目、第三方 PR 或 Dependabot 更新授权。

```sh
python3 scripts/ai_dispatch.py publish --run <RUN_DIR>
python3 scripts/ai_dispatch.py finalize --run <RUN_DIR>
```

publish 生成绑定受审 head/base 的 draft PR，成功后附加 PR 到当前聊天。finalize 要求真实授权、当前 PASS、精确 PR head/base 与必要 CI，通过后再合并并验证实际合并版本。它不部署后端、不发布正式 APK。

普通修复或远端诊断可用 `repair --run <RUN_DIR> --feedback <JSON>`，反馈必须含当前完整 `head_sha` 和具体 `message`。任何提交、基线或证据变化都要重新审查，不能复用旧 PASS。

## 证据与限制

权威运行记录保存在被忽略的 `.ai-workflow/`，可读入口在同样被忽略的 `AI_WORK/`。包绑定完整 Diff、Spec、报告和 head/base 哈希；原始宿主日志也有校验。Diff 超预算明确停止，不能截断后宣称全面审查。

认证、工程审查和用户验收不同：本地 JSON 是证据记录，不认证模型身份；自动检查不替代真机、真实服务和用户验收。交付说明实际检查、未覆盖范围和可复现启动方式即可。

认证隔离依据：[Claude CLI 参数](https://code.claude.com/docs/en/cli-reference)、[认证优先级](https://code.claude.com/docs/en/authentication)、[设置优先级](https://code.claude.com/docs/en/settings)。`doctor` 只做认证预检，不发送模型请求，也不证明订阅 Usage 已实际增加。
