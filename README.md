# dev-flow-kit

通用开发流程套件：语言无关的流程标准 + Node 与 Python 两版零第三方依赖实现（命令、输出结构、退出码同构）。

- 规范全文：`FLOW_STANDARD.md`（唯一规范源）
- 配置示例：`flow.config.example.json`
- 共用模板：`templates/`
- 共享夹具：`fixtures/`
- Node 实现：`node/`（需要 Node 18+）
- Python 实现：`python/`（需要 Python 3.9+）
- 自测：`node/selftest/`、`python/tests/`
- 许可证：MIT（见 `LICENSE`）

## 适用范围

- 适用于使用 Git 的 Node.js、Python 项目，以及可通过 `flow.config.json` 适配命令与路径的其他语言项目。
- 适用于单个代码仓库内需要强制记录原始需求、维护 SPEC/history/ADR/契约、控制任务账本规模、执行收工/提交门禁，以及同一工作区内任务级并行会话协作的开发流程。
- 运行环境需要 Git；Node 版需要 Node 18+，Python 版需要 Python 3.9+；不依赖网络、远端 CI 或第三方运行时依赖。
- 不负责业务实现、内建浏览器视觉回归或项目特定校验器；项目测试、UI 检查与额外校验通过 `commands` 和 `checks` 扩展钩子接入。
- 不自动执行 `git commit` / `git push`，不删除用户文件；非 Git 仓库下依赖 diff 的门禁降级为警告，`hook pre-commit` 会直接失败。

## 已测试平台

以下平台已通过全量自测；跨语言一致性验证（`python scripts/session_parity.py`）已在本地通过：

| 平台 | 运行时 | 验证情况 |
|---|---|---|
| Windows（PowerShell 5.1 / Git Bash） | Node.js 24.12.0、Python 3.14.3、Git 2.52.0 | Node 24 项与 Python 24 项全量自测；真实 git hook 与跨语言一致性验证通过 |
| Debian 13（Linux 虚拟机） | Node.js 18/20/22/24、Python 3.9–3.14 | 各解释器下 Node/Python 全量自测通过 |

## 它解决什么

1. 会话上下文黑箱与压缩后失忆：`flow start "<用户原始需求原文>"` / `flow start --recover "<用户原始需求原文>"` 一条命令强制记录原始需求并重建任务、SPEC、history、契约与 git 快照；缺原文 `start` 拒绝运行。
2. 文档与意图腐烂：SPEC + history + goldens 契约 + ADR 锚定长期意图，`finish` / `verify` 机器门禁强制执行。
3. 任务账本膨胀：账本分片为 `tasks/index.json` + `tasks/active/<id>.json` + `tasks/archive/YYYY-MM.json`，不再手改大 JSON。
4. 流程漂移与测试作弊：hooks、统一命令中转 `flow run`（超时树杀、后台日志、残留进程检查）。
5. 并行会话：V1.1 支持同一工作区内任务级并行（会话隔离、任务独占认领、分区冲突拒绝、会话作用域门禁、全会话 pre-push）。

V1.1 不引入 git worktree；不做自动 commit/push，不删除用户文件，不内建浏览器视觉回归。

## 快速开始

在目标项目根目录执行（`<kit>` 为本套件所在目录，建议用绝对路径；也可以把 `flow` 设为别名）：

```bash
# Node 版
node <kit>/node/bin/flow.js init --lang node --merge-agents --install-hooks

# Python 版
python <kit>/python/flow.py init --lang python --merge-agents --install-hooks
```

`init` 会生成 `flow.config.json`、`AGENTS.md`（带 dev-flow-kit 标记块）、`CURRENT_TASK.md`、分片账本、`.flow/sessions.json`、`docs/specs` 与 `docs/adr` 模板、契约测试模板与 `docs/flow/UI_CHECKLIST.md`。已存在的 `flow.config.json` 不会被覆盖；账本已存在时也不会被重置。

日常流程：

```bash
flow task add --title "实现示例" --acceptance "verify 输出通过" --spec docs/specs/demo.md \
  --contracts test/contracts/demo.contract.test.js          # 登记任务并设为当前任务
flow start "用户原始需求原文"                                  # 会话开场（必须带原文，自动追加到需求文档）
flow step task-1 1 done                                      # 推进步骤（1 起始）
flow new-adr "行为变更说明"                                  # 改行为或 goldens 前先生成 ADR
flow task done task-1                                        # 标记完成
flow finish                                                  # 收工门禁（14 项），通过后自动归档
```

> 提交前运行 `finish`；`finish` 会检查“相对 HEAD 有账本改动”，提交后工作区干净时该项会失败，改用 `flow verify` 做公共 11 项检查。

## 命令一览

全局选项：`--session <id>` 或环境变量 `FLOW_SESSION` 选择当前会话（默认 `default`，优先级 `--session` > `FLOW_SESSION` > `default`），可放在子命令前或后；`--` 之后参数透传。

| 命令 | 说明 |
|---|---|
| `init [--lang node\|python] [--merge-agents] [--install-hooks]` | 初始化项目、模板、账本、会话文件与可选 hooks |
| `doctor` | 自检环境、配置、账本、会话一致性、渲染、hooks、AGENTS 标记 |
| `start [--recover] <原始需求>` | 会话开场：强制把用户原始需求全文追加到需求文档，再输出需求记录、任务卡、SPEC 摘要、history 最后一条、契约元信息、残缺清单、git 快照；非默认会话不存在时自动创建；缺原文/空白退出 2，写入失败退出 1 |
| `session new [--id ID]` / `session list [--all]` / `session show <id>` | 创建、列出、查看会话 |
| `session claim <任务id>` | 当前会话独占认领任务（校验归属与分区冲突） |
| `session close <id> [--force]` | 关闭会话；默认拒绝仍有当前/未完成任务，`--force` 释放全部归属任务 |
| `task add [--json <JSON或文件路径>] [--id ID] [--title 标题] [--acceptance 验收句] [--spec 路径] [--contracts 路径[,路径]] [--step 步骤标题] [--steps "每步;每步"] [--infra] [--requires-adr] [--adr-waived 理由] [--created YYYY-MM-DD]` | 登记任务并归属当前会话、设为当前任务（`--json` 可给出完整任务对象或步骤 `touches`） |
| `task list` | 列出活跃任务并标记当前会话当前任务 |
| `task render` | 按账本重新渲染当前会话任务卡（默认 `CURRENT_TASK.md`，非默认 `CURRENT_TASK.<sessionId>.md`） |
| `task done <id>` | 完成归属当前会话的任务、写入 `doneAt`/`completedBy`、释放归属、清空当前任务并渲染 |
| `task archive [--days N] [--all]` | 归档已完成任务并同步会话当前指针 |
| `step <id> <序号> <done\|todo>` | 更新步骤状态（校验归属与分区冲突）；第一步 done 时任务自动变为 `in_progress` |
| `finish` | 收工门禁：默认会话 11 项公共检查 + 收工任务定位 + 任务状态 + 账本同步（14 项；并行时含会话一致性 15 项），只针对当前会话任务，通过后自动归档过期 done 任务 |
| `verify` | 与 finish 相同的公共检查（并行时含会话一致性），不做收工额外项、不自动归档 |
| `hook pre-commit\|pre-push` | git hooks 内部入口（暂存归属校验、pre-push 全会话检查） |
| `new-adr <标题>` | 按 `NNNN-` 自动编号生成四节 ADR |
| `audit` | 五项月检（警告制，正常退出 0） |
| `migrate [--from 路径]` | 一次性迁移旧单文件 `tasks.json` 为分片账本并补建会话文件 |
| `run [--timeout N] [--bg] -- <命令...>` | 统一命令中转：超时树杀、后台日志与注册表 |
| `run ps` / `run stop <runId>` | 查看后台进程 / 终止进程树并清理登记 |
| `--version` / `--help` | 版本与用法 |

退出码：`0` 通过；`1` 门禁失败或命令失败；`2` 用法/配置/会话非法、会话不存在或已关闭、任务认领越权、会话分区冲突；`124` `run` 超时（已树杀）；`127` 启动失败。

## 配置

复制 `flow.config.example.json` 为项目根的 `flow.config.json` 后按需修改（`init` 会自动生成带默认值的配置）。常用项：

- `language`：`node` 或 `python`，只决定默认目录与默认测试命令。
- `paths`：`tasksDir`、`currentTaskFile`、`specsDir`、`adrDir`、`testsDir`、`contractsDir`、`goldensDir`、`flowDir`、`requirementsFile`（默认 `docs/flow/requirements.md`）、`sourceRoots`。
- `commands`：`test`、`fastTest`、`uiCheck`；命令以参数数组表示，不经过 shell，支持 `{node}`、`{python}`、`{root}` 占位符。
- `docsMap`：`match` / `requireChanged` / `requiredDocs`，源码改动触发文档同步检查。
- `checks`：项目特定扩展检查，`{name, command, fast}`；`fast: true` 的检查也参与 `hook pre-commit`。
- `intentMap`：主题到源码路径前缀的映射，用于意图门禁与 audit。
- `scope.allowPaths`、`behavior.deletionThreshold`、`archive.afterDays`、`ledger.intentRequiredSince`、`audit.staleDays`、`audit.sharedExceptions`、`hooks.allowLedgerOnly`、`run.defaultTimeout`。

完整语义见 `FLOW_STANDARD.md` 第 6、7、10 节与 `flow.config.example.json`（并行会话见第 3 节）。

## 原始需求记录

`start` 必须且只能带一段非空原始需求文本，`--recover` 同样必须带原文：

```bash
flow start "会话开始必须把用户提供的需求原文本写入一个文档"
flow start --recover "压缩后继续：原始需求原文"
flow start -- "--以短横线开头的原文"   # 原文以 -- 开头时用 -- 结束选项解析
```

- 默认追加写入 `docs/flow/requirements.md`，可通过 `paths.requirementsFile` 修改。
- 只追加不覆盖；首次自动创建目录与文件头，写入受 `.flow/lock` 文件锁保护。
- 每条记录包含 UTC 时间、模式（`normal` / `recover`）、记录 ID、一行 HTML 注释中的 JSON 元数据（`schema/id/recordedAt/mode/taskId`），以及用动态长度代码围栏逐字节保留的原文全文。
- 元数据 JSON 是后续扩展位：新增字段只追加键，不改旧记录；写入逻辑集中在独立模块（Node `requirements.js` / Python `requirements.py`）。
- 缺少原文、空白或参数多于一段退出 2；写入失败退出 1 且不输出开场内容。

## 并行会话

V1.1 支持同一工作区内的任务级并行会话（不引入 git worktree），任务独占认领，默认会话行为与 V1.0 兼容：

```bash
flow session new --id alpha
flow session new --id beta
flow start --session alpha "实现模块 A"          # 不存在时也会自动创建非默认会话
flow task add --session alpha --json task-a.json # 归属会话 alpha，渲染 CURRENT_TASK.alpha.md
flow session list                                # 查看活跃会话及当前任务
flow session show alpha
flow session claim <任务id> --session beta       # 归属/分区冲突退出 2
flow verify --session alpha                      # 只检查 alpha 分区 + 共享文档
flow finish --session beta                       # 只受 beta 自己的 in_progress 阻塞
flow session close alpha --force                 # 释放归属任务并关闭，已关闭 ID 不可复用
```

- 会话文件：`.flow/sessions.json`（`version: 1`），ID 匹配 `^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$`；`default` 始终活跃且不可关闭；已关闭 ID 不可复用。
- 当前任务：默认会话以 `tasks/index.json` 的 `current` 为唯一来源，`sessions.json` 中 `default.currentTaskId` 保持 `null`；非默认会话保存在自身记录的 `currentTaskId`。
- 任务归属：任务 `session` 字段缺失的旧任务按 `default` 处理，`null` 表示未认领/已释放；`task done` 写入 `completedBy` 与 `session: null` 并清空当前任务。
- 任务卡：默认会话保持 `CURRENT_TASK.md`（与 V1.0 逐字节一致）；非默认会话为 `CURRENT_TASK.<sessionId>.md`，并在任务 ID 后附加 `- 会话: <sessionId>`；空任务卡不附加会话行。
- 分区冲突：会话分区 = 归属该会话的全部步骤 `touches` 并集；活跃会话之间重叠时 `task add`/`session claim`/`step` 退出 2，`verify`/`finish`/`doctor` 通过 `会话一致性` 失败。
- 会话作用域：`verify`/`finish` 只检查当前会话分区 + 共享文档（需求文档、`specsDir`、`adrDir`、`docs/flow`）+ 账本文件，排除其他活跃会话分区改动；未归属路径仍报错。存在并行会话或会话文件解析错误时 `verify`/`finish` 插入 `会话一致性` 作为第 3 项；仅默认会话时保持 V1.0 的 11/14 项检查数量。
- 版本：`--version` 输出 `1.2.0`；不新增配置项。

## git hooks

`flow init --install-hooks` 生成 `.flow/hook.sh` 并安装 `.git/hooks/pre-commit` 与 `pre-push`：

- `pre-commit`：禁止只提交账本（`hooks.allowLedgerOnly=true` 可放行）、暂存归属校验（并行时输出 `暂存归属`；混合会话/命中多个分区失败，未归属路径按作用域失败，纯共享文档/账本按默认会话检查）、账本结构、（并行时）会话一致性与当前会话渲染一致、作用域与 touches、docsMap、纯文档提交跳过测试（否则 `fastTest` 或 `test`）、`checks[].fast=true` 扩展检查。
- `pre-push`：对全部活跃会话分别输出等价 `flow verify` 的会话作用域检查（输出 `会话 <id>` 分组）；全局事实与扩展/测试/UI/残留检查在单次执行内共享并只实际执行一次，各会话作用域检查独立计算，任一失败即阻止推送；无并行会话时等价 V1.0 `verify`（11 项公共检查）。
- hook 脚本记录的是套件 CLI 的绝对路径，项目移动后重新执行 `init --install-hooks` 即可。

## 旧账本迁移

```bash
flow migrate                 # 迁移项目根的 tasks.json
flow migrate --from old/tasks.json
```

- 没有 `flow.config.json` 时按默认 node 配置迁移并给出提示；配置存在但无效则退出 2。
- 原文件保留，备份到 `<tasksDir>/legacy/tasks.backup.json`（冲突加时间戳）。
- 旧 `done` 任务全部按月份写入归档；非 done 写入 active 与 index；重复 id 自动改名，缺字段补占位并警告。
- 分片账本已存在（`<tasksDir>/index.json`）时拒绝覆盖并退出 1。

## 运行命令与进程治理

```bash
flow run -- node --version                  # 前台运行，透传退出码
flow run --timeout 5 -- <命令...>            # 超时退出 124 并终止整个进程树
flow run --bg -- <命令...>                   # 后台启动，日志写 .flow/logs/<id>.log，登记 .flow/run/<id>.json
flow run ps
flow run stop <runId>
```

`finish` / `verify` 会检查注册表中的残留进程：存活进程导致失败，已死亡登记自动清理，无法解析的注册表文件按失败处理。套件不扫描、不误杀注册表之外的进程。

## 自测

在套件根目录执行：

```bash
node --test node/selftest/core.test.js node/selftest/workflow.test.js node/selftest/tools.test.js node/selftest/sessions.test.js  # Node 版，24 项
python -m unittest discover -s python/tests -p "test_*.py"                                                                    # Python 版，24 项
python scripts/session_parity.py                                                                                              # 跨语言一致性验证
```

自测在套件根目录的 `.flow-selftest/` 下创建临时 git 项目（领域与系统临时目录无关），验证：初始化/doctor/AGENTS 合并、任务生命周期与渲染、start 会话开场与原始需求强制记录（缺原文退出 2、原文逐字节追加、恢复模式、自定义路径、写入失败退出 1）、verify/finish 公共与额外检查、作用域/touches/docsMap、扩展检查与 UI 钩子、意图硬门（行为变化/ADR/SPEC/goldens/adrWaived/requiresAdr/阈值/`_todo.md`）、hooks（含真实 `git commit` 触发）、迁移（共享夹具与错误场景）、审计五项（含非 git 降级）、`run`（退出码、超时树杀、后台、ps/stop、异常注册表），以及并行会话生命周期、任务独占认领与独立任务卡、`start` 自动建会话与需求单锁追加、分区冲突拒绝、会话作用域 verify/finish、pre-commit 暂存归属与 pre-push 全会话检查（含多会话共享检查仅执行一次测试命令）、doctor 会话校验，以及单次执行内 git 查询缓存与 audit 历史查询合并。真实 git hook 用例在 Windows（Git Bash）下已验证。

`scripts/session_parity.py` 在 `.flow-selftest/parity/` 下为 Node 与 Python 各建一个独立 git 项目，执行相同的并行会话流程，比较归一化后的退出码与输出、`sessions.json`、任务卡、任务 JSON 与需求文档；通过输出 `跨语言一致性验证通过` 并退出 0。

`fixtures/` 为两版共用的迁移夹具；`scripts/` 为开发期调试、一致性验证与 dist 导出脚本，不属于套件运行路径。

## 目录结构

```
dev-flow-kit/
  FLOW_STANDARD.md          规范全文
  README.md                 本文件
  LICENSE                   MIT 许可证
  flow.config.example.json  配置示例
  templates/                AGENTS 片段、SPEC/ADR/UI 模板、契约与进程辅助模板
  fixtures/                 共享迁移夹具与 goldens 示例
  scripts/                  开发期调试、session_parity.py 跨语言一致性脚本与 export_dist.py 导出脚本
  node/
    bin/flow.js             Node CLI 入口
    lib/                    模块（config/ledger/sessions/render/checks/behavior/process/各子命令）
    selftest/               Node 自测（core/workflow/tools/sessions）
  python/
    flow.py                 Python CLI 入口
    flowlib/                模块（与 Node 同构）
    tests/                  Python 自测（含 test_sessions.py）
```

## 设计边界

- 不捆绑浏览器或视觉回归；UI 检查采用“默认手动清单 `docs/flow/UI_CHECKLIST.md` + 可选 `commands.uiCheck` 钩子”。
- 不设 known-red 已知失败基线，测试必须全绿。
- 项目特定校验通过 `checks` 接入，不写进套件核心。
- 非 git 仓库下依赖 diff 的门禁（作用域、docsMap 改动触发、意图硬门、账本同步）降级为警告，其余检查照常执行；`hook pre-commit` 直接失败。
- 双语言行为以 `FLOW_STANDARD.md` 为准；发现不一致时须同步修改两版实现与两边自测。

## 许可证

本项目采用 MIT 许可证，详见 [LICENSE](LICENSE)。

## 版本

当前版本 1.2.0。修改规范时必须同步更新 `FLOW_STANDARD.md`、`node/`、`python/` 及两边自测。

- 1.2.0：性能优化（单次执行内 git 查询缓存、pre-push 多会话共享全局检查且扩展/测试/UI/残留检查仅实际执行一次、glob 与路径规则缓存及集合去重、audit 合并同主题历史查询）；不新增配置项，不改变命令面、输出格式、检查项顺序与退出码。
- 1.1.0：新增并行会话（`.flow/sessions.json`、`--session`/`FLOW_SESSION`、`session new/list/show/claim/close`、任务独占认领与独立任务卡、分区冲突校验、会话作用域门禁与改动过滤、hooks 暂存归属与全会话 pre-push、doctor 会话校验、归档会话指针同步、跨语言一致性脚本）；默认会话与 V1.0 行为、输出及检查数量兼容。
- 1.0.0：初始版本（单会话 + 文件锁、分片账本、意图硬门、hooks、迁移、审计、进程治理）。
