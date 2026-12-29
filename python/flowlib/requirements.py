# -*- coding: utf-8 -*-
"""用户原始需求记录：append-only Markdown 文档，元数据为可扩展 JSON（schema=1）。"""
import json
import os
import secrets

from .util import ensure_dir, locked, norm_path, now_iso, resolve_from_root

REQUIREMENTS_HEADER = "\n".join([
    "# 用户原始需求记录",
    "",
    "> 本文件由 flow start 自动追加，保存用户提供的原始需求全文；历史记录禁止手改。",
    "> 每条记录包含一行可扩展的 JSON 元数据（schema=1，后续新增字段不影响旧记录）。",
    "",
    "",
])


def fence_for(text):
    """计算不会与原文冲突的代码围栏长度，保证原文逐字节保留。"""
    longest = 0
    run = 0
    for ch in text:
        if ch == "`":
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0
    return "`" * max(3, longest + 1)


def make_requirement_id(recorded_at):
    compact = recorded_at.replace("-", "").replace(":", "").replace(".", "")
    return f"req-{compact}-{secrets.token_hex(2)}"


def format_requirement_entry(record):
    """纯函数：把一条需求记录格式化为 Markdown 片段（便于后续扩展字段与单测）。"""
    meta = {
        "schema": 1,
        "id": record["id"],
        "recordedAt": record["recordedAt"],
        "mode": record["mode"],
        "taskId": record["taskId"],
    }
    fence = fence_for(record["text"])
    return "\n".join([
        f"## {record['recordedAt']} · {record['mode']} · {record['id']}",
        "",
        f"<!-- dev-flow-kit:requirement {json.dumps(meta, ensure_ascii=False, separators=(',', ':'))} -->",
        "",
        f"{fence}text",
        record["text"],
        fence,
        "",
        "",
    ])


def _append_requirement_unlocked(root, cfg, text, mode, task_id):
    """调用方已持有 .flow/lock 时的追加写入；文件不存在时先写文件头。"""
    file_rel = norm_path(cfg["paths"]["requirementsFile"])
    file_path = resolve_from_root(root, cfg["paths"]["requirementsFile"])
    recorded_at = now_iso()
    record = {
        "id": make_requirement_id(recorded_at),
        "recordedAt": recorded_at,
        "mode": mode,
        "taskId": task_id,
    }
    entry = format_requirement_entry(dict(record, text=text))
    ensure_dir(os.path.dirname(file_path) or ".")
    existing = None
    if os.path.exists(file_path):
        with open(file_path, "r", encoding="utf-8", errors="replace", newline="") as f:
            existing = f.read()
    if existing is None or existing == "":
        prefix = REQUIREMENTS_HEADER
    elif not existing.endswith("\n"):
        prefix = "\n\n"
    elif not existing.endswith("\n\n"):
        prefix = "\n"
    else:
        prefix = ""
    with open(file_path, "a", encoding="utf-8", newline="\n") as f:
        f.write(prefix + entry)
    record["file"] = file_rel
    return record


def append_requirement(root, cfg, text, mode, task_id):
    """受文件锁保护的追加写入。"""
    flow_dir = resolve_from_root(root, cfg["paths"]["flowDir"])
    with locked(flow_dir):
        return _append_requirement_unlocked(root, cfg, text, mode, task_id)
