'use strict';
// 门禁检查实现：finish/verify 共用 11 项，pre-commit 取快速子集
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const {
  readTextIfExists, normPath, pathOverlap, globToRegExp, resolveFromRoot,
} = require('./util.js');
const {
  validateLedger, currentTaskPath, VALID_STATUS,
} = require('./ledger.js');
const {
  renderCurrentTask, collectTouches, parseTodoItems, normalizeTopicToken,
} = require('./render.js');
const git = require('./git.js');
const behavior = require('./behavior.js');
const proc = require('./process.js');
const sessions = require('./sessions.js');

function mk(name, status, message, lines = []) {
  return { name, status, message, lines };
}

let cachedPython = null;
function resolvePython() {
  if (process.env.FLOW_PYTHON) return process.env.FLOW_PYTHON;
  if (cachedPython) return cachedPython;
  const candidates = process.platform === 'win32' ? ['py', 'python', 'python3'] : ['python3', 'python'];
  for (const cand of candidates) {
    const res = spawnSync(cand, ['--version'], { encoding: 'utf8', windowsHide: true });
    if (!res.error && res.status === 0) {
      cachedPython = cand;
      return cand;
    }
  }
  cachedPython = candidates[0];
  return cachedPython;
}

function substituteCommand(root, args) {
  return (args || []).map((a) => String(a)
    .replace(/\{root\}/g, root)
    .replace(/\{node\}/g, process.execPath)
    .replace(/\{python\}/g, resolvePython()));
}

function runCommand(root, cmd) {
  const res = spawnSync(cmd[0], cmd.slice(1), {
    cwd: root,
    encoding: 'utf8',
    windowsHide: true,
    maxBuffer: 50 * 1024 * 1024,
  });
  let code;
  if (res.error) code = res.error.code === 'ETIMEDOUT' ? 124 : 127;
  else if (res.status === null) code = 1;
  else code = res.status;
  const output = `${res.stdout || ''}${res.stderr || ''}${res.error ? `\n${res.error.message}` : ''}`;
  return { code, output: output.trim() };
}

function outputLines(output, maxLines = 30) {
  if (!output) return [];
  const lines = output.split(/\r?\n/);
  if (lines.length <= maxLines) return lines;
  const kept = lines.slice(-maxLines);
  return [`...(省略前 ${lines.length - maxLines} 行)`, ...kept];
}

function findCurrentTaskForSession(ledger, sessionId = 'default', data = null) {
  if (!ledger || !ledger.index) return null;
  const tid = sessions.currentTaskIdForSession(sessionId, ledger.index, data);
  if (!tid) return null;
  const hit = (ledger.activeTasks || []).find((x) => x.task && x.task.id === tid);
  return hit ? hit.task : null;
}

function resolveTargetTask(ledger, sessionId = 'default', data = null) {
  if (!ledger || !ledger.index) return null;
  const cur = findCurrentTaskForSession(ledger, sessionId, data);
  if (cur) return cur;
  const done = (ledger.activeTasks || []).filter((x) => {
    const t = x && x.task;
    if (!t || t.status !== 'done') return false;
    if (sessionId === 'default') {
      return t.completedBy === undefined || t.completedBy === 'default';
    }
    return t.completedBy === sessionId;
  });
  if (!done.length) return null;
  let best = null;
  let bestDoneAt = '';
  for (const item of done) {
    const t = item.task;
    const td = t.doneAt || '';
    if (!best || td >= bestDoneAt) {
      best = t;
      bestDoneAt = td;
    }
  }
  return best;
}

function expectedRender(ledger, sessionId = 'default', data = null) {
  return renderCurrentTask(findCurrentTaskForSession(ledger, sessionId, data), sessionId);
}

function checkLedger(root, cfg) {
  const ledger = validateLedger(root, cfg);
  if (ledger.ok) {
    return { check: mk('账本结构', 'pass', `有效（活跃任务 ${ledger.activeTasks.length} 个）`), ledger };
  }
  return {
    check: mk('账本结构', 'fail', `发现 ${ledger.errors.length} 个问题`, ledger.errors),
    ledger,
  };
}

function checkRender(root, cfg, ledger, sessionId = 'default', data = null) {
  if (!ledger || !ledger.index) {
    return mk('渲染一致性', 'skip', '账本不可用，跳过渲染一致性检查');
  }
  if (sessionId === 'default') {
    const file = currentTaskPath(root, cfg);
    const existing = readTextIfExists(file);
    if (existing === null) {
      return mk('渲染一致性', 'fail', `缺少 ${cfg.paths.currentTaskFile}，请运行 flow task render`);
    }
    const expected = expectedRender(ledger);
    if (existing !== expected) {
      return mk('渲染一致性', 'fail', `${cfg.paths.currentTaskFile} 与账本渲染不一致；禁止手改，请运行 flow task render`);
    }
    return mk('渲染一致性', 'pass', `${cfg.paths.currentTaskFile} 与账本一致`);
  }
  const file = sessions.sessionCardPath(root, cfg, sessionId);
  const rel = normPath(path.relative(root, file));
  const existing = readTextIfExists(file);
  if (existing === null) {
    return mk('渲染一致性', 'fail', `缺少 ${rel}，请运行 flow task render`);
  }
  const expected = renderCurrentTask(findCurrentTaskForSession(ledger, sessionId, data), sessionId);
  if (existing !== expected) {
    return mk('渲染一致性', 'fail', `${rel} 与账本不一致；禁止手改，请运行 flow task render`);
  }
  return mk('渲染一致性', 'pass', `${rel} 与账本一致`);
}

function overlapNormalized(a, b) {
  if (!a || !b) return false;
  if (a === b) return true;
  return a.startsWith(`${b}/`) || b.startsWith(`${a}/`);
}

function makeScopeChecker(cfg, touchesUnion, extraLedgerPaths = []) {
  const touches = (touchesUnion || []).map(normPath).filter(Boolean);
  const allowed = (cfg.scope.allowPaths || []).map(normPath).filter(Boolean);
  const extras = new Set((extraLedgerPaths || []).map(normPath).filter(Boolean));
  const ledgerPaths = [
    cfg.paths.tasksDir,
    cfg.paths.currentTaskFile,
    cfg.paths.flowDir,
  ].filter(Boolean).map(normPath).filter(Boolean);
  return (file) => {
    const f = normPath(file);
    return touches.some((p) => overlapNormalized(p, f))
      || allowed.some((p) => overlapNormalized(p, f))
      || extras.has(f)
      || ledgerPaths.some((p) => overlapNormalized(p, f));
  };
}

function checkScopeAndTouches(cfg, changedFiles, headFiles, isGit, targetTask, extraLedgerPaths = []) {
  if (!isGit) {
    return mk('作用域与 touches', 'warn', '非 git 仓库，跳过作用域与 touches 检查');
  }
  const lines = [];
  const changedNorm = (changedFiles || []).map(normPath).filter(Boolean);
  const headNorm = (headFiles || []).map(normPath).filter(Boolean);
  if (targetTask) {
    for (const step of targetTask.steps || []) {
      if (step.status !== 'done') continue;
      const rawTouches = step.touches || [];
      const touches = rawTouches.map(normPath).filter(Boolean);
      if (touches.length === 0) continue;
      const inDiff = touches.some((t) => changedNorm.some((f) => overlapNormalized(t, f)));
      const inHead = touches.some((t) => headNorm.some((f) => overlapNormalized(t, f)));
      if (!inDiff && !inHead) {
        lines.push(`步骤「${step.title}」已标记 done，但 touches [${rawTouches.join(', ')}] 既不在改动中也不在 HEAD 已提交文件中`);
      }
    }
  }
  const touchesUnion = targetTask ? collectTouches(targetTask) : [];
  const allowed = makeScopeChecker(cfg, touchesUnion, extraLedgerPaths);
  const violations = (changedFiles || []).filter((f) => !allowed(f));
  if (violations.length) {
    lines.push(`越界改动文件：${violations.join(', ')}`);
    lines.push('请把这些路径写入任务步骤 touches，或加入 scope.allowPaths');
  }
  if (lines.length) {
    return mk('作用域与 touches', 'fail', `发现 ${lines.length} 项问题`, lines);
  }
  return mk('作用域与 touches', 'pass', `通过（改动 ${changedFiles.length} 个文件）`);
}

function checkDocsMap(root, cfg, changedFiles, isGit) {
  const errors = [];
  const warns = [];
  for (let i = 0; i < (cfg.docsMap || []).length; i++) {
    const rule = cfg.docsMap[i];
    for (const doc of rule.requiredDocs || []) {
      const full = resolveFromRoot(root, doc);
      if (!fs.existsSync(full) || !fs.statSync(full).isFile()) {
        errors.push(`docsMap[${i}].requiredDocs 缺失：${doc}`);
      }
    }
  }
  if (!isGit) {
    warns.push('非 git 仓库，跳过 docsMap 改动触发检查（仅校验 requiredDocs 存在性）');
  } else {
    const changedNorm = (changedFiles || []).map(normPath);
    const changedSet = new Set(changedNorm);
    for (let i = 0; i < (cfg.docsMap || []).length; i++) {
      const rule = cfg.docsMap[i];
      let re;
      try { re = globToRegExp(rule.match); } catch { errors.push(`docsMap[${i}].match 无效：${rule.match}`); continue; }
      const matched = (changedFiles || []).filter((f, idx) => re.test(changedNorm[idx]));
      if (!matched.length) continue;
      const req = rule.requireChanged || [];
      if (req.length && !req.some((doc) => changedSet.has(normPath(doc)))) {
        errors.push(`改动命中 ${rule.match}（${matched.slice(0, 3).join(', ')}），但未同步更新文档：${req.join(', ')}`);
      }
    }
  }
  if (errors.length) return mk('文档同步映射', 'fail', `发现 ${errors.length} 项问题`, [...errors, ...warns]);
  if (warns.length) return mk('文档同步映射', 'warn', warns[0]);
  return mk('文档同步映射', 'pass', '通过');
}

function checkNewTaskSpecs(root, cfg, ledger, sessionId = 'default', data = null) {
  const errors = [];
  const since = cfg.ledger.intentRequiredSince;
  for (const item of (ledger && ledger.activeTasks) || []) {
    const task = item.task;
    if (!task) continue;
    if (sessions.effectiveOwner(task) !== sessionId && task.completedBy !== sessionId) continue;
    if (task.infra === true) continue;
    if (!(task.created >= since)) continue;
    const spec = typeof task.spec === 'string' ? task.spec.trim() : '';
    if (!spec) {
      errors.push(`${task.id}: 新任务缺少 spec`);
    } else {
      const full = resolveFromRoot(root, spec);
      if (!fs.existsSync(full) || !fs.statSync(full).isFile()) errors.push(`${task.id}: spec 文件不存在：${spec}`);
    }
    const contracts = Array.isArray(task.contracts) ? task.contracts : [];
    if (contracts.length === 0) {
      errors.push(`${task.id}: 新任务缺少 contracts`);
    } else {
      for (const c of contracts) {
        if (typeof c !== 'string' || !c.trim()) {
          errors.push(`${task.id}: contracts 含空路径`);
          continue;
        }
        const full = resolveFromRoot(root, c);
        if (!fs.existsSync(full) || !fs.statSync(full).isFile()) errors.push(`${task.id}: 契约文件不存在：${c}`);
      }
    }
  }
  if (errors.length) return mk('新任务与意图资料', 'fail', `发现 ${errors.length} 项问题`, errors);
  return mk('新任务与意图资料', 'pass', '通过');
}

function checkIntentGate(root, cfg, changedFiles, targetTask, gitCtx = null) {
  const g = gitCtx || git.createContext(root);
  if (!g.isGitRepo()) {
    return mk('意图硬门', 'warn', '非 git 仓库，跳过意图硬门（行为变化/ADR/SPEC）');
  }
  const info = behavior.computeBehavior(root, cfg, changedFiles, g);
  const specsFull = resolveFromRoot(root, cfg.paths.specsDir);
  const todoPath = path.join(specsFull, '_todo.md');
  const todoText = readTextIfExists(todoPath);
  const errors = [];
  const notes = [];
  const hasAdr = info.newAdrs.length > 0;
  const adrInvalidNote = info.invalidNewAdrs.length
    ? `缺少四节的新 ADR：${info.invalidNewAdrs.join(', ')}` : '';
  if (hasAdr) notes.push(`新增 ADR：${info.newAdrs.join(', ')}`);
  if (adrInvalidNote) notes.push(adrInvalidNote);

  // 1. goldens 变化必须新 ADR，不可豁免
  if (info.goldensChanged && !hasAdr) {
    errors.push(`goldens 发生变化，必须新增 ADR（adrWaived 不可豁免）${adrInvalidNote ? `；${adrInvalidNote}` : ''}`);
  }
  // 2. 行为变化必须新 ADR，除非任务卡 adrWaived
  let bypassed = false;
  const waived = targetTask && typeof targetTask.adrWaived === 'string' && targetTask.adrWaived.trim();
  if (info.behaviorChanged && !hasAdr) {
    if (waived) {
      bypassed = true;
      notes.push(`注意：检测到行为变化但任务卡声明 adrWaived=${targetTask.adrWaived}，已放行`);
    } else {
      errors.push(
        `检测到行为变化（删除行=${info.deletedLines}，删除定义=${info.removedFunctions.join(', ') || '无'}，goldens=${info.goldensChanged}），`
        + `但本轮没有新增四节 ADR${adrInvalidNote ? `；${adrInvalidNote}` : ''}`,
      );
    }
  }
  // 3. requiresAdr
  if (targetTask && targetTask.requiresAdr === true && !hasAdr && !waived) {
    errors.push('任务卡声明 requiresAdr，但本轮没有新增 ADR');
  }
  // 4. 行为变化要求更新 SPEC 摘要
  if (info.behaviorChanged) {
    let topics = [];
    if (targetTask && typeof targetTask.spec === 'string' && targetTask.spec.trim()) {
      const base = path.posix.basename(normPath(targetTask.spec.trim()));
      topics = [base.replace(/\.md$/, '')];
    } else {
      for (const [topic, prefixes] of Object.entries(cfg.intentMap || {})) {
        if (changedFiles.some((f) => (prefixes || []).some((p) => pathOverlap(p, f)))) topics.push(topic);
      }
    }
    const todoSet = new Set(parseTodoItems(todoText || '').map(normalizeTopicToken));
    if (topics.length === 0) {
      errors.push('行为变化但无法判定对应主题：请在任务卡填写 spec 或配置 intentMap');
    } else {
      for (const topic of topics) {
        const specRel = normPath(cfg.paths.specsDir) + `/${topic}.md`;
        const updated = changedFiles.includes(specRel);
        if (updated) continue;
        if (todoSet.has(topic)) {
          notes.push(`主题 ${topic} 在 _todo.md 未勾选，豁免 SPEC 摘要更新（ADR 仍必须）`);
        } else {
          errors.push(`行为变化要求同步更新 SPEC 摘要：${specRel}`);
        }
      }
    }
  }
  // 5. 每次提示 _todo.md 未勾选项与已有 SPEC 未划掉项
  if (todoText !== null) {
    const items = parseTodoItems(todoText).map(normalizeTopicToken);
    notes.push(`_todo.md 未勾选项：${items.length} 个`);
    for (const t of items) {
      if (fs.existsSync(path.join(specsFull, `${t}.md`))) {
        notes.push(`已有 SPEC 但 _todo.md 未划掉：${t}`);
      }
    }
  }
  notes.push(
    `行为检测：删除行=${info.deletedLines}（阈值 ${info.threshold}），删除定义=${info.removedFunctions.join(', ') || '无'}，goldens 变化=${info.goldensChanged}`,
  );
  if (errors.length) return mk('意图硬门', 'fail', `发现 ${errors.length} 项问题`, [...errors, ...notes]);
  return mk('意图硬门', bypassed ? 'warn' : 'pass', bypassed ? '已按 adrWaived 放行' : '通过', notes);
}

function checkExtensions(root, cfg, fastOnly) {
  const list = (cfg.checks || []).filter((c) => !fastOnly || c.fast === true);
  if (!list.length) return mk('扩展检查', 'pass', fastOnly ? '未配置快速扩展检查' : '未配置扩展检查');
  const errors = [];
  const lines = [];
  let passed = 0;
  for (const item of list) {
    const cmd = substituteCommand(root, item.command);
    const res = runCommand(root, cmd);
    if (res.code === 0) {
      passed++;
    } else {
      errors.push(`扩展检查「${item.name}」失败（退出码 ${res.code}）`);
      for (const l of outputLines(res.output)) lines.push(`[${item.name}] ${l}`);
    }
  }
  if (errors.length) return mk('扩展检查', 'fail', `失败 ${errors.length} 项，通过 ${passed} 项`, [...errors, ...lines]);
  return mk('扩展检查', 'pass', `通过 ${passed} 项`);
}

function checkTest(root, cfg, key = 'test') {
  let args = cfg.commands[key] || [];
  if ((!args || args.length === 0) && key === 'fastTest') args = cfg.commands.test || [];
  if (!args || args.length === 0) {
    return mk('测试命令', 'warn', '未配置测试命令，已跳过');
  }
  const cmd = substituteCommand(root, args);
  const res = runCommand(root, cmd);
  if (res.code === 0) return mk('测试命令', 'pass', `通过：${cmd.join(' ')}`);
  return mk('测试命令', 'fail', `失败（退出码 ${res.code}）：${cmd.join(' ')}`, outputLines(res.output));
}

function checkUi(root, cfg) {
  const args = cfg.commands.uiCheck || [];
  if (!args.length) {
    return mk('UI 检查', 'pass', '未配置 commands.uiCheck，请按 docs/flow/UI_CHECKLIST.md 人工核对');
  }
  const cmd = substituteCommand(root, args);
  const res = runCommand(root, cmd);
  if (res.code === 0) return mk('UI 检查', 'pass', `通过：${cmd.join(' ')}`);
  return mk('UI 检查', 'fail', `失败（退出码 ${res.code}）：${cmd.join(' ')}`, outputLines(res.output));
}

function checkResidual(root, cfg) {
  const reg = proc.listRegistry(root, cfg, { cleanDead: true });
  const lines = [];
  for (const name of reg.invalid) lines.push(`注册表文件无法解析或格式无效：${name}`);
  for (const e of reg.alive) {
    lines.push(`残留进程：id=${e.id} pid=${e.pid} cmd=${(e.cmd || []).join(' ')}`);
    lines.push(`请运行 flow run stop ${e.id}`);
  }
  if (lines.length) {
    const parts = [];
    if (reg.alive.length) parts.push(`存活进程 ${reg.alive.length} 个`);
    if (reg.invalid.length) parts.push(`异常登记 ${reg.invalid.length} 个`);
    return mk('残留进程', 'fail', `发现${parts.join('，')}`, lines);
  }
  const extra = reg.removed.length ? `（清理已结束登记 ${reg.removed.length} 条）` : '';
  return mk('残留进程', 'pass', `无残留进程${extra}`);
}

const sharedDocPathCache = new WeakMap();
const ledgerGlobalPathCache = new WeakMap();

function sharedDocPaths(cfg) {
  if (sharedDocPathCache.has(cfg)) return sharedDocPathCache.get(cfg);
  const raw = [cfg.paths.requirementsFile, cfg.paths.specsDir, cfg.paths.adrDir, 'docs/flow'];
  const out = [];
  const seen = new Set();
  for (const p of raw) {
    if (!p) continue;
    const n = normPath(p);
    if (!seen.has(n)) {
      seen.add(n);
      out.push(n);
    }
  }
  sharedDocPathCache.set(cfg, out);
  return out;
}

function ledgerGlobalPaths(cfg) {
  if (ledgerGlobalPathCache.has(cfg)) return ledgerGlobalPathCache.get(cfg);
  const out = [cfg.paths.tasksDir, cfg.paths.flowDir].map((p) => normPath(p));
  ledgerGlobalPathCache.set(cfg, out);
  return out;
}

function isSharedDoc(cfg, file) {
  const f = normPath(file);
  return sharedDocPaths(cfg).some((p) => pathOverlap(p, f));
}

function isLedgerPath(cfg, file, sessionCardRels = []) {
  const f = normPath(file);
  if (ledgerGlobalPaths(cfg).some((p) => pathOverlap(p, f))) return true;
  return (sessionCardRels || []).some((rel) => f === normPath(rel));
}

function sessionPartition(root, cfg, activeTasks, sessionId) {
  const out = [];
  for (const item of sessions.ownedActiveTasks(activeTasks, sessionId)) {
    const task = item.task;
    if (!task || task.status === 'done') continue;
    for (const t of collectTouches(task)) {
      if (!out.includes(t)) out.push(t);
    }
  }
  return out;
}

function filterChangedForSession(cfg, changedFiles, data, allCardRels, sessionId, activeTasks = []) {
  const closedIds = new Set();
  for (const s of (data && Array.isArray(data.sessions) ? data.sessions : [])) {
    if (s && typeof s.id === 'string' && s.status === 'closed') closedIds.add(s.id);
  }
  const otherPartitions = [];
  const seenPartitions = new Set();
  for (const item of activeTasks || []) {
    const task = item && item.task;
    if (!task || task.status === 'done') continue;
    const owner = sessions.effectiveOwner(task);
    if (typeof owner !== 'string' || !owner || owner === sessionId) continue;
    if (closedIds.has(owner)) continue;
    for (const t of collectTouches(task)) {
      const nt = normPath(t);
      if (!nt || seenPartitions.has(nt)) continue;
      seenPartitions.add(nt);
      otherPartitions.push(nt);
    }
  }
  const sharedDocs = sharedDocPaths(cfg);
  const ledgerGlobals = ledgerGlobalPaths(cfg);
  const cardSet = new Set((allCardRels || []).map(normPath));
  const keep = [];
  for (const f of changedFiles || []) {
    const nf = normPath(f);
    if (sharedDocs.some((p) => overlapNormalized(p, nf))
      || ledgerGlobals.some((p) => overlapNormalized(p, nf))
      || cardSet.has(nf)) {
      keep.push(f);
      continue;
    }
    if (otherPartitions.some((p) => overlapNormalized(p, nf))) continue;
    keep.push(f);
  }
  return keep;
}

function currentSessionTaskCardRel(cfg, sessionId) {
  return sessions.sessionCardRel(cfg, sessionId);
}

function checkSessions(root, cfg, ledger, data, sessionError = null) {
  const validated = sessions.validateSessions(root, cfg, ledger, data);
  const errors = [];
  if (sessionError) errors.push(sessionError);
  errors.push(...((validated && validated.errors) || []));
  if (errors.length) {
    return mk('会话一致性', 'fail', `发现 ${errors.length} 个问题`, errors);
  }
  const list = data && Array.isArray(data.sessions) ? data.sessions : [];
  const active = list.filter((s) => s && s.status === 'active').length;
  return mk('会话一致性', 'pass', `有效（会话 ${list.length} 个，活跃 ${active} 个）`);
}

function cloneCheck(c) {
  return {
    name: c.name,
    status: c.status,
    message: c.message,
    lines: (c.lines || []).slice(),
  };
}

function createCheckEnv(root, cfg) {
  const gitCtx = git.createContext(root);
  const isGit = gitCtx.isGitRepo();
  const sres = sessions.readSessionsSafe(root, cfg);
  const data = sres.data;
  const sessionError = sres.error;
  const allCards = sessions.allSessionCardRelPaths(cfg, data);
  const changedAll = isGit ? (gitCtx.getStatusChanged() || []) : [];
  const headFiles = isGit ? gitCtx.getHeadFiles() : [];
  const ledgerRes = checkLedger(root, cfg);
  return {
    root,
    cfg,
    git: gitCtx,
    isGit,
    sessionsData: data,
    sessionError,
    allCardRels: allCards,
    changedAll,
    headFiles,
    ledgerRes,
    ledger: ledgerRes.ledger,
    sessionCheck: null,
    hasSessionCheck: false,
    sharedChecks: new Map(),
  };
}

function envSessionCheck(env) {
  if (!env.hasSessionCheck) {
    env.sessionCheck = checkSessions(env.root, env.cfg, env.ledger, env.sessionsData, env.sessionError);
    env.hasSessionCheck = true;
  }
  return cloneCheck(env.sessionCheck);
}

function envSharedCheck(env, key, fn) {
  if (!env.sharedChecks.has(key)) env.sharedChecks.set(key, fn());
  return cloneCheck(env.sharedChecks.get(key));
}

function runSharedChecksFromEnv(env, sessionId = 'default') {
  const {
    root, cfg, isGit, sessionsData: data, sessionError,
    allCardRels: allCards, changedAll, headFiles, ledger, ledgerRes,
  } = env;
  const changedFiles = filterChangedForSession(cfg, changedAll, data, allCards, sessionId, ledger.activeTasks || []);
  const targetTask = resolveTargetTask(ledger, sessionId, data);
  const checks = [
    mk('配置', 'pass', `有效（language=${cfg.language}）`),
    cloneCheck(ledgerRes.check),
  ];
  if (sessionError || sessions.hasParallelSessions(data)) {
    checks.push(envSessionCheck(env));
  }
  checks.push(
    checkRender(root, cfg, ledger, sessionId, data),
    checkScopeAndTouches(cfg, changedFiles, headFiles, isGit, targetTask, allCards),
    checkDocsMap(root, cfg, changedFiles, isGit),
    checkNewTaskSpecs(root, cfg, ledger, sessionId, data),
    checkIntentGate(root, cfg, changedFiles, targetTask, env.git),
    envSharedCheck(env, 'extensions', () => checkExtensions(root, cfg, false)),
    envSharedCheck(env, 'test', () => checkTest(root, cfg, 'test')),
    envSharedCheck(env, 'ui', () => checkUi(root, cfg)),
    envSharedCheck(env, 'residual', () => checkResidual(root, cfg)),
  );
  return {
    checks,
    ctx: {
      isGit,
      changedFiles,
      allChangedFiles: changedAll,
      headFiles,
      ledger,
      targetTask,
      sessionId,
      sessionsData: data,
      allCardRels: allCards,
    },
  };
}

function runSharedChecks(root, cfg, sessionId = 'default') {
  const env = createCheckEnv(root, cfg);
  return runSharedChecksFromEnv(env, sessionId);
}

function runVerifyChecks(root, cfg, sessionId = 'default') {
  return runSharedChecks(root, cfg, sessionId);
}

function runFinishChecks(root, cfg, sessionId = 'default') {
  const env = createCheckEnv(root, cfg);
  const shared = runSharedChecksFromEnv(env, sessionId);
  const { ledger, targetTask, isGit, changedFiles } = shared.ctx;
  const extras = [];
  // 收工任务定位
  if (targetTask) {
    const lines = [];
    if (targetTask.status !== 'done') lines.push(`提示：目标任务 ${targetTask.id} 当前状态为 ${targetTask.status}，通常应先 flow task done`);
    extras.push(mk('收工任务', 'pass', `${targetTask.id} ${targetTask.title}`, lines));
  } else {
    const missing = sessionId === 'default'
      ? '未找到可收工任务（current 为空且无已完成活跃任务）'
      : '未找到可收工任务（当前会话无当前任务且无已完成活跃任务）';
    extras.push(mk('收工任务', 'fail', missing));
  }
  // 无进行中任务
  const inProgress = ((ledger && ledger.activeTasks) || [])
    .filter((x) => x.task && x.task.status === 'in_progress' && sessions.effectiveOwner(x.task) === sessionId)
    .map((x) => x.task.id);
  if (inProgress.length) {
    extras.push(mk('任务状态', 'fail', `仍存在 in_progress 任务：${inProgress.join(', ')}`));
  } else {
    extras.push(mk('任务状态', 'pass', '无 in_progress 任务'));
  }
  // 相对 HEAD 账本改动
  if (!isGit) {
    extras.push(mk('账本同步', 'warn', '非 git 仓库，跳过相对 HEAD 的账本同步检查'));
  } else if (!env.git.hasHead()) {
    extras.push(mk('账本同步', 'warn', '仓库尚无提交，跳过相对 HEAD 的账本同步检查'));
  } else {
    const cardRel = currentSessionTaskCardRel(cfg, sessionId);
    const ledgerChanged = changedFiles.some((f) => pathOverlap(cfg.paths.tasksDir, f)
      || normPath(f) === normPath(cardRel));
    const cardLabel = sessionId === 'default' ? cfg.paths.currentTaskFile : cardRel;
    if (ledgerChanged) extras.push(mk('账本同步', 'pass', '账本改动将与代码同 commit'));
    else extras.push(mk('账本同步', 'fail', `相对 HEAD 没有账本文件改动（${cfg.paths.tasksDir}/** 或 ${cardLabel}）；任务状态必须与代码同 commit`));
  }
  return { checks: [...shared.checks, ...extras], ctx: shared.ctx };
}

function activeSessionIds(data) {
  const ids = [sessions.DEFAULT_SESSION];
  const seen = new Set(ids);
  const list = data && Array.isArray(data.sessions) ? data.sessions : [];
  for (const rec of list) {
    if (!rec || typeof rec.id !== 'string' || !rec.id) continue;
    if (rec.id === sessions.DEFAULT_SESSION) continue;
    if (rec.status !== 'active') continue;
    if (!seen.has(rec.id)) {
      seen.add(rec.id);
      ids.push(rec.id);
    }
  }
  return ids;
}

function runPreCommitChecks(root, cfg) {
  const gitCtx = git.createContext(root);
  const isGit = gitCtx.isGitRepo();
  if (!isGit) {
    return [mk('暂存区', 'fail', '非 git 仓库，无法运行 pre-commit 检查')];
  }
  const staged = gitCtx.getStagedChanged() || [];
  const headFiles = gitCtx.getHeadFiles();
  const ledgerRes = checkLedger(root, cfg);
  const ledger = ledgerRes.ledger;
  const sres = sessions.readSessionsSafe(root, cfg);
  const data = sres.data;
  const parallel = sessions.hasParallelSessions(data) || Boolean(sres.error);
  const allCards = sessions.allSessionCardRelPaths(cfg, data);
  let submitCheck = null;
  let targetSession = 'default';
  if (parallel) {
    const ids = activeSessionIds(data);
    const partitions = new Map();
    for (const sid of ids) {
      partitions.set(sid, sessionPartition(root, cfg, ledger.activeTasks || [], sid));
    }
    const ownerSet = new Set();
    const allOwners = new Set();
    const mixedLines = [];
    let mixed = false;
    for (const f of staged) {
      if (isSharedDoc(cfg, f) || isLedgerPath(cfg, f, allCards)) continue;
      const owners = ids.filter((sid) => (partitions.get(sid) || [])
        .some((p) => pathOverlap(p, f)));
      if (owners.length > 1) {
        mixed = true;
        for (const sid of owners) allOwners.add(sid);
        mixedLines.push(`${f}：会话 ${owners.join(', ')}`);
      } else if (owners.length === 1) {
        ownerSet.add(owners[0]);
      }
    }
    if (mixed || ownerSet.size > 1) {
      for (const sid of ownerSet) allOwners.add(sid);
      submitCheck = mk(
        '暂存归属', 'fail',
        `暂存改动同时属于多个会话：${Array.from(allOwners).join(', ')}；请分会话提交`,
        mixedLines,
      );
    } else if (ownerSet.size === 1) {
      targetSession = Array.from(ownerSet)[0];
      submitCheck = mk('暂存归属', 'pass', `会话 ${targetSession}（暂存文件 ${staged.length} 个）`);
    } else {
      submitCheck = mk('暂存归属', 'pass', '共享文档或账本改动，按默认会话检查');
    }
  }
  const targetTask = resolveTargetTask(ledger, targetSession, data);
  const ledgerOnly = staged.length > 0 && staged.every((f) => isLedgerPath(cfg, f, allCards)
    && !isSharedDoc(cfg, f));
  const me = [];
  if (submitCheck) me.push(submitCheck);
  if (ledgerOnly && !cfg.hooks.allowLedgerOnly) {
    me.push(mk('账本提交', 'fail', '禁止只提交账本文件；请把账本与代码/文档改动放在同一 commit'));
  } else {
    me.push(mk('账本提交', 'pass', ledgerOnly ? '允许单独提交账本（hooks.allowLedgerOnly=true）' : `暂存文件 ${staged.length} 个`));
  }
  me.push(ledgerRes.check);
  if (parallel) me.push(checkSessions(root, cfg, ledger, data, sres.error));
  me.push(checkRender(root, cfg, ledger, targetSession, data));
  me.push(checkScopeAndTouches(cfg, staged, headFiles, true, targetTask, allCards));
  me.push(checkDocsMap(root, cfg, staged, true));
  me.push(checkExtensions(root, cfg, true));
  const docsOnly = staged.length > 0 && staged.every((f) => /\.(md|txt|rst)$/i.test(f));
  if (docsOnly) {
    me.push(mk('测试命令', 'skip', '暂存区均为文档（.md/.txt/.rst），跳过测试'));
  } else if (staged.length === 0) {
    me.push(mk('测试命令', 'skip', '暂存区为空，跳过测试'));
  } else {
    me.push(checkTest(root, cfg, 'fastTest'));
  }
  return me;
}

function runPrePushChecks(root, cfg) {
  // 多会话 pre-push 共享一次全局事实与全局检查结果，会话作用域检查仍逐会话计算
  const env = createCheckEnv(root, cfg);
  if (env.sessionError) {
    return {
      groups: [{
        sessionId: 'default',
        checks: runSharedChecksFromEnv(env, 'default').checks,
      }],
    };
  }
  const ids = activeSessionIds(env.sessionsData);
  if (ids.length <= 1) {
    return {
      groups: [{
        sessionId: 'default',
        checks: runSharedChecksFromEnv(env, 'default').checks,
      }],
    };
  }
  return {
    groups: ids.map((sid) => ({
      sessionId: sid,
      checks: runSharedChecksFromEnv(env, sid).checks,
    })),
  };
}

module.exports = {
  mk, substituteCommand, runCommand, outputLines, resolveTargetTask,
  runSharedChecks, runVerifyChecks, runFinishChecks, runPreCommitChecks, runPrePushChecks,
  activeSessionIds, checkSessions,
};
