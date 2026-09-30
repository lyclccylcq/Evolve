# Evolve

AI 教练驱动的个人健身 App：记录训练（动作 / 重量 / 组数）和饮食，**训练规划、每天的重量安排、训练中的调整和训练后的复盘全部由 AI 完成**。

Android 客户端（Java）+ 自建后端（Python FastAPI + SQLite）+ OpenAI function calling，部署在 Google Cloud。

<table>
  <tr>
    <td><img src="docs/screenshots/training.png" width="160" alt="今日训练"></td>
    <td><img src="docs/screenshots/log-set.png" width="160" alt="记录一组"></td>
    <td><img src="docs/screenshots/guide.png" width="160" alt="动作指导"></td>
    <td><img src="docs/screenshots/report.png" width="160" alt="训练报告"></td>
    <td><img src="docs/screenshots/coach.png" width="160" alt="AI 教练"></td>
  </tr>
  <tr>
    <td align="center">今日训练</td>
    <td align="center">记录一组</td>
    <td align="center">动作指导</td>
    <td align="center">训练报告</td>
    <td align="center">AI 教练</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/stats.png" width="160" alt="统计"></td>
    <td><img src="docs/screenshots/muscles-dark.png" width="160" alt="肌群训练量（夜间）"></td>
    <td><img src="docs/screenshots/diet-dark.png" width="160" alt="饮食（夜间）"></td>
    <td><img src="docs/screenshots/strength.png" width="160" alt="力量数据"></td>
    <td><img src="docs/screenshots/equipment-dark.png" width="160" alt="器材（夜间）"></td>
  </tr>
  <tr>
    <td align="center">统计</td>
    <td align="center">肌群训练量（夜间）</td>
    <td align="center">饮食（夜间）</td>
    <td align="center">力量数据</td>
    <td align="center">器材（夜间）</td>
  </tr>
</table>

<sub>截图来自模拟器，使用测试数据。</sub>

## 一次训练是怎么进行的

1. **开始**：在「训练」页点「开始今天的训练」。后端取循环规划里的下一个训练日，连同身体资料、力量数据、可用器材、本周各肌群组数和这些动作的历史表现交给 AI，由 AI 按渐进超负荷定出今天每个动作的重量（精确到 0.25kg）。
2. **结构固定**：每次训练都按「热身 → 力量 → 核心 → 有氧」四部分安排，AI 漏了热身会自动补上。热身和有氧按分钟记录，平板支撑这类动作按秒记录。
3. **训练中**：
   - **记录**：每做完一组点「记录」，重量和次数用 − / + 调整（重量步长可选 0.25 / 0.5 / 1 / 2.5kg），记完自动开始组间休息倒计时。
   - **动作指导**：点动作名可以看中文做法和真人示意图。
   - **随时调整**：点「问教练」说出情况（累了、疼了、器械被占、时间不够、想加有氧），AI 直接修改今天的训练；也可以说「卧推 80kg 做了 8 个」让 AI 帮你记。
4. **完成**：所有项目都做完时 App 会提示完成训练。完成后：
   - **力量数据**更新为这次每个动作的最佳组
   - **后台生成**：AI 在后台估算消耗热量，并写一份训练报告（完成情况、亮点、需要注意、下次怎么练、恢复建议）。报告页会等它生成，拉伸完刚好能看
   - **对话清空**：教练的对话清空，训练中的对话写进报告后也清空
5. **补记**：完成后才做的项目（例如力量练完再去做的有氧）仍然可以在训练页补记，报告会按新记录自动重新生成。

## 功能

| 页面 | 内容 |
|---|---|
| **训练** | 今天的训练按四部分分组显示；每组一个格子；组间休息倒计时；动作指导；问教练；完成后查看训练报告 |
| **饮食** | 热量圆环和三大营养素进度，AI 制定的饮食计划，手动记录一餐或直接告诉教练吃了什么 |
| **教练** | 和 AI 教练对话：制定 / 调整训练规划和饮食计划、记录数据；每次训练完成后自动清空，开始新一天训练时清掉之前几天的对话 |
| **统计** | 按周 / 月 / 年查看训练次数、时长、容量和 AI 估算的消耗热量；每个肌群的每周组数（标出增肌建议的 10–20 组区间）；最近的训练报告；训练记录 |
| **我的** | 训练资料分三类：**身体**（身高、体重、体脂率、静息心率、BMI、目标、伤病…）、**力量**（每个动作 / 器械的当前工作重量，完成训练后自动更新）、**器材**（49 种器材的图片卡片选择，含一键预设） |
| **设置** | 服务器、外观（跟随系统 / 日间 / 黑紫夜间）、数据管理（按类别删除数据）、检查更新 |

另外：

- **动作指导**：中文的目标肌群、准备、步骤、要点、常见错误和呼吸，配真人示意图（起始 / 结束姿势，点击放大）。图片来自 [free-exercise-db](https://github.com/yuhonas/free-exercise-db)（870+ 个动作，公共领域）。
- **日间 / 夜间两套主题**：日间是暖白底配近黑色主色，夜间是近黑带紫调的背景配紫色主色。
- **App 内自动更新**：发布新版本后，打开 App 会提示更新，下载校验后调起系统安装，装好后自动删除下载的安装包。

## AI 教练怎么工作

**完整的上下文**：每次请求都把当前状态作为系统上下文发给模型，所以 AI 总是基于最新数据做决定，不需要用户重复说明。上下文包括：
- 身体资料、力量数据、可用器材
- 本周各肌群组数、训练规划
- 今天和最近的训练、这次训练的报告
- 饮食计划和今天吃了什么

**只能通过工具改数据**：AI 只能通过 function calling 修改数据（`backend/app/ai.py`）：

| 工具 | 用途 |
|---|---|
| `set_program` · `update_program_day` | 制定 / 修改循环训练规划 |
| `create_today_session` | 按规划和渐进超负荷安排今天的具体训练 |
| `add / update / remove_session_exercise` · `log_set` | 调整今天的训练、记录组数和有氧时长（训练完成后也能补记） |
| `update_profile` · `set_strength` · `update_equipment` | 更新身体资料、力量数据、可用器材 |
| `set_diet_plan` · `log_meal` | 饮食计划和餐食记录（AI 估算热量和营养素） |
| `get_exercise_history` | 查询某个动作的历史表现 |

**防止「说改了但没改」**：如果回复里说了「已记录 / 已加上」，但这一轮没有调用任何修改数据的工具，服务器会退回去要求它补上工具调用或更正说法。

**训练日命名**：规则要求用「上肢（胸+三头）」「下肢（臀+腿后侧）」这样能看出训练内容的名称。代码里也会去掉「A / B」这类编号，编号去掉后重名的，由 AI 重新起名。

**其他用到 AI 的地方**：

| 功能 | 做法 |
|---|---|
| 训练报告 | 完成训练后，把这次的完整数据、之前的记录、本周肌群组数和训练中的对话交给 AI 写复盘 |
| 消耗热量 | 按动作、组数、重量、时长和体重估算；AI 不可用时用 MET 公式粗略估算 |
| 肌群归类 | 动作属于哪个肌群，先用关键词规则判断，规则认不出的交给 AI 分类一次并缓存 |
| 动作指导 | AI 按动作模式把中文动作名对应到 free-exercise-db 里的同一个动作（用它的图片），再参考英文说明和用户的器材写中文做法；结果和图片都缓存在服务器上 |

**模型与兜底**：
- **AI 不可用时**：训练按规划模板安排，保证能练。
- **换模型**：默认模型 `gpt-5.4-mini`，用环境变量 `OPENAI_MODEL` 更换；`OPENAI_BASE_URL` 可以指向任何兼容 OpenAI 协议的服务。

## 架构

```
Android App ──HTTPS──▶ Caddy（自动证书）──▶ FastAPI ──▶ SQLite
 (Java + XML)          Google Cloud e2-micro 虚拟机        │
                                               ├──▶ OpenAI API
                                               ├──▶ Secret Manager（启动时读取密钥）
                                               └──▶ GitHub（首次用到时下载动作示意图并缓存）
```

- **单用户**：所有接口用一个访问口令（Bearer token）保护。
- **数据存储**：数据在虚拟机磁盘上的 SQLite，每天自动备份一次，保留 14 天；升级时自动迁移表结构。
- **时区**：服务器时区和部署用的电脑一致，「今天」和手机上一致。

## 目录结构

```
app/                        Android 客户端
  src/main/java/.../data/     Retrofit 接口、数据模型、设置、动作类型
  src/main/java/.../ui/       页面和底部面板（训练、饮食、教练、统计、我的、设置、训练报告、动作指导）、
                              自绘图表（BarChartView、RangeBarView）、图片加载、App 更新（Updater）
  src/main/res/               布局、主题（values / values-night）、图标（eq_*.xml 为器材图标）
backend/                    后端
  app/main.py                 HTTP 接口
  app/ai.py                   AI 教练：上下文、工具、训练规划、训练报告、热量估算、肌群分类、动作指导
  app/services.py             业务逻辑（接口和 AI 工具共用）
  app/stats.py                周 / 月 / 年统计
  app/muscles.py              动作 → 肌群
  app/equipment.py            器材目录和预设
  app/guides.py               动作指导：匹配动作、生成说明、缓存示意图
  app/data/exercise_db.json   动作数据集（free-exercise-db，公共领域）
  app/db.py                   SQLite 表结构和迁移
deploy/                     部署和发布脚本
  create-vm.sh                创建虚拟机、防火墙、静态 IP、服务账号、密钥
  deploy.sh                   发布后端
  release.sh                  发布新版本 App
  server/                     服务器上的安装脚本、systemd 服务、密钥读取、备份
tools/
  gen_equipment_icons.py      生成器材图标
  update_exercise_db.py       更新动作数据集
docs/screenshots/           README 截图
```

## 本地开发

**后端**

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env    # 填入 OPENAI_API_KEY 和 EVOLVE_TOKEN
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

数据默认存在 `backend/evolve.db`（用 `EVOLVE_DB` 修改路径），动作示意图缓存在同一目录的 `exercise_images/`。

**App**

用 Android Studio 打开项目根目录，运行 `app`。

- **默认服务器**：打包时读取项目根目录的 `server.properties`（不提交到 git），内置为默认服务器：

  ```
  evolve.serverUrl=https://<服务器地址>
  evolve.token=<访问口令>
  ```

- **本地调试**：在 App 的「设置 → 服务器」里改成本地后端。模拟器访问电脑用 `http://10.0.2.2:8000`，真机用电脑的局域网 IP。

## 部署到 Google Cloud

使用 Compute Engine 的 e2-micro 虚拟机（美国区免费档）+ Caddy 自动 HTTPS。

```bash
gcloud auth login
gcloud config set project <项目ID>
./deploy/create-vm.sh     # 首次：虚拟机、防火墙、静态 IP、服务账号，询问 OpenAI API Key 存进 Secret Manager
./deploy/deploy.sh        # 发布后端，之后每次更新也用它
```

- **地址**：没有域名时自动使用 `https://<IP>.sslip.io`。
- **时区**：服务器时区自动设成和运行部署脚本的电脑一样（也可以用 `EVOLVE_TZ` 指定）。
- **可调参数**：用 `EVOLVE_VM`、`EVOLVE_ZONE` 修改虚拟机名称和可用区，用 `EVOLVE_DOMAIN` 绑定自己的域名。

**密钥**

- **存放**：OpenAI API Key 和访问口令存放在 Google Secret Manager（`evolve-openai-api-key`、`evolve-token`）。
- **读取**：后端启动时由 `deploy/server/fetch_secrets.py` 读取，只放进进程的环境变量，不写到磁盘上；服务器上的 `.env` 只有模型名等不敏感的配置。
- **权限**：虚拟机使用专用服务账号 `evolve-vm`，它只有读取这两个密钥的权限。

```bash
gcloud secrets versions access latest --secret evolve-token                              # 查看访问口令
printf '%s' '新的key' | gcloud secrets versions add evolve-openai-api-key --data-file=-   # 更换 OpenAI key
gcloud compute ssh evolve --zone us-west1-b --command "sudo systemctl restart evolve"    # 重启后生效
```

**常用运维**

```bash
gcloud compute ssh evolve --zone us-west1-b                  # 登录服务器
sudo journalctl -u evolve -f                                 # 查看后端日志
sudo nano /opt/evolve/.env && sudo systemctl restart evolve  # 修改模型等配置
```

## 发布新版本 App

```bash
./deploy/release.sh 1.6 "这次更新了什么"
```

**脚本做的事**：
1. 自动增加 `versionCode`、修改 `versionName`，并打包正式版
2. 把安装包放进桌面 `Evolve安装包` 文件夹
3. 上传到服务器，服务器上只保留最新一个版本

**手机端**：打开 App 会提示新版本，点「更新」下载，确认安装即可。第一次更新时需要在系统设置里允许 Evolve「安装未知应用」。

**签名**：签名文件是项目根目录的 `release.jks` 和 `keystore.properties`，不提交到 git，**请自行备份**。丢失后新版本无法覆盖安装旧版本，只能卸载重装；数据都在服务器上，不会丢。

## 数据来源和工具

**动作数据集**：`backend/app/data/exercise_db.json` 来自 [free-exercise-db](https://github.com/yuhonas/free-exercise-db)（The Unlicense，公共领域）。图片不放在仓库里，服务器第一次用到时下载并缓存。更新数据集：

```bash
python3 tools/update_exercise_db.py
```

**器材图标**：器材目录在 `backend/app/equipment.py`，每种器材对应一个线条图标 `app/src/main/res/drawable/eq_<id>.xml`，由脚本生成：

```bash
python3 tools/gen_equipment_icons.py preview.html   # 生成全部图标，并输出一个网页预览
```

## API

所有接口都在 `/api` 下，需要带上 `Authorization: Bearer <访问口令>`。

| 接口 | 说明 |
|---|---|
| `GET /today` · `POST /today/start` | 今天的训练；按规划让 AI 安排今天的训练（同时自动结束之前忘了点完成的训练） |
| `GET /program` | 当前的循环规划 |
| `GET /sessions` · `GET/DELETE /sessions/{id}` · `POST /sessions/{id}/finish` | 训练记录；完成训练会更新力量数据，并在后台估算热量、生成训练报告 |
| `POST /sessions/{id}/exercises` · `DELETE /exercises/{id}` | 添加 / 删除动作 |
| `POST /exercises/{id}/sets` · `DELETE /sets/{id}` | 记录 / 删除一组（热身和有氧记录分钟数） |
| `GET /sessions/{id}/report` · `POST /sessions/{id}/report` · `GET /reports` | 训练报告：查看、生成 / 重新生成、最近的报告 |
| `GET /exercise-guide?name=` · `GET /exercise-images/{id}/{n}` | 动作指导和真人示意图 |
| `GET /diet?date=` · `POST /meals` · `DELETE /meals/{id}` | 饮食 |
| `GET/POST/DELETE /chat/{thread}` | AI 对话；`coach` 是日常对话，`session-{id}` 是某次训练中的对话 |
| `GET/PUT /profile` | 身体和健康数据 |
| `GET/PUT/DELETE /strength` | 各动作 / 器械的当前工作重量 |
| `GET/PUT /equipment` | 器材目录、预设和已选器材 |
| `GET /stats?period=week\|month\|year&offset=` | 统计、消耗热量、各肌群组数 |
| `GET /app/latest` · `GET /app/download` | App 最新版本信息和安装包下载 |
| `DELETE /data/{scope}` | 删除数据：`sessions` / `meals` / `chat` / `plans` / `strength` / `profile` / `all` |

## 版本记录

| 版本 | 主要内容 |
|---|---|
| 1.0 | 训练记录、饮食、AI 教练对话；界面重新设计 |
| 1.1 | 统计页（周 / 月 / 年图表、AI 估算热量、肌群组数）、训练资料三分类（身体 / 力量 / 器材）、黑紫夜间模式、数据管理；内置服务器地址；密钥迁移到 Secret Manager |
| 1.2 | App 内自动更新 |
| 1.3 | 训练分为热身 / 力量 / 核心 / 有氧；0.25kg 重量步长；完成训练后自动生成训练报告；训练日改为描述性名称 |
| 1.4 | 完成训练后仍可补记，报告自动重新生成；防止教练「说改了但没改」；训练时长计算更准确 |
| 1.5 | 动作指导（中文做法 + 真人示意图）；训练完成后清空教练对话；服务器时区和手机一致 |
