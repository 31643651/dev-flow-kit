# -*- coding: utf-8 -*-
"""start 命令：重建会话上下文（纯读、异常降级警告）。"""
import json
import os
import re

from .util import read_text_if_exists, resolve_from_root, norm_path, fail, locked
from .config import try_load_config
from . import ledger
from . import sessions
from .render import (
    render_current_task, topic_from_contract, last_history_entry,
    parse_todo_items, normalize_topic_token,
)
from . import gitutil as git
from .args import parse_args
from . import requirements


def _goldens_summary(file):
    if not os.path.exists(file):
        return {"exists": False, "cases": None, "parseError": False}
    try:
        with open(file, "r", encoding="utf-8", errors="replace") as f:
            data = json.loads(f.read())
        if isinstance(data, list):
            cases = data
        elif isinstance(data, dict) and isinstance(data.get("cases"), list):
            cases = data["cases"]
        else:
            cases = None
        return {"exists": True, "cases": cases, "parseError": False}
    except Exception:
        return {"exists": True, "cases": None, "parseError": True}


def cmd_start(root, args, session_id="default"):
    opts, pos = parse_args(args, booleans=["recover"])
    if len(pos) != 1 or not pos[0].strip():
        fail("用法：flow start [--recover] <用户原始需求文本>", 2)
    requirement_text = pos[0]
    recover = opts.get("recover") is True
    loaded = try_load_config(root)
    cfg = loaded["config"]
    if not loaded["exists"]:
        print("警告：未找到 flow.config.json，使用默认配置继续（建议先运行 flow init）")
    elif loaded["error"]:
        print(f"警告：配置无效（{loaded['error']}），使用默认配置继续")

    out = []
    out.append("# 会话开场")
    out.append(f"模式: {'恢复（上下文压缩后）' if recover else '常规'}")
    if session_id != "default":
        out.append(f"会话: {session_id}")
    out.append("")
    if recover:
        out.append("> 恢复模式：检测到上下文压缩或新会话。请立即停止正在进行的修改，以本输出与磁盘文件为准；")
        out.append("> 若你的记忆与任务卡/SPEC/history 冲突，先向用户报告差异，等待确认后再继续。")
        out.append("")

    index = None
    task = None
    requirement_record = None
    ledger_warning = None
    current_pointer = None
    with locked(resolve_from_root(root, cfg["paths"]["flowDir"])):
        if not sessions.is_valid_session_id(session_id):
            fail(f"会话 ID 非法：{session_id}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{{0,31}}$）", 2)
        sres = sessions.read_sessions_safe(root, cfg)
        if sres["error"]:
            fail(sres["error"], 1)
        sdata = sres["data"]
        sessions.ensure_default_session(sdata)
        created_session = False
        rec = sessions.get_session(sdata, session_id)
        if session_id != "default":
            if rec is not None:
                if rec.get("status") != "active":
                    fail(f"会话已关闭：{session_id}", 2)
            else:
                rec = sessions.create_session_record(session_id)
                sdata["sessions"].append(rec)
                created_session = True
        active_tasks = []
        try:
            index = ledger.load_index(root, cfg)
            active_tasks = ledger.load_active_tasks(root, cfg, index)
        except Exception as e:
            index = None
            active_tasks = []
            ledger_warning = f"警告：账本读取失败（{e}），以下任务信息可能不完整"
        current_pointer = sessions.current_task_id_for_session(session_id, index, sdata)
        if current_pointer:
            for item in active_tasks:
                t = item.get("task")
                if isinstance(t, dict) and t.get("id") == current_pointer:
                    task = t
                    break
        try:
            requirement_record = requirements._append_requirement_unlocked(
                root, cfg, requirement_text, "recover" if recover else "normal",
                task.get("id") if isinstance(task, dict) else None,
            )
        except Exception as e:
            fail(f"原始需求记录写入失败：{e}", 1)
        if created_session or (sres["exists"] and sres["defaultAdded"]):
            sessions.save_sessions(root, cfg, sdata)
        if created_session and session_id != "default":
            sessions.render_session_task_card(root, cfg, index, sdata, session_id)

    if ledger_warning:
        out.append(ledger_warning)
        out.append("")

    out.append("## 需求记录")
    out.append("")
    out.append(f"- 文件: {requirement_record['file']}")
    out.append(f"- 记录 ID: {requirement_record['id']}")
    out.append(f"- 模式: {requirement_record['mode']}")
    out.append(f"- 任务 ID: {requirement_record['taskId'] if requirement_record['taskId'] is not None else '（无）'}")
    out.append("")
    out.append("### 用户原始需求")
    out.append("")
    out.append(requirement_text)
    out.append("")

    out.append("## 任务卡")
    out.append("")
    if not task:
        out.append("当前没有当前任务。使用 flow task add 登记任务，或 flow task list 查看活跃任务。")
        if current_pointer:
            out.append(f"（index.current={current_pointer} 指向的任务文件缺失或无效）")
        out.append("")
    else:
        body = re.sub(r"^# 当前任务\r?\n\r?\n", "", render_current_task(task, session_id), count=1).rstrip()
        out.append(body)
        out.append("")

    out.append("## SPEC 摘要")
    out.append("")
    spec_rel = None
    history_rel = None
    spec = task.get("spec") if isinstance(task, dict) else None
    if isinstance(spec, str) and spec.strip():
        spec_rel = norm_path(spec.strip())
        if spec_rel.endswith(".md"):
            history_rel = spec_rel[:-3] + ".history.md"
        else:
            history_rel = spec_rel + ".history.md"
        spec_text = read_text_if_exists(resolve_from_root(root, spec_rel))
        if spec_text is None:
            out.append(f"（SPEC 文件缺失：{spec_rel}）")
        else:
            out.append(spec_text.rstrip())
    else:
        out.append("（任务未关联 SPEC）")
    out.append("")

    out.append("## history 最后一条")
    out.append("")
    if history_rel:
        history_text = read_text_if_exists(resolve_from_root(root, history_rel))
        if history_text is None:
            out.append(f"（history 文件缺失：{history_rel}）")
        else:
            last = last_history_entry(history_text)
            if last is None:
                out.append(f"（{history_rel} 中没有 ## 开头的条目）")
            else:
                out.append(last)
    else:
        out.append("（无）")
    out.append("")

    out.append("## 契约元信息")
    out.append("")
    missing_items = []
    contracts = task.get("contracts") if isinstance(task, dict) and isinstance(task.get("contracts"), list) else []
    if not contracts:
        out.append("（任务未关联契约）")
    else:
        for c in contracts:
            rel = norm_path(c)
            full = resolve_from_root(root, rel)
            exists = os.path.isfile(full)
            out.append(f"- 契约测试: {rel} [{'存在' if exists else '缺失'}]")
            if not exists:
                missing_items.append(f"缺少契约测试：{rel}")
            topic = topic_from_contract(rel)
            goldens_rel = f"{norm_path(cfg['paths']['goldensDir'])}/{topic}.json"
            g = _goldens_summary(resolve_from_root(root, goldens_rel))
            if not g["exists"]:
                out.append(f"- goldens: {goldens_rel} [缺失]")
                missing_items.append(f"缺少 goldens：{goldens_rel}")
            elif g["parseError"]:
                out.append(f"- goldens: {goldens_rel} [存在但解析失败]")
                missing_items.append(f"goldens 无法解析：{goldens_rel}")
            else:
                n = "未知" if g["cases"] is None else str(len(g["cases"]))
                out.append(f"- goldens: {goldens_rel} [存在，用例 {n} 条]")
    out.append("")

    out.append("## 未完成步骤")
    out.append("")
    unfinished = []
    if task:
        for i, step in enumerate(task.get("steps") or []):
            if step.get("status") != "done":
                unfinished.append((i, step))
    if not unfinished:
        out.append("（无）")
    else:
        for i, step in unfinished:
            out.append(f"- [ ] {i + 1}. {step.get('title', '')}")
    out.append("")

    out.append("## 残缺清单")
    out.append("")
    if not task:
        missing_items.append("没有当前任务")
    if task and not spec_rel:
        missing_items.append("任务未关联 SPEC")
    if spec_rel and read_text_if_exists(resolve_from_root(root, spec_rel)) is None:
        missing_items.append(f"缺少 SPEC：{spec_rel}")
    todo_path = os.path.join(resolve_from_root(root, cfg["paths"]["specsDir"]), "_todo.md")
    todo_items = [normalize_topic_token(x) for x in parse_todo_items(read_text_if_exists(todo_path) or "")]
    for item in missing_items:
        out.append(f"- {item}")
    out.append(f"- _todo.md 未勾选项：{len(todo_items)} 个")
    for t in todo_items:
        out.append(f"  - [ ] {t}")
    out.append("")

    out.append("## git 快照")
    out.append("")
    if not git.is_git_repo(root):
        out.append("非 git 仓库（无 git 快照）")
    else:
        info = git.branch_and_head(root)
        changed = git.get_status_changed(root) or []
        out.append(f"- 分支: {info['branch'] or '(未知)'}")
        out.append(f"- 最近提交: {info['hash'] + ' ' + info['subject'] if info['hash'] else '(无提交)'}")
        out.append(f"- 工作区改动: {len(changed)} 个文件")
        for f in changed[:20]:
            out.append(f"  - {f}")
        if len(changed) > 20:
            out.append(f"  - ...（其余 {len(changed) - 20} 个省略）")
    out.append("")

    print("\n".join(out))
    return 0
