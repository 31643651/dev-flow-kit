'use strict';
// 进程治理：PID 存活判断、进程树终止、后台注册表
const fs = require('node:fs');
const path = require('node:path');
const { spawn, spawnSync } = require('node:child_process');
const crypto = require('node:crypto');
const { ensureDir, nowIso, readJson, writeJsonAtomic, normPath, fail } = require('./util.js');

function flowDirAbs(root, cfg) { return path.resolve(root, cfg.paths.flowDir); }
function runDirAbs(root, cfg) { return path.join(flowDirAbs(root, cfg), 'run'); }
function logsDirAbs(root, cfg) { return path.join(flowDirAbs(root, cfg), 'logs'); }
function registryFile(root, cfg, id) { return path.join(runDirAbs(root, cfg), `${id}.json`); }

function newRunId() {
  return `r-${Date.now()}-${crypto.randomBytes(3).toString('hex')}`;
}

function isPidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return Boolean(e && e.code === 'EPERM');
  }
}

// 终止整个进程树：Windows 用 taskkill /T /F，POSIX 用进程组
function killTree(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return;
  if (process.platform === 'win32') {
    spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], {
      windowsHide: true,
      stdio: 'ignore',
    });
    return;
  }
  try { process.kill(-pid, 'SIGKILL'); } catch { /* 忽略 */ }
  try { process.kill(pid, 'SIGKILL'); } catch { /* 忽略 */ }
}

// 读取注册表；cleanDead=true 时清理已结束条目
function listRegistry(root, cfg, { cleanDead = true } = {}) {
  const dir = runDirAbs(root, cfg);
  const alive = [];
  const removed = [];
  const invalid = [];
  if (!fs.existsSync(dir)) return { alive, removed, invalid };
  for (const name of fs.readdirSync(dir).sort()) {
    if (!name.endsWith('.json')) continue;
    const file = path.join(dir, name);
    let entry;
    try {
      entry = readJson(file);
    } catch {
      invalid.push(name);
      continue;
    }
    if (!entry || !Number.isInteger(entry.pid) || !entry.id) {
      invalid.push(name);
      continue;
    }
    if (isPidAlive(entry.pid)) {
      alive.push(entry);
    } else if (cleanDead) {
      try { fs.unlinkSync(file); } catch { /* 忽略 */ }
      removed.push(entry.id || name);
    }
  }
  return { alive, removed, invalid };
}

function runForeground(root, cmd, timeoutSec) {
  return new Promise((resolve) => {
    let child;
    let settled = false;
    let timedOut = false;
    let timer = null;
    let killTimer = null;
    const finish = (code) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      if (killTimer) clearTimeout(killTimer);
      resolve(code);
    };
    try {
      child = spawn(cmd[0], cmd.slice(1), {
        cwd: root,
        stdio: 'inherit',
        windowsHide: true,
        detached: process.platform !== 'win32',
      });
    } catch (e) {
      process.stderr.write(`命令启动失败：${e.message}\n`);
      resolve(127);
      return;
    }
    child.once('error', (err) => {
      if (!timedOut) process.stderr.write(`命令启动失败：${err.message}\n`);
      finish(127);
    });
    child.once('close', (code) => {
      if (timedOut) finish(124);
      else finish(code === null ? 1 : code);
    });
    const ms = Math.max(1, Number(timeoutSec)) * 1000;
    timer = setTimeout(() => {
      timedOut = true;
      process.stderr.write(`命令超时（${timeoutSec} 秒），正在终止进程树：pid=${child.pid}\n`);
      if (child.pid) killTree(child.pid);
      killTimer = setTimeout(() => finish(124), 2000);
    }, ms);
  });
}

async function runBackground(root, cfg, cmd, id = newRunId()) {
  const logsDir = logsDirAbs(root, cfg);
  ensureDir(logsDir);
  ensureDir(runDirAbs(root, cfg));
  const logFile = path.join(logsDir, `${id}.log`);
  const fd = fs.openSync(logFile, 'a');
  let child;
  try {
    child = spawn(cmd[0], cmd.slice(1), {
      cwd: root,
      detached: true,
      stdio: ['ignore', fd, fd],
      windowsHide: true,
    });
    await new Promise((resolve, reject) => {
      const onSpawn = () => { cleanup(); resolve(); };
      const onError = (err) => { cleanup(); reject(err); };
      const cleanup = () => {
        child.removeListener('spawn', onSpawn);
        child.removeListener('error', onError);
      };
      child.once('spawn', onSpawn);
      child.once('error', onError);
    });
  } catch (e) {
    fs.closeSync(fd);
    throw fail(`后台命令启动失败：${e.message}`, 127);
  }
  fs.closeSync(fd);
  child.unref();
  const entry = {
    id,
    cmd,
    pid: child.pid,
    startedAt: nowIso(),
    log: normPath(path.relative(root, logFile)),
  };
  writeJsonAtomic(registryFile(root, cfg, id), entry);
  return entry;
}

function stopRun(root, cfg, id) {
  if (!/^[A-Za-z0-9._-]+$/.test(String(id)) || id === '.' || id === '..') {
    throw fail(`非法的 runId：${id}`, 2);
  }
  const file = registryFile(root, cfg, id);
  if (!fs.existsSync(file)) throw fail(`未找到后台进程：${id}`);
  let entry;
  try {
    entry = readJson(file);
  } catch (e) {
    throw fail(`进程注册表解析失败：${e.message}`);
  }
  if (!entry || !Number.isInteger(entry.pid)) throw fail(`进程注册表格式无效：${id}`);
  const wasAlive = isPidAlive(entry.pid);
  if (wasAlive) killTree(entry.pid);
  try { fs.unlinkSync(file); } catch { /* 忽略 */ }
  return { id, pid: entry.pid, wasAlive };
}

module.exports = {
  flowDirAbs, runDirAbs, logsDirAbs, registryFile, newRunId,
  isPidAlive, killTree, listRegistry, runForeground, runBackground, stopRun,
};
