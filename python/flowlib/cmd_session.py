# -*- coding: utf-8 -*-
"""session 管理命令：new/list/show/claim/close（与 Node 版同构）。"""
import os

from .util import fail, now_iso, read_json, locked, resolve_from_root
from .config import load_config
from .args import parse_args, last_value
from . import ledger
from . import sessions

SESSION_USAGE = "用法：flow session new|list|show|claim|close ..."


def _read_index_optional(root, cfg):
    file = ledger.index_path(root, cfg)
    if not os.path.exists(file):
        return None
    try:
        data = read_json(file)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _display_time(value):
    return value if isinstance(value, str) and value.strip() else "-"


def _cmd_session_new(root, cfg, rest):
    opts, pos = parse_args(rest, values=["id"])
    if pos:
        fail(f"session new 不接受位置参数：{' '.join(pos)}", 2)
    provided = last_value(opts.get("id")) if opts.get("id") else None
    created_id = ""
    with locked(resolve_from_root(root, cfg["paths"]["flowDir"])):
        data = sessions.load_sessions_strict(root, cfg)
        sessions.ensure_default_session(data)
        sid = provided if provided is not None else sessions.generate_session_id(data)
        if not sessions.is_valid_session_id(sid):
            fail(f"会话 ID 非法：{sid}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{{0,31}}$）", 2)
        existing = sessions.get_session(data, sid)
        if existing is not None:
            if existing.get("status") == "closed":
                fail(f"会话 ID 已存在（已关闭，不可复用）：{sid}", 2)
            fail(f"会话 ID 已存在：{sid}", 2)
        rec = sessions.create_session_record(sid)
        data["sessions"].append(rec)
        sessions.save_sessions(root, cfg, data)
        sessions.render_session_task_card(root, cfg, None, data, sid)
        created_id = sid
    print(f"已创建会话：{created_id}")
    return 0


def _cmd_session_list(root, cfg, rest):
    opts, pos = parse_args(rest, booleans=["all"])
    if pos:
        fail(f"session list 不接受位置参数：{' '.join(pos)}", 2)
    lines = []
    with locked(resolve_from_root(root, cfg["paths"]["flowDir"])):
        res = sessions.read_sessions_safe(root, cfg)
        if res["error"]:
            fail(res["error"], 1)
        index = _read_index_optional(root, cfg)
        for rec in res["data"].get("sessions") or []:
            if not isinstance(rec, dict):
                continue
            if rec.get("status") != "active" and opts.get("all") is not True:
                continue
            tid = sessions.current_task_id_for_session(rec.get("id"), index, res["data"])
            lines.append(f"- {rec.get('id')} [{rec.get('status')}] 当前任务={tid or '无'}")
    for line in lines:
        print(line)
    return 0


def _cmd_session_show(root, cfg, rest):
    opts, pos = parse_args(rest)
    if len(pos) != 1:
        fail("用法：flow session show <id>", 2)
    sid = pos[0]
    if not sessions.is_valid_session_id(sid):
        fail(f"会话 ID 非法：{sid}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{{0,31}}$）", 2)
    out = []
    with locked(resolve_from_root(root, cfg["paths"]["flowDir"])):
        res = sessions.read_sessions_safe(root, cfg)
        if res["error"]:
            fail(res["error"], 1)
        rec = sessions.get_session(res["data"], sid)
        if rec is None:
            fail(f"会话不存在：{sid}，请先运行 flow session new --id {sid}", 2)
        index = _read_index_optional(root, cfg)
        active_tasks = ledger.load_active_tasks(root, cfg, index)
        tid = sessions.current_task_id_for_session(sid, index, res["data"])
        owned = sessions.owned_active_tasks(active_tasks, sid)
        out = [
            f"会话: {sid}",
            f"状态: {rec.get('status')}",
            f"当前任务: {tid or '无'}",
            f"创建时间: {_display_time(rec.get('createdAt'))}",
            f"更新时间: {_display_time(rec.get('updatedAt'))}",
            f"关闭时间: {_display_time(rec.get('closedAt'))}",
            "归属任务:",
        ]
        if not owned:
            out.append("  （无）")
        else:
            for item in owned:
                task = item["task"]
                out.append(f"  - {task.get('id')} [{task.get('status')}] {task.get('title')}")
    for line in out:
        print(line)
    return 0


def _release_previous_current(root, cfg, index, active_tasks, old_id, session_id):
    if not old_id:
        return
    for entry in (index.get("tasks") if isinstance(index, dict) else None) or []:
        if isinstance(entry, dict) and entry.get("id") == old_id:
            entry["session"] = None
    for item in active_tasks or []:
        task = item.get("task") if isinstance(item, dict) else None
        if not isinstance(task, dict) or task.get("id") != old_id:
            continue
        if session_id != "default" and sessions.effective_owner(task) != session_id:
            return
        task["session"] = None
        ledger.write_active_task(root, cfg, task)
        return


def _cmd_session_claim(root, cfg, rest, session_id):
    opts, pos = parse_args(rest)
    if len(pos) != 1:
        fail("用法：flow session claim <任务id>", 2)
    tid = pos[0]
    with locked(resolve_from_root(root, cfg["paths"]["flowDir"])):
        sres = sessions.resolve_existing_session(root, cfg, session_id)
        data = sres["data"]
        rec = sres["record"]
        index = ledger.load_index(root, cfg)
        active_tasks = ledger.load_active_tasks(root, cfg, index)
        item = None
        for x in active_tasks:
            task = x.get("task") if isinstance(x, dict) else None
            if isinstance(task, dict) and task.get("id") == tid:
                item = x
                break
        if item is None:
            fail(f"不能认领不存在的任务：{tid}", 2)
        task = item["task"]
        if task.get("status") == "done":
            fail(f"不能认领已完成任务：{tid}", 2)
        owner = sessions.effective_owner(task)
        if isinstance(owner, str) and owner and owner != session_id:
            fail(f"任务已归属其他会话：{tid}（归属会话：{owner}）", 2)
        candidate = dict(task, session=session_id)
        sessions.assert_no_partition_conflict(active_tasks, session_id, candidate)
        old_id = index.get("current") if session_id == "default" else rec.get("currentTaskId")
        if old_id and old_id != tid:
            _release_previous_current(root, cfg, index, active_tasks, old_id, session_id)
        task["session"] = session_id
        item["entry"]["session"] = session_id
        ledger.write_active_task(root, cfg, task)
        if session_id == "default":
            index["current"] = tid
        else:
            rec["currentTaskId"] = tid
            rec["updatedAt"] = now_iso()
            sessions.save_sessions(root, cfg, data)
        ledger.save_index(root, cfg, index)
        sessions.render_session_task_card(root, cfg, index, data, session_id)
    print(f"已认领任务：{tid}（会话：{session_id}）")
    return 0


def _cmd_session_close(root, cfg, rest):
    opts, pos = parse_args(rest, booleans=["force"])
    if len(pos) != 1:
        fail("用法：flow session close <id> [--force]", 2)
    sid = pos[0]
    if sid == sessions.DEFAULT_SESSION:
        fail("默认会话不可关闭", 2)
    if not sessions.is_valid_session_id(sid):
        fail(f"会话 ID 非法：{sid}（需匹配 ^[A-Za-z0-9][A-Za-z0-9_-]{{0,31}}$）", 2)
    force = opts.get("force") is True
    released = []
    with locked(resolve_from_root(root, cfg["paths"]["flowDir"])):
        data = sessions.load_sessions_strict(root, cfg)
        rec = sessions.get_session(data, sid)
        if rec is None:
            fail(f"会话不存在：{sid}，请先运行 flow session new --id {sid}", 2)
        if rec.get("status") == "closed":
            fail(f"会话已关闭：{sid}", 2)
        index = _read_index_optional(root, cfg)
        active_tasks = ledger.load_active_tasks(root, cfg, index)
        owned = sessions.owned_active_tasks(active_tasks, sid)
        busy = bool(rec.get("currentTaskId")) or any(item["task"].get("status") != "done" for item in owned)
        if not force and busy:
            fail(f"会话 {sid} 仍有未完成任务或当前任务，拒绝关闭（可加 --force）", 2)
        released_set = set()
        index_changed = False
        if force:
            for item in owned:
                task = item["task"]
                task["session"] = None
                ledger.write_active_task(root, cfg, task)
                if task.get("id") not in released_set:
                    released_set.add(task.get("id"))
                    released.append(task.get("id"))
            tasks = index.get("tasks") if isinstance(index, dict) and isinstance(index.get("tasks"), list) else []
            for entry in tasks:
                if not isinstance(entry, dict):
                    continue
                if entry.get("id") in released_set or entry.get("session") == sid:
                    entry["session"] = None
                    index_changed = True
                    if entry.get("id") not in released_set:
                        released_set.add(entry.get("id"))
                        released.append(entry.get("id"))
            rec["currentTaskId"] = None
        now = now_iso()
        rec["status"] = "closed"
        rec["closedAt"] = now
        rec["updatedAt"] = now
        sessions.save_sessions(root, cfg, data)
        if index_changed and index is not None:
            ledger.save_index(root, cfg, index)
        sessions.render_session_task_card(root, cfg, index, data, sid)
    suffix = f"，已释放任务：{', '.join(str(x) for x in released)}" if released else ""
    print(f"已关闭会话：{sid}{suffix}")
    return 0


def cmd_session(root, args, session_id="default"):
    if not args:
        fail(SESSION_USAGE, 2)
    sub = args[0]
    rest = args[1:]
    cfg = load_config(root)
    if sub == "new":
        return _cmd_session_new(root, cfg, rest)
    if sub == "list":
        return _cmd_session_list(root, cfg, rest)
    if sub == "show":
        return _cmd_session_show(root, cfg, rest)
    if sub == "claim":
        return _cmd_session_claim(root, cfg, rest, session_id)
    if sub == "close":
        return _cmd_session_close(root, cfg, rest)
    fail(f"未知 session 子命令：{sub}", 2)
