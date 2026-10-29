# 初始验证记录 · 2026-10-29

这是工作流建立时的实际检查结果，不代表 Evolve 业务功能已全部验收。

| 检查 | 结果与范围 |
| --- | --- |
| 真实 Claude 订阅链路 | PASS。在临时 Git 仓库中，以本机 firstParty OAuth 调用 Claude，限定文件工具，生成指定文件；宿主准确内容检查通过，当前 GPT 阅读完整 packet 并独立核对后记录 PASS。没有修改 Evolve 业务代码。 |
| 工作流离线回归 | 覆盖 Spec/范围、证据篡改和过期、真实临时 Git 配合假 CLI 的实现/修订闭环、认证、限额与中断、环境暂停恢复；运行命令见下。 |
| Python 语法 | PASS。解析 backend/app 下全部 10 个 Python 文件。 |
| 后端隔离冒烟 | BLOCKED。本机已有 venv 的运行依赖导入超过 90 秒；放行本机依赖访问后仍超时。API 行为断言尚未完成，不能记作通过。未读 dotenv、未用真实数据库或模型。 |
| Android debug 构建 | PASS。JDK 21、离线 Gradle 8.13，实际执行 assembleDebug。受限 shell 的原生库访问失败，经执行工具放行本机缓存后可运行。 |
| Android JVM 测试 | PASS。testDebugUnitTest 实际运行 1 项模板测试，0 失败、0 跳过；没有真机或业务回归结论。 |
| Android lint | FAIL。15 errors、269 warnings，首项为 TimerService.java:170 的 MissingPermission。此次未改 Android 源码，保留问题和严格检查标准。 |
| 远端 CI | 配置文件已创建，尚未推送或运行；未设置服务器分支保护。android-debug 包含严格 lint，既有问题解决前该门禁预期失败。 |

复现工作流检查：

```sh
python3 scripts/ai_workflow.py validate
python3 -m unittest discover -s scripts/tests -v
python3 scripts/verify_project.py backend-syntax
python3 scripts/verify_project.py backend-smoke
python3 scripts/verify_project.py android
```

Android lint 报告位于本机构建目录 `app/build/reports/lint-results-debug.html`。后续可以分别建立任务处理既有 lint 问题和本机 Python 环境；不要弱化门禁或把环境问题重复发给 Claude 修复。

真实链路与本机运行记录保存在被忽略的 `.ai-workflow/bootstrap/`；CI 只运行离线测试和隔离冒烟，不消耗双方模型额度。
