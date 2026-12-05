# Evolve 更新需求基线

后续版本按[产品需求与更新计划 1.0](evolve-update-requirements-v1.0.md)拆分工单和验收，起点为已发布的 Evolve 1.17。

- 需求正文：[Markdown](evolve-update-requirements-v1.0.md)。作为后续修改与进度维护的主版本。
- 阅读副本：[Word](Evolve-产品需求与更新计划-v1.0.docx)。由同版本正文导出。
- 推进顺序：1.18 稳定与发布收尾；1.19 弱网与数据可靠性；1.20 账号管理；1.21 入门与成长反馈；1.22 拍照记餐。

每张开发工单引用对应 FR/NFR 编号，并填写实际授权、修改范围、验收方法与回滚方式。各版本当前均未启动，不因路线获同意而提前标记完成。

导出工具为 `tools/build_requirements_doc.py`，依赖文档工具环境中的 `python-docx`，不增加后端应用依赖。先修改正文，再使用该工具导出 Word，并重新渲染检查分页。

在已具备 `python-docx` 的文档工具环境中，于仓库根目录执行：

```sh
python tools/build_requirements_doc.py \
  --source docs/requirements/evolve-update-requirements-v1.0.md \
  --output docs/requirements/Evolve-产品需求与更新计划-v1.0.docx
```

渲染检查环境须能读取 `Songti SC` 中文字体；检查正文、表格、链接和每页页码，避免将字体缺失的预览当作完整导出。
