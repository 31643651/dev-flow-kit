# -*- coding: utf-8 -*-
"""任务账本、步骤、ADR 命令（与 Node 版同构）。"""
import json
import os
import re

from .util import (
    fail, today_str, now_iso, ensure_dir, read_text_if_exists, read_json, locked,
    resolve_from_root, norm_path,
)
from .config import load_config
from . import ledger
from . import sessions
from .args import parse_args, last_value

TEMPLATES_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "templates"))


def _flow_dir_abs(root, cfg):
    return resolve_from_root(root, cfg["paths"]["flowDir"])


def _normalize_json_steps(steps):
    if not isinstance(steps, list):
        return steps
    out = []
    for step in steps:
        if not isinstance(step, dict):
            out.append(step)
            continue
        copy = dict(step)
        if "status" not in copy and "title" in copy:
            copy["status"] = "todo"
        if "touches" not in copy:
            copy["touches"] = []
        out.append(copy)
    return out


def _release_task_ownership(root, cfg, index, active_tasks, old_id, session_id):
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


def cmd_task_add(root, cfg, args, session_id="default"):
    opts, pos = parse_args(args, booleans=["requires-adr", "infra"], values=[
        "id", "title", "acceptance", "spec", "contracts", "adr-waived", "steps", "step", "created", "json",
    ])
    if pos:
        fail(f"task add 不接受位置参数：{' '.join(pos)}", 2)
    base = {}
    if opts.get("json"):
        raw = last_value(opts["json"])
        try:
            if raw.strip().startswith("{"):
                base = json.loads(raw)
            else:
                with open(resolve_from_root(root, raw), "r", encoding="utf-8", errors="replace") as f:
                    base = json.loads(f.read())
        except Exception as e:
            fail(f"--json 解析失败：{e}", 2)
        if not isinstance(base, dict):
            fail("--json 必须是任务对象", 2)
    task = dict(base)
    if opts.get("id"):
        task["id"] = last_value(opts["id"])
    if opts.get("title"):
        task["title"] = last_value(opts["title"])
    if opts.get("acceptance"):
        task["acceptance"] = last_value(opts["acceptance"])
    if opts.get("spec"):
        task["spec"] = last_value(opts["spec"])
    if opts.get("created"):
        task["created"] = last_value(opts["created"])
    elif "created" not in task:
        task["created"] = today_str()
    if opts.get("requires-adr"):
        task["requiresAdr"] = True
    if opts.get("infra"):
        task["infra"] = True
    if opts.get("adr-waived"):
        task["adrWaived"] = last_value(opts["adr-waived"])
    if opts.get("contracts"):
        lst = []
        for v in opts["contracts"]:
            for part in str(v).split(","):
                s = part.strip()
                if s:
                    lst.append(s)
        task["contracts"] = lst
    if opts.get("steps") or opts.get("step"):
        titles = []
        for v in opts.get("steps") or []:
            for part in str(v).split(";"):
                s = part.strip()
                if s:
                    titles.append(s)
        for v in opts.get("step") or []:
            s = str(v).strip()
            if s:
                titles.append(s)
        task["steps"] = [{"title": t, "status": "todo", "touches": []} for t in titles]
    elif "steps" not in task:
        title = task.get("title") if isinstance(task.get("title"), str) else "任务"
        task["steps"] = [{"title": f"执行：{title}", "status": "todo", "touches": []}]
    else:
        task["steps"] = _normalize_json_steps(task["steps"])
    task["status"] = "todo"
    task.pop("doneAt", None)

    created_task = None
    with locked(_flow_dir_abs(root, cfg)):
        ensure_dir(ledger.active_dir(root, cfg))
        ensure_dir(ledger.archive_dir(root, cfg))
        sres = sessions.read_sessions_safe(root, cfg)
        if sres["error"]:
            fail(sres["error"], 1)
        sdata = sres["data"]
        if sres["exists"] and sres["defaultAdded"]:
            sessions.save_sessions(root, cfg, sdata)
        ensured = sessions.ensure_session_for_command(sdata, session_id)
        rec = ensured["record"]
        index = ledger.load_index(root, cfg)
        if not isinstance(index, dict) or not isinstance(index.get("tasks"), list):
            fail("账本索引无效：tasks 必须为数组", 1)
        task["session"] = session_id
        task.pop("completedBy", None)
        tid = task.get("id")
        if tid is None or tid == "":
            task["id"] = ledger.next_task_id(root, cfg)
            tid = task["id"]
        if not isinstance(tid, str):
            errors = ledger.validate_task_fields(task)
            fail("任务字段无效：\n" + "\n".join(errors), 2)
        ids = ledger.collect_all_ids(root, cfg)
        if tid in ids:
            fail(f"任务 id 已存在：{tid}", 1)
        errors = ledger.validate_task_fields(task)
        if errors:
            fail("任务字段无效：\n" + "\n".join(errors), 2)
        active_tasks = ledger.load_active_tasks(root, cfg, index)
        candidate = dict(task, status="todo")
        sessions.assert_no_partition_conflict(active_tasks, session_id, candidate)
        old_id = index.get("current") if session_id == "default" else rec.get("currentTaskId")
        if old_id and old_id != task["id"]:
            _release_task_ownership(root, cfg, index, active_tasks, old_id, session_id)
        ledger.write_active_task(root, cfg, task)
        index["tasks"].append(ledger.make_index_entry(task))
        if session_id == "default":
            index["current"] = task["id"]
        else:
            rec["currentTaskId"] = task["id"]
            rec["updatedAt"] = now_iso()
            sessions.save_sessions(root, cfg, sdata)
        ledger.save_index(root, cfg, index)
        sessions.render_session_task_card(root, cfg, index, sdata, session_id)
        created_task = task
    print(f"已登记任务 {created_task['id']} 并设为当前任务")
    if (
        created_task["created"] >= cfg["ledger"]["intentRequiredSince"]
        and created_task.get("infra") is not True
        and (
            not created_task.get("spec")
            or not isinstance(created_task.get("contracts"), list)
            or len(created_task.get("contracts")) == 0
        )
    ):
        print("提示：新任务缺少 spec 或 contracts，finish/verify 将失败，请补齐任务卡字段")
    return 0


def cmd_task(root, args, session_id="default"):
    if not args:
        fail("用法：flow task add|list|render|done|archive ...", 2)
    sub = args[0]
    rest = args[1:]
    cfg = load_config(root)
    if sub == "add":
        return cmd_task_add(root, cfg, rest, session_id)
    if sub == "list":
        if rest:
            fail("task list 不接受参数", 2)
        sres = sessions.resolve_existing_session(root, cfg, session_id)
        index = ledger.load_index(root, cfg)
        tasks = ledger.load_active_tasks(root, cfg, index)
        if not tasks:
            print("没有活跃任务")
            return 0
        cur = sessions.current_task_id_for_session(session_id, index, sres["data"])
        for item in tasks:
            entry = item["entry"]
            task = item.get("task")
            mark = "*" if cur == entry.get("id") else " "
            print(f"{mark} {entry.get('id')} [{entry.get('status')}] {entry.get('title')}")
            if not task:
                print("    （任务文件缺失或解析失败）")
        return 0
    if sub == "render":
        if rest:
            fail("task render 不接受参数", 2)
        with locked(_flow_dir_abs(root, cfg)):
            sres = sessions.resolve_existing_session(root, cfg, session_id)
            index = ledger.load_index(root, cfg)
            sessions.render_session_task_card(root, cfg, index, sres["data"], session_id)
        print(f"已刷新 {sessions.session_card_rel(cfg, session_id)}")
        return 0
    if sub == "done":
        if len(rest) != 1:
            fail("用法：flow task done <任务id>", 2)
        tid = rest[0]
        cleared = False
        with locked(_flow_dir_abs(root, cfg)):
            sres = sessions.resolve_existing_session(root, cfg, session_id)
            index = ledger.load_index(root, cfg)
            entry = None
            for t in (index.get("tasks") if isinstance(index, dict) else None) or []:
                if isinstance(t, dict) and t.get("id") == tid:
                    entry = t
                    break
            if entry is None:
                fail(f"未找到活跃任务：{tid}", 1)
            try:
                task = read_json(ledger.active_file_path(root, cfg, tid))
            except Exception as e:
                fail(f"读取任务文件失败：{e}", 1)
            if sessions.effective_owner(task) != session_id:
                fail(f"任务 {tid} 未由会话 {session_id} 认领", 2)
            task["status"] = "done"
            task["doneAt"] = today_str()
            task["session"] = None
            task["completedBy"] = session_id
            entry["status"] = "done"
            entry["title"] = task.get("title")
            entry["created"] = task.get("created")
            entry["session"] = None
            if session_id == "default":
                if index.get("current") == tid:
                    index["current"] = None
                    cleared = True
            else:
                rec = sres["record"]
                if rec.get("currentTaskId") == tid:
                    rec["currentTaskId"] = None
                    rec["updatedAt"] = now_iso()
                    sessions.save_sessions(root, cfg, sres["data"])
                    cleared = True
            ledger.write_active_task(root, cfg, task)
            ledger.save_index(root, cfg, index)
            sessions.render_session_task_card(root, cfg, index, sres["data"], session_id)
        print(f"任务 {tid} 已完成{'，已清空当前任务' if cleared else ''}")
        return 0
    if sub == "archive":
        opts, pos = parse_args(rest, booleans=["all"], values=["days"])
        if pos:
            fail("task archive 不接受位置参数", 2)
        days = None
        if opts.get("days"):
            raw = str(last_value(opts["days"]))
            if not re.fullmatch(r"[0-9]+", raw):
                fail("--days 必须是非负整数", 2)
            days = int(raw, 10)
        res = ledger.archive_tasks(root, cfg, days, opts.get("all") is True)
        archived = res["archived"]
        if not archived:
            print("没有需要归档的任务")
        else:
            print(f"已归档 {len(archived)} 个任务：{', '.join(archived)}")
        return 0
    fail(f"未知 task 子命令：{sub}", 2)


def cmd_step(root, args, session_id="default"):
    opts, pos = parse_args(args)
    if len(pos) != 3:
        fail("用法：flow step <任务id> <步骤序号> <done|todo>", 2)
    tid, index_str, state = pos
    if state not in ("done", "todo"):
        fail("步骤状态只能是 done 或 todo", 2)
    if not re.fullmatch(r"[0-9]+", index_str):
        fail("步骤序号必须是 1 起始的正整数", 2)
    step_no = int(index_str, 10)
    cfg = load_config(root)
    step_title = ""
    with locked(_flow_dir_abs(root, cfg)):
        sres = sessions.resolve_existing_session(root, cfg, session_id)
        index = ledger.load_index(root, cfg)
        entry = None
        for t in (index.get("tasks") if isinstance(index, dict) else None) or []:
            if isinstance(t, dict) and t.get("id") == tid:
                entry = t
                break
        if entry is None:
            fail(f"未找到活跃任务：{tid}", 1)
        try:
            task = read_json(ledger.active_file_path(root, cfg, tid))
        except Exception as e:
            fail(f"读取任务文件失败：{e}", 1)
        if sessions.effective_owner(task) != session_id:
            fail(f"任务 {tid} 未由会话 {session_id} 认领", 2)
        active_tasks = ledger.load_active_tasks(root, cfg, index)
        sessions.assert_no_partition_conflict(active_tasks, session_id, None)
        steps = task.get("steps") if isinstance(task, dict) else None
        if not isinstance(steps, list) or step_no < 1 or step_no > len(steps):
            total = len(steps) if isinstance(steps, list) else 0
            fail(f"步骤序号越界：{step_no}（任务 {tid} 共 {total} 步）", 1)
        step = steps[step_no - 1]
        if not isinstance(step, dict):
            fail(f"步骤 {step_no} 数据无效", 1)
        step["status"] = state
        step_title = step.get("title", "")
        if state == "done" and task.get("status") == "todo":
            task["status"] = "in_progress"
        entry["status"] = task.get("status")
        ledger.write_active_task(root, cfg, task)
        ledger.save_index(root, cfg, index)
        sessions.render_session_task_card(root, cfg, index, sres["data"], session_id)
    print(f"步骤 {step_no}. {step_title} 已标记为 {state}")
    return 0


def slugify_title(title):
    s = str(title).strip()
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", s)
    s = re.sub(r"\s+", "-", s)
    s = re.sub(r"-+", "-", s)
    s = re.sub(r"^-+|-+$", "", s)
    return s or "adr"


def cmd_new_adr(root, args):
    opts, pos = parse_args(args)
    title = " ".join(pos).strip()
    if not title:
        fail("用法：flow new-adr <标题>", 2)
    cfg = load_config(root)
    adr_dir = resolve_from_root(root, cfg["paths"]["adrDir"])
    rel_path = ""
    with locked(_flow_dir_abs(root, cfg)):
        ensure_dir(adr_dir)
        max_num = 0
        for name in os.listdir(adr_dir):
            m = re.match(r"^([0-9]{4})-.*\.md$", name)
            if m:
                max_num = max(max_num, int(m.group(1), 10))
        next_num = max_num + 1
        slug = slugify_title(title)
        while True:
            num_str = str(next_num).zfill(4)
            file = os.path.join(adr_dir, f"{num_str}-{slug}.md")
            if not os.path.exists(file):
                break
            next_num += 1
        project_tpl = read_text_if_exists(os.path.join(adr_dir, "_template.md"))
        kit_tpl = read_text_if_exists(os.path.join(TEMPLATES_DIR, "adr-template.md"))
        fallback = (
            "# ADR-{{num}}: {{title}}\n\n## 状态\n\n提议\n\n## 背景\n\n（待补充）\n\n"
            "## 决策\n\n（待补充）\n\n## 后果\n\n（待补充）\n"
        )
        if project_tpl is not None:
            tpl = project_tpl
        elif kit_tpl is not None:
            tpl = kit_tpl
        else:
            tpl = fallback
        content = tpl.replace("{{num}}", num_str).replace("{{title}}", title)
        if not content.endswith("\n"):
            content += "\n"
        with open(file, "x", encoding="utf-8", newline="\n") as f:
            f.write(content)
        rel_path = norm_path(os.path.relpath(file, root))
    print(f"已创建 ADR：{rel_path}")
    return 0
