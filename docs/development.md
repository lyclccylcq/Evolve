# 开发与部署指南

[返回项目首页](../README.md) · [架构与重构说明](architecture.md) · [API 参考](api.md) · [版本记录](../CHANGELOG.md)

本文面向开发者和实例维护者。普通使用者安装正式 APK 后，可通过邀请码加入或原访问口令登录，AI 功能需在 App 内填写个人 API，手动训练不需要。

## 开发环境

| 组件 | 当前配置 |
| --- | --- |
| Android | SDK 36；最低 API 24（Android 7.0） |
| Java | 使用 JDK 17 或 21 运行 Gradle，源码兼容 Java 11 |
| 构建 | Gradle Wrapper 8.13、Android Gradle Plugin 8.11.2 |
| 后端 | Python、FastAPI、SQLite；CI 使用 Python 3.13 |
| AI 接入 | 用户个人 Responses / Chat Completions 兼容 API；教练需要工具调用，照片功能还需要图像输入 |

依赖版本以 [Android 配置](../app/build.gradle.kts)和[后端依赖](../backend/requirements.txt)为准。

## 本地后端

1.33 临时锁定 Pillow [官方修复提交](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08)与源码归档 SHA-256，处理 [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)。此版本为 13.1.0.dev0，需从源码编译。请准备 C/C++ 工具链、Python 开发头文件、libjpeg 和 zlib。Debian / Ubuntu 可安装 `build-essential python3-dev libjpeg-dev zlib1g-dev`，macOS 可用 Xcode 命令行工具和 Homebrew 的 `jpeg-turbo`。小型服务器建议设置 `MAX_CONCURRENCY=1`。正式修复版发布后，复核安全公告和照片回归再切回正式版本。

在仓库根目录执行：

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip --isolated install --index-url https://pypi.org/simple --upgrade 'pip>=26.2.0'
.venv/bin/python -m pip --isolated install --index-url https://pypi.org/simple -r requirements.txt
cp .env.example .env
```

在本机的 `.env` 中填写独立随机账号口令（样例中为空值，不能直接登录）。可以自己运行 `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'` 生成，再启动：

```bash
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

| 配置项 | 作用 |
| --- | --- |
| `EVOLVE_AI_CONFIG_KEYS` | 独立的 Fernet 加密密钥环，逗号分隔、首项加密；用于保存各账号的个人 AI 配置，不是模型服务的 API Key |
| `EVOLVE_TOKEN` | 独立随机主账号口令；空值默认拒绝启动，常见示例值也会拒绝 |
| `EVOLVE_DEV_MODE` | 仅本地显式设置为 `1` 时，允许无账号且无加密托管的匿名开发；默认关闭 |
| `EVOLVE_DB` | 主数据库路径，默认 `backend/evolve.db`（从 `backend` 启动时） |
| `EVOLVE_USERS` | 可选，账号索引文件路径；默认与主数据库位于同一数据目录 |
| `EVOLVE_RELEASES` | 可选，安装包与最新版本元数据目录 |
| `EVOLVE_AI_DAILY_LIMIT` | 每账号每天的模型请求额度，默认 100；设为 0 表示不限 |

主账号使用 `EVOLVE_DB`，其他账号使用数据目录下的 `users/<编号>.db`。账号索引保存口令哈希。正式部署请把数据库、账号索引和邀请码文件放在源码目录之外。未配置主口令且没有其他账号时默认拒绝启动。仅显式启用 `EVOLVE_DEV_MODE=1`、没有加密主密钥托管时允许匿名本地开发；共享实例必须配置身份认证。App 的欢迎页仍需要填写可用口令。

调试手机可使用 USB 反向端口映射访问只监听回环地址的后端；正式服务使用 HTTPS。不要把匿名开发模式暴露到公网。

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

日常小版本：

```bash
python3 scripts/verification_plan.py --base origin/main
python3 scripts/verify_project.py minimal --base origin/main
```

只有用户明确指定的大版本，在最终上线前执行一次：

```bash
python3 scripts/verify_project.py major
```

小版本按改动选择必要语法、隔离后端回归、Android 编译及已有相关 JVM 用例；大版本为全部代码回归、JVM、lint 和构建。均不运行模拟器。后端继续用临时数据、禁用 dotenv／联网及模型替身，缺依赖记录环境受限。

CI 普通 PR／main 用 minimal，workflow_dispatch 可显式选 major。未改模块标未运行，不冒充通过，verification 要求每项选中检查成功。UI、真实 AI 输出、识别及物理震动由用户实机验收，交付本次 3–5 个验收点。见[测试标准](verification/testing-policy.md)、[实机模板](verification/user-acceptance-template.md)。

模拟器工具仅供用户明确要求的手动诊断，不属正常交付门禁；保留[历史说明](verification/system-test-ci.md)。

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
- 1.23 起，既有主账号口令仍由 `fetch_secrets.py` 从 `evolve-token` 注入；加密主密钥独立放在 `/opt/evolve/ai-secrets.env`，root 所有、权限 600，经 systemd 的 `20-ai-secrets.conf` 加载。维护者填写，安装更新只在文件不存在时创建空白样例，保留原 `.env` 和账号认证。
- 空白样例见 [ai-secrets.env.example](../deploy/server/ai-secrets.env.example)。自行生成 URL-safe Base64 编码的 32 字节随机密钥，在 `EVOLVE_AI_CONFIG_KEYS=` 后填写，不加引号；不能使用模型 API Key、账号口令或测试密钥。文件不可提交到 Git、发到聊天或加入公开证据包。
- 填写后的本机私有文件权限须为 600，运行 `python3 deploy/apply-ai-env.py --file /你的私有目录/ai-secrets.env`，使用现有 gcloud 登录同步。工具先校验格式，空白/错误不会上传或重启；经私有临时文件原子替换、重启及健康检查，失败恢复旧文件。轮换必须保留全部旧 Key；已迁移且不再需要的旧 Key 由维护者另行审查移除。
- 主密钥缺失或格式错误时，后端保留账号鉴权并可提供手动记录，个人 AI 配置和模型请求失败关闭；已有认证 Secret 获取失败仍拒绝启动，不执行部分导出结果。启用加密后匿名开发认证回退关闭。用户 API 在 App 内配置，旧 `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` 不再回退；历史 Secret 保留用于旧版本回滚。
- 主密钥填好并同步后，每位用户仍需在兼容的 1.23 客户端配置自己的 API。首次正式升级应先准备新依赖、保留旧代码和运行环境，再重启后端并验证健康、鉴权与下载；原安装脚本不提供完整回滚。

部署实现以 [deploy/](../deploy/) 为准。后端更新、APK 发布与数据恢复分别执行和校验。

1.24 起，新用户的五次连续失败仅锁定本机准入十分钟，不按共享 IP 或邀请码连带锁住其他人。状态保存在数据目录的独立 `admission.db`，部署工具不可因更新而删除该文件。旧客户端需升级后再用邀请码，原口令登录与训练兼容。细节见[公开前安全修复](verification/public-security.md)。

### 统一下载页

将该实例的 HTTPS 根地址加上 `/download` 作为长期公开链接。根地址也直接显示该页。发布新版时沿用现有的 `latest.json` 和 `/api/app/download`，页面自动显示最新公开版本、大小及校验值。未上传、文件大小不符或仅可认证下载时，页面隐藏安装按钮，邀请指引仍可使用。

页面中的安装链接与当前站点同源。若以后启用独立域名，让新域名通过 HTTPS 指向同一服务，同时保留旧域名与原有路径，尤其是已安装客户端的 API 和已发出的邀请链接。更换网页域名不会修改已签发 APK 的内置服务器地址。

公开分享用「复制下载链接」，只复制当前站点的 `/download`。私发邀请时用下方原有格式。浏览器不向第三方服务发送链接或邀请码。

### 邀请与账号恢复

只发一个群链接时，直接运行 `./deploy/user.sh invite 7 10`，将生成的码放在 `/invite#` 后，7 天内可成功注册 10 次。打开链接可复制邀请码和下载 Android 包。

如果之前已发单人码，需要沿用同一批名额，维护者可在受控的服务器管理进程调用 `users.share_invites(codes)`。只传同一期限的单人码，避免在命令参数或日志里放入真实邀请码。返回的群码沿用原到期时间，已使用的名额计入总额。单人码加入会同时占用个人和群名额，直接用群码只占用群名额。撤销群码也会阻止关联的单人码加入，已注册的账号不受影响。存在有效关联时，回退服务必须保留共享名额校验。

要给每位朋友单独的链接，用 `./deploy/user.sh invite 7 1` 生成一个 7 天内可用一次的码。把实例的 HTTPS 根地址、`/invite#` 和刚得到的完整邀请码直接拼接后私发。每人重新生成一次。下载都走同一条 `/api/app/download`，链接预览、复制和下载不会消费邀请。

持有链接的人可使用该名额。不要把带码的链接放进公开记录、查询参数或第三方短链。聊天软件若丢失片段，可直接私发邀请码。页面只检查格式，到期或用完由原加入接口判定。修改 `backend/app/invite.html` 时同步更新入口的脚本和样式摘要，路由测试会核对。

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

每个账号自行配置 AI 服务。实例的每日限额按实际模型请求计数，一次工具对话可能包含多轮请求；达到上限返回 429。图片估算也计入额度，修改候选克数不再请求模型。额度计数不会随普通数据删除而清零。

### 发布 Android 版本

正式包需要 HTTPS 默认地址与本地签名配置。仓库保留 [release.sh](../deploy/release.sh) 作为版本递增、构建、复制安装包与上传的发布入口：

```bash
./deploy/release.sh <新版本号> "本次更新说明"
```

该脚本会修改 `app/build.gradle.kts`、上传安装包和元数据，并删除服务器中其他 APK。需要保留历史版本时，应先归档旧包和 `latest.json`；它不等同于带代码回退与原子元数据切换的完整发布流程。源码提交、CI、签名、版本、大小及 SHA-256 应分别核对。发布前请核对下载地址和安装包签名，保留回退所需的上一版文件。

### 数据与备份

默认数据目录为 `/opt/evolve/data`。仓库的 [backup.sh](../deploy/server/backup.sh) 使用 SQLite 备份接口，按日保存主账号、其他账号数据库及账号索引，并清理超过保留期的备份；默认保留约 14 天。该脚本不是完整实例备份，未包含模型密钥、邀请码索引、所有缓存和完整发布配置。

建议把备份放在源码目录外，限制读取权限，并定期用隔离环境验证恢复流程。还要向使用者说明[数据如何存储和分享](privacy.md)。

## 数据与图形维护

| 脚本 | 作用 |
| --- | --- |
| `tools/update_exercise_db.py` | 更新 free-exercise-db 动作资料索引 |
| `tools/update_exercises_dataset.py` | 更新 exercises-dataset 文字资料，不下载其受限媒体 |
| `tools/gen_body_paths.py` | 从 MuscleMap 转换人体轮廓数据 |
| `tools/gen_equipment_icons.py` | 生成器材线条图标，可传入预览 HTML 文件名 |

源数据、媒体范围与许可见[动作数据说明](../backend/app/data/README.md)和[人体轮廓声明](../app/src/main/assets/body_paths_LICENSE.txt)。

## 个人 AI API（1.23）

完整配置、迁移与实机检查见[个人 API 验证说明](verification/user-ai-api.md)。

- 用户在「设置 → AI 教练 · 个人 API 设置」或教练页「AI 设置」填写公网 HTTPS 根地址、模型ID、Key、协议；图片能力由用户开启并测试。
- `Responses` 使用原生消息/工具格式；`Chat Completions` 使用常见兼容格式。服务需支持工具调用，图片功能还需支持图片输入；原生 Anthropic/Gemini/Azure 特有鉴权格式不在本版范围。当前兼容层按标准 Bearer Key 认证，不自动探测或切换协议。
- 连接测试使用简短合成内容和无写入工具；开启图片时发送32×32合成图片。测试可能产生该用户的 API 费用，不发送训练记录。保存前测试失败，旧密文配置保持不变；每账号每分钟最多5次测试。
- 个人配置全部以认证密文写入当前账号的 `app_setting.ai_provider_v1`；对外只返回地址、模型、能力和是否已保存Key。发起模型请求时临时解密，不把Key放进提示词、响应、日志或手机持久化。
- 密文绑定逻辑账号（主账号或成员数据库文件名）。整体移动数据目录并保留成员文件名可以恢复；把其他账号的密文复制过来不能直接复用。
- 主密钥与数据库分开保管。轮换时将新Key放密钥环首位，并暂时保留旧Key供解密；账号配置逐一重新保存/迁移后，才可移除旧Key。丢失可解密的主密钥无法通过客户端找回原Key，需要用户重新配置。备份可能包含旧密文，按备份保留策略处理。
- 删除配置仅清除当前账号的活动凭据；训练、饮食与已生成内容保留，服务商处Key不会被撤销，已发出的请求可能仍完成。「全部重置」会同时清除个人AI配置。
- 所有AI功能和后台复核都使用绑定账号配置；缺少或无法解密配置时明确失败并给出设置入口，不使用平台Key。缺少配置不消耗模型/自动复核调用额度；暂时网络错误仍按原任务规则重试。修复配置后可在报告/复核页手动重试已失败的任务。
- 自定义端点仅允许公网HTTPS，拒绝URL内账号/参数/片段、完整操作路径、内网/本机/元数据地址。连接前检查全部DNS结果并固定实际IP，保留原Host与TLS SNI，禁止跳转与环境代理，不跳过证书校验。
- 旧用户需升级兼容客户端并自行配置个人API；不复制共享Key给任何用户。已有训练事实、饮食记录和周计划不变，已有计划开训与手动记录继续可用。仅安装新版APK不会升级旧服务器，旧服务器会显示不支持个人配置。
- 服务器原有日请求上限和自动复核上限保留，它们是应用运行限制，不代表用户服务商余额或实际账单。
