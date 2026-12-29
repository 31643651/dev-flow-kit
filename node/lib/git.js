'use strict';
// git 只读查询：改动集合、HEAD 文件、提交时间、diff 统计
const { spawnSync } = require('node:child_process');
const { normPath } = require('./util.js');

function parseNameLines(text) {
  const out = [];
  for (const line of String(text || '').split(/\r?\n/)) {
    const p = normPath(line.trim());
    if (p) out.push(p);
  }
  return out;
}

function parseStatusChanged(text) {
  const out = [];
  const seen = new Set();
  for (const line of String(text || '').split(/\r?\n/)) {
    if (line.length < 4) continue;
    let p = line.slice(3);
    if (p.includes(' -> ')) p = p.split(' -> ').pop();
    if (p.startsWith('"') && p.endsWith('"')) p = p.slice(1, -1);
    const np = normPath(p.trim());
    if (np && !seen.has(np)) {
      seen.add(np);
      out.push(np);
    }
  }
  return out;
}

function parseNumstatDeleted(text) {
  let total = 0;
  for (const line of String(text || '').split(/\r?\n/)) {
    if (!line.trim()) continue;
    const parts = line.split('\t');
    if (parts.length < 2) continue;
    const n = Number.parseInt(parts[1], 10);
    if (Number.isFinite(n)) total += n;
  }
  return total;
}

const api = {
  runGit(root, args) {
    const res = spawnSync('git', ['-c', 'core.quotepath=false', ...args], {
      cwd: root,
      encoding: 'utf8',
      windowsHide: true,
      maxBuffer: 50 * 1024 * 1024,
    });
    return {
      ok: res.status === 0 && !res.error,
      status: res.status === null ? 1 : res.status,
      stdout: res.stdout || '',
      stderr: res.stderr || '',
      error: res.error || null,
    };
  },

  isGitRepo(root) {
    const res = api.runGit(root, ['rev-parse', '--is-inside-work-tree']);
    return res.ok && res.stdout.trim() === 'true';
  },

  hasHead(root) {
    return api.runGit(root, ['rev-parse', '--verify', 'HEAD']).ok;
  },

  // 工作区未提交改动（含暂存与未跟踪，展开未跟踪目录）
  getStatusChanged(root) {
    const res = api.runGit(root, ['status', '--porcelain', '-uall']);
    if (!res.ok) return null;
    return parseStatusChanged(res.stdout);
  },

  getStagedChanged(root) {
    const res = api.runGit(root, ['diff', '--cached', '--name-only']);
    if (!res.ok) return null;
    const out = [];
    const seen = new Set();
    for (const p of parseNameLines(res.stdout)) {
      if (!seen.has(p)) {
        seen.add(p);
        out.push(p);
      }
    }
    return out;
  },

  getHeadFiles(root) {
    const res = api.runGit(root, ['ls-tree', '-r', '--name-only', 'HEAD']);
    if (!res.ok) return [];
    return parseNameLines(res.stdout);
  },

  getHeadFileContent(root, relPath) {
    const res = api.runGit(root, ['show', `HEAD:${normPath(relPath)}`]);
    if (!res.ok) return null;
    return res.stdout;
  },

  lastChangeMany(root, relPaths) {
    const paths = (relPaths || []).map(normPath).filter(Boolean);
    if (paths.length === 0) return '';
    const res = api.runGit(root, ['log', '-1', '--format=%cI', '--', ...paths]);
    if (!res.ok) return '';
    return res.stdout.trim();
  },

  lastChange(root, relPath) {
    return api.lastChangeMany(root, [relPath]);
  },

  getDiffDeletedLines(root, sourceRoots) {
    const roots = (sourceRoots || []).map(normPath).filter(Boolean);
    if (roots.length === 0) return 0;
    const res = api.runGit(root, ['diff', 'HEAD', '--numstat', '--', ...roots]);
    if (!res.ok) return 0;
    return parseNumstatDeleted(res.stdout);
  },

  branchAndHead(root) {
    const branchRes = api.runGit(root, ['rev-parse', '--abbrev-ref', 'HEAD']);
    const hashRes = api.runGit(root, ['rev-parse', '--short', 'HEAD']);
    const subjectRes = api.runGit(root, ['log', '-1', '--format=%s']);
    return {
      branch: branchRes.ok ? branchRes.stdout.trim() : '',
      hash: hashRes.ok ? hashRes.stdout.trim() : '',
      subject: subjectRes.ok ? subjectRes.stdout.trim() : '',
    };
  },

  // 单次门禁/命令执行内的 git 只读查询缓存，避免对同一事实重复启动 git 进程
  createContext(root) {
    const cache = new Map();
    const memo = (key, fn) => {
      if (cache.has(key)) return cache.get(key);
      const value = fn();
      cache.set(key, value);
      return value;
    };
    const ctx = {
      root,
      run(args) { return api.runGit(root, args); },
      isGitRepo() { return memo('isGitRepo', () => api.isGitRepo(root)); },
      hasHead() { return memo('hasHead', () => api.hasHead(root)); },
      getStatusChanged() { return memo('statusChanged', () => api.getStatusChanged(root)); },
      getStagedChanged() { return memo('stagedChanged', () => api.getStagedChanged(root)); },
      getHeadFiles() { return memo('headFiles', () => api.getHeadFiles(root)); },
      getHeadFileContent(relPath) {
        const rel = normPath(relPath);
        return memo(`show:${rel}`, () => api.getHeadFileContent(root, rel));
      },
      lastChange(relPath) {
        const rel = normPath(relPath);
        return memo(`last:${rel}`, () => api.lastChange(root, rel));
      },
      lastChangeMany(relPaths) {
        const paths = (relPaths || []).map(normPath).filter(Boolean);
        return memo(`lastMany:${paths.join('\0')}`, () => api.lastChangeMany(root, paths));
      },
      getDiffDeletedLines(sourceRoots) {
        const roots = (sourceRoots || []).map(normPath).filter(Boolean);
        if (roots.length === 0) return 0;
        const key = `diff:${roots.join('\0')}`;
        return memo(key, () => (ctx.hasHead() ? api.getDiffDeletedLines(root, roots) : 0));
      },
      branchAndHead() { return memo('branchAndHead', () => api.branchAndHead(root)); },
    };
    return ctx;
  },
};

module.exports = api;
