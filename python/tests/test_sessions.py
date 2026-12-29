# -*- coding: utf-8 -*-
"""V1.1 并行会话自测：会话生命周期、认领、分区、会话门禁与 hooks。"""
import json
import os
import unittest

import helpers as h


class SessionsTest(unittest.TestCase):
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

    def test_session_lifecycle(self):
        directory = h.baseline_project("python", prefix="sess-life")
        try:
            sf = os.path.join(directory, ".flow", "sessions.json")
            data = h.read_json(sf)
            self.assertEqual(data["version"], 1)
            self.assertEqual(len(data["sessions"]), 1)
            self.assertEqual(data["sessions"][0]["id"], "default")
            self.assertEqual(data["sessions"][0]["status"], "active")
            self.assertIsNone(data["sessions"][0]["currentTaskId"])

            self.has(self.ok(h.run_cli("python", directory, ["--version"]), "version"), "dev-flow-kit 1.2.0")
            self.has(self.ok(h.run_cli("python", directory, ["--help"]), "help"),
                     "dev-flow-kit（Python 版）1.2.0", "session new")
            self.has(self.ok(h.run_cli("python", directory, ["session", "new", "--id", "feature-a"]), "new"),
                     "已创建会话：feature-a")
            self.has(self.bad(h.run_cli("python", directory, ["session", "new", "--id", "feature-a"]), 2, "dup"),
                     "会话 ID 已存在：feature-a")
            self.has(self.bad(h.run_cli("python", directory, ["session", "new", "--id", "bad/id"]), 2, "bad id"),
                     "会话 ID 非法：bad/id")
            self.has(self.ok(h.run_cli("python", directory, ["session", "new"]), "auto id"), "已创建会话：s-")
            self.has(self.ok(h.run_cli("python", directory, ["session", "list"]), "list"),
                     "- default [active] 当前任务=无", "- feature-a [active] 当前任务=无")
            self.assertTrue(os.path.exists(os.path.join(directory, "CURRENT_TASK.feature-a.md")))
            show = self.ok(h.run_cli("python", directory, ["session", "show", "feature-a"]), "show")
            self.has(show, "会话: feature-a", "状态: active", "当前任务: 无", "归属任务:", "（无）")
            self.has(self.bad(h.run_cli("python", directory, ["session", "show", "nope"]), 2, "show missing"),
                     "会话不存在：nope")
            self.has(self.bad(h.run_cli("python", directory, ["session", "close", "default"]), 2, "close default"),
                     "默认会话不可关闭")
            self.has(self.ok(h.run_cli("python", directory, ["session", "close", "feature-a"]), "close"),
                     "已关闭会话：feature-a")
            self.has(self.ok(h.run_cli("python", directory, ["session", "list", "--all"]), "list all"),
                     "- feature-a [closed] 当前任务=无")
            self.has(self.bad(h.run_cli("python", directory, ["session", "new", "--id", "feature-a"]), 2, "closed reuse"),
                     "会话 ID 已存在（已关闭，不可复用）：feature-a")
            self.has(self.bad(h.run_cli("python", directory, ["task", "list", "--session", "feature-a"]), 2, "closed session"),
                     "会话已关闭：feature-a")
            self.has(self.bad(h.run_cli("python", directory, ["task", "list", "--session=missing"]), 2, "missing session"),
                     "会话不存在：missing，请先运行 flow session new --id missing")
            self.has(self.bad(h.run_cli("python", directory, ["task", "list"], env={"FLOW_SESSION": "missing"}),
                              2, "env missing session"),
                     "会话不存在：missing，请先运行 flow session new --id missing")
            self.bad(h.run_cli("python", directory, ["session", "new", "--session"]), 2, "missing session option value")
        finally:
            h.cleanup(directory)

    def test_task_claim_ownership_cards(self):
        directory = h.baseline_project("python", prefix="sess-claim")
        try:
            self.ok(h.run_cli("python", directory, ["session", "new", "--id", "a"]), "new a")
            self.ok(h.run_cli("python", directory, ["session", "new", "--id", "b"]), "new b")
            task_a = {
                "id": "TA", "title": "任务A", "acceptance": "a", "spec": "docs/specs/demo.md",
                "contracts": [h.contract_rel("python", "demo")],
                "steps": [{"title": "实现A", "status": "todo", "touches": ["src/a.py"]}],
            }
            task_b = {
                "id": "TB", "title": "任务B", "acceptance": "b", "spec": "docs/specs/demo.md",
                "contracts": [h.contract_rel("python", "demo")],
                "steps": [{"title": "实现B", "status": "todo", "touches": ["src/b.py"]}],
            }
            self.ok(h.run_cli("python", directory, ["task", "add", "--json", json.dumps(task_a, ensure_ascii=False),
                                                     "--session", "a"]), "add A")
            self.ok(h.run_cli("python", directory, ["task", "add", "--json", json.dumps(task_b, ensure_ascii=False),
                                                     "--session", "b"]), "add B")
            self.assertTrue(os.path.exists(os.path.join(directory, "CURRENT_TASK.a.md")))
            self.assertTrue(os.path.exists(os.path.join(directory, "CURRENT_TASK.b.md")))
            self.assertIn("- 会话: a", h.read_text(os.path.join(directory, "CURRENT_TASK.a.md")))
            self.assertIn("- 会话: b", h.read_text(os.path.join(directory, "CURRENT_TASK.b.md")))
            self.assertEqual(h.read_text(os.path.join(directory, "CURRENT_TASK.md")),
                             "# 当前任务\n\n当前没有进行中的任务。\n")

            self.has(self.bad(h.run_cli("python", directory, ["step", "TA", "1", "done", "--session", "b"]),
                              2, "cross step"), "任务 TA 未由会话 b 认领")
            self.ok(h.run_cli("python", directory, ["step", "TA", "1", "done", "--session", "a"]), "own step")
            self.has(self.bad(h.run_cli("python", directory, ["session", "claim", "TA", "--session", "b"]),
                              2, "claim conflict"), "任务已归属其他会话：TA（归属会话：a）")

            task_a2 = {
                "id": "TA2", "title": "任务A2", "acceptance": "a2", "spec": "docs/specs/demo.md",
                "contracts": [h.contract_rel("python", "demo")],
                "steps": [{"title": "实现A2", "status": "todo", "touches": ["src/a.py"]}],
            }
            self.ok(h.run_cli("python", directory, ["task", "add", "--json", json.dumps(task_a2, ensure_ascii=False),
                                                     "--session", "a"]), "add A2")
            a_file = h.read_json(os.path.join(directory, "tasks/active/TA.json"))
            self.assertIsNone(a_file["session"])
            idx = h.read_json(os.path.join(directory, "tasks/index.json"))
            self.assertIsNone(idx["current"], "default current 不受非默认会话影响")
            self.has(self.bad(h.run_cli("python", directory, ["session", "close", "a"]), 2, "close busy"),
                     "仍有未完成任务或当前任务")

            self.ok(h.run_cli("python", directory, ["task", "done", "TA2", "--session", "a"]), "done A2")
            done_a2 = h.read_json(os.path.join(directory, "tasks/active/TA2.json"))
            self.assertIsNone(done_a2["session"])
            self.assertEqual(done_a2["completedBy"], "a")
            self.has(self.bad(h.run_cli("python", directory, ["session", "claim", "TA2", "--session", "b"]),
                              2, "claim done"), "不能认领已完成任务：TA2")
            self.ok(h.run_cli("python", directory, ["session", "close", "a"]), "close a")
            self.has(self.bad(h.run_cli("python", directory, ["session", "close", "b"]), 2, "close b busy"),
                     "仍有未完成任务或当前任务")
            self.ok(h.run_cli("python", directory, ["session", "close", "b", "--force"]), "force close b")
            self.assertIsNone(h.read_json(os.path.join(directory, "tasks/active/TB.json"))["session"])
        finally:
            h.cleanup(directory)

    def test_start_session_auto_create_and_requirements(self):
        directory = h.baseline_project("python", prefix="sess-start")
        try:
            res = self.ok(h.run_cli("python", directory,
                                    ["start", "--session", "s1", "--recover", "并行会话需求原文"]), "start s1")
            self.has(res, "# 会话开场", "模式: 恢复（上下文压缩后）", "会话: s1", "并行会话需求原文", "## 任务卡")
            data = h.read_json(os.path.join(directory, ".flow/sessions.json"))
            self.assertTrue(any(s["id"] == "s1" for s in data["sessions"]))
            self.assertTrue(os.path.exists(os.path.join(directory, "CURRENT_TASK.s1.md")))
            env = self.ok(h.run_cli("python", directory, ["start", "通过环境变量选择会话"],
                                    env={"FLOW_SESSION": "s1"}), "start env")
            self.has(env, "会话: s1", "通过环境变量选择会话")
            default_res = self.ok(h.run_cli("python", directory, ["start", "默认会话不附加会话行"]), "start default")
            self.assertNotIn("会话: ", default_res["output"])
            self.ok(h.run_cli("python", directory, ["session", "close", "s1"]), "close s1")
            self.has(self.bad(h.run_cli("python", directory, ["start", "--session", "s1", "已关闭拒绝"]),
                              2, "start closed"), "会话已关闭：s1")
            req = h.read_text(os.path.join(directory, "docs/flow/requirements.md"))
            self.assertEqual(req.count("dev-flow-kit:requirement"), 3)
        finally:
            h.cleanup(directory)

    def test_partition_conflict_and_session_scoped_gates(self):
        directory = h.baseline_project("python", prefix="sess-gates")
        try:
            self.ok(h.run_cli("python", directory, ["session", "new", "--id", "a"]), "new a")
            self.ok(h.run_cli("python", directory, ["session", "new", "--id", "b"]), "new b")
            def mk_task(tid, touch):
                return {
                    "id": tid, "title": tid, "acceptance": tid, "spec": "docs/specs/demo.md",
                    "contracts": [h.contract_rel("python", "demo")],
                    "steps": [{"title": "实现", "status": "todo", "touches": [touch]}],
                }
            self.ok(h.run_cli("python", directory, ["task", "add", "--json",
                                                     json.dumps(mk_task("A1", "src/a.py"), ensure_ascii=False),
                                                     "--session", "a"]), "A1")
            self.has(self.bad(h.run_cli("python", directory, ["task", "add", "--json",
                                                               json.dumps(mk_task("B1", "src/a.py"), ensure_ascii=False),
                                                               "--session", "b"]), 2, "overlap"), "会话分区冲突")
            self.ok(h.run_cli("python", directory, ["task", "add", "--json",
                                                     json.dumps(mk_task("B2", "src/b.py"), ensure_ascii=False),
                                                     "--session", "b"]), "B2")

            h.write_text(os.path.join(directory, "src/a.py"), h.default_source("python") + "\n# a change\n")
            h.write_text(os.path.join(directory, "src/b.py"), "b = 1\n")
            self.ok(h.run_cli("python", directory, ["verify", "--session", "a"]), "verify a")
            fin_a = self.ok(h.run_cli("python", directory, ["finish", "--session", "a"]), "finish a")
            self.has(fin_a, "[通过] 收工任务: A1", "[通过] 任务状态: 无 in_progress 任务")
            self.ok(h.run_cli("python", directory, ["verify", "--session", "b"]), "verify b")

            h.write_text(os.path.join(directory, "src/extra.py"), "x = 1\n")
            self.has(self.bad(h.run_cli("python", directory, ["verify", "--session", "a"]), 1, "unowned"),
                     "越界改动文件：src/extra.py")
            os.unlink(os.path.join(directory, "src/extra.py"))

            ver_a = self.ok(h.run_cli("python", directory, ["verify", "--session", "a"]), "verify a parallel")
            self.has(ver_a, "[通过] 会话一致性:")
            ver_def = self.ok(h.run_cli("python", directory, ["verify"]), "verify default")
            self.has(ver_def, "[通过] 会话一致性:")
        finally:
            h.cleanup(directory)

    def test_hooks_session_ownership_pre_push_and_doctor(self):
        directory = h.baseline_project(
            "python", prefix="sess-hooks",
            test_command=[
                "{python}", "-c",
                "import sys; open(sys.argv[1], 'a').write('x')",
                "{root}/.flow/logs/prepush-count.txt",
            ],
        )
        try:
            self.ok(h.run_cli("python", directory, ["init", "--lang", "python", "--install-hooks"]),
                    "install hooks")
            self.ok(h.run_cli("python", directory, ["session", "new", "--id", "a"]), "new a")
            self.ok(h.run_cli("python", directory, ["session", "new", "--id", "b"]), "new b")
            def add_task(tid, touch):
                return self.ok(h.run_cli("python", directory, [
                    "task", "add", "--json", json.dumps({
                        "id": tid, "title": tid, "acceptance": tid.lower(),
                        "spec": "docs/specs/demo.md",
                        "contracts": [h.contract_rel("python", "demo")],
                        "steps": [{"title": "实现", "status": "todo", "touches": [touch]}],
                    }, ensure_ascii=False), "--session", "a" if tid == "HA" else "b",
                ]), f"add {tid}")
            add_task("HA", "src/a.py")
            add_task("HB", "src/b.py")

            h.write_text(os.path.join(directory, "src/a.py"), "a = 1\n")
            h.write_text(os.path.join(directory, "src/b.py"), "b = 1\n")
            h.git(directory, ["add", "src/a.py", "src/b.py"])
            self.has(self.bad(h.run_cli("python", directory, ["hook", "pre-commit"]), 1, "mixed staged"),
                     "暂存改动同时属于多个会话")
            h.git(directory, ["reset"])
            h.write_text(os.path.join(directory, "src/unowned.py"), "u = 1\n")
            h.git(directory, ["add", "src/unowned.py"])
            self.has(self.bad(h.run_cli("python", directory, ["hook", "pre-commit"]), 1, "unowned staged"),
                     "越界改动文件：src/unowned.py")
            h.git(directory, ["reset"])
            os.unlink(os.path.join(directory, "src/unowned.py"))
            h.git(directory, ["add", "src/a.py"])
            pre = self.ok(h.run_cli("python", directory, ["hook", "pre-commit"]), "pre-commit a")
            self.has(pre, "暂存归属", "会话 a")
            h.git(directory, ["reset"])
            h.write_text(os.path.join(directory, "docs/specs/demo.md"),
                         "# 示例主题\n\n当前行为摘要。\n\n- 更新。\n")
            count_file = os.path.join(directory, ".flow", "logs", "prepush-count.txt")
            if os.path.exists(count_file):
                os.unlink(count_file)
            push = self.ok(h.run_cli("python", directory, ["hook", "pre-push"]), "pre-push all")
            self.has(push, "dev-flow-kit hook pre-push（等价 verify）",
                     "会话 default", "会话 a", "会话 b")
            self.assertEqual(len(h.read_text(count_file)), 1, "pre-push 多会话应只执行一次测试命令")
            self.assertEqual(push["output"].count("[通过] 测试命令"), 3,
                             "pre-push 每个会话仍应输出测试检查")
            doc = self.ok(h.run_cli("python", directory, ["doctor"]), "doctor")
            self.has(doc, "[通过] 会话一致性:")
            hb_file = os.path.join(directory, "tasks", "active", "HB.json")
            hb = h.read_json(hb_file)
            hb["steps"][0]["touches"] = ["src/a.py"]
            h.write_json(hb_file, hb)
            self.has(self.bad(h.run_cli("python", directory, ["doctor"]), 1, "doctor conflict"),
                     "分区重叠")
        finally:
            h.cleanup(directory)


if __name__ == "__main__":
    unittest.main()
