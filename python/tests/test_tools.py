# -*- coding: utf-8 -*-
"""工具链自测：migrate、audit、run（超时树杀/后台/注册表/残留进程）。"""
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

import helpers as h

LANG = "python"


class ToolsTest(unittest.TestCase):
    def ok(self, res, label):
        self.assertEqual(res["status"], 0, f"{label} 应退出 0，实际 {res['status']}：\n{res['output']}")
        return res

    def bad(self, res, code, label):
        self.assertEqual(res["status"], code, f"{label} 应退出 {code}，实际 {res['status']}：\n{res['output']}")
        return res

    def has(self, res, *parts):
        for part in parts:
            self.assertIn(part, res["output"], f"输出应包含 {part!r}：\n{res['output']}")
        return res

    def test_migrate_fixtures_backup_and_overwrite_refusal(self):
        directory = h.temp_dir("mig")
        edge_dir = h.temp_dir("mig-edge")
        custom_dir = h.temp_dir("mig-custom")
        from_dir = h.temp_dir("mig-from")
        try:
            src = os.path.join(directory, "tasks.json")
            shutil.copyfile(os.path.join(h.FIXTURES, "legacy-tasks.json"), src)
            original = h.read_text(src)
            res = self.ok(h.run_cli("python", directory, ["migrate"]), "migrate legacy")
            self.has(res,
                     "提示：未找到 flow.config.json，使用默认 node 配置执行迁移（可随后运行 flow init）",
                     "迁移完成：活跃任务 2 个，归档任务 2 个",
                     "备份文件：tasks/legacy/tasks.backup.json",
                     "当前任务：legacy-active",
                     "警告：任务 id 重复：legacy-done，已改名",
                     "警告：legacy-pending: acceptance 为空，已填占位")
            self.assertEqual(h.read_text(src), original, "原 tasks.json 不应被删除或修改")
            self.assertEqual(h.read_text(os.path.join(directory, "tasks/legacy/tasks.backup.json")), original)
            index = h.read_json(os.path.join(directory, "tasks/index.json"))
            self.assertEqual(index["version"], 1)
            self.assertEqual(index["current"], "legacy-active")
            self.assertEqual(len(index["tasks"]), 2)
            self.assertEqual([(t["id"], t["status"], t["created"]) for t in index["tasks"]], [
                ("legacy-active", "in_progress", "2026-09-01"),
                ("legacy-pending", "todo", "2026-09-02"),
            ])
            active = h.read_json(os.path.join(directory, "tasks/active/legacy-active.json"))
            self.assertEqual(active["priority"], 2)
            self.assertEqual(active["relatedBugs"], ["B1"])
            self.assertEqual(active["steps"][0]["title"], "旧步骤2")
            self.assertEqual(active["steps"][0]["status"], "todo")
            self.assertEqual(active["steps"][0]["touches"], ["src/b.js"])
            pending = h.read_json(os.path.join(directory, "tasks/active/legacy-pending.json"))
            self.assertEqual(pending["acceptance"], "待补充验收标准")
            self.assertEqual(pending["steps"], [{"title": "字符串步骤", "status": "todo", "touches": []}])
            aug = h.read_json(os.path.join(directory, "tasks/archive/2026-08.json"))
            self.assertEqual(len(aug), 1)
            self.assertEqual(aug[0]["id"], "legacy-done")
            self.assertEqual(aug[0]["acceptance"], "验收一；验收二")
            self.assertEqual(aug[0]["doneAt"], "2026-08-15")
            self.assertEqual(aug[0]["steps"], [
                {"title": "旧步骤", "status": "done", "touches": ["src/a.js"]},
                {"title": "新步骤", "status": "todo", "touches": []},
            ])
            jul = h.read_json(os.path.join(directory, "tasks/archive/2026-07.json"))
            self.assertEqual(len(jul), 1)
            self.assertEqual(jul[0]["id"], "legacy-done-2")
            self.assertEqual(jul[0]["status"], "done")
            self.assertEqual(jul[0]["title"], "重复ID旧任务")
            current_md = h.read_text(os.path.join(directory, "CURRENT_TASK.md"))
            self.assertIn("任务 ID: legacy-active", current_md)
            self.assertIn("状态: in_progress", current_md)

            again = self.bad(h.run_cli("python", directory, ["migrate"]), 1, "migrate twice")
            self.has(again, "分片账本已存在（tasks/index.json），拒绝覆盖")

            os.unlink(os.path.join(directory, "tasks/index.json"))
            rerun = self.ok(h.run_cli("python", directory, ["migrate"]), "migrate rerun backup conflict")
            m = re.search(r"备份文件：(tasks/legacy/tasks\.backup\.[0-9]{8}-[0-9]{6}(?:-[0-9]+)?\.json)", rerun["output"])
            self.assertIsNotNone(m, f"应生成带时间戳的备份文件：\n{rerun['output']}")
            backup_path = os.path.join(directory, m.group(1))
            self.assertTrue(os.path.exists(backup_path), f"备份文件应存在：{m.group(1)}")
            self.assertEqual(h.read_text(backup_path), original)

            shutil.copyfile(os.path.join(h.FIXTURES, "legacy-edge.json"), os.path.join(edge_dir, "tasks.json"))
            edge = self.ok(h.run_cli("python", edge_dir, ["migrate"]), "migrate edge")
            today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
            self.has(edge,
                     "迁移完成：活跃任务 1 个，归档任务 1 个",
                     "当前任务：无",
                     "警告：第 1 个任务缺少合法 id，已自动生成",
                     "警告：T1: title 为空，已填占位",
                     "警告：T1: acceptance 为空，已填占位",
                     f"警告：T1: created 缺失或非法，已使用 {today}",
                     "警告：第 2 个任务缺少合法 id，已自动生成",
                     "警告：原 current=ghost 对应任务不在活跃列表（可能已完成或缺失），已清空")
            e_index = h.read_json(os.path.join(edge_dir, "tasks/index.json"))
            self.assertIsNone(e_index["current"])
            self.assertEqual(len(e_index["tasks"]), 1)
            self.assertEqual(e_index["tasks"][0]["id"], "T1")
            t1 = h.read_json(os.path.join(edge_dir, "tasks/active/T1.json"))
            self.assertEqual(t1["title"], "未命名任务")
            self.assertEqual(t1["acceptance"], "待补充验收标准")
            self.assertEqual(t1["created"], today)
            self.assertEqual(t1["status"], "todo")
            self.assertEqual(t1["steps"], [{"title": "缺失 id 的步骤", "status": "todo", "touches": []}])
            oct_tasks = h.read_json(os.path.join(edge_dir, "tasks/archive/2026-10.json"))
            self.assertEqual(len(oct_tasks), 1)
            self.assertEqual(oct_tasks[0]["id"], "T2")
            self.assertEqual(oct_tasks[0]["title"], "坏 ID 任务")
            self.assertEqual(oct_tasks[0]["acceptance"], "42")
            self.assertEqual(oct_tasks[0]["status"], "done")
            self.assertEqual(oct_tasks[0]["created"], "2026-10-01")

            self.ok(h.run_cli("python", edge_dir, ["init", "--lang", "node", "--merge-agents"]), "init after migrate")
            self.assertTrue(os.path.exists(os.path.join(edge_dir, "tasks/active/T1.json")))
            self.assertIsNone(h.read_json(os.path.join(edge_dir, "tasks/index.json"))["current"])
            self.assertEqual(len(h.read_json(os.path.join(edge_dir, "tasks/index.json"))["tasks"]), 1)

            h.write_text(os.path.join(custom_dir, "flow.config.json"), json.dumps({
                "version": 1, "language": "node", "paths": {"tasksDir": "ledger"},
            }, ensure_ascii=False, indent=2))
            shutil.copyfile(os.path.join(h.FIXTURES, "legacy-tasks.json"), os.path.join(custom_dir, "tasks.json"))
            custom = self.ok(h.run_cli("python", custom_dir, ["migrate"]), "migrate custom config")
            self.has(custom,
                     "迁移完成：活跃任务 2 个，归档任务 2 个",
                     "备份文件：ledger/legacy/tasks.backup.json")
            self.assertTrue(os.path.exists(os.path.join(custom_dir, "ledger/index.json")))
            self.assertTrue(os.path.exists(os.path.join(custom_dir, "ledger/active/legacy-active.json")))
            self.assertFalse(os.path.exists(os.path.join(custom_dir, "tasks/index.json")))

            os.makedirs(os.path.join(from_dir, "old"), exist_ok=True)
            shutil.copyfile(os.path.join(h.FIXTURES, "legacy-edge.json"),
                            os.path.join(from_dir, "old", "legacy.json"))
            from_res = self.ok(h.run_cli("python", from_dir, ["migrate", "--from", "old/legacy.json"]), "migrate --from")
            self.has(from_res, "迁移完成：活跃任务 1 个，归档任务 1 个",
                     "备份文件：tasks/legacy/tasks.backup.json")
        finally:
            h.cleanup(directory)
            h.cleanup(edge_dir)
            h.cleanup(custom_dir)
            h.cleanup(from_dir)

    def test_migrate_errors(self):
        directory = h.temp_dir("mig-err")
        try:
            self.has(self.bad(h.run_cli("python", directory, ["migrate"]), 1, "missing legacy"),
                     "旧账本文件不存在：tasks.json")
            self.has(self.bad(h.run_cli("python", directory, ["migrate", "--from", "missing.json"]), 1, "missing from"),
                     "旧账本文件不存在：missing.json")
            h.write_text(os.path.join(directory, "flow.config.json"), "{bad")
            shutil.copyfile(os.path.join(h.FIXTURES, "legacy-tasks.json"), os.path.join(directory, "tasks.json"))
            res = self.bad(h.run_cli("python", directory, ["migrate"]), 2, "invalid config")
            self.has(res, "flow.config.json 无效：")
            self.assertFalse(os.path.exists(os.path.join(directory, "tasks/index.json")),
                             "配置无效时不应写账本")
            os.unlink(os.path.join(directory, "flow.config.json"))
            h.write_text(os.path.join(directory, "tasks.json"), "{bad")
            res = self.bad(h.run_cli("python", directory, ["migrate"]), 1, "bad legacy json")
            self.has(res, "旧账本解析失败：")
            h.write_text(os.path.join(directory, "tasks.json"), '{"tasks": {}}')
            res = self.bad(h.run_cli("python", directory, ["migrate"]), 1, "bad legacy shape")
            self.has(res, "旧账本格式无效：需要包含 tasks 数组的 JSON 对象")
            self.has(self.bad(h.run_cli("python", directory, ["migrate", "多余"]), 2, "migrate pos"),
                     "migrate 不接受位置参数")
            self.has(self.bad(h.run_cli("python", directory, ["migrate", "--from"]), 2, "migrate from no value"),
                     "选项 --from 缺少参数")
            self.has(self.bad(h.run_cli("python", directory, ["migrate", "--bad"]), 2, "migrate unknown"),
                     "未知选项 --bad")
            self.assertFalse(os.path.exists(os.path.join(directory, "tasks/index.json")))
        finally:
            h.cleanup(directory)

    def test_audit_five_checks_warnings_and_non_git(self):
        pass_dir = h.baseline_project(
            "python", prefix="audit-pass",
            mutate_config=lambda c: c.__setitem__("intentMap", {"demo": ["src/demo.py"]}),
            before_commit=lambda d: (
                h.write_text(os.path.join(d, h.goldens_rel(LANG, "demo")), '{"eps":0.01,"cases":[1]}\n'),
                h.write_text(os.path.join(d, "src/shared/util.py"), "shared = 1\n"),
            ),
        )
        stale_dir = h.baseline_project(
            "python", prefix="audit-fresh",
            mutate_config=lambda c: c.__setitem__("intentMap", {"demo": ["src/demo.py"]}),
        )
        golden_dir = h.baseline_project(
            "python", prefix="audit-golden",
            mutate_config=lambda c: c.__setitem__("intentMap", {"demo": ["src/demo.py"]}),
            before_commit=lambda d: h.write_text(
                os.path.join(d, h.goldens_rel(LANG, "demo")), '{"eps":0.01,"cases":[1]}\n'),
        )
        plain_dir = h.temp_dir("audit-nongit")
        try:
            pass_res = self.ok(h.run_cli("python", pass_dir, ["audit"]), "audit pass")
            self.has(pass_res,
                     "dev-flow-kit 审计（警告制）",
                     "[通过] 1. 新鲜度: 检查 1 个主题",
                     "[通过] 2. 契约存在性: 全部 1 个主题均有契约测试",
                     "[通过] 3. goldens 与契约: 一致",
                     "[通过] 4. ADR 编号: 暂无 ADR",
                     "[通过] 5. 映射覆盖: intentMap 覆盖完整",
                     "审计完成：警告 0 项")

            h.write_text(os.path.join(pass_dir, "src/extra/x.py"), "x = 1\n")
            unmapped = self.ok(h.run_cli("python", pass_dir, ["audit"]), "audit unmapped")
            self.has(unmapped, "[警告] 5. 映射覆盖: 发现 1 个未映射顶层项", "未映射源码：src/extra")
            shutil.rmtree(os.path.join(pass_dir, "src/extra"))

            h.write_text(os.path.join(pass_dir, "docs/specs/orphan.md"), "# 孤儿主题\n")
            orphan = self.ok(h.run_cli("python", pass_dir, ["audit"]), "audit orphan")
            self.has(orphan,
                     "[警告] 2. 契约存在性: 缺少 1 个契约测试",
                     "tests/contracts/test_orphan_contract.py",
                     "[警告] 3. goldens 与契约: 发现 1 项警告",
                     "主题 orphan: 缺少 契约测试、goldens")
            os.unlink(os.path.join(pass_dir, "docs/specs/orphan.md"))

            self.ok(h.run_cli("python", pass_dir, ["new-adr", "第一条"]), "adr1")
            self.ok(h.run_cli("python", pass_dir, ["new-adr", "第二条"]), "adr2")
            adr_ok = self.ok(h.run_cli("python", pass_dir, ["audit"]), "audit adr ok")
            self.has(adr_ok, "[通过] 4. ADR 编号: 连续（共 2 个）", "审计完成：警告 0 项")
            h.write_text(os.path.join(pass_dir, "docs/adr/0004-a.md"), "# a\n")
            h.write_text(os.path.join(pass_dir, "docs/adr/0004-b.md"), "# b\n")
            adr_warn = self.ok(h.run_cli("python", pass_dir, ["audit"]), "audit adr warn")
            self.has(adr_warn,
                     "[警告] 4. ADR 编号: 发现 2 项编号问题",
                     "ADR 编号重复：0004（0004-a.md, 0004-b.md）",
                     "ADR 编号跳号：缺少 0003 至 0003")
            self.has(self.bad(h.run_cli("python", pass_dir, ["audit", "多余"]), 2, "audit args"),
                     "audit 不接受参数")

            h.write_text(os.path.join(stale_dir, "src/demo.py"), h.default_source(LANG) + "\n# newer\n")
            h.commit_all(stale_dir, "source newer", date="2030-01-01T00:00:00Z")
            fresh = self.ok(h.run_cli("python", stale_dir, ["audit"]), "audit freshness")
            self.has(fresh,
                     "[警告] 1. 新鲜度: 发现 1 项警告",
                     "主题 demo: 源码最后更新晚于 SPEC/history",
                     "（阈值 30）")

            h.write_text(os.path.join(golden_dir, h.goldens_rel(LANG, "demo")), '{"eps":0.01,"cases":[2]}\n')
            h.commit_all(golden_dir, "goldens newer", date="2020-01-01T00:00:00Z")
            golden = self.ok(h.run_cli("python", golden_dir, ["audit"]), "audit goldens time")
            self.has(golden,
                     "[警告] 3. goldens 与契约: 发现 1 项警告",
                     "主题 demo: goldens 与契约最后提交相差",
                     "审计完成：警告 1 项")

            self.ok(h.run_cli("python", plain_dir, ["init", "--lang", "python"]), "init audit non-git")
            h.write_text(os.path.join(plain_dir, "docs/specs/demo.md"), "# 示例\n")
            h.write_text(os.path.join(plain_dir, "tests/contracts/test_demo_contract.py"), "# 契约\n")
            h.write_text(os.path.join(plain_dir, "tests/contracts/goldens/demo.json"), '{"cases":[]}\n')
            nongit = self.ok(h.run_cli("python", plain_dir, ["audit"]), "audit non-git")
            self.has(nongit,
                     "[警告] 1. 新鲜度: 非 git 仓库，跳过新鲜度检查",
                     "[通过] 2. 契约存在性: 全部 1 个主题均有契约测试",
                     "[警告] 3. goldens 与契约: 非 git 仓库，跳过提交时间对比",
                     "[通过] 4. ADR 编号: 暂无 ADR",
                     "[通过] 5. 映射覆盖: 未发现源码目录，跳过",
                     "审计完成：警告 2 项")
        finally:
            h.cleanup(pass_dir)
            h.cleanup(stale_dir)
            h.cleanup(golden_dir)
            h.cleanup(plain_dir)

    def test_audit_batches_git_history_queries(self):
        def before_commit(directory):
            h.write_text(os.path.join(directory, "docs/specs/demo2.md"), "# 第二主题\n\n摘要。\n")
            h.write_text(os.path.join(directory, "docs/specs/demo2.history.md"), "# 历史\n")
            h.write_text(os.path.join(directory, h.contract_rel(LANG, "demo2")), "# 契约\n")
            h.write_text(os.path.join(directory, h.goldens_rel(LANG, "demo")), '{"cases":[]}\n')
            h.write_text(os.path.join(directory, h.goldens_rel(LANG, "demo2")), '{"cases":[]}\n')
            h.write_text(os.path.join(directory, "src/demo2.py"), h.default_source(LANG))

        directory = h.baseline_project(
            "python", prefix="audit-perf",
            mutate_config=lambda c: c.__setitem__("intentMap", {
                "demo": ["src/demo.py", "src/a", "src/b"],
                "demo2": ["src/demo2.py", "src/c", "src/d"],
            }),
            before_commit=before_commit,
        )
        try:
            python_dir = os.path.join(h.KIT_ROOT, "python")
            if python_dir not in sys.path:
                sys.path.insert(0, python_dir)
            from unittest import mock
            from flowlib import cmd_audit, gitutil

            self.assertTrue(hasattr(gitutil, "create_context"), "gitutil 应提供单次执行上下文")
            calls = []
            real = gitutil.run_git

            def spy(root, args):
                calls.append(list(args))
                return real(root, args)

            with mock.patch.object(gitutil, "run_git", side_effect=spy):
                with contextlib.redirect_stdout(io.StringIO()):
                    cmd_audit.cmd_audit(directory, [])
            logs = [args for args in calls if args and args[0] == "log"]
            self.assertGreater(len(logs), 0, "应记录到 git log 调用")
            self.assertLessEqual(
                len(logs), 8,
                f"audit 的 git log 调用应合并为 <= 8 次，实际 {len(logs)}：{logs}",
            )
        finally:
            h.cleanup(directory)

    def test_run_foreground_timeout_tree_background_ps_stop(self):
        directory = h.baseline_project("python", prefix="run")
        pid_file = os.path.join(directory, ".flow", "tree-pids.json")
        bg_id = None
        bg_pid = None
        tree_pids = None
        try:
            pass_res = self.ok(
                h.run_cli("python", directory, ["run", "--", h.PYTHON, "-c", 'print("hello-run")']),
                "run pass")
            self.has(pass_res, "hello-run")
            fail_code = self.bad(
                h.run_cli("python", directory, ["run", "--", h.PYTHON, "-c", "import sys; sys.exit(3)"]),
                3, "run exit 3")
            self.assertEqual(fail_code["status"], 3)
            missing = self.bad(
                h.run_cli("python", directory, ["run", "--", "definitely-missing-command-xyz-123"]),
                127, "run missing")
            self.has(missing, "命令启动失败")

            script_file = os.path.join(directory, ".flow", "tree_script.py")
            h.write_text(script_file, "\n".join([
                "import json, os, subprocess, sys, time",
                'g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])',
                'with open(sys.argv[1], "w", encoding="utf-8") as f:',
                '    json.dump({"child": os.getpid(), "grand": g.pid}, f)',
                "time.sleep(60)",
                "",
            ]))
            timeout_res = self.bad(
                h.run_cli("python", directory,
                          ["run", "--timeout", "1", "--", h.PYTHON, script_file, pid_file]),
                124, "run timeout")
            self.has(timeout_res, "命令超时（1 秒），正在终止进程树：pid=")
            tree_pids = h.read_json(pid_file)
            self.assertGreater(tree_pids["child"], 0)
            self.assertGreater(tree_pids["grand"], 0)
            self.assertTrue(
                h.wait_for(lambda: not h.pid_alive(tree_pids["child"]) and not h.pid_alive(tree_pids["grand"]), 8.0),
                f"超时后子进程与孙进程均应终止：{tree_pids}")

            bad_cases = [
                (["run", "--timeout", "abc", "--", h.PYTHON, "-c", "pass"], 2, "--timeout 必须是正数（秒）"),
                (["run", "--timeout=0", "--", h.PYTHON, "-c", "pass"], 2, "--timeout 必须是正数（秒）"),
                (["run", "--timeout=-1", "--", h.PYTHON, "-c", "pass"], 2, "--timeout 必须是正数（秒）"),
                (["run", "--timeout"], 2, "选项 --timeout 缺少参数"),
                (["run", "--bad", "--", h.PYTHON, "-c", "pass"], 2, "未知选项：--bad"),
                (["run"], 2, "用法：flow run [--timeout N] [--bg] -- <命令...> 或 flow run ps / flow run stop <runId>"),
                (["run", "ps", "extra"], 2, "用法：flow run ps"),
                (["run", "stop"], 2, "用法：flow run stop <runId>"),
                (["run", "stop", "../bad"], 2, "非法的 runId：../bad"),
                (["run", "--bg", "--", "definitely-missing-command-xyz-123"], 127, "后台命令启动失败"),
            ]
            for args, code, expected in bad_cases:
                res = self.bad(h.run_cli("python", directory, args), code, f"run usage {args}")
                self.has(res, expected)
            self.has(self.bad(h.run_cli("python", directory, ["run", "stop", "missing-run"]), 1, "stop missing"),
                     "未找到后台进程：missing-run")

            bg = self.ok(
                h.run_cli("python", directory,
                          ["run", "--bg", "--", h.PYTHON, "-c", "import time; time.sleep(60)"]),
                "run bg")
            m = re.search(r"已后台启动: (r-[0-9]+-[0-9a-f]+) pid=(\d+) 日志=([^\s]+)", bg["output"])
            self.assertIsNotNone(m, f"后台启动输出应含 id/pid/日志：\n{bg['output']}")
            bg_id = m.group(1)
            bg_pid = int(m.group(2))
            self.assertEqual(m.group(3), f".flow/logs/{bg_id}.log")
            self.assertTrue(os.path.exists(os.path.join(directory, ".flow", "run", f"{bg_id}.json")))
            self.assertTrue(os.path.exists(os.path.join(directory, ".flow", "logs", f"{bg_id}.log")))
            self.assertTrue(h.wait_for(lambda: h.pid_alive(bg_pid), 5.0), "后台进程应存活")
            ps = self.ok(h.run_cli("python", directory, ["run", "ps"]), "run ps")
            self.has(ps, f"id={bg_id} pid={bg_pid} 状态=运行中", "命令=")
            self.assertIn(f".flow/logs/{bg_id}.log", ps["output"])

            residual = self.bad(h.run_cli("python", directory, ["verify"]), 1, "verify residual")
            self.has(residual,
                     "[失败] 残留进程: 发现存活进程 1 个",
                     f"残留进程：id={bg_id} pid={bg_pid} cmd=",
                     f"请运行 flow run stop {bg_id}")

            stop = self.ok(h.run_cli("python", directory, ["run", "stop", bg_id]), "run stop")
            self.has(stop, f"已终止 {bg_id} pid={bg_pid}")
            self.assertNotIn("进程已结束", stop["output"])
            self.assertFalse(os.path.exists(os.path.join(directory, ".flow", "run", f"{bg_id}.json")),
                             "stop 后应清理注册表")
            self.assertTrue(h.wait_for(lambda: not h.pid_alive(bg_pid), 8.0), "stop 后进程应终止")
            bg_pid = None
            ps_after = self.ok(h.run_cli("python", directory, ["run", "ps"]), "run ps after stop")
            self.has(ps_after, "无运行中进程")
            self.ok(h.run_cli("python", directory, ["verify"]), "verify after stop")

            bg2 = self.ok(
                h.run_cli("python", directory,
                          ["run", "--bg", "--", h.PYTHON, "-c", "import sys; sys.exit(0)"]),
                "run bg short")
            m2 = re.search(r"已后台启动: (r-[0-9]+-[0-9a-f]+) pid=(\d+)", bg2["output"])
            self.assertIsNotNone(m2)
            id2 = m2.group(1)
            pid2 = int(m2.group(2))
            self.assertTrue(h.wait_for(lambda: not h.pid_alive(pid2), 5.0), "短命令进程应结束")
            stop2 = self.ok(h.run_cli("python", directory, ["run", "stop", id2]), "stop dead")
            self.has(stop2, f"已终止 {id2} pid={pid2}（进程已结束，仅清理登记）")
            self.assertFalse(os.path.exists(os.path.join(directory, ".flow", "run", f"{id2}.json")))

            proc = subprocess.Popen([h.PYTHON, "-c", "import sys; sys.exit(0)"])
            dead_pid = proc.pid
            proc.wait(timeout=10)
            self.assertTrue(h.wait_for(lambda: not h.pid_alive(dead_pid), 5.0), "夹具进程应已结束")
            h.write_json(os.path.join(directory, ".flow", "run", "dead-run.json"), {
                "id": "dead-run", "cmd": [h.PYTHON, "-c", "pass"], "pid": dead_pid,
                "startedAt": "2026-01-01T00:00:00.000Z", "log": ".flow/logs/dead-run.log",
            })
            ver_dead = self.ok(h.run_cli("python", directory, ["verify"]), "verify dead registry")
            self.has(ver_dead, "[通过] 残留进程: 无残留进程（清理已结束登记 1 条）")
            self.assertFalse(os.path.exists(os.path.join(directory, ".flow", "run", "dead-run.json")))

            h.write_text(os.path.join(directory, ".flow", "run", "bad.json"), "{bad")
            h.write_text(os.path.join(directory, ".flow", "run", "empty.json"), "{}")
            ver_bad = self.bad(h.run_cli("python", directory, ["verify"]), 1, "verify invalid registry")
            self.has(ver_bad,
                     "[失败] 残留进程: 发现异常登记 2 个",
                     "注册表文件无法解析或格式无效：bad.json",
                     "注册表文件无法解析或格式无效：empty.json")
            ps_bad = self.ok(h.run_cli("python", directory, ["run", "ps"]), "run ps invalid registry")
            self.has(ps_bad,
                     "无运行中进程",
                     "警告：注册表文件无法解析：bad.json",
                     "警告：注册表文件无法解析：empty.json")
            os.unlink(os.path.join(directory, ".flow", "run", "bad.json"))
            os.unlink(os.path.join(directory, ".flow", "run", "empty.json"))
            self.ok(h.run_cli("python", directory, ["verify"]), "verify after cleanup registry")
        finally:
            if bg_id:
                h.kill_pid(bg_pid)
            if tree_pids:
                h.kill_pid(tree_pids["child"])
                h.kill_pid(tree_pids["grand"])
            h.cleanup(directory)


if __name__ == "__main__":
    unittest.main()
