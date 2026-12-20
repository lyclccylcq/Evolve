# Evolve

Evolve 是个 Android 健身记录工具，适合自己用，或者和几个一起练的朋友共用一台服务器。

做完一组卧推，记下重量和次数，趁休息看一眼下一组的目标。忘了下个动作怎么做，可以直接点开讲解，倒计时还在走。哪天练得晚，跨过零点才收工，整场训练也会记在同一天。

<table>
  <tr>
    <td align="center" width="33%"><img src="docs/screenshots/training.png" width="220" alt="当天的训练安排和组间休息计时"><br>练到哪一组了</td>
    <td align="center" width="33%"><img src="docs/screenshots/photo-meal.png" width="220" alt="拍照后调整食物份量并确认记餐"><br>这顿吃了什么</td>
    <td align="center" width="33%"><img src="docs/screenshots/stats.png" width="220" alt="按周查看训练次数、时长和容量"><br>这周练了多少</td>
  </tr>
</table>

截图来自早期版本，使用模拟器和测试数据。[查看更多界面](docs/screenshots/)

## 安装与首次使用

需要 Android 7.0 或更高版本。现有服务器用邀请码加入，第一次用请向邀请你的人拿安装包和邀请码，安装 **1.24 或更新版本**。手机上已经有 Evolve 的话，在「设置 → 检查更新」里就能升级。

收到邀请链接后，先复制页面上的邀请码，再下载 Android 版。第一次打开选「邀请码加入」，记得把生成的访问口令存进密码管理器。**换手机要用原口令登录**。再用邀请码会新建一个账号，之前的记录还在老账号里。口令丢了可以找服务器管理员重置。

<details>
<summary>核对 1.30 正式安装包</summary>

版本号 1.30（33），文件大小 6,429,157 字节。下载时如果跳到了陌生网站，先别安装。可以在电脑上计算 APK 的 SHA-256，和下面这串值对照。其他版本的校验值会不同。

```text
39a3e596eb75b43c25a4c5630d2e230d6de98e9123d028f9bf968b2af1d73cf5
```

</details>

## 平时怎么用

训练页显示今天练哪个部位。点「今日动作」可直接看今天的内容。点周栏或右上角「月历」中的日期，查看当天的动作、组次、重量和休息时间。还没开练时，点「手动编辑」或「让教练改」，确认后点「保存这一天」。即使没有周计划，也可以单独安排一天。

要修改每周固定安排，点「周计划 → 修改周计划」，再选星期几。比如这周五单独安排了练背，之后把每周五改成练腿，这周五仍然练背。其他没有单独安排的周五会跟着周计划走。

有了周计划，每次开练就按当天的安排走。比如今天赶时间，可以让教练把这次训练缩短到半小时，已经记下的组会保留。想看下周要不要加重量，再去「我的 → 计划复核」看建议。默认由你决定是否采用。

新训练的拉伸排在动作列表末尾，点开后按动作计时。练完可以看教练对今天表现的点评和下一步建议，需要时再展开动作明细。

饮食可以手动记，也可以拍照估算。比如一碗饭只吃了一半，拍完把份量改一下，热量和营养合计会跟着变。核对好再点保存。

**手动记录不需要 AI。** 想用教练、拍照估算或自动复盘，在「教练 → AI 设置」填自己的 API 地址、Key 和模型。Key 会加密保存在你连接的 Evolve 服务器上，调用费用由你的服务商按你的 API 账户收取。

和朋友共用服务器时，周榜和月榜会向其他已登录成员显示你的昵称、训练总容量、次数和组数，没练的那周也会显示。加入前可以先看[哪些数据会被保存和分享](docs/privacy.md)。

## 自己搭一套

[Android 客户端](app/)用 Java 和 XML 写成，[后端](backend/app/)用 FastAPI，每个账号有独立的 SQLite 数据库。应用需要连接后端，自己部署可以从[本地启动](docs/development.md#本地后端)开始，再按 [Android 配置](docs/development.md#android-配置)把调试包连到自己的电脑。

[部署与备份](docs/development.md#部署到-google-cloud) · [新版界面设计](docs/design/ui-1.30.md) · [架构与重构说明](docs/architecture.md) · [API 参考](docs/api.md) · [版本记录](CHANGELOG.md) · [安全问题反馈](SECURITY.md)

## 数据和素材

动作说明和示意图来自 [free-exercise-db](https://github.com/yuhonas/free-exercise-db)。[exercises-dataset](https://github.com/hasaneyldrm/exercises-dataset) 只用了文字部分，未使用 Gym Visual 的图片或动图。具体来源和许可见[动作数据说明](backend/app/data/README.md)。肌群图的人体轮廓来自 [MuscleMap](https://github.com/melihcolpan/MuscleMap)，[许可声明](app/src/main/assets/body_paths_LICENSE.txt)随应用保留。

项目代码暂未指定开源许可证。
