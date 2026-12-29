'use strict';
// dev-flow-kit Node CLI 总调度
const { fail } = require('./util.js');
const { extractSessionOption } = require('./args.js');
const { cmdInit, cmdDoctor } = require('./cmd-init.js');
const { cmdTask, cmdStep, cmdNewAdr } = require('./cmd-task.js');
const { cmdStart } = require('./cmd-start.js');
const { cmdAudit } = require('./cmd-audit.js');
const { cmdMigrate } = require('./cmd-migrate.js');
const { cmdVerify, cmdFinish, cmdHook, cmdRun } = require('./cmd-gate.js');
const { cmdSession } = require('./cmd-session.js');
const { isValidSessionId } = require('./sessions.js');

const SESSION_COMMANDS = new Set(['start', 'task', 'step', 'finish', 'verify', 'session']);

function usage() {
  return [
    'dev-flow-kit（Node 版）1.2.0',
    '',
    '用法：node <kit>/node/bin/flow.js <命令> [参数...]',
    '全局选项：--session <id>（或环境变量 FLOW_SESSION）选择会话，默认 default',
    '',
    '命令：',
    '  init [--lang node|python] [--merge-agents] [--install-hooks]  初始化项目',
    '  doctor                                           自检环境、配置、账本、渲染、AGENTS、hooks',
    '  start [--recover] <原始需求>                     会话开场（强制记录原始需求并重建上下文）',
    '  session new [--id <id>] | list [--all] | show <id> | claim <任务id> | close <id> [--force]  会话管理',
    '  task add ... | list | render | done <id> | archive [--days N] [--all]',
    '  step <id> <序号> <done|todo>                     更新步骤状态（1 起始）',
    '  finish                                           收工门禁（公共检查 + 任务状态 + 自动归档）',
    '  verify                                           公共检查（不检查任务状态、不归档）',
    '  hook pre-commit|pre-push                         git hooks 入口',
    '  new-adr <标题>                                   自动编号创建 ADR',
    '  audit                                            五项月度意图审计（警告制）',
    '  migrate [--from <旧账本>]                        旧单文件 tasks.json 迁移为分片账本',
    '  run [--timeout N] [--bg] -- <命令...>            统一命令中转',
    '  run ps | run stop <runId>                        查看/终止后台进程',
    '',
  ].join('\n');
}

async function main(argv) {
  const root = process.cwd();
  try {
    const extracted = extractSessionOption(argv || []);
    const args = extracted.args;
    const cliSession = extracted.cliSession;
    if (!args || args.length === 0) {
      console.log(usage());
      return 2;
    }
    const cmd = args[0];
    const rest = args.slice(1);
    if (cmd === '--help' || cmd === '-h' || cmd === 'help') {
      console.log(usage());
      return 0;
    }
    if (cmd === '--version' || cmd === 'version') {
      console.log('dev-flow-kit 1.2.0');
      return 0;
    }
    if (cliSession !== null && !SESSION_COMMANDS.has(cmd)) {
      throw fail(`命令 ${cmd} 不接受 --session`, 2);
    }
    const envSession = (process.env.FLOW_SESSION || '').trim();
    const requested = cliSession !== null ? cliSession : (envSession || 'default');
    if (SESSION_COMMANDS.has(cmd) && (cliSession !== null || envSession)) {
      if (!isValidSessionId(requested)) {
        throw fail(`会话 ID 非法：${requested}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$）`, 2);
      }
    }
    switch (cmd) {
      case 'init': return cmdInit(root, rest);
      case 'doctor': return cmdDoctor(root, rest);
      case 'start': return cmdStart(root, rest, requested);
      case 'session': return cmdSession(root, rest, requested);
      case 'task': return cmdTask(root, rest, requested);
      case 'step': return cmdStep(root, rest, requested);
      case 'finish': return cmdFinish(root, rest, requested);
      case 'verify': return cmdVerify(root, rest, requested);
      case 'hook': return cmdHook(root, rest);
      case 'new-adr': return cmdNewAdr(root, rest);
      case 'audit': return cmdAudit(root, rest);
      case 'migrate': return cmdMigrate(root, rest);
      case 'run': return await cmdRun(root, rest);
      default: throw fail(`未知命令：${cmd}（使用 --help 查看用法）`, 2);
    }
  } catch (e) {
    const code = Number.isInteger(e && e.exitCode) ? e.exitCode : 1;
    console.error(`错误：${e && e.message ? e.message : e}`);
    return code;
  }
}

module.exports = { main, usage };
