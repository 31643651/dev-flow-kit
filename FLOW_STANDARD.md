# 开发流程标准（dev-flow-kit）

> 版本：1.2
> 适用范围：Node.js 项目与 Python 项目（以及通过 `flow.config.json` 适配的其他语言项目）。
> 本文档是语言无关的唯一规范源；`node/` 与 `python/` 是同一规范的两种同构实现。

## 1. 目标与非目标

### 1.1 目标

解决以下四类问题：

1. **会话黑箱与上下文压缩**：每个会话开工前由一条命令重建上下文；压缩后立即停止并按标准重新对答案。
2. **文档与意图腐烂**：用 `SPEC + history + goldens 契约 + ADR` 锚定长期意图，机器门禁强制执行。
3. **任务账本膨胀**：任务账本分片存储（索引 + 单任务文件 + 按月归档），模型不直接编辑大 JSON。
4. **流程漂移与测试作弊**：会话协议、门禁、测试红线、进程治理全部脚本化；Python 与 Node 两版行为一致。

### 1.2 非目标

- 不引入 git worktree；不允许多个会话同时认领同一任务或共享当前任务（任务独占认领，会话之间以分区隔离）。
- 不内建浏览器视觉回归；UI 检查采用“手动清单 + 可选 `uiCheck` 钩子”。
- 不内建项目特定校验器（数据 Validator、日志覆盖率等）；由 `checks` 扩展钩子接入。
- 不依赖远端 CI、第三方运行时依赖、网络服务。
- 不自动 git commit、不自动 git push、不删除用户文件。
- 不做“已知失败基线自动放行”：全量测试必须全部通过。

## 2. 会话生命周期协议

一次开发会话严格按以下顺序进行：

1. **登记任务**：`flow task add ...`（自动设为当前任务、生成 `CURRENT_TASK.md`）。
2. **会话开场**：`flow start "<用户原始需求原文>"`。必须传入用户原始需求原文，CLI 先将其逐字追加到需求文档，再读取输出中的任务卡、SPEC、history、契约元信息、git 快照与残缺清单，向用户报告当前任务。
3. **步骤推进**：每完成一步执行 `flow step <任务id> <步骤序号> <done|todo>`（1 起始）。步骤开始为 `done` 时任务自动从 `todo` 变为 `in_progress`。
4. **意图留痕**：改动对外可观察行为前先 `flow new-adr <标题>`；同步更新 `<主题>.md` 与 `<主题>.history.md`；goldens 任何字节变化都必须有新 ADR。
5. **任务完成**：`flow task done <任务id>`（写入 `doneAt`，清空 `current` 并重渲染任务卡）。
6. **收工门禁**：`flow finish`。失败必须修复到通过，不允许绕过。全部通过后输出报告。
7. **提交**：账本文件、代码、文档、ADR、契约改动必须在同一个 commit；禁止单独提交账本；禁止 `git commit --no-verify`。

### 2.1 上下文压缩恢复协议

若发生上下文压缩、新会话启动，或模型记忆与任务卡/账本冲突：

1. **立即停止**正在进行的修改。
2. 运行 `flow start --recover "<用户原始需求原文>"`（带固定恢复提示的会话开场；恢复模式同样必须传入原文并追加记录）。
3. 以 `CURRENT_TASK.md`、任务账本、SPEC、history 与契约元信息为准，不以记忆为准。
4. 若记忆与文件不一致，先向用户报告差异，等待确认后再继续。

> 限制说明：Agent 工具自身的压缩指令无法被本套件注入。套件通过 AGENTS 模板约束 + `start --recover` 单命令恢复，把恢复成本降到最低；是否遵守仍取决于执行者是否履行 AGENTS 协议。

### 2.2 会话收敛原则

- 日常只需三条核心命令：`flow start`、`flow step`、`flow finish`。
- 登记、完成、归档、ADR、迁移、审计均由专用子命令完成，禁止手改 `CURRENT_TASK.md` 与 `tasks/` 下的 JSON。

### 2.3 原始需求记录

- `start` 强制要求且只接受一段非空需求原文；`--recover` 同样必须带原文。缺失、空白或参数多于一段均退出 2，并打印用法 `flow start [--recover] <用户原始需求文本>`。
- 原文由 CLI 在 `.flow/lock` 文件锁保护下追加写入 `paths.requirementsFile`（默认 `docs/flow/requirements.md`）；首次自动创建目录、文件头。写入失败退出 1，且不输出开场内容（不降级、不绕过）。
- 记录格式：`## <UTC 时间> · <normal|recover> · <记录 ID>` + 一行 HTML 注释中的 JSON 元数据（`schema/id/recordedAt/mode/taskId`）+ 动态长度代码围栏包裹的原文全文；原文逐字节保留（不转义、不裁剪，围栏长度按原文中最长反引号连续段自动加长）。
- 元数据 JSON 是扩展位：后续新增字段只在 JSON 中追加键，不改变旧记录格式；写入逻辑集中在独立模块（Node `requirements.js` / Python `requirements.py`），扩展只改这一处。
- `start` 输出包含 `## 需求记录`（文件、记录 ID、模式、任务 ID）与 `### 用户原始需求` 原文回显。

## 3. 并行会话协议

### 3.1 会话数据模型与标识

- 会话持久化在 `.flow/sessions.json`，结构固定为 `{"version":1,"sessions":[{"id","status","currentTaskId","createdAt","updatedAt","closedAt"}]}`，不新增配置项。
- `status` 取值 `active` / `closed`；会话 ID 必须匹配 `^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$`，不可重复；已关闭 ID 不可复用；`default` 会话始终存在且必须保持 `active`，不可关闭。
- 默认会话的当前任务以 `tasks/index.json` 的 `current` 为唯一来源，`sessions.json` 中 `default.currentTaskId` 保持 `null`；非默认会话的当前任务保存在自身记录的 `currentTaskId`。
- `init` 创建 `.flow/sessions.json` 并写入默认会话；`migrate` 在缺失会话文件时补建默认会话；旧任务缺失 `session` 字段按默认会话归属处理，不强制批量重写。
- `doctor` 校验会话文件存在且结构合法、ID 合法且唯一、`default` 存在且活跃、`closed` 会话无当前任务且不出现在活跃任务归属字段中、任务 `session`/`completedBy` 引用合法、非默认会话当前任务归属正确且未完成、会话任务卡与账本渲染一致、活跃会话分区无重叠。
- 归档任务时若同时清理了 `index.current`，同步清空非默认会话中指向被归档任务的 `currentTaskId` 并更新时间。

### 3.2 会话选择与命令

- 全局选项 `--session <id>` 与环境变量 `FLOW_SESSION` 选择当前会话；优先级为 `--session` > `FLOW_SESSION` > `default`。`--` 之后的参数透传给子命令/外部命令，不参与全局选项解析。
- 会话选择适用于 `start`、`task add/list/render/done`、`step`、`session claim`、`finish`、`verify`、`hook pre-commit`。
- `start` 对不存在的非默认会话自动创建并继续执行；其他命令遇到不存在、已关闭或非法会话 ID 时退出 2；默认会话在缺失会话文件时保持 V1.0 兼容。
- 会话管理命令：

| 命令 | 行为 |
|---|---|
| `flow session new [--id <id>]` | 创建活跃会话；未提供 ID 时自动生成 `s-...`；重复创建退出 2，已关闭 ID 不可复用 |
| `flow session list [--all]` | 列出活跃会话及其当前任务；`--all` 包含已关闭会话 |
| `flow session show <id>` | 显示状态、当前任务、创建/更新/关闭时间与归属任务 |
| `flow session claim <id>` | 当前会话认领任务，执行归属与分区冲突校验 |
| `flow session close <id> [--force]` | 关闭会话；仍有当前任务或未完成归属任务时默认拒绝，`--force` 释放全部归属任务后关闭；`default` 不可关闭 |

### 3.3 任务归属与独立任务卡

- 任务 JSON 与索引条目增加可选字段 `session`：字段缺失的旧任务视为 `default`；`null` 表示未认领（已完成或已释放）；字符串表示归属会话。V1.1 的 `task add` 新建默认任务也会显式写入 `session: "default"`。
- 任务独占认领：`task add --session <id>` 或 `session claim <id> --session <id>` 将任务归属当前会话；切换当前任务时释放旧当前任务（`session: null`）并重渲染任务卡；每会话最多一个当前任务。
- `task done <id>` 只能完成归属当前会话的任务；完成时写入 `doneAt`、`session: null`、`completedBy: <session>`，清空当前会话当前任务并渲染；需求单锁追加与 `start` 会话自动创建在同一个 `.flow/lock` 锁区间内完成。
- 非默认会话任务卡文件为 `CURRENT_TASK.<sessionId>.md`（按 `paths.currentTaskFile` 所在目录与扩展名派生），在 `- 任务 ID:` 后附加 `- 会话: <sessionId>`；默认任务卡与 V1.0 逐字节保持一致；空任务卡不附加会话行。
- 非默认 `start` 在输出 `模式:` 后附加 `会话: <sessionId>`；默认 `start` 输出保持 V1.0。

### 3.4 分区定义与冲突

- 会话分区 = 该会话归属任务（`session == 会话 ID`）的全部步骤 `touches` 并集；未归属任务不占用分区。
- 任两个活跃会话的分区路径经现有 `pathOverlap` 判定重叠即冲突：
  - 写入入口 `task add`、`session claim`、`step` 拒绝并退出 2；
  - `verify`、`finish`、`doctor` 通过 `会话一致性` 检查报告失败（`分区重叠`），退出 1。

### 3.5 会话作用域门禁与改动过滤

工作区改动按四类处理：

1. 当前会话分区文件；
2. 其他活跃会话分区文件；
3. 共享文档：需求文档（`paths.requirementsFile`）、`specsDir`、`adrDir` 与 `docs/flow`；
4. 未归属路径。

规则：

- `verify`/`finish` 只对“当前会话分区 + 共享文档 + 账本/会话文件”执行作用域、touches、`docsMap`、意图硬门、行为、测试与 UI 检查；其他活跃会话分区内的改动从本会话检查中排除。
- 未归属路径仍按 V1.0 规则报错；账本合法性、配置与会话一致性作为全局检查执行。
- 并行会话存在（`sessions` 中出现非 `default` 会话）或 `sessions.json` 解析错误时，`verify`/`finish`/`pre-commit` 在检查列表第 3 项插入 `会话一致性` 检查；仅默认会话时保持 V1.0 的 11/14 项检查数量与输出。`doctor` 始终输出 `会话一致性`。
- `finish` 只针对当前会话的当前任务与归属任务状态；其他会话的 `in_progress` 不阻塞本会话收工；收工目标找不到时非默认会话提示 `未找到可收工任务（当前会话无当前任务且无已完成活跃任务）`。
- 默认会话在无并行会话时行为与 V1.0 一致；非默认会话渲染一致性检查对应各自任务卡文件。

### 3.6 git hooks 会话归属与 pre-push

- `pre-commit`（存在并行会话或会话解析错误时）：
  - 暂存文件先排除共享文档与账本/会话文件，再匹配各活跃会话分区；
  - 归属多个会话或命中多个会话分区时失败：`暂存改动同时属于多个会话：<ids>；请分会话提交`；
  - 仅命中一个会话时按该会话作用域执行渲染一致性、作用域与 touches、`docsMap` 等检查，并输出 `暂存归属: 会话 <id>（暂存文件 N 个）`；
  - 未归属路径由作用域检查报错；纯共享文档/账本暂存按默认会话作用域检查并提示 `共享文档或账本改动，按默认会话检查`；
  - 无并行会话时保持 V1.0 行为与检查项。
- `pre-push`：对全部活跃会话（`default` 优先，随后按 `sessions.json` 顺序的非默认活跃会话）分别输出等价 `verify` 的会话作用域检查；全局事实（git 只读查询、会话/账本读取）与全局检查（扩展、测试命令、UI、残留进程）在一次执行内共享，扩展/测试/UI/残留仅实际执行一次，各会话仍按自身作用域输出等价检查；输出总标题后按 `会话 <id>` 分组打印，任一失败即阻止推送。仅默认会话（或无并行会话）时输出与 V1.0 等价。
- 会话解析失败时 `pre-commit`/`pre-push` 通过 `会话一致性` 失败阻止提交/推送。

### 3.7 错误码

| 场景 | 退出码 |
|---|---|
| 参数、选项、会话 ID 非法或缺失、会话不存在/已关闭/重复创建、任务认领越权（已被其他会话认领或非归属会话操作）、会话分区冲突 | 2 |
| 需求文档写入失败、`doctor`/`verify`/`finish`/hooks 检查失败 | 1 |
| 正常完成 | 0 |

## 4. 目录布局

项目根目录（默认值均可通过 `flow.config.json` 的 `paths` 覆盖）：

```
<root>/
  flow.config.json              # 套件配置（唯一配置源）
  AGENTS.md                     # 含 dev-flow-kit 标记块的常驻铁律
  CURRENT_TASK.md               # 默认会话任务派生视图，禁止手改
  CURRENT_TASK.<会话ID>.md       # 非默认会话任务派生视图，禁止手改
  tasks/
    index.json                  # 任务索引（唯一入口，保持小巧）
    active/<id>.json            # 单任务完整文件
    archive/YYYY-MM.json        # 已完成归档（按月 JSON 数组）
    legacy/                     # migrate 备份
  docs/
    specs/<主题>.md             # 当前有效行为摘要（唯一权威，保持简短）
    specs/<主题>.history.md     # 只追加的变更历史
    specs/_todo.md              # 老主题补文档待补清单（豁免清单）
    specs/README.md
    adr/_template.md
    adr/NNNN-<主题>.md          # ADR 决策档案
    adr/README.md
    flow/UI_CHECKLIST.md        # UI 手动检查清单模板
    flow/requirements.md        # 用户原始需求原文追加记录（paths.requirementsFile）
  test/ 或 tests/               # 由 language 决定
    contracts/<主题>.contract.test.js 或 test_<主题>_contract.py
    contracts/goldens/<主题>.json
    contracts/_template.contract.test.js.example 或 _template_contract.py.example
  .flow/                        # 运行目录（.flow/.gitignore 忽略 logs/ run/ lock）
    sessions.json               # 并行会话状态（默认会话与各非默认会话记录）
    hook.sh                     # 可选：hooks 调用入口
    run/<runId>.json            # 命令注册表
    logs/<runId>.log            # 后台/中转日志
```

## 5. 任务账本规范

### 5.1 分片结构

- `tasks/index.json`：

```json
{
  "version": 1,
  "current": "T1",
  "updatedAt": "2026-12-28T00:00:00.000Z",
  "tasks": [
    { "id": "T1", "title": "示例", "status": "in_progress", "file": "active/T1.json", "created": "2026-12-28" }
  ]
}
```

- `tasks/active/<id>.json`：单个任务完整对象（详见 5.2）。活跃任务文件应保持小而可编辑。
- `tasks/archive/YYYY-MM.json`：已完成任务按月归档的 JSON 数组；归档任务不再出现在索引中，仍保留完整内容。

### 5.2 任务字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | string | 是 | 唯一标识，匹配 `^[A-Za-z0-9._-]+$` |
| `title` | string | 是 | 任务标题 |
| `status` | string | 是 | `todo` / `in_progress` / `blocked` / `done` |
| `session` | string \| null | 否 | 归属会话；缺失按 `default`，`null` 为未认领/已释放，字符串为归属会话 ID |
| `acceptance` | string | 是 | 用户可直接判定通过/不通过的验收句；不得为空 |
| `created` | string | 是 | ISO 日期 `YYYY-MM-DD` |
| `steps` | array | 是 | 步骤数组，每项见下 |
| `spec` | string | 新任务必填 | 对应 SPEC 路径，如 `docs/specs/example.md` |
| `contracts` | string[] | 新任务必填 | 契约测试路径数组 |
| `requiresAdr` | boolean | 否 | 预测会改行为，收工时必须有新 ADR |
| `adrWaived` | string | 否 | 豁免理由；优先于 `requiresAdr` |
| `infra` | boolean | 否 | 纯基础设施/文档整理任务，可豁免 `spec`/`contracts` 必填 |
| `doneAt` | string | 否 | `task done` 时写入的完成日期 |
| `completedBy` | string | 否 | 完成任务的会话 ID；完成时与 `session: null` 一并写入 |
| `priority` / `next` / `relatedBugs` 等 | - | 否 | 允许保留的附加字段 |

步骤字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | string | 是 | 步骤标题 |
| `status` | string | 是 | `todo` / `done` |
| `touches` | string[] | 是 | 本步骤预期改动的路径前缀清单（可为空数组，但建议声明） |

拒绝旧版 `text/done` 与 `title/status` 并存的混用形态；迁移时统一转换为上述字段。

### 5.3 字段强制规则

- 所有任务：`id/title/status/acceptance/created/steps` 必填；`acceptance` 非空；步骤 `title` 非空、`touches` 为字符串数组。
- 索引条目必须与 `active/<id>.json` 一致（id、status、file、session）；孤立 active 文件、缺失文件、重复 id 均为错误。
- `session`/`completedBy` 引用必须指向合法会话；活跃任务不得归属已关闭会话；`completedBy` 必须是非空字符串且引用存在的会话（允许已关闭）。
- 新任务（`created >= ledger.intentRequiredSince`，默认 `2026-10-05`）且未设 `infra: true`：`spec` 与 `contracts` 必填，且 `spec` 文件与每个 `contracts` 路径必须存在（`finish`/`verify` 校验）。
- `done` 步骤若 `touches` 非空：至少一个声明前缀必须命中工作区改动（diff/status）或 HEAD 已提交文件；无 git 仓库时降级为警告跳过。
- 任务声明的 `touches` 并集是本次改动的代码作用域：工作区未提交改动中，代码路径必须落在并集内，或落在 `scope.allowPaths`（默认 `docs/`、`README.md`、`AGENTS.md`、`CHANGELOG.md`、`flow.config.json`）或账本文件内；越界即失败。非 git 仓库跳过。

### 5.4 归档规则

- `flow finish` 通过后自动执行归档：`status=done` 且 `doneAt` 距今天数超过 `archive.afterDays`（默认 7）的活跃任务移入 `archive/YYYY-MM.json`，并从索引与 active 删除。数据只移动不丢失。
- `flow task archive [--days N] [--all]` 可手动触发；`--all` 归档全部已完成任务。
- 无 `doneAt` 的任务不自动归档（可用 `--all`）。
- 归档任务若为 `current` 则清空 `current` 并重渲染任务卡；若非默认会话的 `currentTaskId` 指向被归档任务，则同步清空并更新时间戳。

### 5.5 旧账本迁移

`flow migrate [--from <路径>]`：

- 读取旧版单文件 `tasks.json`（`{current, tasks:[...]}`）。
- 原文件原样备份到 `<tasksDir>/legacy/tasks.backup.json`（冲突时追加时间戳），不删除原文件。
- 归一化字段：`status` 非法值映射/回退、`acceptance` 数组转字符串、步骤 `text/done` 转 `title/status`、`touches` 补齐为空数组、缺失验收句填写占位并警告。
- 旧账本中所有 `done` 任务按 `doneAt`（缺失用 `created`）月份直接写入归档；其余任务写入 active 与 index。
- 若当前分片账本已存在（`<tasksDir>/index.json`）则报错退出（退出码 1，不覆盖）。
- `current` 仅在对应任务仍活跃时保留，否则清空并提示。
- 迁移后若缺少 `.flow/sessions.json` 则创建默认会话；旧任务缺失 `session` 字段保持缺失并按默认会话归属兼容。
- 项目没有 `flow.config.json` 时：打印“提示：未找到 flow.config.json，使用默认 node 配置执行迁移（可随后运行 flow init）”，按默认路径迁移；配置存在但解析/校验失败时退出 2（不写任何账本）。
- 旧账本缺失、JSON 解析失败或结构不含 `tasks` 数组时退出 1；重复 id 自动改名并警告；缺合法 `id` 自动生成；空 `title`/`acceptance` 填占位并警告；`created` 缺失或非法用当天日期并警告。
- `migrate` 不修改也不删除原 `tasks.json`；备份文件冲突时追加 `YYYYMMDD-HHMMSS`（必要时再加序号）。

## 6. 意图锚定

### 6.1 SPEC（两层）

- `<主题>.md` 是当前有效行为摘要：简短、唯一权威、在有行为变化时更新。包含当前行为、明确不改变项、最后更新与关联 ADR。
- `<主题>.history.md` 是只追加的完整历史，永不修改旧条目。每条以 `## YYYY-MM-DD ` 开头：

```markdown
## 2026-10-05 goldens 内容变化

- 为什么改：补 3 条相似用户场景
- 改了什么：goldens 由 20 条增至 23 条
- 明确不改：冷启动回退逻辑
- 关联 ADR：0023（纯文档整理可省略）
```

- `start` 打印当前任务关联 SPEC 摘要全文与 history 最后一条。
- 纯文档整理不需要 ADR，但必须在 history 追加一条并注明“无行为变化”。

### 6.2 契约与 goldens

- goldens 文件路径：`<goldensDir>/<主题>.json`。最小合法结构：

```json
{ "eps": 1e-6, "cases": [ { "name": "示例", "input": {}, "expected": {} } ] }
```

也兼容纯数组 `cases`；空 `cases` 是合法中间状态（契约测试通过，`finish`/`verify` 提示未锚定）。
- 契约测试只做输入输出比较断言，不写业务逻辑；模板内置递归近似比较 `deepApprox`：
  - 数字用 `|a-b| <= eps`（`eps` 取 goldens 文件头或默认 `1e-6`）；
  - 字符串、布尔、null 严格相等；
  - 对象/数组递归比较，键集合必须一致。
- 命名：Node 为 `<主题>.contract.test.js`，Python 为 `test_<主题>_contract.py`，位于 `<contractsDir>/`。
- **goldens 任何字节变化（含首次创建）都必须有本轮新增 ADR**，先于实现或随实现一起提交。`goldensDir` 下以 `_` 开头的模板文件（如 `_template.json`）不参与变化判定。
- “本轮新增 ADR”只统计相对 `HEAD` 新增的 `NNNN-*.md`（非 git 仓库时该门禁降级）；修改已有 ADR 文件不计入新增，但新增 ADR 必须包含完整的四节标题（状态、背景、决策、后果）。

### 6.3 ADR

- 使用 `flow new-adr <标题>` 自动分配四位编号（在 `adrDir` 下查找已有 `NNNN-*.md` 最大编号加一），带文件锁且检查目标存在，禁止手写编号覆盖。
- 固定四节：状态、背景、决策、后果（模板 `docs/adr/_template.md`）。背景应包含失败的契约名与版本；决策写明恢复什么行为、参考哪个版本、明确不简化。
- ADR 与代码、账本必须在同一 commit。

### 6.4 行为变化与硬门

统一行为变化口径（`finish` 与 `verify` 共用）：

- 源码删除行数大于 `behavior.deletionThreshold`（默认 10）；或
- 删除函数/类定义：Node 用启发式正则（普通函数、异步函数、类、`const x = () =>`/`function`、`module.exports.x =`、`exports.x =`、方法简写）；Python 用 AST 对比 HEAD 与工作区（更准确，整个文件删除时该文件所有定义计入）；或
- goldens 任何文件变化（含首次创建）。

硬门判定：

1. `goldensChanged && 无新 ADR` → 失败（`adrWaived` 不可豁免）。
2. `behaviorChanged && 无新 ADR` → 失败，除非任务卡有非空 `adrWaived`（放行并打印提示）。
3. `task.requiresAdr && 无新 ADR && 无 adrWaived` → 失败。
4. `behaviorChanged` → 要求对应主题的 `SPEC` 摘要已更新（改动文件包含 `docs/specs/<主题>.md`）：
   - 主题判定：优先任务卡 `spec` 字段；否则用 `intentMap` 源码前缀匹配改动文件；都无法判定则失败并提示补 `spec` 或 `intentMap`。
   - 主题列在 `docs/specs/_todo.md` 未勾选项（`- [ ] 主题`）时，SPEC 更新可豁免（ADR 仍必须）。
5. 每次 `finish`/`verify` 提示 `_todo.md` 未勾选项数量，以及“已有 SPEC 但清单未划掉”的项；不阻塞。

## 7. 门禁与命令契约

### 7.1 子命令

全局选项：`--session <id>`（等价环境变量 `FLOW_SESSION`；默认 `default`），可置于子命令前或后；`--` 之后参数透传，不参与选项解析。

| 命令 | 作用 |
|---|---|
| `flow init [--lang node\|python] [--merge-agents] [--install-hooks]` | 初始化配置、目录、模板、初始账本、会话文件与渲染文件 |
| `flow doctor` | 自检环境、配置、账本、会话一致性、渲染、hooks、AGENTS 标记；有 FAIL 退出 1 |
| `flow start [--recover] <原始需求>` | 会话开场：强制把原文追加到需求文档，再重建上下文；非默认会话不存在时自动创建；缺原文退出 2，写入失败退出 1 |
| `flow session new [--id <id>]` / `list [--all]` / `show <id>` / `claim <id>` / `close <id> [--force]` | 会话管理、任务独占认领与关闭释放 |
| `flow task add ...` | 登记任务并按当前会话认领、设为当前任务，自动渲染对应任务卡 |
| `flow task list` | 列出活跃任务，并标记全局 `--session` 指定会话的当前任务 |
| `flow task render [--session <id>]` | 按当前会话账本重新渲染对应任务卡 |
| `flow task done <id>` | 完成归属当前会话的任务、写入 `doneAt`/`completedBy`、释放归属、清空当前任务并渲染 |
| `flow task archive [--days N] [--all]` | 归档过期已完成任务并同步会话当前指针 |
| `flow step <id> <序号> <done\|todo>` | 更新步骤状态并渲染（校验当前会话归属与分区冲突） |
| `flow finish [--session <id>]` | 收工门禁：默认会话 11 项公共检查 + 收工任务定位 + 任务状态 + 账本同步（共 14 项），并行时增加会话一致性（15 项）；只针对当前会话任务，通过后自动归档 |
| `flow verify [--session <id>]` | 与 finish 相同的公共检查（并行时含会话一致性），不做收工额外检查、不自动归档 |
| `flow hook pre-commit\|pre-push` | git hooks 使用的内部入口（暂存归属、全会话 pre-push） |
| `flow new-adr <标题>` | 生成下一编号 ADR |
| `flow audit` | 五项月检（警告制，不阻塞） |
| `flow migrate [--from 文件]` | 旧单文件账本一次性迁移并补建会话文件 |
| `flow run [--timeout N] [--bg] -- <命令...>` / `flow run ps` / `flow run stop <id>` | 统一命令中转：超时树杀、后台日志与注册表 |

### 7.2 检查项（finish 与 verify 共用，`hook` 按档位取子集）

仅默认会话时共 11 项公共检查；存在并行会话或会话文件解析错误时，在第 2 项账本结构之后插入 `会话一致性` 作为第 3 项，后续项顺延为 12 项。

1. 配置有效；
2. 账本结构有效（索引、任务字段、活跃文件一致、无重复/孤立/缺失）；
3. 会话一致性（仅并行/会话错误时出现）：会话文件结构、ID、引用、非默认当前任务与任务卡、分区重叠；
4. `CURRENT_TASK.md` 或当前会话任务卡与账本渲染完全一致；
5. 作用域与 touches（done 步骤命中、改动不越界）；
6. 文档同步映射 `docsMap`（匹配改动时要求至少一个 `requireChanged` 文档被改动，`requiredDocs` 必须存在）；
7. 新任务 `spec`/`contracts` 必填与存在性（`infra` 除外；仅校验当前会话归属或完成的任务）；
8. 意图硬门（6.4）；
9. 扩展检查 `checks`（配置的命令，非零即失败）；
10. 测试命令（`commands.test`，必须退出 0；`hook pre-commit` 在纯文档提交时跳过，否则用 `fastTest` 或 `test`）；
11. UI 检查（配置 `commands.uiCheck` 则执行且必须退出 0，否则仅提示手动核对）；
12. 残留进程（注册表中仍存活的进程为失败；死亡条目自动清理）。

`finish` 额外检查（仅默认会话时共 14 项；并行时含 `会话一致性` 共 15 项）：

- **收工任务定位**：取当前会话的当前任务；否则取当前会话最近完成（按 `doneAt`，默认兼容旧任务缺失 `completedBy`，非默认要求 `completedBy == sessionId`）的活跃任务；都没有则失败。目标任务的 `status` 不是 `done` 时只输出提示（“通常应先 flow task done”），不因此失败，最终以“无 in_progress 任务”项决定；
- 不存在当前会话归属且 `status=in_progress` 的活跃任务（其他会话的 `in_progress` 不阻塞本会话）；
- 若 git 仓库存在 HEAD：相对 HEAD 至少有一个账本文件（`tasks/**` 或当前会话任务卡 `CURRENT_TASK.md` / `CURRENT_TASK.<sessionId>.md`）改动，确保任务状态与代码同 commit；无 HEAD 或非 git 仓库降级为警告/提示。提交后工作区干净时此项失败，因此应在提交前运行 `finish` 或提交前校验。

### 7.3 hooks 分层

- `pre-commit`：快速检查
  - 禁止只提交账本文件（暂存区全部位于账本/会话文件且不含共享文档/代码时失败，除非配置 `hooks.allowLedgerOnly=true`）；
  - 存在并行会话（或会话文件错误）时增加 `暂存归属` 与会话一致性检查：排除共享文档与账本后，暂存路径命中多个会话分区或分属多个会话即失败 `暂存改动同时属于多个会话：...；请分会话提交`；单会话归属按该会话作用域校验并提示 `暂存归属: 会话 <id>（暂存文件 N 个）`；纯共享文档/账本按默认会话检查；未归属路径由作用域检查报错；无并行会话时保持 V1.0 输出与检查项；
  - 账本结构 +（并行时）会话一致性 + 当前会话渲染一致性；
  - 作用域与 touches、`docsMap` 的所述门禁；
  - 若暂存区全部为 `.md/.txt/.rst` 文档则跳过测试；否则运行 `commands.fastTest`（若配置）或 `commands.test`；
  - 执行 `checks` 中 `fast=true` 的扩展检查。
- `pre-push`：对全部活跃会话（`default` 优先，随后非默认活跃会话）分别输出等价 `flow verify` 的会话作用域检查（并行时含会话一致性）；全局事实与扩展/测试/UI/残留检查单次执行并在会话间复用，会话作用域检查逐会话计算，任一失败即退出 1；无并行会话时等价 V1.0 单次 `verify`。
- 非 git 仓库无法取得暂存区，`hook pre-commit` 以失败退出（退出码 1）；`hook` 参数缺失/非法/多余时退出 2。
- 安装：`flow init --install-hooks` 生成 `.flow/hook.sh` 并写入 `.git/hooks/pre-commit`、`pre-push`；hook 脚本调用套件 CLI 的绝对路径，项目移动后重新运行 init 即可。

### 7.4 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 通过 / 成功 |
| 1 | 门禁失败 / 命令失败 |
| 2 | 用法错误、配置缺失/无效、会话非法/不存在/已关闭、认领越权或会话分区冲突 |
| 124 | `run` 命令超时（已杀进程树） |
| 127 | 命令无法启动（可执行文件不存在等） |

### 7.5 配置 `flow.config.json`

```json
{
  "version": 1,
  "language": "node",
  "paths": {
    "tasksDir": "tasks",
    "currentTaskFile": "CURRENT_TASK.md",
    "specsDir": "docs/specs",
    "adrDir": "docs/adr",
    "testsDir": "test",
    "contractsDir": "test/contracts",
    "goldensDir": "test/contracts/goldens",
    "flowDir": ".flow",
    "requirementsFile": "docs/flow/requirements.md",
    "sourceRoots": ["src"]
  },
  "commands": {
    "test": ["{node}", "--test"],
    "fastTest": [],
    "uiCheck": []
  },
  "docsMap": [
    {
      "match": "src/**",
      "requireChanged": ["docs/changelog.md"],
      "requiredDocs": []
    }
  ],
  "checks": [
    { "name": "示例扩展检查", "command": ["{python}", "-m", "unittest", "discover", "-s", "tests"], "fast": false }
  ],
  "intentMap": { "示例主题": ["src/example/"] },
  "scope": { "allowPaths": ["docs/", "README.md", "AGENTS.md", "CHANGELOG.md", "flow.config.json"] },
  "behavior": { "deletionThreshold": 10 },
  "archive": { "afterDays": 7 },
  "ledger": { "intentRequiredSince": "2026-10-05" },
  "audit": { "staleDays": 30, "sharedExceptions": ["common", "shared", "utils", "lib"] },
  "hooks": { "allowLedgerOnly": false },
  "run": { "defaultTimeout": 60 }
}
```

- 命令数组支持占位符：`{node}`（当前 Node 可执行文件）、`{python}`（当前 Python 解释器）、`{root}`（项目根目录）；避免 shell 引号问题，一律以参数列表执行，不经过 shell。
- `language` 仅决定 `init` 默认目录/模板/默认测试命令；具体项目测试命令可在 `commands.test` 覆盖。
- `checks[].fast=true` 表示该扩展检查也参与 `hook pre-commit`。
- Python 版默认 `testsDir="tests"`、`contractsDir="tests/contracts"`、`goldensDir="tests/contracts/goldens"`，默认测试命令 `["{python}", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"]`（Node 版默认 `testsDir="test"`，`["{node}", "--test"]`）。

## 8. 文档同步映射

`docsMap` 每条包含：

- `match`：glob（支持 `**`、`*`、`?`），命中工作区改动文件时触发；
- `requireChanged`：至少一个路径必须同时出现在改动文件中（无 git 仓库时降级警告）；
- `requiredDocs`：无论是否触发，这些文件存在性必须在门禁中通过（缺失即失败）。

注意：`finish`/`verify` 的改动集合为 `git status --porcelain` 中的未提交改动（含暂存与未跟踪）；提交后工作区干净，无 git 仓库时相关 diff 门禁降级为警告跳过（账本、配置、文件存在性检查仍执行）。

## 9. 进程治理

- 所有可能长时间运行或启动子进程的命令应通过 `flow run [--timeout N] -- <命令...>` 执行；默认超时 `run.defaultTimeout`（60 秒）。
- 超时必须终止整个进程树：Windows 用 `taskkill /PID <pid> /T /F`（Python 版同时优先使用 Job Object `KILL_ON_JOB_CLOSE`，异常时降级 taskkill）；POSIX 用进程组 `SIGKILL`。
- `--bg`：后台启动，日志写入 `.flow/logs/<id>.log`，注册表 `.flow/run/<id>.json` 记录 `id/cmd/pid/startedAt/log`；立即返回 0 并打印 id。
- `flow run ps` 列出注册表及存活状态；`flow run stop <id>` 终止进程树并移除注册表条目。非法 `runId`（如含路径分隔符或 `..`）退出 2；不存在的 `runId` 退出 1。
- `finish`/`verify` 检查注册表：有存活进程即失败（提示 `flow run stop <id>`）；已死亡条目自动清理并提示；无法解析或缺少必要字段的注册表文件按失败处理（`run ps` 对其仅警告并仍退出 0）。
- `run` 退出码：前台命令透传子进程退出码；超时退出 124；启动失败（可执行文件不存在）退出 127；后台启动失败同样退出 127 且不留下注册表条目。用法错误（`--timeout` 非正数、缺命令、未知选项等）退出 2。
- 测试辅助：Node 模板提供 `safeSpawn` 注册表与退出清理；Python 模板提供 `managed_subprocess` 上下文管理器（测试内启动的子进程必须在 finally/after 中终止，禁止裸 spawn 泄漏）。
- 进程检查仅针对套件注册表中的进程，不扫描、不误杀用户其他 Node/Python 进程。

## 10. 意图审计（`flow audit`，警告制）

每月或大改前运行一次（不进 finish），五项：

1. **新鲜度**：每个主题 `<主题>.md` 与 `<主题>.history.md` 较晚的最后提交时间（`git log -1 --format=%cI`，不用 mtime）与对应源码（`intentMap` 前缀或默认 `src/<主题>`）最后更新时间差超过 `audit.staleDays`（30 天）则警告。
2. **契约存在性**：每个主题是否有对应契约测试文件（按语言命名规则）。
3. **goldens 与契约脱节**：goldens 文件最后更新时间与契约测试最后更新时间差超过 30 天，或任一方缺失则警告。
4. **ADR 编号**：`adrDir` 下四位编号是否连续；跳号/重复只警告。
5. **映射覆盖**：`intentMap` 是否覆盖 `sourceRoots` 下所有顶层目录/文件；`audit.sharedExceptions`（默认 common/shared/utils/lib）豁免，不要求映射。无源码目录时跳过并提示。

`audit` 正常退出码为 0（即使有 WARN）；配置或内部错误可非零（配置缺失/无效退出 2）。

## 11. 中文、编码与通用约束

- 所有文档、脚本输出、注释使用中文；文件统一 UTF-8（无 BOM，LF 换行）。
- 路径拼接与 JSON 读写使用标准库；禁止硬编码盘符与 C 盘临时目录。
- 文件写入采用“临时文件 + 原子替换”；账本、ADR 编号、迁移、归档写入必须持有文件锁（`.flow/lock`）。
- 禁止使用任何删除用户数据的方式完成“修复”；迁移保留旧文件备份；归档移动数据不丢内容。
- 不引入第三方运行时依赖：Node 18+ 标准库（`node:test` 自测），Python 3.9+ 标准库（`unittest` 自测，可用 pytest 运行）。

### 11.1 非 git 仓库降级口径

工作区不是 git 仓库时：作用域与 touches、`docsMap` 改动触发、意图硬门、账本相对 `HEAD` 同步等依赖 diff 的检查降级为 `[警告]` 并继续执行；配置、账本结构、会话一致性（并行时）、渲染一致性、新任务资料存在性、`requiredDocs`、扩展检查、测试命令、UI 检查、残留进程仍按正常规则执行并决定退出码。`hook pre-commit` 在非 git 仓库下直接失败。

### 11.2 双语言实现差异说明

- 两版命令面、输出结构、退出码与生成文件一致；时间戳/`updatedAt`/日期字段随运行时刻自然不同。
- 行为变化检测：Node 用启发式正则识别被删除的函数/类定义；Python 用 AST 对比 `HEAD` 与工作区（更准确）。
- 超时树杀：Node 在 Windows 使用 `taskkill /PID <pid> /T /F`、POSIX 用进程组；Python 在 Windows 优先 Job Object `KILL_ON_JOB_CLOSE`，失败时降级 `taskkill`，POSIX 用进程组。
- `{python}` 占位符：Node 版解析顺序为 `FLOW_PYTHON` 环境变量 → Windows `py/python/python3`、POSIX `python3/python`；Python 版为 `FLOW_PYTHON` → 当前解释器。`{node}`：Node 版为当前 `process.execPath`；Python 版为 `FLOW_NODE` → `PATH` 中 `node`。

## 12. 测试策略与验收

- Node 自测：`node --test node/selftest/core.test.js node/selftest/workflow.test.js node/selftest/tools.test.js node/selftest/sessions.test.js`（或在 `node/` 下 `npm test`）；Python 自测：`python -m unittest discover -s python/tests -p "test_*.py"`（在 `python/` 下也可 `python -m unittest discover -s tests -p "test_*.py"`）。
- 两版使用同一组场景验证（Node 与 Python 各 24 项）：初始化、任务登记、步骤推进、原始需求强制记录（缺原文退出 2、原文逐字节追加、跨次保留、自定义路径、写入失败退出 1）、意图硬门、docsMap、touches、迁移、审计、ADR、进程超时与残留、hooks、并行会话生命周期与认领、会话分区冲突、会话作用域 verify/finish、pre-commit 暂存归属与 pre-push 全会话检查（含多会话共享检查仅执行一次测试命令）、doctor 会话校验、归档会话指针同步，以及性能回归（verify git 调用收敛、audit 历史查询合并）。
- 跨语言一致性：运行 `python scripts/session_parity.py`，在 `.flow-selftest/parity/` 下建立 Node 与 Python 两个独立 git 项目，执行相同并行会话、任务、门禁与会话关闭流程，比较归一化后的退出码、输出、`sessions.json`、任务卡、任务 JSON 与需求文档；脚本成功输出 `跨语言一致性验证通过` 并退出 0。
- 迁移验收只操作 `dev-flow-bundle/tasks.json` 的临时副本，不修改原包。
- 兼容性：Linux/macOS 使用 PATH 中 `python3`/`python`；Windows 支持 `py`/`python`/`python3`。完整矩阵在 Node 18/20/22/24 与 Python 3.9–3.14 下执行。

## 13. 版本与演进

- 标准与两版实现同版本号（当前 1.2，CLI 版本号 1.2.0）；改动规范必须同步修改 `FLOW_STANDARD.md`、`node/`、`python/` 与两边自测。
- V1.2 性能优化：单次执行内缓存 git 只读查询；pre-push 多会话共享全局事实与全局检查（扩展、测试命令、UI、残留进程仅实际执行一次）；glob 编译与路径规则缓存、集合去重；`flow audit` 同主题多路径历史查询合并。不新增配置项，不改变命令面、输出格式、检查项顺序与退出码。
- V1.1 新增并行会话：会话文件与 `session` 管理命令、任务独占认领、非默认任务卡、会话分区冲突校验、会话作用域门禁与改动过滤、hooks 归属与全会话 pre-push、doctor 会话校验与归档同步。
- 后续扩展：可选视觉回归钩子、更多语言适配器（通过 `flow.config.json` 命令配置）均以不破坏现有单会话/并行会话契约为前提。
