# Evolve

**Evolve 健身记录 · 1.39**　[iOS 工程与安装](ios/)　[安装与更新](#安装与首次使用) · [版本记录](CHANGELOG.md) · [数据与隐私](docs/privacy.md) · [自己部署](docs/development.md)

做完一组卧推，记下重量和次数。休息倒计时开始了，下一组的目标就在眼前。忘了动作怎么做，可以点开讲解，计时照常走。

Evolve 把训练计划、组间计时、饮食和进度放在一起。可以自己用，也可以和朋友共用一台服务器，各自登录、记录，在训练榜单上看看这周谁练得多。**手动记组、记餐无需配置 AI。**

> **1.39 新增**　教练还在改周计划？你可以接着发下一条要求，或先去记一组、记一餐。同一账号的指令按顺序处理，不同账号可以同时使用教练。[查看队列与恢复规则](docs/verification/ai-queue.md)

<table>
  <tr>
    <td align="center" width="33%"><img src="docs/screenshots/training.png" width="220" alt="当天的训练安排和组间休息计时"><br>练到哪一组了</td>
    <td align="center" width="33%"><img src="docs/screenshots/photo-meal.png" width="220" alt="拍照后调整食物份量并确认记餐"><br>这顿吃了什么</td>
    <td align="center" width="33%"><img src="docs/screenshots/stats.png" width="220" alt="按周查看训练次数、时长和容量"><br>这周练了多少</td>
  </tr>
</table>

以上为早期版本的模拟器截图，使用演示数据，当前界面已有调整。[查看更多界面](docs/screenshots/)

## 安装与首次使用

**统一下载页**　在邀请人提供的 Evolve 服务器地址后加上 `/download`，即可查看当前正式版、大小和安装指引。页面右上角「复制下载链接」只分享公开地址。新用户还需要单独获取邀请码。

**iPhone**　[打开 iOS 工程说明](ios/)。当前提供 iOS 17+ 原生客户端源码，需要用 Xcode 签名安装。已有 Android 账号可在同一台服务器上使用原口令。

**Android**　需要 Android 7.0 或更高版本，使用时需连接 Evolve 服务器。

- **第一次加入**　向邀请人索取邀请链接，打开后先复制邀请码，再点「下载 Android 版」。安装后选「邀请码加入」，填入邀请码和用户名。请把生成的访问口令保存在密码管理器里。
- **换机或重装**　选择「原账号登录」，用原口令找回记录。再次用邀请码会创建新账号。口令丢失时请联系服务器管理员重置。
- **已经安装**　在「我的 → 设置 → 检查更新」升级。1.38 起，下载时可查看速度和预计剩余时间，网络中断会自动重连。若仍未完成，可回到「检查更新」继续下载。

<details>
<summary>核对 1.39 正式安装包</summary>

`Evolve-v1.39.apk` · 版本号 1.39（42）· 7,150,813 字节

仅适用于这个版本的正式包。请从邀请人提供的可信入口下载，在电脑上计算 APK 的 SHA-256。若与下方不符，请暂停安装并向邀请人核实。

```text
f02b12735f08a9fdba19ef3b0328f8df0d2d145f7b9ed5f1da1bcc0a617c277f
```

</details>

## 从一组到一周

| 想做什么 | 在 Evolve 里怎么做 |
| --- | --- |
| 这周五改练背 | 从训练页的周栏或月历选中周五，单独编辑当天。要改每周的固定安排，点「周计划 → 修改周计划」，已单独安排的日期会保留。 |
| 刚改完又想换回来 | 打开「训练 → 计划版本」，先看会恢复哪些安排，再撤销最近一次修改。最多保留 10 次变更，一次改了多天也能整批撤销。已记录的训练会保留。 |
| 只吃了半碗饭 | 手动记餐，或用支持图片的 AI 拍照估算。把份量改成实际吃下的量，核对热量和营养合计后再保存。 |
| 看看最近练得怎么样 | 练完按动作计时拉伸，再去统计页回看次数、时长、容量和肌群分布。跨过零点才结束的训练仍算同一次。 |

## 让教练帮忙改计划

配置好个人 AI 后，在「我的 → 计划模式」选择减脂或增强力量，填好目标和期限。教练会结合身体资料、器材、可用时间和训练记录安排周计划。计划模式每 30 天会在应用内提醒你核对资料、登记体重。调整建议可在「计划复核与自动适配」里查看。

比如先发「这周五只有半小时，帮我缩短训练」，再发「把周五的器械动作换成哑铃动作」。第二条会等第一条处理完。可以查看进度、取消还在等待的任务，或离开教练页稍后回来查看结果。前一条失败时，请先核对原因，再决定是否继续后面的指令。

想撤回刚才那次计划修改，可以直接发「恢复原计划」。有可用快照且通过检查时，服务器会直接恢复，无需再等模型生成。首次创建的周计划需要在训练页确认撤销。

<details>
<summary>可选的 AI 设置与费用</summary>

在「教练 → AI 设置」填写自己的 API 地址、Key、模型和协议，再点「测试并保存」。支持兼容 Responses 或 Chat Completions 的服务，也提供 DeepSeek 官方接口的填写示例。教练需要模型支持工具调用，拍照还需要图片输入能力。

Key 按账号加密保存在你连接的 Evolve 服务器上。教练、照片估算、报告和计划复核会把所需内容发给你选的服务商。测试和使用都可能产生费用，由服务商按你的 API 账户计费。

</details>

## 和朋友一起练

<img align="right" src="app/src/main/res/drawable-nodpi/pixel_avatars.png" width="128" alt="九款内置像素头像，包括橘猫、熊猫和柴犬">

在「我的」里改用户名、选像素头像、每天签到。称号馆里有签到、累计训练重量、训练部位和 BMI 系列，可以自己选一个佩戴。

日榜、周榜和月榜按训练容量排名，按各组的重量 × 次数累加，同容量并列。自重和计时项目不折算重量。周榜和月榜也能展开查看本期未训练的成员。

同一服务器的成员可以看到你的用户名、头像、佩戴的称号和训练汇总。选择 BMI 称号时，别人可能据此推测你的 BMI 区间。[了解榜单和 AI 会使用哪些数据](docs/privacy.md)

## 自己部署

[Android 客户端](app/)使用 Java 和 XML，[后端](backend/app/)使用 FastAPI，每个账号有独立的 SQLite 数据库。先[启动本地后端](docs/development.md#本地后端)，再按 [Android 配置](docs/development.md#android-配置)把调试包连到自己的电脑。

[部署与备份](docs/development.md#部署到-google-cloud) · [架构说明](docs/architecture.md) · [API 参考](docs/api.md) · [检查与验收](docs/verification/testing-policy.md) · [安全问题反馈](SECURITY.md)

## 数据和素材

动作说明和示意图来自 [free-exercise-db](https://github.com/yuhonas/free-exercise-db)。[exercises-dataset](https://github.com/hasaneyldrm/exercises-dataset) 只用了文字部分，未使用 Gym Visual 的图片或动图。具体来源和许可见[动作数据说明](backend/app/data/README.md)。肌群图的人体轮廓来自 [MuscleMap](https://github.com/melihcolpan/MuscleMap)，[许可声明](app/src/main/assets/body_paths_LICENSE.txt)随应用保留。

项目代码暂未指定开源许可证。
