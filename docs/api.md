# API 参考

[返回项目首页](../README.md) · [开发与部署](development.md)

以下路径均相对后端根地址。接口实现以 [backend/app/main.py](../backend/app/main.py) 为准；本地实例的 `/api/docs` 提供挂载 API 的交互文档，`/docs` 提供外层健康检查、加入与更新接口的文档。照片接口使用手动解析的有界 JSON 请求，具体字段与限制另见 [chat_photo.py](../backend/app/chat_photo.py)。

## 认证与日期

业务接口以 `/api` 为前缀，携带 `Authorization: Bearer <访问口令>`。Android 另发送 `X-Timezone: <IANA 时区>`，例如 `Asia/Shanghai`。后端按认证结果选择账号数据库，再绑定时区；旧客户端缺少时区时使用账号保存值或默认值。

`401` 表示口令无效；`400`／`422` 表示业务或输入校验失败；`409` 表示写入冲突；`429` 表示达到模型额度或加入限流；`502` 表示相关 AI 请求失败。错误应按操作结果处理，不能将失败显示为已保存。

## 无需账号口令的接口

| 方法与路径 | 说明 |
| --- | --- |
| `GET /health` | 服务健康状态 |
| `POST /api/join` | 用邀请码创建独立账号。提交 `code`、`name` 和每次安装固定的 UUIDv4 字段 `client_id` |
| `GET /api/app/latest` | 最新版本、更新说明、大小和 SHA-256 |
| `GET /api/app/download` | 下载最新 APK；versionCode 11 起的正式包可公开获取，旧的内置口令版本仍有认证限制 |

从 1.24 起，缺少 `client_id` 的旧版加入请求会收到 `426` 升级提示。前四次邀请码无效返回 `400` 和 `remaining_attempts`。第五次失败后，这个安装实例会收到 `429`，`Retry-After` 为剩余秒数。锁定持续 600 秒，期间重试不会延长时间或消耗邀请码名额。

公开下载不意味着可以读取用户数据。加入账号与恢复原账号是不同操作。

## 受保护的业务接口

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/today` · `POST /api/today/start` | 查看或开始当次训练；开始沿用周计划，不重新调用模型编排 |
| `GET /api/program` | 当前周计划与本周实际训练。可选参数 `month=YYYY-MM` 在有计划时增加 `month_activity`，按日期提供当月有训练或取消记录的条目，包含 `sessions`（标题和状态）与 `cancelled`。按当前周计划展示其余安排，不还原历史模板。 |
| `POST /api/days/{day}/cancel` | 明确取消当天安排 |
| `GET /api/sessions` · `GET/DELETE /api/sessions/{id}` | 查看或删除训练记录 |
| `POST /api/sessions/{id}/finish` | 完成训练，保存实际表现并安排后台复盘 |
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
| `GET/PUT/DELETE /api/strength` | 力量表现与下次目标 |
| `GET/PUT /api/equipment` | 器材目录、预设与已选器材 |
| `GET /api/stats` · `GET /api/stats/activity` | 按日／周／月／年统计与近一年打卡 |
| `GET /api/stats/diet` | 摄入、营养素与热量缺口 |
| `DELETE /api/data/{scope}` | 删除指定类别的数据；不等同于退出账号 |

`thread` 常用值为 `coach` 或 `session-{id}`。统计接口的 `period` 可取 `day`、`week`、`month`、`year`，`offset` 为相对周期。这里只登记接口分组，不替代完整请求及返回结构。

## 照片估算与确认边界

估算返回食物名称、参考克数和每 100g 营养，客户端先供用户修正，再计算当前份量合计。确认接口要求 `date` 与 `request_id`；同账号内相同操作标识和相同内容的重试返回原记录。复用标识却更改内容，或删除后重放原操作，会返回冲突。

不同的用户操作使用不同标识，不因餐食相似就合并。旧服务器不支持确认接口时，新客户端提示升级，不回退旧 `/api/meals` 写入。当前去重保障限于该确认流程，并非所有业务都已有完整离线同步。

照片大小、方向、元数据清理、候选营养校验和恢复范围见[照片饮食验收](verification/photo-meal.md)；教练数据修改机制见[教练执行核对](verification/coach-execution.md)。
