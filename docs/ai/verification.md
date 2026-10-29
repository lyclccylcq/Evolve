# 初始验证记录 · 2026-10-29

这是工作流建立时的实际检查结果，不代表 Evolve 业务功能已全部验收。

## Codex 负责人派工模式 · 2026-10-30

用户明确采用“负责人掌握项目、脚本创建工作树、交接文件派工、执行者只读局部、状态在回报首行”的模式，由 Codex 担任负责人、Claude 执行。新任务要求 worker_context 明确文件与行范围；脚本生成默认最多 24 KB 的 HANDOFF.md，Claude 初始提示只引用此工单，不默认读取全局项目说明或完整 Spec。交接及起始目录、分支、head 绑定并归档。

Claude 返回与宿主回执分别保存，RESULT.md 和 manager-brief.json 为负责人入口；正常结果按风险读必要验收证据，异常再展开诊断。每单新会话，同工单修订续接原 UUID；已有会话历史和项目记录保留，宿主通过不自动变成 GPT PASS。

72 项离线回归通过。新增覆盖指定行片段、上下文预算、敏感或无界读取拒绝、目录外链接、交接篡改、状态首项与长摘要限制、局部工单的完整实现/修订闭环、BLOCKED 不再调用或假称检查，以及新任务缺交接在认证前停止。测试只使用本地子进程、Git 和假 Claude，不发送真实模型请求。真实个人 CLI 执行及该 CLI 会话转到桌面仍未联调，AI 教练修复保持暂停。

## 持久会话与项目记录调整 · 2026-10-29

用户现选择保留 Claude 会话历史和项目工作记录，其余向 CLI 自动串联方案靠拢。默认已调整为个人订阅 CLI、持久命名会话、固定 UUID 续接、实时原始流和 `AI_WORK/` 可读记录；原生桌面交接保留为显式选项。当前 GPT 只直接修改调度基础设施，没有继续 AI 教练实现。

63 项离线回归通过；任务契约验证与 `git diff --check` 通过。新增验证使用真实临时子进程和 Git 工作树、假 Claude 输出，不调用模型，覆盖退出前可见记录、同时排空 stdout/stderr、超时保留部分日志、工具摘要不复制代码参数或返回内容、日志路径链接拒绝、外部 CLI 工作树及记录策略绑定、精简状态、相同会话修订、精确 ID 打开历史和打开失败保留成果。

个人 CLI 的最新真实只读预检仍为未登录。尚未发送本版真实个人订阅请求，未验证同一 CLI 会话导入桌面，也未测得 GPT token 节省比例；不能用离线回归代替这些结论。TASK-0003 已准备为仅新增联调文档的 READY 任务，待官方 CLI 订阅授权后运行；不回退学校 API。此前真实原生桌面会话及工作树保持保留。

## 早期认证记录

**认证结论更正（2026-10-29）：** 初始预检只清除了父进程环境，遗漏了 `~/.claude/settings.json` 的 `ANTHROPIC_BASE_URL` 和 `ANTHROPIC_AUTH_TOKEN`。该设置指向学校代理；此前“真实订阅链路 PASS”的结论撤回。Claude 实际编辑和宿主检查的记录仍有效，但不能据此声称消耗了个人订阅额度。历史实际计费须以服务端记录为准，CLI 美元数字只是估算。

最初隔离默认目录后返回 `loggedIn=false`，但这不代表本机个人 CLI 未登录。随后从终端配置确认 `claude-personal` 使用独立的 `~/.claude-personal`；该目录在隔离 user/project/local 设置后，真实只读预检返回 `loggedIn=true`、`authMethod=claude.ai`、`apiProvider=firstParty`、`subscriptionType=pro`。已取消重复登录，项目启动器固定复用这套现有登录，未改变学校设置。此结果是认证预检通过；修复期间未发送新的模型请求，尚未验证订阅 Usage 的实际变化。

修正后的工作流离线测试共 46 项通过，任务契约验证与 `git diff --check` 通过。覆盖了学校 settings.env 在 OAuth 状态背后注入代理、显式选择个人目录、新调用与续接保持同一账户、历史路由缺少证明时阻止模型调用等回归。学校全局 `settings.json` 的 SHA-256 与修改前相同。

## 桌面实时工作流验证 · 2026-10-29

用户选择“工作时就在 Claude 桌面端实时可见”后，默认执行改为原生 Code 会话。官方任务链接 `claude://code/new` 预填工作目录与冻结提示词，原生 UI 完成目录确认和发送，使用应用已登录的 Pro 账户，不依赖 CLI 登录。本轮后续 CLI 只读预检返回未登录，但桌面 Pro 会话正常工作，没有再次要求用户网页授权。

TASK-0002 在 `~/.claude-worktrees/Evolve/` 的独立 Git 工作树中实际完成：GPT 原生 UI 观察到读取三份授权文件、新建一份 20 行验证记录及已结束回复；宿主核对实际 codex 分支、精确标记、工作目录和仅一份新增文档的完整 Diff。原生 change_directory 仅用于绑定明确授权的工作树；文件实现使用 Read/Write，没有观察到 Bash 或子代理。原生工作区切换会影响实际权限模式，因此以后每次绑定目录后都要重新观察模式，不能依赖启动前的选择。

桌面账户用量先显示 0%，随后显示 2%，重置时间为 2026-10-30 02:00（Australia/Sydney）。这是共享账户界面观察值，不能把全部增量归因于本任务。此前 iCloud 桌面的文件选择器出现配额错误，新增工作树放在本机 Claude 工作树目录，原项目未移动。原生窗口未激活时操作也可能失败；使用官方任务链接激活应用，再观察真实 UI，不能凭启动命令退出码判定已开始。

该实测只验证桌面交接、文件实现、宿主检查及审查闭环；暂停中的 AI 教练修复没有继续。新增桌面模式回归使离线测试增至 54 项，覆盖原生交接、结果/范围核验、失败反馈、限额续接、外部工作树路径绑定，以及官方任务链接无需 CLI 登录且不截断冻结提示词。

| 检查 | 结果与范围 |
| --- | --- |
| 真实 Claude CLI 实现 | 文件实现与宿主内容检查 PASS；订阅路由结论撤回。临时 Git 仓库中确实由本机 Claude 生成指定文件，GPT 核对了完整 packet；全局学校代理使其不能证明个人订阅链路。没有修改 Evolve 业务代码。 |
| 工作流离线回归 | 覆盖 Spec/范围、证据篡改和过期、真实临时 Git 配合假 CLI 的实现/修订闭环、认证、限额与中断、环境暂停恢复；运行命令见下。 |
| Python 语法 | PASS。解析 backend/app 下全部 10 个 Python 文件。 |
| 后端隔离冒烟 | BLOCKED。本机已有 venv 的运行依赖导入超过 90 秒；放行本机依赖访问后仍超时。API 行为断言尚未完成，不能记作通过。未读 dotenv、未用真实数据库或模型。 |
| Android debug 构建 | PASS。JDK 21、离线 Gradle 8.13，实际执行 assembleDebug。受限 shell 的原生库访问失败，经执行工具放行本机缓存后可运行。 |
| Android JVM 测试 | PASS。testDebugUnitTest 实际运行 1 项模板测试，0 失败、0 跳过；没有真机或业务回归结论。 |
| Android lint | FAIL。15 errors、269 warnings，首项为 TimerService.java:170 的 MissingPermission。此次未改 Android 源码，保留问题和严格检查标准。 |
| 远端 CI | 配置文件已创建，尚未推送或运行；未设置服务器分支保护。android-debug 包含严格 lint，既有问题解决前该门禁预期失败。 |

复现工作流检查：

```sh
python3 scripts/ai_workflow.py validate
python3 -m unittest discover -s scripts/tests -v
python3 scripts/verify_project.py backend-syntax
python3 scripts/verify_project.py backend-smoke
python3 scripts/verify_project.py android
```

Android lint 报告位于本机构建目录 `app/build/reports/lint-results-debug.html`。后续可以分别建立任务处理既有 lint 问题和本机 Python 环境；不要弱化门禁或把环境问题重复发给 Claude 修复。

真实链路与本机运行记录保存在被忽略的 `.ai-workflow/bootstrap/`；CI 只运行离线测试和隔离冒烟，不消耗双方模型额度。
