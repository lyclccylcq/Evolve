<p align="center">
  <img src="docs/readme/overview.svg" width="100%" alt="Evolve：训练有计划，饮食有记录，进步有依据">
</p>

# Evolve

**面向个人与小范围共享使用的 Android 健身应用。** 将周训练计划、逐组记录、饮食管理和训练复盘放在一起，用 AI 辅助规划与理解，用实际记录积累进步。

**Android 7.0+** · **Java / XML** · **FastAPI** · **SQLite** · **Responses / Chat Completions**

[下载安装](#安装与首次使用) · [功能预览](#界面预览) · [拍照记餐](#拍照估算饮食) · [本地开发](#本地开发) · [部署文档](docs/development.md#部署到-google-cloud) · [更新计划](https://github.com/lyclccylcq/Evolve-docs)

> **1.24 / versionCode 27**  新用户请先升级到 1.24 再用邀请码加入。连续输错 5 次后，仅当前安装的 App 暂停加入 10 分钟。同一网络下的其他人仍可加入，已有账号可继续用原口令登录。
>
> 本版还更新了网络依赖、默认认证设置和安全检查。详见[安全修复说明](docs/verification/public-security.md)、[个人 AI API 说明](docs/verification/user-ai-api.md)、[版本记录](CHANGELOG.md)和[发布记录](https://github.com/lyclccylcq/Evolve-docs/tree/main/releases)。Redmi K70 锁屏显示与熄屏提醒兼容性仍单独跟踪。

## 核心功能

| 能力 | 当前支持 |
| --- | --- |
| **训练计划与记录** | 按星期执行周计划，逐组记录重量、次数与 RPE；热身、有氧和核心支持时长记录；同一次训练跨零点仍保留归属 |
| **稳定的训练安排** | 开训复制已保存的周计划，不重新调用模型编排；明确向教练提出调整时修改当次训练；符合规则时依据实际记录采用下次目标 |
| **训练计时与提醒** | 应用内环形休息倒计时、动作计时、通知栏控制和可选悬浮窗；支持延长、结束与恢复，返回训练不取消休息，提醒沿用系统闹钟机制 |
| **AI 教练** | 用户自选兼容 API 和模型，文字或照片提问，结合资料、器材和训练记录提供建议；需要修改数据时通过工具执行，并核对实际结果 |
| **饮食管理** | 手动记餐或拍照估算；编辑食物、份量与营养，选择日期和餐次，明确确认后保存；查看每日热量和三大营养素 |
| **复盘与统计** | 三项训练简报与可展开详情、计划复核、力量表现、训练打卡和饮食统计；训练事实独立保存，报告失败不覆盖实际记录 |
| **账号与共享** | 邀请码创建独立账号、原口令登录、入门指南和本机退出；不同账号使用各自的数据库 |

### 训练安排如何保持稳定

周计划是每次开训的基础。训练后的复核会结合实际组记录、RPE、反馈、近期趋势、资料与器材，先判断是否需要调整。自动采用默认关闭，报告中的状态以服务端实际回执为准。

- **开始训练**：沿用当天模板；已有进行中的训练时继续原训练。
- **调整今天**：向教练明确提出需求，修改当次安排并保留已记录的组。
- **复核后续计划**：训练结束、资料／器材变化和每周复评共用持久任务。在报告或「我的 → 计划复核与自动适配」查看前后差异、确认、忽略或条件撤销；开启自动采用后也仅允许有依据的小幅调整，较大改动仍需确认。调整只用于未来训练，保留进行中和历史记录。
- **采用下次目标**：根据已记录的组、RPE 和一致的训练处方按规则判断；报告文字本身不会直接成为新目标。

具体规则与验收见[稳定训练说明](docs/verification/stable-training.md)与[训练简报及计划复核](docs/verification/coach-plan-review.md)。长期 AI 记忆仍在后续计划中。

## 训练榜单

从「统计」右上角打开榜单，按日／周／月查看训练总容量（已记录各组重量 × 次数，单位 kg）。周／月榜包含全部现有账号，本期未训练的显示 0 kg、0 次、0 组；日榜仅显示所选日期内记过组的用户。同容量并列并标出自己的排名；周从周一开始，支持往期查看和下拉刷新。自重与计时项目不折算重量。

## 界面预览

<table>
  <tr>
    <th align="center">训练与组间休息</th>
    <th align="center">拍照估算与确认记餐</th>
    <th align="center">训练统计</th>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/training.png" width="220" alt="训练页：当天安排、逐组记录与组间休息条"></td>
    <td align="center"><img src="docs/screenshots/photo-meal.png" width="220" alt="1.18 拍照饮食页：编辑食物候选、营养合计并确认保存"></td>
    <td align="center"><img src="docs/screenshots/stats.png" width="220" alt="统计页：训练次数、时长、容量与趋势图"></td>
  </tr>
</table>

截图均来自模拟器和合成测试数据。拍照饮食页为 1.18；训练与统计截图展示较早版本的界面，实际显示以安装版本为准。[更多界面截图](docs/screenshots/)

## 安装与首次使用

1. **安装 Android 应用**：下载[当前正式 APK](https://35-252-204-250.sslip.io/api/app/download)，或在已安装的应用中使用「设置 → 检查更新」。应用会核对下载大小与 SHA-256，再调起系统安装。
2. **选择加入方式**：新用户在欢迎页选择「邀请码加入」；已有账号选择「原账号登录」，填写原访问口令。邀请码会创建新账号，不能用来找回原记录。
3. **保存访问口令**：加入后按入门指南保存口令，补充身体与训练资料、选择器材，再与教练制定周计划。「设置 → 查看入门指南」可以重看。
4. **开始记录**：在训练页开始今日训练，或到饮食页记餐。退出账号只清除本机登录状态与临时任务，服务器数据保留；重新登录仍需原口令，遗失时由管理员为原账号重置。

正式安装包已配置服务器地址，普通使用者无需自行部署后端或填写 AI API Key。AI 服务由后端统一调用，使用服务端配置的模型与额度；自建实例的配置方式见[开发与部署指南](docs/development.md)。

朋友试用可按[一周试用清单](docs/trial-guide.md)记录环境、操作与反馈。

### 拍照估算饮食

进入 **饮食 → 拍照估算**，拍照或选取相册图片，可补充食物份量和用油说明。估算后核对食物、份量、日期与餐次，再确认保存。

```mermaid
flowchart LR
    A[选取照片] --> B[估算编辑]
    B --> C[确认保存]
```

- **先估算，再保存**：照片分析本身不写入餐食；只有明确确认才会保存。
- **结果可以修正**：逐项编辑、移除或手动添加食物；修改克数会重新计算合计，无需再次调用 AI。
- **失败可以重试**：当前操作保留可恢复输入；保存结果未确认时沿用原操作重试，避免重复记餐。完整离线队列与跨设备草稿仍在后续计划中。
- **照片用于本次分析**：不建立云端原片历史；保存成功、明确离开或切换账号后清理本机临时照片。营养值属于估算，确认前请核对份量与用油。

技术与验收范围见[拍照饮食验证记录](docs/verification/photo-meal.md)。

## 架构与数据

```mermaid
flowchart TB
    A[Android 应用] -->|HTTPS · 访问口令| B[Caddy]
    B --> C[FastAPI 后端]
    C --> D[(账号独立 SQLite)]
    C -->|当前账号 API Key / 模型| E[用户配置的 AI 服务]
    F[Secret Manager] -. 账号认证 .-> C
    G[独立加密环境文件] -. 加密主密钥 .-> C
```

- **客户端**负责交互、逐组记录入口、计时提醒、图片处理和更新校验；**后端**负责认证、业务规则、存储及模型调用。
- **账号隔离**：访问口令决定账号与数据库。受保护请求携带手机时区，后端按账号绑定业务日期。
- **AI 与数据修改**：教练通过限定工具提出修改，服务端执行并核对结果。拍照饮食使用独立的只读估算流程，确认记餐另走去重写入接口。
- **备份**：仓库提供 SQLite 每日备份脚本；异地备份、完整恢复演练和弱网同步继续按需求计划推进。

## 本地开发

环境：Android SDK 36、JDK 17 或 21、Gradle Wrapper 8.13。Android 源码兼容 Java 11；后端 CI 使用 Python 3.13。

**启动后端**

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
# 在本地 .env 中配置 EVOLVE_TOKEN 和 EVOLVE_AI_CONFIG_KEYS；个人 AI API 在 App 内设置
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

**运行 Android 应用**

用 Android Studio 打开项目根目录并运行 `app`。模拟器访问本机后端使用 `http://10.0.2.2:8000`，真机使用电脑的局域网地址。调试包允许本地 HTTP，正式包要求 HTTPS 且不内置访问口令。

项目配置、认证、签名与发布方式见[开发与部署指南](docs/development.md)，接口分组见 [API 参考](docs/api.md)。

**项目检查**（在仓库根目录执行）

```bash
python3 scripts/verification_plan.py --base origin/main
python3 scripts/verify_project.py minimal --base origin/main
# 仅明确的大版本上线前：python3 scripts/verify_project.py major
```

按[测试标准](docs/verification/testing-policy.md)，小版本只执行相关代码检查，大版本上线前显式运行一次全量代码回归。默认流程与 CI 不跑模拟器，功能效果交用户实机验收；后端继续隔离临时数据并使用模型替身。当前协作按 [AGENTS.md](AGENTS.md) 的临时约定由 Codex 直接处理，Claude 派工暂停。

## 仓库导航

| 路径 | 内容 |
| --- | --- |
| [app/](app/) | Android 客户端、布局、主题、训练计时与设备系统测试 |
| [backend/app/](backend/app/) | HTTP 接口、业务规则、SQLite、用户隔离及 AI 编排 |
| [backend/tests/](backend/tests/) | 使用合成数据与模型替身的后端行为回归 |
| [deploy/](deploy/) | Google Cloud 部署、用户管理、备份与 APK 发布脚本 |
| [docs/trial-guide.md](docs/trial-guide.md) | 一周试用清单、真机提醒记录和反馈模板 |
| [docs/verification/](docs/verification/) | 训练、教练、照片、账号与提醒的验收记录 |
| [docs/ai/](docs/ai/) | 工单约定、协作流程与任务 Spec |
| [tools/](tools/) | 动作数据、肌群图与器材图标的维护工具 |
| [Evolve-docs](https://github.com/lyclccylcq/Evolve-docs) | 独立维护的需求正文、更新计划、调研与发布记录 |

## 验证边界与后续计划

1.18 的构建、后端回归、JVM 测试、API 36 模拟器核心流程及线上安装包校验已完成，详细结果见[本轮验收](docs/verification/photo-meal.md)和[交付记录](https://github.com/lyclccylcq/Evolve-docs/blob/main/releases/1.18.md)。以下项目继续单独跟踪：

- 红米 K70 的实际息屏震动与相机体验，不能由模拟器结论代替。
- 真实餐食识别与营养估算效果，不能由模型替身测试证明。
- 完整离线队列、跨设备草稿、账号管理页面和进一步的分步入门流程。

后续工作以[产品需求与更新计划](https://github.com/lyclccylcq/Evolve-docs/tree/main/docs/requirements)中的固定需求编号推进；每次交付分别记录实现、技术验证与用户验收，不预设未经验证的完成日期。

## 数据与素材来源

- **动作资料**：[free-exercise-db](https://github.com/yuhonas/free-exercise-db) 提供动作说明与示意图来源；[exercises-dataset](https://github.com/hasaneyldrm/exercises-dataset) 用作文字说明和肌群参考。两者的来源及许可记录见[动作数据说明](backend/app/data/README.md)。
- **媒体边界**：本项目未使用 exercises-dataset 中的 Gym Visual 图片或动图；其媒体不能按文字数据的许可一并使用。授权与价格调研在[独立文档仓库](https://github.com/lyclccylcq/Evolve-docs/tree/main/research)维护。
- **人体轮廓**：来自 [MuscleMap](https://github.com/melihcolpan/MuscleMap)，随应用保留[许可声明](app/src/main/assets/body_paths_LICENSE.txt)。

仓库目前未附项目代码的统一 `LICENSE` 文件；第三方数据和素材保留各自的来源与许可声明。
