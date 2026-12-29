# -*- coding: utf-8 -*-
"""分片任务账本：读写、结构校验、归档。"""
import os
import re

from .util import (
    FlowError, fail, now_iso, today_str, is_date_str, days_between,
    ensure_dir, read_json, write_json_atomic, write_text_atomic, locked,
    resolve_from_root, norm_path,
)
from .render import render_current_task

VALID_STATUS = ["todo", "in_progress", "blocked", "done"]


def tasks_dir(root, cfg):
    return resolve_from_root(root, cfg["paths"]["tasksDir"])


def index_path(root, cfg):
    return os.path.join(tasks_dir(root, cfg), "index.json")


def active_dir(root, cfg):
    return os.path.join(tasks_dir(root, cfg), "active")


def archive_dir(root, cfg):
    return os.path.join(tasks_dir(root, cfg), "archive")


def active_file_path(root, cfg, task_id):
    return os.path.join(active_dir(root, cfg), f"{task_id}.json")


def current_task_path(root, cfg):
    return resolve_from_root(root, cfg["paths"]["currentTaskFile"])


def load_index(root, cfg):
    file = index_path(root, cfg)
    if not os.path.exists(file):
        fail(f"账本索引缺失：{norm_path(cfg['paths']['tasksDir'])}/index.json")
    try:
        return read_json(file)
    except Exception as e:
        fail(f"账本索引解析失败：{e}")


def save_index(root, cfg, index):
    index["updatedAt"] = now_iso()
    write_json_atomic(index_path(root, cfg), index)


def make_index_entry(task):
    entry = {
        "id": task["id"],
        "title": task["title"],
        "status": task["status"],
        "file": f"active/{task['id']}.json",
        "created": task["created"],
    }
    if "session" in task:
        entry["session"] = task["session"]
    return entry


def write_active_task(root, cfg, task):
    write_json_atomic(active_file_path(root, cfg, task["id"]), task)


def render_and_write(root, cfg, index):
    current = None
    if index and index.get("current"):
        entry = None
        for t in index.get("tasks") or []:
            if isinstance(t, dict) and t.get("id") == index["current"]:
                entry = t
                break
        if entry:
            try:
                current = read_json(active_file_path(root, cfg, entry["id"]))
            except Exception:
                current = None
    write_text_atomic(current_task_path(root, cfg), render_current_task(current))


def validate_task_fields(task):
    errors = []
    if not isinstance(task, dict):
        return ["任务必须是 JSON 对象"]
    tid = task.get("id")
    if not isinstance(tid, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", tid) or tid in (".", ".."):
        errors.append("id 非法（需匹配 ^[A-Za-z0-9._-]+$）")
    if not isinstance(task.get("title"), str) or not task["title"].strip():
        errors.append("title 必须是非空字符串")
    if task.get("status") not in VALID_STATUS:
        errors.append(f"status 非法：{task.get('status')}")
    if not isinstance(task.get("acceptance"), str) or not task["acceptance"].strip():
        errors.append("acceptance 必须是非空字符串")
    if not is_date_str(task.get("created")):
        errors.append("created 必须是 YYYY-MM-DD")
    if "spec" in task and not isinstance(task["spec"], str):
        errors.append("spec 必须是字符串")
    if "contracts" in task:
        c = task["contracts"]
        if not isinstance(c, list) or any(not isinstance(x, str) for x in c):
            errors.append("contracts 必须是字符串数组")
    if "requiresAdr" in task and not isinstance(task["requiresAdr"], bool):
        errors.append("requiresAdr 必须是布尔值")
    if "adrWaived" in task and not isinstance(task["adrWaived"], str):
        errors.append("adrWaived 必须是字符串")
    if "infra" in task and not isinstance(task["infra"], bool):
        errors.append("infra 必须是布尔值")
    if "doneAt" in task and not is_date_str(task["doneAt"]):
        errors.append("doneAt 必须是 YYYY-MM-DD")
    if "session" in task and task["session"] is not None and (
        not isinstance(task["session"], str) or not task["session"].strip()
    ):
        errors.append("session 必须是字符串或 null")
    if "completedBy" in task and (
        not isinstance(task["completedBy"], str) or not task["completedBy"].strip()
    ):
        errors.append("completedBy 必须是非空字符串")
    if not isinstance(task.get("steps"), list):
        errors.append("steps 必须是数组")
    else:
        for i, step in enumerate(task["steps"]):
            at = f"steps[{i}]"
            if not isinstance(step, dict):
                errors.append(f"{at} 必须是对象")
                continue
            if "text" in step or "done" in step:
                errors.append(f"{at} 使用了旧版 text/done 字段，请改为 title/status")
            if not isinstance(step.get("title"), str) or not step["title"].strip():
                errors.append(f"{at}.title 必须是非空字符串")
            if step.get("status") not in ("todo", "done"):
                errors.append(f"{at}.status 只能是 todo 或 done")
            touches = step.get("touches")
            if not isinstance(touches, list) or any(not isinstance(x, str) or not x.strip() for x in touches):
                errors.append(f"{at}.touches 必须是非空字符串数组（可为 []）")
    return errors


def load_active_tasks(root, cfg, index):
    out = []
    entries = []
    if isinstance(index, dict) and isinstance(index.get("tasks"), list):
        entries = index["tasks"]
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            continue
        tid = entry["id"]
        try:
            task = read_json(active_file_path(root, cfg, tid))
            out.append({"entry": entry, "task": task})
        except Exception:
            out.append({"entry": entry, "task": None})
    return out


def validate_ledger(root, cfg):
    errors = []
    try:
        index = load_index(root, cfg)
    except FlowError as e:
        return {"ok": False, "errors": [str(e)], "index": None, "activeTasks": []}
    if not isinstance(index, dict):
        return {"ok": False, "errors": ["index.json 必须是 JSON 对象"], "index": None, "activeTasks": []}
    if index.get("version") != 1:
        errors.append("index.version 必须为 1")
    if "current" in index and index["current"] is not None and not isinstance(index["current"], str):
        errors.append("index.current 必须是字符串或 null")
    if not isinstance(index.get("tasks"), list):
        errors.append("index.tasks 必须是数组")
        return {"ok": False, "errors": errors, "index": index, "activeTasks": []}
    seen = {}
    active_tasks = []
    for i, entry in enumerate(index["tasks"]):
        at = f"index.tasks[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"{at} 必须是对象")
            continue
        eid = entry.get("id")
        if not isinstance(eid, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", eid) or eid in (".", ".."):
            errors.append(f"{at}.id 非法")
            continue
        if eid in seen:
            errors.append(f"索引存在重复任务 id：{eid}")
            continue
        seen[eid] = entry
        if not isinstance(entry.get("title"), str) or not entry["title"].strip():
            errors.append(f"{at}.title 必须是非空字符串")
        if entry.get("status") not in VALID_STATUS:
            errors.append(f"{at}.status 非法：{entry.get('status')}")
        if not isinstance(entry.get("created"), str) or not is_date_str(entry["created"]):
            errors.append(f"{at}.created 必须是 YYYY-MM-DD")
        expected_file = f"active/{eid}.json"
        if norm_path(str(entry.get("file") or "")) != expected_file:
            errors.append(f"{at}.file 应为 {expected_file}")
        file = active_file_path(root, cfg, eid)
        if not os.path.exists(file):
            errors.append(f"缺失活跃任务文件：{expected_file}")
            active_tasks.append({"entry": entry, "task": None})
            continue
        try:
            task = read_json(file)
        except Exception as e:
            errors.append(f"{expected_file} 解析失败：{e}")
            active_tasks.append({"entry": entry, "task": None})
            continue
        if isinstance(task, dict):
            for msg in validate_task_fields(task):
                errors.append(f"{expected_file}: {msg}")
            if task.get("id") != eid:
                errors.append(f"{expected_file}: id 与索引不一致")
            if task.get("status") != entry.get("status"):
                errors.append(f"{expected_file}: status 与索引不一致")
            if task.get("title") != entry.get("title"):
                errors.append(f"{expected_file}: title 与索引不一致")
            if task.get("created") != entry.get("created"):
                errors.append(f"{expected_file}: created 与索引不一致")
            entry_has_session = "session" in entry
            task_has_session = "session" in task
            if entry_has_session != task_has_session or (
                entry_has_session and entry.get("session") != task.get("session")
            ):
                errors.append(f"{expected_file}: session 与索引不一致")
        else:
            for msg in validate_task_fields(task):
                errors.append(f"{expected_file}: {msg}")
        active_tasks.append({"entry": entry, "task": task})

    cur = index.get("current")
    if cur is not None and cur not in seen:
        errors.append(f"index.current 指向不存在的任务：{cur}")

    adir = active_dir(root, cfg)
    if os.path.isdir(adir):
        for name in os.listdir(adir):
            if not name.endswith(".json"):
                continue
            tid = name[:-5]
            if tid not in seen:
                errors.append(f"存在未登记索引的孤立活跃任务文件：active/{name}")

    ardir = archive_dir(root, cfg)
    archived_ids = set()
    if os.path.isdir(ardir):
        for name in os.listdir(ardir):
            if not name.endswith(".json"):
                continue
            try:
                arr = read_json(os.path.join(ardir, name))
            except Exception as e:
                errors.append(f"归档文件 archive/{name} 解析失败：{e}")
                continue
            if not isinstance(arr, list):
                errors.append(f"归档文件 archive/{name} 必须是数组")
                continue
            for idx, task in enumerate(arr):
                for msg in validate_task_fields(task):
                    errors.append(f"archive/{name}[{idx}]: {msg}")
                if isinstance(task, dict) and isinstance(task.get("id"), str):
                    tid = task["id"]
                    if tid in seen or tid in archived_ids:
                        errors.append(f"任务 id 重复出现在归档：{tid}")
                    archived_ids.add(tid)
    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "index": index,
        "activeTasks": active_tasks,
    }


def archive_tasks(root, cfg, days=None, all_flag=False):
    flow_dir = resolve_from_root(root, cfg["paths"]["flowDir"])
    with locked(flow_dir):
        index = load_index(root, cfg)
        threshold = cfg["archive"]["afterDays"] if days is None else days
        eligible = []
        for entry in index.get("tasks") or []:
            if not isinstance(entry, dict) or entry.get("status") != "done":
                continue
            try:
                task = read_json(active_file_path(root, cfg, entry["id"]))
            except Exception:
                continue
            if not all_flag:
                if not task.get("doneAt"):
                    continue
                if not (days_between(task["doneAt"]) > threshold):
                    continue
            eligible.append({"entry": entry, "task": task})
        if not eligible:
            return {"archived": [], "index": index}
        groups = {}
        for item in eligible:
            task = item["task"]
            base = task.get("doneAt") or task.get("created") or today_str()
            month = str(base)[:7]
            if not re.fullmatch(r"\d{4}-\d{2}", month):
                month = today_str()[:7]
            groups.setdefault(month, []).append(task)
        writes = []
        for month, tasks in groups.items():
            file = os.path.join(archive_dir(root, cfg), f"{month}.json")
            arr = []
            if os.path.exists(file):
                try:
                    arr = read_json(file)
                except Exception as e:
                    fail(f"归档文件 archive/{month}.json 解析失败：{e}")
                if not isinstance(arr, list):
                    fail(f"归档文件 archive/{month}.json 必须是数组")
            for task in tasks:
                pos = -1
                for i, old in enumerate(arr):
                    if isinstance(old, dict) and old.get("id") == task.get("id"):
                        pos = i
                        break
                if pos >= 0:
                    arr[pos] = task
                else:
                    arr.append(task)
            writes.append({"file": file, "arr": arr})
        for w in writes:
            write_json_atomic(w["file"], w["arr"])
        archived_ids = [x["task"]["id"] for x in eligible]
        archived_set = set(archived_ids)
        index["tasks"] = [e for e in index.get("tasks") or [] if not (isinstance(e, dict) and e.get("id") in archived_set)]
        if index.get("current") in archived_set:
            index["current"] = None
        for item in eligible:
            file = active_file_path(root, cfg, item["task"]["id"])
            if os.path.exists(file):
                os.unlink(file)
        save_index(root, cfg, index)
        render_and_write(root, cfg, index)
        try:
            from . import sessions
            sfile = sessions.sessions_path(root, cfg)
            if os.path.exists(sfile):
                sres = sessions.read_sessions_safe(root, cfg)
                if not sres["error"]:
                    changed = False
                    now = now_iso()
                    for rec in (sres["data"].get("sessions") or []):
                        if not isinstance(rec, dict) or rec.get("id") == sessions.DEFAULT_SESSION:
                            continue
                        if isinstance(rec.get("currentTaskId"), str) and rec.get("currentTaskId") in archived_set:
                            rec["currentTaskId"] = None
                            rec["updatedAt"] = now
                            changed = True
                    if changed:
                        sessions.save_sessions(root, cfg, sres["data"])
        except Exception:
            pass
        return {"archived": archived_ids, "index": index}


def collect_all_ids(root, cfg):
    ids = set()
    idx_file = index_path(root, cfg)
    if os.path.exists(idx_file):
        try:
            idx = read_json(idx_file)
            for t in idx.get("tasks") or []:
                if isinstance(t, dict) and t.get("id"):
                    ids.add(t["id"])
        except Exception:
            pass
    adir = active_dir(root, cfg)
    if os.path.isdir(adir):
        for name in os.listdir(adir):
            if name.endswith(".json"):
                ids.add(name[:-5])
    ardir = archive_dir(root, cfg)
    if os.path.isdir(ardir):
        for name in os.listdir(ardir):
            if not name.endswith(".json"):
                continue
            try:
                arr = read_json(os.path.join(ardir, name))
                if isinstance(arr, list):
                    for t in arr:
                        if isinstance(t, dict) and t.get("id"):
                            ids.add(t["id"])
            except Exception:
                pass
    return ids


def next_task_id(root, cfg):
    ids = collect_all_ids(root, cfg)
    max_n = 0
    for tid in ids:
        m = re.fullmatch(r"T(\d+)", str(tid))
        if m:
            max_n = max(max_n, int(m.group(1)))
    n = max_n + 1
    while f"T{n}" in ids:
        n += 1
    return f"T{n}"


def init_ledger_dir(root, cfg):
    ensure_dir(active_dir(root, cfg))
    ensure_dir(archive_dir(root, cfg))
    ensure_dir(os.path.join(tasks_dir(root, cfg), "legacy"))
