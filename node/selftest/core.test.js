'use strict';
// 核心命令自测：init/doctor、任务生命周期、new-adr
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const h = require('./helpers.js');

function ok(res, label) {
  assert.equal(res.status, 0, `${label} 应退出 0，实际 ${res.status}：\n${res.output}`);
  return res;
}

function bad(res, code, label) {
  assert.equal(res.status, code, `${label} 应退出 ${code}，实际 ${res.status}：\n${res.output}`);
  return res;
}

function has(res, ...parts) {
  for (const p of parts) {
    assert.ok(res.output.includes(p), `输出应包含 ${JSON.stringify(p)}：\n${res.output}`);
  }
  return res;
}

function no(res, ...parts) {
  for (const p of parts) {
    assert.ok(!res.output.includes(p), `输出不应包含 ${JSON.stringify(p)}：\n${res.output}`);
  }
  return res;
}

test('帮助、版本与基础用法错误退出码', () => {
  const dir = h.tempDir('usage');
  try {
    const help = ok(h.runCli('node', dir, ['--help']), 'help');
    has(help, 'dev-flow-kit（Node 版）1.2.0', 'init', 'run ps');
    const ver = ok(h.runCli('node', dir, ['--version']), 'version');
    assert.equal(ver.stdout.trim(), 'dev-flow-kit 1.2.0');
    bad(h.runCli('node', dir, []), 2, '无参数');
    has(h.runCli('node', dir, ['nope']), '未知命令：nope');
    has(bad(h.runCli('node', dir, ['init', '--lang', 'ruby']), 2, '非法 lang'), '--lang 只能是 node 或 python');
    has(bad(h.runCli('node', dir, ['init', '--unknown']), 2, '未知选项'), '未知选项 --unknown');
    has(bad(h.runCli('node', dir, ['init', '多余参数']), 2, '多余位置参数'), 'init 不接受位置参数');
    has(bad(h.runCli('node', dir, ['doctor', '多余']), 2, 'doctor 参数'), 'doctor 不接受参数');
  } finally {
    h.cleanup(dir);
  }
});

test('init 创建目录与模板，doctor 自检与 AGENTS 合并', () => {
  const dir = h.tempDir('init');
  try {
    const res = ok(h.runCli('node', dir, ['init', '--lang', 'node', '--merge-agents']), 'init');
    has(res, '已创建 flow.config.json（language=node）', '已创建 AGENTS.md（含 dev-flow-kit 铁律）', '初始化完成');
    const cfg = h.readJson(path.join(dir, 'flow.config.json'));
    assert.equal(cfg.version, 1);
    assert.equal(cfg.language, 'node');
    assert.deepEqual(cfg.paths.sourceRoots, ['src']);
    assert.equal(cfg.paths.contractsDir, 'test/contracts');
    assert.deepEqual(cfg.commands.test, ['{node}', '--test']);
    for (const rel of [
      'AGENTS.md', 'CURRENT_TASK.md', 'tasks/index.json',
      'docs/specs/README.md', 'docs/specs/_template.md', 'docs/specs/_todo.md',
      'docs/adr/README.md', 'docs/adr/_template.md', 'docs/flow/UI_CHECKLIST.md',
      'test/contracts/_template.contract.test.js.example',
      'test/contracts/goldens/_template.json', 'test/helpers/safe-spawn.js',
      '.flow/.gitignore',
    ]) {
      assert.ok(fs.existsSync(path.join(dir, rel)), `缺少文件 ${rel}`);
    }
    for (const d of ['tasks/active', 'tasks/archive', 'tasks/legacy', '.flow/logs', '.flow/run']) {
      assert.ok(fs.statSync(path.join(dir, d)).isDirectory(), `缺少目录 ${d}`);
    }
    assert.equal(h.readText(path.join(dir, 'CURRENT_TASK.md')), '# 当前任务\n\n当前没有进行中的任务。\n');
    assert.equal(h.readText(path.join(dir, '.flow', '.gitignore')), 'logs/\nrun/\nlock\n');
    const index = h.readJson(path.join(dir, 'tasks/index.json'));
    assert.equal(index.version, 1);
    assert.equal(index.current, null);
    assert.deepEqual(index.tasks, []);
    const agents = h.readText(path.join(dir, 'AGENTS.md'));
    assert.ok(agents.includes('<!-- dev-flow-kit:begin -->') && agents.includes('<!-- dev-flow-kit:end -->'));

    const doc = ok(h.runCli('node', dir, ['doctor']), 'doctor');
    has(doc, '[通过] 配置', '有效（language=node）', '[通过] 账本结构', '[通过] 渲染一致性',
      '[通过] AGENTS 标记', '[警告] git hooks: 非 git 仓库，跳过 hooks 检查');

    // 已有配置时再次 init 保持原语言，标记块不重复
    const again = ok(h.runCli('node', dir, ['init', '--lang', 'python']), '二次 init');
    has(again, '保持不变');
    assert.equal(h.readJson(path.join(dir, 'flow.config.json')).language, 'node');
    const agents2 = h.readText(path.join(dir, 'AGENTS.md'));
    assert.equal(agents2.split('<!-- dev-flow-kit:begin -->').length - 1, 1);
  } finally {
    h.cleanup(dir);
  }
});

test('init --lang python 使用 Python 目录与模板，--install-hooks 写入 hooks', () => {
  const pyDir = h.tempDir('init-py');
  const gitDir = h.tempDir('init-hooks');
  const plainDir = h.tempDir('agents-merge');
  try {
    ok(h.runCli('node', pyDir, ['init', '--lang', 'python', '--merge-agents']), 'python init');
    const cfg = h.readJson(path.join(pyDir, 'flow.config.json'));
    assert.equal(cfg.language, 'python');
    assert.equal(cfg.paths.testsDir, 'tests');
    assert.equal(cfg.paths.contractsDir, 'tests/contracts');
    assert.equal(cfg.paths.goldensDir, 'tests/contracts/goldens');
    assert.deepEqual(cfg.commands.test, ['{python}', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py']);
    assert.ok(fs.existsSync(path.join(pyDir, 'tests/contracts/_template_contract.py.example')));
    assert.ok(fs.existsSync(path.join(pyDir, 'tests/helpers/managed_subprocess.py')));
    assert.ok(!fs.existsSync(path.join(pyDir, 'test')));

    h.initGit(gitDir);
    ok(h.runCli('node', gitDir, ['init', '--lang', 'node', '--merge-agents', '--install-hooks']), 'hooks init');
    const hookSh = h.readText(path.join(gitDir, '.flow', 'hook.sh'));
    assert.ok(hookSh.includes('hook "$1"'));
    assert.ok(hookSh.includes('node'));
    for (const name of ['pre-commit', 'pre-push']) {
      const body = h.readText(path.join(gitDir, '.git', 'hooks', name));
      assert.ok(body.includes('dev-flow-kit'));
      assert.ok(body.includes(name));
    }
    const doc = ok(h.runCli('node', gitDir, ['doctor']), 'doctor hooks');
    has(doc, '[通过] git hooks: pre-commit 与 pre-push 已安装');

    // 已有 AGENTS 不带标记块：默认不追加，--merge-agents 才追加
    const original = '# 用户内容\n\n原有规则。\n';
    h.writeText(path.join(plainDir, 'AGENTS.md'), original);
    ok(h.runCli('node', plainDir, ['init', '--lang', 'node']), 'init 无 merge');
    assert.equal(h.readText(path.join(plainDir, 'AGENTS.md')), original);
    const doc2 = bad(h.runCli('node', plainDir, ['doctor']), 1, 'doctor 无标记');
    has(doc2, '[失败] AGENTS 标记');
    const mergeRes = ok(h.runCli('node', plainDir, ['init', '--lang', 'node', '--merge-agents']), 'merge');
    has(mergeRes, '已向 AGENTS.md 追加 dev-flow-kit 铁律片段');
    const merged = h.readText(path.join(plainDir, 'AGENTS.md'));
    assert.ok(merged.startsWith('# 用户内容'));
    assert.ok(merged.includes('<!-- dev-flow-kit:begin -->'));
    assert.equal(merged.split('<!-- dev-flow-kit:begin -->').length - 1, 1);
  } finally {
    h.cleanup(pyDir);
    h.cleanup(gitDir);
    h.cleanup(plainDir);
  }
});

test('任务生命周期：add/list/step/render/done/archive 与账本渲染', () => {
  const dir = h.baselineProject('node', { prefix: 'task' });
  try {
    const today = new Date().toISOString().slice(0, 10);
    const contract = h.contractRel('node', 'demo');
    const task = {
      id: 'task-1',
      title: '实现示例',
      acceptance: 'verify 输出通过 1 项',
      spec: 'docs/specs/demo.md',
      contracts: [contract],
      priority: 2,
      steps: [
        { title: '改源码', touches: ['src/demo.js'] },
        { title: '补充文档', touches: ['docs/note.md'] },
      ],
    };
    const add = ok(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify(task)]), 'task add');
    has(add, '已登记任务 task-1 并设为当前任务');
    no(add, '提示：新任务缺少');
    const list = ok(h.runCli('node', dir, ['task', 'list']), 'list');
    has(list, '* task-1 [todo] 实现示例');

    const index = h.readJson(path.join(dir, 'tasks/index.json'));
    assert.equal(index.current, 'task-1');
    assert.equal(index.tasks.length, 1);
    assert.deepEqual(index.tasks[0], {
      id: 'task-1', title: '实现示例', status: 'todo',
      file: 'active/task-1.json', created: today, session: 'default',
    });
    const saved = h.readJson(path.join(dir, 'tasks/active/task-1.json'));
    assert.equal(saved.priority, 2);
    assert.equal(saved.contracts[0], contract);
    assert.equal(saved.steps[0].status, 'todo');
    assert.deepEqual(saved.steps[0].touches, ['src/demo.js']);
    assert.deepEqual(saved.steps[1].touches, ['docs/note.md']);

    const expectedRender = [
      '# 当前任务',
      '',
      '- 任务 ID: task-1',
      '- 标题: 实现示例',
      '- 状态: todo',
      `- 创建日期: ${today}`,
      '- 验收标准: verify 输出通过 1 项',
      '- SPEC: docs/specs/demo.md',
      `- 契约: ${contract}`,
      '- 需要 ADR: 否',
      '- 基础设施任务: 否',
      '- 预计改动范围: src/demo.js, docs/note.md',
      '',
      '## 步骤',
      '',
      '- [ ] 1. 改源码 （范围: src/demo.js）',
      '- [ ] 2. 补充文档 （范围: docs/note.md）',
      '',
    ].join('\n');
    assert.equal(h.readText(path.join(dir, 'CURRENT_TASK.md')), expectedRender);

    const step1 = ok(h.runCli('node', dir, ['step', 'task-1', '1', 'done']), 'step done');
    has(step1, '步骤 1. 改源码 已标记为 done');
    assert.equal(h.readJson(path.join(dir, 'tasks/active/task-1.json')).status, 'in_progress');
    assert.equal(h.readJson(path.join(dir, 'tasks/index.json')).tasks[0].status, 'in_progress');
    const render1 = h.readText(path.join(dir, 'CURRENT_TASK.md'));
    assert.ok(render1.includes('- 状态: in_progress'));
    assert.ok(render1.includes('- [x] 1. 改源码 （范围: src/demo.js）'));

    ok(h.runCli('node', dir, ['step', 'task-1', '1', 'todo']), 'step todo');
    assert.equal(h.readJson(path.join(dir, 'tasks/active/task-1.json')).status, 'in_progress');
    assert.ok(h.readText(path.join(dir, 'CURRENT_TASK.md')).includes('- [ ] 1. 改源码'));

    has(bad(h.runCli('node', dir, ['step', 'task-1', '5', 'done']), 1, '越界'), '步骤序号越界：5');
    has(bad(h.runCli('node', dir, ['step', 'task-1', 'x', 'done']), 2, '非法序号'), '步骤序号必须是 1 起始的正整数');
    has(bad(h.runCli('node', dir, ['step', 'task-1', '1', 'doing']), 2, '非法状态'), '步骤状态只能是 done 或 todo');
    has(bad(h.runCli('node', dir, ['step', 'missing', '1', 'done']), 1, '缺任务'), '未找到活跃任务：missing');
    has(bad(h.runCli('node', dir, ['step', 'task-1', '1']), 2, '缺参数'), '用法：flow step');

    // 渲染不一致检查与修复
    h.writeText(path.join(dir, 'CURRENT_TASK.md'), '手改内容\n');
    const v1 = bad(h.runCli('node', dir, ['verify']), 1, '渲染不一致 verify');
    has(v1, '[失败] 渲染一致性', '禁止手改');
    const d1 = bad(h.runCli('node', dir, ['doctor']), 1, '渲染不一致 doctor');
    has(d1, '[失败] 渲染一致性: CURRENT_TASK.md 与账本不一致');
    const rerender = ok(h.runCli('node', dir, ['task', 'render']), 'render');
    has(rerender, '已刷新 CURRENT_TASK.md');
    ok(h.runCli('node', dir, ['verify']), '修复后 verify');

    // 参数与字段校验
    has(bad(h.runCli('node', dir, ['task', 'list', '多余']), 2, 'list 参数'), 'task list 不接受参数');
    has(bad(h.runCli('node', dir, ['task', 'add', '多余']), 2, 'add 位置参数'), 'task add 不接受位置参数');
    has(bad(h.runCli('node', dir, ['task', 'add', '--json', '{bad']), 2, 'json 解析'), '--json 解析失败');
    has(bad(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify(task)]), 1, '重复 id'), '任务 id 已存在：task-1');
    has(bad(h.runCli('node', dir, ['task', 'add', '--id', 'bad id', '--title', 'x', '--acceptance', 'y']), 2, '非法 id'), '任务字段无效');
    has(bad(h.runCli('node', dir, ['task', 'render', '多余']), 2, 'render 参数'), 'task render 不接受参数');
    has(bad(h.runCli('node', dir, ['task', 'done']), 2, 'done 缺 id'), '用法：flow task done <任务id>');
    has(bad(h.runCli('node', dir, ['task', 'done', 'missing']), 1, 'done 缺任务'), '未找到活跃任务：missing');
    has(bad(h.runCli('node', dir, ['task', 'nope']), 2, '未知子命令'), '未知 task 子命令：nope');
    has(bad(h.runCli('node', dir, ['task']), 2, '缺子命令'), '用法：flow task');

    // 自动编号与提示
    const t1 = ok(h.runCli('node', dir, ['task', 'add', '--title', '自动一', '--acceptance', '验收一']), '自动编号1');
    has(t1, '已登记任务 T1 并设为当前任务', '提示：新任务缺少 spec 或 contracts');
    const t2 = ok(h.runCli('node', dir, ['task', 'add', '--title', '自动二', '--acceptance', '验收二', '--infra']), '自动编号2');
    has(t2, '已登记任务 T2 并设为当前任务');
    no(t2, '提示：新任务缺少');
    assert.equal(h.readJson(path.join(dir, 'tasks/active/T1.json')).status, 'todo');

    const done2 = ok(h.runCli('node', dir, ['task', 'done', 'T2']), 'done T2');
    has(done2, '任务 T2 已完成，已清空当前任务');
    assert.equal(h.readJson(path.join(dir, 'tasks/active/T2.json')).doneAt, today);
    assert.equal(h.readJson(path.join(dir, 'tasks/index.json')).current, null);
    assert.equal(h.readText(path.join(dir, 'CURRENT_TASK.md')), '# 当前任务\n\n当前没有进行中的任务。\n');
    ok(h.runCli('node', dir, ['session', 'claim', 'T1']), 'claim T1');
    const done1 = ok(h.runCli('node', dir, ['task', 'done', 'T1']), 'done T1');
    has(done1, '任务 T1 已完成，已清空当前任务');
    ok(h.runCli('node', dir, ['session', 'claim', 'task-1']), 'claim task-1');
    const done3 = ok(h.runCli('node', dir, ['task', 'done', 'task-1']), 'done task-1');
    has(done3, '任务 task-1 已完成，已清空当前任务');

    // 归档
    has(bad(h.runCli('node', dir, ['task', 'archive', '--days', '-1']), 2, '负数 days'), '--days 必须是非负整数');
    has(bad(h.runCli('node', dir, ['task', 'archive', '--days', '1.5']), 2, '小数 days'), '--days 必须是非负整数');
    has(bad(h.runCli('node', dir, ['task', 'archive', '--days', '1.0']), 2, '1.0 days'), '--days 必须是非负整数');
    has(bad(h.runCli('node', dir, ['task', 'archive', '--days', '1e2']), 2, '1e2 days'), '--days 必须是非负整数');
    has(bad(h.runCli('node', dir, ['task', 'archive', '--days', 'abc']), 2, '非数字 days'), '--days 必须是非负整数');
    has(bad(h.runCli('node', dir, ['task', 'archive', '多余']), 2, 'archive 位置参数'), 'task archive 不接受位置参数');
    const none = ok(h.runCli('node', dir, ['task', 'archive', '--days', '0']), 'archive 无');
    has(none, '没有需要归档的任务');

    // 手动把 task-1 的 doneAt 改为很早，验证按天归档
    const p1 = path.join(dir, 'tasks/active/task-1.json');
    const saved1 = h.readJson(p1);
    saved1.doneAt = '2020-01-01';
    h.writeJson(p1, saved1);
    const arch1 = ok(h.runCli('node', dir, ['task', 'archive', '--days', '7']), 'archive old');
    has(arch1, '已归档 1 个任务：task-1');
    assert.ok(!fs.existsSync(p1));
    assert.ok(!h.readJson(path.join(dir, 'tasks/index.json')).tasks.some((t) => t.id === 'task-1'));
    const archOld = h.readJson(path.join(dir, 'tasks/archive/2020-01.json'));
    assert.equal(archOld.length, 1);
    assert.equal(archOld[0].id, 'task-1');
    assert.equal(archOld[0].doneAt, '2020-01-01');

    const archAll = ok(h.runCli('node', dir, ['task', 'archive', '--all']), 'archive all');
    has(archAll, '已归档 2 个任务：T1, T2');
    assert.deepEqual(h.readJson(path.join(dir, 'tasks/index.json')).tasks, []);
    const monthFile = path.join(dir, 'tasks/archive', `${today.slice(0, 7)}.json`);
    assert.equal(h.readJson(monthFile).length, 2);
    ok(h.runCli('node', dir, ['verify']), '归档后 verify');
  } finally {
    h.cleanup(dir);
  }
});

test('verify 复用单次 git 上下文，减少重复 git 查询', () => {
  const dir = h.baselineProject('node', { prefix: 'perf-git' });
  try {
    h.writeText(path.join(dir, 'src/demo.js'), `${h.defaultSource('node')}\n// perf\n`);
    const git = require('../lib/git.js');
    const { loadConfig } = require('../lib/config.js');
    const checks = require('../lib/checks.js');
    assert.equal(typeof git.createContext, 'function', 'git 模块应提供单次执行上下文');
    const calls = [];
    const orig = git.runGit;
    git.runGit = (root, args, ...rest) => {
      calls.push(args);
      return orig(root, args, ...rest);
    };
    try {
      const cfg = loadConfig(dir);
      checks.runVerifyChecks(dir, cfg, 'default');
    } finally {
      git.runGit = orig;
    }
    const count = (pred) => calls.filter(pred).length;
    assert.ok(calls.length > 0, '应记录到 git 调用');
    assert.ok(
      count((a) => a[0] === 'rev-parse' && a.includes('--is-inside-work-tree')) <= 1,
      `--is-inside-work-tree 应至多 1 次：${JSON.stringify(calls)}`,
    );
    assert.ok(count((a) => a[0] === 'ls-tree') <= 1, `ls-tree 应至多 1 次：${JSON.stringify(calls)}`);
    assert.ok(count((a) => a[0] === 'show') <= 1, `show 应至多 1 次（每个改动源文件一次）：${JSON.stringify(calls)}`);
    assert.ok(calls.length <= 6, `verify 的 git 调用应 <= 6 次，实际 ${calls.length}：${JSON.stringify(calls)}`);
  } finally {
    h.cleanup(dir);
  }
});

test('new-adr 自动编号、slug 清洗与项目模板', () => {
  const dir = h.baselineProject('node', { prefix: 'adr' });
  try {
    const r1 = ok(h.runCli('node', dir, ['new-adr', '第一条 决策']), 'adr1');
    has(r1, '已创建 ADR：docs/adr/0001-第一条-决策.md');
    const a1 = h.readText(path.join(dir, 'docs/adr/0001-第一条-决策.md'));
    assert.ok(a1.includes('0001'));
    assert.ok(a1.includes('第一条 决策'));
    for (const sec of ['## 状态', '## 背景', '## 决策', '## 后果']) {
      assert.ok(a1.includes(sec), `ADR 缺少 ${sec}`);
    }
    const r2 = ok(h.runCli('node', dir, ['new-adr', '含/非法:字符*标题']), 'adr2');
    has(r2, '已创建 ADR：docs/adr/0002-含-非法-字符-标题.md');
    assert.ok(h.readText(path.join(dir, 'docs/adr/0002-含-非法-字符-标题.md')).includes('0002'));

    // 项目内 _template.md 优先于套件模板
    h.writeText(path.join(dir, 'docs/adr/_template.md'), '# 自定义 ADR {{num}}: {{title}}\n');
    const r3 = ok(h.runCli('node', dir, ['new-adr', '用项目模板']), 'adr3');
    has(r3, 'docs/adr/0003-用项目模板.md');
    assert.equal(h.readText(path.join(dir, 'docs/adr/0003-用项目模板.md')), '# 自定义 ADR 0003: 用项目模板\n');
    has(bad(h.runCli('node', dir, ['new-adr']), 2, '缺标题'), '用法：flow new-adr <标题>');
    has(bad(h.runCli('node', dir, ['new-adr', '--bad']), 2, '未知选项'), '未知选项 --bad');
  } finally {
    h.cleanup(dir);
  }
});
