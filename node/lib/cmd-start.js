'use strict';
// start 命令：重建会话上下文（纯读、异常降级警告）
const fs = require('node:fs');
const path = require('node:path');
const {
  fail, readTextIfExists, readJson, withLock, resolveFromRoot, normPath,
} = require('./util.js');
const { tryLoadConfig } = require('./config.js');
const ledger = require('./ledger.js');
const sessions = require('./sessions.js');
const {
  renderCurrentTask, topicFromContract, lastHistoryEntry, parseTodoItems, normalizeTopicToken,
} = require('./render.js');
const git = require('./git.js');
const { parseArgs } = require('./args.js');
const requirements = require('./requirements.js');

function goldensSummary(file) {
  if (!fs.existsSync(file)) return { exists: false, cases: null, parseError: false };
  try {
    const data = readJson(file);
    const cases = Array.isArray(data) ? data : (data && Array.isArray(data.cases) ? data.cases : null);
    return { exists: true, cases, parseError: false };
  } catch {
    return { exists: true, cases: null, parseError: true };
  }
}

function cmdStart(root, args, sessionId = 'default') {
  const { opts, pos } = parseArgs(args, { booleans: ['recover'] });
  if (pos.length !== 1 || !pos[0].trim()) {
    throw fail('用法：flow start [--recover] <用户原始需求文本>', 2);
  }
  const requirementText = pos[0];
  const recover = opts.recover === true;
  const loaded = tryLoadConfig(root);
  const cfg = loaded.config;
  if (!loaded.exists) console.log('警告：未找到 flow.config.json，使用默认配置继续（建议先运行 flow init）');
  else if (loaded.error) console.log(`警告：配置无效（${loaded.error}），使用默认配置继续`);

  const out = [];
  out.push('# 会话开场');
  out.push(`模式: ${recover ? '恢复（上下文压缩后）' : '常规'}`);
  if (sessionId !== 'default') out.push(`会话: ${sessionId}`);
  out.push('');
  if (recover) {
    out.push('> 恢复模式：检测到上下文压缩或新会话。请立即停止正在进行的修改，以本输出与磁盘文件为准；');
    out.push('> 若你的记忆与任务卡/SPEC/history 冲突，先向用户报告差异，等待确认后再继续。');
    out.push('');
  }

  let index = null;
  let task = null;
  let requirementRecord;
  let ledgerWarning = null;
  let currentPointer = null;
  withLock(resolveFromRoot(root, cfg.paths.flowDir), () => {
    if (!sessions.isValidSessionId(sessionId)) {
      throw fail(`会话 ID 非法：${sessionId}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$）`, 2);
    }
    const sres = sessions.readSessionsSafe(root, cfg);
    if (sres.error) throw fail(sres.error, 1);
    const sdata = sres.data;
    sessions.ensureDefaultSession(sdata);
    let createdSession = false;
    let rec = sessions.getSession(sdata, sessionId);
    if (sessionId !== 'default') {
      if (rec) {
        if (rec.status !== 'active') throw fail(`会话已关闭：${sessionId}`, 2);
      } else {
        rec = sessions.createSessionRecord(sessionId);
        sdata.sessions.push(rec);
        createdSession = true;
      }
    }
    let activeTasks = [];
    try {
      index = ledger.loadIndex(root, cfg);
      activeTasks = ledger.loadActiveTasks(root, cfg, index);
    } catch (e) {
      index = null;
      activeTasks = [];
      ledgerWarning = `警告：账本读取失败（${e.message}），以下任务信息可能不完整`;
    }
    currentPointer = sessions.currentTaskIdForSession(sessionId, index, sdata);
    if (currentPointer) {
      const hit = activeTasks.find((x) => x.task && x.task.id === currentPointer);
      task = hit ? hit.task : null;
    }
    try {
      requirementRecord = requirements.appendRequirementUnlocked(root, cfg, {
        text: requirementText,
        mode: recover ? 'recover' : 'normal',
        taskId: task ? task.id : null,
      });
    } catch (e) {
      throw fail(`原始需求记录写入失败：${e && e.message ? e.message : e}`, 1);
    }
    if (createdSession || (sres.exists && sres.defaultAdded)) {
      sessions.saveSessions(root, cfg, sdata);
    }
    if (createdSession && sessionId !== 'default') {
      sessions.renderSessionTaskCard(root, cfg, index, sdata, sessionId);
    }
  });

  if (ledgerWarning) {
    out.push(ledgerWarning);
    out.push('');
  }

  out.push('## 需求记录');
  out.push('');
  out.push(`- 文件: ${requirementRecord.file}`);
  out.push(`- 记录 ID: ${requirementRecord.id}`);
  out.push(`- 模式: ${requirementRecord.mode}`);
  out.push(`- 任务 ID: ${requirementRecord.taskId === null ? '（无）' : requirementRecord.taskId}`);
  out.push('');
  out.push('### 用户原始需求');
  out.push('');
  out.push(requirementText);
  out.push('');

  out.push('## 任务卡');
  out.push('');
  if (!task) {
    out.push('当前没有当前任务。使用 flow task add 登记任务，或 flow task list 查看活跃任务。');
    if (currentPointer) out.push(`（index.current=${currentPointer} 指向的任务文件缺失或无效）`);
    out.push('');
  } else {
    const body = renderCurrentTask(task, sessionId).replace(/^# 当前任务\r?\n\r?\n/, '').trimEnd();
    out.push(body);
    out.push('');
  }

  out.push('## SPEC 摘要');
  out.push('');
  let specRel = null;
  let historyRel = null;
  if (task && typeof task.spec === 'string' && task.spec.trim()) {
    specRel = normPath(task.spec.trim());
    historyRel = specRel.endsWith('.md') ? `${specRel.slice(0, -3)}.history.md` : `${specRel}.history.md`;
    const specText = readTextIfExists(resolveFromRoot(root, specRel));
    if (specText === null) out.push(`（SPEC 文件缺失：${specRel}）`);
    else out.push(specText.trimEnd());
  } else {
    out.push('（任务未关联 SPEC）');
  }
  out.push('');

  out.push('## history 最后一条');
  out.push('');
  if (historyRel) {
    const historyText = readTextIfExists(resolveFromRoot(root, historyRel));
    if (historyText === null) out.push(`（history 文件缺失：${historyRel}）`);
    else {
      const last = lastHistoryEntry(historyText);
      out.push(last === null ? `（${historyRel} 中没有 ## 开头的条目）` : last);
    }
  } else {
    out.push('（无）');
  }
  out.push('');

  out.push('## 契约元信息');
  out.push('');
  const missingItems = [];
  const contracts = task && Array.isArray(task.contracts) ? task.contracts : [];
  if (!contracts.length) {
    out.push('（任务未关联契约）');
  } else {
    for (const c of contracts) {
      const rel = normPath(c);
      const full = resolveFromRoot(root, rel);
      const exists = fs.existsSync(full) && fs.statSync(full).isFile();
      out.push(`- 契约测试: ${rel} [${exists ? '存在' : '缺失'}]`);
      if (!exists) missingItems.push(`缺少契约测试：${rel}`);
      const topic = topicFromContract(rel);
      const goldensRel = `${normPath(cfg.paths.goldensDir)}/${topic}.json`;
      const g = goldensSummary(resolveFromRoot(root, goldensRel));
      if (!g.exists) {
        out.push(`- goldens: ${goldensRel} [缺失]`);
        missingItems.push(`缺少 goldens：${goldensRel}`);
      } else if (g.parseError) {
        out.push(`- goldens: ${goldensRel} [存在但解析失败]`);
        missingItems.push(`goldens 无法解析：${goldensRel}`);
      } else {
        const n = g.cases === null ? '未知' : String(g.cases.length);
        out.push(`- goldens: ${goldensRel} [存在，用例 ${n} 条]`);
      }
    }
  }
  out.push('');

  out.push('## 未完成步骤');
  out.push('');
  const unfinished = task ? (task.steps || []).map((s, i) => ({ s, i })).filter((x) => x.s.status !== 'done') : [];
  if (unfinished.length === 0) out.push('（无）');
  else for (const { s, i } of unfinished) out.push(`- [ ] ${i + 1}. ${s.title}`);
  out.push('');

  out.push('## 残缺清单');
  out.push('');
  if (!task) missingItems.push('没有当前任务');
  if (task && !specRel) missingItems.push('任务未关联 SPEC');
  if (specRel && readTextIfExists(resolveFromRoot(root, specRel)) === null) missingItems.push(`缺少 SPEC：${specRel}`);
  const todoPath = path.join(resolveFromRoot(root, cfg.paths.specsDir), '_todo.md');
  const todoItems = parseTodoItems(readTextIfExists(todoPath) || '').map(normalizeTopicToken);
  for (const item of missingItems) out.push(`- ${item}`);
  out.push(`- _todo.md 未勾选项：${todoItems.length} 个`);
  for (const t of todoItems) out.push(`  - [ ] ${t}`);
  out.push('');

  out.push('## git 快照');
  out.push('');
  if (!git.isGitRepo(root)) {
    out.push('非 git 仓库（无 git 快照）');
  } else {
    const info = git.branchAndHead(root);
    const changed = git.getStatusChanged(root) || [];
    out.push(`- 分支: ${info.branch || '(未知)'}`);
    out.push(`- 最近提交: ${info.hash ? `${info.hash} ${info.subject}` : '(无提交)'}`);
    out.push(`- 工作区改动: ${changed.length} 个文件`);
    for (const f of changed.slice(0, 20)) out.push(`  - ${f}`);
    if (changed.length > 20) out.push(`  - ...（其余 ${changed.length - 20} 个省略）`);
  }
  out.push('');

  console.log(out.join('\n'));
  return 0;
}

module.exports = { cmdStart };
