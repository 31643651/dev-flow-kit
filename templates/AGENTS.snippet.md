<!-- dev-flow-kit:begin -->
# 开发流程铁律（dev-flow-kit 生成）

## 会话协议（所有 Agent 必须遵守）

- **会话启动**：运行 `flow start "<用户原始需求原文>"`，必须逐字传入用户原始需求，由 CLI 追加记录到需求文档；没有原文时 `start` 拒绝运行。读完输出，向用户报告当前任务，不凭记忆开工。
- **上下文压缩 / 新会话 / 记忆与任务卡冲突**：立即停止正在进行的修改，运行 `flow start --recover "<用户原始需求原文>"`（恢复模式同样必须带原文）；以 `CURRENT_TASK.md`、任务账本、SPEC 与 history 为准，先向用户报告差异再继续。
- **步骤推进**：完成一步后运行 `flow step <任务id> <步骤序号> <done|todo>`；禁止手改 `CURRENT_TASK.md` 与 `tasks/` 下的 JSON。
- **收工**：先运行 `flow task done <任务id>`，再运行 `flow finish`；失败必须修复后重跑，通过后提交并贴出输出。

## 任务状态原理

- `tasks/index.json` + `tasks/active/*.json` + `tasks/archive/*.json` 是唯一数据源；`CURRENT_TASK.md` 由 CLI 生成，禁止手改。
- 账本必须与代码改动在同一个 commit，禁止单独提交账本；禁止 `git commit --no-verify`。
- 新任务用 `flow task add` 登记；`acceptance` 必须是用户可直接判定通过/不通过的句子。

## 修复前必读

- 改动前读对应 `docs/specs/<主题>.md`、`<主题>.history.md` 最后一条、契约测试与 goldens、相关 git log。
- 读不懂先问，不猜着改。

## 禁止事项（测试红线）

- 禁止删功能消错；禁止简化实现过测试；禁止放宽断言；禁止跳过或注释测试；禁止 `--no-verify`；禁止单独提交账本。
- 改动对外可观察行为必须先运行 `flow new-adr <标题>` 写 ADR，并同步更新 SPEC 摘要与 history。
- goldens 任何变化（含首次创建）必须先写 ADR 并追加 history。
- 禁止绕过 `checks` / `uiCheck` 扩展门禁；禁止杀死非本流程注册的进程。
<!-- dev-flow-kit:end -->
