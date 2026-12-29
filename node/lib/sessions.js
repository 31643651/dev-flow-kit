'use strict';
// 并行会话：会话文件、任务归属、任务卡与分区校验
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {
  fail, nowIso, normPath, pathOverlap, ensureDir, readJson, readTextIfExists,
  writeJsonAtomic, writeTextAtomic, resolveFromRoot,
} = require('./util.js');
const { renderCurrentTask, collectTouches } = require('./render.js');
const ledger = require('./ledger.js');

const DEFAULT_SESSION = 'default';
const SESSION_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/;

function isValidSessionId(id) {
  return typeof id === 'string' && SESSION_ID_RE.test(id);
}

function sessionsPath(root, cfg) {
  return path.join(resolveFromRoot(root, cfg.paths.flowDir), 'sessions.json');
}

function defaultSessionRecord() {
  const now = nowIso();
  return {
    id: DEFAULT_SESSION,
    status: 'active',
    currentTaskId: null,
    createdAt: now,
    updatedAt: now,
    closedAt: null,
  };
}

function defaultSessionsData() {
  return { version: 1, sessions: [defaultSessionRecord()] };
}

function ensureDefaultSession(data) {
  if (!data || typeof data !== 'object' || Array.isArray(data) || !Array.isArray(data.sessions)) return false;
  if (data.sessions.some((s) => s && s.id === DEFAULT_SESSION)) return false;
  data.sessions.unshift(defaultSessionRecord());
  return true;
}

function readSessionsSafe(root, cfg) {
  const file = sessionsPath(root, cfg);
  if (!fs.existsSync(file)) {
    return { data: defaultSessionsData(), exists: false, error: null, defaultAdded: false };
  }
  try {
    const data = readJson(file);
    if (!data || typeof data !== 'object' || Array.isArray(data) || !Array.isArray(data.sessions)) {
      return {
        data: defaultSessionsData(), exists: true,
        error: 'sessions.json 结构无效：需要包含 sessions 数组的对象', defaultAdded: false,
      };
    }
    const defaultAdded = ensureDefaultSession(data);
    return { data, exists: true, error: null, defaultAdded };
  } catch (e) {
    return {
      data: defaultSessionsData(), exists: true,
      error: `sessions.json 解析失败：${e.message}`, defaultAdded: false,
    };
  }
}

function loadSessionsStrict(root, cfg) {
  const res = readSessionsSafe(root, cfg);
  if (res.error) throw fail(res.error, 1);
  return res.data;
}

function saveSessions(root, cfg, data) {
  data.version = 1;
  writeJsonAtomic(sessionsPath(root, cfg), data);
}

function getSession(data, id) {
  return ((data && Array.isArray(data.sessions)) ? data.sessions : [])
    .find((s) => s && s.id === id) || null;
}

function createSessionRecord(id) {
  const now = nowIso();
  return {
    id,
    status: 'active',
    currentTaskId: null,
    createdAt: now,
    updatedAt: now,
    closedAt: null,
  };
}

function generateSessionId(data) {
  for (;;) {
    const compact = nowIso().replace(/[-:.]/g, '').replace('T', '-').replace('Z', '');
    const id = `s-${compact.slice(0, 8)}-${compact.slice(9, 15)}-${crypto.randomBytes(2).toString('hex')}`;
    if (isValidSessionId(id) && !getSession(data, id)) return id;
  }
}

function initSessionsLocked(root, cfg) {
  const res = readSessionsSafe(root, cfg);
  if (res.error) throw fail(res.error, 1);
  const changed = !res.exists || res.defaultAdded;
  if (changed) saveSessions(root, cfg, res.data);
  return res.data;
}

function ensureSessionForCommand(data, id, { autoCreate = false } = {}) {
  if (!isValidSessionId(id)) {
    throw fail(`会话 ID 非法：${id}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$）`, 2);
  }
  ensureDefaultSession(data);
  const rec = getSession(data, id);
  if (rec) {
    if (rec.status !== 'active') throw fail(`会话已关闭：${id}`, 2);
    return { record: rec, created: false };
  }
  if (!autoCreate) {
    throw fail(`会话不存在：${id}，请先运行 flow session new --id ${id}`, 2);
  }
  const created = createSessionRecord(id);
  data.sessions.push(created);
  return { record: created, created: true };
}

function resolveExistingSession(root, cfg, id) {
  if (!isValidSessionId(id)) {
    throw fail(`会话 ID 非法：${id}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$）`, 2);
  }
  const res = readSessionsSafe(root, cfg);
  if (res.error) throw fail(res.error, 1);
  const rec = getSession(res.data, id);
  if (!rec) throw fail(`会话不存在：${id}，请先运行 flow session new --id ${id}`, 2);
  if (rec.status !== 'active') throw fail(`会话已关闭：${id}`, 2);
  return { record: rec, data: res.data, defaultAdded: res.defaultAdded };
}

function currentTaskIdForSession(sessionId, index, data) {
  if (sessionId === DEFAULT_SESSION) return (index && index.current) || null;
  const rec = getSession(data, sessionId);
  return (rec && rec.currentTaskId) || null;
}

function sessionCardRel(cfg, sessionId) {
  const rel = normPath(cfg.paths.currentTaskFile);
  if (sessionId === DEFAULT_SESSION) return rel;
  const dir = path.posix.dirname(rel);
  const base = path.posix.basename(rel);
  const ext = path.posix.extname(base);
  const stem = ext ? base.slice(0, -ext.length) : base;
  const name = `${stem}.${sessionId}${ext}`;
  return dir === '.' ? name : path.posix.join(dir, name);
}

function sessionCardPath(root, cfg, sessionId) {
  return resolveFromRoot(root, sessionCardRel(cfg, sessionId));
}

function allSessionCardRelPaths(cfg, data) {
  const out = [];
  const seen = new Set();
  const list = (data && Array.isArray(data.sessions) && data.sessions.length)
    ? data.sessions : [{ id: DEFAULT_SESSION }];
  for (const rec of list) {
    if (!rec || typeof rec.id !== 'string' || !rec.id) continue;
    const rel = sessionCardRel(cfg, rec.id);
    if (!seen.has(rel)) {
      seen.add(rel);
      out.push(rel);
    }
  }
  return out;
}

function readTaskForCard(root, cfg, tid) {
  if (!tid) return null;
  try {
    const task = readJson(ledger.activeFilePath(root, cfg, tid));
    if (!task || typeof task !== 'object' || Array.isArray(task)) return null;
    return task;
  } catch {
    return null;
  }
}

function renderSessionTaskCard(root, cfg, index, data, sessionId) {
  const tid = currentTaskIdForSession(sessionId, index, data);
  const task = readTaskForCard(root, cfg, tid);
  const rel = sessionCardRel(cfg, sessionId);
  ensureDir(path.dirname(sessionCardPath(root, cfg, sessionId)));
  writeTextAtomic(sessionCardPath(root, cfg, sessionId), renderCurrentTask(task, sessionId));
  return rel;
}

function effectiveOwner(task) {
  if (!task || typeof task !== 'object') return null;
  if (Object.prototype.hasOwnProperty.call(task, 'session')) return task.session;
  return DEFAULT_SESSION;
}

function ownedActiveTasks(activeTasks, sessionId) {
  return (activeTasks || []).filter((item) => item && item.task && typeof item.task === 'object'
    && effectiveOwner(item.task) === sessionId);
}

function partitionPairs(activeTasks, { candidateTask = null } = {}) {
  const entries = [];
  for (const item of activeTasks || []) {
    const task = item && item.task;
    if (!task || typeof task !== 'object') continue;
    if (task.status === 'done') continue;
    const owner = effectiveOwner(task);
    if (typeof owner !== 'string' || !owner) continue;
    entries.push({ owner, task });
  }
  if (candidateTask && typeof candidateTask === 'object') {
    const owner = effectiveOwner(candidateTask);
    if (typeof owner === 'string' && owner) entries.push({ owner, task: candidateTask });
  }
  const pairs = [];
  for (let i = 0; i < entries.length; i++) {
    for (let j = i + 1; j < entries.length; j++) {
      const a = entries[i];
      const b = entries[j];
      if (a.owner === b.owner) continue;
      const ta = collectTouches(a.task);
      const tb = collectTouches(b.task);
      for (const pa of ta) {
        for (const pb of tb) {
          if (!pathOverlap(pa, pb)) continue;
          pairs.push({
            owner1: a.owner, taskId1: String(a.task.id || ''), path1: pa,
            owner2: b.owner, taskId2: String(b.task.id || ''), path2: pb,
          });
        }
      }
    }
  }
  return pairs;
}

function findPartitionConflicts(activeTasks, opts = {}) {
  const set = new Set();
  for (const p of partitionPairs(activeTasks, opts)) {
    set.add(`分区重叠：会话 ${p.owner1}（任务 ${p.taskId1}）的 ${p.path1} 与 会话 ${p.owner2}（任务 ${p.taskId2}）的 ${p.path2}`);
  }
  return Array.from(set).sort();
}

function assertNoPartitionConflict(activeTasks, sessionId, candidateTask = null) {
  const pairs = partitionPairs(activeTasks, { candidateTask });
  for (const p of pairs) {
    if (p.owner1 !== sessionId && p.owner2 !== sessionId) continue;
    if (p.owner1 === sessionId) {
      throw fail(`会话分区冲突：${p.path1} 与 会话 ${p.owner2}（任务 ${p.taskId2}）的 ${p.path2} 重叠`, 2);
    }
    throw fail(`会话分区冲突：${p.path2} 与 会话 ${p.owner1}（任务 ${p.taskId1}）的 ${p.path1} 重叠`, 2);
  }
}

function hasParallelSessions(data) {
  return Boolean(data && Array.isArray(data.sessions)
    && data.sessions.some((s) => s && typeof s.id === 'string' && s.id !== DEFAULT_SESSION));
}

function validateSessions(root, cfg, ledgerRes, data) {
  const errors = [];
  const warnings = [];
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    return { errors: ['sessions.json 必须是 JSON 对象'], warnings };
  }
  if (data.version !== 1) errors.push('sessions.version 必须为 1');
  if (!Array.isArray(data.sessions)) {
    errors.push('sessions 必须是数组');
    return { errors, warnings };
  }
  const seen = new Set();
  const records = new Map();
  const activeIds = new Set();
  const closedIds = new Set();
  for (let i = 0; i < data.sessions.length; i++) {
    const rec = data.sessions[i];
    const at = `sessions[${i}]`;
    if (!rec || typeof rec !== 'object' || Array.isArray(rec)) {
      errors.push(`${at} 必须是对象`);
      continue;
    }
    const id = rec.id;
    if (!isValidSessionId(id)) {
      errors.push(`${at}.id 非法：${String(id)}`);
    } else if (seen.has(id)) {
      errors.push(`会话 ID 重复：${id}`);
    } else {
      seen.add(id);
    }
    if (rec.status !== 'active' && rec.status !== 'closed') {
      errors.push(`${at}.status 非法：${String(rec.status)}`);
    }
    if (!Object.prototype.hasOwnProperty.call(rec, 'currentTaskId')
      || (rec.currentTaskId !== null && (typeof rec.currentTaskId !== 'string' || !rec.currentTaskId.trim()))) {
      errors.push(`${at}.currentTaskId 必须是 null 或非空字符串`);
    }
    if (typeof rec.createdAt !== 'string' || !rec.createdAt.trim()) errors.push(`${at}.createdAt 必须是非空字符串`);
    if (typeof rec.updatedAt !== 'string' || !rec.updatedAt.trim()) errors.push(`${at}.updatedAt 必须是非空字符串`);
    if (!Object.prototype.hasOwnProperty.call(rec, 'closedAt')
      || (rec.closedAt !== null && (typeof rec.closedAt !== 'string' || !rec.closedAt.trim()))) {
      errors.push(`${at}.closedAt 必须是 null 或非空字符串`);
    }
    if (typeof id === 'string') {
      if (!records.has(id)) records.set(id, rec);
      if (rec.status === 'active') activeIds.add(id);
      if (rec.status === 'closed') closedIds.add(id);
    }
    if (rec.status === 'closed' && rec.currentTaskId !== null && rec.currentTaskId !== undefined) {
      errors.push(`已关闭会话仍有当前任务：${id}`);
    }
  }
  if (!seen.has(DEFAULT_SESSION)) {
    errors.push('缺少 default 会话');
  } else {
    const def = records.get(DEFAULT_SESSION);
    if (!def || def.status !== 'active') errors.push('default 会话必须保持 active');
  }

  const ledgerUsable = Boolean(ledgerRes && ledgerRes.index && typeof ledgerRes.index === 'object');
  const activeTasks = ledgerRes && Array.isArray(ledgerRes.activeTasks) ? ledgerRes.activeTasks : [];
  const tasksById = new Map();
  if (ledgerUsable) {
    for (const item of activeTasks) {
      const task = item && item.task;
      if (!task || typeof task !== 'object' || Array.isArray(task)) continue;
      if (typeof task.id === 'string' && !tasksById.has(task.id)) tasksById.set(task.id, task);
      const tid = typeof task.id === 'string' ? task.id : '';
      const owner = effectiveOwner(task);
      if (typeof owner === 'string' && owner) {
        if (!seen.has(owner)) errors.push(`任务 ${tid} 归属未知会话：${owner}`);
        else if (!activeIds.has(owner)) errors.push(`任务 ${tid} 归属已关闭会话：${owner}`);
      }
      if (Object.prototype.hasOwnProperty.call(task, 'completedBy')) {
        const cb = task.completedBy;
        if (typeof cb !== 'string' || !cb.trim()) {
          errors.push(`任务 ${tid} 的 completedBy 必须是非空字符串`);
        } else if (!seen.has(cb)) {
          errors.push(`任务 ${tid} 的 completedBy 引用未知会话：${cb}`);
        }
      }
    }
    for (const rec of data.sessions) {
      if (!rec || typeof rec !== 'object' || rec.status !== 'active' || rec.id === DEFAULT_SESSION) continue;
      const tid = rec.currentTaskId;
      if (typeof tid === 'string' && tid) {
        const task = tasksById.get(tid);
        if (!task) {
          errors.push(`会话 ${rec.id} 的当前任务不存在：${tid}`);
        } else {
          if (effectiveOwner(task) !== rec.id) errors.push(`会话 ${rec.id} 的当前任务 ${tid} 归属不一致`);
          if (task.status === 'done') errors.push(`会话 ${rec.id} 的当前任务已完成：${tid}`);
        }
      }
      const task = typeof tid === 'string' ? (tasksById.get(tid) || null) : null;
      const rel = sessionCardRel(cfg, rec.id);
      const existing = readTextIfExists(sessionCardPath(root, cfg, rec.id));
      const expected = renderCurrentTask(task, rec.id);
      if (existing === null) errors.push(`缺少会话任务卡：${rel}`);
      else if (existing !== expected) errors.push(`${rel} 与会话账本不一致`);
    }
    for (const msg of findPartitionConflicts(activeTasks)) errors.push(msg);
  }
  return { errors, warnings };
}

module.exports = {
  DEFAULT_SESSION, SESSION_ID_RE, isValidSessionId, sessionsPath,
  defaultSessionRecord, defaultSessionsData, ensureDefaultSession,
  readSessionsSafe, loadSessionsStrict, saveSessions, getSession,
  createSessionRecord, generateSessionId, initSessionsLocked,
  ensureSessionForCommand, resolveExistingSession, currentTaskIdForSession,
  sessionCardRel, sessionCardPath, allSessionCardRelPaths,
  renderSessionTaskCard, readTaskForCard, effectiveOwner, ownedActiveTasks,
  findPartitionConflicts, partitionPairs, assertNoPartitionConflict,
  hasParallelSessions, validateSessions,
};
