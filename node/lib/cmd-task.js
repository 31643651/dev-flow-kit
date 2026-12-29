'use strict';
// 任务账本、步骤、ADR 命令
const fs = require('node:fs');
const path = require('node:path');
const {
  fail, todayStr, nowIso, ensureDir, readTextIfExists, readJson, withLock, resolveFromRoot, normPath,
} = require('./util.js');
const { loadConfig } = require('./config.js');
const ledger = require('./ledger.js');
const sessions = require('./sessions.js');
const { parseArgs, lastValue } = require('./args.js');

const TEMPLATES_DIR = path.resolve(__dirname, '..', '..', 'templates');

function flowDirAbs(root, cfg) {
  return resolveFromRoot(root, cfg.paths.flowDir);
}

function normalizeJsonSteps(steps) {
  if (!Array.isArray(steps)) return steps;
  return steps.map((step) => {
    if (!step || typeof step !== 'object' || Array.isArray(step)) return step;
    const copy = { ...step };
    if (copy.status === undefined && copy.title !== undefined) copy.status = 'todo';
    if (copy.touches === undefined) copy.touches = [];
    return copy;
  });
}

function releaseTaskOwnership(root, cfg, index, activeTasks, oldId, sessionId) {
  if (!oldId) return;
  const entry = (index.tasks || []).find((t) => t && t.id === oldId);
  if (entry) entry.session = null;
  const item = (activeTasks || []).find((x) => x && x.task && x.task.id === oldId);
  if (!item || !item.task) return;
  if (sessionId !== 'default' && sessions.effectiveOwner(item.task) !== sessionId) return;
  item.task.session = null;
  ledger.writeActiveTask(root, cfg, item.task);
}

function cmdTaskAdd(root, cfg, args, sessionId = 'default') {
  const { opts, pos } = parseArgs(args, {
    booleans: ['requires-adr', 'infra'],
    values: ['id', 'title', 'acceptance', 'spec', 'contracts', 'adr-waived', 'steps', 'step', 'created', 'json'],
  });
  if (pos.length) throw fail(`task add 不接受位置参数：${pos.join(' ')}`, 2);
  let base = {};
  if (opts.json) {
    const raw = lastValue(opts.json);
    try {
      if (raw.trim().startsWith('{')) base = JSON.parse(raw);
      else base = JSON.parse(fs.readFileSync(resolveFromRoot(root, raw), 'utf8'));
    } catch (e) {
      throw fail(`--json 解析失败：${e.message}`, 2);
    }
    if (!base || typeof base !== 'object' || Array.isArray(base)) throw fail('--json 必须是任务对象', 2);
  }
  const task = { ...base };
  if (opts.id) task.id = lastValue(opts.id);
  if (opts.title) task.title = lastValue(opts.title);
  if (opts.acceptance) task.acceptance = lastValue(opts.acceptance);
  if (opts.spec) task.spec = lastValue(opts.spec);
  if (opts.created) task.created = lastValue(opts.created);
  else if (task.created === undefined) task.created = todayStr();
  if (opts['requires-adr']) task.requiresAdr = true;
  if (opts.infra) task.infra = true;
  if (opts['adr-waived']) task.adrWaived = lastValue(opts['adr-waived']);
  if (opts.contracts) {
    const list = [];
    for (const v of opts.contracts) {
      for (const part of String(v).split(',')) {
        const s = part.trim();
        if (s) list.push(s);
      }
    }
    task.contracts = list;
  }
  if (opts.steps || opts.step) {
    const titles = [];
    for (const v of opts.steps || []) {
      for (const part of String(v).split(';')) {
        const s = part.trim();
        if (s) titles.push(s);
      }
    }
    for (const v of opts.step || []) {
      const s = String(v).trim();
      if (s) titles.push(s);
    }
    task.steps = titles.map((t) => ({ title: t, status: 'todo', touches: [] }));
  } else if (task.steps === undefined) {
    task.steps = [{ title: `执行：${typeof task.title === 'string' ? task.title : '任务'}`, status: 'todo', touches: [] }];
  } else {
    task.steps = normalizeJsonSteps(task.steps);
  }
  task.status = 'todo';
  delete task.doneAt;

  let createdTask = null;
  withLock(flowDirAbs(root, cfg), () => {
    ensureDir(ledger.activeDir(root, cfg));
    ensureDir(ledger.archiveDir(root, cfg));
    const sRes = sessions.readSessionsSafe(root, cfg);
    if (sRes.error) throw fail(sRes.error, 1);
    const sdata = sRes.data;
    if (sRes.exists && sRes.defaultAdded) sessions.saveSessions(root, cfg, sdata);
    const ensured = sessions.ensureSessionForCommand(sdata, sessionId);
    const rec = ensured.record;
    const index = ledger.loadIndex(root, cfg);
    if (!index || !Array.isArray(index.tasks)) throw fail('账本索引无效：tasks 必须为数组', 1);
    task.session = sessionId;
    delete task.completedBy;
    if (task.id === undefined || task.id === null || task.id === '') task.id = ledger.nextTaskId(root, cfg);
    const ids = ledger.collectAllIds(root, cfg);
    if (ids.has(task.id)) throw fail(`任务 id 已存在：${task.id}`, 1);
    const errors = ledger.validateTaskFields(task);
    if (errors.length) throw fail(`任务字段无效：\n${errors.join('\n')}`, 2);
    const activeTasks = ledger.loadActiveTasks(root, cfg, index);
    const candidate = { ...task, status: 'todo' };
    sessions.assertNoPartitionConflict(activeTasks, sessionId, candidate);
    const oldId = sessionId === 'default' ? index.current : rec.currentTaskId;
    if (oldId && oldId !== task.id) {
      releaseTaskOwnership(root, cfg, index, activeTasks, oldId, sessionId);
    }
    ledger.writeActiveTask(root, cfg, task);
    index.tasks.push(ledger.makeIndexEntry(task));
    if (sessionId === 'default') {
      index.current = task.id;
    } else {
      rec.currentTaskId = task.id;
      rec.updatedAt = nowIso();
      sessions.saveSessions(root, cfg, sdata);
    }
    ledger.saveIndex(root, cfg, index);
    sessions.renderSessionTaskCard(root, cfg, index, sdata, sessionId);
    createdTask = task;
  });
  console.log(`已登记任务 ${createdTask.id} 并设为当前任务`);
  if (createdTask.created >= cfg.ledger.intentRequiredSince && createdTask.infra !== true
    && (!createdTask.spec || !Array.isArray(createdTask.contracts) || createdTask.contracts.length === 0)) {
    console.log('提示：新任务缺少 spec 或 contracts，finish/verify 将失败，请补齐任务卡字段');
  }
  return 0;
}

function cmdTask(root, args, sessionId = 'default') {
  const sub = args[0];
  if (!sub) throw fail('用法：flow task add|list|render|done|archive ...', 2);
  const rest = args.slice(1);
  const cfg = loadConfig(root);
  if (sub === 'add') return cmdTaskAdd(root, cfg, rest, sessionId);
  if (sub === 'list') {
    if (rest.length) throw fail('task list 不接受参数', 2);
    const sres = sessions.resolveExistingSession(root, cfg, sessionId);
    const index = ledger.loadIndex(root, cfg);
    const tasks = ledger.loadActiveTasks(root, cfg, index);
    if (!tasks.length) {
      console.log('没有活跃任务');
      return 0;
    }
    const cur = sessions.currentTaskIdForSession(sessionId, index, sres.data);
    for (const { entry, task } of tasks) {
      const mark = cur === entry.id ? '*' : ' ';
      console.log(`${mark} ${entry.id} [${entry.status}] ${entry.title}`);
      if (!task) console.log('    （任务文件缺失或解析失败）');
    }
    return 0;
  }
  if (sub === 'render') {
    if (rest.length) throw fail('task render 不接受参数', 2);
    withLock(flowDirAbs(root, cfg), () => {
      const sres = sessions.resolveExistingSession(root, cfg, sessionId);
      const index = ledger.loadIndex(root, cfg);
      sessions.renderSessionTaskCard(root, cfg, index, sres.data, sessionId);
    });
    console.log(`已刷新 ${sessions.sessionCardRel(cfg, sessionId)}`);
    return 0;
  }
  if (sub === 'done') {
    if (rest.length !== 1) throw fail('用法：flow task done <任务id>', 2);
    const id = rest[0];
    let cleared = false;
    withLock(flowDirAbs(root, cfg), () => {
      const sres = sessions.resolveExistingSession(root, cfg, sessionId);
      const index = ledger.loadIndex(root, cfg);
      const entry = (index.tasks || []).find((t) => t && t.id === id);
      if (!entry) throw fail(`未找到活跃任务：${id}`, 1);
      let task;
      try {
        task = readJson(ledger.activeFilePath(root, cfg, id));
      } catch (e) {
        throw fail(`读取任务文件失败：${e.message}`, 1);
      }
      if (sessions.effectiveOwner(task) !== sessionId) {
        throw fail(`任务 ${id} 未由会话 ${sessionId} 认领`, 2);
      }
      task.status = 'done';
      task.doneAt = todayStr();
      task.session = null;
      task.completedBy = sessionId;
      entry.status = 'done';
      entry.title = task.title;
      entry.created = task.created;
      entry.session = null;
      if (sessionId === 'default') {
        if (index.current === id) {
          index.current = null;
          cleared = true;
        }
      } else {
        const rec = sres.record;
        if (rec.currentTaskId === id) {
          rec.currentTaskId = null;
          rec.updatedAt = nowIso();
          sessions.saveSessions(root, cfg, sres.data);
          cleared = true;
        }
      }
      ledger.writeActiveTask(root, cfg, task);
      ledger.saveIndex(root, cfg, index);
      sessions.renderSessionTaskCard(root, cfg, index, sres.data, sessionId);
    });
    console.log(`任务 ${id} 已完成${cleared ? '，已清空当前任务' : ''}`);
    return 0;
  }
  if (sub === 'archive') {
    const { opts, pos } = parseArgs(rest, { booleans: ['all'], values: ['days'] });
    if (pos.length) throw fail('task archive 不接受位置参数', 2);
    let days = null;
    if (opts.days) {
      const raw = String(lastValue(opts.days));
      if (!/^\d+$/.test(raw)) throw fail('--days 必须是非负整数', 2);
      days = Number.parseInt(raw, 10);
    }
    const res = ledger.archiveTasks(root, cfg, { days, all: opts.all === true });
    if (res.archived.length === 0) console.log('没有需要归档的任务');
    else console.log(`已归档 ${res.archived.length} 个任务：${res.archived.join(', ')}`);
    return 0;
  }
  throw fail(`未知 task 子命令：${sub}`, 2);
}

function cmdStep(root, args, sessionId = 'default') {
  const { pos } = parseArgs(args, {});
  if (pos.length !== 3) throw fail('用法：flow step <任务id> <步骤序号> <done|todo>', 2);
  const [id, indexStr, state] = pos;
  if (state !== 'done' && state !== 'todo') throw fail('步骤状态只能是 done 或 todo', 2);
  if (!/^\d+$/.test(indexStr)) throw fail('步骤序号必须是 1 起始的正整数', 2);
  const stepNo = Number.parseInt(indexStr, 10);
  const cfg = loadConfig(root);
  let stepTitle = '';
  withLock(flowDirAbs(root, cfg), () => {
    const sres = sessions.resolveExistingSession(root, cfg, sessionId);
    const index = ledger.loadIndex(root, cfg);
    const entry = (index.tasks || []).find((t) => t && t.id === id);
    if (!entry) throw fail(`未找到活跃任务：${id}`, 1);
    let task;
    try {
      task = readJson(ledger.activeFilePath(root, cfg, id));
    } catch (e) {
      throw fail(`读取任务文件失败：${e.message}`, 1);
    }
    if (sessions.effectiveOwner(task) !== sessionId) {
      throw fail(`任务 ${id} 未由会话 ${sessionId} 认领`, 2);
    }
    const activeTasks = ledger.loadActiveTasks(root, cfg, index);
    sessions.assertNoPartitionConflict(activeTasks, sessionId, null);
    if (!Array.isArray(task.steps) || stepNo < 1 || stepNo > task.steps.length) {
      throw fail(`步骤序号越界：${stepNo}（任务 ${id} 共 ${(task.steps || []).length} 步）`, 1);
    }
    const step = task.steps[stepNo - 1];
    step.status = state;
    stepTitle = step.title;
    if (state === 'done' && task.status === 'todo') task.status = 'in_progress';
    entry.status = task.status;
    ledger.writeActiveTask(root, cfg, task);
    ledger.saveIndex(root, cfg, index);
    sessions.renderSessionTaskCard(root, cfg, index, sres.data, sessionId);
  });
  console.log(`步骤 ${stepNo}. ${stepTitle} 已标记为 ${state}`);
  return 0;
}

function slugifyTitle(title) {
  let s = String(title).trim()
    .replace(/[\\/:*?"<>|\x00-\x1f]/g, '-')
    .replace(/\s+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '');
  return s || 'adr';
}

function cmdNewAdr(root, args) {
  const { pos } = parseArgs(args, {});
  const title = pos.join(' ').trim();
  if (!title) throw fail('用法：flow new-adr <标题>', 2);
  const cfg = loadConfig(root);
  const adrDir = resolveFromRoot(root, cfg.paths.adrDir);
  let relPath = '';
  withLock(flowDirAbs(root, cfg), () => {
    ensureDir(adrDir);
    let max = 0;
    for (const name of fs.readdirSync(adrDir)) {
      const m = /^(\d{4})-.*\.md$/.exec(name);
      if (m) max = Math.max(max, Number.parseInt(m[1], 10));
    }
    let next = max + 1;
    const slug = slugifyTitle(title);
    let file;
    let numStr;
    for (;;) {
      numStr = String(next).padStart(4, '0');
      file = path.join(adrDir, `${numStr}-${slug}.md`);
      if (!fs.existsSync(file)) break;
      next++;
    }
    const projectTpl = readTextIfExists(path.join(adrDir, '_template.md'));
    const kitTpl = readTextIfExists(path.join(TEMPLATES_DIR, 'adr-template.md'));
    const fallback = '# ADR-{{num}}: {{title}}\n\n## 状态\n\n提议\n\n## 背景\n\n（待补充）\n\n## 决策\n\n（待补充）\n\n## 后果\n\n（待补充）\n';
    const tpl = projectTpl !== null ? projectTpl : (kitTpl !== null ? kitTpl : fallback);
    let content = tpl.replace(/\{\{num\}\}/g, numStr).replace(/\{\{title\}\}/g, title);
    if (!content.endsWith('\n')) content += '\n';
    fs.writeFileSync(file, content, { encoding: 'utf8', flag: 'wx' });
    relPath = normPath(path.relative(root, file));
  });
  console.log(`已创建 ADR：${relPath}`);
  return 0;
}

module.exports = { cmdTask, cmdStep, cmdNewAdr, slugifyTitle };
