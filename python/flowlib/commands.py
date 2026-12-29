# -*- coding: utf-8 -*-
"""dev-flow-kit Python CLI 总调度。"""
import os
import sys

from .util import FlowError, fail
from .args import extract_session_option
from .cmd_init import cmd_init, cmd_doctor
from .cmd_task import cmd_task, cmd_step, cmd_new_adr
from .cmd_start import cmd_start
from .cmd_audit import cmd_audit
from .cmd_migrate import cmd_migrate
from .cmd_gate import cmd_verify, cmd_finish, cmd_hook, cmd_run
from .cmd_session import cmd_session
from .sessions import is_valid_session_id

SESSION_COMMANDS = {"start", "task", "step", "finish", "verify", "session"}


def usage():
    return "\n".join([
        "dev-flow-kit（Python 版）1.2.0",
        "",
        "用法：python <kit>/python/flow.py <命令> [参数...]",
        "全局选项：--session <id>（或环境变量 FLOW_SESSION）选择会话，默认 default",
        "",
        "命令：",
        "  init [--lang node|python] [--merge-agents] [--install-hooks]  初始化项目",
        "  doctor                                           自检环境、配置、账本、渲染、AGENTS、hooks",
        "  start [--recover] <原始需求>                     会话开场（强制记录原始需求并重建上下文）",
        "  session new [--id <id>] | list [--all] | show <id> | claim <任务id> | close <id> [--force]  会话管理",
        "  task add ... | list | render | done <id> | archive [--days N] [--all]",
        "  step <id> <序号> <done|todo>                     更新步骤状态（1 起始）",
        "  finish                                           收工门禁（公共检查 + 任务状态 + 自动归档）",
        "  verify                                           公共检查（不检查任务状态、不归档）",
        "  hook pre-commit|pre-push                         git hooks 入口",
        "  new-adr <标题>                                   自动编号创建 ADR",
        "  audit                                            五项月度意图审计（警告制）",
        "  migrate [--from <旧账本>]                        旧单文件 tasks.json 迁移为分片账本",
        "  run [--timeout N] [--bg] -- <命令...>            统一命令中转",
        "  run ps | run stop <runId>                        查看/终止后台进程",
        "",
    ])


def main(argv):
    root = os.getcwd()
    try:
        cli_session, args = extract_session_option(argv or [])
        if not args:
            print(usage())
            return 2
        cmd = args[0]
        rest = list(args[1:])
        if cmd in ("--help", "-h", "help"):
            print(usage())
            return 0
        if cmd in ("--version", "version"):
            print("dev-flow-kit 1.2.0")
            return 0
        if cli_session is not None and cmd not in SESSION_COMMANDS:
            fail(f"命令 {cmd} 不接受 --session", 2)
        env_session = (os.environ.get("FLOW_SESSION") or "").strip()
        requested = cli_session if cli_session is not None else (env_session or "default")
        if cmd in SESSION_COMMANDS and (cli_session is not None or env_session):
            if not is_valid_session_id(requested):
                fail(f"会话 ID 非法：{requested}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{{0,31}}$）", 2)
        if cmd == "init":
            return cmd_init(root, rest)
        if cmd == "doctor":
            return cmd_doctor(root, rest)
        if cmd == "start":
            return cmd_start(root, rest, requested)
        if cmd == "session":
            return cmd_session(root, rest, requested)
        if cmd == "task":
            return cmd_task(root, rest, requested)
        if cmd == "step":
            return cmd_step(root, rest, requested)
        if cmd == "finish":
            return cmd_finish(root, rest, requested)
        if cmd == "verify":
            return cmd_verify(root, rest, requested)
        if cmd == "hook":
            return cmd_hook(root, rest)
        if cmd == "new-adr":
            return cmd_new_adr(root, rest)
        if cmd == "audit":
            return cmd_audit(root, rest)
        if cmd == "migrate":
            return cmd_migrate(root, rest)
        if cmd == "run":
            return cmd_run(root, rest)
        raise FlowError(f"未知命令：{cmd}（使用 --help 查看用法）", 2)
    except FlowError as e:
        print(f"错误：{e}", file=sys.stderr)
        return e.exit_code
    except Exception as e:
        print(f"错误：{e}", file=sys.stderr)
        return 1
