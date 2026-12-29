'use strict';
// 收工/提交/运行命令：finish、verify、hook、run
const { fail } = require('./util.js');
const { loadConfig, tryLoadConfig } = require('./config.js');
const checks = require('./checks.js');
const ledger = require('./ledger.js');
const sessions = require('./sessions.js');
const proc = require('./process.js');
const { printChecks, hasFailure } = require('./args.js');

function ensureGateSession(root, cfg, sessionId) {
  const probe = sessions.readSessionsSafe(root, cfg);
  if (probe.error && sessions.isValidSessionId(sessionId)) return;
  sessions.resolveExistingSession(root, cfg, sessionId);
}

function cmdVerify(root, args, sessionId = 'default') {
  if (args.length) throw fail('verify 不接受参数', 2);
  const cfg = loadConfig(root);
  ensureGateSession(root, cfg, sessionId);
  const { checks: list } = checks.runVerifyChecks(root, cfg, sessionId);
  printChecks('dev-flow-kit verify', list);
  return hasFailure(list) ? 1 : 0;
}

function cmdFinish(root, args, sessionId = 'default') {
  if (args.length) throw fail('finish 不接受参数', 2);
  const cfg = loadConfig(root);
  ensureGateSession(root, cfg, sessionId);
  const { checks: list } = checks.runFinishChecks(root, cfg, sessionId);
  printChecks('dev-flow-kit finish', list);
  if (hasFailure(list)) return 1;
  try {
    const res = ledger.archiveTasks(root, cfg, {});
    if (res.archived.length) {
      console.log(`自动归档：${res.archived.length} 个任务（${res.archived.join(', ')}）`);
    } else {
      console.log('自动归档：无');
    }
  } catch (e) {
    console.error(`错误：自动归档失败：${e.message}`);
    return 1;
  }
  return 0;
}

function cmdHook(root, args) {
  const kind = args[0];
  if (args.length !== 1 || (kind !== 'pre-commit' && kind !== 'pre-push')) {
    throw fail('用法：flow hook pre-commit|pre-push', 2);
  }
  const cfg = loadConfig(root);
  if (kind === 'pre-push') {
    const groups = checks.runPrePushChecks(root, cfg).groups;
    if (groups.length === 1 && groups[0].sessionId === 'default') {
      printChecks('dev-flow-kit hook pre-push（等价 verify）', groups[0].checks);
      return hasFailure(groups[0].checks) ? 1 : 0;
    }
    console.log('dev-flow-kit hook pre-push（等价 verify）');
    let failed = false;
    for (const g of groups) {
      printChecks(`会话 ${g.sessionId}`, g.checks);
      if (hasFailure(g.checks)) failed = true;
    }
    return failed ? 1 : 0;
  }
  const list = checks.runPreCommitChecks(root, cfg);
  printChecks('dev-flow-kit hook pre-commit', list);
  return hasFailure(list) ? 1 : 0;
}

async function cmdRun(root, args) {
  if (args[0] === 'ps') {
    if (args.length !== 1) throw fail('用法：flow run ps', 2);
    const cfg = tryLoadConfig(root).config;
    const reg = proc.listRegistry(root, cfg, { cleanDead: true });
    for (const e of reg.alive) {
      console.log(`id=${e.id} pid=${e.pid} 状态=运行中 命令=${(e.cmd || []).join(' ')} 日志=${e.log} 启动=${e.startedAt}`);
    }
    if (!reg.alive.length) console.log('无运行中进程');
    if (reg.removed.length) console.log(`已清理已结束登记 ${reg.removed.length} 条`);
    for (const n of reg.invalid) console.log(`警告：注册表文件无法解析：${n}`);
    return 0;
  }
  if (args[0] === 'stop') {
    if (args.length !== 2) throw fail('用法：flow run stop <runId>', 2);
    const cfg = tryLoadConfig(root).config;
    const res = proc.stopRun(root, cfg, args[1]);
    console.log(`已终止 ${res.id} pid=${res.pid}${res.wasAlive ? '' : '（进程已结束，仅清理登记）'}`);
    return 0;
  }
  let timeout = null;
  let bg = false;
  let cmd = null;
  let i = 0;
  while (i < args.length) {
    const a = args[i];
    if (a === '--') {
      cmd = args.slice(i + 1);
      break;
    }
    if (a === '--bg') { bg = true; i++; continue; }
    if (a === '--timeout' || a.startsWith('--timeout=')) {
      let raw;
      if (a === '--timeout') {
        if (i + 1 >= args.length) throw fail('选项 --timeout 缺少参数', 2);
        raw = args[i + 1];
        i += 2;
      } else {
        raw = a.slice('--timeout='.length);
        i++;
      }
      const NUM_RE = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;
      if (typeof raw !== 'string' || !NUM_RE.test(raw)) throw fail('--timeout 必须是正数（秒）', 2);
      const n = Number(raw);
      if (!Number.isFinite(n) || n <= 0) throw fail('--timeout 必须是正数（秒）', 2);
      timeout = n;
      continue;
    }
    if (a.startsWith('-')) throw fail(`未知选项：${a}`, 2);
    cmd = args.slice(i);
    break;
  }
  if (!cmd || cmd.length === 0) {
    throw fail('用法：flow run [--timeout N] [--bg] -- <命令...> 或 flow run ps / flow run stop <runId>', 2);
  }
  const loaded = tryLoadConfig(root);
  const cfg = loaded.config;
  const limit = timeout === null ? cfg.run.defaultTimeout : timeout;
  if (bg) {
    const entry = await proc.runBackground(root, cfg, cmd);
    console.log(`已后台启动: ${entry.id} pid=${entry.pid} 日志=${entry.log}`);
    return 0;
  }
  return await proc.runForeground(root, cmd, limit);
}

module.exports = { cmdVerify, cmdFinish, cmdHook, cmdRun };
