# -*- coding: utf-8 -*-
"""migrate 命令：旧版单文件 tasks.json 一次性迁移为分片账本。"""
import os
import re
import shutil

from .util import (
    fail, now_iso, today_str, is_date_str, ensure_dir, read_json,
    write_json_atomic, locked, resolve_from_root, norm_path,
)
from .config import try_load_config
from . import ledger
from . import sessions
from .args import parse_args, last_value

STATUS_ALIASES = {
    "todo": "todo", "pending": "todo", "open": "todo",
    "in_progress": "in_progress", "doing": "in_progress", "active": "in_progress",
    "blocked": "blocked",
    "done": "done", "completed": "done", "complete": "done",
}


def _normalize_legacy_status(raw):
    if isinstance(raw, dict) and isinstance(raw.get("status"), str):
        key = raw["status"].strip().lower()
        if key in STATUS_ALIASES:
            return STATUS_ALIASES[key]
    if isinstance(raw, dict) and raw.get("done") is True:
        return "done"
    return "todo"


def _normalize_legacy_steps(raw_steps):
    if not isinstance(raw_steps, list):
        return []
    out = []
    for step in raw_steps:
        if isinstance(step, str):
            title = step.strip()
            if title:
                out.append({"title": title, "status": "todo", "touches": []})
            continue
        if not isinstance(step, dict):
            continue
        if "title" in step:
            raw_title = step.get("title")
        elif "text" in step:
            raw_title = step.get("text")
        else:
            raw_title = step.get("name")
        title = raw_title.strip() if isinstance(raw_title, str) and raw_title.strip() else "步骤"
        done = step.get("status") == "done" or step.get("done") is True
        raw_touches = step.get("touches")
        if isinstance(raw_touches, list):
            touches = [x.strip() for x in raw_touches if isinstance(x, str) and x.strip()]
        else:
            touches = []
        out.append({"title": title, "status": "done" if done else "todo", "touches": touches})
    return out


def _meta_date(value):
    if is_date_str(value):
        return value
    if isinstance(value, str) and is_date_str(value[:10]):
        return value[:10]
    return None


def cmd_migrate(root, args):
    opts, pos = parse_args(args, values=["from"])
    if pos:
        fail("migrate 不接受位置参数", 2)
    loaded = try_load_config(root)
    if loaded["exists"] and loaded["error"]:
        fail(f"flow.config.json 无效：{loaded['error']}", 2)
    cfg = loaded["config"]
    if not loaded["exists"]:
        print("提示：未找到 flow.config.json，使用默认 node 配置执行迁移（可随后运行 flow init）")
    if os.path.exists(ledger.index_path(root, cfg)):
        rel = norm_path(os.path.relpath(ledger.index_path(root, cfg), root))
        fail(f"分片账本已存在（{rel}），拒绝覆盖", 1)
    from_rel = last_value(opts.get("from")) if opts.get("from") else "tasks.json"
    source_path = resolve_from_root(root, from_rel)
    if not os.path.isfile(source_path):
        fail(f"旧账本文件不存在：{from_rel}", 1)
    try:
        raw_data = read_json(source_path)
    except Exception as e:
        fail(f"旧账本解析失败：{e}", 1)
    if not isinstance(raw_data, dict) or not isinstance(raw_data.get("tasks"), list):
        fail("旧账本格式无效：需要包含 tasks 数组的 JSON 对象", 1)

    flow_dir = resolve_from_root(root, cfg["paths"]["flowDir"])
    summary = None
    with locked(flow_dir):
        if os.path.exists(ledger.index_path(root, cfg)):
            fail("分片账本已存在，拒绝覆盖", 1)
        ledger.init_ledger_dir(root, cfg)
        legacy_dir = os.path.join(ledger.tasks_dir(root, cfg), "legacy")
        ensure_dir(legacy_dir)
        backup_file = os.path.join(legacy_dir, "tasks.backup.json")
        if os.path.exists(backup_file):
            stamp = re.sub(r"\.\d+Z$", "", now_iso()).replace("-", "").replace(":", "").replace("T", "-")
            base = f"tasks.backup.{stamp}"
            backup_file = os.path.join(legacy_dir, f"{base}.json")
            n = 1
            while os.path.exists(backup_file):
                backup_file = os.path.join(legacy_dir, f"{base}-{n}.json")
                n += 1
        shutil.copyfile(source_path, backup_file)

        used = set()
        warnings = []
        active_tasks = []
        index_entries = []
        archive_groups = {}

        for idx, raw in enumerate(raw_data["tasks"]):
            item = raw if isinstance(raw, dict) else {}
            raw_id = item.get("id").strip() if isinstance(item.get("id"), str) else ""
            tid = raw_id
            if not re.fullmatch(r"[A-Za-z0-9._-]+", tid) or tid in (".", ".."):
                warnings.append(f"第 {idx + 1} 个任务缺少合法 id，已自动生成")
                tid = ""
            if not tid:
                n = idx + 1
                while f"T{n}" in used:
                    n += 1
                tid = f"T{n}"
            elif tid in used:
                warnings.append(f"任务 id 重复：{tid}，已改名")
                n = 2
                cand = f"{tid}-{n}"
                while cand in used:
                    n += 1
                    cand = f"{tid}-{n}"
                tid = cand
            used.add(tid)

            raw_title = item.get("title")
            if isinstance(raw_title, str) and raw_title.strip():
                title = raw_title
            else:
                title = "未命名任务"
                warnings.append(f"{tid}: title 为空，已填占位")
            if isinstance(item.get("acceptance"), list):
                acceptance = "；".join(str(x) for x in item["acceptance"]).strip()
            elif item.get("acceptance") is not None:
                acceptance = str(item["acceptance"]).strip()
            else:
                acceptance = ""
            if not acceptance:
                acceptance = "待补充验收标准"
                warnings.append(f"{tid}: acceptance 为空，已填占位")
            created = _meta_date(item.get("created"))
            if not created:
                created = today_str()
                warnings.append(f"{tid}: created 缺失或非法，已使用 {created}")
            status = _normalize_legacy_status(item)
            steps = _normalize_legacy_steps(item.get("steps"))
            task = {
                "id": tid, "title": title, "status": status,
                "acceptance": acceptance, "created": created, "steps": steps,
            }
            if isinstance(item.get("spec"), str):
                task["spec"] = item["spec"]
            if isinstance(item.get("contracts"), list):
                task["contracts"] = [x for x in item["contracts"] if isinstance(x, str)]
            if isinstance(item.get("requiresAdr"), bool):
                task["requiresAdr"] = item["requiresAdr"]
            if isinstance(item.get("adrWaived"), str) and item["adrWaived"].strip():
                task["adrWaived"] = item["adrWaived"]
            if isinstance(item.get("infra"), bool):
                task["infra"] = item["infra"]
            if status == "done":
                raw_done = item.get("doneAt") if "doneAt" in item else item.get("completedAt")
                done_at = _meta_date(raw_done)
                if done_at:
                    task["doneAt"] = done_at
            skip = {
                "id", "title", "status", "acceptance", "created", "steps", "spec", "contracts",
                "requiresAdr", "adrWaived", "infra", "doneAt", "completedAt", "done",
            }
            for key, value in item.items():
                if key in skip:
                    continue
                task[key] = value

            if status == "done":
                month_base = task.get("doneAt") or task.get("created") or today_str()
                month = str(month_base)[:7]
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", month):
                    month = today_str()[:7]
                archive_groups.setdefault(month, []).append(task)
            else:
                active_tasks.append(task)
                index_entries.append(ledger.make_index_entry(task))

        current = None
        if "current" in raw_data and raw_data["current"] is not None:
            raw_cur = raw_data["current"]
            cur_id = raw_cur if isinstance(raw_cur, str) else str(raw_cur)
            if any(e["id"] == cur_id for e in index_entries):
                current = cur_id
            else:
                warnings.append(f"原 current={cur_id} 对应任务不在活跃列表（可能已完成或缺失），已清空")

        archive_writes = []
        archived_ids = set()
        for month, tasks in archive_groups.items():
            file = os.path.join(ledger.archive_dir(root, cfg), f"{month}.json")
            arr = []
            if os.path.exists(file):
                try:
                    arr = read_json(file)
                except Exception as e:
                    fail(f"归档文件解析失败：{e}", 1)
                if not isinstance(arr, list):
                    fail(f"归档文件必须是数组：archive/{month}.json", 1)
            for task in tasks:
                archived_ids.add(task["id"])
                pos = -1
                for i, old in enumerate(arr):
                    if isinstance(old, dict) and old.get("id") == task["id"]:
                        pos = i
                        break
                if pos >= 0:
                    arr[pos] = task
                else:
                    arr.append(task)
            archive_writes.append({"file": file, "arr": arr})
        for w in archive_writes:
            write_json_atomic(w["file"], w["arr"])
        for task in active_tasks:
            ledger.write_active_task(root, cfg, task)
        index = {"version": 1, "current": current, "updatedAt": now_iso(), "tasks": index_entries}
        write_json_atomic(ledger.index_path(root, cfg), index)
        sessions.init_sessions_locked(root, cfg)
        ledger.render_and_write(root, cfg, index)
        summary = {
            "activeCount": len(active_tasks),
            "archivedCount": len(archived_ids),
            "backupRel": norm_path(os.path.relpath(backup_file, root)),
            "current": current,
            "warnings": warnings,
        }

    print(f"迁移完成：活跃任务 {summary['activeCount']} 个，归档任务 {summary['archivedCount']} 个")
    print(f"备份文件：{summary['backupRel']}")
    print(f"当前任务：{summary['current'] or '无'}")
    for w in summary["warnings"]:
        print(f"警告：{w}")
    return 0
