# Evolve

AI 教练驱动的个人健身 App：记录训练（动作 / 重量 / 组数）和饮食，**一周训练计划、每天的重量安排、训练中的调整和训练后的复盘全部由 AI 完成**。

Android 客户端（Java）+ 自建后端（Python FastAPI + SQLite）+ OpenAI function calling（Responses API），部署在 Google Cloud。

后续更新按[产品需求与更新计划](https://github.com/lyclccylcq/Evolve-docs/tree/main/docs/requirements)推进，使用固定需求编号拆分工单并记录验收结果；需求和调研统一在[独立文档仓库 Evolve-docs](https://github.com/lyclccylcq/Evolve-docs)维护。

<table>
  <tr>
    <td><img src="docs/screenshots/training.png" width="180" alt="今日训练（周计划 + 组间休息）"></td>
    <td><img src="docs/screenshots/timer.png" width="180" alt="卡片计时"></td>
    <td><img src="docs/screenshots/notification.png" width="180" alt="通知栏控制"></td>
    <td><img src="docs/screenshots/log-set.png" width="180" alt="记录一组"></td>
  </tr>
  <tr>
    <td align="center">今日训练</td>
    <td align="center">卡片计时</td>
    <td align="center">通知栏控制</td>
    <td align="center">记录一组</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/guide.png" width="180" alt="动作指导"></td>
    <td><img src="docs/screenshots/report.png" width="180" alt="训练报告"></td>
    <td><img src="docs/screenshots/coach.png" width="180" alt="AI 教练"></td>
    <td><img src="docs/screenshots/stats.png" width="180" alt="统计"></td>
  </tr>
  <tr>
    <td align="center">动作指导</td>
    <td align="center">训练报告</td>
    <td align="center">AI 教练</td>
    <td align="center">统计</td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/muscles-dark.png" width="180" alt="肌群训练量（夜间）"></td>
    <td><img src="docs/screenshots/diet-dark.png" width="180" alt="饮食（夜间）"></td>
    <td><img src="docs/screenshots/strength.png" width="180" alt="力量数据"></td>
    <td><img src="docs/screenshots/equipment-dark.png" width="180" alt="器材（夜间）"></td>
  </tr>
  <tr>
    <td align="center">肌群训练量（夜间）</td>
    <td align="center">饮食（夜间）</td>
    <td align="center">力量数据</td>
    <td align="center">器材（夜间）</td>
  </tr>
</table>

<sub>截图来自模拟器，使用测试数据。</sub>

## 一周训练计划

- **固定一周**：AI 制定周一到周日 7 天的计划，每天是**力量日**、**有氧日**或**休息日**之一：力量 3–4 天、只做有氧 2–3 天、至少留 1 天休息。
- **按星期几执行**：今天练什么由星期几决定，和计划改过几次无关，不会因为重新制定计划就又从第一天开始。
- **一周概览**：训练页顶部是本周一到周日的概览，标出每天的类型、今天和已经练过的日子，点开能看完整计划。
- **按实际情况调整**：每次开始训练前，AI 会先看最近 7 天实际练了什么。最近已经练过今天计划的部位、漏练了其他部位，或者强度连续偏高时，它会调整今天的内容，并在备注里说明原因。
- **休息日和加练**：休息日也可以点「还是想练一会」，AI 安排轻松的有氧和核心。今天的计划练完后再开始，就是加练，也只安排有氧和核心，不会重复同样的部位。
- **计划校验**：服务器会检查 AI 给的计划：必须正好 7 天，有氧日不能安排力量动作，否则退回让 AI 重做。
- **旧版升级**：旧版本的循环规划在第一次打开时自动转换成一周计划。

## 一次训练是怎么进行的

1. **开始**：在「训练」页点「开始今天的训练」。后端把以下信息交给 AI：
   - 周计划里今天的安排、最近 7 天的实际训练
   - 身体资料、力量数据、可用器材
   - 本周各肌群组数、这些动作的历史表现

   AI 按渐进超负荷定出今天每个动作的重量（精确到 0.25kg）。
2. **结构固定**：每次训练都按「热身 → 力量 → 核心 → 有氧」四部分安排，AI 漏了热身会自动补上。
   - **按次数记录**：力量动作每组一个格子。不负重的核心动作（卷腹等）只显示次数，不写「自重」。
   - **按时间记录**：热身、有氧和平板支撑这类动作的卡片上有正向计时器，点「完成」自动记录时长。热身和有氧记分钟，平板支撑记秒，每组记完自动开始组间休息。
3. **训练中**：
   - **记录**：每做完一组点「记录」，重量和次数用 − / + 调整（重量步长可选 0.25 / 0.5 / 1 / 2.5kg）。
   - **组间休息**：记完自动开始倒计时，页面底部浮着休息条，写着下一组做什么。通知栏常驻大字倒计时，可以直接「+30 秒」或「跳过」；切到其他 App 时屏幕顶部还挂着悬浮窗倒计时。休息结束时手机轻震两下并弹出提醒，不用切回 App 看。
   - **动作指导**：点动作名可以看中文做法和真人示意图。
   - **随时调整**：点「问教练」说出情况（累了、疼了、器械被占、时间不够、想加有氧），AI 直接修改这次的训练；也可以说「卧推 80kg 做了 8 个」让 AI 帮你记。还没点「开始」时在「教练」里说「今天改成练腿」也行，AI 直接把今天的训练安排好，训练页马上显示。
4. **完成**：一次训练从开始算到点「完成本次训练」为止，夜里练过零点也还是同一次。所有项目都做完时 App 会提示完成。完成后：
   - **力量数据**更新为这次每个动作的最佳组
   - **后台生成**：AI 在后台估算消耗热量，并写一份训练报告（完成情况、亮点、需要注意、下次怎么练、恢复建议）。报告页会等它生成，拉伸完刚好能看
   - **对话清空**：教练的对话清空，训练中的对话写进报告后也清空，下次训练从头开始
5. **补记**：完成后训练页继续显示这次训练 16 小时。之后才做的项目（例如力量练完再去做的有氧）仍然可以补记，报告会按新记录自动重新生成。

## 功能

| 页面 | 内容 |
|---|---|
| **训练** | 本周一到周日的计划概览；这次训练按四部分分组显示；每组一个格子；有氧 / 热身 / 平板支撑卡片计时；底部浮动的组间休息倒计时；动作指导；问教练；完成后查看训练报告 |
| **饮食** | 热量圆环和三大营养素进度，AI 制定的饮食计划；支持拍照或相册估算、编辑食物份量和营养，核对日期餐次后确认保存，也可手动记餐 |
| **教练** | 和 AI 教练对话：制定 / 调整一周训练计划和饮食计划、记录数据；每次训练完成后自动清空 |
| **统计** | 顶部切换**训练** / **饮食**，按日 / 周 / 月 / 年查看。训练：**训练打卡图**（GitHub 同款绿色格子，近一年每天练没练、练了多久，点格子看那天的训练）、次数、时长、容量、AI 估算的消耗热量，**人体肌群图**（正面 + 背面，按组数由浅到深）和每个肌群的每周组数（标出增肌建议的 10–20 组区间），最近的训练报告和训练记录。饮食：**热量缺口**逐天计算（日常消耗 + 训练消耗 − 摄入，日常消耗 = 按身体资料算出的基础代谢 × 活动系数 1.2，偏保守）；按日看当天的摄入、消耗、营养素和每一餐，按周 / 月 / 年只看有饮食记录那几天的缺口总量和每天的柱状图，不算日均（经常有漏记的天） |
| **我的** | 训练资料分三类：**身体**（身高、体重、体脂率、静息心率、BMI、目标、伤病…）、**力量**（每个动作 / 器械的当前工作重量，完成训练后自动更新）、**器材**（49 种器材的图片卡片选择，含一键预设） |
| **设置** | 服务器、外观（跟随系统 / 日间 / 黑紫夜间）、数据管理（按类别删除数据）、检查更新 |

另外：

- **通知栏控制**：计时时通知栏常驻一条通知（像音乐播放器那样），锁屏上也能看、能直接操作：
  - 时间由系统绘制（通知模板自带的计时），锁屏、息屏显示和收起的通知里都看得到；展开通知是大字倒计时
  - Android 16 QPR1 起显示成系统的「实时活动」：状态栏有倒计时胶囊，锁屏顶部置顶，切到其他 App 也一直看得到，而且由系统走时，不受 Evolve 被冻结影响
  - 组间休息可以「+30 秒」/「跳过」
  - 正向计时可以「暂停」/「完成」，点「完成」直接记录
  - 休息结束、计时达到目标时轻震两下并弹出提醒
  - App 被系统杀掉后重新打开，计时会恢复
  - 锁屏上显示的就是这条通知（系统不允许悬浮窗显示在锁屏上）。小米等系统默认不在锁屏显示第三方 App 的通知，在「设置 → 训练计时 → 锁屏显示计时」里点一下，打开 Evolve 的「锁屏通知」（实时活动被关掉时，点这里打开实时活动）
- **悬浮窗倒计时**：离开训练页（切到音乐、微信等其他 App，或 App 里的其他标签页）时，屏幕顶部挂一个小胶囊显示剩余时间，不用来回切换确认：
  - 可以拖到任意位置，位置会记住；点一下回到 Evolve
  - 第一次组间休息时会问要不要开启，需要在系统里允许「显示在其他应用上层」；之后在「设置 → 训练计时」里开关
  - 由计时服务每到整秒刷新一次，不会跳秒

  <img src="docs/screenshots/floating.png" width="180" alt="悬浮窗倒计时（桌面上）">

  悬浮窗是 Evolve 自己画的，系统冻结了后台的 Evolve 时它就停住不动（回到 App 后时间是对的；通知栏和实时活动的计时由系统画，不受影响）。计时服务会检测这种情况：手机醒着、它却有几秒没能运行，就记下来，「设置 → 训练计时 → 后台保持计时」里会写出最近一次训练被暂停了几次、最长多久。小米等后台管理严格的系统，在那里允许后台运行，并把省电策略设为「无限制」。
- **动作指导**：中文的目标肌群、准备、步骤、要点、常见错误和呼吸，配真人示意图（起始 / 结束姿势，点击放大）。图片来自 [free-exercise-db](https://github.com/yuhonas/free-exercise-db)（870+ 个动作，公共领域）；做法和肌群还参考 [exercises-dataset](https://github.com/hasaneyldrm/exercises-dataset) 的文字数据（1300+ 个动作，器械类更全，MIT）。
- **日间 / 夜间两套主题**：日间是暖白底配近黑色主色，夜间是近黑带紫调的背景配紫色主色。
- **App 内自动更新**：发布新版本后，打开 App 会提示更新，下载校验后调起系统安装，装好后自动删除下载的安装包。

## AI 教练怎么工作

**完整的上下文**：每次请求都把当前状态作为系统上下文发给模型，所以 AI 总是基于最新数据做决定，不需要用户重复说明。上下文包括：
- 身体资料、力量数据、可用器材
- 一周计划：每天的安排，以及那天实际练了什么
- 最近 7 天的实际训练、本周各肌群组数
- 当前这次训练和它的报告
- 饮食计划、最近 7 天的饮食记录、基础代谢

**只能通过工具改数据**：AI 只能通过 function calling 修改数据（`backend/app/ai.py`）：

| 工具 | 用途 |
|---|---|
| `set_program` · `update_program_day` | 制定一周训练计划（正好 7 天，每天是力量 / 有氧 / 休息日） / 修改某一天 |
| `set_today_session` | 按周计划、最近几天的实际训练和渐进超负荷，安排今天的具体训练；对话里要改今天的训练时一次整体替换（已记录的动作保留），没开始也能直接改好 |
| `add / update / remove_session_exercise` · `log_set` | 调整这次的训练、记录组数和有氧时长（训练完成后也能补记） |
| `update_profile` · `set_strength` · `update_equipment` | 更新身体资料、力量数据、可用器材 |
| `set_diet_plan` · `log_meal` | 饮食计划和餐食记录（AI 估算热量和营养素；可以记到昨天等指定日期） |
| `update_meal` · `delete_meal` · `get_meals` | 修改 / 删除已有的饮食记录（上下文里带着最近 7 天每条记录的 ID，更早的先查） |
| `get_exercise_history` | 查询某个动作的历史表现 |

**防止「说改了但没改」**：如果回复里说了「已记录 / 已加上」，但这一轮没有调用任何修改数据的工具，服务器会退回去要求它补上工具调用或更正说法。

**训练日命名**：规则要求用「上肢（胸+三头）」「下肢（臀+腿后侧）」这样能看出训练内容的名称。代码里也会去掉「A / B」这类编号，编号去掉后重名的，由 AI 重新起名。

**其他用到 AI 的地方**：

| 功能 | 做法 |
|---|---|
| 训练报告 | 完成训练后，把这次的完整数据、之前的记录、本周肌群组数和训练中的对话交给 AI 写复盘 |
| 消耗热量 | 按动作、组数、重量、时长和体重估算；AI 不可用时用 MET 公式粗略估算 |
| 肌群归类 | 动作属于哪个肌群，先用关键词规则判断，规则认不出的交给 AI 分类一次并缓存 |
| 动作指导 | AI 按动作模式把中文动作名同时对应到 free-exercise-db（用它的图片）和 exercises-dataset（参考做法和肌群）里的同一个动作，一次调用完成；再参考两边的英文说明和用户的器材写中文做法。对上 exercises-dataset 的动作，肌群分类改用数据集里的肌群。结果和图片都缓存在服务器上 |

**模型与兜底**：
- **AI 不可用时**：训练按计划模板安排，保证能练；旧的循环规划转换失败时，改用固定的一周布局（周一、二、四、五力量，周三、六有氧，周日休息）。
- **换模型**：默认模型 `gpt-6.1-sol`（写在 `backend/app/ai.py`），用环境变量 `OPENAI_MODEL` 更换；`OPENAI_BASE_URL` 可以指向其他兼容 OpenAI 协议的服务（需要支持 Responses API）。所有请求都走 Responses API：gpt-6.1-sol 这类推理模型在 chat/completions 里不能同时推理和调用工具；对话不存在 OpenAI 那边（`store=False`），推理内容加密后在工具调用的下一轮带回去。

## 架构

```
Android App ──HTTPS──▶ Caddy（自动证书）──▶ FastAPI ──▶ SQLite
 (Java + XML)          Google Cloud e2-micro 虚拟机        │
                                               ├──▶ OpenAI API
                                               ├──▶ Secret Manager（启动时读取密钥）
                                               └──▶ GitHub（首次用到时下载动作示意图并缓存）
```

- **多用户（小范围）**：每个人一个访问口令（Bearer token），每个口令对应一个独立的 SQLite 文件，数据互不可见。适合自己和几个朋友用，没有注册页。
- **数据存储**：数据在虚拟机磁盘上的 SQLite，每天自动备份全部用户的数据，保留 14 天；升级时自动迁移表结构。
- **时区**：服务器时区和部署用的电脑一致，「今天」和手机上一致。

## 目录结构

```
app/                        Android 客户端
  src/main/java/.../data/     Retrofit 接口、数据模型、设置、动作类型
  src/main/java/.../timer/    训练计时：组间休息和正向计时（WorkoutTimer）、通知栏常驻服务（TimerService）、悬浮窗（FloatingTimer）
  src/main/java/.../ui/       页面和底部面板（训练、饮食、教练、统计、我的、设置、训练报告、动作指导）、
                              自绘图表（BarChartView、RangeBarView、肌群图 BodyMapView、打卡图 ActivityHeatmapView）、图片加载、App 更新（Updater）
  src/main/res/               布局、主题（values / values-night）、图标（eq_*.xml 为器材图标）
  src/main/assets/            人体肌群图的轮廓（body_paths.json，来自 MuscleMap）
backend/                    后端
  app/main.py                 HTTP 接口
  app/ai.py                   AI 教练：上下文、工具、训练规划、训练报告、热量估算、肌群分类、动作指导
  app/services.py             业务逻辑（接口和 AI 工具共用）
  app/stats.py                日 / 周 / 月 / 年统计（训练、饮食、基础代谢和热量缺口）
  app/muscles.py              动作 → 肌群
  app/equipment.py            器材目录和预设
  app/guides.py               动作指导：匹配动作、生成说明、缓存示意图
  app/data/exercise_db.json   动作数据集（free-exercise-db，公共领域）：真人示意图和英文说明
  app/data/exercises_dataset.json  动作文字数据（exercises-dataset，MIT）：器械类更全，有目标肌群
  app/db.py                   SQLite 表结构和迁移
  app/users.py                用户、口令（口令 → 数据库文件）、邀请码、用户管理命令
deploy/                     部署和发布脚本
  create-vm.sh                创建虚拟机、防火墙、静态 IP、服务账号、密钥
  deploy.sh                   发布后端
  release.sh                  发布新版本 App
  user.sh                     生成邀请码、管理用户
  server/                     服务器上的安装脚本、systemd 服务、密钥读取、备份
tools/
  gen_equipment_icons.py      生成器材图标
  update_exercise_db.py       更新动作数据集（free-exercise-db）
  update_exercises_dataset.py 更新动作文字数据（exercises-dataset）
  gen_body_paths.py           生成人体肌群图的轮廓（MuscleMap）
docs/screenshots/           README 截图
```

## 本地开发

开发协作默认采用 **GPT 指导、审查与验证，Claude Code 实现**，复用双方订阅登录。参见 [双模型工作流](docs/ai/README.md)、[自动调度与恢复](docs/ai/automation.md) 和 [五小时额度安排](docs/ai/budget.md)。

**后端**

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env    # 填入 OPENAI_API_KEY 和 EVOLVE_TOKEN
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

数据默认存在 `backend/evolve.db`（用 `EVOLVE_DB` 修改路径），动作示意图缓存在同一目录的 `exercise_images/`。没有设置 `EVOLVE_TOKEN` 也没有其他用户时不校验口令。

其他用户的口令记在同一目录的 `users.json`（只存哈希），数据在 `users/<名字>.db`：

```bash
.venv/bin/python -m app.users add alice    # 输出 alice 的口令（只显示这一次）
.venv/bin/python -m app.users list
```

**App**

用 Android Studio 打开项目根目录，运行 `app`。

服务器地址不写在代码里，打包时读取项目根目录的 `server.properties`（不提交到 git）：

```
# 正式包内置的服务器，必须是 https；没有设置时打正式包会直接报错
evolve.serverUrl=https://<服务器地址>
# 可选：调试包用的服务器和口令。不填时用 serverUrl，再没有就是 http://10.0.2.2:8000
evolve.debugServerUrl=http://10.0.2.2:8000
evolve.debugToken=<本地后端的口令>
```

| | 调试包（debug） | 正式包（release） |
|---|---|---|
| 服务器 | `debugServerUrl` → `serverUrl` → `10.0.2.2:8000` | `serverUrl` |
| 口令 | 内置 `debugToken`，方便调试 | **不内置**，第一次打开时让用户填自己的口令 |
| 明文 HTTP | 允许（连本地后端） | 禁止 |

- **本地调试**：模拟器访问电脑用 `http://10.0.2.2:8000`，真机用电脑的局域网 IP；也可以在 App 的「设置 → 服务器」里临时修改。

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

**用户**

你自己用 `evolve-token` 这个口令，数据是原来的 `evolve.db`。邀请朋友用邀请码：

```bash
./deploy/user.sh invite 7 5     # 生成邀请码：7 天内有效、最多 5 人用（默认 7 天、10 人）
./deploy/user.sh invites        # 所有邀请码和使用情况
./deploy/user.sh revoke K7P2-9XQM   # 提前作废（已经加入的人不受影响）
./deploy/user.sh list           # 所有用户：编号、名字、今天的 AI 次数、用哪个邀请码加入的
```

- **朋友那边**：首次打开在欢迎页选「邀请码加入」，填写邀请码和名字，服务器自动建账号，口令直接存进 App。已经在使用 App 时，也可以从「设置 → 用邀请码加入」进入。邀请码不分大小写，横杠可以不写。
- **防猜码**：邀请码 8 位（约 40 bit），10 分钟内失败 20 次就暂停接受加入请求。
- **重装 / 换手机**：口令不随备份迁移，丢了就用 `./deploy/user.sh rotate <编号>` 换一个新口令发给他，填进「访问口令」即可，数据还在。
- **不用邀请码**：`./deploy/user.sh add <编号>` 直接建用户并输出口令；`remove <编号>` 删除账号（数据文件保留在服务器上）。

加人、换口令不用重启后端。所有人共用一个 OpenAI Key，费用算在你这边。

- **每日上限**：每个用户（包括你自己）每天最多调用 100 次 AI，到了接口返回 429，App 提示「明天再来」；开始训练时 AI 次数用完会直接按计划模板安排，照样能练。每次请求 OpenAI 算一次：一条教练消息通常 1 次，用到工具（记录、改计划）时 2–3 次。「删除数据」不会清掉计数。`./deploy/user.sh list` 可以看每个人今天用了多少次。修改上限：在服务器的 `/opt/evolve/.env` 里加 `EVOLVE_AI_DAILY_LIMIT=200`（0 表示不限）后重启。
- **口令只存在手机上**：App 把口令单独存放，不进 Google 云备份、也不随换机迁移，换手机后重新填一次。

**账号恢复与入门**

- 欢迎页把「邀请码加入」和「原账号登录」分开：邀请码创建新账号，原访问口令用于回到同一份训练、饮食和聊天数据。登录会先验证口令，验证失败时保留原会话。
- 设置里可以查看访问口令并退出账号。退出前需要确认已保存口令，也可直接复制；退出只清除本机登录状态、计时和照片草稿，不删除服务器数据。重新登录时填写原口令；丢失后由管理员为原编号重置，不能靠相同名字或邀请码找回。
- 加入成功后显示入门指南，包含保存口令、身体与训练资料、器材选择、和教练制定计划、开始今日训练的直接入口。「设置 → 查看入门指南」可以随时重看。已有用户升级时沿用原凭证，不强制重做引导。

**常用运维**

```bash
gcloud compute ssh evolve --zone us-west1-b                  # 登录服务器
sudo journalctl -u evolve -f                                 # 查看后端日志
sudo nano /opt/evolve/.env && sudo systemctl restart evolve  # 修改模型等配置
```

## 发布新版本 App

```bash
./deploy/release.sh 1.7 "这次更新了什么"
```

**脚本做的事**：
1. 自动增加 `versionCode`、修改 `versionName`，并打包正式版
2. 把安装包放进桌面 `Evolve安装包` 文件夹
3. 上传到服务器，服务器上只保留最新一个版本

**手机端**：打开 App 会提示新版本，点「更新」下载，确认安装即可。第一次更新时需要在系统设置里允许 Evolve「安装未知应用」。

- **不需要口令**：检查和下载更新不校验口令，没填口令、口令被换掉的手机也能更新。1.9 以前的安装包里内置了口令，服务器上的最新版本还是这些旧版本时，下载仍然要口令。
- **新用户安装**：把 `https://<服务器地址>/api/app/download` 和邀请码一起发给对方，手机浏览器打开就能下载安装。

**签名**：签名文件是项目根目录的 `release.jks` 和 `keystore.properties`，不提交到 git，**请自行备份**。丢失后新版本无法覆盖安装旧版本，只能卸载重装；数据都在服务器上，不会丢。

## 数据来源和工具

**动作数据集**：`backend/app/data/exercise_db.json` 来自 [free-exercise-db](https://github.com/yuhonas/free-exercise-db)（The Unlicense，公共领域）。图片不放在仓库里，服务器第一次用到时下载并缓存。更新数据集：

```bash
python3 tools/update_exercise_db.py
```

**动作文字数据**：`backend/app/data/exercises_dataset.json` 来自 [exercises-dataset](https://github.com/hasaneyldrm/exercises-dataset)，只用了文字部分（MIT，许可声明见 `backend/app/data/README.md`）。原仓库的图片和动图版权归 [Gym visual](https://gymvisual.com/)，不在 MIT 范围内，没有使用；想用动图要自己向 Gym visual 买授权（每个 $3.60，购物车满 10 个后每个 $0.9；商品编号是数据里的 `id` 加 `13`）。更新：

```bash
python3 tools/update_exercises_dataset.py
```

**人体肌群图**：轮廓来自 [MuscleMap](https://github.com/melihcolpan/MuscleMap)（MIT），转成 `app/src/main/assets/body_paths.json`，许可声明随 App 打包在 `assets/body_paths_LICENSE.txt`。界面参考了 [openGym](https://github.com/DuarteSantos8/openGym) 的肌群图和打卡图（它是 AGPL，只参考了设计，没有用它的代码）。重新生成：

```bash
python3 tools/gen_body_paths.py
```

**器材图标**：器材目录在 `backend/app/equipment.py`，每种器材对应一个线条图标 `app/src/main/res/drawable/eq_<id>.xml`，由脚本生成：

```bash
python3 tools/gen_equipment_icons.py preview.html   # 生成全部图标，并输出一个网页预览
```

## API

所有接口都在 `/api` 下，需要带上 `Authorization: Bearer <访问口令>`。

| 接口 | 说明 |
|---|---|
| `GET /today` | 当前训练（进行中的，或 16 小时内刚完成的）、周计划里今天的安排、本周每天的概览 |
| `POST /today/start` | 开始训练：已有进行中的训练就返回它，否则按周计划让 AI 安排（今天的已经练完就安排加练） |
| `GET /program` | 当前的一周计划和本周每天的实际训练 |
| `GET /sessions` · `GET/DELETE /sessions/{id}` · `POST /sessions/{id}/finish` | 训练记录；完成训练会更新力量数据、清空教练对话，并在后台估算热量、生成训练报告 |
| `POST /sessions/{id}/exercises` · `DELETE /exercises/{id}` | 添加 / 删除动作 |
| `POST /exercises/{id}/sets` · `DELETE /sets/{id}` | 记录 / 删除一组（热身和有氧记录分钟数） |
| `GET /sessions/{id}/report` · `POST /sessions/{id}/report` · `GET /reports` | 训练报告：查看、生成 / 重新生成、最近的报告 |
| `GET /exercise-guide?name=` · `GET /exercise-images/{id}/{n}` | 动作指导和真人示意图 |
| `GET /diet?date=` · `POST /meals` · `DELETE /meals/{id}` | 饮食 |
| `GET/POST/DELETE /chat/{thread}` | AI 对话；`coach` 是日常对话（每次训练完成后清空），`session-{id}` 是某次训练中的对话 |
| `GET/PUT /profile` | 身体和健康数据 |
| `GET/PUT/DELETE /strength` | 各动作 / 器械的当前工作重量 |
| `GET/PUT /equipment` | 器材目录、预设和已选器材 |
| `GET /stats?period=day\|week\|month\|year&offset=` | 训练统计、消耗热量、各肌群组数、肌群图画男体还是女体 |
| `GET /stats/activity` | 训练打卡图：近一年每个练过的日子的时长、容量、深浅档位，连续训练周数 |
| `GET /stats/diet?period=day\|week\|month\|year&offset=` | 饮食统计：摄入、营养素、基础代谢、热量缺口 |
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
| 1.6 | 一周训练计划（力量 / 有氧 / 休息日，按星期几执行、按最近几天调整）；训练跨天也算同一次，点「完成本次训练」后重置教练并生成报告；卡片计时器；通知栏常驻休息倒计时和计时控制，休息结束轻震提醒 |
| 1.7 | 通知栏倒计时改为大字显示；悬浮窗倒计时（切到其他 App 也在屏幕顶部显示剩余时间，可拖动，点一下回到 App）；休息结束提醒不再和计时通知折叠在一起挡住倒计时 |
| 1.8 | 饮食统计：统计页切换训练 / 饮食，按身体资料计算基础代谢和热量缺口；统计增加「按日」；修复让教练修改以前的饮食记录时没改成功却回复已修改 |
| 1.8.1 | 热量缺口只按天计算：日常消耗加上活动系数，多天只统计有记录的天的缺口总量，不再显示日均 |
| 1.9 | 多人使用：每人一个访问口令、数据互相独立；每人每天 AI 次数上限；正式包不再内置口令；检查更新不需要口令；口令不随手机备份 |
| 1.10 | 邀请码加入：一个邀请码可以给几个人用，按时间和人数作废 |
| 1.11 | 悬浮窗计时对齐整秒，不再跳秒；设置里加「锁屏显示计时」「后台保持计时」，解决锁屏看不到计时、切到其他 App 时悬浮窗卡住 |
| 1.12 | 统计页加训练打卡图（GitHub 同款绿色，近一年）和人体肌群图（正面 + 背面，按组数上色）；动作指导参考 exercises-dataset，器械类动作匹配更准 |
| 1.13 | 默认模型改为 gpt-6.1-sol；教练一次就能改好今天的训练（没点开始也能改，已记录的组保留），不再把昨天的训练当成今天的；通知里的计时改回系统绘制，锁屏能看到，Android 16 QPR1 起显示成实时活动（状态栏胶囊 + 锁屏顶部）；检测计时被系统冻结，在设置里说明 |
| 1.15 | AI 教练支持拍照提问，可预览、重拍、移除照片并配文字发送；发送失败保留草稿，旋转屏幕与相机期间进程重建后可继续提问；照片用于单轮分析，历史保留文字 |
| 1.16 | 修复锁屏休息提醒：使用系统闹钟通道和自动精确闹钟权限，衔接震动唤醒锁；支持连续休息、改时重设和最近一次送达诊断，休息期间系统可能显示闹钟图标 |
| 1.17 | 新增欢迎页、邀请码加入与原口令登录、可回看的入门指南和退出确认；保留服务器数据，隔离账号切换时的请求、计时与照片草稿 |

## 拍照估算饮食（1.18）

进入「饮食 → 拍照估算」，拍照或从相册选择食物照片，可补充份量和用油说明。估算得到的食物候选可逐项编辑、移除或手动添加；修改克数会重新计算营养合计。选择日期和餐次后点击「确认保存这一餐」才会入库，返回饮食页会显示对应日期。

照片与营养值仅供估算。估算接口不保存餐食、聊天或原片；服务端复用账号认证和 AI 额度。确认记餐使用独立去重接口，重复点击或保存响应丢失后的重试沿用同一次操作，避免重复记录。旧服务器不支持时会提示更新，不回退到可能重复写入的旧接口。

失败时保留当前可恢复输入；进程重建后不自动重发 AI 请求。退出前提示草稿影响，保存成功、明确离开及账号切换会清理临时照片；闲置缓存会在后续进入时按 24 小时规则清理。完整离线同步仍由 FR-1903 后续处理。验收范围见[拍照饮食验证记录](docs/verification/photo-meal.md)。
