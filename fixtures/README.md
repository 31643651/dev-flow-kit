# 共享夹具

本目录供 Node 与 Python 两版自测共同读取，保证行为口径一致：

- `legacy-tasks.json`：旧版单文件 `tasks.json` 迁移样本（含 done/active/duplicate id/数组 acceptance/旧步骤字段）。
- `legacy-edge.json`：旧账本异常字段样本（缺失 id、非法 id、缺失 acceptance、非法 created、非法 status、current 指向缺失任务）。
- `goldens/calc.json`：示例 goldens 文件（`eps` + `cases` 结构），可用于验证 `_template.json` 之外的首次创建与变更门禁。

说明：夹具只作为测试输入复制到临时项目，不直接修改本目录文件。
