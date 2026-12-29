'use strict';
// 工具链自测：migrate、audit、run（超时树杀/后台/注册表/残留进程）
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const h = require('./helpers.js');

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

test('migrate：共享夹具迁移、备份、重复 id/异常字段、拒绝覆盖', () => {
  const dir = h.tempDir('mig');
  const edgeDir = h.tempDir('mig-edge');
  const customDir = h.tempDir('mig-custom');
  const fromDir = h.tempDir('mig-from');
  try {
    // 1. legacy-tasks.json 无配置迁移
    const src = path.join(dir, 'tasks.json');
    fs.copyFileSync(path.join(h.FIXTURES, 'legacy-tasks.json'), src);
    const original = h.readText(src);
    const res = ok(h.runCli('node', dir, ['migrate']), 'migrate legacy');
    has(res,
      '提示：未找到 flow.config.json，使用默认 node 配置执行迁移（可随后运行 flow init）',
      '迁移完成：活跃任务 2 个，归档任务 2 个',
      '备份文件：tasks/legacy/tasks.backup.json',
      '当前任务：legacy-active',
      '警告：任务 id 重复：legacy-done，已改名',
      '警告：legacy-pending: acceptance 为空，已填占位',
    );
    assert.equal(h.readText(src), original, '原 tasks.json 不应被删除或修改');
    assert.equal(h.readText(path.join(dir, 'tasks/legacy/tasks.backup.json')), original);
    const index = h.readJson(path.join(dir, 'tasks/index.json'));
    assert.equal(index.version, 1);
    assert.equal(index.current, 'legacy-active');
    assert.equal(index.tasks.length, 2);
    assert.deepEqual(index.tasks.map((t) => [t.id, t.status, t.created]), [
      ['legacy-active', 'in_progress', '2026-09-01'],
      ['legacy-pending', 'todo', '2026-09-02'],
    ]);
    const active = h.readJson(path.join(dir, 'tasks/active/legacy-active.json'));
    assert.equal(active.priority, 2);
    assert.deepEqual(active.relatedBugs, ['B1']);
    assert.equal(active.steps[0].title, '旧步骤2');
    assert.equal(active.steps[0].status, 'todo');
    assert.deepEqual(active.steps[0].touches, ['src/b.js']);
    const pending = h.readJson(path.join(dir, 'tasks/active/legacy-pending.json'));
    assert.equal(pending.acceptance, '待补充验收标准');
    assert.deepEqual(pending.steps, [{ title: '字符串步骤', status: 'todo', touches: [] }]);
    const aug = h.readJson(path.join(dir, 'tasks/archive/2026-08.json'));
    assert.equal(aug.length, 1);
    assert.equal(aug[0].id, 'legacy-done');
    assert.equal(aug[0].acceptance, '验收一；验收二');
    assert.equal(aug[0].doneAt, '2026-08-15');
    assert.deepEqual(aug[0].steps, [
      { title: '旧步骤', status: 'done', touches: ['src/a.js'] },
      { title: '新步骤', status: 'todo', touches: [] },
    ]);
    const jul = h.readJson(path.join(dir, 'tasks/archive/2026-07.json'));
    assert.equal(jul.length, 1);
    assert.equal(jul[0].id, 'legacy-done-2');
    assert.equal(jul[0].status, 'done');
    assert.equal(jul[0].title, '重复ID旧任务');
    has({ output: h.readText(path.join(dir, 'CURRENT_TASK.md')) },
      '任务 ID: legacy-active', '状态: in_progress');

    // 再次迁移被拒绝
    const again = bad(h.runCli('node', dir, ['migrate']), 1, 'migrate twice');
    has(again, '分片账本已存在（tasks/index.json），拒绝覆盖');

    // 移除 index 后重跑：备份文件冲突时加时间戳
    fs.unlinkSync(path.join(dir, 'tasks/index.json'));
    const rerun = ok(h.runCli('node', dir, ['migrate']), 'migrate rerun backup conflict');
    const m = /备份文件：(tasks\/legacy\/tasks\.backup\.[0-9]{8}-[0-9]{6}(?:-[0-9]+)?\.json)/.exec(rerun.output);
    assert.ok(m, `应生成带时间戳的备份文件：\n${rerun.output}`);
    assert.ok(fs.existsSync(path.join(dir, m[1])), `备份文件应存在：${m[1]}`);
    assert.equal(h.readText(path.join(dir, m[1])), original);

    // 2. legacy-edge.json 异常字段
    fs.copyFileSync(path.join(h.FIXTURES, 'legacy-edge.json'), path.join(edgeDir, 'tasks.json'));
    const edge = ok(h.runCli('node', edgeDir, ['migrate']), 'migrate edge');
    const today = new Date().toISOString().slice(0, 10);
    has(edge,
      '迁移完成：活跃任务 1 个，归档任务 1 个',
      '当前任务：无',
      '警告：第 1 个任务缺少合法 id，已自动生成',
      '警告：T1: title 为空，已填占位',
      '警告：T1: acceptance 为空，已填占位',
      `警告：T1: created 缺失或非法，已使用 ${today}`,
      '警告：第 2 个任务缺少合法 id，已自动生成',
      '警告：原 current=ghost 对应任务不在活跃列表（可能已完成或缺失），已清空',
    );
    const eIndex = h.readJson(path.join(edgeDir, 'tasks/index.json'));
    assert.equal(eIndex.current, null);
    assert.equal(eIndex.tasks.length, 1);
    assert.equal(eIndex.tasks[0].id, 'T1');
    const t1 = h.readJson(path.join(edgeDir, 'tasks/active/T1.json'));
    assert.equal(t1.title, '未命名任务');
    assert.equal(t1.acceptance, '待补充验收标准');
    assert.equal(t1.created, today);
    assert.equal(t1.status, 'todo');
    assert.deepEqual(t1.steps, [{ title: '缺失 id 的步骤', status: 'todo', touches: [] }]);
    const oct = h.readJson(path.join(edgeDir, 'tasks/archive/2026-10.json'));
    assert.equal(oct.length, 1);
    assert.equal(oct[0].id, 'T2');
    assert.equal(oct[0].title, '坏 ID 任务');
    assert.equal(oct[0].acceptance, '42');
    assert.equal(oct[0].status, 'done');
    assert.equal(oct[0].created, '2026-10-01');

    // migrate 后运行 init 不应覆盖分片账本
    ok(h.runCli('node', edgeDir, ['init', '--lang', 'node', '--merge-agents']), 'init after migrate');
    assert.ok(fs.existsSync(path.join(edgeDir, 'tasks/active/T1.json')));
    assert.equal(h.readJson(path.join(edgeDir, 'tasks/index.json')).current, null);
    assert.equal(h.readJson(path.join(edgeDir, 'tasks/index.json')).tasks.length, 1);

    // 3. 已有配置时按配置路径迁移
    h.writeText(path.join(customDir, 'flow.config.json'), JSON.stringify({
      version: 1, language: 'node', paths: { tasksDir: 'ledger' },
    }, null, 2));
    fs.copyFileSync(path.join(h.FIXTURES, 'legacy-tasks.json'), path.join(customDir, 'tasks.json'));
    const custom = ok(h.runCli('node', customDir, ['migrate']), 'migrate custom config');
    has(custom,
      '迁移完成：活跃任务 2 个，归档任务 2 个',
      '备份文件：ledger/legacy/tasks.backup.json',
    );
    assert.ok(fs.existsSync(path.join(customDir, 'ledger/index.json')));
    assert.ok(fs.existsSync(path.join(customDir, 'ledger/active/legacy-active.json')));
    assert.ok(!fs.existsSync(path.join(customDir, 'tasks/index.json')));

    // 4. --from 指定路径
    fs.mkdirSync(path.join(fromDir, 'old'), { recursive: true });
    fs.copyFileSync(path.join(h.FIXTURES, 'legacy-edge.json'), path.join(fromDir, 'old', 'legacy.json'));
    const fromRes = ok(h.runCli('node', fromDir, ['migrate', '--from', 'old/legacy.json']), 'migrate --from');
    has(fromRes, '迁移完成：活跃任务 1 个，归档任务 1 个', '备份文件：tasks/legacy/tasks.backup.json');
  } finally {
    h.cleanup(dir);
    h.cleanup(edgeDir);
    h.cleanup(customDir);
    h.cleanup(fromDir);
  }
});

test('migrate 错误场景与退出码', () => {
  const dir = h.tempDir('mig-err');
  try {
    // 缺少旧账本
    has(bad(h.runCli('node', dir, ['migrate']), 1, 'missing legacy'), '旧账本文件不存在：tasks.json');
    has(bad(h.runCli('node', dir, ['migrate', '--from', 'missing.json']), 1, 'missing from'), '旧账本文件不存在：missing.json');
    // 配置存在但非法
    h.writeText(path.join(dir, 'flow.config.json'), '{bad');
    fs.copyFileSync(path.join(h.FIXTURES, 'legacy-tasks.json'), path.join(dir, 'tasks.json'));
    let res = bad(h.runCli('node', dir, ['migrate']), 2, 'invalid config');
    has(res, 'flow.config.json 无效：');
    assert.ok(!fs.existsSync(path.join(dir, 'tasks/index.json')), '配置无效时不应写账本');
    fs.unlinkSync(path.join(dir, 'flow.config.json'));
    // 解析失败
    h.writeText(path.join(dir, 'tasks.json'), '{bad');
    res = bad(h.runCli('node', dir, ['migrate']), 1, 'bad legacy json');
    has(res, '旧账本解析失败：');
    // 格式无效
    h.writeText(path.join(dir, 'tasks.json'), '{"tasks": {}}');
    res = bad(h.runCli('node', dir, ['migrate']), 1, 'bad legacy shape');
    has(res, '旧账本格式无效：需要包含 tasks 数组的 JSON 对象');
    // 用法错误
    has(bad(h.runCli('node', dir, ['migrate', '多余']), 2, 'migrate pos'), 'migrate 不接受位置参数');
    has(bad(h.runCli('node', dir, ['migrate', '--from']), 2, 'migrate from no value'), '选项 --from 缺少参数');
    has(bad(h.runCli('node', dir, ['migrate', '--bad']), 2, 'migrate unknown'), '未知选项 --bad');
    assert.ok(!fs.existsSync(path.join(dir, 'tasks/index.json')));
  } finally {
    h.cleanup(dir);
  }
});

test('audit：五项检查全部通过、警告场景与编号/映射/新鲜度问题', () => {
  const passDir = h.baselineProject('node', {
    prefix: 'audit-pass',
    mutateConfig: (cfg) => { cfg.intentMap = { demo: ['src/demo.js'] }; },
    beforeCommit: (d) => {
      h.writeText(path.join(d, h.goldensRel('node', 'demo')), '{"eps":0.01,"cases":[1]}\n');
      h.writeText(path.join(d, 'src/shared/util.js'), 'export const shared = 1;\n');
    },
  });
  const staleDir = h.baselineProject('node', {
    prefix: 'audit-fresh',
    mutateConfig: (cfg) => { cfg.intentMap = { demo: ['src/demo.js'] }; },
  });
  const goldenDir = h.baselineProject('node', {
    prefix: 'audit-golden',
    mutateConfig: (cfg) => { cfg.intentMap = { demo: ['src/demo.js'] }; },
    beforeCommit: (d) => {
      h.writeText(path.join(d, h.goldensRel('node', 'demo')), '{"eps":0.01,"cases":[1]}\n');
    },
  });
  const plainDir = h.tempDir('audit-nongit');
  try {
    // 1. 全部通过
    const pass = ok(h.runCli('node', passDir, ['audit']), 'audit pass');
    has(pass,
      'dev-flow-kit 审计（警告制）',
      '[通过] 1. 新鲜度: 检查 1 个主题',
      '[通过] 2. 契约存在性: 全部 1 个主题均有契约测试',
      '[通过] 3. goldens 与契约: 一致',
      '[通过] 4. ADR 编号: 暂无 ADR',
      '[通过] 5. 映射覆盖: intentMap 覆盖完整',
      '审计完成：警告 0 项',
    );

    // 2. 未映射源码 top-level
    h.writeText(path.join(passDir, 'src/extra/x.js'), 'export const x = 1;\n');
    const unmapped = ok(h.runCli('node', passDir, ['audit']), 'audit unmapped');
    has(unmapped, '[警告] 5. 映射覆盖: 发现 1 个未映射顶层项', '未映射源码：src/extra');
    fs.rmSync(path.join(passDir, 'src/extra'), { recursive: true, force: true });

    // 3. 孤儿 SPEC：缺契约与 goldens
    h.writeText(path.join(passDir, 'docs/specs/orphan.md'), '# 孤儿主题\n');
    const orphan = ok(h.runCli('node', passDir, ['audit']), 'audit orphan');
    has(orphan,
      '[警告] 2. 契约存在性: 缺少 1 个契约测试',
      'test/contracts/orphan.contract.test.js',
      '[警告] 3. goldens 与契约: 发现 1 项警告',
      '主题 orphan: 缺少 契约测试、goldens',
    );
    fs.unlinkSync(path.join(passDir, 'docs/specs/orphan.md'));

    // 4. ADR 连续 -> 跳号 + 重复
    ok(h.runCli('node', passDir, ['new-adr', '第一条']), 'adr1');
    ok(h.runCli('node', passDir, ['new-adr', '第二条']), 'adr2');
    const adrOk = ok(h.runCli('node', passDir, ['audit']), 'audit adr ok');
    has(adrOk, '[通过] 4. ADR 编号: 连续（共 2 个）', '审计完成：警告 0 项');
    h.writeText(path.join(passDir, 'docs/adr/0004-a.md'), '# a\n');
    h.writeText(path.join(passDir, 'docs/adr/0004-b.md'), '# b\n');
    const adrWarn = ok(h.runCli('node', passDir, ['audit']), 'audit adr warn');
    has(adrWarn,
      '[警告] 4. ADR 编号: 发现 2 项编号问题',
      'ADR 编号重复：0004（0004-a.md, 0004-b.md）',
      'ADR 编号跳号：缺少 0003 至 0003',
    );
    has(bad(h.runCli('node', passDir, ['audit', '多余']), 2, 'audit args'), 'audit 不接受参数');

    // 5. 新鲜度警告：源码提交时间晚于 SPEC 超过阈值
    h.writeText(path.join(staleDir, 'src/demo.js'), `${h.defaultSource('node')}\n// newer\n`);
    h.commitAll(staleDir, 'source newer', { date: '2030-01-01T00:00:00Z' });
    const fresh = ok(h.runCli('node', staleDir, ['audit']), 'audit freshness');
    has(fresh,
      '[警告] 1. 新鲜度: 发现 1 项警告',
      '主题 demo: 源码最后更新晚于 SPEC/history',
      '（阈值 30）',
    );

    // 6. goldens 与契约提交时间脱节
    h.writeText(path.join(goldenDir, h.goldensRel('node', 'demo')), '{"eps":0.01,"cases":[2]}\n');
    h.commitAll(goldenDir, 'goldens newer', { date: '2020-01-01T00:00:00Z' });
    const golden = ok(h.runCli('node', goldenDir, ['audit']), 'audit goldens time');
    has(golden,
      '[警告] 3. goldens 与契约: 发现 1 项警告',
      '主题 demo: goldens 与契约最后提交相差',
      '审计完成：警告 1 项',
    );

    // 7. 非 git 仓库降级
    ok(h.runCli('node', plainDir, ['init', '--lang', 'node']), 'init audit non-git');
    h.writeText(path.join(plainDir, 'docs/specs/demo.md'), '# 示例\n');
    h.writeText(path.join(plainDir, 'test/contracts/demo.contract.test.js'), '// 契约\n');
    h.writeText(path.join(plainDir, 'test/contracts/goldens/demo.json'), '{"cases":[]}\n');
    const nongit = ok(h.runCli('node', plainDir, ['audit']), 'audit non-git');
    has(nongit,
      '[警告] 1. 新鲜度: 非 git 仓库，跳过新鲜度检查',
      '[通过] 2. 契约存在性: 全部 1 个主题均有契约测试',
      '[警告] 3. goldens 与契约: 非 git 仓库，跳过提交时间对比',
      '[通过] 4. ADR 编号: 暂无 ADR',
      '[通过] 5. 映射覆盖: 未发现源码目录，跳过',
      '审计完成：警告 2 项',
    );
  } finally {
    h.cleanup(passDir);
    h.cleanup(staleDir);
    h.cleanup(goldenDir);
    h.cleanup(plainDir);
  }
});

test('audit 合并路径历史查询，减少 git log 进程次数', () => {
  const dir = h.baselineProject('node', {
    prefix: 'audit-perf',
    mutateConfig: (cfg) => {
      cfg.intentMap = {
        demo: ['src/demo.js', 'src/a', 'src/b'],
        demo2: ['src/demo2.js', 'src/c', 'src/d'],
      };
    },
    beforeCommit: (d) => {
      h.writeText(path.join(d, 'docs/specs/demo2.md'), '# 第二主题\n\n摘要。\n');
      h.writeText(path.join(d, 'docs/specs/demo2.history.md'), '# 历史\n');
      h.writeText(path.join(d, h.contractRel('node', 'demo2')), '// 契约\n');
      h.writeText(path.join(d, h.goldensRel('node', 'demo')), '{"cases":[]}\n');
      h.writeText(path.join(d, h.goldensRel('node', 'demo2')), '{"cases":[]}\n');
      h.writeText(path.join(d, 'src/demo2.js'), h.defaultSource('node'));
    },
  });
  try {
    const git = require('../lib/git.js');
    const { cmdAudit } = require('../lib/cmd-audit.js');
    assert.equal(typeof git.createContext, 'function', 'git 模块应提供单次执行上下文');
    const calls = [];
    const orig = git.runGit;
    git.runGit = (root, args, ...rest) => {
      calls.push(args);
      return orig(root, args, ...rest);
    };
    const origLog = console.log;
    console.log = () => {};
    try {
      cmdAudit(dir, []);
    } finally {
      console.log = origLog;
      git.runGit = orig;
    }
    const logs = calls.filter((a) => a[0] === 'log');
    assert.ok(logs.length > 0, '应记录到 git log 调用');
    assert.ok(logs.length <= 8, `audit 的 git log 调用应合并为 <= 8 次，实际 ${logs.length}：${JSON.stringify(logs)}`);
  } finally {
    h.cleanup(dir);
  }
});

test('run：前台命令/退出码/启动失败、超时树杀、后台注册表与 ps/stop', () => {
  const dir = h.baselineProject('node', { prefix: 'run' });
  const pidFile = path.join(dir, '.flow', 'tree-pids.json');
  let bgPid = null;
  let bgId = null;
  let treePids = null;
  try {
    // 前台通过 / 非零退出码 / 启动失败
    const pass = ok(h.runCli('node', dir, ['run', '--', NODE, '-e', 'console.log("hello-run")']), 'run pass');
    has(pass, 'hello-run');
    const failCode = bad(h.runCli('node', dir, ['run', '--', NODE, '-e', 'process.exit(3)']), 3, 'run exit 3');
    assert.equal(failCode.status, 3);
    const missing = bad(h.runCli('node', dir, ['run', '--', 'definitely-missing-command-xyz-123']), 127, 'run missing');
    has(missing, '命令启动失败');

    // 超时树杀：子进程再派生孙进程，验证两者均终止
    const treeScript = [
      'const { spawn } = require("node:child_process");',
      'const fs = require("node:fs");',
      'const g = spawn(process.execPath, ["-e", "setInterval(()=>{},1000)"], { stdio: "ignore", windowsHide: true });',
      `fs.writeFileSync(${JSON.stringify(pidFile)}, JSON.stringify({ child: process.pid, grand: g.pid }));`,
      'setInterval(()=>{}, 1000);',
    ].join('\n');
    const timeoutRes = bad(
      h.runCli('node', dir, ['run', '--timeout', '1', '--', NODE, '-e', treeScript]),
      124,
      'run timeout',
    );
    has(timeoutRes, '命令超时（1 秒），正在终止进程树：pid=');
    treePids = h.readJson(pidFile);
    assert.ok(treePids.child > 0 && treePids.grand > 0);
    assert.ok(h.waitFor(() => !h.pidAlive(treePids.child) && !h.pidAlive(treePids.grand), 8000),
      `超时后子进程与孙进程均应终止：${JSON.stringify(treePids)}`);

    // 超时与用法参数校验
    const timeoutBad = [
      [['run', '--timeout', 'abc', '--', NODE, '-e', 'process.exit(0)'], '--timeout 必须是正数（秒）'],
      [['run', '--timeout=0', '--', NODE, '-e', 'process.exit(0)'], '--timeout 必须是正数（秒）'],
      [['run', '--timeout=-1', '--', NODE, '-e', 'process.exit(0)'], '--timeout 必须是正数（秒）'],
      [['run', '--timeout'], '选项 --timeout 缺少参数'],
      [['run', '--bad', '--', NODE, '-e', 'process.exit(0)'], '未知选项：--bad'],
      [['run'], '用法：flow run [--timeout N] [--bg] -- <命令...> 或 flow run ps / flow run stop <runId>'],
      [['run', 'ps', 'extra'], '用法：flow run ps'],
      [['run', 'stop'], '用法：flow run stop <runId>'],
      [['run', 'stop', '../bad'], '非法的 runId：../bad'],
      [['run', '--bg', '--', 'definitely-missing-command-xyz-123'], '后台命令启动失败'],
    ];
    for (const [args, expected] of timeoutBad) {
      const code = expected === '后台命令启动失败' ? 127 : 2;
      const res = bad(h.runCli('node', dir, args), code, `run usage ${args.join(' ')}`);
      has(res, expected);
    }
    // stop missing-run 为业务错误退出 1
    bad(h.runCli('node', dir, ['run', 'stop', 'missing-run']), 1, 'stop missing exit 1');

    // 后台运行：ps、残留进程、stop
    const bg = ok(h.runCli('node', dir, ['run', '--bg', '--', NODE, '-e', 'setInterval(()=>{}, 1000)']), 'run bg');
    const m = /已后台启动: (r-[0-9]+-[0-9a-f]+) pid=(\d+) 日志=([^\s]+)/.exec(bg.output);
    assert.ok(m, `后台启动输出应含 id/pid/日志：\n${bg.output}`);
    bgId = m[1];
    bgPid = Number.parseInt(m[2], 10);
    assert.equal(m[3], `.flow/logs/${bgId}.log`);
    assert.ok(fs.existsSync(path.join(dir, '.flow', 'run', `${bgId}.json`)), '应写入进程注册表');
    assert.ok(fs.existsSync(path.join(dir, '.flow', 'logs', `${bgId}.log`)), '应创建日志文件');
    assert.ok(h.waitFor(() => h.pidAlive(bgPid), 5000), '后台进程应存活');
    const ps = ok(h.runCli('node', dir, ['run', 'ps']), 'run ps');
    has(ps, `id=${bgId} pid=${bgPid} 状态=运行中`, '命令=');
    assert.ok(ps.output.includes(`.flow/logs/${bgId}.log`));

    const residual = bad(h.runCli('node', dir, ['verify']), 1, 'verify residual');
    has(residual,
      '[失败] 残留进程: 发现存活进程 1 个',
      `残留进程：id=${bgId} pid=${bgPid} cmd=`,
      `请运行 flow run stop ${bgId}`,
    );

    const stop = ok(h.runCli('node', dir, ['run', 'stop', bgId]), 'run stop');
    has(stop, `已终止 ${bgId} pid=${bgPid}`);
    no(stop, '进程已结束');
    assert.ok(!fs.existsSync(path.join(dir, '.flow', 'run', `${bgId}.json`)), 'stop 后应清理注册表');
    assert.ok(h.waitFor(() => !h.pidAlive(bgPid), 8000), 'stop 后进程应终止');
    bgPid = null;
    const psAfter = ok(h.runCli('node', dir, ['run', 'ps']), 'run ps after stop');
    has(psAfter, '无运行中进程');
    ok(h.runCli('node', dir, ['verify']), 'verify after stop');

    // 已结束进程的 stop 仅清理登记
    const bg2 = ok(h.runCli('node', dir, ['run', '--bg', '--', NODE, '-e', 'process.exit(0)']), 'run bg short');
    const m2 = /已后台启动: (r-[0-9]+-[0-9a-f]+) pid=(\d+)/.exec(bg2.output);
    assert.ok(m2);
    const id2 = m2[1];
    const pid2 = Number.parseInt(m2[2], 10);
    assert.ok(h.waitFor(() => !h.pidAlive(pid2), 5000), '短命令进程应结束');
    const stop2 = ok(h.runCli('node', dir, ['run', 'stop', id2]), 'stop dead');
    has(stop2, `已终止 ${id2} pid=${pid2}（进程已结束，仅清理登记）`);
    assert.ok(!fs.existsSync(path.join(dir, '.flow', 'run', `${id2}.json`)));

    // 已死亡注册表在残留检查中自动清理并保持通过
    const dead = spawnSync(NODE, ['-e', '']);
    const deadPid = dead.pid;
    assert.ok(h.waitFor(() => !h.pidAlive(deadPid), 5000), '夹具进程应已结束');
    h.writeJson(path.join(dir, '.flow', 'run', 'dead-run.json'), {
      id: 'dead-run', cmd: [NODE, '-e', ''], pid: deadPid, startedAt: '2026-01-01T00:00:00.000Z', log: '.flow/logs/dead-run.log',
    });
    const verDead = ok(h.runCli('node', dir, ['verify']), 'verify dead registry');
    has(verDead, '[通过] 残留进程: 无残留进程（清理已结束登记 1 条）');
    assert.ok(!fs.existsSync(path.join(dir, '.flow', 'run', 'dead-run.json')));

    // 异常注册表按失败处理；run ps 仅警告并退出 0
    h.writeText(path.join(dir, '.flow', 'run', 'bad.json'), '{bad');
    h.writeText(path.join(dir, '.flow', 'run', 'empty.json'), '{}');
    const verBad = bad(h.runCli('node', dir, ['verify']), 1, 'verify invalid registry');
    has(verBad,
      '[失败] 残留进程: 发现异常登记 2 个',
      '注册表文件无法解析或格式无效：bad.json',
      '注册表文件无法解析或格式无效：empty.json',
    );
    const psBad = ok(h.runCli('node', dir, ['run', 'ps']), 'run ps invalid registry');
    has(psBad,
      '无运行中进程',
      '警告：注册表文件无法解析：bad.json',
      '警告：注册表文件无法解析：empty.json',
    );
    fs.unlinkSync(path.join(dir, '.flow', 'run', 'bad.json'));
    fs.unlinkSync(path.join(dir, '.flow', 'run', 'empty.json'));
    ok(h.runCli('node', dir, ['verify']), 'verify after cleanup registry');
  } finally {
    if (bgId) h.killPid(bgPid);
    if (treePids) {
      h.killPid(treePids.child);
      h.killPid(treePids.grand);
    }
    h.cleanup(dir);
  }
});
