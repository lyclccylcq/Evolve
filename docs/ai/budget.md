# 使用双方五小时额度

目标是在每个额度窗口里完成更多可验收工作，优先减少重复上下文、重复实现和无效重试。五小时是用量窗口，不应按“各连续运行五小时”排班。具体可用量和重置时间以各自账户界面为准；周额度也可能先成为约束。

## 观察与记录

- Codex：当前聊天可用账户 usage 工具；CLI 可用 `/status`。使用量由账户共享，多开聊天、子代理或 CLI 不会额外得到一份额度。
- Claude：以同一订阅账户的 Settings → Usage 或隔离会话中的 `/usage` 为准。`auth status` 的 OAuth/firstParty 字段单独不足以证明请求路由：settings.env 仍可注入学校网关。只有排除这些设置并确认个人订阅后才允许启动。调度器不读取未公开用量 API，也不把 JSON 的美元估算当作实际账单或订阅剩余额度。
- `doctor` 检查隔离后的可用性与订阅认证；它不发送模型请求，不代表有剩余额度，也不证明 Usage 已增加。手动观察值可记入私有快照：

```sh
python3 scripts/ai_dispatch.py budget
python3 scripts/ai_dispatch.py budget --provider codex --remaining-percent 80 --resets-at '2026-10-29T18:00:00+11:00'
python3 scripts/ai_dispatch.py budget --provider claude --remaining-percent 60 --resets-at '2026-10-29T19:00:00+11:00'
```

以上数字和时间仅为格式示例，应替换为实际界面观察值。快照含 observed_at；到达重置时间后标为 stale，不能自动当作满额。两边的重置时间分别记录，不假设同步。

## 每批怎么用

1. GPT 先一次性读相关代码，定好架构、接口、AC、允许路径和检查。把必要上下文集中给 Claude，不把整个历史聊天反复搬运。
   Codex 保留全局知识，Claude 每单新会话只读 HANDOFF.md、明确代码片段与局部范围；缺上下文按路径/行范围返回 BLOCKED。交接总大小有预算，不默认传完整项目说明、整份源文件或完整 Spec。
2. Claude 完成一个可独立验证的功能批次。先由本地检查发现编译/回归问题，失败成批回传；宿主保存原始日志，只传最少诊断。
3. GPT 对稳定 Diff 集中审查与独立验证，列齐全部问题。REVISE 续接同一 Claude session，不按每个文件、每个问题新开会话。
   先看状态回执与宿主检查汇总，正常任务按风险只展开必要验收材料；失败和异常才读具体诊断。长日志不自动灌入负责人上下文。
4. 完成一个批次再开始下一批。GPT 可在 Claude 实现期间准备下一项独立 Spec 或审查其他稳定结果，但不要两边同时改同一批代码。

默认通过 CLI 串联，过程自动落到 `AI_WORK/` 和私有原始流。GPT 等待完成信号后读简短状态和稳定证据，只有故障时才读相关原始片段；不持续读取桌面或完整 JSONL。会话历史保留，审查结束后可按原始 ID 打开到 Claude Desktop。这些措施减少 GPT 重复输入，节省幅度需实际使用观察，不能预报固定百分比。

缺少 JDK、SDK、Python 依赖或检查超时等环境问题先交 GPT 处理。验证器 exit 2 会暂停，环境恢复后只重跑检查，不让只有文件工具的 Claude 反复尝试修环境。

建议起点是给 GPT 留出最后约 20–30% 的可用量用于复核与突发修复。这只是调度经验，不是产品保证：短任务用小批次，大改动先拆范围；不要为了耗尽余额制造低价值工作。Claude 模型沿用当前用户选择，不强制切换更昂贵模型。

## 一边先用完时

| 情况 | 推进方式 |
| --- | --- |
| Claude 限额、GPT 仍有量 | 保存实现检查点；GPT 审查已有稳定结果、整理问题、准备后续 Spec |
| GPT 将耗尽、Claude 仍有量 | 留下清晰 Spec、审查标准与 checkpoint；只完成已明确且可验证的当前批次，等待 GPT 审查 |
| 两边都不足 | 保存状态和下一步，按各自真实重置时间恢复 |
| 周额度紧张 | 缩小并行度和上下文；减少无必要子代理、重复审查和同类检查 |

额度恢复后由当前 GPT 调用 `resume --run <RUN_DIR>`；不会靠空转、重开聊天或切换认证来绕过额度。当前配置没有自动唤醒或每五小时轮询，需要用户回到聊天继续时再推进。

官方依据：[Codex 用量与额度](https://learn.chatgpt.com/docs/pricing)、[Codex 非交互调用](https://learn.chatgpt.com/docs/non-interactive-mode)、[Claude 用量与上下文管理](https://code.claude.com/docs/en/costs)、[Claude 订阅登录](https://code.claude.com/docs/en/authentication)。
