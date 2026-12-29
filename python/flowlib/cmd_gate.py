# -*- coding: utf-8 -*-
"""收工/提交/运行命令：finish、verify、hook、run（与 Node 版同构）。"""
import math
import re
import sys

from .util import fail
from .config import load_config, try_load_config
from . import checks
from . import ledger
from . import sessions
from . import process as proc
from .args import print_checks, has_failure


def ensure_gate_session(root, cfg, session_id):
    probe = sessions.read_sessions_safe(root, cfg)
    if probe["error"] and sessions.is_valid_session_id(session_id):
        return
    sessions.resolve_existing_session(root, cfg, session_id)


def cmd_verify(root, args, session_id="default"):
    if args:
        fail("verify 不接受参数", 2)
    cfg = load_config(root)
    ensure_gate_session(root, cfg, session_id)
    res = checks.run_verify_checks(root, cfg, session_id)
    print_checks("dev-flow-kit verify", res["checks"])
    return 1 if has_failure(res["checks"]) else 0


def cmd_finish(root, args, session_id="default"):
    if args:
        fail("finish 不接受参数", 2)
    cfg = load_config(root)
    ensure_gate_session(root, cfg, session_id)
    res = checks.run_finish_checks(root, cfg, session_id)
    print_checks("dev-flow-kit finish", res["checks"])
    if has_failure(res["checks"]):
        return 1
    try:
        archived = ledger.archive_tasks(root, cfg)
        if archived["archived"]:
            print(f"自动归档：{len(archived['archived'])} 个任务（{', '.join(archived['archived'])}）")
        else:
            print("自动归档：无")
    except Exception as e:
        print(f"错误：自动归档失败：{e}", file=sys.stderr)
        return 1
    return 0


def cmd_hook(root, args):
    kind = args[0] if args else None
    if len(args) != 1 or kind not in ("pre-commit", "pre-push"):
        fail("用法：flow hook pre-commit|pre-push", 2)
    cfg = load_config(root)
    if kind == "pre-push":
        groups = checks.run_pre_push_checks(root, cfg)["groups"]
        if len(groups) == 1 and groups[0]["sessionId"] == "default":
            print_checks("dev-flow-kit hook pre-push（等价 verify）", groups[0]["checks"])
            return 1 if has_failure(groups[0]["checks"]) else 0
        print("dev-flow-kit hook pre-push（等价 verify）")
        failed = False
        for g in groups:
            print_checks(f"会话 {g['sessionId']}", g["checks"])
            if has_failure(g["checks"]):
                failed = True
        return 1 if failed else 0
    items = checks.run_pre_commit_checks(root, cfg)
    print_checks("dev-flow-kit hook pre-commit", items)
    return 1 if has_failure(items) else 0


def cmd_run(root, args):
    if args and args[0] == "ps":
        if len(args) != 1:
            fail("用法：flow run ps", 2)
        cfg = try_load_config(root)["config"]
        reg = proc.list_registry(root, cfg, clean_dead=True)
        for e in reg["alive"]:
            cmd_text = " ".join(str(x) for x in (e.get("cmd") or []))
            print(
                f"id={e.get('id')} pid={e.get('pid')} 状态=运行中 命令={cmd_text} "
                f"日志={e.get('log')} 启动={e.get('startedAt')}"
            )
        if not reg["alive"]:
            print("无运行中进程")
        if reg["removed"]:
            print(f"已清理已结束登记 {len(reg['removed'])} 条")
        for n in reg["invalid"]:
            print(f"警告：注册表文件无法解析：{n}")
        return 0
    if args and args[0] == "stop":
        if len(args) != 2:
            fail("用法：flow run stop <runId>", 2)
        cfg = try_load_config(root)["config"]
        res = proc.stop_run(root, cfg, args[1])
        suffix = "" if res["wasAlive"] else "（进程已结束，仅清理登记）"
        print(f"已终止 {res['id']} pid={res['pid']}{suffix}")
        return 0

    timeout = None
    bg = False
    cmd = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            cmd = args[i + 1:]
            break
        if a == "--bg":
            bg = True
            i += 1
            continue
        if a == "--timeout" or a.startswith("--timeout="):
            if a == "--timeout":
                if i + 1 >= len(args):
                    fail("选项 --timeout 缺少参数", 2)
                raw = args[i + 1]
                i += 2
            else:
                raw = a[len("--timeout="):]
                i += 1
            if not re.fullmatch(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", raw):
                fail("--timeout 必须是正数（秒）", 2)
            try:
                n = float(raw)
            except ValueError:
                fail("--timeout 必须是正数（秒）", 2)
            if not math.isfinite(n) or n <= 0:
                fail("--timeout 必须是正数（秒）", 2)
            timeout = n
            continue
        if a.startswith("-"):
            fail(f"未知选项：{a}", 2)
        cmd = args[i:]
        break
    if not cmd:
        fail("用法：flow run [--timeout N] [--bg] -- <命令...> 或 flow run ps / flow run stop <runId>", 2)
    cfg = try_load_config(root)["config"]
    limit = timeout if timeout is not None else cfg["run"]["defaultTimeout"]
    if bg:
        entry = proc.run_background(root, cfg, cmd)
        print(f"已后台启动: {entry['id']} pid={entry['pid']} 日志={entry['log']}")
        return 0
    return proc.run_foreground(root, cmd, limit)
