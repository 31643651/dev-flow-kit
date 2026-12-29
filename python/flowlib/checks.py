# -*- coding: utf-8 -*-
"""门禁检查实现：finish/verify 共用 11 项，pre-commit 取快速子集。"""
from functools import lru_cache
import os
import posixpath
import re
import shutil
import subprocess
import sys

from .util import (
    read_text_if_exists, norm_path, path_overlap, glob_to_regex, resolve_from_root,
)
from . import ledger as ledger_mod
from .render import (
    render_current_task, collect_touches, parse_todo_items, normalize_topic_token,
)
from . import gitutil as git
from . import behavior
from . import process as proc
from . import sessions


def mk(name, status, message, lines=None):
    return {"name": name, "status": status, "message": message, "lines": list(lines or [])}


def _js_bool(value):
    return "true" if value else "false"


def resolve_python():
    return os.environ.get("FLOW_PYTHON") or sys.executable


def resolve_node():
    if os.environ.get("FLOW_NODE"):
        return os.environ["FLOW_NODE"]
    return shutil.which("node") or "node"


def substitute_command(root, args):
    out = []
    for a in args or []:
        s = str(a)
        s = s.replace("{root}", root)
        s = s.replace("{node}", resolve_node())
        s = s.replace("{python}", resolve_python())
        out.append(s)
    return out


def run_command(root, cmd):
    try:
        res = subprocess.run(
            cmd,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as e:
        return {"code": 127, "output": str(e).strip()}
    code = res.returncode
    if code is None:
        code = 1
    elif code < 0:
        code = 1
    output = f"{res.stdout or ''}{res.stderr or ''}".strip()
    return {"code": code, "output": output}


def output_lines(output, max_lines=30):
    if not output:
        return []
    lines = re.split(r"\r?\n", output)
    if len(lines) <= max_lines:
        return lines
    kept = lines[-max_lines:]
    return [f"...(省略前 {len(lines) - max_lines} 行)", *kept]


def find_current_task_for_session(ledger, session_id="default", data=None):
    if not ledger or not isinstance(ledger.get("index"), dict):
        return None
    tid = sessions.current_task_id_for_session(session_id, ledger["index"], data)
    if not tid:
        return None
    for item in ledger.get("activeTasks") or []:
        task = item.get("task")
        if task and task.get("id") == tid:
            return task
    return None


def resolve_target_task(ledger, session_id="default", data=None):
    if not ledger or not isinstance(ledger.get("index"), dict):
        return None
    cur = find_current_task_for_session(ledger, session_id, data)
    if cur:
        return cur
    done = []
    for x in ledger.get("activeTasks") or []:
        task = x.get("task")
        if not task or task.get("status") != "done":
            continue
        if session_id == "default":
            if task.get("completedBy") is None or task.get("completedBy") == "default":
                done.append(task)
        elif task.get("completedBy") == session_id:
            done.append(task)
    if not done:
        return None
    best = None
    for task in done:
        if best is None:
            best = task
            continue
        td = task.get("doneAt") or ""
        bd = best.get("doneAt") or ""
        if td >= bd:
            best = task
    return best


def expected_render(ledger, session_id="default", data=None):
    return render_current_task(
        find_current_task_for_session(ledger, session_id, data), session_id
    )


def check_ledger(root, cfg):
    res = ledger_mod.validate_ledger(root, cfg)
    if res.get("ok"):
        return {
            "check": mk("账本结构", "pass", f"有效（活跃任务 {len(res.get('activeTasks') or [])} 个）"),
            "ledger": res,
        }
    errors = res.get("errors") or []
    return {
        "check": mk("账本结构", "fail", f"发现 {len(errors)} 个问题", errors),
        "ledger": res,
    }


def check_render(root, cfg, ledger, session_id="default", data=None):
    if not ledger or not ledger.get("index"):
        return mk("渲染一致性", "skip", "账本不可用，跳过渲染一致性检查")
    if session_id == "default":
        file = ledger_mod.current_task_path(root, cfg)
        existing = read_text_if_exists(file)
        current_name = cfg["paths"]["currentTaskFile"]
        if existing is None:
            return mk("渲染一致性", "fail", f"缺少 {current_name}，请运行 flow task render")
        expected = expected_render(ledger)
        if existing != expected:
            return mk("渲染一致性", "fail", f"{current_name} 与账本渲染不一致；禁止手改，请运行 flow task render")
        return mk("渲染一致性", "pass", f"{current_name} 与账本一致")
    file = sessions.session_card_path(root, cfg, session_id)
    rel = norm_path(os.path.relpath(file, root))
    existing = read_text_if_exists(file)
    if existing is None:
        return mk("渲染一致性", "fail", f"缺少 {rel}，请运行 flow task render")
    expected = render_current_task(
        find_current_task_for_session(ledger, session_id, data), session_id
    )
    if existing != expected:
        return mk("渲染一致性", "fail", f"{rel} 与账本不一致；禁止手改，请运行 flow task render")
    return mk("渲染一致性", "pass", f"{rel} 与账本一致")


def _overlap_normalized(a, b):
    if not a or not b:
        return False
    if a == b:
        return True
    return a.startswith(b + "/") or b.startswith(a + "/")


def _make_scope_checker(cfg, touches_union, extra_ledger_paths=None):
    touches = [norm_path(t) for t in (touches_union or []) if norm_path(t)]
    allowed = [norm_path(p) for p in (cfg["scope"].get("allowPaths") or []) if norm_path(p)]
    extras = {norm_path(rel) for rel in (extra_ledger_paths or []) if norm_path(rel)}
    ledger_paths = [
        norm_path(p)
        for p in (
            cfg["paths"]["tasksDir"],
            cfg["paths"]["currentTaskFile"],
            cfg["paths"]["flowDir"],
        )
        if p and norm_path(p)
    ]

    def allowed_file(file):
        f = norm_path(file)
        return (
            any(_overlap_normalized(p, f) for p in touches)
            or any(_overlap_normalized(p, f) for p in allowed)
            or f in extras
            or any(_overlap_normalized(p, f) for p in ledger_paths)
        )

    return allowed_file


def check_scope_and_touches(cfg, changed_files, head_files, is_git, target_task, extra_ledger_paths=None):
    if not is_git:
        return mk("作用域与 touches", "warn", "非 git 仓库，跳过作用域与 touches 检查")
    lines = []
    changed_norm = [norm_path(f) for f in (changed_files or []) if norm_path(f)]
    head_norm = [norm_path(f) for f in (head_files or []) if norm_path(f)]
    if target_task:
        for step in target_task.get("steps") or []:
            if step.get("status") != "done":
                continue
            raw_touches = step.get("touches") or []
            touches = [norm_path(t) for t in raw_touches if norm_path(t)]
            if not touches:
                continue
            in_diff = any(_overlap_normalized(t, f) for t in touches for f in changed_norm)
            in_head = any(_overlap_normalized(t, f) for t in touches for f in head_norm)
            if not in_diff and not in_head:
                lines.append(
                    f"步骤「{step.get('title', '')}」已标记 done，但 touches [{', '.join(raw_touches)}] "
                    "既不在改动中也不在 HEAD 已提交文件中"
                )
    touches_union = collect_touches(target_task) if target_task else []
    allowed = _make_scope_checker(cfg, touches_union, extra_ledger_paths)
    violations = [f for f in (changed_files or []) if not allowed(f)]
    if violations:
        lines.append(f"越界改动文件：{', '.join(violations)}")
        lines.append("请把这些路径写入任务步骤 touches，或加入 scope.allowPaths")
    if lines:
        return mk("作用域与 touches", "fail", f"发现 {len(lines)} 项问题", lines)
    return mk("作用域与 touches", "pass", f"通过（改动 {len(changed_files)} 个文件）")


def check_docs_map(root, cfg, changed_files, is_git):
    errors = []
    warns = []
    rules = cfg.get("docsMap") or []
    for i, rule in enumerate(rules):
        for doc in rule.get("requiredDocs") or []:
            full = resolve_from_root(root, doc)
            if not os.path.isfile(full):
                errors.append(f"docsMap[{i}].requiredDocs 缺失：{doc}")
    if not is_git:
        warns.append("非 git 仓库，跳过 docsMap 改动触发检查（仅校验 requiredDocs 存在性）")
    else:
        files = changed_files or []
        changed_norm = [norm_path(f) for f in files]
        changed_set = set(changed_norm)
        for i, rule in enumerate(rules):
            try:
                regex = glob_to_regex(rule["match"])
            except re.error:
                errors.append(f"docsMap[{i}].match 无效：{rule['match']}")
                continue
            matched = [f for f, nf in zip(files, changed_norm) if regex.match(nf)]
            if not matched:
                continue
            req = rule.get("requireChanged") or []
            if req and not any(norm_path(doc) in changed_set for doc in req):
                errors.append(
                    f"改动命中 {rule['match']}（{', '.join(matched[:3])}），"
                    f"但未同步更新文档：{', '.join(req)}"
                )
    if errors:
        return mk("文档同步映射", "fail", f"发现 {len(errors)} 项问题", [*errors, *warns])
    if warns:
        return mk("文档同步映射", "warn", warns[0])
    return mk("文档同步映射", "pass", "通过")


def check_new_task_specs(root, cfg, ledger, session_id="default", data=None):
    errors = []
    since = cfg["ledger"]["intentRequiredSince"]
    for item in (ledger or {}).get("activeTasks") or []:
        task = item.get("task")
        if not isinstance(task, dict):
            continue
        if sessions.effective_owner(task) != session_id and task.get("completedBy") != session_id:
            continue
        if task.get("infra") is True:
            continue
        created = task.get("created")
        if not isinstance(created, str) or not (created >= since):
            continue
        spec = task.get("spec").strip() if isinstance(task.get("spec"), str) else ""
        if not spec:
            errors.append(f"{task.get('id')}: 新任务缺少 spec")
        else:
            full = resolve_from_root(root, spec)
            if not os.path.isfile(full):
                errors.append(f"{task.get('id')}: spec 文件不存在：{spec}")
        contracts = task.get("contracts") if isinstance(task.get("contracts"), list) else []
        if not contracts:
            errors.append(f"{task.get('id')}: 新任务缺少 contracts")
        else:
            for c in contracts:
                if not isinstance(c, str) or not c.strip():
                    errors.append(f"{task.get('id')}: contracts 含空路径")
                    continue
                full = resolve_from_root(root, c)
                if not os.path.isfile(full):
                    errors.append(f"{task.get('id')}: 契约文件不存在：{c}")
    if errors:
        return mk("新任务与意图资料", "fail", f"发现 {len(errors)} 项问题", errors)
    return mk("新任务与意图资料", "pass", "通过")


def check_intent_gate(root, cfg, changed_files, target_task, git_ctx=None):
    g = git_ctx or git.create_context(root)
    if not g.is_git_repo():
        return mk("意图硬门", "warn", "非 git 仓库，跳过意图硬门（行为变化/ADR/SPEC）")
    info = behavior.compute_behavior(root, cfg, changed_files, g)
    specs_dir = resolve_from_root(root, cfg["paths"]["specsDir"])
    todo_path = os.path.join(specs_dir, "_todo.md")
    todo_text = read_text_if_exists(todo_path)
    errors = []
    notes = []
    has_adr = len(info["newAdrs"]) > 0
    adr_invalid_note = ""
    if info["invalidNewAdrs"]:
        adr_invalid_note = f"缺少四节的新 ADR：{', '.join(info['invalidNewAdrs'])}"
    if has_adr:
        notes.append(f"新增 ADR：{', '.join(info['newAdrs'])}")
    if adr_invalid_note:
        notes.append(adr_invalid_note)

    # 1. goldens 变化必须新 ADR，不可豁免
    if info["goldensChanged"] and not has_adr:
        suffix = f"；{adr_invalid_note}" if adr_invalid_note else ""
        errors.append(f"goldens 发生变化，必须新增 ADR（adrWaived 不可豁免）{suffix}")
    # 2. 行为变化必须新 ADR，除非任务卡 adrWaived
    bypassed = False
    waived_raw = target_task.get("adrWaived") if isinstance(target_task, dict) else None
    waived = isinstance(waived_raw, str) and bool(waived_raw.strip())
    if info["behaviorChanged"] and not has_adr:
        if waived:
            bypassed = True
            notes.append(f"注意：检测到行为变化但任务卡声明 adrWaived={waived_raw}，已放行")
        else:
            removed = ", ".join(info["removedFunctions"]) or "无"
            suffix = f"；{adr_invalid_note}" if adr_invalid_note else ""
            errors.append(
                f"检测到行为变化（删除行={info['deletedLines']}，删除定义={removed}，"
                f"goldens={_js_bool(info['goldensChanged'])}），"
                f"但本轮没有新增四节 ADR{suffix}"
            )
    # 3. requiresAdr
    if isinstance(target_task, dict) and target_task.get("requiresAdr") is True and not has_adr and not waived:
        errors.append("任务卡声明 requiresAdr，但本轮没有新增 ADR")
    # 4. 行为变化要求更新 SPEC 摘要
    if info["behaviorChanged"]:
        topics = []
        spec = target_task.get("spec") if isinstance(target_task, dict) else None
        if isinstance(spec, str) and spec.strip():
            base = posixpath.basename(norm_path(spec.strip()))
            topics = [re.sub(r"\.md$", "", base)]
        else:
            for topic, prefixes in (cfg.get("intentMap") or {}).items():
                if any(path_overlap(p, f) for p in (prefixes or []) for f in changed_files):
                    topics.append(topic)
        todo_set = {normalize_topic_token(x) for x in parse_todo_items(todo_text or "")}
        if not topics:
            errors.append("行为变化但无法判定对应主题：请在任务卡填写 spec 或配置 intentMap")
        else:
            for topic in topics:
                spec_rel = norm_path(cfg["paths"]["specsDir"]) + f"/{topic}.md"
                if spec_rel in changed_files:
                    continue
                if topic in todo_set:
                    notes.append(f"主题 {topic} 在 _todo.md 未勾选，豁免 SPEC 摘要更新（ADR 仍必须）")
                else:
                    errors.append(f"行为变化要求同步更新 SPEC 摘要：{spec_rel}")
    # 5. 每次提示 _todo.md 未勾选项与已有 SPEC 未划掉项
    if todo_text is not None:
        items = [normalize_topic_token(x) for x in parse_todo_items(todo_text)]
        notes.append(f"_todo.md 未勾选项：{len(items)} 个")
        for t in items:
            if os.path.exists(os.path.join(specs_dir, f"{t}.md")):
                notes.append(f"已有 SPEC 但 _todo.md 未划掉：{t}")
    notes.append(
        f"行为检测：删除行={info['deletedLines']}（阈值 {info['threshold']}），"
        f"删除定义={', '.join(info['removedFunctions']) or '无'}，"
        f"goldens 变化={_js_bool(info['goldensChanged'])}"
    )
    if errors:
        return mk("意图硬门", "fail", f"发现 {len(errors)} 项问题", [*errors, *notes])
    if bypassed:
        return mk("意图硬门", "warn", "已按 adrWaived 放行", notes)
    return mk("意图硬门", "pass", "通过", notes)


def check_extensions(root, cfg, fast_only):
    items = [c for c in (cfg.get("checks") or []) if not fast_only or c.get("fast") is True]
    if not items:
        return mk("扩展检查", "pass", "未配置快速扩展检查" if fast_only else "未配置扩展检查")
    errors = []
    lines = []
    passed = 0
    for item in items:
        cmd = substitute_command(root, item["command"])
        res = run_command(root, cmd)
        if res["code"] == 0:
            passed += 1
        else:
            errors.append(f"扩展检查「{item['name']}」失败（退出码 {res['code']}）")
            for line in output_lines(res["output"]):
                lines.append(f"[{item['name']}] {line}")
    if errors:
        return mk("扩展检查", "fail", f"失败 {len(errors)} 项，通过 {passed} 项", [*errors, *lines])
    return mk("扩展检查", "pass", f"通过 {passed} 项")


def check_test(root, cfg, key="test"):
    args = list(cfg["commands"].get(key) or [])
    if not args and key == "fastTest":
        args = list(cfg["commands"].get("test") or [])
    if not args:
        return mk("测试命令", "warn", "未配置测试命令，已跳过")
    cmd = substitute_command(root, args)
    res = run_command(root, cmd)
    joined = " ".join(cmd)
    if res["code"] == 0:
        return mk("测试命令", "pass", f"通过：{joined}")
    return mk("测试命令", "fail", f"失败（退出码 {res['code']}）：{joined}", output_lines(res["output"]))


def check_ui(root, cfg):
    args = list(cfg["commands"].get("uiCheck") or [])
    if not args:
        return mk("UI 检查", "pass", "未配置 commands.uiCheck，请按 docs/flow/UI_CHECKLIST.md 人工核对")
    cmd = substitute_command(root, args)
    res = run_command(root, cmd)
    joined = " ".join(cmd)
    if res["code"] == 0:
        return mk("UI 检查", "pass", f"通过：{joined}")
    return mk("UI 检查", "fail", f"失败（退出码 {res['code']}）：{joined}", output_lines(res["output"]))


def check_residual(root, cfg):
    reg = proc.list_registry(root, cfg, clean_dead=True)
    lines = []
    for name in reg["invalid"]:
        lines.append(f"注册表文件无法解析或格式无效：{name}")
    for e in reg["alive"]:
        lines.append(f"残留进程：id={e['id']} pid={e['pid']} cmd={' '.join(str(x) for x in (e.get('cmd') or []))}")
        lines.append(f"请运行 flow run stop {e['id']}")
    if lines:
        parts = []
        if reg["alive"]:
            parts.append(f"存活进程 {len(reg['alive'])} 个")
        if reg["invalid"]:
            parts.append(f"异常登记 {len(reg['invalid'])} 个")
        return mk("残留进程", "fail", f"发现{'，'.join(parts)}", lines)
    extra = f"（清理已结束登记 {len(reg['removed'])} 条）" if reg["removed"] else ""
    return mk("残留进程", "pass", f"无残留进程{extra}")


@lru_cache(maxsize=32)
def _shared_doc_paths_cached(requirements_file, specs_dir, adr_dir):
    raw = [requirements_file, specs_dir, adr_dir, "docs/flow"]
    out = []
    seen = set()
    for p in raw:
        if not p:
            continue
        n = norm_path(p)
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return tuple(out)


def shared_doc_paths(cfg):
    paths = cfg["paths"]
    return list(_shared_doc_paths_cached(
        paths.get("requirementsFile"),
        paths.get("specsDir"),
        paths.get("adrDir"),
    ))


@lru_cache(maxsize=32)
def _ledger_global_paths_cached(tasks_dir, flow_dir):
    return (norm_path(tasks_dir), norm_path(flow_dir))


def ledger_global_paths(cfg):
    paths = cfg["paths"]
    return list(_ledger_global_paths_cached(paths["tasksDir"], paths["flowDir"]))


def is_shared_doc(cfg, file):
    f = norm_path(file)
    return any(_overlap_normalized(p, f) for p in shared_doc_paths(cfg))


def is_ledger_path(cfg, file, session_card_rels=None):
    f = norm_path(file)
    if any(_overlap_normalized(p, f) for p in ledger_global_paths(cfg)):
        return True
    return any(f == norm_path(rel) for rel in (session_card_rels or []))


def filter_changed_for_session(cfg, changed_files, data, all_card_rels, session_id, active_tasks=None):
    closed_ids = set()
    if isinstance(data, dict) and isinstance(data.get("sessions"), list):
        for rec in data["sessions"]:
            if isinstance(rec, dict) and isinstance(rec.get("id"), str) and rec.get("status") == "closed":
                closed_ids.add(rec["id"])
    other_partitions = []
    seen_partitions = set()
    for item in active_tasks or []:
        if not isinstance(item, dict):
            continue
        task = item.get("task")
        if not isinstance(task, dict) or task.get("status") == "done":
            continue
        owner = sessions.effective_owner(task)
        if not isinstance(owner, str) or not owner or owner == session_id:
            continue
        if owner in closed_ids:
            continue
        for t in collect_touches(task):
            nt = norm_path(t)
            if nt and nt not in seen_partitions:
                seen_partitions.add(nt)
                other_partitions.append(nt)
    shared_docs = shared_doc_paths(cfg)
    ledger_globals = ledger_global_paths(cfg)
    card_set = {norm_path(rel) for rel in (all_card_rels or [])}
    keep = []
    for f in changed_files or []:
        nf = norm_path(f)
        if (
            any(_overlap_normalized(p, nf) for p in shared_docs)
            or any(_overlap_normalized(p, nf) for p in ledger_globals)
            or nf in card_set
        ):
            keep.append(f)
            continue
        if any(_overlap_normalized(p, nf) for p in other_partitions):
            continue
        keep.append(f)
    return keep


def current_session_task_card_rel(cfg, session_id):
    return sessions.session_card_rel(cfg, session_id)


def check_sessions(root, cfg, ledger, data, session_error=None):
    validated = sessions.validate_sessions(root, cfg, ledger, data)
    errors = []
    if session_error:
        errors.append(session_error)
    errors.extend((validated or {}).get("errors") or [])
    if errors:
        return mk("会话一致性", "fail", f"发现 {len(errors)} 个问题", errors)
    items = data.get("sessions") if isinstance(data, dict) and isinstance(data.get("sessions"), list) else []
    active = sum(1 for s in items if isinstance(s, dict) and s.get("status") == "active")
    return mk("会话一致性", "pass", f"有效（会话 {len(items)} 个，活跃 {active} 个）")


def _clone_check(c):
    return {
        "name": c["name"],
        "status": c["status"],
        "message": c["message"],
        "lines": list(c.get("lines") or []),
    }


def _create_check_env(root, cfg):
    git_ctx = git.create_context(root)
    is_git = git_ctx.is_git_repo()
    sres = sessions.read_sessions_safe(root, cfg)
    data = sres["data"]
    session_error = sres["error"]
    all_cards = sessions.all_session_card_rel_paths(cfg, data)
    changed_all = (git_ctx.get_status_changed() or []) if is_git else []
    head_files = git_ctx.get_head_files() if is_git else []
    ledger_res = check_ledger(root, cfg)
    return {
        "root": root,
        "cfg": cfg,
        "git": git_ctx,
        "isGit": is_git,
        "sessionsData": data,
        "sessionError": session_error,
        "allCardRels": all_cards,
        "changedAll": changed_all,
        "headFiles": head_files,
        "ledgerRes": ledger_res,
        "ledger": ledger_res["ledger"],
        "sessionCheck": None,
        "hasSessionCheck": False,
        "sharedChecks": {},
    }


def _env_session_check(env):
    if not env["hasSessionCheck"]:
        env["sessionCheck"] = check_sessions(
            env["root"], env["cfg"], env["ledger"], env["sessionsData"], env["sessionError"],
        )
        env["hasSessionCheck"] = True
    return _clone_check(env["sessionCheck"])


def _env_shared_check(env, key, fn):
    if key not in env["sharedChecks"]:
        env["sharedChecks"][key] = fn()
    return _clone_check(env["sharedChecks"][key])


def _run_shared_checks_from_env(env, session_id="default"):
    root = env["root"]
    cfg = env["cfg"]
    is_git = env["isGit"]
    data = env["sessionsData"]
    session_error = env["sessionError"]
    all_cards = env["allCardRels"]
    changed_all = env["changedAll"]
    head_files = env["headFiles"]
    ledger = env["ledger"]
    ledger_res = env["ledgerRes"]
    changed_files = filter_changed_for_session(
        cfg, changed_all, data, all_cards, session_id,
        (ledger or {}).get("activeTasks") or [],
    )
    target_task = resolve_target_task(ledger, session_id, data)
    checks = [
        mk("配置", "pass", f"有效（language={cfg['language']}）"),
        _clone_check(ledger_res["check"]),
    ]
    if session_error or sessions.has_parallel_sessions(data):
        checks.append(_env_session_check(env))
    checks.extend([
        check_render(root, cfg, ledger, session_id, data),
        check_scope_and_touches(cfg, changed_files, head_files, is_git, target_task, all_cards),
        check_docs_map(root, cfg, changed_files, is_git),
        check_new_task_specs(root, cfg, ledger, session_id, data),
        check_intent_gate(root, cfg, changed_files, target_task, env["git"]),
        _env_shared_check(env, "extensions", lambda: check_extensions(root, cfg, False)),
        _env_shared_check(env, "test", lambda: check_test(root, cfg, "test")),
        _env_shared_check(env, "ui", lambda: check_ui(root, cfg)),
        _env_shared_check(env, "residual", lambda: check_residual(root, cfg)),
    ])
    return {
        "checks": checks,
        "ctx": {
            "isGit": is_git,
            "changedFiles": changed_files,
            "allChangedFiles": changed_all,
            "headFiles": head_files,
            "ledger": ledger,
            "targetTask": target_task,
            "sessionId": session_id,
            "sessionsData": data,
            "allCardRels": all_cards,
        },
    }


def run_shared_checks(root, cfg, session_id="default"):
    env = _create_check_env(root, cfg)
    return _run_shared_checks_from_env(env, session_id)


def run_verify_checks(root, cfg, session_id="default"):
    return run_shared_checks(root, cfg, session_id)


def run_finish_checks(root, cfg, session_id="default"):
    env = _create_check_env(root, cfg)
    shared = _run_shared_checks_from_env(env, session_id)
    ctx = shared["ctx"]
    ledger = ctx["ledger"]
    target_task = ctx["targetTask"]
    is_git = ctx["isGit"]
    changed_files = ctx["changedFiles"]
    extras = []
    if target_task:
        lines = []
        if target_task.get("status") != "done":
            lines.append(
                f"提示：目标任务 {target_task.get('id')} 当前状态为 {target_task.get('status')}，"
                "通常应先 flow task done"
            )
        extras.append(mk("收工任务", "pass", f"{target_task.get('id')} {target_task.get('title')}", lines))
    else:
        if session_id == "default":
            missing = "未找到可收工任务（current 为空且无已完成活跃任务）"
        else:
            missing = "未找到可收工任务（当前会话无当前任务且无已完成活跃任务）"
        extras.append(mk("收工任务", "fail", missing))
    in_progress = [
        item["task"].get("id")
        for item in ((ledger or {}).get("activeTasks") or [])
        if item.get("task") and item["task"].get("status") == "in_progress"
        and sessions.effective_owner(item["task"]) == session_id
    ]
    if in_progress:
        extras.append(mk("任务状态", "fail", f"仍存在 in_progress 任务：{', '.join(str(x) for x in in_progress)}"))
    else:
        extras.append(mk("任务状态", "pass", "无 in_progress 任务"))
    if not is_git:
        extras.append(mk("账本同步", "warn", "非 git 仓库，跳过相对 HEAD 的账本同步检查"))
    elif not env["git"].has_head():
        extras.append(mk("账本同步", "warn", "仓库尚无提交，跳过相对 HEAD 的账本同步检查"))
    else:
        card_rel = current_session_task_card_rel(cfg, session_id)
        ledger_changed = any(
            path_overlap(cfg["paths"]["tasksDir"], f)
            or norm_path(f) == norm_path(card_rel)
            for f in changed_files
        )
        if ledger_changed:
            extras.append(mk("账本同步", "pass", "账本改动将与代码同 commit"))
        else:
            card_label = cfg["paths"]["currentTaskFile"] if session_id == "default" else card_rel
            extras.append(mk(
                "账本同步", "fail",
                f"相对 HEAD 没有账本文件改动（{cfg['paths']['tasksDir']}/** 或 "
                f"{card_label}）；任务状态必须与代码同 commit",
            ))
    return {"checks": [*shared["checks"], *extras], "ctx": ctx}


def active_session_ids(data):
    ids = [sessions.DEFAULT_SESSION]
    seen = set(ids)
    items = data.get("sessions") if isinstance(data, dict) and isinstance(data.get("sessions"), list) else []
    for rec in items:
        if not isinstance(rec, dict):
            continue
        sid = rec.get("id")
        if not isinstance(sid, str) or not sid:
            continue
        if sid == sessions.DEFAULT_SESSION or rec.get("status") != "active":
            continue
        if sid not in seen:
            seen.add(sid)
            ids.append(sid)
    return ids


def _session_partition(active_tasks, session_id):
    out = []
    for item in sessions.owned_active_tasks(active_tasks, session_id):
        task = item.get("task")
        if not isinstance(task, dict) or task.get("status") == "done":
            continue
        for t in collect_touches(task):
            if t not in out:
                out.append(t)
    return out


def run_pre_commit_checks(root, cfg):
    git_ctx = git.create_context(root)
    is_git = git_ctx.is_git_repo()
    if not is_git:
        return [mk("暂存区", "fail", "非 git 仓库，无法运行 pre-commit 检查")]
    staged = git_ctx.get_staged_changed() or []
    head_files = git_ctx.get_head_files()
    ledger_res = check_ledger(root, cfg)
    ledger = ledger_res["ledger"]
    sres = sessions.read_sessions_safe(root, cfg)
    data = sres["data"]
    parallel = sessions.has_parallel_sessions(data) or bool(sres["error"])
    all_cards = sessions.all_session_card_rel_paths(cfg, data)
    submit_check = None
    target_session = "default"
    if parallel:
        ids = active_session_ids(data)
        partitions = {
            sid: _session_partition((ledger or {}).get("activeTasks") or [], sid)
            for sid in ids
        }
        owner_set = set()
        all_owners = []
        mixed_lines = []
        mixed = False
        for f in staged:
            if is_shared_doc(cfg, f) or is_ledger_path(cfg, f, all_cards):
                continue
            owners = [
                sid for sid in ids
                if any(path_overlap(p, f) for p in partitions.get(sid) or [])
            ]
            if len(owners) > 1:
                mixed = True
                for sid in owners:
                    if sid not in all_owners:
                        all_owners.append(sid)
                mixed_lines.append(f"{f}：会话 {', '.join(owners)}")
            elif len(owners) == 1:
                owner_set.add(owners[0])
        if mixed or len(owner_set) > 1:
            for sid in owner_set:
                if sid not in all_owners:
                    all_owners.append(sid)
            submit_check = mk(
                "暂存归属", "fail",
                f"暂存改动同时属于多个会话：{', '.join(all_owners)}；请分会话提交",
                mixed_lines,
            )
        elif len(owner_set) == 1:
            target_session = next(iter(owner_set))
            submit_check = mk("暂存归属", "pass", f"会话 {target_session}（暂存文件 {len(staged)} 个）")
        else:
            submit_check = mk("暂存归属", "pass", "共享文档或账本改动，按默认会话检查")
    target_task = resolve_target_task(ledger, target_session, data)
    ledger_only = len(staged) > 0 and all(
        is_ledger_path(cfg, f, all_cards) and not is_shared_doc(cfg, f)
        for f in staged
    )
    me = []
    if submit_check is not None:
        me.append(submit_check)
    if ledger_only and not cfg["hooks"]["allowLedgerOnly"]:
        me.append(mk("账本提交", "fail", "禁止只提交账本文件；请把账本与代码/文档改动放在同一 commit"))
    else:
        if ledger_only:
            msg = "允许单独提交账本（hooks.allowLedgerOnly=true）"
        else:
            msg = f"暂存文件 {len(staged)} 个"
        me.append(mk("账本提交", "pass", msg))
    me.append(ledger_res["check"])
    if parallel:
        me.append(check_sessions(root, cfg, ledger, data, sres["error"]))
    me.append(check_render(root, cfg, ledger, target_session, data))
    me.append(check_scope_and_touches(cfg, staged, head_files, True, target_task, all_cards))
    me.append(check_docs_map(root, cfg, staged, True))
    me.append(check_extensions(root, cfg, True))
    docs_only = len(staged) > 0 and all(re.search(r"\.(md|txt|rst)$", f, re.I) for f in staged)
    if docs_only:
        me.append(mk("测试命令", "skip", "暂存区均为文档（.md/.txt/.rst），跳过测试"))
    elif not staged:
        me.append(mk("测试命令", "skip", "暂存区为空，跳过测试"))
    else:
        me.append(check_test(root, cfg, "fastTest"))
    return me


def run_pre_push_checks(root, cfg):
    # 多会话 pre-push 共享一次全局事实与全局检查结果，会话作用域检查仍逐会话计算
    env = _create_check_env(root, cfg)
    if env["sessionError"]:
        return {"groups": [
            {"sessionId": "default", "checks": _run_shared_checks_from_env(env, "default")["checks"]}
        ]}
    ids = active_session_ids(env["sessionsData"])
    if len(ids) <= 1:
        return {"groups": [
            {"sessionId": "default", "checks": _run_shared_checks_from_env(env, "default")["checks"]}
        ]}
    return {"groups": [
        {"sessionId": sid, "checks": _run_shared_checks_from_env(env, sid)["checks"]}
        for sid in ids
    ]}
