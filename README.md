# Evolve

个人健身 App：记录训练（动作 / 重量 / 组数）和饮食，训练规划和调整全部由 AI 教练完成。

```
app/       Android 客户端（Java + XML，Retrofit）
backend/   后端（Python FastAPI + SQLite + OpenAI function calling）
```

## 工作方式

1. **制定规划**：在「教练」页告诉 AI 你的目标、经验、每周训练天数、器械、伤病。AI 调用 `set_program` 生成一个循环规划（例如 推 / 拉 / 腿），也会用 `set_diet_plan` 制定饮食计划。
2. **每天训练**：在「训练」页点「按规划开始今天的训练」。后端取规划中的下一天，连同这些动作的历史表现交给 AI，由 AI 按渐进超负荷原则定出今天的具体重量（AI 不可用时直接用规划模板）。
3. **训练中**：每做完一组点「记一组」，会自动开始组间休息倒计时。点「和教练沟通」说出你的情况（累、疼、器械被占、时间不够），AI 会直接修改今天的训练；也可以直接说“卧推 80kg 做了 8 个”，让 AI 帮你记录。
4. **饮食**：手动记录一餐，或者直接告诉教练你吃了什么，由 AI 估算热量和营养素后记录。

每次对话时，后端都会把当前的完整状态（资料、规划、当天训练、最近训练、饮食）发给 AI，所以 AI 永远基于最新数据做决定。

## 启动后端

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env   # 填入 OPENAI_API_KEY 和 EVOLVE_TOKEN
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

- 数据存在 `backend/evolve.db`（可以用 `EVOLVE_DB` 修改路径），备份时复制这个文件即可。
- `OPENAI_MODEL` 用来换模型；`OPENAI_BASE_URL` 可以指向任何兼容 OpenAI 协议的服务。
- 部署到公网时一定要设置 `EVOLVE_TOKEN`，并且最好放在 HTTPS 反向代理后面。

## 部署到 Google Cloud

使用 Compute Engine 的 e2-micro 虚拟机（美国区免费档）+ Caddy 自动 HTTPS。数据库是虚拟机磁盘上的 SQLite，每天自动备份一次，保留 14 天。

```bash
gcloud auth login                         # 首次：登录并选择项目
gcloud config set project <项目ID>
./deploy/create-vm.sh                     # 首次：创建虚拟机、防火墙、静态 IP，询问 OpenAI API Key 存进 Secret Manager
./deploy/deploy.sh                        # 发布；之后每次更新也用它
```

部署完成后会打印出服务器地址（`https://<IP>.sslip.io`）。把地址和口令写进项目根目录的 `server.properties`（不提交到 git），打包时会内置到 App 里：

```
evolve.serverUrl=https://<IP>.sslip.io
evolve.token=<访问口令>
```

可以用环境变量 `EVOLVE_VM`、`EVOLVE_ZONE` 修改虚拟机名称和可用区，用 `EVOLVE_DOMAIN` 绑定自己的域名。

### 密钥

OpenAI API Key 和访问口令存放在 Google Secret Manager（`evolve-openai-api-key`、`evolve-token`），服务器上的 `.env` 只有模型名等不敏感的配置。
后端启动时由 `deploy/server/fetch_secrets.py` 读取密钥，只放进进程的环境变量，不写到磁盘上。
虚拟机使用专用服务账号 `evolve-vm`，它只有读取这两个密钥的权限。

```bash
gcloud secrets versions access latest --secret evolve-token          # 查看访问口令
printf '%s' '新的key' | gcloud secrets versions add evolve-openai-api-key --data-file=-   # 更换 OpenAI key
gcloud compute ssh evolve --zone us-west1-b --command "sudo systemctl restart evolve"    # 重启后生效
```

### 常用运维命令

```bash
gcloud compute ssh evolve --zone us-west1-b                  # 登录服务器
sudo journalctl -u evolve -f                                 # 查看后端日志
sudo nano /opt/evolve/.env && sudo systemctl restart evolve  # 修改模型等配置
```

## 运行 App

用 Android Studio 打开项目根目录，然后运行 `app`。首次启动会进入「服务器设置」：

- 模拟器：`http://10.0.2.2:8000`
- 真机（和电脑在同一 Wi-Fi 下）：`http://<电脑局域网 IP>:8000`
- 口令：填 `.env` 里的 `EVOLVE_TOKEN`

## 打包正式版

```bash
./gradlew :app:assembleRelease    # 输出 app/build/outputs/apk/release/app-release.apk
```

### 发布新版本（App 内自动更新）

```bash
./deploy/release.sh 1.2 "这次更新了什么"
```

脚本会自动增加 `versionCode`、修改 `versionName`、打包，把安装包放进桌面 `Evolve安装包` 文件夹，并上传到服务器（服务器上只保留最新一个版本）。
手机上打开 Evolve 会提示新版本，点「更新」下载，再确认安装即可；装好后下载的安装包会自动删除。第一次更新时需要在系统设置里允许 Evolve「安装未知应用」。

签名用项目根目录下的 `release.jks` 和 `keystore.properties`。这两个文件不会提交到 git，**请自行备份**：如果丢失，新版本就无法覆盖安装旧版本，只能卸载重装（数据都在服务器上，不会丢）。发新版本前记得在 `app/build.gradle.kts` 里增加 `versionCode` 并修改 `versionName`。

## 器材图标

器材目录在 `backend/app/equipment.py`，每种器材对应一个线条图标 `app/src/main/res/drawable/eq_<id>.xml`。
图标由脚本生成，修改或新增器材后运行：

```bash
python3 tools/gen_equipment_icons.py preview.html   # 同时生成一个网页预览
```

## API 一览

所有接口都在 `/api` 下，需要带上 `Authorization: Bearer <EVOLVE_TOKEN>`。

| 接口 | 说明 |
|---|---|
| `GET /today` | 今天的训练和下一个训练日 |
| `POST /today/start` | AI 按规划生成今天的训练 |
| `GET /program` | 当前的循环规划 |
| `GET /sessions` · `GET/DELETE /sessions/{id}` · `POST /sessions/{id}/finish` | 训练记录 |
| `POST /exercises/{id}/sets` · `DELETE /sets/{id}` | 记录 / 删除一组 |
| `GET /diet?date=` · `POST /meals` · `DELETE /meals/{id}` | 饮食 |
| `GET/POST/DELETE /chat/{thread}` | AI 对话；`coach` 是日常对话，`session-{id}` 是某次训练中的对话 |
| `GET/PUT /profile` | 身体和健康数据 |
| `GET/PUT/DELETE /strength` | 各动作 / 器械的当前工作重量，完成训练后自动更新 |
| `GET/PUT /equipment` | 器材目录和已选器材 |
| `GET /stats?period=week\|month\|year&offset=` | 统计、AI 估算的消耗热量、各肌群组数 |
| `GET /app/latest` · `GET /app/download` | App 最新版本信息和安装包下载 |
| `DELETE /data/{scope}` | 删除数据（sessions / meals / chat / plans / strength / profile / all） |
