# Evolve 更新需求基线（初始快照）

需求文档已独立维护至 [Evolve-docs](https://github.com/lyclccylcq/Evolve-docs)。本目录保留 2026-12-05 的 1.0 初始快照；后续需求、版本与进度以独立文档仓库为准。

- 后续维护：[独立仓库中的需求正文](https://github.com/lyclccylcq/Evolve-docs/blob/main/docs/requirements/evolve-update-requirements-v1.0.md)。
- Markdown 快照：[产品需求与更新计划 1.0](evolve-update-requirements-v1.0.md)。产品起点为已发布的 Evolve 1.17。
- Word 快照：[阅读副本](Evolve-产品需求与更新计划-v1.0.docx)。由同版本正文导出。
- 推进顺序：1.18 稳定与发布收尾；1.19 弱网与数据可靠性；1.20 账号管理；1.21 入门与成长反馈；1.22 拍照记餐。

每张开发工单引用对应 FR/NFR 编号，并填写实际授权、修改范围、验收方法与回滚方式。本快照记录的各版本均未启动，后续状态在独立仓库维护。

导出工具为 `tools/build_requirements_doc.py`，依赖文档工具环境中的 `python-docx`，不增加后端应用依赖。后续正文与 Word 在独立仓库同步维护；需要重建本地快照时可使用此工具。

在已具备 `python-docx` 的文档工具环境中，于仓库根目录执行：

```sh
python tools/build_requirements_doc.py \
  --source docs/requirements/evolve-update-requirements-v1.0.md \
  --output docs/requirements/Evolve-产品需求与更新计划-v1.0.docx
```

渲染检查环境须能读取 `Songti SC` 中文字体；检查正文、表格、链接和每页页码，避免将字体缺失的预览当作完整导出。
