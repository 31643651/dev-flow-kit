'use strict';
// 用户原始需求记录：append-only Markdown 文档，元数据为可扩展 JSON（schema=1）
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {
  ensureDir, resolveFromRoot, nowIso, withLock, normPath,
} = require('./util.js');

const REQUIREMENTS_HEADER = [
  '# 用户原始需求记录',
  '',
  '> 本文件由 flow start 自动追加，保存用户提供的原始需求全文；历史记录禁止手改。',
  '> 每条记录包含一行可扩展的 JSON 元数据（schema=1，后续新增字段不影响旧记录）。',
  '',
  '',
].join('\n');

// 计算不会与原文冲突的代码围栏长度，保证原文逐字节保留
function fenceFor(text) {
  let longest = 0;
  let run = 0;
  for (let i = 0; i < text.length; i++) {
    if (text[i] === '`') {
      run++;
      if (run > longest) longest = run;
    } else {
      run = 0;
    }
  }
  return '`'.repeat(Math.max(3, longest + 1));
}

function makeRequirementId(recordedAt) {
  const compact = recordedAt.replace(/[-:.]/g, '');
  return `req-${compact}-${crypto.randomBytes(2).toString('hex')}`;
}

// 纯函数：把一条需求记录格式化为 Markdown 片段（便于后续扩展字段与单测）
function formatRequirementEntry({ id, recordedAt, mode, taskId, text }) {
  const meta = { schema: 1, id, recordedAt, mode, taskId };
  const fence = fenceFor(text);
  return [
    `## ${recordedAt} · ${mode} · ${id}`,
    '',
    `<!-- dev-flow-kit:requirement ${JSON.stringify(meta)} -->`,
    '',
    `${fence}text`,
    text,
    fence,
    '',
    '',
  ].join('\n');
}

// 调用方已持有 .flow/lock 时的追加写入；文件不存在时先写文件头
function appendRequirementUnlocked(root, cfg, { text, mode, taskId }) {
  const fileRel = normPath(cfg.paths.requirementsFile);
  const file = resolveFromRoot(root, cfg.paths.requirementsFile);
  const recordedAt = nowIso();
  const id = makeRequirementId(recordedAt);
  const entry = formatRequirementEntry({ id, recordedAt, mode, taskId, text });
  ensureDir(path.dirname(file));
  let existing = null;
  try {
    existing = fs.readFileSync(file, 'utf8');
  } catch (e) {
    if (!e || e.code !== 'ENOENT') throw e;
  }
  let prefix = '';
  if (existing === null || existing.length === 0) {
    prefix = REQUIREMENTS_HEADER;
  } else if (!existing.endsWith('\n')) {
    prefix = '\n\n';
  } else if (!existing.endsWith('\n\n')) {
    prefix = '\n';
  }
  fs.appendFileSync(file, `${prefix}${entry}`, 'utf8');
  return { id, recordedAt, mode, taskId, file: fileRel };
}

// 受文件锁保护的追加写入
function appendRequirement(root, cfg, args) {
  const flowDir = resolveFromRoot(root, cfg.paths.flowDir);
  return withLock(flowDir, () => appendRequirementUnlocked(root, cfg, args));
}

module.exports = {
  REQUIREMENTS_HEADER,
  fenceFor,
  makeRequirementId,
  formatRequirementEntry,
  appendRequirementUnlocked,
  appendRequirement,
};
