# 开发与发布基线核对

日期：2026-12-06。任务：TASK-0013；对应 FR-1801。此记录区分服务器版本、选定开发提交、远端 main 和主目录旧副本。

## 已核对基线

| 项目 | 核对值 |
| --- | --- |
| 远端 main | b1cf35b3d0c41b655f9771b59a292fa731f6fb96 |
| 本批起点 | faf50dc09b23df25dc2a16274d53498d28dce952 |
| 已发布应用源码 | 32d2aa5db7f8737cfa01ed0cd904df3953bdc568 |
| 当前正式应用 | 1.18 / versionCode 20 |
| 公开 APK | 6,114,284 字节；SHA-256：675210b417300d3a8c7d6be65189f73577927f1fb23b20fb713b5423c94705f2 |
| 服务器公开状态 | `/health` 返回 ok，版本接口与上述正式包一致 |
| 主工作区 | codex/coach-agent-reliability，HEAD 与上述 main 相同；暂存区为空 |
| 主工作区未暂存内容 | 只读差异扫描超时，内容比较未完成；原文件保留，不标为干净或已整合 |
| 当前实现工作区 | 从本批起点创建的独立 codex/stability-system-tests 分支 |

1.18 的签名与完整公开下载哈希已在[发布记录](https://github.com/lyclccylcq/Evolve-docs/blob/main/releases/1.18.md)核验。本次再次核对公开健康和版本元数据，没有重新签名或发布 APK，也没有读取生产数据库。

## main 与发布功能的差异

本批开始时，main 是选定起点的祖先，落后 11 个提交：

| 提交 | 内容 |
| --- | --- |
| [12a4e80](https://github.com/lyclccylcq/Evolve/commit/12a4e80a14ca150ed697acce34c4aa7c52e10a0e) | Record authorized Spec TASK-0008 |
| [d4c23fe](https://github.com/lyclccylcq/Evolve/commit/d4c23fe947ef7139514417ef32733ab9557cb4cd) | Add camera questions to AI coach and pause Claude dispatch |
| [f9d75da](https://github.com/lyclccylcq/Evolve/commit/f9d75da8880042c359bf786ffb5c76c560f2c6e0) | Release 1.15 with AI coach photo questions |
| [2b13cf1](https://github.com/lyclccylcq/Evolve/commit/2b13cf1b1d8245635da1b7ffe51d677af79673da) | Stabilize photo test dates and fix Android CI SDK setup |
| [9f10cbb](https://github.com/lyclccylcq/Evolve/commit/9f10cbb5142b2a2ac58f4a65ab14cacf1a974dba) | Release 1.16 with system alarm rest reminders |
| [4473b75](https://github.com/lyclccylcq/Evolve/commit/4473b75ff535ef01a6e07447a496b2ae4b122927) | Fix foreground timer startup race and verify screen-off alarms |
| [8cab98f](https://github.com/lyclccylcq/Evolve/commit/8cab98ff4d280b57516ee4721de41715d0611cc2) | Add account recovery, safe sign-out and first-use guidance for 1.17 |
| [6b264b9](https://github.com/lyclccylcq/Evolve/commit/6b264b92a3dd474d5a7f19707ab335b675040bc1) | docs: add Evolve 1.18-1.22 requirements plan |
| [f92c014](https://github.com/lyclccylcq/Evolve/commit/f92c014d6a17b99af59dae2472cb49f2b0dc9c87) | docs: point requirements maintenance to Evolve-docs repository |
| [32d2aa5](https://github.com/lyclccylcq/Evolve/commit/32d2aa5db7f8737cfa01ed0cd904df3953bdc568) | feat: add photo meal estimates and confirmed meal recording |
| [faf50dc](https://github.com/lyclccylcq/Evolve/commit/faf50dc09b23df25dc2a16274d53498d28dce952) | docs: refresh project README and supporting guides |

这些提交包括已发布的 1.15—1.18、需求文档入口和 README。本批只新增系统测试工程与试用文档，应用源码和 versionCode 保持在已发布功能上。整合 PR 将上述既有提交与本批工程变更一起呈现，避免继续堆叠分支；各批改动的测试与审查仍绑定各自源提交。

已有草稿 [PR #1](https://github.com/lyclccylcq/Evolve/pull/1) 和 [PR #2](https://github.com/lyclccylcq/Evolve/pull/2)保留作为范围与验收参考，不在主线合并前删除来源分支。最新整合状态和源提交见[执行进度](https://github.com/lyclccylcq/Evolve-docs/blob/main/progress.md)。

## 保留与验收边界

- 主目录的未提交工作未执行 stash、reset、clean、覆盖或删除。索引检查为空，不代表未暂存内容已比较；读取超时仍是待核对事项。
- 新实现使用独立工作区，设备测试使用临时目录中新建的原厂模拟器，未修改用户已有 AVD 的数据。
- main 的整合须按实际授权和检查结果执行。本记录与整合 PR 准备不等于已经合并或设置了分支保护。
- K70 未连接；物理震动、真机相机和真实模型效果保持待用户验收。FR-1802 不因 CI 通过而关闭。
- 本批不涉及生产数据恢复、云资源扩容或新的应用发布。FR-1801 的最终完成结论还需结合 main 整合与主目录副本核对。

## 整合时的核对步骤

1. 比对整合 head 与本批已审 head，确认业务代码来自已发布提交，工程增量符合 TASK-0013 的允许路径。
2. 核对 main 仍为预期祖先；若远端新增提交，重新检查差异和合并结果，不能沿用旧结论。
3. 检查工作流约束、后端、Android 构建／JVM／lint 和 API 36 核心系统测试，记录准确 head 与产物。
4. 经授权完成 main 整合后记录新 main 提交与实际 CI；保留旧正式包、发布元数据和源提交关系。主目录副本仍先确认再处理。
