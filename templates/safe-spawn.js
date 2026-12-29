'use strict';
// 测试辅助模板：启动子进程并登记，退出时统一终止进程树，避免残留。
const { spawn, spawnSync } = require('node:child_process');

const registry = new Set();

function killTree(pid) {
  if (!pid) return;
  if (process.platform === 'win32') {
    spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true });
    return;
  }
  try { process.kill(-pid, 'SIGKILL'); } catch { /* 忽略 */ }
  try { process.kill(pid, 'SIGKILL'); } catch { /* 忽略 */ }
}

function safeSpawn(command, args = [], options = {}) {
  const child = spawn(command, args, { stdio: 'pipe', windowsHide: true, ...options });
  registry.add(child);
  const cleanup = () => registry.delete(child);
  child.once('exit', cleanup);
  child.once('error', cleanup);
  child.once('close', cleanup);
  return child;
}

function cleanupAll() {
  for (const child of Array.from(registry)) {
    if (child.pid) killTree(child.pid);
    registry.delete(child);
  }
}

process.once('exit', cleanupAll);

module.exports = { safeSpawn, cleanupAll, killTree };
