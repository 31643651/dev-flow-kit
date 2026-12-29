'use strict';
// 自测辅助：临时项目、CLI 调用、git 夹具与配置改写
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const KIT_ROOT = path.resolve(__dirname, '..', '..');
const NODE_CLI = path.join(KIT_ROOT, 'node', 'bin', 'flow.js');
const PY_CLI = path.join(KIT_ROOT, 'python', 'flow.py');
const FIXTURES = path.join(KIT_ROOT, 'fixtures');
const SELFTEST_ROOT = path.join(KIT_ROOT, '.flow-selftest');

function findPython() {
  if (process.env.FLOW_PYTHON) return process.env.FLOW_PYTHON;
  const candidates = process.platform === 'win32' ? ['py', 'python', 'python3'] : ['python3', 'python'];
  for (const cand of candidates) {
    const res = spawnSync(cand, ['--version'], { encoding: 'utf8', windowsHide: true });
    if (!res.error && res.status === 0) return cand;
  }
  return candidates[0];
}

const PYTHON = findPython();

function tempDir(prefix = 'case') {
  const base = path.join(SELFTEST_ROOT, 'node');
  fs.mkdirSync(base, { recursive: true });
  return fs.mkdtempSync(path.join(base, `${prefix}-`));
}

function cleanup(dir) {
  try { fs.rmSync(dir, { recursive: true, force: true }); } catch { /* 忽略清理失败 */ }
}

function runCli(kind, cwd, args, opts = {}) {
  const pythonPath = opts.pythonPath || PYTHON;
  const env = {
    ...process.env,
    FLOW_PYTHON: pythonPath,
    FLOW_NODE: process.execPath,
    PYTHONDONTWRITEBYTECODE: '1',
    PYTHONUTF8: '1',
    GIT_CEILING_DIRECTORIES: SELFTEST_ROOT,
    ...(opts.env || {}),
  };
  const bin = kind === 'node' ? process.execPath : pythonPath;
  const script = kind === 'node' ? NODE_CLI : PY_CLI;
  const res = spawnSync(bin, [script, ...args], {
    cwd,
    encoding: 'utf8',
    windowsHide: true,
    timeout: opts.timeout || 30000,
    env,
    maxBuffer: 20 * 1024 * 1024,
  });
  return {
    status: res.status === null ? 1 : res.status,
    stdout: res.stdout || '',
    stderr: res.stderr || '',
    output: `${res.stdout || ''}${res.stderr || ''}`,
    error: res.error || null,
  };
}

function git(cwd, args, opts = {}) {
  const env = {
    ...process.env,
    GIT_AUTHOR_NAME: 'Test',
    GIT_AUTHOR_EMAIL: 'test@example.com',
    GIT_COMMITTER_NAME: 'Test',
    GIT_COMMITTER_EMAIL: 'test@example.com',
    ...(opts.date ? { GIT_AUTHOR_DATE: opts.date, GIT_COMMITTER_DATE: opts.date } : {}),
    ...(opts.env || {}),
  };
  const res = spawnSync('git', [
    '-c', 'user.name=Test', '-c', 'user.email=test@example.com',
    '-c', 'commit.gpgsign=false', '-c', 'core.autocrlf=false',
    ...args,
  ], { cwd, encoding: 'utf8', windowsHide: true, env });
  if (res.status !== 0 && !opts.allowFail) {
    throw new Error(`git ${args.join(' ')} 失败：\n${res.stdout || ''}${res.stderr || ''}`);
  }
  return { status: res.status, stdout: res.stdout || '', stderr: res.stderr || '' };
}

function initGit(dir) {
  git(dir, ['init', '-q']);
}

function commitAll(dir, message, opts = {}) {
  git(dir, ['add', '-A']);
  git(dir, ['commit', '-q', '-m', message], opts);
}

function readText(file) {
  return fs.readFileSync(file, 'utf8');
}

function writeText(file, content) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, content, 'utf8');
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function writeJson(file, value) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, `${JSON.stringify(value, null, 2)}\n`, 'utf8');
}

function updateConfig(dir, mutate) {
  const file = path.join(dir, 'flow.config.json');
  const cfg = readJson(file);
  mutate(cfg);
  writeJson(file, cfg);
  return cfg;
}

function initProject(kind, opts = {}) {
  const dir = tempDir(opts.prefix || 'proj');
  if (opts.git !== false) initGit(dir);
  const lang = opts.lang || (kind === 'python' ? 'python' : 'node');
  const res = runCli(kind, dir, ['init', '--lang', lang]);
  if (res.status !== 0) throw new Error(`init 失败：${res.output}`);
  return dir;
}

function passingCommand(lang) {
  return lang === 'python'
    ? ['{python}', '-c', 'import sys; sys.exit(0)']
    : ['{node}', '-e', 'process.exit(0)'];
}

function failingCommand(lang) {
  return lang === 'python'
    ? ['{python}', '-c', 'import sys; sys.exit(1)']
    : ['{node}', '-e', 'process.exit(1)'];
}

function contractRel(lang, topic = 'demo') {
  return lang === 'python'
    ? `tests/contracts/test_${topic}_contract.py`
    : `test/contracts/${topic}.contract.test.js`;
}

function sourceRel(lang, topic = 'demo') {
  return lang === 'python' ? `src/${topic}.py` : `src/${topic}.js`;
}

function goldensRel(lang, topic = 'demo') {
  return lang === 'python'
    ? `tests/contracts/goldens/${topic}.json`
    : `test/contracts/goldens/${topic}.json`;
}

function specRel(topic = 'demo') {
  return `docs/specs/${topic}.md`;
}

function defaultSource(lang) {
  return lang === 'python'
    ? 'def keep():\n    return 1\n\n\ndef removable():\n    return 2\n\n\ntail = 3\n'
    : 'function keep() {\n  return 1;\n}\n\nfunction removable() {\n  return 2;\n}\n\nconst tail = 3;\n';
}

function baselineProject(kind, opts = {}) {
  const lang = opts.lang || (kind === 'python' ? 'python' : 'node');
  const dir = tempDir(opts.prefix || 'base');
  initGit(dir);
  const initArgs = ['init', '--lang', lang, '--merge-agents'];
  if (opts.installHooks) initArgs.push('--install-hooks');
  const res = runCli(kind, dir, initArgs);
  if (res.status !== 0) throw new Error(`baseline init 失败：${res.output}`);
  updateConfig(dir, (cfg) => {
    cfg.commands.test = opts.testCommand || passingCommand(lang);
    cfg.commands.fastTest = opts.fastTestCommand || [];
    cfg.commands.uiCheck = opts.uiCommand || [];
    cfg.checks = opts.checks || [];
    cfg.docsMap = opts.docsMap || [];
    if (opts.mutateConfig) opts.mutateConfig(cfg);
  });
  writeText(path.join(dir, specRel('demo')), '# 示例主题\n\n当前行为摘要。\n');
  writeText(path.join(dir, 'docs/specs/demo.history.md'), '# 历史\n\n## 2026-10-01 初始\n\n- 建立。\n');
  writeText(path.join(dir, contractRel(lang, 'demo')), lang === 'python' ? '# 契约占位\n' : '// 契约占位\n');
  writeText(path.join(dir, sourceRel(lang, 'demo')), opts.sourceContent || defaultSource(lang));
  if (opts.beforeCommit) opts.beforeCommit(dir);
  commitAll(dir, 'baseline');
  return dir;
}

function resetProject(dir) {
  git(dir, ['reset', '--hard', 'HEAD']);
  git(dir, ['clean', '-fd']);
}

function pidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return Boolean(e && e.code === 'EPERM');
  }
}

function killPid(pid) {
  if (!pid) return;
  if (process.platform === 'win32') {
    spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], { stdio: 'ignore', windowsHide: true });
    return;
  }
  try { process.kill(pid, 'SIGKILL'); } catch { /* 忽略 */ }
}

function waitFor(predicate, timeoutMs = 5000, intervalMs = 50) {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    if (predicate()) return true;
    if (Date.now() >= deadline) return false;
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, intervalMs);
  }
}

module.exports = {
  KIT_ROOT, NODE_CLI, PY_CLI, FIXTURES, SELFTEST_ROOT, PYTHON,
  tempDir, cleanup, runCli, git, initGit, commitAll,
  readText, writeText, readJson, writeJson, updateConfig, initProject,
  passingCommand, failingCommand,
  contractRel, sourceRel, goldensRel, specRel, defaultSource,
  baselineProject, resetProject, pidAlive, killPid, waitFor,
};
