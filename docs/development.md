# 开发与部署指南

[返回项目首页](../README.md) · [API 参考](api.md) · [版本记录](../CHANGELOG.md)

本文面向开发者和实例维护者。普通使用者安装正式 APK 后，可通过邀请码加入或原访问口令登录，无需配置模型密钥。

## 开发环境

| 组件 | 当前配置 |
| --- | --- |
| Android | SDK 36；最低 API 24（Android 7.0） |
| Java | 使用 JDK 17 或 21 运行 Gradle，源码兼容 Java 11 |
| 构建 | Gradle Wrapper 8.13、Android Gradle Plugin 8.11.2 |
| 后端 | Python、FastAPI、SQLite；CI 使用 Python 3.13 |
| AI 接入 | OpenAI Responses API；教练需要工具调用，照片功能还需要图像输入 |

依赖版本以 [Android 配置](../app/build.gradle.kts)和[后端依赖](../backend/requirements.txt)为准。

## 本地后端

在仓库根目录执行：

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

在本机的 `.env` 中填写配置，再启动：

```bash
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

| 配置项 | 作用 |
| --- | --- |
| `OPENAI_API_KEY` | 后端调用 AI 服务的密钥，客户端不需要持有 |
| `OPENAI_MODEL` | 实际使用的模型；需支持 Responses 和工具调用，照片功能需支持图像 |
| `OPENAI_BASE_URL` | 可选，兼容 Responses 协议的服务地址 |
| `EVOLVE_TOKEN` | 主账号访问口令，本地 App 使用同一口令登录 |
| `EVOLVE_DB` | 主数据库路径，默认 `backend/evolve.db`（从 `backend` 启动时） |
| `EVOLVE_USERS` | 可选，账号索引文件路径；默认与主数据库位于同一数据目录 |
| `EVOLVE_RELEASES` | 可选，安装包与最新版本元数据目录 |
| `EVOLVE_AI_DAILY_LIMIT` | 每账号每天的模型请求额度，默认 100；设为 0 表示不限 |

主账号使用 `EVOLVE_DB`；其他账号使用数据目录下的 `users/<编号>.db`，账号索引保存口令哈希。未配置主口令且没有其他账号时，后端采用不校验口令的本地开发模式；共享实例应配置身份认证。App 的欢迎页仍需要填写可用口令。

模型不可用时，已有周计划仍可用于开始训练。制定计划、教练对话、照片识别和报告等 AI 能力取决于服务端配置与额度；开训本身不调用模型。模型请求使用 `store=False`；照片处理与保存边界见 [API 参考](api.md)。

## Android 配置

用 Android Studio 打开仓库根目录，运行 `app`。本地服务器地址可在应用设置中调整，也可在根目录的私有 `server.properties` 中配置：

```properties
# 正式包必须配置 HTTPS 地址
# 下列域名和口令均为占位示例
evolve.serverUrl=https://fitness.example.com
# 调试包可连接本地后端
evolve.debugServerUrl=http://10.0.2.2:8000
evolve.debugToken=<本地 EVOLVE_TOKEN>
```

| 项目 | debug | release |
| --- | --- | --- |
| 默认服务器 | `debugServerUrl` → `serverUrl` → `http://10.0.2.2:8000` | 必须配置 `serverUrl` |
| 访问口令 | 可内置本地 `debugToken` 便于开发 | 不内置，由用户加入或登录后保存 |
| 明文 HTTP | 允许本地调试 | 禁止，使用 HTTPS |
| 签名 | 调试签名 | 本地 `keystore.properties` 指定正式证书 |

模拟器使用 `10.0.2.2` 访问宿主机；真机使用电脑的局域网 IP。正式升级须沿用同一签名证书并递增 `versionCode`。本地配置、签名材料和真实数据库均不提交。

## 项目检查

在仓库根目录执行：

```bash
python3 scripts/verify_project.py backend --python backend/.venv/bin/python
python3 scripts/verify_project.py backend-tests --python backend/.venv/bin/python
python3 scripts/verify_project.py android
python3 scripts/ai_workflow.py validate
git diff --check
```

后端检查隔离 dotenv、数据库与网络，使用临时数据和模型替身。Android 检查选择 JDK 17/21，执行 debug 构建、JVM 测试及 lint，默认复用离线依赖缓存。缓存不足时需先处理开发环境，不能把跳过记为通过。

CI 分别运行工作流约束、后端检查、Android 构建／JVM／lint 与 API 36 核心系统测试。核心设备集合使用隔离模拟器，日志和截图独立上传；更广的 Android 版本矩阵仍待扩展。构建通过不代表真实设备、识别质量或生产部署已验收。各功能证据在 [docs/verification](verification/)。

本地设备测试先执行 `python3 scripts/verify_project.py android-test-apks`，再在隔离模拟器启动后执行 `python3 scripts/verify_project.py android-instrumentation --serial emulator-5554`。设备限制、结果判定和产物见[核心系统测试说明](verification/system-test-ci.md)。

开发约束以 [AGENTS.md](../AGENTS.md) 为准。当前 Codex 直接实现、审查和验证，Claude 调度暂停；保留任务 Spec 与项目记录，不因普通修改恢复旧派工流程。

## 部署到 Google Cloud

仓库提供 Compute Engine 虚拟机、Caddy HTTPS、systemd 服务和 Secret Manager 的部署脚本。以下命令用于维护者自行部署，执行前应选择目标项目与实例：

```bash
gcloud auth login
gcloud config set project <项目ID>
./deploy/create-vm.sh
./deploy/deploy.sh
```

- `create-vm.sh` 用于首次创建资源；`deploy.sh` 用于后端更新。
- 默认虚拟机名为 `evolve`，可用区为 `us-west1-b`，可用 `EVOLVE_VM`、`EVOLVE_ZONE` 覆盖。
- 可用 `EVOLVE_DOMAIN` 指定域名；未配置时使用基于实例 IP 的 `sslip.io` 地址。
- `EVOLVE_TZ` 可指定部署时区；新客户端另携带 `X-Timezone`，后端按账号绑定请求时区。
- AI Key 与主账号口令由 `deploy/server/fetch_secrets.py` 在启动时从 Secret Manager 注入进程环境；模型和额度等配置由实例维护者管理。

部署实现以 [deploy/](../deploy/) 为准。后端更新、APK 发布与数据恢复分别执行和校验。

### 邀请与账号恢复

在仓库根目录操作自己维护的实例：

```bash
./deploy/user.sh invite 7 5     # 邀请码：7 天有效，最多 5 次加入
./deploy/user.sh invites        # 查看邀请码使用情况
./deploy/user.sh list           # 查看账号与当天 AI 请求计数
./deploy/user.sh rotate <编号>  # 为原账号重置口令，旧口令立即失效
```

更多命令：`revoke <邀请码>` 提前作废邀请；`add <编号>` 直接创建账号；`remove <编号>` 移除账号索引，但保留数据库文件。新增账号与换口令无需重启后端。

- **新加入**：邀请码用于创建新账号，口令由 App 保存。
- **重新登录**：原口令回到原账号；相同名字或再次使用邀请码不能恢复原记录。
- **口令遗失**：管理员对原编号执行 `rotate`，用户使用新口令登录；服务器保留原账号数据。
- **本机退出**：清除本机登录、计时和照片草稿，保留服务器记录。口令不随系统备份迁移，退出或换机前应自行保存。

同一实例上的用户共用维护者配置的 AI 服务。额度按实际模型请求计数，一次工具对话可能包含多轮请求；达到上限返回 429。图片估算也计入额度，修改候选克数不再请求模型。额度计数不会随普通数据删除而清零。

### 发布 Android 版本

正式包需要 HTTPS 默认地址与本地签名配置。仓库保留 [release.sh](../deploy/release.sh) 作为版本递增、构建、复制安装包与上传的发布入口：

```bash
./deploy/release.sh <新版本号> "本次更新说明"
```

该脚本会修改 `app/build.gradle.kts`、上传安装包和元数据，并删除服务器中其他 APK。需要保留历史版本时，应先归档旧包和 `latest.json`；它不等同于带代码回退与原子元数据切换的完整发布流程。源码提交、CI、签名、版本、大小及 SHA-256 应分别核对，发布记录维护在 [Evolve-docs](https://github.com/lyclccylcq/Evolve-docs/tree/main/releases)。

### 数据与备份

默认数据目录为 `/opt/evolve/data`。仓库的 [backup.sh](../deploy/server/backup.sh) 使用 SQLite 备份接口，按日保存主账号、其他账号数据库及账号索引，并清理超过保留期的备份；默认保留约 14 天。该脚本不是完整实例备份，未包含模型密钥、邀请码索引、所有缓存和完整发布配置。

备份存在不代表已完成恢复演练。异地备份、完整恢复验证、稳定账号身份和离线同步继续按[需求计划](https://github.com/lyclccylcq/Evolve-docs/tree/main/docs/requirements)推进。

## 数据与图形维护

| 脚本 | 作用 |
| --- | --- |
| `tools/update_exercise_db.py` | 更新 free-exercise-db 动作资料索引 |
| `tools/update_exercises_dataset.py` | 更新 exercises-dataset 文字资料，不下载其受限媒体 |
| `tools/gen_body_paths.py` | 从 MuscleMap 转换人体轮廓数据 |
| `tools/gen_equipment_icons.py` | 生成器材线条图标，可传入预览 HTML 文件名 |

源数据、媒体范围与许可见[动作数据说明](../backend/app/data/README.md)和[人体轮廓声明](../app/src/main/assets/body_paths_LICENSE.txt)。
