# -*- coding: utf-8 -*-
"""init 与 doctor 命令（与 Node 版同构）。"""
import json
import os
import re
import sys

from .util import (
    fail, now_iso, ensure_dir, read_text_if_exists, write_text_atomic, write_json_atomic,
    copy_if_missing, locked, resolve_from_root, norm_path, to_posix,
)
from .config import default_config, normalize_config, config_path, try_load_config
from . import ledger
from . import sessions
from . import gitutil as git
from .args import parse_args, print_checks, has_failure
from .checks import mk
from .render import render_current_task

KIT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TEMPLATES_DIR = os.path.join(KIT_ROOT, "templates")
BEGIN_MARK = "<!-- dev-flow-kit:begin -->"
END_MARK = "<!-- dev-flow-kit:end -->"


def find_git_hooks_dir(root, git_ctx=None):
    g = git_ctx or git.create_context(root)
    if not g.is_git_repo():
        return None
    res = g.run(["rev-parse", "--git-dir"])
    if not res["ok"]:
        return None
    git_dir = res["stdout"].strip()
    if not os.path.isabs(git_dir):
        git_dir = os.path.abspath(os.path.join(root, git_dir))
    return os.path.join(git_dir, "hooks")


def install_hooks(root, cfg, interpreter, cli_path):
    hooks_dir = find_git_hooks_dir(root)
    if not hooks_dir:
        print("警告：当前目录不是 git 仓库，跳过 hooks 安装")
        return False
    flow_dir = resolve_from_root(root, cfg["paths"]["flowDir"])
    ensure_dir(flow_dir)
    hook_sh = os.path.join(flow_dir, "hook.sh")
    interp_posix = to_posix(interpreter)
    cli_posix = to_posix(cli_path)
    hook_sh_content = "\n".join([
        "#!/bin/sh",
        "# dev-flow-kit hook 入口（由 flow init 生成）",
        f'exec "{interp_posix}" "{cli_posix}" hook "$1"',
        "",
    ])
    write_text_atomic(hook_sh, hook_sh_content)
    try:
        os.chmod(hook_sh, 0o755)
    except OSError:
        pass
    ensure_dir(hooks_dir)
    hook_sh_posix = to_posix(hook_sh)
    for name in ("pre-commit", "pre-push"):
        body = "\n".join([
            "#!/bin/sh",
            "# dev-flow-kit 自动生成，请勿手改",
            f'exec sh "{hook_sh_posix}" {name}',
            "",
        ])
        file = os.path.join(hooks_dir, name)
        write_text_atomic(file, body)
        try:
            os.chmod(file, 0o755)
        except OSError:
            pass
        print(f"已安装 hook：{norm_path(os.path.relpath(file, root))}")
    return True


def merge_agents(root, merge_agents_flag):
    snippet = read_text_if_exists(os.path.join(TEMPLATES_DIR, "AGENTS.snippet.md"))
    if snippet is None:
        fail("缺少模板 templates/AGENTS.snippet.md")
    file = os.path.join(root, "AGENTS.md")
    existing = read_text_if_exists(file)
    if existing is None:
        write_text_atomic(file, snippet if snippet.endswith("\n") else snippet + "\n")
        print("已创建 AGENTS.md（含 dev-flow-kit 铁律）")
        return
    b = existing.find(BEGIN_MARK)
    e = existing.find(END_MARK)
    if b >= 0 and e > b:
        merged = existing[:b] + snippet.rstrip() + existing[e + len(END_MARK):]
        write_text_atomic(file, merged if merged.endswith("\n") else merged + "\n")
        print("已更新 AGENTS.md 中的 dev-flow-kit 标记块")
        return
    if merge_agents_flag:
        merged = re.sub(r"\s+$", "", existing) + "\n\n" + snippet
        write_text_atomic(file, merged if merged.endswith("\n") else merged + "\n")
        print("已向 AGENTS.md 追加 dev-flow-kit 铁律片段")
    else:
        print("警告：AGENTS.md 已存在且无 dev-flow-kit 标记块；如需追加请加 --merge-agents")


def cmd_init(root, args):
    opts, pos = parse_args(args, booleans=["merge-agents", "install-hooks"], values=["lang", "language"])
    if pos:
        fail(f"init 不接受位置参数：{' '.join(pos)}", 2)
    if opts.get("lang"):
        lang_opt = opts["lang"][-1]
    elif opts.get("language"):
        lang_opt = opts["language"][-1]
    else:
        lang_opt = None
    if lang_opt is not None and lang_opt not in ("node", "python"):
        fail("--lang 只能是 node 或 python", 2)
    existing_file = config_path(root)
    if os.path.exists(existing_file):
        try:
            with open(existing_file, "r", encoding="utf-8", errors="replace") as f:
                raw = json.loads(f.read())
        except Exception as e:
            fail(f"现有 flow.config.json 无法解析：{e}", 2)
        try:
            cfg = normalize_config(raw)
        except Exception as e:
            fail(f"现有 flow.config.json 无效：{e}", 2)
        if lang_opt and lang_opt != cfg["language"]:
            print(f"提示：已有 flow.config.json（language={cfg['language']}），保持不变")
    else:
        cfg = default_config(lang_opt or "node")
        write_json_atomic(existing_file, cfg)
        print(f"已创建 flow.config.json（language={cfg['language']}）")

    specs_dir = resolve_from_root(root, cfg["paths"]["specsDir"])
    adr_dir = resolve_from_root(root, cfg["paths"]["adrDir"])
    tests_dir = resolve_from_root(root, cfg["paths"]["testsDir"])
    contracts_dir = resolve_from_root(root, cfg["paths"]["contractsDir"])
    goldens_dir = resolve_from_root(root, cfg["paths"]["goldensDir"])
    flow_dir = resolve_from_root(root, cfg["paths"]["flowDir"])
    for d in [
        specs_dir, adr_dir, os.path.join(root, "docs", "flow"),
        tests_dir, contracts_dir, goldens_dir, os.path.join(tests_dir, "helpers"),
        flow_dir, os.path.join(flow_dir, "logs"), os.path.join(flow_dir, "run"),
    ]:
        ensure_dir(d)
    ledger.init_ledger_dir(root, cfg)

    def tpl(name):
        return os.path.join(TEMPLATES_DIR, name)

    copy_if_missing(tpl("specs-readme.md"), os.path.join(specs_dir, "README.md"))
    copy_if_missing(tpl("spec-template.md"), os.path.join(specs_dir, "_template.md"))
    copy_if_missing(tpl("specs-todo.md"), os.path.join(specs_dir, "_todo.md"))
    copy_if_missing(tpl("adr-readme.md"), os.path.join(adr_dir, "README.md"))
    copy_if_missing(tpl("adr-template.md"), os.path.join(adr_dir, "_template.md"))
    copy_if_missing(tpl("ui-checklist.md"), os.path.join(root, "docs", "flow", "UI_CHECKLIST.md"))
    copy_if_missing(tpl("goldens-template.json"), os.path.join(goldens_dir, "_template.json"))
    if cfg["language"] == "python":
        copy_if_missing(tpl("contract-python.py.example"), os.path.join(contracts_dir, "_template_contract.py.example"))
        copy_if_missing(tpl("managed_subprocess.py"), os.path.join(tests_dir, "helpers", "managed_subprocess.py"))
    else:
        copy_if_missing(tpl("contract-node.test.js.example"), os.path.join(contracts_dir, "_template.contract.test.js.example"))
        copy_if_missing(tpl("safe-spawn.js"), os.path.join(tests_dir, "helpers", "safe-spawn.js"))
    flow_gitignore = os.path.join(flow_dir, ".gitignore")
    if not os.path.exists(flow_gitignore):
        write_text_atomic(flow_gitignore, "logs/\nrun/\nlock\n")

    with locked(flow_dir):
        if not os.path.exists(ledger.index_path(root, cfg)):
            write_json_atomic(ledger.index_path(root, cfg), {
                "version": 1, "current": None, "updatedAt": now_iso(), "tasks": [],
            })
        index = ledger.load_index(root, cfg)
        sessions.init_sessions_locked(root, cfg)
        ledger.render_and_write(root, cfg, index)

    merge_agents(root, opts.get("merge-agents") is True)

    if opts.get("install-hooks") is True:
        cli_path = os.path.join(KIT_ROOT, "python", "flow.py")
        install_hooks(root, cfg, sys.executable, cli_path)
    print(f"初始化完成（language={cfg['language']}，目录 {root}）")
    return 0


def cmd_doctor(root, args):
    if args:
        fail("doctor 不接受参数", 2)
    loaded = try_load_config(root)
    cfg = loaded["config"]
    checks = []
    if not loaded["exists"]:
        checks.append(mk("配置", "fail", "缺少 flow.config.json（请运行 flow init）"))
    elif loaded["error"]:
        checks.append(mk("配置", "fail", f"配置无效：{loaded['error']}"))
    else:
        checks.append(mk("配置", "pass", f"有效（language={cfg['language']}）"))

    ledger_res = ledger.validate_ledger(root, cfg)
    if ledger_res.get("ok"):
        checks.append(mk("账本结构", "pass", f"有效（活跃任务 {len(ledger_res.get('activeTasks') or [])} 个）"))
    else:
        errors = ledger_res.get("errors") or []
        checks.append(mk("账本结构", "fail", f"发现 {len(errors)} 个问题", errors))

    sres = sessions.read_sessions_safe(root, cfg)
    if not sres["exists"]:
        checks.append(mk(
            "会话一致性", "fail",
            "缺少 .flow/sessions.json（请运行 flow init 或 flow migrate 初始化会话）",
        ))
    elif sres["error"]:
        checks.append(mk("会话一致性", "fail", "发现 1 个问题", [sres["error"]]))
    else:
        validated = sessions.validate_sessions(root, cfg, ledger_res, sres["data"])
        errors = validated.get("errors") or []
        if errors:
            checks.append(mk("会话一致性", "fail", f"发现 {len(errors)} 个问题", errors))
        else:
            items = sres["data"].get("sessions") if isinstance(sres["data"], dict) else []
            items = items if isinstance(items, list) else []
            active = sum(1 for s in items if isinstance(s, dict) and s.get("status") == "active")
            checks.append(mk("会话一致性", "pass", f"有效（会话 {len(items)} 个，活跃 {active} 个）"))

    if ledger_res.get("index") is not None:
        current_task = None
        cur = (ledger_res.get("index") or {}).get("current")
        if cur:
            for item in ledger_res.get("activeTasks") or []:
                task = item.get("task")
                if task and task.get("id") == cur:
                    current_task = task
                    break
        expected = render_current_task(current_task)
        existing = read_text_if_exists(ledger.current_task_path(root, cfg))
        current_name = cfg["paths"]["currentTaskFile"]
        if existing is None:
            checks.append(mk("渲染一致性", "fail", f"缺少 {current_name}"))
        elif existing != expected:
            checks.append(mk("渲染一致性", "fail", f"{current_name} 与账本不一致"))
        else:
            checks.append(mk("渲染一致性", "pass", "渲染一致"))
    else:
        checks.append(mk("渲染一致性", "skip", "账本不可用，跳过渲染校验"))

    agents = read_text_if_exists(os.path.join(root, "AGENTS.md"))
    if agents is None or BEGIN_MARK not in agents or END_MARK not in agents:
        checks.append(mk("AGENTS 标记", "fail", "AGENTS.md 缺少 dev-flow-kit 标记块（运行 flow init --merge-agents）"))
    else:
        checks.append(mk("AGENTS 标记", "pass", "标记块存在"))

    git_ctx = git.create_context(root)
    if not git_ctx.is_git_repo():
        checks.append(mk("git hooks", "warn", "非 git 仓库，跳过 hooks 检查"))
    else:
        hooks_dir = find_git_hooks_dir(root, git_ctx)
        pre_commit = read_text_if_exists(os.path.join(hooks_dir, "pre-commit")) if hooks_dir else None
        pre_push = read_text_if_exists(os.path.join(hooks_dir, "pre-push")) if hooks_dir else None
        ok = bool(
            hooks_dir
            and pre_commit is not None and "dev-flow-kit" in pre_commit
            and pre_push is not None and "dev-flow-kit" in pre_push
        )
        if ok:
            checks.append(mk("git hooks", "pass", "pre-commit 与 pre-push 已安装"))
        else:
            checks.append(mk("git hooks", "warn", "hooks 未完整安装（可运行 flow init --install-hooks）"))
    print_checks("dev-flow-kit doctor", checks)
    return 1 if has_failure(checks) else 0
