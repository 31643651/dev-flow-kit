'use strict';
// migrate 命令：旧版单文件 tasks.json 一次性迁移为分片账本
const fs = require('node:fs');
const path = require('node:path');
const {
  fail, nowIso, todayStr, isDateStr, ensureDir, readTextIfExists, readJson,
  writeJsonAtomic, withLock, resolveFromRoot, normPath,
} = require('./util.js');
const { tryLoadConfig } = require('./config.js');
const ledger = require('./ledger.js');
const sessions = require('./sessions.js');
const { parseArgs, lastValue } = require('./args.js');

const STATUS_ALIASES = {
  todo: 'todo', pending: 'todo', open: 'todo',
  in_progress: 'in_progress', doing: 'in_progress', active: 'in_progress',
  blocked: 'blocked',
  done: 'done', completed: 'done', complete: 'done',
};

function normalizeLegacyStatus(raw) {
  if (raw && typeof raw.status === 'string') {
    const key = raw.status.trim().toLowerCase();
    if (STATUS_ALIASES[key]) return STATUS_ALIASES[key];
  }
  if (raw && raw.done === true) return 'done';
  return 'todo';
}

function normalizeLegacySteps(rawSteps) {
  if (!Array.isArray(rawSteps)) return [];
  const out = [];
  for (const step of rawSteps) {
    if (typeof step === 'string') {
      const title = step.trim();
      if (title) out.push({ title, status: 'todo', touches: [] });
      continue;
    }
    if (!step || typeof step !== 'object' || Array.isArray(step)) continue;
    const rawTitle = step.title !== undefined ? step.title : (step.text !== undefined ? step.text : step.name);
    const title = typeof rawTitle === 'string' && rawTitle.trim() ? rawTitle.trim() : '步骤';
    const done = step.status === 'done' || step.done === true;
    const touches = Array.isArray(step.touches)
      ? step.touches.filter((x) => typeof x === 'string' && x.trim()).map((x) => x.trim())
      : [];
    out.push({ title, status: done ? 'done' : 'todo', touches });
  }
  return out;
}

function metaDate(value) {
  if (isDateStr(value)) return value;
  if (typeof value === 'string' && isDateStr(value.slice(0, 10))) return value.slice(0, 10);
  return null;
}

function cmdMigrate(root, args) {
  const { opts, pos } = parseArgs(args, { values: ['from'] });
  if (pos.length) throw fail('migrate 不接受位置参数', 2);
  const loaded = tryLoadConfig(root);
  if (loaded.exists && loaded.error) throw fail(`flow.config.json 无效：${loaded.error}`, 2);
  const cfg = loaded.config;
  if (!loaded.exists) {
    console.log('提示：未找到 flow.config.json，使用默认 node 配置执行迁移（可随后运行 flow init）');
  }
  if (fs.existsSync(ledger.indexPath(root, cfg))) {
    throw fail(`分片账本已存在（${normPath(path.relative(root, ledger.indexPath(root, cfg)))}），拒绝覆盖`, 1);
  }
  const fromRel = opts.from ? lastValue(opts.from) : 'tasks.json';
  const sourcePath = resolveFromRoot(root, fromRel);
  if (!fs.existsSync(sourcePath)) throw fail(`旧账本文件不存在：${fromRel}`, 1);
  let rawData;
  try {
    rawData = readJson(sourcePath);
  } catch (e) {
    throw fail(`旧账本解析失败：${e.message}`, 1);
  }
  if (!rawData || typeof rawData !== 'object' || Array.isArray(rawData) || !Array.isArray(rawData.tasks)) {
    throw fail('旧账本格式无效：需要包含 tasks 数组的 JSON 对象', 1);
  }

  const flowDir = resolveFromRoot(root, cfg.paths.flowDir);
  let summary = null;
  withLock(flowDir, () => {
    if (fs.existsSync(ledger.indexPath(root, cfg))) {
      throw fail('分片账本已存在，拒绝覆盖', 1);
    }
    ledger.initLedgerDir(root, cfg);
    const legacyDir = path.join(ledger.tasksDir(root, cfg), 'legacy');
    ensureDir(legacyDir);
    let backupFile = path.join(legacyDir, 'tasks.backup.json');
    if (fs.existsSync(backupFile)) {
      const stamp = nowIso().replace(/\.\d+Z$/, '').replace(/[-:]/g, '').replace('T', '-');
      let base = `tasks.backup.${stamp}`;
      backupFile = path.join(legacyDir, `${base}.json`);
      let n = 1;
      while (fs.existsSync(backupFile)) {
        backupFile = path.join(legacyDir, `${base}-${n}.json`);
        n++;
      }
    }
    fs.copyFileSync(sourcePath, backupFile);

    const used = new Set();
    const warnings = [];
    const activeTasks = [];
    const indexEntries = [];
    const archiveGroups = new Map();

    rawData.tasks.forEach((raw, idx) => {
      const item = (raw && typeof raw === 'object' && !Array.isArray(raw)) ? raw : {};
      // id
      let id = typeof item.id === 'string' ? item.id.trim() : '';
      if (!/^[A-Za-z0-9._-]+$/.test(id) || id === '.' || id === '..') {
        warnings.push(`第 ${idx + 1} 个任务缺少合法 id，已自动生成`);
        id = '';
      }
      if (!id) {
        let n = idx + 1;
        while (used.has(`T${n}`)) n++;
        id = `T${n}`;
      } else if (used.has(id)) {
        warnings.push(`任务 id 重复：${id}，已改名`);
        let n = 2;
        let cand = `${id}-${n}`;
        while (used.has(cand)) { n++; cand = `${id}-${n}`; }
        id = cand;
      }
      used.add(id);

      const title = typeof item.title === 'string' && item.title.trim() ? item.title : '未命名任务';
      if (!(typeof item.title === 'string' && item.title.trim())) warnings.push(`${id}: title 为空，已填占位`);
      let acceptance;
      if (Array.isArray(item.acceptance)) acceptance = item.acceptance.map((x) => String(x)).join('；').trim();
      else if (item.acceptance !== undefined && item.acceptance !== null) acceptance = String(item.acceptance).trim();
      if (!acceptance) {
        acceptance = '待补充验收标准';
        warnings.push(`${id}: acceptance 为空，已填占位`);
      }
      let created = metaDate(item.created);
      if (!created) {
        created = todayStr();
        warnings.push(`${id}: created 缺失或非法，已使用 ${created}`);
      }
      const status = normalizeLegacyStatus(item);
      const steps = normalizeLegacySteps(item.steps);
      const task = { id, title, status, acceptance, created, steps };
      if (typeof item.spec === 'string') task.spec = item.spec;
      if (Array.isArray(item.contracts)) task.contracts = item.contracts.filter((x) => typeof x === 'string');
      if (typeof item.requiresAdr === 'boolean') task.requiresAdr = item.requiresAdr;
      if (typeof item.adrWaived === 'string' && item.adrWaived.trim()) task.adrWaived = item.adrWaived;
      if (typeof item.infra === 'boolean') task.infra = item.infra;
      if (status === 'done') {
        const doneAt = metaDate(item.doneAt !== undefined ? item.doneAt : item.completedAt);
        if (doneAt) task.doneAt = doneAt;
      }
      const skip = new Set([
        'id', 'title', 'status', 'acceptance', 'created', 'steps', 'spec', 'contracts',
        'requiresAdr', 'adrWaived', 'infra', 'doneAt', 'completedAt', 'done',
      ]);
      for (const key of Object.keys(item)) {
        if (skip.has(key)) continue;
        const v = item[key];
        if (v !== undefined) task[key] = v;
      }

      if (status === 'done') {
        const monthBase = task.doneAt || task.created || todayStr();
        let month = String(monthBase).slice(0, 7);
        if (!/^\d{4}-\d{2}$/.test(month)) month = todayStr().slice(0, 7);
        if (!archiveGroups.has(month)) archiveGroups.set(month, []);
        archiveGroups.get(month).push(task);
      } else {
        activeTasks.push(task);
        indexEntries.push(ledger.makeIndexEntry(task));
      }
    });

    let current = null;
    if (rawData.current !== undefined && rawData.current !== null) {
      const curId = typeof rawData.current === 'string' ? rawData.current : String(rawData.current);
      if (indexEntries.some((e) => e.id === curId)) current = curId;
      else warnings.push(`原 current=${curId} 对应任务不在活跃列表（可能已完成或缺失），已清空`);
    }

    // 先准备归档文件内容（合并已存在的归档数组），再统一写入
    const archiveWrites = [];
    const archivedIds = new Set();
    for (const [month, tasks] of archiveGroups.entries()) {
      const file = path.join(ledger.archiveDir(root, cfg), `${month}.json`);
      let arr = [];
      if (fs.existsSync(file)) {
        try { arr = readJson(file); } catch (e) { throw fail(`归档文件解析失败：${e.message}`, 1); }
        if (!Array.isArray(arr)) throw fail(`归档文件必须是数组：archive/${month}.json`, 1);
      }
      for (const task of tasks) {
        archivedIds.add(task.id);
        const pos = arr.findIndex((t) => t && t.id === task.id);
        if (pos >= 0) arr[pos] = task;
        else arr.push(task);
      }
      archiveWrites.push({ file, arr });
    }
    for (const w of archiveWrites) writeJsonAtomic(w.file, w.arr);
    for (const task of activeTasks) ledger.writeActiveTask(root, cfg, task);
    const index = {
      version: 1,
      current,
      updatedAt: nowIso(),
      tasks: indexEntries,
    };
    writeJsonAtomic(ledger.indexPath(root, cfg), index);
    sessions.initSessionsLocked(root, cfg);
    ledger.renderAndWrite(root, cfg, index);
    summary = {
      activeCount: activeTasks.length,
      archivedCount: archivedIds.size,
      backupRel: normPath(path.relative(root, backupFile)),
      current,
      warnings,
    };
  });

  console.log(`迁移完成：活跃任务 ${summary.activeCount} 个，归档任务 ${summary.archivedCount} 个`);
  console.log(`备份文件：${summary.backupRel}`);
  console.log(`当前任务：${summary.current || '无'}`);
  for (const w of summary.warnings) console.log(`警告：${w}`);
  return 0;
}

module.exports = { cmdMigrate };
