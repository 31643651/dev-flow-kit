'use strict';
// 分片任务账本：读写、结构校验、归档
const fs = require('node:fs');
const path = require('node:path');
const {
  fail, nowIso, todayStr, isDateStr, daysBetween,
  ensureDir, readJson, writeJsonAtomic, writeTextAtomic, withLock, resolveFromRoot, normPath,
} = require('./util.js');
const { renderCurrentTask } = require('./render.js');

const VALID_STATUS = ['todo', 'in_progress', 'blocked', 'done'];

function tasksDir(root, cfg) { return resolveFromRoot(root, cfg.paths.tasksDir); }
function indexPath(root, cfg) { return path.join(tasksDir(root, cfg), 'index.json'); }
function activeDir(root, cfg) { return path.join(tasksDir(root, cfg), 'active'); }
function archiveDir(root, cfg) { return path.join(tasksDir(root, cfg), 'archive'); }
function activeFilePath(root, cfg, id) { return path.join(activeDir(root, cfg), `${id}.json`); }
function currentTaskPath(root, cfg) { return resolveFromRoot(root, cfg.paths.currentTaskFile); }

function loadIndex(root, cfg) {
  const file = indexPath(root, cfg);
  if (!fs.existsSync(file)) throw fail(`账本索引缺失：${normPath(cfg.paths.tasksDir)}/index.json`);
  let data;
  try {
    data = readJson(file);
  } catch (e) {
    throw fail(`账本索引解析失败：${e.message}`);
  }
  return data;
}

function saveIndex(root, cfg, index) {
  index.updatedAt = nowIso();
  writeJsonAtomic(indexPath(root, cfg), index);
}

function makeIndexEntry(task) {
  const entry = {
    id: task.id,
    title: task.title,
    status: task.status,
    file: `active/${task.id}.json`,
    created: task.created,
  };
  if (Object.prototype.hasOwnProperty.call(task, 'session')) entry.session = task.session;
  return entry;
}

function writeActiveTask(root, cfg, task) {
  writeJsonAtomic(activeFilePath(root, cfg, task.id), task);
}

// 根据 index.current 读取当前任务并重渲染 CURRENT_TASK.md
function renderAndWrite(root, cfg, index) {
  let currentTask = null;
  if (index && index.current) {
    const entry = (index.tasks || []).find((t) => t.id === index.current);
    if (entry) {
      try { currentTask = readJson(activeFilePath(root, cfg, entry.id)); } catch { currentTask = null; }
    }
  }
  writeTextAtomic(currentTaskPath(root, cfg), renderCurrentTask(currentTask));
}

function validateTaskFields(task) {
  const errors = [];
  if (!task || typeof task !== 'object' || Array.isArray(task)) return ['任务必须是 JSON 对象'];
  if (typeof task.id !== 'string' || !/^[A-Za-z0-9._-]+$/.test(task.id) || task.id === '.' || task.id === '..') {
    errors.push('id 非法（需匹配 ^[A-Za-z0-9._-]+$）');
  }
  if (typeof task.title !== 'string' || !task.title.trim()) errors.push('title 必须是非空字符串');
  if (!VALID_STATUS.includes(task.status)) errors.push(`status 非法：${String(task.status)}`);
  if (typeof task.acceptance !== 'string' || !task.acceptance.trim()) errors.push('acceptance 必须是非空字符串');
  if (!isDateStr(task.created)) errors.push('created 必须是 YYYY-MM-DD');
  if (task.spec !== undefined && typeof task.spec !== 'string') errors.push('spec 必须是字符串');
  if (task.contracts !== undefined) {
    if (!Array.isArray(task.contracts) || task.contracts.some((x) => typeof x !== 'string')) {
      errors.push('contracts 必须是字符串数组');
    }
  }
  if (task.requiresAdr !== undefined && typeof task.requiresAdr !== 'boolean') errors.push('requiresAdr 必须是布尔值');
  if (task.adrWaived !== undefined && typeof task.adrWaived !== 'string') errors.push('adrWaived 必须是字符串');
  if (task.infra !== undefined && typeof task.infra !== 'boolean') errors.push('infra 必须是布尔值');
  if (task.doneAt !== undefined && !isDateStr(task.doneAt)) errors.push('doneAt 必须是 YYYY-MM-DD');
  if (Object.prototype.hasOwnProperty.call(task, 'session')
    && task.session !== null
    && (typeof task.session !== 'string' || !task.session.trim())) {
    errors.push('session 必须是字符串或 null');
  }
  if (Object.prototype.hasOwnProperty.call(task, 'completedBy')
    && (typeof task.completedBy !== 'string' || !task.completedBy.trim())) {
    errors.push('completedBy 必须是非空字符串');
  }
  if (!Array.isArray(task.steps)) {
    errors.push('steps 必须是数组');
  } else {
    task.steps.forEach((step, i) => {
      const at = `steps[${i}]`;
      if (!step || typeof step !== 'object' || Array.isArray(step)) {
        errors.push(`${at} 必须是对象`);
        return;
      }
      if (Object.prototype.hasOwnProperty.call(step, 'text') || Object.prototype.hasOwnProperty.call(step, 'done')) {
        errors.push(`${at} 使用了旧版 text/done 字段，请改为 title/status`);
      }
      if (typeof step.title !== 'string' || !step.title.trim()) errors.push(`${at}.title 必须是非空字符串`);
      if (step.status !== 'todo' && step.status !== 'done') errors.push(`${at}.status 只能是 todo 或 done`);
      if (!Array.isArray(step.touches) || step.touches.some((x) => typeof x !== 'string' || !x.trim())) {
        errors.push(`${at}.touches 必须是非空字符串数组（可为 []）`);
      }
    });
  }
  return errors;
}

function loadActiveTasks(root, cfg, index) {
  const out = [];
  for (const entry of (index && Array.isArray(index.tasks) ? index.tasks : [])) {
    if (!entry || typeof entry.id !== 'string') continue;
    try {
      const task = readJson(activeFilePath(root, cfg, entry.id));
      out.push({ entry, task });
    } catch {
      out.push({ entry, task: null });
    }
  }
  return out;
}

function validateLedger(root, cfg) {
  const errors = [];
  let index = null;
  try {
    index = loadIndex(root, cfg);
  } catch (e) {
    return { ok: false, errors: [e.message], index: null, activeTasks: [] };
  }
  if (!index || typeof index !== 'object' || Array.isArray(index)) {
    return { ok: false, errors: ['index.json 必须是 JSON 对象'], index: null, activeTasks: [] };
  }
  if (index.version !== 1) errors.push('index.version 必须为 1');
  if (index.current !== undefined && index.current !== null && typeof index.current !== 'string') {
    errors.push('index.current 必须是字符串或 null');
  }
  if (!Array.isArray(index.tasks)) {
    errors.push('index.tasks 必须是数组');
    return { ok: false, errors, index, activeTasks: [] };
  }
  const seen = new Map();
  const activeTasks = [];
  for (let i = 0; i < index.tasks.length; i++) {
    const entry = index.tasks[i];
    const at = `index.tasks[${i}]`;
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
      errors.push(`${at} 必须是对象`);
      continue;
    }
    if (typeof entry.id !== 'string' || !/^[A-Za-z0-9._-]+$/.test(entry.id) || entry.id === '.' || entry.id === '..') {
      errors.push(`${at}.id 非法`);
      continue;
    }
    if (seen.has(entry.id)) {
      errors.push(`索引存在重复任务 id：${entry.id}`);
      continue;
    }
    seen.set(entry.id, entry);
    if (typeof entry.title !== 'string' || !entry.title.trim()) errors.push(`${at}.title 必须是非空字符串`);
    if (!VALID_STATUS.includes(entry.status)) errors.push(`${at}.status 非法：${String(entry.status)}`);
    if (typeof entry.created !== 'string' || !isDateStr(entry.created)) errors.push(`${at}.created 必须是 YYYY-MM-DD`);
    const expectedFile = `active/${entry.id}.json`;
    if (normPath(String(entry.file || '')) !== expectedFile) {
      errors.push(`${at}.file 应为 ${expectedFile}`);
    }
    const file = activeFilePath(root, cfg, entry.id);
    if (!fs.existsSync(file)) {
      errors.push(`缺失活跃任务文件：${expectedFile}`);
      activeTasks.push({ entry, task: null });
      continue;
    }
    let task;
    try {
      task = readJson(file);
    } catch (e) {
      errors.push(`${expectedFile} 解析失败：${e.message}`);
      activeTasks.push({ entry, task: null });
      continue;
    }
    for (const msg of validateTaskFields(task)) errors.push(`${expectedFile}: ${msg}`);
    if (task && typeof task === 'object' && !Array.isArray(task)) {
      if (task.id !== entry.id) errors.push(`${expectedFile}: id 与索引不一致`);
      if (task.status !== entry.status) errors.push(`${expectedFile}: status 与索引不一致`);
      if (task.title !== entry.title) errors.push(`${expectedFile}: title 与索引不一致`);
      if (task.created !== entry.created) errors.push(`${expectedFile}: created 与索引不一致`);
      const entryHasSession = Object.prototype.hasOwnProperty.call(entry, 'session');
      const taskHasSession = Object.prototype.hasOwnProperty.call(task, 'session');
      if (entryHasSession !== taskHasSession || (entryHasSession && entry.session !== task.session)) {
        errors.push(`${expectedFile}: session 与索引不一致`);
      }
    }
    activeTasks.push({ entry, task });
  }
  if (index.current !== null && index.current !== undefined && !seen.has(index.current)) {
    errors.push(`index.current 指向不存在的任务：${index.current}`);
  }
  // 检查孤立 active 文件
  const dir = activeDir(root, cfg);
  if (fs.existsSync(dir)) {
    for (const name of fs.readdirSync(dir)) {
      if (!name.endsWith('.json')) continue;
      const id = name.slice(0, -5);
      if (!seen.has(id)) errors.push(`存在未登记索引的孤立活跃任务文件：active/${name}`);
    }
  }
  // 检查归档文件完整性与跨文件重复 id
  const archDir = archiveDir(root, cfg);
  const archivedIds = new Set();
  if (fs.existsSync(archDir)) {
    for (const name of fs.readdirSync(archDir)) {
      if (!name.endsWith('.json')) continue;
      let arr;
      try {
        arr = readJson(path.join(archDir, name));
      } catch (e) {
        errors.push(`归档文件 archive/${name} 解析失败：${e.message}`);
        continue;
      }
      if (!Array.isArray(arr)) {
        errors.push(`归档文件 archive/${name} 必须是数组`);
        continue;
      }
      arr.forEach((task, idx) => {
        for (const msg of validateTaskFields(task)) errors.push(`archive/${name}[${idx}]: ${msg}`);
        if (task && typeof task.id === 'string') {
          if (seen.has(task.id) || archivedIds.has(task.id)) errors.push(`任务 id 重复出现在归档：${task.id}`);
          archivedIds.add(task.id);
        }
      });
    }
  }
  return { ok: errors.length === 0, errors, index, activeTasks };
}

// 归档已完成任务：默认按 doneAt 超过 afterDays；all=true 归档全部 done
function archiveTasks(root, cfg, { days = null, all = false } = {}) {
  const flowDir = resolveFromRoot(root, cfg.paths.flowDir);
  return withLock(flowDir, () => {
    const index = loadIndex(root, cfg);
    const threshold = days === null ? cfg.archive.afterDays : days;
    const eligible = [];
    for (const entry of index.tasks || []) {
      if (!entry || entry.status !== 'done') continue;
      const file = activeFilePath(root, cfg, entry.id);
      let task;
      try { task = readJson(file); } catch { continue; }
      if (!all) {
        if (!task.doneAt) continue;
        if (!(daysBetween(task.doneAt) > threshold)) continue;
      }
      eligible.push({ entry, task });
    }
    if (eligible.length === 0) {
      return { archived: [], index };
    }
    // 按归档月份分组，先解析全部目标文件，避免中途失败丢数据
    const groups = new Map();
    for (const item of eligible) {
      const base = item.task.doneAt || item.task.created || todayStr();
      let month = String(base).slice(0, 7);
      if (!/^\d{4}-\d{2}$/.test(month)) month = todayStr().slice(0, 7);
      if (!groups.has(month)) groups.set(month, []);
      groups.get(month).push(item.task);
    }
    const writes = [];
    for (const [month, tasks] of groups.entries()) {
      const file = path.join(archiveDir(root, cfg), `${month}.json`);
      let arr = [];
      if (fs.existsSync(file)) {
        try {
          arr = readJson(file);
        } catch (e) {
          throw fail(`归档文件 archive/${month}.json 解析失败：${e.message}`);
        }
        if (!Array.isArray(arr)) throw fail(`归档文件 archive/${month}.json 必须是数组`);
      }
      for (const task of tasks) {
        const pos = arr.findIndex((t) => t && t.id === task.id);
        if (pos >= 0) arr[pos] = task;
        else arr.push(task);
      }
      writes.push({ file, arr });
    }
    // 先写归档，再删活跃与索引
    for (const w of writes) writeJsonAtomic(w.file, w.arr);
    const archivedIds = new Set(eligible.map((x) => x.task.id));
    index.tasks = index.tasks.filter((entry) => !archivedIds.has(entry.id));
    if (index.current && archivedIds.has(index.current)) index.current = null;
    for (const item of eligible) {
      const file = activeFilePath(root, cfg, item.task.id);
      if (fs.existsSync(file)) fs.unlinkSync(file);
    }
    saveIndex(root, cfg, index);
    renderAndWrite(root, cfg, index);
    try {
      const sessions = require('./sessions.js');
      const sfile = sessions.sessionsPath(root, cfg);
      if (fs.existsSync(sfile)) {
        const sres = sessions.readSessionsSafe(root, cfg);
        if (!sres.error) {
          let changed = false;
          const now = nowIso();
          for (const rec of sres.data.sessions || []) {
            if (!rec || rec.id === sessions.DEFAULT_SESSION) continue;
            if (typeof rec.currentTaskId === 'string' && archivedIds.has(rec.currentTaskId)) {
              rec.currentTaskId = null;
              rec.updatedAt = now;
              changed = true;
            }
          }
          if (changed) sessions.saveSessions(root, cfg, sres.data);
        }
      }
    } catch {
      // 会话文件同步失败不阻断归档
    }
    return { archived: Array.from(archivedIds), index };
  });
}

// 收集全部已知任务 id（索引、活跃、归档）
function collectAllIds(root, cfg) {
  const ids = new Set();
  const idxFile = indexPath(root, cfg);
  if (fs.existsSync(idxFile)) {
    try {
      const idx = readJson(idxFile);
      for (const t of idx.tasks || []) if (t && t.id) ids.add(t.id);
    } catch { /* 忽略 */ }
  }
  const aDir = activeDir(root, cfg);
  if (fs.existsSync(aDir)) {
    for (const name of fs.readdirSync(aDir)) {
      if (name.endsWith('.json')) ids.add(name.slice(0, -5));
    }
  }
  const arDir = archiveDir(root, cfg);
  if (fs.existsSync(arDir)) {
    for (const name of fs.readdirSync(arDir)) {
      if (!name.endsWith('.json')) continue;
      try {
        const arr = readJson(path.join(arDir, name));
        if (Array.isArray(arr)) for (const t of arr) if (t && t.id) ids.add(t.id);
      } catch { /* 忽略 */ }
    }
  }
  return ids;
}

function nextTaskId(root, cfg) {
  const ids = collectAllIds(root, cfg);
  let max = 0;
  for (const id of ids) {
    const m = /^T(\d+)$/.exec(id);
    if (m) max = Math.max(max, Number.parseInt(m[1], 10));
  }
  let n = max + 1;
  while (ids.has(`T${n}`)) n++;
  return `T${n}`;
}

function initLedgerDir(root, cfg) {
  ensureDir(activeDir(root, cfg));
  ensureDir(archiveDir(root, cfg));
  ensureDir(path.join(tasksDir(root, cfg), 'legacy'));
}

module.exports = {
  VALID_STATUS, tasksDir, indexPath, activeDir, archiveDir, activeFilePath, currentTaskPath,
  loadIndex, saveIndex, makeIndexEntry, writeActiveTask, renderAndWrite,
  validateTaskFields, loadActiveTasks, validateLedger, archiveTasks,
  collectAllIds, nextTaskId, initLedgerDir,
};
