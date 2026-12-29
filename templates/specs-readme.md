# SPEC 目录说明

本目录实现“意图锚定”两层结构：

- `<主题>.md`：当前有效行为摘要，唯一权威，保持简短；有行为变化时更新。
- `<主题>.history.md`：只追加的完整变更历史，历史段落永不修改。
- `_todo.md`：历史遗留主题的补文档待办清单，未勾选项可临时豁免 SPEC 更新（ADR 仍必须）。
- `_template.md`：新建 SPEC 的模板（以下划线开头的文件不参与审计）。

## history 条目格式

每条以 `## YYYY-MM-DD ` 开头，`flow start` 取最后一条：

```markdown
## 2026-10-05 goldens 内容变化

- 为什么改：补 3 条相似用户场景
- 改了什么：goldens 由 20 条增至 23 条
- 明确不改：冷启动回退逻辑
- 关联 ADR：0023
```

## 规则

- 改动行为前先读 SPEC 摘要、history 最后一条、契约测试、goldens 与相关 git log。
- 禁止通过删功能、简化实现、放宽断言、跳过测试来消除错误。
- AI 与用户聊出新要求时，顺手追加 history 一条并更新当前摘要。
- 新增主题流程：建 `<主题>.md` → 建 `<主题>.history.md` → 建 goldens 与契约测试 → 用 `flow new-adr` 写 ADR → 任务卡填好 `spec` 与 `contracts`。
