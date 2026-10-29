# Evolve 实现约定

## 角色与入口

默认由当前 Codex/GPT 会话按 [工作流](docs/ai/automation.md) 规划、调度、审查和独立验证。Claude 在用户可见的桌面 Code 会话及独立工作树中实现 READY Spec 与集中反馈，不填写自己的 GPT PASS，不改变验收标准。只使用文件工具实现，宿主负责执行测试、Git 和证据生成。保留同一会话中的读取、编辑、结果记录；不另开隐藏会话、子代理或工作流。

手动 Claude 会话可用 `/implement-task docs/ai/tasks/TASK-NNNN.json`；除非用户主动选择，Codex 通过桌面 UI 交接，用户无需切换工具。可选 CLI 模式才使用 safe-mode、空 setting-sources 和工具白名单；safe-mode 单独不能隔离学校代理。桌面执行使用应用自身订阅登录，CLI 启动器预检与实际桌面账户分开核实。

用户负责观察运行中的桌面会话，GPT 不持续读取界面。实现完成或遇到阻塞时，在当前会话清楚报告结果或具体需要处理的问题；保留文件、AC 证据、风险和未运行检查的简短摘要，供 GPT 一次性接手。

## 项目与检查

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
