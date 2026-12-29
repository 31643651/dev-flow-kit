'use strict';
// V1.1 并行会话自测：会话生命周期、认领、分区、会话门禁与 hooks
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
  for (const p of parts) assert.ok(res.output.includes(p), `输出应包含 ${JSON.stringify(p)}：\n${res.output}`);
  return res;
}

test('init 创建 sessions.json 默认会话，session new/list/show/close 生命周期', () => {
  const dir = h.baselineProject('node', { prefix: 'sess-life' });
  try {
    const sf = path.join(dir, '.flow', 'sessions.json');
    const data = h.readJson(sf);
    assert.equal(data.version, 1);
    assert.equal(data.sessions.length, 1);
    assert.equal(data.sessions[0].id, 'default');
    assert.equal(data.sessions[0].status, 'active');
    assert.equal(data.sessions[0].currentTaskId, null);

    has(ok(h.runCli('node', dir, ['--version']), 'version'), 'dev-flow-kit 1.2.0');
    has(ok(h.runCli('node', dir, ['--help']), 'help'), 'dev-flow-kit（Node 版）1.2.0', 'session new');
    has(ok(h.runCli('node', dir, ['session', 'new', '--id', 'feature-a']), 'new'), '已创建会话：feature-a');
    has(bad(h.runCli('node', dir, ['session', 'new', '--id', 'feature-a']), 2, 'dup'), '会话 ID 已存在：feature-a');
    has(bad(h.runCli('node', dir, ['session', 'new', '--id', 'bad/id']), 2, 'bad id'), '会话 ID 非法：bad/id');
    has(ok(h.runCli('node', dir, ['session', 'new']), 'auto id'), '已创建会话：s-');
    has(ok(h.runCli('node', dir, ['session', 'list']), 'list'), '- default [active] 当前任务=无', '- feature-a [active] 当前任务=无');
    assert.ok(fs.existsSync(path.join(dir, 'CURRENT_TASK.feature-a.md')));
    const show = ok(h.runCli('node', dir, ['session', 'show', 'feature-a']), 'show');
    has(show, '会话: feature-a', '状态: active', '当前任务: 无', '归属任务:', '（无）');
    has(bad(h.runCli('node', dir, ['session', 'show', 'nope']), 2, 'show missing'), '会话不存在：nope');
    has(bad(h.runCli('node', dir, ['session', 'close', 'default']), 2, 'close default'), '默认会话不可关闭');
    has(ok(h.runCli('node', dir, ['session', 'close', 'feature-a']), 'close'), '已关闭会话：feature-a');
    has(ok(h.runCli('node', dir, ['session', 'list', '--all']), 'list all'), '- feature-a [closed] 当前任务=无');
    has(bad(h.runCli('node', dir, ['session', 'new', '--id', 'feature-a']), 2, 'closed reuse'),
      '会话 ID 已存在（已关闭，不可复用）：feature-a');
    has(bad(h.runCli('node', dir, ['task', 'list', '--session', 'feature-a']), 2, 'closed session'), '会话已关闭：feature-a');
    has(bad(h.runCli('node', dir, ['task', 'list', '--session=missing']), 2, 'missing session'),
      '会话不存在：missing，请先运行 flow session new --id missing');
    has(bad(h.runCli('node', dir, ['task', 'list'], { env: { FLOW_SESSION: 'missing' } }), 2, 'env missing session'),
      '会话不存在：missing，请先运行 flow session new --id missing');
    bad(h.runCli('node', dir, ['session', 'new', '--session']), 2, 'missing session option value');
  } finally {
    h.cleanup(dir);
  }
});

test('任务独占认领、切换释放、独立任务卡与越权拒绝', () => {
  const dir = h.baselineProject('node', { prefix: 'sess-claim' });
  try {
    ok(h.runCli('node', dir, ['session', 'new', '--id', 'a']), 'new a');
    ok(h.runCli('node', dir, ['session', 'new', '--id', 'b']), 'new b');
    const taskA = { id: 'TA', title: '任务A', acceptance: 'a', spec: 'docs/specs/demo.md',
      contracts: [h.contractRel('node', 'demo')], steps: [{ title: '实现A', status: 'todo', touches: ['src/a.js'] }] };
    const taskB = { id: 'TB', title: '任务B', acceptance: 'b', spec: 'docs/specs/demo.md',
      contracts: [h.contractRel('node', 'demo')], steps: [{ title: '实现B', status: 'todo', touches: ['src/b.js'] }] };
    ok(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify(taskA), '--session', 'a']), 'add A');
    ok(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify(taskB), '--session', 'b']), 'add B');
    assert.ok(fs.existsSync(path.join(dir, 'CURRENT_TASK.a.md')));
    assert.ok(fs.existsSync(path.join(dir, 'CURRENT_TASK.b.md')));
    assert.ok(h.readText(path.join(dir, 'CURRENT_TASK.a.md')).includes('- 会话: a'));
    assert.ok(h.readText(path.join(dir, 'CURRENT_TASK.b.md')).includes('- 会话: b'));
    assert.equal(h.readText(path.join(dir, 'CURRENT_TASK.md')), '# 当前任务\n\n当前没有进行中的任务。\n');

    has(bad(h.runCli('node', dir, ['step', 'TA', '1', 'done', '--session', 'b']), 2, 'cross step'),
      '任务 TA 未由会话 b 认领');
    ok(h.runCli('node', dir, ['step', 'TA', '1', 'done', '--session', 'a']), 'own step');
    has(bad(h.runCli('node', dir, ['session', 'claim', 'TA', '--session', 'b']), 2, 'claim conflict'),
      '任务已归属其他会话：TA（归属会话：a）');

    const taskA2 = { id: 'TA2', title: '任务A2', acceptance: 'a2', spec: 'docs/specs/demo.md',
      contracts: [h.contractRel('node', 'demo')], steps: [{ title: '实现A2', status: 'todo', touches: ['src/a.js'] }] };
    ok(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify(taskA2), '--session', 'a']), 'add A2');
    const aFile = h.readJson(path.join(dir, 'tasks/active/TA.json'));
    assert.equal(aFile.session, null);
    const idx = h.readJson(path.join(dir, 'tasks/index.json'));
    assert.equal(idx.current, null, 'default current 不受非默认会话影响');
    has(bad(h.runCli('node', dir, ['session', 'close', 'a']), 2, 'close busy'), '仍有未完成任务或当前任务');

    ok(h.runCli('node', dir, ['task', 'done', 'TA2', '--session', 'a']), 'done A2');
    const doneA2 = h.readJson(path.join(dir, 'tasks/active/TA2.json'));
    assert.equal(doneA2.session, null);
    assert.equal(doneA2.completedBy, 'a');
    has(bad(h.runCli('node', dir, ['session', 'claim', 'TA2', '--session', 'b']), 2, 'claim done'),
      '不能认领已完成任务：TA2');
    ok(h.runCli('node', dir, ['session', 'close', 'a']), 'close a');
    has(bad(h.runCli('node', dir, ['session', 'close', 'b']), 2, 'close b busy'), '仍有未完成任务或当前任务');
    ok(h.runCli('node', dir, ['session', 'close', 'b', '--force']), 'force close b');
    assert.equal(h.readJson(path.join(dir, 'tasks/active/TB.json')).session, null);
  } finally { h.cleanup(dir); }
});

test('start 自动创建会话、非默认输出、需求文档单锁追加', () => {
  const dir = h.baselineProject('node', { prefix: 'sess-start' });
  try {
    const res = ok(h.runCli('node', dir, ['start', '--session', 's1', '--recover', '并行会话需求原文']), 'start s1');
    has(res, '# 会话开场', '模式: 恢复（上下文压缩后）', '会话: s1', '并行会话需求原文', '## 任务卡');
    assert.ok(h.readJson(path.join(dir, '.flow/sessions.json')).sessions.some((s) => s.id === 's1'));
    assert.ok(fs.existsSync(path.join(dir, 'CURRENT_TASK.s1.md')));
    const env = ok(h.runCli('node', dir, ['start', '通过环境变量选择会话'], { env: { FLOW_SESSION: 's1' } }), 'start env');
    has(env, '会话: s1', '通过环境变量选择会话');
    const def = ok(h.runCli('node', dir, ['start', '默认会话不附加会话行']), 'start default');
    assert.ok(!def.output.includes('会话: '));
    ok(h.runCli('node', dir, ['session', 'close', 's1']), 'close s1');
    has(bad(h.runCli('node', dir, ['start', '--session', 's1', '已关闭拒绝']), 2, 'start closed'), '会话已关闭：s1');
    const req = h.readText(path.join(dir, 'docs/flow/requirements.md'));
    assert.equal((req.match(/dev-flow-kit:requirement/g) || []).length, 3);
  } finally {
    h.cleanup(dir);
  }
});

test('分区冲突拒绝与 verify/finish 会话作用域过滤', () => {
  const dir = h.baselineProject('node', { prefix: 'sess-gates' });
  try {
    ok(h.runCli('node', dir, ['session', 'new', '--id', 'a']), 'new a');
    ok(h.runCli('node', dir, ['session', 'new', '--id', 'b']), 'new b');
    const mkTask = (id, touch) => ({ id, title: id, acceptance: id, spec: 'docs/specs/demo.md',
      contracts: [h.contractRel('node', 'demo')], steps: [{ title: '实现', status: 'todo', touches: [touch] }] });
    ok(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify(mkTask('A1', 'src/a.js')), '--session', 'a']), 'A1');
    has(bad(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify(mkTask('B1', 'src/a.js')), '--session', 'b']), 2, 'overlap'),
      '会话分区冲突');
    ok(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify(mkTask('B2', 'src/b.js')), '--session', 'b']), 'B2');

    h.writeText(path.join(dir, 'src/a.js'), `${h.defaultSource('node')}\n// a change\n`);
    h.writeText(path.join(dir, 'src/b.js'), 'export const b = 1;\n');
    ok(h.runCli('node', dir, ['verify', '--session', 'a']), 'verify a despite b in progress');
    const finA = ok(h.runCli('node', dir, ['finish', '--session', 'a']), 'finish a not blocked by b in_progress');
    has(finA, '[通过] 收工任务: A1', '[通过] 任务状态: 无 in_progress 任务');
    ok(h.runCli('node', dir, ['verify', '--session', 'b']), 'verify b');

    h.writeText(path.join(dir, 'src/extra.js'), 'export const x = 1;\n');
    has(bad(h.runCli('node', dir, ['verify', '--session', 'a']), 1, 'unowned'), '越界改动文件：src/extra.js');
    fs.unlinkSync(path.join(dir, 'src/extra.js'));

    const verA = ok(h.runCli('node', dir, ['verify', '--session', 'a']), 'verify a parallel');
    has(verA, '[通过] 会话一致性:');
    const verDef = ok(h.runCli('node', dir, ['verify']), 'verify default');
    has(verDef, '[通过] 会话一致性:');
  } finally { h.cleanup(dir); }
});

test('pre-commit 暂存归属校验与 pre-push 全会话检查，doctor 会话校验', () => {
  const dir = h.baselineProject('node', {
    prefix: 'sess-hooks',
    testCommand: ['{node}', '-e', "require('node:fs').appendFileSync(process.argv[1], 'x')", '{root}/.flow/logs/prepush-count.txt'],
  });
  try {
    ok(h.runCli('node', dir, ['init', '--lang', 'node', '--install-hooks']), 'install hooks');
    ok(h.runCli('node', dir, ['session', 'new', '--id', 'a']), 'new a');
    ok(h.runCli('node', dir, ['session', 'new', '--id', 'b']), 'new b');
    ok(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify({
      id: 'HA', title: 'HA', acceptance: 'ha', spec: 'docs/specs/demo.md',
      contracts: [h.contractRel('node', 'demo')],
      steps: [{ title: '实现', status: 'todo', touches: ['src/a.js'] }],
    }), '--session', 'a']), 'add HA');
    ok(h.runCli('node', dir, ['task', 'add', '--json', JSON.stringify({
      id: 'HB', title: 'HB', acceptance: 'hb', spec: 'docs/specs/demo.md',
      contracts: [h.contractRel('node', 'demo')],
      steps: [{ title: '实现', status: 'todo', touches: ['src/b.js'] }],
    }), '--session', 'b']), 'add HB');
    // 混合两个会话暂存失败
    h.writeText(path.join(dir, 'src/a.js'), 'export const a = 1;\n');
    h.writeText(path.join(dir, 'src/b.js'), 'export const b = 1;\n');
    h.git(dir, ['add', 'src/a.js', 'src/b.js']);
    has(bad(h.runCli('node', dir, ['hook', 'pre-commit']), 1, 'mixed staged'), '暂存改动同时属于多个会话');
    h.git(dir, ['reset']);
    // 未归属路径失败
    h.writeText(path.join(dir, 'src/unowned.js'), 'export const u = 1;\n');
    h.git(dir, ['add', 'src/unowned.js']);
    has(bad(h.runCli('node', dir, ['hook', 'pre-commit']), 1, 'unowned staged'), '越界改动文件：src/unowned.js');
    h.git(dir, ['reset']);
    fs.unlinkSync(path.join(dir, 'src/unowned.js'));
    // 单会话暂存通过
    h.git(dir, ['add', 'src/a.js']);
    const pre = ok(h.runCli('node', dir, ['hook', 'pre-commit']), 'pre-commit a');
    has(pre, '暂存归属', '会话 a');
    h.git(dir, ['reset']);
    // pre-push 检查所有活跃会话：b 的完成状态/改动也需要通过；共享检查只执行一次
    h.writeText(path.join(dir, 'docs/specs/demo.md'), '# 示例主题\n\n当前行为摘要。\n\n- 更新。\n');
    const countFile = path.join(dir, '.flow/logs/prepush-count.txt');
    fs.rmSync(countFile, { force: true });
    const push = ok(h.runCli('node', dir, ['hook', 'pre-push']), 'pre-push all');
    has(push, 'dev-flow-kit hook pre-push（等价 verify）', '会话 default', '会话 a', '会话 b');
    assert.equal(fs.readFileSync(countFile, 'utf8').length, 1, 'pre-push 多会话应只执行一次测试命令');
    assert.equal((push.output.match(/\[通过\] 测试命令/g) || []).length, 3, 'pre-push 每个会话仍应输出测试检查');
    // doctor 通过会话一致性
    const doc = ok(h.runCli('node', dir, ['doctor']), 'doctor');
    has(doc, '[通过] 会话一致性:');
    // 手工制造分区重叠，doctor/verify 失败
    const hbFile = path.join(dir, 'tasks/active/HB.json');
    const hb = h.readJson(hbFile);
    hb.steps[0].touches = ['src/a.js'];
    h.writeJson(hbFile, hb);
    has(bad(h.runCli('node', dir, ['doctor']), 1, 'doctor conflict'), '分区重叠');
  } finally { h.cleanup(dir); }
});
