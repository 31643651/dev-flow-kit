'use strict';
// session 管理命令：new/list/show/claim/close
const fs = require('node:fs');
const {
  fail, nowIso, readJson, withLock, resolveFromRoot,
} = require('./util.js');
const { loadConfig } = require('./config.js');
const { parseArgs, lastValue } = require('./args.js');
const ledger = require('./ledger.js');
const sessions = require('./sessions.js');

const SESSION_USAGE = '用法：flow session new|list|show|claim|close ...';

function readIndexOptional(root, cfg) {
  const file = ledger.indexPath(root, cfg);
  if (!fs.existsSync(file)) return null;
  try {
    return readJson(file);
  } catch {
    return null;
  }
}

function displayTime(value) {
  return typeof value === 'string' && value.trim() ? value : '-';
}

function cmdSessionNew(root, cfg, rest) {
  const { opts, pos } = parseArgs(rest, { values: ['id'] });
  if (pos.length) throw fail(`session new 不接受位置参数：${pos.join(' ')}`, 2);
  const provided = opts.id ? lastValue(opts.id) : undefined;
  let createdId = '';
  withLock(resolveFromRoot(root, cfg.paths.flowDir), () => {
    const data = sessions.loadSessionsStrict(root, cfg);
    sessions.ensureDefaultSession(data);
    const id = provided !== undefined ? provided : sessions.generateSessionId(data);
    if (!sessions.isValidSessionId(id)) {
      throw fail(`会话 ID 非法：${id}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$）`, 2);
    }
    const existing = sessions.getSession(data, id);
    if (existing) {
      if (existing.status === 'closed') {
        throw fail(`会话 ID 已存在（已关闭，不可复用）：${id}`, 2);
      }
      throw fail(`会话 ID 已存在：${id}`, 2);
    }
    const rec = sessions.createSessionRecord(id);
    data.sessions.push(rec);
    sessions.saveSessions(root, cfg, data);
    sessions.renderSessionTaskCard(root, cfg, null, data, id);
    createdId = id;
  });
  console.log(`已创建会话：${createdId}`);
  return 0;
}

function cmdSessionList(root, cfg, rest) {
  const { opts, pos } = parseArgs(rest, { booleans: ['all'] });
  if (pos.length) throw fail(`session list 不接受位置参数：${pos.join(' ')}`, 2);
  const lines = [];
  withLock(resolveFromRoot(root, cfg.paths.flowDir), () => {
    const res = sessions.readSessionsSafe(root, cfg);
    if (res.error) throw fail(res.error, 1);
    const index = readIndexOptional(root, cfg);
    for (const rec of res.data.sessions || []) {
      if (!rec || typeof rec !== 'object') continue;
      if (rec.status !== 'active' && opts.all !== true) continue;
      const tid = sessions.currentTaskIdForSession(rec.id, index, res.data);
      lines.push(`- ${rec.id} [${rec.status}] 当前任务=${tid || '无'}`);
    }
  });
  for (const line of lines) console.log(line);
  return 0;
}

function cmdSessionShow(root, cfg, rest) {
  const { pos } = parseArgs(rest, {});
  if (pos.length !== 1) throw fail('用法：flow session show <id>', 2);
  const id = pos[0];
  if (!sessions.isValidSessionId(id)) {
    throw fail(`会话 ID 非法：${id}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$）`, 2);
  }
  let out = [];
  withLock(resolveFromRoot(root, cfg.paths.flowDir), () => {
    const res = sessions.readSessionsSafe(root, cfg);
    if (res.error) throw fail(res.error, 1);
    const rec = sessions.getSession(res.data, id);
    if (!rec) throw fail(`会话不存在：${id}，请先运行 flow session new --id ${id}`, 2);
    const index = readIndexOptional(root, cfg);
    const activeTasks = ledger.loadActiveTasks(root, cfg, index);
    const tid = sessions.currentTaskIdForSession(id, index, res.data);
    const owned = sessions.ownedActiveTasks(activeTasks, id);
    out = [
      `会话: ${id}`,
      `状态: ${rec.status}`,
      `当前任务: ${tid || '无'}`,
      `创建时间: ${displayTime(rec.createdAt)}`,
      `更新时间: ${displayTime(rec.updatedAt)}`,
      `关闭时间: ${displayTime(rec.closedAt)}`,
      '归属任务:',
    ];
    if (!owned.length) {
      out.push('  （无）');
    } else {
      for (const item of owned) {
        const task = item.task;
        out.push(`  - ${task.id} [${task.status}] ${task.title}`);
      }
    }
  });
  for (const line of out) console.log(line);
  return 0;
}

function releasePreviousCurrent(root, cfg, index, activeTasks, oldId, sessionId) {
  if (!oldId) return;
  const entry = (index.tasks || []).find((t) => t && t.id === oldId);
  if (entry) entry.session = null;
  const item = (activeTasks || []).find((x) => x && x.task && x.task.id === oldId);
  if (!item || !item.task) return;
  if (sessionId !== 'default' && sessions.effectiveOwner(item.task) !== sessionId) return;
  item.task.session = null;
  ledger.writeActiveTask(root, cfg, item.task);
}

function cmdSessionClaim(root, cfg, rest, sessionId) {
  const { pos } = parseArgs(rest, {});
  if (pos.length !== 1) throw fail('用法：flow session claim <任务id>', 2);
  const id = pos[0];
  withLock(resolveFromRoot(root, cfg.paths.flowDir), () => {
    const sres = sessions.resolveExistingSession(root, cfg, sessionId);
    const data = sres.data;
    const rec = sres.record;
    const index = ledger.loadIndex(root, cfg);
    const activeTasks = ledger.loadActiveTasks(root, cfg, index);
    const item = activeTasks.find((x) => x && x.task && x.task.id === id);
    if (!item) throw fail(`不能认领不存在的任务：${id}`, 2);
    const task = item.task;
    if (task.status === 'done') throw fail(`不能认领已完成任务：${id}`, 2);
    const owner = sessions.effectiveOwner(task);
    if (typeof owner === 'string' && owner && owner !== sessionId) {
      throw fail(`任务已归属其他会话：${id}（归属会话：${owner}）`, 2);
    }
    const candidate = { ...task, session: sessionId };
    sessions.assertNoPartitionConflict(activeTasks, sessionId, candidate);
    const oldId = sessionId === 'default' ? index.current : rec.currentTaskId;
    if (oldId && oldId !== id) {
      releasePreviousCurrent(root, cfg, index, activeTasks, oldId, sessionId);
    }
    task.session = sessionId;
    item.entry.session = sessionId;
    ledger.writeActiveTask(root, cfg, task);
    if (sessionId === 'default') {
      index.current = id;
    } else {
      rec.currentTaskId = id;
      rec.updatedAt = nowIso();
      sessions.saveSessions(root, cfg, data);
    }
    ledger.saveIndex(root, cfg, index);
    sessions.renderSessionTaskCard(root, cfg, index, data, sessionId);
  });
  console.log(`已认领任务：${id}（会话：${sessionId}）`);
  return 0;
}

function cmdSessionClose(root, cfg, rest) {
  const { opts, pos } = parseArgs(rest, { booleans: ['force'] });
  if (pos.length !== 1) throw fail('用法：flow session close <id> [--force]', 2);
  const id = pos[0];
  if (id === sessions.DEFAULT_SESSION) throw fail('默认会话不可关闭', 2);
  if (!sessions.isValidSessionId(id)) {
    throw fail(`会话 ID 非法：${id}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$）`, 2);
  }
  const force = opts.force === true;
  const released = [];
  withLock(resolveFromRoot(root, cfg.paths.flowDir), () => {
    const data = sessions.loadSessionsStrict(root, cfg);
    const rec = sessions.getSession(data, id);
    if (!rec) throw fail(`会话不存在：${id}，请先运行 flow session new --id ${id}`, 2);
    if (rec.status === 'closed') throw fail(`会话已关闭：${id}`, 2);
    const index = readIndexOptional(root, cfg);
    const activeTasks = ledger.loadActiveTasks(root, cfg, index);
    const owned = sessions.ownedActiveTasks(activeTasks, id);
    const busy = Boolean(rec.currentTaskId) || owned.some((item) => item.task.status !== 'done');
    if (!force && busy) {
      throw fail(`会话 ${id} 仍有未完成任务或当前任务，拒绝关闭（可加 --force）`, 2);
    }
    const releasedSet = new Set();
    let indexChanged = false;
    if (force) {
      for (const item of owned) {
        item.task.session = null;
        ledger.writeActiveTask(root, cfg, item.task);
        if (!releasedSet.has(item.task.id)) {
          releasedSet.add(item.task.id);
          released.push(item.task.id);
        }
      }
      if (index && Array.isArray(index.tasks)) {
        for (const entry of index.tasks) {
          if (!entry || typeof entry !== 'object') continue;
          if (releasedSet.has(entry.id) || entry.session === id) {
            entry.session = null;
            indexChanged = true;
            if (!releasedSet.has(entry.id)) {
              releasedSet.add(entry.id);
              released.push(entry.id);
            }
          }
        }
      }
      rec.currentTaskId = null;
    }
    const now = nowIso();
    rec.status = 'closed';
    rec.closedAt = now;
    rec.updatedAt = now;
    sessions.saveSessions(root, cfg, data);
    if (indexChanged && index) ledger.saveIndex(root, cfg, index);
    sessions.renderSessionTaskCard(root, cfg, index, data, id);
  });
  console.log(`已关闭会话：${id}${released.length ? `，已释放任务：${released.join(', ')}` : ''}`);
  return 0;
}

function cmdSession(root, args, sessionId = 'default') {
  const sub = args[0];
  if (!sub) throw fail(SESSION_USAGE, 2);
  const rest = args.slice(1);
  const cfg = loadConfig(root);
  if (sub === 'new') return cmdSessionNew(root, cfg, rest);
  if (sub === 'list') return cmdSessionList(root, cfg, rest);
  if (sub === 'show') return cmdSessionShow(root, cfg, rest);
  if (sub === 'claim') return cmdSessionClaim(root, cfg, rest, sessionId);
  if (sub === 'close') return cmdSessionClose(root, cfg, rest);
  throw fail(`未知 session 子命令：${sub}`, 2);
}

module.exports = { cmdSession, SESSION_USAGE };
