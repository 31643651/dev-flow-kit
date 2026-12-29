'use strict';
// init 与 doctor 命令
const fs = require('node:fs');
const path = require('node:path');
const {
  fail, nowIso, ensureDir, readTextIfExists, writeTextAtomic, writeJsonAtomic,
  copyIfMissing, withLock, resolveFromRoot, normPath, toPosix,
} = require('./util.js');
const {
  defaultConfig, normalizeConfig, configPath, tryLoadConfig,
} = require('./config.js');
const ledger = require('./ledger.js');
const sessions = require('./sessions.js');
const git = require('./git.js');
const { parseArgs, printChecks, hasFailure } = require('./args.js');
const { mk } = require('./checks.js');

const KIT_ROOT = path.resolve(__dirname, '..', '..');
const TEMPLATES_DIR = path.join(KIT_ROOT, 'templates');
const BEGIN_MARK = '<!-- dev-flow-kit:begin -->';
const END_MARK = '<!-- dev-flow-kit:end -->';

function findGitHooksDir(root, gitCtx = null) {
  const g = gitCtx || git.createContext(root);
  if (!g.isGitRepo()) return null;
  const res = g.run(['rev-parse', '--git-dir']);
  if (!res.ok) return null;
  let gitDir = res.stdout.trim();
  if (!path.isAbsolute(gitDir)) gitDir = path.resolve(root, gitDir);
  return path.join(gitDir, 'hooks');
}

function installHooks(root, cfg, interpreter, cliPath) {
  const hooksDir = findGitHooksDir(root);
  if (!hooksDir) {
    console.log('警告：当前目录不是 git 仓库，跳过 hooks 安装');
    return false;
  }
  const flowDir = resolveFromRoot(root, cfg.paths.flowDir);
  ensureDir(flowDir);
  const hookSh = path.join(flowDir, 'hook.sh');
  const interpPosix = toPosix(interpreter);
  const cliPosix = toPosix(cliPath);
  const hookShContent = [
    '#!/bin/sh',
    '# dev-flow-kit hook 入口（由 flow init 生成）',
    `exec "${interpPosix}" "${cliPosix}" hook "$1"`,
    '',
  ].join('\n');
  writeTextAtomic(hookSh, hookShContent);
  try { fs.chmodSync(hookSh, 0o755); } catch { /* Windows 忽略 */ }
  ensureDir(hooksDir);
  const hookShPosix = toPosix(hookSh);
  for (const name of ['pre-commit', 'pre-push']) {
    const body = [
      '#!/bin/sh',
      '# dev-flow-kit 自动生成，请勿手改',
      `exec sh "${hookShPosix}" ${name}`,
      '',
    ].join('\n');
    const file = path.join(hooksDir, name);
    writeTextAtomic(file, body);
    try { fs.chmodSync(file, 0o755); } catch { /* Windows 忽略 */ }
    console.log(`已安装 hook：${normPath(path.relative(root, file))}`);
  }
  return true;
}

function mergeAgents(root, mergeAgentsFlag) {
  const snippet = readTextIfExists(path.join(TEMPLATES_DIR, 'AGENTS.snippet.md'));
  if (snippet === null) throw fail('缺少模板 templates/AGENTS.snippet.md');
  const file = path.join(root, 'AGENTS.md');
  const existing = readTextIfExists(file);
  if (existing === null) {
    writeTextAtomic(file, snippet.endsWith('\n') ? snippet : `${snippet}\n`);
    console.log('已创建 AGENTS.md（含 dev-flow-kit 铁律）');
    return;
  }
  const b = existing.indexOf(BEGIN_MARK);
  const e = existing.indexOf(END_MARK);
  if (b >= 0 && e > b) {
    const merged = `${existing.slice(0, b)}${snippet.trimEnd()}${existing.slice(e + END_MARK.length)}`;
    writeTextAtomic(file, merged.endsWith('\n') ? merged : `${merged}\n`);
    console.log('已更新 AGENTS.md 中的 dev-flow-kit 标记块');
    return;
  }
  if (mergeAgentsFlag) {
    const merged = `${existing.replace(/\s+$/, '')}\n\n${snippet}`;
    writeTextAtomic(file, merged.endsWith('\n') ? merged : `${merged}\n`);
    console.log('已向 AGENTS.md 追加 dev-flow-kit 铁律片段');
  } else {
    console.log('警告：AGENTS.md 已存在且无 dev-flow-kit 标记块；如需追加请加 --merge-agents');
  }
}

function cmdInit(root, args) {
  const { opts, pos } = parseArgs(args, {
    booleans: ['merge-agents', 'install-hooks'],
    values: ['lang', 'language'],
  });
  if (pos.length) throw fail(`init 不接受位置参数：${pos.join(' ')}`, 2);
  const langOpt = opts.lang ? opts.lang[opts.lang.length - 1] : (opts.language ? opts.language[opts.language.length - 1] : null);
  if (langOpt !== null && !['node', 'python'].includes(langOpt)) {
    throw fail('--lang 只能是 node 或 python', 2);
  }
  const existingFile = configPath(root);
  let cfg;
  if (fs.existsSync(existingFile)) {
    let raw;
    try {
      raw = JSON.parse(fs.readFileSync(existingFile, 'utf8'));
    } catch (e) {
      throw fail(`现有 flow.config.json 无法解析：${e.message}`, 2);
    }
    try {
      cfg = normalizeConfig(raw);
    } catch (e) {
      throw fail(`现有 flow.config.json 无效：${e.message}`, 2);
    }
    if (langOpt && langOpt !== cfg.language) {
      console.log(`提示：已有 flow.config.json（language=${cfg.language}），保持不变`);
    }
  } else {
    cfg = defaultConfig(langOpt || 'node');
    writeJsonAtomic(existingFile, cfg);
    console.log(`已创建 flow.config.json（language=${cfg.language}）`);
  }

  const specsDir = resolveFromRoot(root, cfg.paths.specsDir);
  const adrDir = resolveFromRoot(root, cfg.paths.adrDir);
  const testsDir = resolveFromRoot(root, cfg.paths.testsDir);
  const contractsDir = resolveFromRoot(root, cfg.paths.contractsDir);
  const goldensDir = resolveFromRoot(root, cfg.paths.goldensDir);
  const flowDir = resolveFromRoot(root, cfg.paths.flowDir);
  for (const dir of [
    specsDir, adrDir, path.join(root, 'docs', 'flow'),
    testsDir, contractsDir, goldensDir, path.join(testsDir, 'helpers'),
    flowDir, path.join(flowDir, 'logs'), path.join(flowDir, 'run'),
  ]) ensureDir(dir);
  ledger.initLedgerDir(root, cfg);

  // 模板只在缺失时复制，不覆盖用户已有文档
  const tpl = (name) => path.join(TEMPLATES_DIR, name);
  copyIfMissing(tpl('specs-readme.md'), path.join(specsDir, 'README.md'));
  copyIfMissing(tpl('spec-template.md'), path.join(specsDir, '_template.md'));
  copyIfMissing(tpl('specs-todo.md'), path.join(specsDir, '_todo.md'));
  copyIfMissing(tpl('adr-readme.md'), path.join(adrDir, 'README.md'));
  copyIfMissing(tpl('adr-template.md'), path.join(adrDir, '_template.md'));
  copyIfMissing(tpl('ui-checklist.md'), path.join(root, 'docs', 'flow', 'UI_CHECKLIST.md'));
  copyIfMissing(tpl('goldens-template.json'), path.join(goldensDir, '_template.json'));
  if (cfg.language === 'python') {
    copyIfMissing(tpl('contract-python.py.example'), path.join(contractsDir, '_template_contract.py.example'));
    copyIfMissing(tpl('managed_subprocess.py'), path.join(testsDir, 'helpers', 'managed_subprocess.py'));
  } else {
    copyIfMissing(tpl('contract-node.test.js.example'), path.join(contractsDir, '_template.contract.test.js.example'));
    copyIfMissing(tpl('safe-spawn.js'), path.join(testsDir, 'helpers', 'safe-spawn.js'));
  }
  const flowGitignore = path.join(flowDir, '.gitignore');
  if (!fs.existsSync(flowGitignore)) {
    writeTextAtomic(flowGitignore, 'logs/\nrun/\nlock\n');
  }

  // 账本初始化与首次渲染
  withLock(flowDir, () => {
    if (!fs.existsSync(ledger.indexPath(root, cfg))) {
      writeJsonAtomic(ledger.indexPath(root, cfg), {
        version: 1, current: null, updatedAt: nowIso(), tasks: [],
      });
    }
    const index = ledger.loadIndex(root, cfg);
    sessions.initSessionsLocked(root, cfg);
    ledger.renderAndWrite(root, cfg, index);
  });

  mergeAgents(root, opts['merge-agents'] === true);

  if (opts['install-hooks'] === true) {
    const cliPath = path.join(__dirname, '..', 'bin', 'flow.js');
    installHooks(root, cfg, process.execPath, cliPath);
  }
  console.log(`初始化完成（language=${cfg.language}，目录 ${root}）`);
  return 0;
}

function cmdDoctor(root, args) {
  if (args.length) throw fail('doctor 不接受参数', 2);
  const loaded = tryLoadConfig(root);
  const cfg = loaded.config;
  const checks = [];
  if (!loaded.exists) checks.push(mk('配置', 'fail', '缺少 flow.config.json（请运行 flow init）'));
  else if (loaded.error) checks.push(mk('配置', 'fail', `配置无效：${loaded.error}`));
  else checks.push(mk('配置', 'pass', `有效（language=${cfg.language}）`));

  const ledgerRes = ledger.validateLedger(root, cfg);
  if (ledgerRes.ok) checks.push(mk('账本结构', 'pass', `有效（活跃任务 ${ledgerRes.activeTasks.length} 个）`));
  else checks.push(mk('账本结构', 'fail', `发现 ${ledgerRes.errors.length} 个问题`, ledgerRes.errors));

  const sres = sessions.readSessionsSafe(root, cfg);
  if (!sres.exists) {
    checks.push(mk('会话一致性', 'fail', '缺少 .flow/sessions.json（请运行 flow init 或 flow migrate 初始化会话）'));
  } else if (sres.error) {
    checks.push(mk('会话一致性', 'fail', '发现 1 个问题', [sres.error]));
  } else {
    const validated = sessions.validateSessions(root, cfg, ledgerRes, sres.data);
    if (validated.errors.length) {
      checks.push(mk('会话一致性', 'fail', `发现 ${validated.errors.length} 个问题`, validated.errors));
    } else {
      const list = sres.data.sessions || [];
      const active = list.filter((s) => s && s.status === 'active').length;
      checks.push(mk('会话一致性', 'pass', `有效（会话 ${list.length} 个，活跃 ${active} 个）`));
    }
  }

  if (ledgerRes.index) {
    let currentTask = null;
    if (ledgerRes.index.current) {
      const hit = ledgerRes.activeTasks.find((x) => x.task && x.task.id === ledgerRes.index.current);
      currentTask = hit ? hit.task : null;
    }
    const render = require('./render.js');
    const expected = render.renderCurrentTask(currentTask);
    const existing = readTextIfExists(ledger.currentTaskPath(root, cfg));
    if (existing === null) checks.push(mk('渲染一致性', 'fail', `缺少 ${cfg.paths.currentTaskFile}`));
    else if (existing !== expected) checks.push(mk('渲染一致性', 'fail', `${cfg.paths.currentTaskFile} 与账本不一致`));
    else checks.push(mk('渲染一致性', 'pass', '渲染一致'));
  } else {
    checks.push(mk('渲染一致性', 'skip', '账本不可用，跳过渲染校验'));
  }

  const agents = readTextIfExists(path.join(root, 'AGENTS.md'));
  if (agents === null || !agents.includes(BEGIN_MARK) || !agents.includes(END_MARK)) {
    checks.push(mk('AGENTS 标记', 'fail', 'AGENTS.md 缺少 dev-flow-kit 标记块（运行 flow init --merge-agents）'));
  } else {
    checks.push(mk('AGENTS 标记', 'pass', '标记块存在'));
  }

  const gitCtx = git.createContext(root);
  if (!gitCtx.isGitRepo()) {
    checks.push(mk('git hooks', 'warn', '非 git 仓库，跳过 hooks 检查'));
  } else {
    const hooksDir = findGitHooksDir(root, gitCtx);
    const ok = hooksDir
      && readTextIfExists(path.join(hooksDir, 'pre-commit'))?.includes('dev-flow-kit')
      && readTextIfExists(path.join(hooksDir, 'pre-push'))?.includes('dev-flow-kit');
    checks.push(ok
      ? mk('git hooks', 'pass', 'pre-commit 与 pre-push 已安装')
      : mk('git hooks', 'warn', 'hooks 未完整安装（可运行 flow init --install-hooks）'));
  }
  printChecks('dev-flow-kit doctor', checks);
  return hasFailure(checks) ? 1 : 0;
}

module.exports = { cmdInit, cmdDoctor, installHooks, findGitHooksDir, KIT_ROOT, TEMPLATES_DIR };
