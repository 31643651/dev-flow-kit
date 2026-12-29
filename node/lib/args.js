'use strict';
// 轻量参数解析与检查结果打印
const { fail } = require('./util.js');

// 提取全局 --session 选项；-- 之后原样保留，不解析为会话选项
function extractSessionOption(argv) {
  const out = [];
  let cliSession = null;
  let passthrough = false;
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (passthrough) { out.push(a); continue; }
    if (a === '--') { passthrough = true; out.push(a); continue; }
    if (a === '--session') {
      if (i + 1 >= argv.length) throw fail('选项 --session 缺少参数', 2);
      cliSession = argv[++i];
      continue;
    }
    if (a.startsWith('--session=')) {
      cliSession = a.slice('--session='.length);
      continue;
    }
    out.push(a);
  }
  if (cliSession !== null && cliSession.trim() === '') throw fail('选项 --session 缺少参数', 2);
  return { cliSession, args: out };
}

// booleans: 布尔开关名数组；values: 可重复取值选项名数组
function parseArgs(args, { booleans = [], values = [] } = {}) {
  const opts = {};
  const pos = [];
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === '--') {
      pos.push(...args.slice(i + 1));
      break;
    }
    if (a.startsWith('--')) {
      const eq = a.indexOf('=');
      const name = eq >= 0 ? a.slice(2, eq) : a.slice(2);
      let val = eq >= 0 ? a.slice(eq + 1) : null;
      if (booleans.includes(name)) {
        if (val !== null) throw fail(`选项 --${name} 不接受参数`, 2);
        opts[name] = true;
      } else if (values.includes(name)) {
        if (val === null) {
          if (i + 1 >= args.length) throw fail(`选项 --${name} 缺少参数`, 2);
          val = args[++i];
        }
        if (!Array.isArray(opts[name])) opts[name] = [];
        opts[name].push(val);
      } else {
        throw fail(`未知选项 --${name}`, 2);
      }
    } else {
      pos.push(a);
    }
  }
  return { opts, pos };
}

function lastValue(values) {
  if (!Array.isArray(values) || values.length === 0) return undefined;
  return values[values.length - 1];
}

const STATUS_LABEL = { pass: '通过', warn: '警告', fail: '失败', skip: '跳过' };

function printChecks(title, checks) {
  console.log(title);
  const counts = { pass: 0, warn: 0, fail: 0, skip: 0 };
  for (const ck of checks) {
    counts[ck.status] = (counts[ck.status] || 0) + 1;
    console.log(`[${STATUS_LABEL[ck.status] || ck.status}] ${ck.name}: ${ck.message}`);
    for (const line of ck.lines || []) console.log(`  - ${line}`);
  }
  console.log(`校验结果：通过 ${counts.pass}，警告 ${counts.warn}，失败 ${counts.fail}，跳过 ${counts.skip}`);
  return counts;
}

function hasFailure(checks) {
  return checks.some((ck) => ck.status === 'fail');
}

module.exports = { extractSessionOption, parseArgs, lastValue, printChecks, hasFailure };
