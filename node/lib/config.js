'use strict';
// 配置加载、默认值与结构校验
const fs = require('node:fs');
const path = require('node:path');
const { fail, isDateStr } = require('./util.js');

function defaultConfig(lang = 'node') {
  const isPy = lang === 'python';
  return {
    version: 1,
    language: isPy ? 'python' : 'node',
    paths: {
      tasksDir: 'tasks',
      currentTaskFile: 'CURRENT_TASK.md',
      specsDir: 'docs/specs',
      adrDir: 'docs/adr',
      testsDir: isPy ? 'tests' : 'test',
      contractsDir: isPy ? 'tests/contracts' : 'test/contracts',
      goldensDir: isPy ? 'tests/contracts/goldens' : 'test/contracts/goldens',
      flowDir: '.flow',
      requirementsFile: 'docs/flow/requirements.md',
      sourceRoots: ['src'],
    },
    commands: {
      test: isPy
        ? ['{python}', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py']
        : ['{node}', '--test'],
      fastTest: [],
      uiCheck: [],
    },
    docsMap: [],
    checks: [],
    intentMap: {},
    scope: {
      allowPaths: ['docs/', 'README.md', 'AGENTS.md', 'CHANGELOG.md', 'flow.config.json'],
    },
    behavior: { deletionThreshold: 10 },
    archive: { afterDays: 7 },
    ledger: { intentRequiredSince: '2026-10-05' },
    audit: { staleDays: 30, sharedExceptions: ['common', 'shared', 'utils', 'lib'] },
    hooks: { allowLedgerOnly: false },
    run: { defaultTimeout: 60 },
  };
}

function isPlainObject(v) {
  return v !== null && typeof v === 'object' && !Array.isArray(v);
}

function checkStringArray(value, label) {
  if (!Array.isArray(value) || value.some((x) => typeof x !== 'string')) {
    throw new Error(`${label} 必须是字符串数组`);
  }
}

function normalizeConfig(raw) {
  if (!isPlainObject(raw)) throw new Error('配置根必须是 JSON 对象');
  if (raw.version !== undefined && raw.version !== 1) throw new Error('version 必须为 1');
  const language = raw.language === undefined ? 'node' : raw.language;
  if (language !== 'node' && language !== 'python') throw new Error('language 只能是 node 或 python');
  const cfg = defaultConfig(language);

  if (raw.paths !== undefined) {
    if (!isPlainObject(raw.paths)) throw new Error('paths 必须是对象');
    for (const key of Object.keys(cfg.paths)) {
      if (raw.paths[key] === undefined) continue;
      if (key === 'sourceRoots') {
        checkStringArray(raw.paths[key], 'paths.sourceRoots');
        cfg.paths[key] = raw.paths[key].slice();
      } else {
        if (typeof raw.paths[key] !== 'string' || !raw.paths[key].trim()) throw new Error(`paths.${key} 必须是非空字符串`);
        cfg.paths[key] = raw.paths[key];
      }
    }
  }

  if (raw.commands !== undefined) {
    if (!isPlainObject(raw.commands)) throw new Error('commands 必须是对象');
    for (const key of ['test', 'fastTest', 'uiCheck']) {
      if (raw.commands[key] === undefined) continue;
      checkStringArray(raw.commands[key], `commands.${key}`);
      cfg.commands[key] = raw.commands[key].slice();
    }
  }

  if (raw.docsMap !== undefined) {
    if (!Array.isArray(raw.docsMap)) throw new Error('docsMap 必须是数组');
    cfg.docsMap = raw.docsMap.map((rule, idx) => {
      if (!isPlainObject(rule) || typeof rule.match !== 'string' || !rule.match.trim()) {
        throw new Error(`docsMap[${idx}].match 必须是非空字符串`);
      }
      const out = { match: rule.match, requireChanged: [], requiredDocs: [] };
      if (rule.requireChanged !== undefined) {
        checkStringArray(rule.requireChanged, `docsMap[${idx}].requireChanged`);
        out.requireChanged = rule.requireChanged.slice();
      }
      if (rule.requiredDocs !== undefined) {
        checkStringArray(rule.requiredDocs, `docsMap[${idx}].requiredDocs`);
        out.requiredDocs = rule.requiredDocs.slice();
      }
      return out;
    });
  }

  if (raw.checks !== undefined) {
    if (!Array.isArray(raw.checks)) throw new Error('checks 必须是数组');
    cfg.checks = raw.checks.map((item, idx) => {
      if (!isPlainObject(item) || typeof item.name !== 'string' || !item.name.trim()) {
        throw new Error(`checks[${idx}].name 必须是非空字符串`);
      }
      if (!Array.isArray(item.command) || item.command.length === 0 || item.command.some((x) => typeof x !== 'string')) {
        throw new Error(`checks[${idx}].command 必须是非空字符串数组`);
      }
      const out = { name: item.name, command: item.command.slice() };
      if (item.fast !== undefined) {
        if (typeof item.fast !== 'boolean') throw new Error(`checks[${idx}].fast 必须是布尔值`);
        out.fast = item.fast;
      }
      return out;
    });
  }

  if (raw.intentMap !== undefined) {
    if (!isPlainObject(raw.intentMap)) throw new Error('intentMap 必须是对象');
    for (const [topic, prefixes] of Object.entries(raw.intentMap)) {
      checkStringArray(prefixes, `intentMap.${topic}`);
      cfg.intentMap[topic] = prefixes.slice();
    }
  }

  if (raw.scope !== undefined) {
    if (!isPlainObject(raw.scope)) throw new Error('scope 必须是对象');
    if (raw.scope.allowPaths !== undefined) {
      checkStringArray(raw.scope.allowPaths, 'scope.allowPaths');
      cfg.scope.allowPaths = raw.scope.allowPaths.slice();
    }
  }

  if (raw.behavior !== undefined) {
    if (!isPlainObject(raw.behavior)) throw new Error('behavior 必须是对象');
    if (raw.behavior.deletionThreshold !== undefined) {
      const n = raw.behavior.deletionThreshold;
      if (typeof n !== 'number' || !Number.isFinite(n) || n < 0) throw new Error('behavior.deletionThreshold 必须是非负数字');
      cfg.behavior.deletionThreshold = n;
    }
  }

  if (raw.archive !== undefined) {
    if (!isPlainObject(raw.archive)) throw new Error('archive 必须是对象');
    if (raw.archive.afterDays !== undefined) {
      const n = raw.archive.afterDays;
      if (typeof n !== 'number' || !Number.isFinite(n) || n < 0) throw new Error('archive.afterDays 必须是非负数字');
      cfg.archive.afterDays = n;
    }
  }

  if (raw.ledger !== undefined) {
    if (!isPlainObject(raw.ledger)) throw new Error('ledger 必须是对象');
    if (raw.ledger.intentRequiredSince !== undefined) {
      if (!isDateStr(raw.ledger.intentRequiredSince)) throw new Error('ledger.intentRequiredSince 必须是 YYYY-MM-DD');
      cfg.ledger.intentRequiredSince = raw.ledger.intentRequiredSince;
    }
  }

  if (raw.audit !== undefined) {
    if (!isPlainObject(raw.audit)) throw new Error('audit 必须是对象');
    if (raw.audit.staleDays !== undefined) {
      const n = raw.audit.staleDays;
      if (typeof n !== 'number' || !Number.isFinite(n) || n < 0) throw new Error('audit.staleDays 必须是非负数字');
      cfg.audit.staleDays = n;
    }
    if (raw.audit.sharedExceptions !== undefined) {
      checkStringArray(raw.audit.sharedExceptions, 'audit.sharedExceptions');
      cfg.audit.sharedExceptions = raw.audit.sharedExceptions.slice();
    }
  }

  if (raw.hooks !== undefined) {
    if (!isPlainObject(raw.hooks)) throw new Error('hooks 必须是对象');
    if (raw.hooks.allowLedgerOnly !== undefined) {
      if (typeof raw.hooks.allowLedgerOnly !== 'boolean') throw new Error('hooks.allowLedgerOnly 必须是布尔值');
      cfg.hooks.allowLedgerOnly = raw.hooks.allowLedgerOnly;
    }
  }

  if (raw.run !== undefined) {
    if (!isPlainObject(raw.run)) throw new Error('run 必须是对象');
    if (raw.run.defaultTimeout !== undefined) {
      const n = raw.run.defaultTimeout;
      if (typeof n !== 'number' || !Number.isFinite(n) || n <= 0) throw new Error('run.defaultTimeout 必须是正数');
      cfg.run.defaultTimeout = n;
    }
  }

  return cfg;
}

function configPath(root) {
  return path.join(root, 'flow.config.json');
}

// 严格加载：缺失或非法直接抛出 exitCode=2 错误
function loadConfig(root) {
  const file = configPath(root);
  if (!fs.existsSync(file)) throw fail('未找到 flow.config.json，请先运行 flow init', 2);
  let raw;
  try {
    raw = JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch (e) {
    throw fail(`flow.config.json 解析失败：${e.message}`, 2);
  }
  try {
    return normalizeConfig(raw);
  } catch (e) {
    throw fail(`flow.config.json 无效：${e.message}`, 2);
  }
}

// 容错加载：供 start/doctor/run 在配置缺失或损坏时降级使用默认值
function tryLoadConfig(root) {
  const file = configPath(root);
  if (!fs.existsSync(file)) {
    return { config: defaultConfig('node'), exists: false, error: '未找到 flow.config.json' };
  }
  try {
    const raw = JSON.parse(fs.readFileSync(file, 'utf8'));
    return { config: normalizeConfig(raw), exists: true, error: null };
  } catch (e) {
    return { config: defaultConfig('node'), exists: true, error: e.message };
  }
}

module.exports = { defaultConfig, normalizeConfig, configPath, loadConfig, tryLoadConfig };
