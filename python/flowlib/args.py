# -*- coding: utf-8 -*-
"""轻量参数解析与检查结果打印（与 Node 版同构）。"""
from .util import fail


def extract_session_option(argv):
    """提取全局 --session 选项；-- 之后原样保留，不解析为会话选项。"""
    out = []
    cli_session = None
    passthrough = False
    i = 0
    argv = list(argv)
    while i < len(argv):
        a = argv[i]
        if passthrough:
            out.append(a)
            i += 1
            continue
        if a == "--":
            passthrough = True
            out.append(a)
            i += 1
            continue
        if a == "--session":
            if i + 1 >= len(argv):
                fail("选项 --session 缺少参数", 2)
            i += 1
            cli_session = argv[i]
            i += 1
            continue
        if a.startswith("--session="):
            cli_session = a[len("--session="):]
            i += 1
            continue
        out.append(a)
        i += 1
    if cli_session is not None and cli_session.strip() == "":
        fail("选项 --session 缺少参数", 2)
    return cli_session, out


def parse_args(args, booleans=None, values=None):
    """返回 (opts, pos)。opts 中的布尔选项值为 True，值选项为列表。"""
    booleans = list(booleans or [])
    values = list(values or [])
    opts = {}
    pos = []
    i = 0
    args = list(args)
    while i < len(args):
        a = args[i]
        if a == "--":
            pos.extend(args[i + 1:])
            break
        if a.startswith("--"):
            eq = a.find("=")
            name = a[2:eq] if eq >= 0 else a[2:]
            val = a[eq + 1:] if eq >= 0 else None
            if name in booleans:
                if val is not None:
                    fail(f"选项 --{name} 不接受参数", 2)
                opts[name] = True
            elif name in values:
                if val is None:
                    if i + 1 >= len(args):
                        fail(f"选项 --{name} 缺少参数", 2)
                    i += 1
                    val = args[i]
                opts.setdefault(name, []).append(val)
            else:
                fail(f"未知选项 --{name}", 2)
        else:
            pos.append(a)
        i += 1
    return opts, pos


def last_value(values):
    if not values:
        return None
    return values[-1]


STATUS_LABEL = {"pass": "通过", "warn": "警告", "fail": "失败", "skip": "跳过"}


def print_checks(title, checks):
    print(title)
    counts = {"pass": 0, "warn": 0, "fail": 0, "skip": 0}
    for ck in checks:
        status = ck["status"]
        counts[status] = counts.get(status, 0) + 1
        print(f"[{STATUS_LABEL.get(status, status)}] {ck['name']}: {ck['message']}")
        for line in ck.get("lines") or []:
            print(f"  - {line}")
    print(
        f"校验结果：通过 {counts.get('pass', 0)}，警告 {counts.get('warn', 0)}，"
        f"失败 {counts.get('fail', 0)}，跳过 {counts.get('skip', 0)}"
    )
    return counts


def has_failure(checks):
    return any(ck.get("status") == "fail" for ck in checks)
