'use strict';
// 工作流自测：start、verify/finish、作用域/docsMap、扩展检查、意图门禁、hooks
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const h = require('./helpers.js');

const LANG = 'node';
const NODE = process.execPath;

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

function validTask(overrides = {}) {
  return {
    id: 'task-1',
    title: '门禁任务',
    acceptance: 'verify 输出通过',
    spec: 'docs/specs/demo.md',
    contracts: [h.contractRel(LANG, 'demo')],
    steps: [{ title: '实现', status: 'todo', touches: ['src/demo.js'] }],
    ...overrides,
  };
}

function addTask(dir, task) {
  return ok(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify(task)]), `task add ${task.id || ''}`);
}

test('start 会话开场：任务卡、SPEC、history、契约、残缺清单与 git 快照', () => {
  const dir = h.baselineProject('node', {
    prefix: 'start',
    beforeCommit: (d) => {
      h.writeText(path.join(d, h.goldensRel(LANG, 'demo')), '{"eps":0.01,"cases":[1,2,3]}\n');
    },
  });
  const empty = h.tempDir('start-noconfig');
  try {
    addTask(dir, {
      id: 'start-1', title: '开场任务', acceptance: 'start 输出完整',
      spec: 'docs/specs/demo.md', contracts: [h.contractRel(LANG, 'demo')],
      steps: [{ title: '实现', status: 'todo', touches: ['src/demo.js'] }],
    });
    const res = ok(h.runCli('node', dir, ['start', '实现开场输出']), 'start');
    has(res,
      '# 会话开场', '模式: 常规',
      '## 需求记录', '- 文件: docs/flow/requirements.md', '- 模式: normal', '- 任务 ID: start-1',
      '### 用户原始需求', '实现开场输出',
      '## 任务卡', '- 任务 ID: start-1', '- 状态: todo',
      '## SPEC 摘要', '# 示例主题', '当前行为摘要。',
      '## history 最后一条', '## 2026-10-01 初始', '- 建立。',
      '## 契约元信息',
      `- 契约测试: ${h.contractRel(LANG, 'demo')} [存在]`,
      `- goldens: ${h.goldensRel(LANG, 'demo')} [存在，用例 3 条]`,
      '## 未完成步骤', '- [ ] 1. 实现',
      '## 残缺清单', '- _todo.md 未勾选项：0 个',
      '## git 快照', '- 分支: ', '- 工作区改动: 4 个文件',
    );
    no(res, '- 缺少 SPEC：', '- 缺少契约测试：', '- 缺少 goldens：', '（SPEC 文件缺失');

    const rec = ok(h.runCli('node', dir, ['start', '--recover', '压缩后继续']), 'start recover');
    has(rec, '模式: 恢复（上下文压缩后）',
      '## 需求记录', '- 模式: recover', '- 任务 ID: start-1', '压缩后继续',
      '恢复模式：检测到上下文压缩或新会话。请立即停止正在进行的修改，以本输出与磁盘文件为准；',
      '若你的记忆与任务卡/SPEC/history 冲突，先向用户报告差异，等待确认后再继续。');

    // 缺失 SPEC/契约/goldens 时进入残缺清单
    addTask(dir, {
      id: 'start-2', title: '缺资料', acceptance: '检查残缺',
      spec: 'docs/specs/nope.md', contracts: ['test/contracts/nope.contract.test.js'],
      steps: [{ title: '待办', status: 'todo', touches: [] }],
    });
    const miss = ok(h.runCli('node', dir, ['start', '检查残缺任务']), 'start missing');
    has(miss,
      '（SPEC 文件缺失：docs/specs/nope.md）',
      '（history 文件缺失：docs/specs/nope.history.md）',
      '- 契约测试: test/contracts/nope.contract.test.js [缺失]',
      '- goldens: test/contracts/goldens/nope.json [缺失]',
      '- 缺少 SPEC：docs/specs/nope.md',
      '- 缺少契约测试：test/contracts/nope.contract.test.js',
      '- 缺少 goldens：test/contracts/goldens/nope.json',
    );

    // goldens 解析失败
    h.writeText(path.join(dir, h.goldensRel(LANG, 'demo')), '{bad json');
    addTask(dir, {
      id: 'start-3', title: '坏 goldens', acceptance: '检查解析失败',
      spec: 'docs/specs/demo.md', contracts: [h.contractRel(LANG, 'demo')],
      steps: [{ title: '待办', status: 'todo', touches: [] }],
    });
    const broken = ok(h.runCli('node', dir, ['start', '检查坏 goldens']), 'start broken goldens');
    has(broken,
      `- goldens: ${h.goldensRel(LANG, 'demo')} [存在但解析失败]`,
      `- goldens 无法解析：${h.goldensRel(LANG, 'demo')}`,
    );

    // 无配置、无 git 时降级警告但不失败
    const plain = ok(h.runCli('node', empty, ['start', '无配置也强制记录']), 'start no config');
    has(plain,
      '警告：未找到 flow.config.json，使用默认配置继续（建议先运行 flow init）',
      '## 需求记录', '- 文件: docs/flow/requirements.md', '无配置也强制记录',
      '当前没有当前任务', '非 git 仓库（无 git 快照）',
    );
    assert.ok(fs.existsSync(path.join(empty, 'docs/flow/requirements.md')), '无配置时也应写入默认需求文档');
  } finally {
    h.cleanup(dir);
    h.cleanup(empty);
  }
});

function requirementMetas(content) {
  const metas = [];
  const re = /<!-- dev-flow-kit:requirement (\{[^\n]*\}) -->/g;
  let m;
  while ((m = re.exec(content))) metas.push(JSON.parse(m[1]));
  return metas;
}

test('start 强制记录原始需求：缺原文退出 2、原文逐字节追加、恢复模式、自定义路径与写入失败', () => {
  const dir = h.baselineProject('node', { prefix: 'requirements' });
  const reqRel = 'docs/flow/requirements.md';
  const reqFile = path.join(dir, reqRel);
  const raw1 = '第一行：实现原始需求记录\n\n```js\nconsole.log("保留反引号");\n```\n## 伪标题\n结尾不带换行';
  const raw2 = '恢复会话原文\n第二行';
  try {
    const usage = '用法：flow start [--recover] <用户原始需求文本>';
    has(bad(h.runCli('node', dir, ['start']), 2, 'start 缺原文'), usage);
    has(bad(h.runCli('node', dir, ['start', '   ']), 2, 'start 空白原文'), usage);
    has(bad(h.runCli('node', dir, ['start', '--recover']), 2, 'recover 缺原文'), usage);
    has(bad(h.runCli('node', dir, ['start', '一', '二']), 2, 'start 多段原文'), usage);
    assert.ok(!fs.existsSync(reqFile), '参数错误时不应创建需求文档');

    const first = ok(h.runCli('node', dir, ['start', raw1]), 'start raw1');
    has(first,
      `- 文件: ${reqRel}`,
      '- 模式: normal',
      '- 任务 ID: （无）',
      '### 用户原始需求',
      raw1,
    );
    let text = h.readText(reqFile);
    assert.ok(text.startsWith('# 用户原始需求记录\n\n'), '首次写入应包含文件头');
    assert.ok(text.includes('````text\n'), '应使用比原文最长反引号段更长的动态围栏');
    assert.ok(text.includes(`\`\`\`\`text\n${raw1}\n\`\`\`\`\n`), '原文应逐字节保留在围栏内');
    let metas = requirementMetas(text);
    assert.equal(metas.length, 1);
    assert.deepEqual(Object.keys(metas[0]), ['schema', 'id', 'recordedAt', 'mode', 'taskId']);
    assert.equal(metas[0].schema, 1);
    assert.match(metas[0].id, /^req-\d{8}T\d{9}Z-[0-9a-f]{4}$/);
    assert.match(metas[0].recordedAt, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/);
    assert.ok(metas[0].id.startsWith(`req-${metas[0].recordedAt.replace(/[-:.]/g, '')}-`), '记录 ID 应包含记录时间');
    assert.equal(metas[0].mode, 'normal');
    assert.equal(metas[0].taskId, null);
    assert.ok(first.output.includes(`- 记录 ID: ${metas[0].id}`), 'start 输出应包含记录 ID');

    const second = ok(h.runCli('node', dir, ['start', '--recover', raw2]), 'start recover raw2');
    has(second, '模式: 恢复（上下文压缩后）', '- 模式: recover', raw2);
    text = h.readText(reqFile);
    assert.ok(text.includes(raw1), '追加第二条后第一条原文仍完整保留');
    assert.ok(text.includes(raw2), '应追加第二条原文');
    assert.equal((text.match(/# 用户原始需求记录/g) || []).length, 1, '文件头不应重复写入');
    metas = requirementMetas(text);
    assert.equal(metas.length, 2);
    assert.notEqual(metas[0].id, metas[1].id);
    assert.equal(metas[1].mode, 'recover');
    assert.equal(metas[0].taskId, null);

    const raw3 = '--以短横线开头的原文';
    const third = ok(h.runCli('node', dir, ['start', '--', raw3]), 'start -- raw3');
    has(third, raw3);
    assert.equal(requirementMetas(h.readText(reqFile)).length, 3);

    // 自定义需求文档路径
    const customRel = 'docs/flow/custom-requirements.md';
    h.updateConfig(dir, (cfg) => { cfg.paths.requirementsFile = customRel; });
    const beforeDefault = h.readText(reqFile);
    const custom = ok(h.runCli('node', dir, ['start', '自定义路径需求']), 'start custom path');
    has(custom, `- 文件: ${customRel}`, `- 任务 ID: （无）`, '自定义路径需求');
    assert.ok(h.readText(path.join(dir, customRel)).includes('自定义路径需求'));
    assert.equal(h.readText(reqFile), beforeDefault, '自定义路径时不应写入默认文件');

    // 写入失败：强制记录失败则 start 退出 1 且不输出开场内容
    fs.mkdirSync(path.join(dir, 'docs/flow/blocked.md'), { recursive: true });
    h.updateConfig(dir, (cfg) => { cfg.paths.requirementsFile = 'docs/flow/blocked.md'; });
    const failed = bad(h.runCli('node', dir, ['start', '写入失败测试']), 1, 'start write failure');
    has(failed, '原始需求记录写入失败：');
    no(failed, '# 会话开场', '## 任务卡');
    h.updateConfig(dir, (cfg) => { cfg.paths.requirementsFile = reqRel; });
    ok(h.runCli('node', dir, ['start', '失败后恢复']), 'start after failure');

    // 配置校验：requirementsFile 必须非空字符串
    h.updateConfig(dir, (cfg) => { cfg.paths.requirementsFile = 123; });
    has(bad(h.runCli('node', dir, ['verify']), 2, 'bad requirementsFile'), 'flow.config.json 无效：paths.requirementsFile 必须是非空字符串');
  } finally {
    h.cleanup(dir);
  }
});

test('verify 公共 11 项检查通过，finish 通过并提示未 done 目标任务', () => {
  const dir = h.baselineProject('node', { prefix: 'verify' });
  try {
    addTask(dir, validTask());
    const ver = ok(h.runCli('node', dir, ['verify']), 'verify');
    has(ver,
      'dev-flow-kit verify',
      '[通过] 配置: 有效（language=node）',
      '[通过] 账本结构: 有效（活跃任务 1 个）',
      '[通过] 渲染一致性: CURRENT_TASK.md 与账本一致',
      '[通过] 作用域与 touches: 通过（改动 3 个文件）',
      '[通过] 文档同步映射: 通过',
      '[通过] 新任务与意图资料: 通过',
      '[通过] 意图硬门: 通过',
      '[通过] 扩展检查: 未配置扩展检查',
      '[通过] 测试命令: 通过：',
      '[通过] UI 检查: 未配置 commands.uiCheck，请按 docs/flow/UI_CHECKLIST.md 人工核对',
      '[通过] 残留进程: 无残留进程',
      '校验结果：通过 11，警告 0，失败 0，跳过 0',
    );

    const fin = ok(h.runCli('node', dir, ['finish']), 'finish todo');
    has(fin,
      'dev-flow-kit finish',
      '[通过] 收工任务: task-1 门禁任务',
      '提示：目标任务 task-1 当前状态为 todo，通常应先 flow task done',
      '[通过] 任务状态: 无 in_progress 任务',
      '[通过] 账本同步: 账本改动将与代码同 commit',
      '校验结果：通过 14，警告 0，失败 0，跳过 0',
      '自动归档：无',
    );
    has(bad(h.runCli('node', dir, ['verify', 'x']), 2, 'verify 参数'), 'verify 不接受参数');
    has(bad(h.runCli('node', dir, ['finish', 'x']), 2, 'finish 参数'), 'finish 不接受参数');
  } finally {
    h.cleanup(dir);
  }
});

test('finish 额外检查：无目标任务、in_progress 阻塞、无账本改动阻塞与自动归档', () => {
  const emptyDir = h.baselineProject('node', { prefix: 'fin-empty' });
  const progDir = h.baselineProject('node', { prefix: 'fin-prog' });
  const archDir = h.baselineProject('node', { prefix: 'fin-arch' });
  try {
    // 1. 无目标任务：finish 失败，verify 仍通过
    const noTarget = bad(h.runCli('node', emptyDir, ['finish']), 1, 'finish no target');
    has(noTarget,
      '[失败] 收工任务: 未找到可收工任务（current 为空且无已完成活跃任务）',
      '[通过] 任务状态: 无 in_progress 任务',
      '[失败] 账本同步: 相对 HEAD 没有账本文件改动',
      '校验结果：通过 12，警告 0，失败 2，跳过 0',
    );
    ok(h.runCli('node', emptyDir, ['verify']), 'verify empty');

    // 2. in_progress 阻塞 finish，但不影响 verify
    addTask(progDir, validTask({ id: 'prog-1', title: '进行中任务' }));
    ok(h.runCli('node', progDir, ['step', 'prog-1', '1', 'done']), 'step done');
    const blocked = bad(h.runCli('node', progDir, ['finish']), 1, 'finish in_progress');
    has(blocked,
      '[通过] 收工任务: prog-1 进行中任务',
      '提示：目标任务 prog-1 当前状态为 in_progress，通常应先 flow task done',
      '[失败] 任务状态: 仍存在 in_progress 任务：prog-1',
      '校验结果：通过 13，警告 0，失败 1，跳过 0',
    );
    no(blocked, '自动归档');
    ok(h.runCli('node', progDir, ['verify']), 'verify in_progress 仍通过');

    ok(h.runCli('node', progDir, ['task', 'done', 'prog-1']), 'done prog-1');
    h.commitAll(progDir, '完成并提交');
    const noChange = bad(h.runCli('node', progDir, ['finish']), 1, 'finish no ledger change');
    has(noChange,
      '[通过] 收工任务: prog-1 进行中任务',
      '[通过] 任务状态: 无 in_progress 任务',
      '[失败] 账本同步: 相对 HEAD 没有账本文件改动（tasks/** 或 CURRENT_TASK.md）；任务状态必须与代码同 commit',
      '校验结果：通过 13，警告 0，失败 1，跳过 0',
    );
    ok(h.runCli('node', progDir, ['verify']), 'verify after commit');

    // 3. 自动归档过期 done 任务
    addTask(archDir, validTask({ id: 'arch-1', title: '待归档任务' }));
    ok(h.runCli('node', archDir, ['task', 'done', 'arch-1']), 'done arch-1');
    const activeFile = path.join(archDir, 'tasks/active/arch-1.json');
    const saved = h.readJson(activeFile);
    saved.doneAt = '2020-01-01';
    h.writeJson(activeFile, saved);
    const archived = ok(h.runCli('node', archDir, ['finish']), 'finish archive');
    has(archived,
      '[通过] 收工任务: arch-1 待归档任务',
      '校验结果：通过 14，警告 0，失败 0，跳过 0',
      '自动归档：1 个任务（arch-1）',
    );
    assert.ok(!fs.existsSync(activeFile));
    const archList = h.readJson(path.join(archDir, 'tasks/archive/2020-01.json'));
    assert.equal(archList.length, 1);
    assert.equal(archList[0].id, 'arch-1');
    assert.deepEqual(h.readJson(path.join(archDir, 'tasks/index.json')).tasks, []);
    assert.equal(h.readJson(path.join(archDir, 'tasks/index.json')).current, null);
    ok(h.runCli('node', archDir, ['verify']), 'verify after archive');
  } finally {
    h.cleanup(emptyDir);
    h.cleanup(progDir);
    h.cleanup(archDir);
  }
});

test('作用域与 touches、docsMap、扩展检查、测试与 UI 检查失败', () => {
  const dir = h.baselineProject('node', { prefix: 'checks' });
  const extraFile = path.join(dir, 'src/extra.js');
  try {
    addTask(dir, validTask({ id: 'scope-1', title: '范围校验' }));
    // 追加注释：无删除行、无删除定义，不触发行为变化
    h.writeText(path.join(dir, 'src/demo.js'), `${h.defaultSource(LANG)}\n// change\n`);
    ok(h.runCli('node', dir, ['verify']), 'verify touched source');

    // 越界文件
    h.writeText(extraFile, 'export const x = 1;\n');
    const outScope = bad(h.runCli('node', dir, ['verify']), 1, 'scope violation');
    has(outScope,
      '[失败] 作用域与 touches:',
      '越界改动文件：src/extra.js',
      '请把这些路径写入任务步骤 touches，或加入 scope.allowPaths',
    );
    h.updateConfig(dir, (cfg) => { cfg.scope.allowPaths.push('src/extra.js'); });
    ok(h.runCli('node', dir, ['verify']), 'verify allowPaths');
    h.updateConfig(dir, (cfg) => { cfg.scope.allowPaths.pop(); });
    bad(h.runCli('node', dir, ['verify']), 1, 'scope violation again');
    fs.unlinkSync(extraFile);
    ok(h.runCli('node', dir, ['verify']), 'verify after remove extra');

    // 步骤已 done 但 touches 不在改动/HEAD
    h.git(dir, ['checkout', '--', 'src/demo.js']);
    addTask(dir, validTask({
      id: 'scope-2', title: '步骤范围', spec: undefined, contracts: undefined, infra: true,
      steps: [{ title: '空步骤', status: 'todo', touches: ['src/missing.js'] }],
    }));
    ok(h.runCli('node', dir, ['step', 'scope-2', '1', 'done']), 'step scope-2');
    const outStep = bad(h.runCli('node', dir, ['verify']), 1, 'step touches not in diff');
    has(outStep,
      '[失败] 作用域与 touches',
      '步骤「空步骤」已标记 done，但 touches [src/missing.js] 既不在改动中也不在 HEAD 已提交文件中',
    );
    ok(h.runCli('node', dir, ['step', 'scope-2', '1', 'todo']), 'step scope-2 todo');
    ok(h.runCli('node', dir, ['verify']), 'verify step back to todo');

    // docsMap：修改源码必须同步文档，requiredDocs 必须存在
    h.resetProject(dir);
    addTask(dir, validTask({ id: 'scope-3', title: '文档映射' }));
    h.updateConfig(dir, (cfg) => {
      cfg.docsMap = [{
        match: 'src/**',
        requireChanged: ['docs/specs/demo.md'],
        requiredDocs: ['docs/specs/demo.md'],
      }];
    });
    h.writeText(path.join(dir, 'src/demo.js'), `${h.defaultSource(LANG)}\n// docs trigger\n`);
    const outDocs = bad(h.runCli('node', dir, ['verify']), 1, 'docsMap missing change');
    has(outDocs,
      '[失败] 文档同步映射: 发现 1 项问题',
      '改动命中 src/**（src/demo.js），但未同步更新文档：docs/specs/demo.md',
    );
    h.writeText(path.join(dir, 'docs/specs/demo.md'), '# 示例主题\n\n当前行为摘要。\n\n- 同步文档。\n');
    ok(h.runCli('node', dir, ['verify']), 'verify docsMap synced');
    h.updateConfig(dir, (cfg) => { cfg.docsMap[0].requiredDocs = ['docs/specs/missing.md']; });
    const outReq = bad(h.runCli('node', dir, ['verify']), 1, 'docsMap requiredDocs missing');
    has(outReq, 'docsMap[0].requiredDocs 缺失：docs/specs/missing.md');
    h.updateConfig(dir, (cfg) => { cfg.docsMap = []; });

    // 扩展检查：{node}/{python} 替换、输出汇总
    h.updateConfig(dir, (cfg) => {
      cfg.checks = [
        { name: 'node-ok', command: ['{node}', '-e', 'process.exit(0)'], fast: true },
        { name: 'py-fail', command: ['{python}', '-c', 'import sys; sys.exit(3)'] },
      ];
    });
    const outExt = bad(h.runCli('node', dir, ['verify']), 1, 'extensions fail');
    has(outExt,
      '[失败] 扩展检查: 失败 1 项，通过 1 项',
      '扩展检查「py-fail」失败（退出码 3）',
    );
    h.updateConfig(dir, (cfg) => {
      cfg.checks = [
        { name: 'node-ok', command: ['{node}', '-e', 'process.exit(0)'], fast: true },
        { name: 'py-ok', command: ['{python}', '-c', 'import sys; sys.exit(0)'] },
      ];
    });
    ok(h.runCli('node', dir, ['verify']), 'extensions pass');

    // 测试命令失败 / UI 钩子失败
    h.updateConfig(dir, (cfg) => { cfg.commands.test = h.failingCommand(LANG); });
    const outTest = bad(h.runCli('node', dir, ['verify']), 1, 'test fail');
    has(outTest, '[失败] 测试命令: 失败（退出码 1）：', '校验结果：通过 10，警告 0，失败 1，跳过 0');
    h.updateConfig(dir, (cfg) => { cfg.commands.test = h.passingCommand(LANG); });

    h.updateConfig(dir, (cfg) => { cfg.commands.uiCheck = h.failingCommand(LANG); });
    const outUi = bad(h.runCli('node', dir, ['verify']), 1, 'ui fail');
    has(outUi, '[失败] UI 检查: 失败（退出码 1）：');
    h.updateConfig(dir, (cfg) => { cfg.commands.uiCheck = h.passingCommand(LANG); });
    ok(h.runCli('node', dir, ['verify']), 'ui pass');
  } finally {
    h.cleanup(dir);
  }
});

function writeOldAdr(dir) {
  h.writeText(path.join(dir, 'docs/adr/0001-old.md'), [
    '# ADR-0001: 旧决策', '', '## 状态', '', '已接受', '',
    '## 背景', '', '背景。', '', '## 决策', '', '决策。', '', '## 后果', '', '后果。', '',
  ].join('\n'));
}

function writeValidAdr(dir, rel, title = '新决策') {
  h.writeText(path.join(dir, rel), [
    `# ADR: ${title}`, '', '## 状态', '', '已接受', '',
    '## 背景', '', '背景。', '', '## 决策', '', '决策。', '', '## 后果', '', '后果。', '',
  ].join('\n'));
}

function removeRemovable(dir) {
  h.writeText(path.join(dir, 'src/demo.js'), 'function keep() {\n  return 1;\n}\n\nconst tail = 3;\n');
}

test('意图硬门：行为变化、ADR 四节、旧 ADR 不计、goldens、_todo、adrWaived、requiresAdr、阈值', () => {
  const dir = h.baselineProject('node', {
    prefix: 'intent',
    beforeCommit: (d) => { writeOldAdr(d); },
  });
  try {
    // 1. 行为变化：旧 ADR 修改不计入，新增四节 ADR 后通过
    addTask(dir, validTask({ id: 'intent-1', title: '行为变更' }));
    removeRemovable(dir);
    h.writeText(path.join(dir, 'docs/specs/demo.md'), '# 示例主题\n\n当前行为摘要。\n\n- 行为已更新。\n');
    h.writeText(path.join(dir, 'docs/adr/0001-old.md'), `${h.readText(path.join(dir, 'docs/adr/0001-old.md'))}\n补充记录。\n`);
    const noAdr = bad(h.runCli('node', dir, ['verify']), 1, 'behavior without ADR');
    has(noAdr,
      '[失败] 意图硬门',
      '删除定义=src/demo.js:removable',
      '检测到行为变化（删除行=',
      '但本轮没有新增四节 ADR',
    );
    const newAdr = ok(h.runCli('node', dir, ['new-adr', '行为变更']), 'new-adr');
    has(newAdr, '已创建 ADR：docs/adr/0002-行为变更.md');
    const withAdr = ok(h.runCli('node', dir, ['verify']), 'behavior with ADR');
    has(withAdr,
      '[通过] 意图硬门: 通过',
      '新增 ADR：docs/adr/0002-行为变更.md',
      '行为检测：删除行=',
      'goldens 变化=false',
    );

    // 2. goldens 首次创建：adrWaived 不可豁免；_todo 可豁免 SPEC 摘要更新
    h.resetProject(dir);
    addTask(dir, validTask({
      id: 'intent-2', title: 'goldens 变更', adrWaived: '评估无风险',
      steps: [{ title: '更新契约', status: 'todo', touches: ['src/demo.js', h.goldensRel(LANG, 'demo')] }],
    }));
    h.writeText(path.join(dir, h.goldensRel(LANG, 'demo')), '{"eps":0.01,"cases":[1]}\n');
    const gNoAdr = bad(h.runCli('node', dir, ['verify']), 1, 'goldens without ADR');
    has(gNoAdr,
      '[失败] 意图硬门',
      'goldens 发生变化，必须新增 ADR（adrWaived 不可豁免）',
    );
    h.writeText(path.join(dir, 'docs/specs/_todo.md'), '# 待办主题\n\n- [ ] demo\n');
    bad(h.runCli('node', dir, ['verify']), 1, 'goldens still without ADR');
    ok(h.runCli('node', dir, ['new-adr', 'goldens 首次更新']), 'new-adr goldens');
    const gWithAdr = ok(h.runCli('node', dir, ['verify']), 'goldens with ADR and todo');
    has(gWithAdr,
      '[通过] 意图硬门: 通过',
      '主题 demo 在 _todo.md 未勾选，豁免 SPEC 摘要更新（ADR 仍必须）',
      '_todo.md 未勾选项：1 个',
      '已有 SPEC 但 _todo.md 未划掉：demo',
    );

    // 修改已提交 goldens 的字节：旧 ADR 不再算新增
    h.commitAll(dir, 'goldens baseline');
    h.writeText(path.join(dir, h.goldensRel(LANG, 'demo')), '{"eps":0.01,"cases":[1,2]}\n');
    const gAgain = bad(h.runCli('node', dir, ['verify']), 1, 'goldens modified no new ADR');
    has(gAgain, 'goldens 发生变化，必须新增 ADR（adrWaived 不可豁免）');
    ok(h.runCli('node', dir, ['new-adr', 'goldens 二次更新']), 'new-adr goldens 2');
    ok(h.runCli('node', dir, ['verify']), 'goldens modified with new ADR');

    // 3. requiresAdr
    h.resetProject(dir);
    addTask(dir, validTask({ id: 'req-1', title: '必须 ADR', requiresAdr: true }));
    const reqFail = bad(h.runCli('node', dir, ['verify']), 1, 'requiresAdr fail');
    has(reqFail, '任务卡声明 requiresAdr，但本轮没有新增 ADR');
    ok(h.runCli('node', dir, ['new-adr', '按要求记录']), 'new-adr requiresAdr');
    ok(h.runCli('node', dir, ['verify']), 'requiresAdr pass');

    // 4. 删除行阈值（threshold=0）与缺四节 ADR
    h.resetProject(dir);
    h.updateConfig(dir, (cfg) => { cfg.behavior.deletionThreshold = 0; });
    addTask(dir, validTask({ id: 'threshold-1', title: '阈值检测' }));
    h.writeText(path.join(dir, 'src/demo.js'), 'function keep() {\n  return 1;\n}\n\nfunction removable() {\n  return 2;\n}\n');
    const delLine = bad(h.runCli('node', dir, ['verify']), 1, 'deleted line threshold');
    has(delLine, '检测到行为变化（删除行=', '删除定义=无，goldens=false', '（阈值 0）');
    h.writeText(path.join(dir, 'docs/specs/demo.md'), '# 示例主题\n\n当前行为摘要。\n\n- 阈值测试。\n');
    h.writeText(path.join(dir, 'docs/adr/0002-bad.md'), '# 不完整 ADR\n\n## 状态\n\n提议\n');
    const badAdr = bad(h.runCli('node', dir, ['verify']), 1, 'invalid ADR');
    has(badAdr, '缺少四节的新 ADR：docs/adr/0002-bad.md');
    writeValidAdr(dir, 'docs/adr/0002-bad.md', '补全后的 ADR');
    ok(h.runCli('node', dir, ['verify']), 'complete ADR pass');

    // 5. 行为变化 adrWaived 放行（警告不失败）
    h.resetProject(dir);
    h.updateConfig(dir, (cfg) => { cfg.behavior.deletionThreshold = 10; });
    addTask(dir, validTask({ id: 'waive-1', title: '豁免任务', adrWaived: '临时豁免' }));
    removeRemovable(dir);
    h.writeText(path.join(dir, 'docs/specs/demo.md'), '# 示例主题\n\n当前行为摘要。\n\n- 豁免测试。\n');
    const waived = ok(h.runCli('node', dir, ['verify']), 'adrWaived');
    has(waived,
      '[警告] 意图硬门: 已按 adrWaived 放行',
      '注意：检测到行为变化但任务卡声明 adrWaived=临时豁免，已放行',
      '校验结果：通过 10，警告 1，失败 0，跳过 0',
    );
  } finally {
    h.cleanup(dir);
  }
});

test('hooks：pre-commit 账本/文档/测试/扩展规则、pre-push 等价 verify 与真实 git hook', () => {
  const dir = h.baselineProject('node', { prefix: 'hooks' });
  try {
    ok(h.runCli('node', dir, ['init', '--lang', 'node', '--install-hooks']), '安装 hooks');
    has(ok(h.runCli('node', dir, ['doctor']), 'doctor hooks'), '[通过] git hooks: pre-commit 与 pre-push 已安装');
    addTask(dir, validTask({ id: 'hooks-1', title: '钩子任务' }));

    // 只暂存账本：默认拒绝
    h.git(dir, ['add', 'tasks', 'CURRENT_TASK.md']);
    const ledgerOnly = bad(h.runCli('node', dir, ['hook', 'pre-commit']), 1, 'ledger only');
    has(ledgerOnly,
      'dev-flow-kit hook pre-commit',
      '[失败] 账本提交: 禁止只提交账本文件；请把账本与代码/文档改动放在同一 commit',
    );
    h.updateConfig(dir, (cfg) => { cfg.hooks.allowLedgerOnly = true; });
    const allow = ok(h.runCli('node', dir, ['hook', 'pre-commit']), 'ledger only allowed');
    has(allow, '[通过] 账本提交: 允许单独提交账本（hooks.allowLedgerOnly=true）');
    h.updateConfig(dir, (cfg) => { cfg.hooks.allowLedgerOnly = false; });

    // 真实 git commit 触发已安装 hook
    const commitRes = h.git(dir, ['commit', '-m', 'ledger only'], { allowFail: true });
    assert.notEqual(commitRes.status, 0, '真实 git commit 应被 pre-commit 拦截');
    assert.ok(`${commitRes.stdout}${commitRes.stderr}`.includes('禁止只提交账本文件'),
      `git commit 输出应包含 hook 失败原因：\n${commitRes.stdout}${commitRes.stderr}`);

    // 纯文档暂存跳过测试
    h.git(dir, ['reset']);
    h.writeText(path.join(dir, 'docs/specs/demo.md'), '# 示例主题\n\n当前行为摘要。\n\n- 文档改动。\n');
    h.git(dir, ['add', 'docs/specs/demo.md']);
    const docsOnly = ok(h.runCli('node', dir, ['hook', 'pre-commit']), 'docs only');
    has(docsOnly, '[跳过] 测试命令: 暂存区均为文档（.md/.txt/.rst），跳过测试');
    h.git(dir, ['reset']);

    // 源码暂存：fastTest 回退到 test；fastTest 失败则拦截
    h.writeText(path.join(dir, 'src/demo.js'), `${h.defaultSource(LANG)}\n// hook test\n`);
    h.git(dir, ['add', 'src/demo.js']);
    const srcPass = ok(h.runCli('node', dir, ['hook', 'pre-commit']), 'source staged pass');
    has(srcPass,
      '[通过] 作用域与 touches: 通过（改动 1 个文件）',
      '[通过] 测试命令: 通过：',
    );
    h.updateConfig(dir, (cfg) => { cfg.commands.fastTest = h.failingCommand(LANG); });
    const fastFail = bad(h.runCli('node', dir, ['hook', 'pre-commit']), 1, 'fastTest fail');
    has(fastFail, '[失败] 测试命令: 失败（退出码 1）：');
    h.updateConfig(dir, (cfg) => { cfg.commands.fastTest = h.passingCommand(LANG); });
    ok(h.runCli('node', dir, ['hook', 'pre-commit']), 'fastTest pass');

    // pre-commit 只跑 fast=true；pre-push 跑全部扩展
    h.updateConfig(dir, (cfg) => {
      cfg.checks = [
        { name: 'fast-bad', command: h.failingCommand(LANG), fast: true },
        { name: 'slow-bad', command: h.failingCommand(LANG) },
      ];
    });
    const fastExt = bad(h.runCli('node', dir, ['hook', 'pre-commit']), 1, 'fast extension fail');
    has(fastExt, '[失败] 扩展检查: 失败 1 项，通过 0 项', '扩展检查「fast-bad」失败');
    no(fastExt, '扩展检查「slow-bad」失败');
    const pushExt = bad(h.runCli('node', dir, ['hook', 'pre-push']), 1, 'pre-push extensions');
    has(pushExt,
      'dev-flow-kit hook pre-push（等价 verify）',
      '[失败] 扩展检查: 失败 2 项，通过 0 项',
      '扩展检查「fast-bad」失败',
      '扩展检查「slow-bad」失败',
    );

    // pre-push 等价 verify：测试失败则失败，恢复后通过
    h.updateConfig(dir, (cfg) => { cfg.checks = []; cfg.commands.test = h.failingCommand(LANG); });
    const pushFail = bad(h.runCli('node', dir, ['hook', 'pre-push']), 1, 'pre-push test fail');
    has(pushFail, 'dev-flow-kit hook pre-push（等价 verify）', '[失败] 测试命令');
    h.updateConfig(dir, (cfg) => { cfg.commands.test = h.passingCommand(LANG); });
    const pushPass = ok(h.runCli('node', dir, ['hook', 'pre-push']), 'pre-push pass');
    has(pushPass, '校验结果：通过 11，警告 0，失败 0，跳过 0');

    // hook 用法错误
    has(bad(h.runCli('node', dir, ['hook']), 2, 'hook 缺参数'), '用法：flow hook pre-commit|pre-push');
    has(bad(h.runCli('node', dir, ['hook', 'bad']), 2, 'hook 非法类型'), '用法：flow hook pre-commit|pre-push');
    has(bad(h.runCli('node', dir, ['hook', 'pre-commit', 'x']), 2, 'hook 多余参数'), '用法：flow hook pre-commit|pre-push');
  } finally {
    h.cleanup(dir);
  }
});

test('配置错误退出码 2，非 git 仓库降级为警告', () => {
  const dir = h.tempDir('nongit');
  try {
    ok(h.runCli('node', dir, ['init', '--lang', 'node', '--merge-agents']), 'init non-git');
    h.updateConfig(dir, (cfg) => { cfg.commands.test = h.passingCommand(LANG); });
    addTask(dir, validTask({
      id: 'ng-1', title: '非 git 任务', spec: undefined, contracts: undefined, infra: true,
    }));
    const ver = ok(h.runCli('node', dir, ['verify']), 'verify non-git');
    has(ver,
      '[警告] 作用域与 touches: 非 git 仓库，跳过作用域与 touches 检查',
      '[警告] 文档同步映射: 非 git 仓库，跳过 docsMap 改动触发检查（仅校验 requiredDocs 存在性）',
      '[警告] 意图硬门: 非 git 仓库，跳过意图硬门（行为变化/ADR/SPEC）',
      '校验结果：通过 8，警告 3，失败 0，跳过 0',
    );
    const fin = ok(h.runCli('node', dir, ['finish']), 'finish non-git');
    has(fin,
      '[警告] 账本同步: 非 git 仓库，跳过相对 HEAD 的账本同步检查',
      '校验结果：通过 10，警告 4，失败 0，跳过 0',
      '自动归档：无',
    );
    const hook = bad(h.runCli('node', dir, ['hook', 'pre-commit']), 1, 'pre-commit non-git');
    has(hook, '[失败] 暂存区: 非 git 仓库，无法运行 pre-commit 检查');

    const cfgFile = path.join(dir, 'flow.config.json');
    const cases = [
      ['{bad', 'flow.config.json 解析失败：'],
      [JSON.stringify({ version: 2 }), 'flow.config.json 无效：version 必须为 1'],
      [JSON.stringify({ language: 'go' }), 'flow.config.json 无效：language 只能是 node 或 python'],
      [JSON.stringify({ paths: { sourceRoots: 'src' } }), 'paths.sourceRoots 必须是字符串数组'],
      [JSON.stringify({ behavior: { deletionThreshold: -1 } }), 'behavior.deletionThreshold 必须是非负数字'],
      [JSON.stringify({ checks: [{ name: 'x', command: [] }] }), 'checks[0].command 必须是非空字符串数组'],
      [JSON.stringify({ docsMap: [{ match: '' }] }), 'docsMap[0].match 必须是非空字符串'],
    ];
    for (const [content, expected] of cases) {
      h.writeText(cfgFile, `${content}\n`);
      const res = bad(h.runCli('node', dir, ['verify']), 2, `config error ${expected}`);
      has(res, expected);
    }
    fs.unlinkSync(cfgFile);
    has(bad(h.runCli('node', dir, ['verify']), 2, 'missing config'), '未找到 flow.config.json，请先运行 flow init');
  } finally {
    h.cleanup(dir);
  }
});
