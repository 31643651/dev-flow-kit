'use strict';
// dev-flow-kit 通用工具：路径、原子写入、文件锁、错误类型
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');

// 创建带退出码的错误（CLI 顶层按 exitCode 返回）
function fail(message, exitCode = 1) {
  const err = new Error(message);
  err.exitCode = exitCode;
  return err;
}

function nowIso() {
  return new Date().toISOString();
}

function todayStr() {
  return nowIso().slice(0, 10);
}

function dateUtcMs(value) {
  const [y, m, d] = value.split('-').map(Number);
  const dt = new Date(0);
  dt.setUTCHours(0, 0, 0, 0);
  dt.setUTCFullYear(y, m - 1, d);
  return dt.getTime();
}

function isDateStr(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [y, m, d] = value.split('-').map(Number);
  if (y < 1 || m < 1 || m > 12 || d < 1 || d > 31) return false;
  const dt = new Date(0);
  dt.setUTCHours(0, 0, 0, 0);
  dt.setUTCFullYear(y, m - 1, d);
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

function daysBetween(dateStr, today = todayStr()) {
  const a = dateUtcMs(dateStr);
  const b = dateUtcMs(today);
  return Math.floor((b - a) / 86400000);
}

function ensureDir(dir) {
  fs.mkdirSync(dir, { recursive: true });
}

function readTextIfExists(file) {
  try {
    return fs.readFileSync(file, 'utf8');
  } catch (e) {
    if (e && e.code === 'ENOENT') return null;
    throw e;
  }
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function writeTextAtomic(file, content) {
  ensureDir(path.dirname(file));
  const tmp = path.join(path.dirname(file), `.tmp-${process.pid}-${crypto.randomBytes(4).toString('hex')}`);
  fs.writeFileSync(tmp, content, 'utf8');
  try {
    fs.renameSync(tmp, file);
  } catch (e) {
    try { fs.unlinkSync(tmp); } catch { /* 忽略清理失败 */ }
    throw e;
  }
}

function writeJsonAtomic(file, obj) {
  writeTextAtomic(file, `${JSON.stringify(obj, null, 2)}\n`);
}

function copyIfMissing(src, dest) {
  ensureDir(path.dirname(dest));
  if (!fs.existsSync(dest)) {
    fs.copyFileSync(src, dest);
    return true;
  }
  return false;
}

function toPosix(p) {
  return String(p).replace(/\\/g, '/');
}

function normPath(p) {
  return toPosix(p).replace(/^\.\//, '').replace(/\/+$/, '');
}

// 路径段边界的前缀重叠判断（src/a 只匹配 src/a 与 src/a/...）
function pathOverlap(a, b) {
  const na = normPath(a);
  const nb = normPath(b);
  if (!na || !nb) return false;
  if (na === nb) return true;
  return na.startsWith(`${nb}/`) || nb.startsWith(`${na}/`);
}

const GLOB_CACHE_LIMIT = 256;
const globCache = new Map();

function globToRegExp(glob) {
  const g = normPath(glob);
  const cached = globCache.get(g);
  if (cached) return cached;
  let out = '^';
  for (let i = 0; i < g.length; i++) {
    const c = g[i];
    if (c === '*') {
      if (g[i + 1] === '*') {
        i++;
        if (g[i + 1] === '/') {
          i++;
          out += '(?:.*/)?';
        } else {
          out += '.*';
        }
      } else {
        out += '[^/]*';
      }
    } else if (c === '?') {
      out += '[^/]';
    } else if ('.+^${}()|[]\\'.includes(c)) {
      out += `\\${c}`;
    } else {
      out += c;
    }
  }
  out += '$';
  const re = new RegExp(out);
  if (globCache.size >= GLOB_CACHE_LIMIT) globCache.clear();
  globCache.set(g, re);
  return re;
}

function sleepSync(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

// 独占创建 .flow/lock；超过 staleMs 的旧锁视为失效
function acquireLock(flowDir, timeoutMs = 5000, staleMs = 30000) {
  ensureDir(flowDir);
  const lockFile = path.join(flowDir, 'lock');
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    try {
      const fd = fs.openSync(lockFile, 'wx');
      fs.writeSync(fd, JSON.stringify({ pid: process.pid, at: new Date().toISOString() }));
      fs.closeSync(fd);
      return lockFile;
    } catch (e) {
      if (!e || e.code !== 'EEXIST') throw e;
      try {
        const st = fs.statSync(lockFile);
        if (Date.now() - st.mtimeMs > staleMs) {
          fs.unlinkSync(lockFile);
          continue;
        }
      } catch {
        continue;
      }
      if (Date.now() > deadline) throw fail(`获取文件锁超时：${lockFile}`);
      sleepSync(50);
    }
  }
}

function releaseLock(lockFile) {
  try { fs.unlinkSync(lockFile); } catch { /* 忽略 */ }
}

function withLock(flowDir, fn) {
  const lockFile = acquireLock(flowDir);
  try {
    return fn();
  } finally {
    releaseLock(lockFile);
  }
}

function resolveFromRoot(root, p) {
  return path.isAbsolute(p) ? p : path.resolve(root, p);
}

module.exports = {
  fail, nowIso, todayStr, isDateStr, daysBetween,
  ensureDir, readTextIfExists, readJson, writeTextAtomic, writeJsonAtomic, copyIfMissing,
  toPosix, normPath, pathOverlap, globToRegExp,
  acquireLock, releaseLock, withLock, resolveFromRoot,
};
