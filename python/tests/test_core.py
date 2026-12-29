# -*- coding: utf-8 -*-
"""核心命令自测：init/doctor、任务生命周期、new-adr。"""
import datetime
import json
import os
import sys
import unittest

import helpers as h


class CoreTest(unittest.TestCase):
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

    def no(self, res, *parts):
        for part in parts:
            self.assertNotIn(part, res["output"], f"输出不应包含 {part!r}：\n{res['output']}")
        return res

    def test_help_version_and_usage_errors(self):
        directory = h.temp_dir("usage")
        try:
            help_res = self.ok(h.run_cli("python", directory, ["--help"]), "help")
            self.has(help_res, "dev-flow-kit（Python 版）1.2.0", "init", "run ps")
            ver = self.ok(h.run_cli("python", directory, ["--version"]), "version")
            self.assertEqual(ver["stdout"].strip(), "dev-flow-kit 1.2.0")
            self.bad(h.run_cli("python", directory, []), 2, "无参数")
            self.has(h.run_cli("python", directory, ["nope"]), "未知命令：nope")
            self.has(self.bad(h.run_cli("python", directory, ["init", "--lang", "ruby"]), 2, "非法 lang"),
                     "--lang 只能是 node 或 python")
            self.has(self.bad(h.run_cli("python", directory, ["init", "--unknown"]), 2, "未知选项"),
                     "未知选项 --unknown")
            self.has(self.bad(h.run_cli("python", directory, ["init", "多余参数"]), 2, "多余位置参数"),
                     "init 不接受位置参数")
            self.has(self.bad(h.run_cli("python", directory, ["doctor", "多余"]), 2, "doctor 参数"),
                     "doctor 不接受参数")
        finally:
            h.cleanup(directory)

    def test_init_creates_and_doctor_and_merge(self):
        directory = h.temp_dir("init")
        try:
            res = self.ok(h.run_cli("python", directory, ["init", "--lang", "node", "--merge-agents"]), "init")
            self.has(res, "已创建 flow.config.json（language=node）",
                     "已创建 AGENTS.md（含 dev-flow-kit 铁律）", "初始化完成")
            cfg = h.read_json(os.path.join(directory, "flow.config.json"))
            self.assertEqual(cfg["version"], 1)
            self.assertEqual(cfg["language"], "node")
            self.assertEqual(cfg["paths"]["sourceRoots"], ["src"])
            self.assertEqual(cfg["paths"]["contractsDir"], "test/contracts")
            self.assertEqual(cfg["commands"]["test"], ["{node}", "--test"])
            for rel in [
                "AGENTS.md", "CURRENT_TASK.md", "tasks/index.json",
                "docs/specs/README.md", "docs/specs/_template.md", "docs/specs/_todo.md",
                "docs/adr/README.md", "docs/adr/_template.md", "docs/flow/UI_CHECKLIST.md",
                "test/contracts/_template.contract.test.js.example",
                "test/contracts/goldens/_template.json", "test/helpers/safe-spawn.js",
                ".flow/.gitignore",
            ]:
                self.assertTrue(os.path.exists(os.path.join(directory, rel)), f"缺少文件 {rel}")
            for d in ["tasks/active", "tasks/archive", "tasks/legacy", ".flow/logs", ".flow/run"]:
                self.assertTrue(os.path.isdir(os.path.join(directory, d)), f"缺少目录 {d}")
            self.assertEqual(h.read_text(os.path.join(directory, "CURRENT_TASK.md")),
                             "# 当前任务\n\n当前没有进行中的任务。\n")
            self.assertEqual(h.read_text(os.path.join(directory, ".flow", ".gitignore")),
                             "logs/\nrun/\nlock\n")
            index = h.read_json(os.path.join(directory, "tasks/index.json"))
            self.assertEqual(index["version"], 1)
            self.assertIsNone(index["current"])
            self.assertEqual(index["tasks"], [])
            agents = h.read_text(os.path.join(directory, "AGENTS.md"))
            self.assertIn("<!-- dev-flow-kit:begin -->", agents)
            self.assertIn("<!-- dev-flow-kit:end -->", agents)

            doc = self.ok(h.run_cli("python", directory, ["doctor"]), "doctor")
            self.has(doc, "[通过] 配置", "有效（language=node）", "[通过] 账本结构",
                     "[通过] 渲染一致性", "[通过] AGENTS 标记",
                     "[警告] git hooks: 非 git 仓库，跳过 hooks 检查")

            again = self.ok(h.run_cli("python", directory, ["init", "--lang", "python"]), "二次 init")
            self.has(again, "保持不变")
            self.assertEqual(h.read_json(os.path.join(directory, "flow.config.json"))["language"], "node")
            agents2 = h.read_text(os.path.join(directory, "AGENTS.md"))
            self.assertEqual(agents2.count("<!-- dev-flow-kit:begin -->"), 1)
        finally:
            h.cleanup(directory)

    def test_init_python_and_hooks_and_agents_merge(self):
        py_dir = h.temp_dir("init-py")
        git_dir = h.temp_dir("init-hooks")
        plain_dir = h.temp_dir("agents-merge")
        try:
            self.ok(h.run_cli("python", py_dir, ["init", "--lang", "python", "--merge-agents"]), "python init")
            cfg = h.read_json(os.path.join(py_dir, "flow.config.json"))
            self.assertEqual(cfg["language"], "python")
            self.assertEqual(cfg["paths"]["testsDir"], "tests")
            self.assertEqual(cfg["paths"]["contractsDir"], "tests/contracts")
            self.assertEqual(cfg["paths"]["goldensDir"], "tests/contracts/goldens")
            self.assertEqual(cfg["commands"]["test"],
                             ["{python}", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"])
            self.assertTrue(os.path.exists(os.path.join(py_dir, "tests/contracts/_template_contract.py.example")))
            self.assertTrue(os.path.exists(os.path.join(py_dir, "tests/helpers/managed_subprocess.py")))
            self.assertFalse(os.path.exists(os.path.join(py_dir, "test")))

            h.init_git(git_dir)
            self.ok(h.run_cli("python", git_dir, ["init", "--lang", "node", "--merge-agents", "--install-hooks"]),
                    "hooks init")
            hook_sh = h.read_text(os.path.join(git_dir, ".flow", "hook.sh"))
            self.assertIn('hook "$1"', hook_sh)
            self.assertIn("flow.py", hook_sh)
            for name in ["pre-commit", "pre-push"]:
                body = h.read_text(os.path.join(git_dir, ".git", "hooks", name))
                self.assertIn("dev-flow-kit", body)
                self.assertIn(name, body)
            doc = self.ok(h.run_cli("python", git_dir, ["doctor"]), "doctor hooks")
            self.has(doc, "[通过] git hooks: pre-commit 与 pre-push 已安装")

            original = "# 用户内容\n\n原有规则。\n"
            h.write_text(os.path.join(plain_dir, "AGENTS.md"), original)
            self.ok(h.run_cli("python", plain_dir, ["init", "--lang", "node"]), "init 无 merge")
            self.assertEqual(h.read_text(os.path.join(plain_dir, "AGENTS.md")), original)
            doc2 = self.bad(h.run_cli("python", plain_dir, ["doctor"]), 1, "doctor 无标记")
            self.has(doc2, "[失败] AGENTS 标记")
            merge_res = self.ok(h.run_cli("python", plain_dir, ["init", "--lang", "node", "--merge-agents"]), "merge")
            self.has(merge_res, "已向 AGENTS.md 追加 dev-flow-kit 铁律片段")
            merged = h.read_text(os.path.join(plain_dir, "AGENTS.md"))
            self.assertTrue(merged.startswith("# 用户内容"))
            self.assertIn("<!-- dev-flow-kit:begin -->", merged)
            self.assertEqual(merged.count("<!-- dev-flow-kit:begin -->"), 1)
        finally:
            h.cleanup(py_dir)
            h.cleanup(git_dir)
            h.cleanup(plain_dir)

    def test_task_lifecycle_and_render(self):
        directory = h.baseline_project("python", prefix="task")
        try:
            today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
            contract = h.contract_rel("python", "demo")
            task = {
                "id": "task-1",
                "title": "实现示例",
                "acceptance": "verify 输出通过 1 项",
                "spec": "docs/specs/demo.md",
                "contracts": [contract],
                "priority": 2,
                "steps": [
                    {"title": "改源码", "touches": ["src/demo.py"]},
                    {"title": "补充文档", "touches": ["docs/note.md"]},
                ],
            }
            add = self.ok(h.run_cli("python", directory, ["task", "add", "--json", json.dumps(task)]),
                          "task add")
            self.has(add, "已登记任务 task-1 并设为当前任务")
            self.no(add, "提示：新任务缺少")
            lst = self.ok(h.run_cli("python", directory, ["task", "list"]), "list")
            self.has(lst, "* task-1 [todo] 实现示例")

            index = h.read_json(os.path.join(directory, "tasks/index.json"))
            self.assertEqual(index["current"], "task-1")
            self.assertEqual(len(index["tasks"]), 1)
            self.assertEqual(index["tasks"][0], {
                "id": "task-1", "title": "实现示例", "status": "todo",
                "file": "active/task-1.json", "created": today, "session": "default",
            })
            saved = h.read_json(os.path.join(directory, "tasks/active/task-1.json"))
            self.assertEqual(saved["priority"], 2)
            self.assertEqual(saved["contracts"][0], contract)
            self.assertEqual(saved["steps"][0]["status"], "todo")
            self.assertEqual(saved["steps"][0]["touches"], ["src/demo.py"])
            self.assertEqual(saved["steps"][1]["touches"], ["docs/note.md"])

            expected_render = "\n".join([
                "# 当前任务", "",
                "- 任务 ID: task-1",
                "- 标题: 实现示例",
                "- 状态: todo",
                f"- 创建日期: {today}",
                "- 验收标准: verify 输出通过 1 项",
                "- SPEC: docs/specs/demo.md",
                f"- 契约: {contract}",
                "- 需要 ADR: 否",
                "- 基础设施任务: 否",
                "- 预计改动范围: src/demo.py, docs/note.md",
                "",
                "## 步骤", "",
                "- [ ] 1. 改源码 （范围: src/demo.py）",
                "- [ ] 2. 补充文档 （范围: docs/note.md）",
                "",
            ])
            self.assertEqual(h.read_text(os.path.join(directory, "CURRENT_TASK.md")), expected_render)

            step1 = self.ok(h.run_cli("python", directory, ["step", "task-1", "1", "done"]), "step done")
            self.has(step1, "步骤 1. 改源码 已标记为 done")
            self.assertEqual(h.read_json(os.path.join(directory, "tasks/active/task-1.json"))["status"], "in_progress")
            self.assertEqual(h.read_json(os.path.join(directory, "tasks/index.json"))["tasks"][0]["status"], "in_progress")
            render1 = h.read_text(os.path.join(directory, "CURRENT_TASK.md"))
            self.assertIn("- 状态: in_progress", render1)
            self.assertIn("- [x] 1. 改源码 （范围: src/demo.py）", render1)

            self.ok(h.run_cli("python", directory, ["step", "task-1", "1", "todo"]), "step todo")
            self.assertEqual(h.read_json(os.path.join(directory, "tasks/active/task-1.json"))["status"], "in_progress")
            self.assertIn("- [ ] 1. 改源码", h.read_text(os.path.join(directory, "CURRENT_TASK.md")))

            self.has(self.bad(h.run_cli("python", directory, ["step", "task-1", "5", "done"]), 1, "越界"),
                     "步骤序号越界：5")
            self.has(self.bad(h.run_cli("python", directory, ["step", "task-1", "x", "done"]), 2, "非法序号"),
                     "步骤序号必须是 1 起始的正整数")
            self.has(self.bad(h.run_cli("python", directory, ["step", "task-1", "1", "doing"]), 2, "非法状态"),
                     "步骤状态只能是 done 或 todo")
            self.has(self.bad(h.run_cli("python", directory, ["step", "missing", "1", "done"]), 1, "缺任务"),
                     "未找到活跃任务：missing")
            self.has(self.bad(h.run_cli("python", directory, ["step", "task-1", "1"]), 2, "缺参数"),
                     "用法：flow step")

            h.write_text(os.path.join(directory, "CURRENT_TASK.md"), "手改内容\n")
            v1 = self.bad(h.run_cli("python", directory, ["verify"]), 1, "渲染不一致 verify")
            self.has(v1, "[失败] 渲染一致性", "禁止手改")
            d1 = self.bad(h.run_cli("python", directory, ["doctor"]), 1, "渲染不一致 doctor")
            self.has(d1, "[失败] 渲染一致性: CURRENT_TASK.md 与账本不一致")
            rerender = self.ok(h.run_cli("python", directory, ["task", "render"]), "render")
            self.has(rerender, "已刷新 CURRENT_TASK.md")
            self.ok(h.run_cli("python", directory, ["verify"]), "修复后 verify")

            self.has(self.bad(h.run_cli("python", directory, ["task", "list", "多余"]), 2, "list 参数"),
                     "task list 不接受参数")
            self.has(self.bad(h.run_cli("python", directory, ["task", "add", "多余"]), 2, "add 位置参数"),
                     "task add 不接受位置参数")
            self.has(self.bad(h.run_cli("python", directory, ["task", "add", "--json", "{bad"]), 2, "json 解析"),
                     "--json 解析失败")
            self.has(self.bad(h.run_cli("python", directory, ["task", "add", "--json", json.dumps(task)]),
                              1, "重复 id"), "任务 id 已存在：task-1")
            self.has(self.bad(h.run_cli("python", directory,
                                        ["task", "add", "--id", "bad id", "--title", "x", "--acceptance", "y"]),
                              2, "非法 id"), "任务字段无效")
            self.has(self.bad(h.run_cli("python", directory, ["task", "render", "多余"]), 2, "render 参数"),
                     "task render 不接受参数")
            self.has(self.bad(h.run_cli("python", directory, ["task", "done"]), 2, "done 缺 id"),
                     "用法：flow task done <任务id>")
            self.has(self.bad(h.run_cli("python", directory, ["task", "done", "missing"]), 1, "done 缺任务"),
                     "未找到活跃任务：missing")
            self.has(self.bad(h.run_cli("python", directory, ["task", "nope"]), 2, "未知子命令"),
                     "未知 task 子命令：nope")
            self.has(self.bad(h.run_cli("python", directory, ["task"]), 2, "缺子命令"), "用法：flow task")

            t1 = self.ok(h.run_cli("python", directory, ["task", "add", "--title", "自动一", "--acceptance", "验收一"]),
                         "自动编号1")
            self.has(t1, "已登记任务 T1 并设为当前任务", "提示：新任务缺少 spec 或 contracts")
            t2 = self.ok(h.run_cli("python", directory,
                                   ["task", "add", "--title", "自动二", "--acceptance", "验收二", "--infra"]),
                         "自动编号2")
            self.has(t2, "已登记任务 T2 并设为当前任务")
            self.no(t2, "提示：新任务缺少")
            self.assertEqual(h.read_json(os.path.join(directory, "tasks/active/T1.json"))["status"], "todo")

            done2 = self.ok(h.run_cli("python", directory, ["task", "done", "T2"]), "done T2")
            self.has(done2, "任务 T2 已完成，已清空当前任务")
            self.assertEqual(h.read_json(os.path.join(directory, "tasks/active/T2.json"))["doneAt"], today)
            self.assertIsNone(h.read_json(os.path.join(directory, "tasks/index.json"))["current"])
            self.assertEqual(h.read_text(os.path.join(directory, "CURRENT_TASK.md")),
                             "# 当前任务\n\n当前没有进行中的任务。\n")
            self.ok(h.run_cli("python", directory, ["session", "claim", "T1"]), "claim T1")
            done1 = self.ok(h.run_cli("python", directory, ["task", "done", "T1"]), "done T1")
            self.has(done1, "任务 T1 已完成，已清空当前任务")
            self.ok(h.run_cli("python", directory, ["session", "claim", "task-1"]), "claim task-1")
            done3 = self.ok(h.run_cli("python", directory, ["task", "done", "task-1"]), "done task-1")
            self.has(done3, "任务 task-1 已完成，已清空当前任务")

            self.has(self.bad(h.run_cli("python", directory, ["task", "archive", "--days", "-1"]), 2, "负数 days"),
                     "--days 必须是非负整数")
            self.has(self.bad(h.run_cli("python", directory, ["task", "archive", "--days", "1.5"]), 2, "小数 days"),
                     "--days 必须是非负整数")
            self.has(self.bad(h.run_cli("python", directory, ["task", "archive", "--days", "1.0"]), 2, "1.0 days"),
                     "--days 必须是非负整数")
            self.has(self.bad(h.run_cli("python", directory, ["task", "archive", "--days", "1e2"]), 2, "1e2 days"),
                     "--days 必须是非负整数")
            self.has(self.bad(h.run_cli("python", directory, ["task", "archive", "--days", "abc"]), 2, "非数字 days"),
                     "--days 必须是非负整数")
            self.has(self.bad(h.run_cli("python", directory, ["task", "archive", "多余"]), 2, "archive 位置参数"),
                     "task archive 不接受位置参数")
            none = self.ok(h.run_cli("python", directory, ["task", "archive", "--days", "0"]), "archive 无")
            self.has(none, "没有需要归档的任务")

            p1 = os.path.join(directory, "tasks/active/task-1.json")
            saved1 = h.read_json(p1)
            saved1["doneAt"] = "2020-01-01"
            h.write_json(p1, saved1)
            arch1 = self.ok(h.run_cli("python", directory, ["task", "archive", "--days", "7"]), "archive old")
            self.has(arch1, "已归档 1 个任务：task-1")
            self.assertFalse(os.path.exists(p1))
            self.assertFalse(any(t["id"] == "task-1" for t in
                                 h.read_json(os.path.join(directory, "tasks/index.json"))["tasks"]))
            arch_old = h.read_json(os.path.join(directory, "tasks/archive/2020-01.json"))
            self.assertEqual(len(arch_old), 1)
            self.assertEqual(arch_old[0]["id"], "task-1")
            self.assertEqual(arch_old[0]["doneAt"], "2020-01-01")

            arch_all = self.ok(h.run_cli("python", directory, ["task", "archive", "--all"]), "archive all")
            self.has(arch_all, "已归档 2 个任务：T1, T2")
            self.assertEqual(h.read_json(os.path.join(directory, "tasks/index.json"))["tasks"], [])
            month_file = os.path.join(directory, "tasks/archive", f"{today[:7]}.json")
            self.assertEqual(len(h.read_json(month_file)), 2)
            self.ok(h.run_cli("python", directory, ["verify"]), "归档后 verify")
        finally:
            h.cleanup(directory)

    def test_verify_reuses_git_context(self):
        directory = h.baseline_project("python", prefix="perf-git")
        try:
            h.write_text(os.path.join(directory, "src/demo.py"),
                         h.default_source("python") + "\n# perf\n")
            python_dir = os.path.join(h.KIT_ROOT, "python")
            if python_dir not in sys.path:
                sys.path.insert(0, python_dir)
            from unittest import mock
            from flowlib import checks, gitutil
            from flowlib.config import load_config

            self.assertTrue(hasattr(gitutil, "create_context"), "gitutil 应提供单次执行上下文")
            calls = []
            real = gitutil.run_git

            def spy(root, args):
                calls.append(list(args))
                return real(root, args)

            with mock.patch.object(gitutil, "run_git", side_effect=spy):
                cfg = load_config(directory)
                checks.run_verify_checks(directory, cfg, "default")

            def count(pred):
                return sum(1 for args in calls if pred(args))

            self.assertGreater(len(calls), 0, "应记录到 git 调用")
            self.assertLessEqual(
                count(lambda a: a[0] == "rev-parse" and "--is-inside-work-tree" in a), 1,
                f"--is-inside-work-tree 应至多 1 次：{calls}",
            )
            self.assertLessEqual(count(lambda a: a[0] == "ls-tree"), 1, f"ls-tree 应至多 1 次：{calls}")
            self.assertLessEqual(count(lambda a: a[0] == "show"), 1,
                                 f"show 应至多 1 次（每个改动源文件一次）：{calls}")
            self.assertLessEqual(len(calls), 6, f"verify 的 git 调用应 <= 6 次，实际 {len(calls)}：{calls}")
        finally:
            h.cleanup(directory)

    def test_new_adr_numbering_and_template(self):
        directory = h.baseline_project("python", prefix="adr")
        try:
            r1 = self.ok(h.run_cli("python", directory, ["new-adr", "第一条 决策"]), "adr1")
            self.has(r1, "已创建 ADR：docs/adr/0001-第一条-决策.md")
            a1 = h.read_text(os.path.join(directory, "docs/adr/0001-第一条-决策.md"))
            self.assertIn("0001", a1)
            self.assertIn("第一条 决策", a1)
            for sec in ["## 状态", "## 背景", "## 决策", "## 后果"]:
                self.assertIn(sec, a1)
            r2 = self.ok(h.run_cli("python", directory, ["new-adr", "含/非法:字符*标题"]), "adr2")
            self.has(r2, "已创建 ADR：docs/adr/0002-含-非法-字符-标题.md")
            self.assertIn("0002", h.read_text(os.path.join(directory, "docs/adr/0002-含-非法-字符-标题.md")))

            h.write_text(os.path.join(directory, "docs/adr/_template.md"), "# 自定义 ADR {{num}}: {{title}}\n")
            r3 = self.ok(h.run_cli("python", directory, ["new-adr", "用项目模板"]), "adr3")
            self.has(r3, "docs/adr/0003-用项目模板.md")
            self.assertEqual(h.read_text(os.path.join(directory, "docs/adr/0003-用项目模板.md")),
                             "# 自定义 ADR 0003: 用项目模板\n")
            self.has(self.bad(h.run_cli("python", directory, ["new-adr"]), 2, "缺标题"), "用法：flow new-adr <标题>")
            self.has(self.bad(h.run_cli("python", directory, ["new-adr", "--bad"]), 2, "未知选项"), "未知选项 --bad")
        finally:
            h.cleanup(directory)


if __name__ == "__main__":
    unittest.main()
