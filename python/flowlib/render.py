# -*- coding: utf-8 -*-
"""CURRENT_TASK.md 派生渲染与契约元信息解析。"""
import posixpath
import re

from .util import norm_path


def collect_touches(task):
    out = []
    for step in (task or {}).get("steps") or []:
        for t in step.get("touches") or []:
            if t not in out:
                out.append(t)
    return out


def render_current_task(task, session_id="default"):
    if not task:
        return "# 当前任务\n\n当前没有进行中的任务。\n"
    lines = []
    lines.append("# 当前任务")
    lines.append("")
    lines.append(f"- 任务 ID: {task.get('id', '')}")
    if session_id != "default":
        lines.append(f"- 会话: {session_id}")
    lines.append(f"- 标题: {task.get('title', '')}")
    lines.append(f"- 状态: {task.get('status', '')}")
    lines.append(f"- 创建日期: {task.get('created', '')}")
    lines.append(f"- 验收标准: {task.get('acceptance', '')}")
    spec = task.get("spec")
    lines.append(f"- SPEC: {spec if isinstance(spec, str) and spec.strip() else '未关联'}")
    contracts = task.get("contracts") if isinstance(task.get("contracts"), list) else []
    lines.append(f"- 契约: {', '.join(str(x) for x in contracts) if contracts else '无'}")
    adr_text = "是" if task.get("requiresAdr") else "否"
    if task.get("adrWaived"):
        adr_text += f"（已豁免: {task.get('adrWaived')}）"
    lines.append(f"- 需要 ADR: {adr_text}")
    lines.append(f"- 基础设施任务: {'是' if task.get('infra') else '否'}")
    if task.get("doneAt"):
        lines.append(f"- 完成日期: {task.get('doneAt')}")
    touches = collect_touches(task)
    lines.append(f"- 预计改动范围: {', '.join(touches) if touches else '无'}")
    lines.append("")
    lines.append("## 步骤")
    lines.append("")
    steps = task.get("steps") if isinstance(task.get("steps"), list) else []
    if not steps:
        lines.append("（无步骤）")
    else:
        for idx, step in enumerate(steps):
            mark = "x" if step.get("status") == "done" else " "
            line = f"- [{mark}] {idx + 1}. {step.get('title', '')}"
            st = step.get("touches") or []
            if st:
                line += f" （范围: {', '.join(str(x) for x in st)}）"
            lines.append(line)
    lines.append("")
    return "\n".join(lines)


def topic_from_contract(file):
    base = posixpath.basename(norm_path(file))
    m = re.fullmatch(r"test_(.+)_contract\.py", base)
    if m:
        return m.group(1)
    m = re.fullmatch(r"(.+)\.contract\.test\.[cm]?[jt]s", base)
    if m:
        return m.group(1)
    return re.sub(r"\.[^.]+$", "", base)


def last_history_entry(text):
    if not text:
        return None
    lines = re.split(r"\r?\n", text)
    start = -1
    for i, line in enumerate(lines):
        if re.match(r"^##\s+", line):
            start = i
    if start < 0:
        return None
    return re.sub(r"\s+$", "", "\n".join(lines[start:]))


def parse_todo_items(text):
    items = []
    if not text:
        return items
    for line in re.split(r"\r?\n", text):
        m = re.match(r"^\s*-\s*\[\s*\]\s+(.+?)\s*$", line)
        if m:
            items.append(m.group(1))
    return items


def normalize_topic_token(raw):
    t = str(raw).strip().strip("`")
    t = norm_path(t)
    if "/" in t:
        t = posixpath.basename(t)
    t = re.sub(r"\.history\.md$", "", t)
    t = re.sub(r"\.md$", "", t)
    return t
