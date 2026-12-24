# Evolve · iPhone

对照 [Android 1.39（42）](https://github.com/lyclccylcq/Evolve/tree/629eb43afef76023e75158228d17969e3404d74d/app) 实现的 SwiftUI 客户端，支持 iOS 17 及以上。两个客户端使用同一套 Evolve API、账号和记录。

## 安装

1. 检出完整仓库，用 Xcode 16 或更高版本打开 [Evolve.xcodeproj](Evolve.xcodeproj)。项目直接引用 Android 目录内的头像、肌群轮廓及许可。
2. 在 **Evolve** 和 **EvolveTimer** 两个 target 的 Signing & Capabilities 选择同一开发团队。工程默认标识为 `com.lyclccylcq.evolve`。需要更改时，在项目 Build Settings 设置 `EVOLVE_BUNDLE_ID`，扩展标识会随之变化。
3. 选择 **Evolve** scheme 和已配对的 iPhone，运行应用。首次打开时填写邀请人提供的 HTTPS 服务器地址，可含或省略末尾的 `/api`。如需预填，构建时设置 `EVOLVE_SERVER`，仅填服务器根地址。不要把口令、邀请码、AI Key 或签名材料写入项目。
4. 已有账号选「原账号登录」。首次使用选「邀请码加入」并妥善保存访问口令。手动记录无需配置 AI。教练、照片识别、动作指导和报告可能使用个人 AI 额度，具体见[数据与隐私](../docs/privacy.md)。

仓库不包含已签名的安装包。iPhone 更新通过同一开发团队签名的构建分发。Android 的下载、续传和 APK 安装入口仅供 Android 使用。

## 功能和系统差异

| 入口 | 操作 |
| --- | --- |
| 训练 | 周栏、月历、单日和每周固定安排、建议草稿、计划版本与撤销，按组记录、动作讲解、计时、结束与补记 |
| 饮食 | 按日期记餐、摄入与计划对照、拍照估算、编辑份量和营养、确认后保存 |
| 教练 | 日常和训练内对话、照片提问、任务进度与回执、暂停后确认继续、设置和测试个人 API |
| 统计 | 日周月年趋势、肌群图、近一年打卡、训练记录与报告、日周月榜和饮食统计 |
| 我的 | 昵称、签到、像素头像、称号馆、身体资料、计划模式、力量、器材、复核、主题与账号管理 |

跨应用计时使用 iOS 实时活动、灵动岛和本地通知。锁屏只显示计时类型和时间。系统权限、专注模式和设备型号会影响提醒。照片用系统相机和照片选择器获取，重新编码为最长边 1600 像素、最多 640 KiB 的 JPEG。登录口令、待核对的记餐内容与计时快照使用仅本机可读的钥匙串条目。AI Key 仅在编辑和发起配置请求时驻留客户端内存。

## 检查

在仓库根目录运行以下命令。离线 Swift 检查不依赖 iPhone 或远端服务。设备目标编译需要完整 Xcode。

```sh
bash ios/check.sh
xcodebuild -project ios/Evolve.xcodeproj -scheme Evolve -configuration Release \
  -destination 'generic/platform=iOS' CODE_SIGNING_ALLOWED=NO build
```

[GitHub 检查](../.github/workflows/ios.yml) 还会检查扩展和资源是否已打入应用。Android 器材、徽章或训练插图变动后，运行 `ruby ios/Tools/sync-art.rb` 更新对应的绘图数据。肌群图使用 [MuscleMap 的许可](../app/src/main/assets/body_paths_LICENSE.txt)。

在已安装后端测试依赖的虚拟环境内，可执行 `python -I -B ios/Tests/contract.py`。检查使用临时数据库和合成请求，覆盖计划冲突、重复记组与记餐、教练任务去重与暂停恢复，以及 Swift 对接口响应的解码。测试禁止网络连接，不调用外部模型。

## 待真机验收

- 新账号保存口令，另一端用同一口令登录。退出后切换账号，核对历史、对话和计时隔离。
- 在月历修改一天，确认周模板保留。撤销后开练，记录一组，锁屏、延长 30 秒、查看讲解、结束并核对训练报告。
- 拍照估算后把一项改为半份。确认前核对无新增记录，确认后两端只显示一餐。
- 连发两条教练请求，切页再回来核对进度、结果和失败后暂停的任务。
- 核对统计日期切换、并列排名、签到、头像和 BMI 称号公开确认，分别查看日间和夜间布局。
