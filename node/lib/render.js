'use strict';
// CURRENT_TASK.md 派生渲染与契约元信息解析
const path = require('node:path');
const { normPath } = require('./util.js');

// 步骤范围并集（保持首次出现顺序去重）
function collectTouches(task) {
  const out = [];
  for (const step of (task && task.steps) || []) {
    for (const t of step.touches || []) {
      if (!out.includes(t)) out.push(t);
    }
  }
  return out;
}

function renderCurrentTask(task, sessionId = 'default') {
  if (!task) {
    return '# 当前任务\n\n当前没有进行中的任务。\n';
  }
  const lines = [];
  lines.push('# 当前任务');
  lines.push('');
  lines.push(`- 任务 ID: ${task.id}`);
  if (sessionId !== 'default') lines.push(`- 会话: ${sessionId}`);
  lines.push(`- 标题: ${task.title}`);
  lines.push(`- 状态: ${task.status}`);
  lines.push(`- 创建日期: ${task.created}`);
  lines.push(`- 验收标准: ${task.acceptance}`);
  lines.push(`- SPEC: ${task.spec && String(task.spec).trim() ? task.spec : '未关联'}`);
  const contracts = Array.isArray(task.contracts) ? task.contracts : [];
  lines.push(`- 契约: ${contracts.length ? contracts.join(', ') : '无'}`);
  let adrText = task.requiresAdr ? '是' : '否';
  if (task.adrWaived) adrText += `（已豁免: ${task.adrWaived}）`;
  lines.push(`- 需要 ADR: ${adrText}`);
  lines.push(`- 基础设施任务: ${task.infra ? '是' : '否'}`);
  if (task.doneAt) lines.push(`- 完成日期: ${task.doneAt}`);
  const touches = collectTouches(task);
  lines.push(`- 预计改动范围: ${touches.length ? touches.join(', ') : '无'}`);
  lines.push('');
  lines.push('## 步骤');
  lines.push('');
  if (!task.steps || task.steps.length === 0) {
    lines.push('（无步骤）');
  } else {
    task.steps.forEach((step, idx) => {
      const mark = step.status === 'done' ? 'x' : ' ';
      let line = `- [${mark}] ${idx + 1}. ${step.title}`;
      if (step.touches && step.touches.length) line += ` （范围: ${step.touches.join(', ')}）`;
      lines.push(line);
    });
  }
  lines.push('');
  return lines.join('\n');
}

// 从契约测试文件名推导主题
function topicFromContract(file) {
  const base = path.posix.basename(normPath(file));
  let m = /^test_(.+)_contract\.py$/.exec(base);
  if (m) return m[1];
  m = /^(.+)\.contract\.test\.[cm]?[jt]s$/.exec(base);
  if (m) return m[1];
  return base.replace(/\.[^.]+$/, '');
}

// 取 history 文件最后一条以 "## " 开头的条目
function lastHistoryEntry(text) {
  if (!text) return null;
  const lines = text.split(/\r?\n/);
  let start = -1;
  for (let i = 0; i < lines.length; i++) {
    if (/^##\s+/.test(lines[i])) start = i;
  }
  if (start < 0) return null;
  return lines.slice(start).join('\n').replace(/\s+$/, '');
}

function parseTodoItems(text) {
  const items = [];
  if (!text) return items;
  for (const line of text.split(/\r?\n/)) {
    const m = /^\s*-\s*\[\s*\]\s+(.+?)\s*$/.exec(line);
    if (m) items.push(m[1]);
  }
  return items;
}

function normalizeTopicToken(raw) {
  let t = String(raw).trim().replace(/^`+|`+$/g, '');
  t = normPath(t);
  if (t.includes('/')) t = path.posix.basename(t);
  t = t.replace(/\.history\.md$/, '').replace(/\.md$/, '');
  return t;
}

module.exports = {
  collectTouches, renderCurrentTask, topicFromContract,
  lastHistoryEntry, parseTodoItems, normalizeTopicToken,
};
