# Evolve 实现约定

> 2026-12-04 用户已临时切换为 Codex 直接实现和验证，Claude 派工暂停，直至用户明确恢复。当前执行方式以 AGENTS.md 顶部的临时约定为准。


## 当前测试标准（2026-12-07，用户明确指定）

以[测试与实机验收标准](docs/verification/testing-policy.md)为准，优先于下文旧清单和历史工单：
- 小版本只做改动相关的最小代码检查，默认 python3 scripts/verify_project.py minimal，不自动全量。
- 仅明确的大版本在最终上线前运行 major 全量代码检查。
- 功能效果由用户实机测试。默认开发、CI、合并与大版本门禁不跑模拟器，不要求截图补证；旧设备工具仅供用户明确要求的手动诊断。
- 实现、代码检查与实机验收分别记录。交付相关 3–5 个实机验收点；未反馈保持待验收。
- 失败只补相关检查，不为每次修订重跑未改模块，不因旧任务曾要求而恢复全量／模拟器。

## 角色与入口

默认由当前 Codex/GPT 会话按 [工作流](docs/ai/automation.md) 规划、调度、审查和独立验证。Claude 在个人订阅 CLI 的持久命名会话及独立工作树中实现 READY Spec 与集中反馈，不填写自己的 GPT PASS，不改变验收标准。只使用文件工具实现，宿主负责执行测试、Git 和证据生成。复用同一 session UUID；不另开会话、子代理或工作流。

负责人派工模式：新工单由宿主生成独立 `HANDOFF.md`。只需读取该交接文件及其指定的必要局部范围，不需要理解整个项目，也不默认读取本文件、README、完整 Spec 或扫描仓库。交接包含准确工作目录、分支、起始提交、目标、允许修改、必要代码片段、AC 和返回方式。下述项目约束由 Codex 按任务提炼，不能省略任务必需的安全或数据约束。缺上下文时返回 BLOCKED，列明所需路径、行范围和原因，等待负责人补单。

手动 Claude 会话可用 `/implement-task docs/ai/tasks/TASK-NNNN.json`。默认由宿主自动交接，启用 safe-mode、restricted、空 setting-sources 和文件工具白名单；safe-mode 单独不能隔离学校代理。宿主按个人 CLI 订阅认证预检，不复用学校 API。可选原生桌面模式使用应用自身登录，CLI 和桌面认证分开核实。

用户要求保留 Claude 会话历史和项目工作记录。宿主持久保存原始流、任务与检查，在 `AI_WORK/` 写可读进度和操作摘要，结束后可将同一会话打开到桌面。Claude 不修改这些宿主记录。GPT 不持续读取界面。实现完成或遇到阻塞时，清楚报告文件、AC 证据、风险和未运行检查，供 GPT 一次性接手。

返回 JSON 的首项为 `status: COMPLETED|BLOCKED`，随后短摘要、每个 AC 一条证据及剩余风险；不复述完整过程。新工单新建会话，同工单修订复用。宿主把 Claude 返回存为状态在首行的 `WORKER_RESULT.md`，把检查及负责人下一步另存为 `RESULT.md`。正常交接后等待负责人，不自行管 Git、CLI、其他工作树或项目进度。

## 项目与检查

以下是可用底层命令，范围由新标准选择，不是日常必跑清单。

- Android：Java/XML，`app/src/main/java/com/example/evolve/`、`app/src/main/res/`；Gradle Wrapper 8.13，AGP 8.11.2，SDK 36。使用 JDK 17/21 运行 Gradle，源兼容 Java 11；不要沿用本机默认 JDK 25。
- 后端：`backend/app/`，FastAPI、SQLite、OpenAI Responses；`main.py` 为 HTTP 入口，`services.py` 为业务，`db.py` 为存储，`users.py` 为用户隔离，`ai.py` 为模型编排。
- `python3 scripts/verify_project.py backend-syntax`：Python 源码语法检查。
- `python3 scripts/verify_project.py backend-smoke`：临时数据、禁用 dotenv、禁止联网的 API/数据库冒烟。缺依赖或环境受限应写 BLOCKED；不可假称通过。
- `python3 scripts/verify_project.py backend-tests`：同一隔离进程中运行 backend/tests 的行为回归，模型响应使用 stub，SQLite 必须位于 `Path(os.environ["EVOLVE_DB"]).parent` 下；空套件或跳过不能算通过。
- `python3 scripts/verify_project.py android`：选择 JDK 17/21 与 SDK，离线构建 debug、运行 JVM 测试和 lint。依赖未缓存时由宿主处理环境；不要自行下载或安装。
- `python3 scripts/ai_workflow.py validate` 和 `python3 -m unittest discover -s scripts/tests -v`：工作流契约与回归检查。
- 现有 Android 测试主要是模板示例；功能变更需要相关行为回归。APK 构建通过不等于界面、计时、通知、悬浮窗或升级在真实设备验证通过。

## 范围与数据

- 只改 Spec 的 `allowed_paths`，保持 API、数据库迁移、Android 生命周期和既有风格；避免无关重构。涉及产品选择或范围变化交 GPT 更新 Spec；不要悄悄扩大任务。
- 保留用户未提交工作，不 stash/reset/clean，不覆盖其他任务。一个任务对应一个独立工作区和实现分支。
- 不读取或输出 `.env*`、`local.properties`、`server.properties`、`keystore.properties`、签名文件、云身份、真实数据库、users/invites JSON、用户训练与饮食记录。公开样例仅在任务明确需要时读取。
- 导入后端会初始化/迁移数据库，并可能加载 dotenv。测试必须先指定临时 `EVOLVE_DB`、`EVOLVE_USERS`、`EVOLVE_RELEASES`，禁用本地 dotenv；不使用真实 API Key、生产服务或默认数据库。
- 不执行 `deploy/`、发布 APK、创建云资源或调用真实模型来验证普通业务。必要集成测试由宿主在实际授权和隔离环境下安排。
- 不弱化测试、断言、验收条件或检查配置来换取绿灯。未执行、失败、跳过与环境受限如实记录。

实现结束报告每个 AC 的代码与行为证据、风险和未验证范围，等待宿主检查与 GPT 审查。限额或中断时保存现场，复用明确的 session ID 续接。
