# -*- coding: utf-8 -*-
"""并行会话：会话文件、任务归属、任务卡与分区校验（与 Node 版同构）。"""
from datetime import datetime, timezone
import os
import posixpath
import re
import secrets

from .util import (
    fail, now_iso, norm_path, path_overlap, ensure_dir, read_json,
    read_text_if_exists, write_json_atomic, write_text_atomic, resolve_from_root,
)
from .render import render_current_task, collect_touches
from . import ledger

DEFAULT_SESSION = "default"
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")


def is_valid_session_id(value):
    return isinstance(value, str) and SESSION_ID_RE.fullmatch(value) is not None


def sessions_path(root, cfg):
    return os.path.join(resolve_from_root(root, cfg["paths"]["flowDir"]), "sessions.json")


def default_session_record():
    now = now_iso()
    return {
        "id": DEFAULT_SESSION,
        "status": "active",
        "currentTaskId": None,
        "createdAt": now,
        "updatedAt": now,
        "closedAt": None,
    }


def default_sessions_data():
    return {"version": 1, "sessions": [default_session_record()]}


def ensure_default_session(data):
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), list):
        return False
    if any(isinstance(s, dict) and s.get("id") == DEFAULT_SESSION for s in data["sessions"]):
        return False
    data["sessions"].insert(0, default_session_record())
    return True


def read_sessions_safe(root, cfg):
    file = sessions_path(root, cfg)
    if not os.path.exists(file):
        return {"data": default_sessions_data(), "exists": False, "error": None, "defaultAdded": False}
    try:
        data = read_json(file)
        if not isinstance(data, dict) or not isinstance(data.get("sessions"), list):
            return {
                "data": default_sessions_data(), "exists": True,
                "error": "sessions.json 结构无效：需要包含 sessions 数组的对象", "defaultAdded": False,
            }
        default_added = ensure_default_session(data)
        return {"data": data, "exists": True, "error": None, "defaultAdded": default_added}
    except Exception as e:
        return {
            "data": default_sessions_data(), "exists": True,
            "error": f"sessions.json 解析失败：{e}", "defaultAdded": False,
        }


def load_sessions_strict(root, cfg):
    res = read_sessions_safe(root, cfg)
    if res["error"]:
        fail(res["error"], 1)
    return res["data"]


def save_sessions(root, cfg, data):
    data["version"] = 1
    write_json_atomic(sessions_path(root, cfg), data)


def get_session(data, sid):
    sessions = data.get("sessions") if isinstance(data, dict) else None
    if not isinstance(sessions, list):
        return None
    for rec in sessions:
        if isinstance(rec, dict) and rec.get("id") == sid:
            return rec
    return None


def create_session_record(sid):
    now = now_iso()
    return {
        "id": sid,
        "status": "active",
        "currentTaskId": None,
        "createdAt": now,
        "updatedAt": now,
        "closedAt": None,
    }


def generate_session_id(data):
    while True:
        compact = now_iso().replace("-", "").replace(":", "").replace(".", "").replace("T", "-", 1)
        sid = f"s-{compact[:8]}-{compact[9:15]}-{secrets.token_hex(2)}"
        if is_valid_session_id(sid) and not get_session(data, sid):
            return sid


def init_sessions_locked(root, cfg):
    res = read_sessions_safe(root, cfg)
    if res["error"]:
        fail(res["error"], 1)
    changed = (not res["exists"]) or res["defaultAdded"]
    if changed:
        save_sessions(root, cfg, res["data"])
    return res["data"]


def ensure_session_for_command(data, sid, auto_create=False):
    if not is_valid_session_id(sid):
        fail(f"会话 ID 非法：{sid}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{{0,31}}$）", 2)
    ensure_default_session(data)
    rec = get_session(data, sid)
    if rec is not None:
        if rec.get("status") != "active":
            fail(f"会话已关闭：{sid}", 2)
        return {"record": rec, "created": False}
    if not auto_create:
        fail(f"会话不存在：{sid}，请先运行 flow session new --id {sid}", 2)
    created = create_session_record(sid)
    data["sessions"].append(created)
    return {"record": created, "created": True}


def resolve_existing_session(root, cfg, sid):
    if not is_valid_session_id(sid):
        fail(f"会话 ID 非法：{sid}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{{0,31}}$）", 2)
    res = read_sessions_safe(root, cfg)
    if res["error"]:
        fail(res["error"], 1)
    rec = get_session(res["data"], sid)
    if rec is None:
        fail(f"会话不存在：{sid}，请先运行 flow session new --id {sid}", 2)
    if rec.get("status") != "active":
        fail(f"会话已关闭：{sid}", 2)
    return {"record": rec, "data": res["data"], "defaultAdded": res["defaultAdded"]}


def current_task_id_for_session(session_id, index, data):
    if session_id == DEFAULT_SESSION:
        if isinstance(index, dict) and index.get("current"):
            return index.get("current")
        return None
    rec = get_session(data, session_id)
    if rec and rec.get("currentTaskId"):
        return rec.get("currentTaskId")
    return None


def session_card_rel(cfg, session_id):
    rel = norm_path(cfg["paths"]["currentTaskFile"])
    if session_id == DEFAULT_SESSION:
        return rel
    directory = posixpath.dirname(rel)
    base = posixpath.basename(rel)
    stem, ext = posixpath.splitext(base)
    name = f"{stem}.{session_id}{ext}"
    return name if directory == "." else posixpath.join(directory, name)


def session_card_path(root, cfg, session_id):
    return resolve_from_root(root, session_card_rel(cfg, session_id))


def all_session_card_rel_paths(cfg, data):
    out = []
    seen = set()
    sessions = data.get("sessions") if isinstance(data, dict) else None
    if not isinstance(sessions, list) or not sessions:
        sessions = [{"id": DEFAULT_SESSION}]
    for rec in sessions:
        if not isinstance(rec, dict):
            continue
        sid = rec.get("id")
        if not isinstance(sid, str) or not sid:
            continue
        rel = session_card_rel(cfg, sid)
        if rel not in seen:
            seen.add(rel)
            out.append(rel)
    return out


def read_task_for_card(root, cfg, tid):
    if not tid:
        return None
    try:
        task = read_json(ledger.active_file_path(root, cfg, tid))
        if not isinstance(task, dict):
            return None
        return task
    except Exception:
        return None


def render_session_task_card(root, cfg, index, data, session_id):
    tid = current_task_id_for_session(session_id, index, data)
    task = read_task_for_card(root, cfg, tid)
    rel = session_card_rel(cfg, session_id)
    path = session_card_path(root, cfg, session_id)
    ensure_dir(os.path.dirname(path))
    write_text_atomic(path, render_current_task(task, session_id))
    return rel


def effective_owner(task):
    if not isinstance(task, dict):
        return None
    if "session" in task:
        return task.get("session")
    return DEFAULT_SESSION


def owned_active_tasks(active_tasks, session_id):
    out = []
    for item in active_tasks or []:
        if not isinstance(item, dict):
            continue
        task = item.get("task")
        if isinstance(task, dict) and effective_owner(task) == session_id:
            out.append(item)
    return out


def _partition_pairs(active_tasks, candidate_task=None):
    entries = []
    for item in active_tasks or []:
        if not isinstance(item, dict):
            continue
        task = item.get("task")
        if not isinstance(task, dict):
            continue
        if task.get("status") == "done":
            continue
        owner = effective_owner(task)
        if not isinstance(owner, str) or not owner:
            continue
        entries.append({"owner": owner, "task": task})
    if isinstance(candidate_task, dict):
        owner = effective_owner(candidate_task)
        if isinstance(owner, str) and owner:
            entries.append({"owner": owner, "task": candidate_task})
    pairs = []
    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            a = entries[i]
            b = entries[j]
            if a["owner"] == b["owner"]:
                continue
            for pa in collect_touches(a["task"]):
                for pb in collect_touches(b["task"]):
                    if not path_overlap(pa, pb):
                        continue
                    pairs.append({
                        "owner1": a["owner"], "taskId1": str(a["task"].get("id", "")),
                        "path1": pa, "owner2": b["owner"],
                        "taskId2": str(b["task"].get("id", "")), "path2": pb,
                    })
    return pairs


def find_partition_conflicts(active_tasks, candidate_task=None):
    messages = set()
    for p in _partition_pairs(active_tasks, candidate_task):
        messages.add(
            f"分区重叠：会话 {p['owner1']}（任务 {p['taskId1']}）的 {p['path1']} 与 "
            f"会话 {p['owner2']}（任务 {p['taskId2']}）的 {p['path2']}"
        )
    return sorted(messages)


def assert_no_partition_conflict(active_tasks, session_id, candidate_task=None):
    for p in _partition_pairs(active_tasks, candidate_task):
        if p["owner1"] != session_id and p["owner2"] != session_id:
            continue
        if p["owner1"] == session_id:
            fail(
                f"会话分区冲突：{p['path1']} 与 会话 {p['owner2']}（任务 {p['taskId2']}）的 {p['path2']} 重叠",
                2,
            )
        fail(
            f"会话分区冲突：{p['path2']} 与 会话 {p['owner1']}（任务 {p['taskId1']}）的 {p['path1']} 重叠",
            2,
        )


def has_parallel_sessions(data):
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), list):
        return False
    return any(
        isinstance(s, dict) and isinstance(s.get("id"), str) and s.get("id") != DEFAULT_SESSION
        for s in data["sessions"]
    )


def validate_sessions(root, cfg, ledger_res, data):
    errors = []
    warnings = []
    if not isinstance(data, dict):
        return {"errors": ["sessions.json 必须是 JSON 对象"], "warnings": warnings}
    version = data.get("version")
    if isinstance(version, bool) or version != 1:
        errors.append("sessions.version 必须为 1")
    if not isinstance(data.get("sessions"), list):
        errors.append("sessions 必须是数组")
        return {"errors": errors, "warnings": warnings}
    seen = set()
    records = {}
    active_ids = set()
    closed_ids = set()
    for i, rec in enumerate(data["sessions"]):
        at = f"sessions[{i}]"
        if not isinstance(rec, dict):
            errors.append(f"{at} 必须是对象")
            continue
        sid = rec.get("id")
        if not is_valid_session_id(sid):
            errors.append(f"{at}.id 非法：{sid}")
        elif sid in seen:
            errors.append(f"会话 ID 重复：{sid}")
        else:
            seen.add(sid)
        if rec.get("status") not in ("active", "closed"):
            errors.append(f"{at}.status 非法：{rec.get('status')}")
        current_tid = rec.get("currentTaskId")
        if "currentTaskId" not in rec or (
            current_tid is not None and (not isinstance(current_tid, str) or not current_tid.strip())
        ):
            errors.append(f"{at}.currentTaskId 必须是 null 或非空字符串")
        if not isinstance(rec.get("createdAt"), str) or not rec["createdAt"].strip():
            errors.append(f"{at}.createdAt 必须是非空字符串")
        if not isinstance(rec.get("updatedAt"), str) or not rec["updatedAt"].strip():
            errors.append(f"{at}.updatedAt 必须是非空字符串")
        closed_at = rec.get("closedAt")
        if "closedAt" not in rec or (
            closed_at is not None and (not isinstance(closed_at, str) or not closed_at.strip())
        ):
            errors.append(f"{at}.closedAt 必须是 null 或非空字符串")
        if isinstance(sid, str):
            if sid not in records:
                records[sid] = rec
            if rec.get("status") == "active":
                active_ids.add(sid)
            if rec.get("status") == "closed":
                closed_ids.add(sid)
        if rec.get("status") == "closed" and rec.get("currentTaskId") is not None:
            errors.append(f"已关闭会话仍有当前任务：{sid}")
    if DEFAULT_SESSION not in seen:
        errors.append("缺少 default 会话")
    else:
        default_rec = records.get(DEFAULT_SESSION)
        if not default_rec or default_rec.get("status") != "active":
            errors.append("default 会话必须保持 active")

    ledger_usable = isinstance(ledger_res, dict) and isinstance(ledger_res.get("index"), dict)
    active_tasks = ledger_res.get("activeTasks") if isinstance(ledger_res, dict) and isinstance(ledger_res.get("activeTasks"), list) else []
    tasks_by_id = {}
    if ledger_usable:
        for item in active_tasks:
            task = item.get("task") if isinstance(item, dict) else None
            if not isinstance(task, dict):
                continue
            tid = task.get("id") if isinstance(task.get("id"), str) else ""
            if isinstance(task.get("id"), str) and task["id"] not in tasks_by_id:
                tasks_by_id[task["id"]] = task
            owner = effective_owner(task)
            if isinstance(owner, str) and owner:
                if owner not in seen:
                    errors.append(f"任务 {tid} 归属未知会话：{owner}")
                elif owner not in active_ids:
                    errors.append(f"任务 {tid} 归属已关闭会话：{owner}")
            if "completedBy" in task:
                cb = task.get("completedBy")
                if not isinstance(cb, str) or not cb.strip():
                    errors.append(f"任务 {tid} 的 completedBy 必须是非空字符串")
                elif cb not in seen:
                    errors.append(f"任务 {tid} 的 completedBy 引用未知会话：{cb}")
        for rec in data["sessions"]:
            if not isinstance(rec, dict) or rec.get("status") != "active" or rec.get("id") == DEFAULT_SESSION:
                continue
            tid = rec.get("currentTaskId")
            if isinstance(tid, str) and tid:
                task = tasks_by_id.get(tid)
                if task is None:
                    errors.append(f"会话 {rec.get('id')} 的当前任务不存在：{tid}")
                else:
                    if effective_owner(task) != rec.get("id"):
                        errors.append(f"会话 {rec.get('id')} 的当前任务 {tid} 归属不一致")
                    if task.get("status") == "done":
                        errors.append(f"会话 {rec.get('id')} 的当前任务已完成：{tid}")
            task = tasks_by_id.get(tid) if isinstance(tid, str) and tid else None
            rel = session_card_rel(cfg, rec.get("id"))
            existing = read_text_if_exists(session_card_path(root, cfg, rec.get("id")))
            expected = render_current_task(task, rec.get("id"))
            if existing is None:
                errors.append(f"缺少会话任务卡：{rel}")
            elif existing != expected:
                errors.append(f"{rel} 与会话账本不一致")
        for msg in find_partition_conflicts(active_tasks):
            errors.append(msg)
    return {"errors": errors, "warnings": warnings}
