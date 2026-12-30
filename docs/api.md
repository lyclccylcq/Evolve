# API 参考

[返回项目首页](../README.md) · [开发与部署](development.md)

以下路径均相对后端根地址。[服务入口](../backend/app/main.py) 负责公开接口、统一认证和业务路由注册。查看 [训练与统计](../backend/app/training_api.py)、[教练与对话](../backend/app/coach_api.py)、[饮食](../backend/app/nutrition_api.py) 的具体实现，或阅读 [1.29 架构说明](architecture.md)。

本地实例的 `/api/docs` 提供业务 API 的交互文档，`/docs` 提供健康检查、加入与更新接口的文档。照片接口使用手动解析的有界 JSON 请求，具体字段与限制见 [chat_photo.py](../backend/app/chat_photo.py)。

## 认证与日期

业务接口以 `/api` 为前缀，携带 `Authorization: Bearer <访问口令>`。Android 另发送 `X-Timezone: <IANA 时区>`，例如 `Asia/Shanghai`。后端按认证结果选择账号数据库，再绑定时区；旧客户端缺少时区时使用账号保存值或默认值。

`401` 表示口令无效；`400`／`422` 表示业务或输入校验失败；`409` 表示写入冲突；`429` 表示达到模型额度或加入限流；`502` 表示相关 AI 请求失败。错误应按操作结果处理，不能将失败显示为已保存。

## 无需账号口令的接口

下载和邀请页面也支持 `HEAD`，用于检查链接是否可用，不会消耗邀请名额。

| 方法与路径 | 说明 |
| --- | --- |
| `GET /health` | 服务健康状态 |
| `GET /download`、`GET /` | 统一下载页。显示公开 Android 包的版本、大小和 SHA-256，分享地址固定为当前站点的 `/download`，不带查询参数或链接片段 |
| `GET /invite` | 原邀请链接入口，直接显示同一页面。链接片段里的邀请码仅在浏览器本地显示和复制，页面不会验证或消费名额。新用户在 App 里提交加入请求 |
| `POST /api/join` | 用邀请码创建独立账号。提交 `code`、`name` 和每次安装固定的 UUIDv4 字段 `client_id` |
| `GET /api/app/latest` | 最新版本、更新说明、大小和 SHA-256 |
| `GET /api/app/download` | 下载最新 APK；versionCode 11 起的正式包可公开获取，旧的内置口令版本仍有认证限制 |

从 1.24 起，缺少 `client_id` 的旧版加入请求会收到 `426` 升级提示。前四次邀请码无效返回 `400` 和 `remaining_attempts`。第五次失败后，这个安装实例会收到 `429`，`Retry-After` 为剩余秒数。锁定持续 600 秒，期间重试不会延长时间或消耗邀请码名额。

公开下载不意味着可以读取用户数据。加入账号与恢复原账号是不同操作。

## 受保护的业务接口

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/today` · `POST /api/today/start` | 查看或开始今天的训练。优先使用单日处方，没有单独安排时沿用周计划。休息日加练和已完成后加练沿用原规则。 |
| `GET /api/program` | `program.days` 和 `week` 的处方均来自周模板。带 `month=YYYY-MM` 时，`month_activity` 按日期返回有记录的 `sessions`、`cancelled` 和可选的单日摘要 `plan`（仅名称、类型）。不还原历史模板。 |
| `GET/PUT /api/program/days/{index}` | 读取或修改每周固定安排。周一为 0，周日为 6。只写周模板，已有单日安排不变。 |
| `GET/PUT /api/days/{day}/plan` | 读取或修改指定日期（YYYY-MM-DD）的单日计划。只写当前账号该日期，取消状态独立。未安排时默认沿用周模板，无模板则 GET 返回 `type=unplanned`，可直接创建单日安排。已有训练时返回第一场未取消训练的目标及 `session_status`，禁止覆盖。 |
| `POST /api/days/{day}/plan/suggestion` | 发送 `revision` 和 `message`，教练生成一份单日草稿。确认后由客户端调用单日 PUT 保存。 |
| `POST /api/days/{day}/cancel` | 明确取消当天安排 |
| `GET /api/sessions` · `GET/DELETE /api/sessions/{id}` | 查看或删除训练记录 |
| `POST /api/sessions/{id}/finish` | 完成训练，保存实际表现并安排后台生成教练点评 |
| `POST /api/sessions/{id}/exercises` · `DELETE /api/exercises/{id}` | 添加或删除动作 |
| `POST /api/exercises/{id}/sets` · `DELETE /api/sets/{id}` | 记录或删除一组，按动作类型记录次数或时长 |
| `GET/POST /api/sessions/{id}/report` · `GET /api/reports` | 查看、生成或重新生成训练报告 |
| `GET /api/sessions/{id}/review` · `GET /api/review/week` | 实际表现、规则判定与周复盘事实 |
| `GET /api/exercise-guide?name=` · `GET /api/exercise-images/{id}/{n}` | 动作指导与示意图 |
| `GET /api/diet?date=` · `POST /api/meals` · `DELETE /api/meals/{id}` | 饮食记录与按日汇总；旧记餐接口保留兼容 |
| `POST /api/diet/photo/estimate` | 只读照片估算，返回可编辑食物候选，不保存餐食或聊天 |
| `POST /api/meals/confirm` | 带明确日期和操作标识的确认记餐，支持同次操作去重 |
| `GET/POST/DELETE /api/chat/{thread}` | 教练文字对话与历史 |
| `POST /api/chat/{thread}/photo` | 教练单轮照片提问 |
| `GET/PUT /api/profile` | 身体与训练资料 |
| `GET /api/personal` · `PUT /api/personal/name` | 查看个人主页或用 `{"name":"新名字"}` 修改当前账号显示名 |
| `POST /api/personal/check-in` | 发送 `{}` 签到，按账号当地日期去重 |
| `PUT /api/personal/appearance` | 每次提交一个内置 `avatar_id` 或一个 `title_id`。未解锁或未知称号返回 400 |
| `GET/PUT/DELETE /api/strength` | 力量表现与下次目标 |
| `GET/PUT /api/equipment` | 器材目录、预设与已选器材 |
| `GET /api/stats` · `GET /api/stats/activity` | 按日／周／月／年统计与近一年打卡 |
| `GET /api/stats/diet` | 摄入、营养素与热量缺口 |
| `DELETE /api/data/{scope}` | 删除指定类别的数据；不等同于退出账号 |

单日和周计划分别 GET 获取各自的 `revision` 与 `day`，PUT 提交同一范围的 `revision` 与修改后的完整 `day`。版本过期或当天已有训练时返回 409。每个 `day` 包含 `name`、`type`、`focus` 和有序的 `exercises`。在文字对话中，教练使用 `set_day_plan(date, day)` 单独调整日期，只有明确要求每周变更才使用 `update_program_day(day_index, day)`。两种写入不能混在同一批执行。

`thread` 常用值为 `coach` 或 `session-{id}`。统计接口的 `period` 可取 `day`、`week`、`month`、`year`，`offset` 为相对周期。这里只登记接口分组，不替代完整请求及返回结构。

## 个人称号（1.35）

个人主页、签到、改名和外观保存均返回同一结构的账号快照。每个账号一次佩戴一个称号。

- `titles` 保留原签到系列，以累计 `total_days` 对照每项的 `days`。初始称号为 `rookie`。断签不扣天数。
- `weight_titles` 按 `kg` 从低到高排列，门槛为 1、5、10、50、100、500、1000 吨。`total_weight_kg` 汇总当前账号全部历史中每个已记录组的重量乘次数，保留两位小数。进行中和已完成的记录均计入，跳过已取消训练、拉伸及重量或次数非正的组。
- 读取 `equipped_title_id` 获取实际佩戴项。未手选时默认 `auto_weight=true`，随总重量佩戴最高已解锁的重量称号，首档之前佩戴初始称号。
- 提交 `{"title_id":"weight_1t"}` 等已解锁的称号即可固定佩戴，原有手选签到称号继续有效。`pinned_title_id` 保存手选项，自动模式下为 `null`。删改记录导致手选项不再达标时暂用最高可用重量称号或初始称号，恢复达标后继续佩戴原选择。提交 `{"title_id":"auto_weight"}` 恢复自动模式。资格和写入在同一事务中确认。
- 为兼容旧客户端，响应的 `title_id` 始终对应 `titles` 中的签到称号，佩戴重量称号时该兼容字段为 `rookie`。新版客户端连接旧服务器时只展示原签到列表，按 `title_id` 读取当前称号。

## BMI、部位称号与榜单（1.36）

`GET /api/personal` 和原个人资料外观写入的快照新增 `title_series`。各组有 `id/name/metric/goal/rule` 和 `titles`，部位组另有 `progress`。组内称号使用 `id/name/condition/available`。新版读取 `active_title_id` 作为实际佩戴项。旧客户端沿用 `equipped_title_id` 或 `title_id`，佩戴新系列时看到兼容称号。所有资格在佩戴事务中复核，自动升级仅作用于重量系列。

- BMI 系列取登记的体重（kg）除以当前身高（m）的平方。18–64 岁一般成人中，BMI ≥ 28 可选大胃袋，24 至不足 28 可选小胃袋，18.5 至不足 24 可选薄肌小子。在最后一个区间内有相隔至少 30 天的两条测量，且期间没有越界记录，还可选薄肌教父。未满 18 岁、65 岁及以上、缺资料或低于参考范围时不提供该系列。历史比较使用当前身高，不对未测量的日期做推断。
- 区间参考[国家卫生健康委《体重管理指导原则（2024 年版）》](https://www.nhc.gov.cn/wjw/ylyjs/202412/b3d40e0141834897808ce6c9dce76a60/files/1736390749000_59785.pdf#page=2)。适用年龄限制、昵称和 30 天记录条件为产品设计。BMI 不能区分肌肉和脂肪，称号没有诊断意义。[CDC 对 BMI 局限性的说明](https://www.cdc.gov/bmi/faq/)。
- 背部、上肢（胸肩臂）、腰腹和下肢（臀腿）分别按 1、20、80、200、500 组解锁。只累计有有效记录的力量和核心组，自重计入。每组只算一个主要部位。核心动作按腰腹归类，其他动作优先采用已有肌群分类，缺少时使用本地动作规则。跳过未识别、已取消、热身、有氧、拉伸。打开称号馆或榜单不请求模型。
- `GET /api/leaderboard` 每行增加 `title`，返回当前佩戴的内置名称。各期使用相同的当前称号，排行算法不变。榜单通过只读连接计算，不读取其他账号的身体资料和体重历史。BMI 称号在客户端再次确认后公开，身体更新导致资格失效时立即摘下，不自动披露新分档。

## 计划版本与撤销（1.38）

- 登录后请求 `GET /api/program/history`，按保存顺序从新到旧返回当前账号最多 10 次有效变更。每项包含 `revision`、设备时区的 `time`、`source`、`label`、`details` 和 `creates_week`。版本号只用于该账号的计划回退。
- `POST /api/program/undo` 只提交最新项的 `{"revision":"…"}`。成功返回 `changed` 和 `message`。空栈、重复提交、版本过期、单日已开始时返回 409。恢复与当前器材或时长冲突时拒绝整批回退。旧版复评沿用原入口和校验规则。
- 教练一次写入多天只产生一个版本。只恢复被修改的周模板和单日安排，不动训练记录、取消状态、饮食与个人资料。删除计划时清除对应快照。
- 明确发送「恢复原计划」「撤销上一次计划修改」时直接执行，无需模型或额度。首次创建周计划需在训练页确认撤销。没有旧版本时不推测历史内容，重复发送同一撤销指令不会连续回退。
- 公开下载 `GET /api/app/download` 支持 `Range: bytes=<offset>-`。续传前校验 206 和 `Content-Range`，收到 200 则从头写入。安装前核对完整大小和 SHA-256。

## 计划模式与复测（1.36）

`PUT /api/profile` 沿用字符串资料。提交 `plan_mode` 时同时指定 `plan_weeks`（1 至 104 周）与 `plan_target_kg`，年龄、身高、当前体重可预先登记或同时提交。原自由文本 `goal` 保留为补充。清空 `plan_mode` 结束目标并保留记录和周计划。

| 目标 | 示例 |
| --- | --- |
| 减脂 | `{"plan_mode":"fat_loss","plan_weeks":"16","plan_target_kg":"72"}` |
| 增强力量 | `{"plan_mode":"strength","plan_weeks":"12","plan_exercise":"杠铃卧推","plan_target_kg":"60","plan_reps":"5"}` |

减脂目标须低于当前体重，目标 BMI 至少为 18.5。应用限制平均每周减重不超过 1 kg，仅供 18–64 岁一般成人设置，不代替个体评估。[体重管理资料中的速度说明](https://www.nhc.gov.cn/cms-search/downFiles/cbd48e38de3d4b8bb3e2093c9fbd43a5.pdf#page=12)。力量目标用同名动作记录同时核对负重与次数，自重负重填 0。目标重量不直接作为处方重量。

服务端按账号本地日期生成 `plan_started/plan_deadline/plan_start_kg`。周期内重复保存相同目标、只更新体重或编辑其他资料都不重置周期。个人快照 `goal_plan` 返回当前目标、进度、截止日、复核设置、上次体重日期和下次复测日期。`GET /api/today` 的 `goal_reminder` 提供到期提醒。按最后一次有效登记后 30 天计算，在 App 内提示。只提交 `{"weight_kg":"79"}` 可登记或确认同样体重，同一天仅保留一条。

首次制定由用户显式发起教练对话，使用已有计划校验和保存回读。已有周计划时，资料变更沿用账号的复核设置。开启后按最新身体、体重、训练进度和目标判断保留或调整，关闭后可手动复核。目标达成、过期或需要重新评估时不自动采用候选。

## 训练榜单与徽章（1.37）

- 每个榜单成员增加 `avatar_id` 和 `title_id`，均为已公开的内置选项，佩戴名称仍由 `title` 返回。缺失或非法的头像使用默认像素头像。未公开的身体指标、其他备选称号、AI 设置均不读取。所有周期展示当前佩戴项。外观等级只用于展示，不改变佩戴资格。BMI 系列不按区间划分等级。
- 顶层 `previous_rank` 为当前用户在上一个自然周期的名次。按请求账号时区、当前参与账号和相同计分规则计算。任一期本人没有有效训练组时为 `null`。同名成员互不影响，不返回其他账号的历史数据。
- 排名口径不变。按是否记录训练组分开显示，自重组仍出现在训练名单。前三名中的正容量成绩使用领奖台，出现并列时使用同级奖牌列表。按相邻不同名次算实际差额。成员详情可点开查看。
- 头像、徽章编号和上期名次为可选字段。旧服务器未返回时，新客户端保留文字、默认头像和本期排名，不猜测上期表现。

## DeepSeek 官方配置示例（1.37）

在「AI 教练设置」中点「DeepSeek 配置示例」并选择「填入示例」。根地址为 `https://api.deepseek.com`，接口用 Chat Completions，模型为 `deepseek-flash`，默认关闭图片。请填写本人在对应服务申请的 Key。更换地址时不可使用旧地址保存的密钥。仅填入示例不会发出请求或更改现有服务。[官方接入说明](https://api-docs.deepseek.com/zh-cn/)

- 「测试连接」仅验证无副作用的工具调用。打开图片开关后还会发送一张合成测试图，图片请求被接受不代表识别结果准确。两种测试都可能计费。只在「测试并保存」通过后才切换配置。弹窗区分通过、保存成功、拒绝和写入结果待核对。后两者只使用本地错误分类和固定提示。
- [DeepSeek 的 Chat Completions](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/) 默认开启思考时不能强制指定工具。仅对官方根域名的工具请求发送 `thinking.type=disabled`，覆盖连接测试、教练决策、读工具、计划修正与复核。[Responses 接口](https://api-docs.deepseek.com/zh-cn/guides/responses_api/) 的工具请求使用 `reasoning.effort=none`。不向该主机请求加密推理项，不依赖并行开关。应用原有工具校验与写入核对保留。
- 其他服务或代理不会按模型名自动切换协议、地址或思考参数。请使用实际支持指定函数和多轮工具调用的兼容服务。照片另需[模型图像能力](https://api-docs.deepseek.com/zh-cn/guides/vision/)。测试不会验证个人账号额度是否足够执行整套训练计划。

## 教练与 AI 配置的错误提示

客户端优先识别固定的 `diagnosis`，缺少时兼容 `code`。原有错误状态和 `detail` 保持可读。AI 连接测试、配置保存、文字和照片使用相同分类。错误详情里的等待时间是手机发起请求到收到结果的总时间，不能推断模型耗时。复制按钮只复制固定错误码。

| 识别依据 | 含义和处理 |
| --- | --- |
| HTTP 401 或 403 | 检查 Evolve 登录口令与访问权限 |
| `ai_credentials_rejected`、`ai_invalid_provider_config` | 到 AI 设置核对密钥权限、模型和接口类型 |
| `ai_connect_timeout`、`ai_write_timeout`、`ai_connection_failed` | 检查 Evolve 到 AI 服务的连接 |
| `ai_timeout` | 规定时间内没有取得 AI 回复，原因可能包含生成、排队和网络等待 |
| `ai_rate_limited`、`ai_input_too_long` | 核对服务商额度或缩短输入 |
| `evolve_daily_limit`、`ai_test_rate_limited` | Evolve 每日额度或配置测试频率限制 |
| `coach_server_error`、`ai_storage_unavailable` | Evolve 处理或配置存储出错，联系维护者 |
| 无明确来源的 502、504 或手机读取超时 | 来源待确认，先核对结果，避免重复发送 |

HTTP 200 时仍检查 `execution_status`、`actions[].reason_code`、`changed` 和 `uncertain`。训练时长、器材等限制由具体步骤说明。自动修正遇到超时、额度或冲突时，顶层 `diagnosis` 补充本次中断原因，原计划的拒绝原因仍在回执中。部分完成和保存结果不确定时，先核对已保存内容。客户端不展示原始异常、代理响应或未经识别的错误码。

## 教练对话的实时进度

1.35 的客户端把 `model` 显示为“正在等待教练回复”，把 `answer` 显示为“教练正在回复”。阶段取决于实际请求路径，校验与自动修正仍显示当前步骤和轮次。

从 1.34 起，文字和照片两个教练 POST 可以发送 `Accept: text/event-stream`。请求体、鉴权、账号和时区绑定不变。未指定该请求头时仍返回原有 JSON。旧服务返回 JSON 时新版客户端直接读取结果，无须重新发送。

认证、输入及照片校验失败仍直接返回 HTTP 错误。流开始后，每个事件由一行 `data: ` 加 JSON 和一个空行组成。每条请求使用独立连接内的事件序列，无须轮询。阶段事件只包含固定阶段名以及修正时的次数，不包含原始问题、草稿、照片、模型推理或密钥。

| 事件 | 内容 |
| --- | --- |
| `type=progress` | `stage` 为 `prepare`、`model`、`answer`、`lookup`、`recheck`、`photo`、`validate`、`repair`、`validate_repair`、`execute` 或 `history`。两个修正阶段还带从 1 开始的 `attempt` 与本次上限 `limit` |
| `type=result` | `reply` 是原版完整 JSON 回复对象，包含实际保存状态和回执 |
| `type=error` | `status`、`code` 与可选的 `diagnosis` 沿用原有错误分类，省略异常文本 |

流正常结束前只发送一个结果或错误。流的 HTTP 200 仅表示连接已建立。中断或缺少终态时先核对最新记录，客户端不重发。手机总等待时间从点击发送算起，本步时间从收到阶段通知算起，可能包含网络和排队时间。阶段通知不写入历史，也不额外调用模型。

## 教练对话的等待与重试

「测试连接」只验证模型能否按要求调用测试函数，不会执行训练工具。教练对话收到普通 JSON 回复或流式结果后，保存状态需看 `execution_status`。例如模型给出了计划，但实际时长超过可用时间时，整轮可能为 `failed` 或 `partial`。

新回复在 `reply` 中列出失败步骤、原因、建议、跳过的步骤和已经核对的结果。历史记录保留这份回复。每个 `actions` 元素仍有原来的 `status`、`detail`、`changed` 和 `uncertain`。失败时可附带 `reason_code` 和 `suggestion`，被跳过的步骤用 `blocked_by` 指向前一步的 `id`。例如 `duration_limit` 表示时长超限，`target_blocked` 表示前面修改同一目标的步骤尚未成功。

聊天修改训练计划时，后端在写入前检查草稿。一次只涉及整周制定、不同星期的固定安排或不同日期的单日计划时，教练可根据时长、器材、动作数量或拉伸格式等校验结果集中修正，最多两次。首轮仍不合格时，第二轮只发送未通过日期的最新草稿和最新原因。整批通过后直接保存，第二次仍有问题就停止并说明原因。正常方案不增加调用。修正调用使用当前账号的模型和额度，共用原来的 150 秒时限。单日草稿预览仍需用户保存。

修正只允许提交出错日期的动作清单。服务器保持原工具、日期、星期、训练类型及合格日期，校验整批修正后按原流程执行和核对。修正后的步骤会附带 `repair_reasons` 原因码列表。实际保存结果仍以步骤的 `status`、`changed` 和 `uncertain` 为准。明确要求无法兼顾、模型未给出合法修正、额度用尽或发现计划已过期时，保留原因并停止本次修正。记录、删除、开始训练和混合指令不走自动修正。

明确的规则冲突不再按原参数重试。临时故障且确认没有写入时，服务器最多重试一次该工具。出现 `uncertain` 时请先核对记录，避免重复提交。日志仅记录工具名、步骤序号、状态、是否观察到变化及固定原因码。

一次文字提问的计划判断、只读查询、回答和复核共用 150 秒的模型处理时间。照片提问使用同样的上限。连接 AI 服务最多等 15 秒，每次读取最多使用剩余时间。网络分段传输可能使实际耗时更长，服务端会在收到结果后和执行修改前检查时间，丢弃迟到的计划。Android 仍等待 180 秒。

首次规划超时沿用 HTTP 502 和 `ai_connection_failed`。客户端显示 `detail` 中的具体原因。收到明确的长度错误时才提示精简内容。普通文字不按字数截断，仍受请求体大小和个人模型上下文限制。失败的模型调用计入原有调用额度，服务端不自动重发。首次规划失败不写历史。若仅修正失败，会保存原问题及说明未保存计划的回复。若手机中途断网，重发修改指令前请先核对目标记录。

## 拉伸、场地和教练点评（1.28）

单日、固定星期、周计划和新训练把练后拉伸排在动作末尾。kind 为 stretch，每项 sets 为 1，reps 为整分钟字符串（如 2分钟），weight 与 rest_sec 为 0。notes 可写做法和换边时间。每天最多 14 个常规动作，含拉伸最多 17 个。缺少拉伸时按训练部位补齐约 5 分钟的具体动作。休息日和未安排日期不补，已开始的训练保留原快照。

单日及固定星期详情的 estimated_minutes 已含拉伸，stretch_minutes 表示各项拉伸目标分钟数之和。记录动作时用 reps 传实际分钟数（1 至 120）。计入用时，不计组数、力量、容量或肌群。旧版 planned_stretch_minutes 在有拉伸动作时为 0。完成接口仍接受旧版 stretch_minutes（0 至 120），有分项记录时优先用分项，避免重复统计。

单日详情的 equipment_conflicts 列出当天缺器材的动作。能按同类动作完整替换时，equipment_suggestion 给出仅供确认的单日草稿。场地备注、当前器材或时长变化会令原单日草稿版本失效。GET /api/today 分开返回当天的 equipment_conflicts 和整周的 plan_conflicts。新版客户端开练时回传 plan_revision，若页面加载后安排变化则返回 409，已有进行中训练仍直接返回。周建议按既有确认或自动采用设置处理，规则补出的替换方案总是先请求确认。

训练报告 `content` 区分模型给出的「AI 复核」、组次的「记录核对」和规则进阶。展开 `details` 可查看复核时间、依据、实际记录和采用结果。服务器通过账号配置的模型接口完成复核，手机不直接请求模型。普通读取不触发模型调用。手动重新生成会消耗模型额度。

新版复核成功时 `review.ai_review` 包含 `completed_at`（带时区偏移的复核时间）、`reason`（模型依据）和 `weight_reviews`（逐项重量判断，无相关动作时为空数组）。每项含 `exercise`、`verdict`（`keep`、`adjust`、`insufficient`）与 `reason`。模型依据和时间不会随结果复用、确认或撤销而改变。实际采用情况仍以 `review.decision` 及操作回执为准。

旧版、排队和失败任务的 `ai_review` 为空，旧服务可能省略该字段。旧版简报保留历史内容并提示可以重新生成，涉及重量偏差或跟进的旧建议须重新复评才可确认。`pending` 和 `failed` 不返回上次结论和详情。失败时显示「AI 复核未完成」和已有的组次核对，支持重试。

实际工作组比固定计划目标高或低至少 10 kg 时，训练报告和 `POST /api/coach/review` 沿用[复核与确认流程](verification/coach-plan-review.md)。`confirmation_required` 仅代表建议，`can_apply` 为真时可确认。以确认后的 `adjusted` 回执为准。`GET /api/days/{day}/plan` 对今天和将来沿用周模板的日期展示已生效的下次目标。单日覆盖、已有训练的快照和固定星期的模板编辑各自保留原有优先级。

用户在计划复核里确认固定处方的重量变化后，下次相同安排有组记录并完成训练时，`GET /api/sessions/{session_id}/report` 的 `content` 和 `details` 自动对照新目标。复核对象的 `weight_followups` 数组包含动作、确认日期、原重量、新目标、组次、复核日期、达标组数、最低工作重量和最高 RPE。没有匹配时为空数组，旧服务可能缺省该字段。结果 `met` 表示达标，`hard` 表示达标但用力程度高，`below` 表示未全部达标，`incomplete` 表示证据不足。跟进结果不授权改动计划。

## 照片估算与确认边界

估算返回食物名称、参考克数和每 100g 营养，客户端先供用户修正，再计算当前份量合计。确认接口要求 `date` 与 `request_id`；同账号内相同操作标识和相同内容的重试返回原记录。复用标识却更改内容，或删除后重放原操作，会返回冲突。

不同的用户操作使用不同标识，不因餐食相似就合并。旧服务器不支持确认接口时，新客户端提示升级，不回退旧 `/api/meals` 写入。1.39 的记组和手动记餐同样支持操作标识。完整离线同步仍属后续需求。

照片大小、方向、元数据清理、候选营养校验和恢复范围见[照片饮食验收](verification/photo-meal.md)；教练数据修改机制见[教练执行核对](verification/coach-execution.md)。

## 1.39 教练队列

所有路径相对于 /api，均要求登录。客户端为一次操作生成 16 至 64 位字母、数字、下划线或短横线组成的 Request-Id 请求头。超时重发时复用相同标识和内容，返回同一回执。相同标识的内容变更返回 409。旧版同步及事件流接口仍可用。

| 方法与路径 | 语义 |
| --- | --- |
| POST /chat/{thread}/tasks | 发送 message，最多 4000 字。服务接单后返回任务，完成状态以回执为准。 |
| POST /chat/{thread}/tasks/photo | 沿用照片提问的校验和大小限制。重启后不重放照片。 |
| GET /ai/tasks?thread=coach | 取该会话待处理项及最近 30 项结果，日常会话按当天查询。省略 thread 查看本人各会话。 |
| GET /ai/tasks/{key} | 查看本账号任务、阶段、累计毫秒数、顺位和回执。其他账号同路径不可见。 |
| POST /ai/tasks/{key}/{action} | cancel 取消排队或暂停项，resume 确认继续暂停项，retry 为当天确定未写入的文字失败项生成新任务，重试时提交新的 Request-Id。 |

任务经历 queued、running 和 done。paused 表示可能依赖未完成的前序，需确认后继续。failed、partial、interrupted 和 cancelled 分别表示未完成、部分完成、结果待核对和取消。结果不明、已部分写入或需要重新选择照片时不提供直接重试。模型处理失败时按 code 与 result 判断。日志仅记时长和状态。

手动 POST /exercises/{id}/sets 和 POST /meals 均在 JSON 正文携带 request_id。App 为新操作分配新标识，网络重试复用原值。1.38 不传标识仍可使用。

部署为单个 Uvicorn 服务进程，同一数据目录仅允许一个调度器。`EVOLVE_AI_CONCURRENCY` 默认 8，保留显式设置（1–32）。后台报告、复评与统计补全合计最多占其中 1 个名额。每账号同一时间只执行一项，另可等待 5 项交互任务，文字任务排队上限 15 分钟，模型处理沿用 150 秒预算。未知动作先计入其他组，后台补全后供后续请求使用。

照片接口共用 8 个上传处理名额，逐张解码。模型队列中等待和执行的照片合计最多 50 张，超额返回 `queue_full`。连接测试和保存前的探测独立限为 2 个并发，含等待最多 8 个，超额返回 HTTP 429 和 `ai_test_rate_limited`。查榜复用最多 5 秒的公开汇总，按账号库变更、日期范围与昵称更新，每次重新计算名次和本人标记。任务轮转、重启和验收见[并发与队列核对](verification/ai-queue.md)。
