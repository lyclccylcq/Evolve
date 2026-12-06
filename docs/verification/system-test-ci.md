# 核心系统测试与 CI

任务：TASK-0013。对应 FR-1803。日期：2026-12-06。

## 核心集合与报告

新增独立 `android-instrumentation` job，使用 API 36 / google_apis / x86_64 模拟器。触发沿用 PR、main 推送和手动 workflow_dispatch，与后端、构建／JVM／lint 分开报告；同一 PR 的旧设备任务可被新提交取消。初版使用单个核心镜像，API 24／31／33 矩阵、额外运行频率和付费真实模型评测继续另行决定。

| 测试类 | 当前覆盖 |
| --- | --- |
| AccountOnboardingTest | 加入、原口令登录、退出恢复、入门入口、账号切换与旧请求隔离 |
| MealPhotoTest | 只读估算、候选编辑、明确确认、失败恢复、响应丢失去重与账号隔离 |
| RestAlarmInstrumentedTest | 系统闹钟注册／取消、息屏送达、连续 Doze 休息、延长与跳过、重设与状态恢复 |

现有模板 ExampleInstrumentedTest 不纳入核心验收。实际数量取自完整执行结果，不以写死的总数或一行 `OK` 判断通过。该集合不是完整 Android 版本矩阵，也不证明物理震动或真实餐食识别质量。

## 本地执行

在新建、可丢弃的隔离模拟器中执行；验证器会安装测试 APK、重置测试应用及少量测试设置，并在结束时恢复相关系统设置。它拒绝真机、未就绪设备与不匹配的 API。不要把模拟器用于真实账号数据后再运行这个套件。

先准备已有 SDK/JDK 与离线依赖缓存，构建 APK：

```bash
python3 scripts/verify_project.py android-test-apks
```

启动隔离 API 36 模拟器后运行：

```bash
python3 scripts/verify_project.py android-instrumentation \
  --serial emulator-5554 --api-level 36 \
  --artifacts AI_WORK/local-instrumentation
```

命令不自动选择手机、不创建模拟器、不下载依赖。测试在应用进程内使用本机 HTTP 替身、合成照片和合成账号，不连接真实后端或模型。核心集合预先允许通知，以避免系统授权弹窗干扰账号 UI；通知关闭的实机验收单独记录。

## 判定规则

通过必须同时具备：预期核心类均执行、每个测试有开始与完成身份、完成数量与 runner inventory 一致、唯一且一致的最终结果、无失败或跳过、ADB 成功退出、崩溃证据可读取、无应用进程崩溃且环境清理成功。空套件、忽略／假定跳过、截断结果、超时或缺少必要证据都不能算通过。

即使 JUnit 输出 `OK`，验证器仍在停止测试进程并清理后检查 crash buffer，覆盖 Java、native 与子进程崩溃。正常 force-stop 不被当作崩溃。其他系统进程的 crash 不冒充 Evolve 崩溃，原始 buffer 仍保留用于诊断。

| 产物 | 内容 |
| --- | --- |
| result.json | 状态、测试类和用例、源提交、APK 大小／SHA-256、API／架构、错误与清理结果 |
| instrumentation.txt | 完整 raw instrumentation 输出；超时保留可获得的部分结果 |
| crash.txt、logcat.txt | 本次隔离运行的崩溃与诊断日志 |
| device.png | 诊断截图；不能把结束后的主屏当作业务流程验证 |
| photo-test-evidence/ | 测试生成的候选确认页截图（可用时收集） |

每次生成新运行目录，避免旧结果冒充新运行。CI artifact 名含 run id 与 attempt，保留 7 天；checkout commit 和 GitHub SHA 分开记录，以区分 PR 的测试合并提交与源 head。结果在 job summary 单独展示。

## 验证状态

宿主失败注入覆盖：缺失／伪装设备、错误 API、缺失 APK、空与不完整套件、跳过、失败、重复事件、错误总数、ADB 失败、超时、证据缺失以及 JUnit OK 后的晚发崩溃。实际本地及云端结果在本任务交付记录与独立文档仓库的进度记录维护；未完成的云端运行不写为通过。

未来经授权合并时，项目 required_checks 包含 `android-instrumentation`；这不等于已设置 GitHub 分支保护，也不授予自动合并权限。

实现依据：[Android 命令行测试](https://developer.android.com/studio/test/command-line)、[android-emulator-runner](https://github.com/ReactiveCircus/android-emulator-runner)。第三方模拟器 action 固定到已核对的提交 a421e43855164a8197daf9d8d40fe71c6996bb0d。

## 合并后时序回归（TASK-0014）

2026-12-06，PR #3 已按用户明确授权合入 main（d9264bb）。首次 main 推送检查 [47607841695](https://github.com/lyclccylcq/Evolve/actions/runs/47607841695) 的构建、后端和工作流检查通过；设备套件有 24 项通过、6 项失败，无应用崩溃，7 项闹钟用例全部通过。失败包括 4 项无窗口焦点、剪贴板读取和账号切换后的 Activity 实例竞态；失败日志与产物保留，不以先前 PR 的通过结果覆盖。

TASK-0014 在独立分支修正测试同步：界面操作前等待未结束且真正取得焦点的窗口；同类 Activity 启动须等待新实例，避免取回旧页面的模型。旋转后恢复模态编辑器仍使用 Espresso 的对话框根检查，业务断言、用例清单和失败门禁保持完整。隔离验证器另行保存并延长系统自动息屏超时，在成功、失败或超时时恢复；它不替代测试显式息屏和强制 Doze，也不代表已确认首次失败由自动息屏造成。后续 CI 及合并状态统一登记在[执行进度](https://github.com/lyclccylcq/Evolve-docs/blob/main/progress.md)。

首次独立焦点等待提交的云端运行仍有 21 项等待超时，不能据此宣称所有冷启动焦点故障已定位。后续诊断提交 f0d7023 的 30 项设备用例全部通过，未重现该窗口故障；该轮工作流检查识别到了新诊断辅助类登记错误。后续清单检查按 JUnit 测试／runner 注解识别实际套件，包括非 Test 文件名和继承测试的 runner，普通辅助类不登记为套件。窗口已就绪和首次等待失败时各保留诊断快照，既验证采集路径，也保留再次发生时的对比现场。最终精确提交、四项检查和合并状态见执行进度；一次通过不抹去早前失败或等同于故障根因完全确认。

### System UI 启动门禁

最终诊断运行 [47612229430](https://github.com/lyclccylcq/Evolve/actions/runs/47612229430) 的工作流、后端和构建通过，设备有 9 项通过、21 项焦点等待失败；失败现场显示 `mCurrentFocus=Application Not Responding: com.android.systemui`，Evolve 仍是目标 Activity，电源为 `Awake`，应用 crash buffer 为空。截图实际显示系统的 “System UI isn't responding” 弹窗。这确认了本轮焦点阻挡来自模拟器的系统无响应弹窗，不能用一次未复现的通过掩盖它。

Spec 4 在模拟器身份／API 检查后、单次业务套件执行前建立启动门禁：返回解析出的主屏，要求连续 5 次采样保持主屏焦点，最多 15 次采样、间隔 2 秒，并设 90 秒启动准备截止时间；每条 ADB 调用也有超时，执行控件操作前再次核对截止时间。只在焦点完全匹配 System UI 的 ANR 窗口时，先保存窗口／截图／UI XML，再选择包名 `android`、资源名 `android:id/aerr_wait`、启用且可点击的唯一控件，按 XML 的有效边界定位；操作前再确认是同一个系统弹窗，最多选择一次 Wait。控件标识与动作已核对 [Android 16 AOSP 实现](https://github.com/aosp-mirror/platform_frameworks_base/blob/android16-release/services/core/java/com/android/server/am/AppNotRespondingDialog.java)。

`startup-ui-preparation.json` 与结果 JSON 明确记录是否处理过系统启动弹窗。目标变成 Evolve／其他进程的 ANR、XML 或控件不明确、焦点不稳定、系统弹窗持续存在时返回 `BLOCKED`，不执行业务套件。业务测试开始后不再处理任何无响应弹窗，也不重试失败套件；结束时若仍有 ANR 窗口，即使 JUnit 输出 OK 也不能通过。30 项业务方法和 7 项闹钟用例保持不变。此流程不声称修复 Android 系统进程内部的无响应原因；它限定准备隔离测试环境，并保留无法恢复的真实失败。
