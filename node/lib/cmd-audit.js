'use strict';
// audit 命令：五项月检（警告制，正常退出码 0）
const fs = require('node:fs');
const path = require('node:path');
const { fail, readTextIfExists, resolveFromRoot, normPath, pathOverlap } = require('./util.js');
const { loadConfig } = require('./config.js');
const git = require('./git.js');
const { parseArgs } = require('./args.js');

const DAY_MS = 86400000;

function lastTimeMs(gitCtx, rel) {
  const s = gitCtx.lastChange(rel);
  if (!s) return null;
  const ms = Date.parse(s);
  return Number.isNaN(ms) ? null : ms;
}

function maxTimeMs(gitCtx, rels) {
  if (!rels || rels.length === 0) return null;
  const s = gitCtx.lastChangeMany(rels);
  if (!s) return null;
  const ms = Date.parse(s);
  return Number.isNaN(ms) ? null : ms;
}

function contractRel(cfg, topic) {
  return cfg.language === 'python'
    ? `${normPath(cfg.paths.contractsDir)}/test_${topic}_contract.py`
    : `${normPath(cfg.paths.contractsDir)}/${topic}.contract.test.js`;
}

function goldensRel(cfg, topic) {
  return `${normPath(cfg.paths.goldensDir)}/${topic}.json`;
}

function fileExists(root, rel) {
  const full = resolveFromRoot(root, rel);
  return fs.existsSync(full) && fs.statSync(full).isFile();
}

function cmdAudit(root, args) {
  const { pos } = parseArgs(args, {});
  if (pos.length) throw fail('audit 不接受参数', 2);
  const cfg = loadConfig(root);
  const gitCtx = git.createContext(root);
  const isGit = gitCtx.isGitRepo();
  const staleDays = cfg.audit.staleDays;
  const staleMs = staleDays * DAY_MS;
  const { topics } = discoverTopicsAt(root, cfg);
  const specTopics = [];
  const specsFull = resolveFromRoot(root, cfg.paths.specsDir);
  let specNames = [];
  try { specNames = fs.readdirSync(specsFull).sort(); } catch { specNames = []; }
  for (const name of specNames) {
    if (!name.endsWith('.md')) continue;
    if (name.startsWith('_') || name === 'README.md' || name.endsWith('.history.md')) continue;
    specTopics.push(name.slice(0, -3));
  }

  const results = [];

  // 1. 新鲜度
  if (!isGit) {
    results.push({ status: 'warn', title: '新鲜度', message: '非 git 仓库，跳过新鲜度检查', lines: [] });
  } else if (specTopics.length === 0) {
    results.push({ status: 'pass', title: '新鲜度', message: '暂无 SPEC 主题', lines: [] });
  } else {
    const lines = [];
    for (const topic of specTopics) {
      const specTime = maxTimeMs(gitCtx, [`${normPath(cfg.paths.specsDir)}/${topic}.md`, `${normPath(cfg.paths.specsDir)}/${topic}.history.md`]);
      const prefixes = (cfg.intentMap && Array.isArray(cfg.intentMap[topic]) && cfg.intentMap[topic].length)
        ? cfg.intentMap[topic]
        : (cfg.paths.sourceRoots || []).map((r) => `${normPath(r)}/${topic}`);
      const srcTime = maxTimeMs(gitCtx, prefixes);
      if (specTime === null) {
        if (srcTime !== null) lines.push(`主题 ${topic}: SPEC/history 尚无提交记录`);
        continue;
      }
      if (srcTime === null) continue;
      if (srcTime - specTime > staleMs) {
        const days = Math.floor((srcTime - specTime) / DAY_MS);
        lines.push(`主题 ${topic}: 源码最后更新晚于 SPEC/history ${days} 天（阈值 ${staleDays}）`);
      }
    }
    if (lines.length) results.push({ status: 'warn', title: '新鲜度', message: `发现 ${lines.length} 项警告`, lines });
    else results.push({ status: 'pass', title: '新鲜度', message: `检查 ${specTopics.length} 个主题`, lines: [] });
  }

  // 2. 契约存在性
  if (topics.length === 0) {
    results.push({ status: 'pass', title: '契约存在性', message: '暂无主题', lines: [] });
  } else {
    const missing = topics.filter((t) => !fileExists(root, contractRel(cfg, t))).map((t) => contractRel(cfg, t));
    if (missing.length) results.push({ status: 'warn', title: '契约存在性', message: `缺少 ${missing.length} 个契约测试`, lines: missing });
    else results.push({ status: 'pass', title: '契约存在性', message: `全部 ${topics.length} 个主题均有契约测试`, lines: [] });
  }

  // 3. goldens 与契约脱节
  if (topics.length === 0) {
    results.push({ status: 'pass', title: 'goldens 与契约', message: '暂无主题', lines: [] });
  } else {
    const lines = [];
    for (const topic of topics) {
      const cRel = contractRel(cfg, topic);
      const gRel = goldensRel(cfg, topic);
      const cExists = fileExists(root, cRel);
      const gExists = fileExists(root, gRel);
      if (!cExists || !gExists) {
        const which = [];
        if (!cExists) which.push('契约测试');
        if (!gExists) which.push('goldens');
        lines.push(`主题 ${topic}: 缺少 ${which.join('、')}`);
        continue;
      }
      if (!isGit) continue;
      const cTime = lastTimeMs(gitCtx, cRel);
      const gTime = lastTimeMs(gitCtx, gRel);
      if (cTime === null || gTime === null) {
        lines.push(`主题 ${topic}: 缺少提交时间，无法对比（可能尚未提交）`);
        continue;
      }
      const diff = Math.abs(gTime - cTime);
      if (diff > staleMs) {
        lines.push(`主题 ${topic}: goldens 与契约最后提交相差 ${Math.floor(diff / DAY_MS)} 天（阈值 ${staleDays}）`);
      }
    }
    if (!isGit) {
      if (lines.length) results.push({ status: 'warn', title: 'goldens 与契约', message: '非 git 仓库，仅检查文件完整性', lines });
      else results.push({ status: 'warn', title: 'goldens 与契约', message: '非 git 仓库，跳过提交时间对比', lines: [] });
    } else if (lines.length) {
      results.push({ status: 'warn', title: 'goldens 与契约', message: `发现 ${lines.length} 项警告`, lines });
    } else {
      results.push({ status: 'pass', title: 'goldens 与契约', message: '一致', lines: [] });
    }
  }

  // 4. ADR 编号
  const adrFull = resolveFromRoot(root, cfg.paths.adrDir);
  let adrNames = [];
  try { adrNames = fs.readdirSync(adrFull).sort(); } catch { adrNames = []; }
  const adrNums = new Map();
  for (const name of adrNames) {
    const m = /^(\d{4})-.*\.md$/.exec(name);
    if (!m) continue;
    const num = Number.parseInt(m[1], 10);
    if (!adrNums.has(num)) adrNums.set(num, []);
    adrNums.get(num).push(name);
  }
  if (adrNums.size === 0) {
    results.push({ status: 'pass', title: 'ADR 编号', message: '暂无 ADR', lines: [] });
  } else {
    const lines = [];
    for (const [num, names] of adrNums.entries()) {
      if (names.length > 1) lines.push(`ADR 编号重复：${String(num).padStart(4, '0')}（${names.join(', ')}）`);
    }
    const sorted = Array.from(adrNums.keys()).sort((a, b) => a - b);
    let expected = 1;
    for (const num of sorted) {
      if (num < expected) {
        lines.push(`ADR 编号非法：${String(num).padStart(4, '0')}`);
      } else if (num > expected) {
        lines.push(`ADR 编号跳号：缺少 ${String(expected).padStart(4, '0')} 至 ${String(num - 1).padStart(4, '0')}`);
      }
      expected = num + 1;
    }
    if (lines.length) results.push({ status: 'warn', title: 'ADR 编号', message: `发现 ${lines.length} 项编号问题`, lines });
    else results.push({ status: 'pass', title: 'ADR 编号', message: `连续（共 ${sorted.length} 个）`, lines: [] });
  }

  // 5. 映射覆盖
  const shared = new Set(cfg.audit.sharedExceptions || []);
  const prefixes = [];
  for (const arr of Object.values(cfg.intentMap || {})) {
    for (const p of arr || []) prefixes.push(p);
  }
  const coverageLines = [];
  let checkedAny = false;
  for (const srcRoot of cfg.paths.sourceRoots || []) {
    const dir = resolveFromRoot(root, srcRoot);
    if (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) continue;
    checkedAny = true;
    const entries = fs.readdirSync(dir, { withFileTypes: true })
      .sort((a, b) => (a.name < b.name ? -1 : (a.name > b.name ? 1 : 0)));
    for (const entry of entries) {
      if (shared.has(entry.name)) continue;
      const rel = `${normPath(srcRoot)}/${entry.name}`;
      if (!prefixes.some((p) => pathOverlap(p, rel))) coverageLines.push(`未映射源码：${rel}`);
    }
  }
  if (!checkedAny) {
    results.push({ status: 'pass', title: '映射覆盖', message: '未发现源码目录，跳过', lines: [] });
  } else if (coverageLines.length) {
    results.push({ status: 'warn', title: '映射覆盖', message: `发现 ${coverageLines.length} 个未映射顶层项`, lines: coverageLines });
  } else {
    results.push({ status: 'pass', title: '映射覆盖', message: 'intentMap 覆盖完整', lines: [] });
  }

  console.log('dev-flow-kit 审计（警告制）');
  let warnCount = 0;
  results.forEach((r, i) => {
    if (r.status === 'warn') warnCount++;
    console.log(`[${r.status === 'warn' ? '警告' : '通过'}] ${i + 1}. ${r.title}: ${r.message}`);
    for (const l of r.lines) console.log(`  - ${l}`);
  });
  console.log(`审计完成：警告 ${warnCount} 项`);
  return 0;
}

// 辅助：基于实际 root 发现主题（discoverTopics 使用显式 root）
function discoverTopicsAt(root, cfg) {
  const topics = new Set();
  const listDir = (p) => {
    try { return fs.readdirSync(p); } catch { return []; }
  };
  for (const name of listDir(resolveFromRoot(root, cfg.paths.specsDir)).sort()) {
    if (!name.endsWith('.md')) continue;
    if (name.startsWith('_') || name === 'README.md' || name.endsWith('.history.md')) continue;
    topics.add(name.slice(0, -3));
  }
  for (const name of listDir(resolveFromRoot(root, cfg.paths.contractsDir)).sort()) {
    if (name.startsWith('_')) continue;
    let m = /^(.+)\.contract\.test\.[cm]?[jt]s$/.exec(name);
    if (m) { topics.add(m[1]); continue; }
    m = /^test_(.+)_contract\.py$/.exec(name);
    if (m) topics.add(m[1]);
  }
  for (const name of listDir(resolveFromRoot(root, cfg.paths.goldensDir)).sort()) {
    if (!name.endsWith('.json') || name.startsWith('_')) continue;
    topics.add(name.slice(0, -5));
  }
  return { topics: Array.from(topics).sort() };
}

module.exports = { cmdAudit };
