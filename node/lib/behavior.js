'use strict';
// 行为变化口径：源码删除行、删除定义、goldens 变化；新 ADR 识别
const fs = require('node:fs');
const path = require('node:path');
const { readTextIfExists, normPath, pathOverlap } = require('./util.js');
const git = require('./git.js');

const JS_KEYWORDS = new Set([
  'if', 'for', 'while', 'switch', 'catch', 'function', 'return', 'with', 'do',
  'else', 'try', 'finally', 'new', 'typeof', 'delete', 'await', 'yield',
]);

// 提取 JS/通用源码中的函数与类定义名（启发式正则）
function extractJsDefinitions(text) {
  const out = new Set();
  const patterns = [
    /(?:^|[^\w$])function\s+([A-Za-z_$][\w$]*)\s*\(/gm,
    /(?:^|[^\w$])class\s+([A-Za-z_$][\w$]*)/gm,
    /(?:^|[^\w$])(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)/gm,
    /\bexports\.([A-Za-z_$][\w$]*)\s*=/gm,
    /^[ \t]*(?:async[ \t]+)?([A-Za-z_$][\w$]*)[ \t]*\([^)]*\)[ \t]*\{/gm,
  ];
  for (const re of patterns) {
    let m;
    while ((m = re.exec(text)) !== null) {
      const name = m[1];
      if (!JS_KEYWORDS.has(name)) out.add(name);
    }
  }
  return out;
}

function extractPythonDefinitionsRegex(text) {
  const out = new Set();
  const re = /^[ \t]*(?:async[ \t]+)?(?:def|class)[ \t]+([A-Za-z_]\w*)/gm;
  let m;
  while ((m = re.exec(text)) !== null) out.add(m[1]);
  return out;
}

function extractDefinitions(relPath, text) {
  if (path.posix.extname(normPath(relPath)) === '.py') return extractPythonDefinitionsRegex(text);
  return extractJsDefinitions(text);
}

function isSourcePath(cfg, rel) {
  return (cfg.paths.sourceRoots || []).some((root) => pathOverlap(root, rel));
}

function isGoldensPath(cfg, rel) {
  if (!pathOverlap(cfg.paths.goldensDir, rel)) return false;
  const base = path.posix.basename(normPath(rel));
  if (base.startsWith('_')) return false;
  return base.endsWith('.json');
}

function isAdrPath(cfg, rel) {
  if (!pathOverlap(cfg.paths.adrDir, rel)) return false;
  const base = path.posix.basename(normPath(rel));
  return /^\d{4}-.+\.md$/.test(base);
}

function hasAdrSections(text) {
  return ['状态', '背景', '决策', '后果'].every((h) => new RegExp(`^##\\s*${h}\\s*$`, 'm').test(text));
}

function computeBehavior(root, cfg, changedFiles, gitCtx = null) {
  const g = gitCtx || git.createContext(root);
  if (!g.isGitRepo()) {
    return {
      skipped: true, reason: '非 git 仓库，跳过行为变化检测',
      deletedLines: 0, removedFunctions: [], goldensChanged: false,
      behaviorChanged: false, newAdrs: [], invalidNewAdrs: [], threshold: cfg.behavior.deletionThreshold,
    };
  }
  const gitHasHead = g.hasHead();
  const threshold = cfg.behavior.deletionThreshold;
  const deletedLines = g.getDiffDeletedLines(cfg.paths.sourceRoots);
  const removedFunctions = [];
  if (gitHasHead) {
    for (const rel of changedFiles) {
      if (!isSourcePath(cfg, rel)) continue;
      const oldText = g.getHeadFileContent(rel);
      if (oldText === null) continue; // 新文件无旧定义
      const newText = readTextIfExists(path.resolve(root, rel)) || '';
      const oldDefs = extractDefinitions(rel, oldText);
      const newDefs = extractDefinitions(rel, newText);
      for (const name of oldDefs) {
        if (!newDefs.has(name)) removedFunctions.push(`${rel}:${name}`);
      }
    }
    removedFunctions.sort();
  }
  const goldensChanged = changedFiles.some((f) => isGoldensPath(cfg, f));
  const newAdrs = [];
  const invalidNewAdrs = [];
  for (const rel of changedFiles) {
    if (!isAdrPath(cfg, rel)) continue;
    const full = path.resolve(root, rel);
    if (!fs.existsSync(full)) continue;
    // 只有相对 HEAD 新增的 ADR 才算“本轮新增”；修改旧 ADR 不能充当新决策
    if (gitHasHead && g.getHeadFileContent(rel) !== null) continue;
    const text = readTextIfExists(full) || '';
    if (hasAdrSections(text)) newAdrs.push(rel);
    else invalidNewAdrs.push(rel);
  }
  newAdrs.sort();
  invalidNewAdrs.sort();
  const behaviorChanged = deletedLines > threshold || removedFunctions.length > 0 || goldensChanged;
  return {
    skipped: false, gitHasHead, threshold, deletedLines, removedFunctions,
    goldensChanged, behaviorChanged, newAdrs, invalidNewAdrs,
  };
}

module.exports = {
  extractDefinitions, extractJsDefinitions, extractPythonDefinitionsRegex,
  isSourcePath, isGoldensPath, isAdrPath, hasAdrSections, computeBehavior,
};
