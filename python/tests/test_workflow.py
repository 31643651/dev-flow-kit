# -*- coding: utf-8 -*-
"""工作流自测：start、verify/finish、作用域/docsMap、扩展检查、意图门禁、hooks。"""
import json
import os
import re
import unittest

import helpers as h

LANG = "python"


def valid_task(**overrides):
    task = {
        "id": "task-1",
        "title": "门禁任务",
        "acceptance": "verify 输出通过",
        "spec": "docs/specs/demo.md",
        "contracts": [h.contract_rel(LANG, "demo")],
        "steps": [{"title": "实现", "status": "todo", "touches": ["src/demo.py"]}],
    }
    task.update(overrides)
    return task


def write_old_adr(directory):
    h.write_text(os.path.join(directory, "docs/adr/0001-old.md"), "\n".join([
        "# ADR-0001: 旧决策", "", "## 状态", "", "已接受", "",
        "## 背景", "", "背景。", "", "## 决策", "", "决策。", "", "## 后果", "", "后果。", "",
    ]))


def write_valid_adr(directory, rel, title="新决策"):
    h.write_text(os.path.join(directory, rel), "\n".join([
        f"# ADR: {title}", "", "## 状态", "", "已接受", "",
        "## 背景", "", "背景。", "", "## 决策", "", "决策。", "", "## 后果", "", "后果。", "",
    ]))


def remove_removable(directory):
    h.write_text(os.path.join(directory, "src/demo.py"),
                 "def keep():\n    return 1\n\n\ntail = 3\n")


class WorkflowTest(unittest.TestCase):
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

    def add_task(self, directory, task):
        clean = {k: v for k, v in task.items() if v is not None}
        return self.ok(h.run_cli("python", directory,
                                 ["task", "add", "--json", json.dumps(clean, ensure_ascii=False)]),
                       f"task add {task.get('id', '')}")

    def test_start_session_context(self):
        directory = h.baseline_project(
            "python", prefix="start",
            before_commit=lambda d: h.write_text(
                os.path.join(d, h.goldens_rel(LANG, "demo")), '{"eps":0.01,"cases":[1,2,3]}\n'),
        )
        empty = h.temp_dir("start-noconfig")
        try:
            self.add_task(directory, {
                "id": "start-1", "title": "开场任务", "acceptance": "start 输出完整",
                "spec": "docs/specs/demo.md", "contracts": [h.contract_rel(LANG, "demo")],
                "steps": [{"title": "实现", "status": "todo", "touches": ["src/demo.py"]}],
            })
            res = self.ok(h.run_cli("python", directory, ["start", "实现开场输出"]), "start")
            self.has(res,
                     "# 会话开场", "模式: 常规",
                     "## 需求记录", "- 文件: docs/flow/requirements.md", "- 模式: normal", "- 任务 ID: start-1",
                     "### 用户原始需求", "实现开场输出",
                     "## 任务卡", "- 任务 ID: start-1", "- 状态: todo",
                     "## SPEC 摘要", "# 示例主题", "当前行为摘要。",
                     "## history 最后一条", "## 2026-10-01 初始", "- 建立。",
                     "## 契约元信息",
                     f"- 契约测试: {h.contract_rel(LANG, 'demo')} [存在]",
                     f"- goldens: {h.goldens_rel(LANG, 'demo')} [存在，用例 3 条]",
                     "## 未完成步骤", "- [ ] 1. 实现",
                     "## 残缺清单", "- _todo.md 未勾选项：0 个",
                     "## git 快照", "- 分支: ", "- 工作区改动: 4 个文件")
            self.no(res, "- 缺少 SPEC：", "- 缺少契约测试：", "- 缺少 goldens：", "（SPEC 文件缺失")

            rec = self.ok(h.run_cli("python", directory, ["start", "--recover", "压缩后继续"]), "start recover")
            self.has(rec, "模式: 恢复（上下文压缩后）",
                     "## 需求记录", "- 模式: recover", "- 任务 ID: start-1", "压缩后继续",
                     "恢复模式：检测到上下文压缩或新会话。请立即停止正在进行的修改，以本输出与磁盘文件为准；",
                     "若你的记忆与任务卡/SPEC/history 冲突，先向用户报告差异，等待确认后再继续。")

            self.add_task(directory, {
                "id": "start-2", "title": "缺资料", "acceptance": "检查残缺",
                "spec": "docs/specs/nope.md", "contracts": ["tests/contracts/test_nope_contract.py"],
                "steps": [{"title": "待办", "status": "todo", "touches": []}],
            })
            miss = self.ok(h.run_cli("python", directory, ["start", "检查残缺任务"]), "start missing")
            self.has(miss,
                     "（SPEC 文件缺失：docs/specs/nope.md）",
                     "（history 文件缺失：docs/specs/nope.history.md）",
                     "- 契约测试: tests/contracts/test_nope_contract.py [缺失]",
                     "- goldens: tests/contracts/goldens/nope.json [缺失]",
                     "- 缺少 SPEC：docs/specs/nope.md",
                     "- 缺少契约测试：tests/contracts/test_nope_contract.py",
                     "- 缺少 goldens：tests/contracts/goldens/nope.json")

            h.write_text(os.path.join(directory, h.goldens_rel(LANG, "demo")), "{bad json")
            self.add_task(directory, {
                "id": "start-3", "title": "坏 goldens", "acceptance": "检查解析失败",
                "spec": "docs/specs/demo.md", "contracts": [h.contract_rel(LANG, "demo")],
                "steps": [{"title": "待办", "status": "todo", "touches": []}],
            })
            broken = self.ok(h.run_cli("python", directory, ["start", "检查坏 goldens"]), "start broken goldens")
            self.has(broken,
                     f"- goldens: {h.goldens_rel(LANG, 'demo')} [存在但解析失败]",
                     f"- goldens 无法解析：{h.goldens_rel(LANG, 'demo')}")

            plain = self.ok(h.run_cli("python", empty, ["start", "无配置也强制记录"]), "start no config")
            self.has(plain,
                     "警告：未找到 flow.config.json，使用默认配置继续（建议先运行 flow init）",
                     "## 需求记录", "- 文件: docs/flow/requirements.md", "无配置也强制记录",
                     "当前没有当前任务", "非 git 仓库（无 git 快照）")
            self.assertTrue(os.path.exists(os.path.join(empty, "docs/flow/requirements.md")),
                            "无配置时也应写入默认需求文档")
        finally:
            h.cleanup(directory)
            h.cleanup(empty)

    def requirement_metas(self, content):
        metas = []
        for match in re.finditer(r"<!-- dev-flow-kit:requirement (\{[^\n]*\}) -->", content):
            metas.append(json.loads(match.group(1)))
        return metas

    def test_start_requires_and_records_raw_requirement(self):
        directory = h.baseline_project("python", prefix="requirements")
        req_rel = "docs/flow/requirements.md"
        req_file = os.path.join(directory, req_rel)
        raw1 = '第一行：实现原始需求记录\n\n```js\nconsole.log("保留反引号");\n```\n## 伪标题\n结尾不带换行'
        raw2 = "恢复会话原文\n第二行"
        try:
            usage = "用法：flow start [--recover] <用户原始需求文本>"
            self.has(self.bad(h.run_cli("python", directory, ["start"]), 2, "start 缺原文"), usage)
            self.has(self.bad(h.run_cli("python", directory, ["start", "   "]), 2, "start 空白原文"), usage)
            self.has(self.bad(h.run_cli("python", directory, ["start", "--recover"]), 2, "recover 缺原文"), usage)
            self.has(self.bad(h.run_cli("python", directory, ["start", "一", "二"]), 2, "start 多段原文"), usage)
            self.assertFalse(os.path.exists(req_file), "参数错误时不应创建需求文档")

            first = self.ok(h.run_cli("python", directory, ["start", raw1]), "start raw1")
            self.has(first,
                     f"- 文件: {req_rel}",
                     "- 模式: normal",
                     "- 任务 ID: （无）",
                     "### 用户原始需求",
                     raw1)
            text = h.read_text(req_file)
            self.assertTrue(text.startswith("# 用户原始需求记录\n\n"), "首次写入应包含文件头")
            self.assertIn("````text\n", text, "应使用比原文最长反引号段更长的动态围栏")
            self.assertIn(f"````text\n{raw1}\n````\n", text, "原文应逐字节保留在围栏内")
            metas = self.requirement_metas(text)
            self.assertEqual(len(metas), 1)
            self.assertEqual(list(metas[0].keys()), ["schema", "id", "recordedAt", "mode", "taskId"])
            self.assertEqual(metas[0]["schema"], 1)
            self.assertRegex(metas[0]["id"], r"^req-[0-9]{8}T[0-9]{9}Z-[0-9a-f]{4}$")
            self.assertRegex(metas[0]["recordedAt"], r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z$")
            compact = metas[0]["recordedAt"].replace("-", "").replace(":", "").replace(".", "")
            self.assertTrue(metas[0]["id"].startswith(f"req-{compact}-"), "记录 ID 应包含记录时间")
            self.assertEqual(metas[0]["mode"], "normal")
            self.assertIsNone(metas[0]["taskId"])
            self.assertIn(f"- 记录 ID: {metas[0]['id']}", first["output"], "start 输出应包含记录 ID")

            second = self.ok(h.run_cli("python", directory, ["start", "--recover", raw2]), "start recover raw2")
            self.has(second, "模式: 恢复（上下文压缩后）", "- 模式: recover", raw2)
            text = h.read_text(req_file)
            self.assertIn(raw1, text, "追加第二条后第一条原文仍完整保留")
            self.assertIn(raw2, text, "应追加第二条原文")
            self.assertEqual(text.count("# 用户原始需求记录"), 1, "文件头不应重复写入")
            metas = self.requirement_metas(text)
            self.assertEqual(len(metas), 2)
            self.assertNotEqual(metas[0]["id"], metas[1]["id"])
            self.assertEqual(metas[1]["mode"], "recover")
            self.assertIsNone(metas[0]["taskId"])

            raw3 = "--以短横线开头的原文"
            third = self.ok(h.run_cli("python", directory, ["start", "--", raw3]), "start -- raw3")
            self.has(third, raw3)
            self.assertEqual(len(self.requirement_metas(h.read_text(req_file))), 3)

            custom_rel = "docs/flow/custom-requirements.md"
            h.update_config(directory, lambda c: c["paths"].__setitem__("requirementsFile", custom_rel))
            before_default = h.read_text(req_file)
            custom = self.ok(h.run_cli("python", directory, ["start", "自定义路径需求"]), "start custom path")
            self.has(custom, f"- 文件: {custom_rel}", "- 任务 ID: （无）", "自定义路径需求")
            self.assertIn("自定义路径需求", h.read_text(os.path.join(directory, custom_rel)))
            self.assertEqual(h.read_text(req_file), before_default, "自定义路径时不应写入默认文件")

            os.makedirs(os.path.join(directory, "docs/flow/blocked.md"), exist_ok=True)
            h.update_config(directory, lambda c: c["paths"].__setitem__("requirementsFile", "docs/flow/blocked.md"))
            failed = self.bad(h.run_cli("python", directory, ["start", "写入失败测试"]), 1, "start write failure")
            self.has(failed, "原始需求记录写入失败：")
            self.no(failed, "# 会话开场", "## 任务卡")
            h.update_config(directory, lambda c: c["paths"].__setitem__("requirementsFile", req_rel))
            self.ok(h.run_cli("python", directory, ["start", "失败后恢复"]), "start after failure")

            h.update_config(directory, lambda c: c["paths"].__setitem__("requirementsFile", 123))
            self.has(self.bad(h.run_cli("python", directory, ["verify"]), 2, "bad requirementsFile"),
                     "flow.config.json 无效：paths.requirementsFile 必须是非空字符串")
        finally:
            h.cleanup(directory)

    def test_verify_public_checks_and_finish_todo_hint(self):
        directory = h.baseline_project("python", prefix="verify")
        try:
            self.add_task(directory, valid_task())
            ver = self.ok(h.run_cli("python", directory, ["verify"]), "verify")
            self.has(ver,
                     "dev-flow-kit verify",
                     "[通过] 配置: 有效（language=python）",
                     "[通过] 账本结构: 有效（活跃任务 1 个）",
                     "[通过] 渲染一致性: CURRENT_TASK.md 与账本一致",
                     "[通过] 作用域与 touches: 通过（改动 3 个文件）",
                     "[通过] 文档同步映射: 通过",
                     "[通过] 新任务与意图资料: 通过",
                     "[通过] 意图硬门: 通过",
                     "[通过] 扩展检查: 未配置扩展检查",
                     "[通过] 测试命令: 通过：",
                     "[通过] UI 检查: 未配置 commands.uiCheck，请按 docs/flow/UI_CHECKLIST.md 人工核对",
                     "[通过] 残留进程: 无残留进程",
                     "校验结果：通过 11，警告 0，失败 0，跳过 0")

            fin = self.ok(h.run_cli("python", directory, ["finish"]), "finish todo")
            self.has(fin,
                     "dev-flow-kit finish",
                     "[通过] 收工任务: task-1 门禁任务",
                     "提示：目标任务 task-1 当前状态为 todo，通常应先 flow task done",
                     "[通过] 任务状态: 无 in_progress 任务",
                     "[通过] 账本同步: 账本改动将与代码同 commit",
                     "校验结果：通过 14，警告 0，失败 0，跳过 0",
                     "自动归档：无")
            self.has(self.bad(h.run_cli("python", directory, ["verify", "x"]), 2, "verify 参数"),
                     "verify 不接受参数")
            self.has(self.bad(h.run_cli("python", directory, ["finish", "x"]), 2, "finish 参数"),
                     "finish 不接受参数")
        finally:
            h.cleanup(directory)

    def test_finish_extra_checks_and_auto_archive(self):
        empty_dir = h.baseline_project("python", prefix="fin-empty")
        prog_dir = h.baseline_project("python", prefix="fin-prog")
        arch_dir = h.baseline_project("python", prefix="fin-arch")
        try:
            no_target = self.bad(h.run_cli("python", empty_dir, ["finish"]), 1, "finish no target")
            self.has(no_target,
                     "[失败] 收工任务: 未找到可收工任务（current 为空且无已完成活跃任务）",
                     "[通过] 任务状态: 无 in_progress 任务",
                     "[失败] 账本同步: 相对 HEAD 没有账本文件改动",
                     "校验结果：通过 12，警告 0，失败 2，跳过 0")
            self.ok(h.run_cli("python", empty_dir, ["verify"]), "verify empty")

            self.add_task(prog_dir, valid_task(id="prog-1", title="进行中任务"))
            self.ok(h.run_cli("python", prog_dir, ["step", "prog-1", "1", "done"]), "step done")
            blocked = self.bad(h.run_cli("python", prog_dir, ["finish"]), 1, "finish in_progress")
            self.has(blocked,
                     "[通过] 收工任务: prog-1 进行中任务",
                     "提示：目标任务 prog-1 当前状态为 in_progress，通常应先 flow task done",
                     "[失败] 任务状态: 仍存在 in_progress 任务：prog-1",
                     "校验结果：通过 13，警告 0，失败 1，跳过 0")
            self.no(blocked, "自动归档")
            self.ok(h.run_cli("python", prog_dir, ["verify"]), "verify in_progress")

            self.ok(h.run_cli("python", prog_dir, ["task", "done", "prog-1"]), "done prog-1")
            h.commit_all(prog_dir, "完成并提交")
            no_change = self.bad(h.run_cli("python", prog_dir, ["finish"]), 1, "finish no ledger change")
            self.has(no_change,
                     "[通过] 收工任务: prog-1 进行中任务",
                     "[通过] 任务状态: 无 in_progress 任务",
                     "[失败] 账本同步: 相对 HEAD 没有账本文件改动（tasks/** 或 CURRENT_TASK.md）；任务状态必须与代码同 commit",
                     "校验结果：通过 13，警告 0，失败 1，跳过 0")
            self.ok(h.run_cli("python", prog_dir, ["verify"]), "verify after commit")

            self.add_task(arch_dir, valid_task(id="arch-1", title="待归档任务"))
            self.ok(h.run_cli("python", arch_dir, ["task", "done", "arch-1"]), "done arch-1")
            active_file = os.path.join(arch_dir, "tasks/active/arch-1.json")
            saved = h.read_json(active_file)
            saved["doneAt"] = "2020-01-01"
            h.write_json(active_file, saved)
            archived = self.ok(h.run_cli("python", arch_dir, ["finish"]), "finish archive")
            self.has(archived,
                     "[通过] 收工任务: arch-1 待归档任务",
                     "校验结果：通过 14，警告 0，失败 0，跳过 0",
                     "自动归档：1 个任务（arch-1）")
            self.assertFalse(os.path.exists(active_file))
            arch_list = h.read_json(os.path.join(arch_dir, "tasks/archive/2020-01.json"))
            self.assertEqual(len(arch_list), 1)
            self.assertEqual(arch_list[0]["id"], "arch-1")
            self.assertEqual(h.read_json(os.path.join(arch_dir, "tasks/index.json"))["tasks"], [])
            self.assertIsNone(h.read_json(os.path.join(arch_dir, "tasks/index.json"))["current"])
            self.ok(h.run_cli("python", arch_dir, ["verify"]), "verify after archive")
        finally:
            h.cleanup(empty_dir)
            h.cleanup(prog_dir)
            h.cleanup(arch_dir)

    def test_scope_docsmap_extensions_test_and_ui(self):
        directory = h.baseline_project("python", prefix="checks")
        extra_file = os.path.join(directory, "src/extra.py")
        try:
            self.add_task(directory, valid_task(id="scope-1", title="范围校验"))
            h.write_text(os.path.join(directory, "src/demo.py"), h.default_source(LANG) + "\n# change\n")
            self.ok(h.run_cli("python", directory, ["verify"]), "verify touched source")

            h.write_text(extra_file, "x = 1\n")
            out_scope = self.bad(h.run_cli("python", directory, ["verify"]), 1, "scope violation")
            self.has(out_scope,
                     "[失败] 作用域与 touches:",
                     "越界改动文件：src/extra.py",
                     "请把这些路径写入任务步骤 touches，或加入 scope.allowPaths")
            h.update_config(directory, lambda c: c["scope"]["allowPaths"].append("src/extra.py"))
            self.ok(h.run_cli("python", directory, ["verify"]), "verify allowPaths")
            h.update_config(directory, lambda c: c["scope"]["allowPaths"].pop())
            self.bad(h.run_cli("python", directory, ["verify"]), 1, "scope violation again")
            os.unlink(extra_file)
            self.ok(h.run_cli("python", directory, ["verify"]), "verify after remove extra")

            h.git(directory, ["checkout", "--", "src/demo.py"])
            self.add_task(directory, valid_task(
                id="scope-2", title="步骤范围", spec=None, contracts=None, infra=True,
                steps=[{"title": "空步骤", "status": "todo", "touches": ["src/missing.py"]}],
            ))
            self.ok(h.run_cli("python", directory, ["step", "scope-2", "1", "done"]), "step scope-2")
            out_step = self.bad(h.run_cli("python", directory, ["verify"]), 1, "step touches not in diff")
            self.has(out_step,
                     "[失败] 作用域与 touches",
                     "步骤「空步骤」已标记 done，但 touches [src/missing.py] 既不在改动中也不在 HEAD 已提交文件中")
            self.ok(h.run_cli("python", directory, ["step", "scope-2", "1", "todo"]), "step scope-2 todo")
            self.ok(h.run_cli("python", directory, ["verify"]), "verify step back to todo")

            h.reset_project(directory)
            self.add_task(directory, valid_task(id="scope-3", title="文档映射"))

            def docs_rule(cfg):
                cfg["docsMap"] = [{
                    "match": "src/**",
                    "requireChanged": ["docs/specs/demo.md"],
                    "requiredDocs": ["docs/specs/demo.md"],
                }]
            h.update_config(directory, docs_rule)
            h.write_text(os.path.join(directory, "src/demo.py"), h.default_source(LANG) + "\n# docs trigger\n")
            out_docs = self.bad(h.run_cli("python", directory, ["verify"]), 1, "docsMap missing change")
            self.has(out_docs,
                     "[失败] 文档同步映射: 发现 1 项问题",
                     "改动命中 src/**（src/demo.py），但未同步更新文档：docs/specs/demo.md")
            h.write_text(os.path.join(directory, "docs/specs/demo.md"),
                         "# 示例主题\n\n当前行为摘要。\n\n- 同步文档。\n")
            self.ok(h.run_cli("python", directory, ["verify"]), "verify docsMap synced")
            h.update_config(directory, lambda c: c["docsMap"][0].__setitem__("requiredDocs", ["docs/specs/missing.md"]))
            out_req = self.bad(h.run_cli("python", directory, ["verify"]), 1, "docsMap requiredDocs missing")
            self.has(out_req, "docsMap[0].requiredDocs 缺失：docs/specs/missing.md")
            h.update_config(directory, lambda c: c.__setitem__("docsMap", []))

            h.update_config(directory, lambda c: c.__setitem__("checks", [
                {"name": "node-ok", "command": ["{node}", "-e", "process.exit(0)"], "fast": True},
                {"name": "py-fail", "command": ["{python}", "-c", "import sys; sys.exit(3)"]},
            ]))
            out_ext = self.bad(h.run_cli("python", directory, ["verify"]), 1, "extensions fail")
            self.has(out_ext,
                     "[失败] 扩展检查: 失败 1 项，通过 1 项",
                     "扩展检查「py-fail」失败（退出码 3）")
            h.update_config(directory, lambda c: c.__setitem__("checks", [
                {"name": "node-ok", "command": ["{node}", "-e", "process.exit(0)"], "fast": True},
                {"name": "py-ok", "command": ["{python}", "-c", "import sys; sys.exit(0)"]},
            ]))
            self.ok(h.run_cli("python", directory, ["verify"]), "extensions pass")

            h.update_config(directory, lambda c: c["commands"].__setitem__("test", h.failing_command(LANG)))
            out_test = self.bad(h.run_cli("python", directory, ["verify"]), 1, "test fail")
            self.has(out_test, "[失败] 测试命令: 失败（退出码 1）：",
                     "校验结果：通过 10，警告 0，失败 1，跳过 0")
            h.update_config(directory, lambda c: c["commands"].__setitem__("test", h.passing_command(LANG)))

            h.update_config(directory, lambda c: c["commands"].__setitem__("uiCheck", h.failing_command(LANG)))
            out_ui = self.bad(h.run_cli("python", directory, ["verify"]), 1, "ui fail")
            self.has(out_ui, "[失败] UI 检查: 失败（退出码 1）：")
            h.update_config(directory, lambda c: c["commands"].__setitem__("uiCheck", h.passing_command(LANG)))
            self.ok(h.run_cli("python", directory, ["verify"]), "ui pass")
        finally:
            h.cleanup(directory)

    def test_intent_gate_behavior_adr_goldens_waiver_requires_adr_threshold(self):
        directory = h.baseline_project(
            "python", prefix="intent",
            before_commit=write_old_adr,
        )
        try:
            self.add_task(directory, valid_task(id="intent-1", title="行为变更"))
            remove_removable(directory)
            h.write_text(os.path.join(directory, "docs/specs/demo.md"),
                         "# 示例主题\n\n当前行为摘要。\n\n- 行为已更新。\n")
            old_adr = os.path.join(directory, "docs/adr/0001-old.md")
            h.write_text(old_adr, h.read_text(old_adr) + "\n补充记录。\n")
            no_adr = self.bad(h.run_cli("python", directory, ["verify"]), 1, "behavior without ADR")
            self.has(no_adr,
                     "[失败] 意图硬门",
                     "删除定义=src/demo.py:removable",
                     "检测到行为变化（删除行=",
                     "但本轮没有新增四节 ADR")
            new_adr = self.ok(h.run_cli("python", directory, ["new-adr", "行为变更"]), "new-adr")
            self.has(new_adr, "已创建 ADR：docs/adr/0002-行为变更.md")
            with_adr = self.ok(h.run_cli("python", directory, ["verify"]), "behavior with ADR")
            self.has(with_adr,
                     "[通过] 意图硬门: 通过",
                     "新增 ADR：docs/adr/0002-行为变更.md",
                     "行为检测：删除行=",
                     "goldens 变化=false")

            h.reset_project(directory)
            self.add_task(directory, valid_task(
                id="intent-2", title="goldens 变更", adrWaived="评估无风险",
                steps=[{"title": "更新契约", "status": "todo",
                        "touches": ["src/demo.py", h.goldens_rel(LANG, "demo")]}],
            ))
            h.write_text(os.path.join(directory, h.goldens_rel(LANG, "demo")), '{"eps":0.01,"cases":[1]}\n')
            g_no_adr = self.bad(h.run_cli("python", directory, ["verify"]), 1, "goldens without ADR")
            self.has(g_no_adr,
                     "[失败] 意图硬门",
                     "goldens 发生变化，必须新增 ADR（adrWaived 不可豁免）")
            h.write_text(os.path.join(directory, "docs/specs/_todo.md"), "# 待办主题\n\n- [ ] demo\n")
            self.bad(h.run_cli("python", directory, ["verify"]), 1, "goldens still without ADR")
            self.ok(h.run_cli("python", directory, ["new-adr", "goldens 首次更新"]), "new-adr goldens")
            g_with_adr = self.ok(h.run_cli("python", directory, ["verify"]), "goldens with ADR and todo")
            self.has(g_with_adr,
                     "[通过] 意图硬门: 通过",
                     "主题 demo 在 _todo.md 未勾选，豁免 SPEC 摘要更新（ADR 仍必须）",
                     "_todo.md 未勾选项：1 个",
                     "已有 SPEC 但 _todo.md 未划掉：demo")

            h.commit_all(directory, "goldens baseline")
            h.write_text(os.path.join(directory, h.goldens_rel(LANG, "demo")), '{"eps":0.01,"cases":[1,2]}\n')
            g_again = self.bad(h.run_cli("python", directory, ["verify"]), 1, "goldens modified no new ADR")
            self.has(g_again, "goldens 发生变化，必须新增 ADR（adrWaived 不可豁免）")
            self.ok(h.run_cli("python", directory, ["new-adr", "goldens 二次更新"]), "new-adr goldens 2")
            self.ok(h.run_cli("python", directory, ["verify"]), "goldens modified with new ADR")

            h.reset_project(directory)
            self.add_task(directory, valid_task(id="req-1", title="必须 ADR", requiresAdr=True))
            req_fail = self.bad(h.run_cli("python", directory, ["verify"]), 1, "requiresAdr fail")
            self.has(req_fail, "任务卡声明 requiresAdr，但本轮没有新增 ADR")
            self.ok(h.run_cli("python", directory, ["new-adr", "按要求记录"]), "new-adr requiresAdr")
            self.ok(h.run_cli("python", directory, ["verify"]), "requiresAdr pass")

            h.reset_project(directory)
            h.update_config(directory, lambda c: c["behavior"].__setitem__("deletionThreshold", 0))
            self.add_task(directory, valid_task(id="threshold-1", title="阈值检测"))
            h.write_text(os.path.join(directory, "src/demo.py"),
                         "def keep():\n    return 1\n\n\ndef removable():\n    return 2\n")
            del_line = self.bad(h.run_cli("python", directory, ["verify"]), 1, "deleted line threshold")
            self.has(del_line, "检测到行为变化（删除行=", "删除定义=无，goldens=false", "（阈值 0）")
            h.write_text(os.path.join(directory, "docs/specs/demo.md"),
                         "# 示例主题\n\n当前行为摘要。\n\n- 阈值测试。\n")
            h.write_text(os.path.join(directory, "docs/adr/0002-bad.md"), "# 不完整 ADR\n\n## 状态\n\n提议\n")
            bad_adr = self.bad(h.run_cli("python", directory, ["verify"]), 1, "invalid ADR")
            self.has(bad_adr, "缺少四节的新 ADR：docs/adr/0002-bad.md")
            write_valid_adr(directory, "docs/adr/0002-bad.md", "补全后的 ADR")
            self.ok(h.run_cli("python", directory, ["verify"]), "complete ADR pass")

            h.reset_project(directory)
            h.update_config(directory, lambda c: c["behavior"].__setitem__("deletionThreshold", 10))
            self.add_task(directory, valid_task(id="waive-1", title="豁免任务", adrWaived="临时豁免"))
            remove_removable(directory)
            h.write_text(os.path.join(directory, "docs/specs/demo.md"),
                         "# 示例主题\n\n当前行为摘要。\n\n- 豁免测试。\n")
            waived = self.ok(h.run_cli("python", directory, ["verify"]), "adrWaived")
            self.has(waived,
                     "[警告] 意图硬门: 已按 adrWaived 放行",
                     "注意：检测到行为变化但任务卡声明 adrWaived=临时豁免，已放行",
                     "校验结果：通过 10，警告 1，失败 0，跳过 0")
        finally:
            h.cleanup(directory)

    def test_hooks_pre_commit_pre_push_and_real_git_hook(self):
        directory = h.baseline_project("python", prefix="hooks")
        try:
            self.ok(h.run_cli("python", directory, ["init", "--lang", "python", "--install-hooks"]), "安装 hooks")
            self.has(self.ok(h.run_cli("python", directory, ["doctor"]), "doctor hooks"),
                     "[通过] git hooks: pre-commit 与 pre-push 已安装")
            self.add_task(directory, valid_task(id="hooks-1", title="钩子任务"))

            h.git(directory, ["add", "tasks", "CURRENT_TASK.md"])
            ledger_only = self.bad(h.run_cli("python", directory, ["hook", "pre-commit"]), 1, "ledger only")
            self.has(ledger_only,
                     "dev-flow-kit hook pre-commit",
                     "[失败] 账本提交: 禁止只提交账本文件；请把账本与代码/文档改动放在同一 commit")
            h.update_config(directory, lambda c: c["hooks"].__setitem__("allowLedgerOnly", True))
            allow = self.ok(h.run_cli("python", directory, ["hook", "pre-commit"]), "ledger only allowed")
            self.has(allow, "[通过] 账本提交: 允许单独提交账本（hooks.allowLedgerOnly=true）")
            h.update_config(directory, lambda c: c["hooks"].__setitem__("allowLedgerOnly", False))

            commit_res = h.git(directory, ["commit", "-m", "ledger only"], allow_fail=True)
            self.assertNotEqual(commit_res["status"], 0, "真实 git commit 应被 pre-commit 拦截")
            combined = commit_res["stdout"] + commit_res["stderr"]
            self.assertIn("禁止只提交账本文件", combined,
                          f"git commit 输出应包含 hook 失败原因：\n{combined}")

            h.git(directory, ["reset"])
            h.write_text(os.path.join(directory, "docs/specs/demo.md"),
                         "# 示例主题\n\n当前行为摘要。\n\n- 文档改动。\n")
            h.git(directory, ["add", "docs/specs/demo.md"])
            docs_only = self.ok(h.run_cli("python", directory, ["hook", "pre-commit"]), "docs only")
            self.has(docs_only, "[跳过] 测试命令: 暂存区均为文档（.md/.txt/.rst），跳过测试")
            h.git(directory, ["reset"])

            h.write_text(os.path.join(directory, "src/demo.py"), h.default_source(LANG) + "\n# hook test\n")
            h.git(directory, ["add", "src/demo.py"])
            src_pass = self.ok(h.run_cli("python", directory, ["hook", "pre-commit"]), "source staged pass")
            self.has(src_pass,
                     "[通过] 作用域与 touches: 通过（改动 1 个文件）",
                     "[通过] 测试命令: 通过：")
            h.update_config(directory, lambda c: c["commands"].__setitem__("fastTest", h.failing_command(LANG)))
            fast_fail = self.bad(h.run_cli("python", directory, ["hook", "pre-commit"]), 1, "fastTest fail")
            self.has(fast_fail, "[失败] 测试命令: 失败（退出码 1）：")
            h.update_config(directory, lambda c: c["commands"].__setitem__("fastTest", h.passing_command(LANG)))
            self.ok(h.run_cli("python", directory, ["hook", "pre-commit"]), "fastTest pass")

            h.update_config(directory, lambda c: c.__setitem__("checks", [
                {"name": "fast-bad", "command": h.failing_command(LANG), "fast": True},
                {"name": "slow-bad", "command": h.failing_command(LANG)},
            ]))
            fast_ext = self.bad(h.run_cli("python", directory, ["hook", "pre-commit"]), 1, "fast extension fail")
            self.has(fast_ext, "[失败] 扩展检查: 失败 1 项，通过 0 项", "扩展检查「fast-bad」失败")
            self.no(fast_ext, "扩展检查「slow-bad」失败")
            push_ext = self.bad(h.run_cli("python", directory, ["hook", "pre-push"]), 1, "pre-push extensions")
            self.has(push_ext,
                     "dev-flow-kit hook pre-push（等价 verify）",
                     "[失败] 扩展检查: 失败 2 项，通过 0 项",
                     "扩展检查「fast-bad」失败",
                     "扩展检查「slow-bad」失败")

            h.update_config(directory, lambda c: (c.__setitem__("checks", []),
                                                  c["commands"].__setitem__("test", h.failing_command(LANG))))
            push_fail = self.bad(h.run_cli("python", directory, ["hook", "pre-push"]), 1, "pre-push test fail")
            self.has(push_fail, "dev-flow-kit hook pre-push（等价 verify）", "[失败] 测试命令")
            h.update_config(directory, lambda c: c["commands"].__setitem__("test", h.passing_command(LANG)))
            push_pass = self.ok(h.run_cli("python", directory, ["hook", "pre-push"]), "pre-push pass")
            self.has(push_pass, "校验结果：通过 11，警告 0，失败 0，跳过 0")

            self.has(self.bad(h.run_cli("python", directory, ["hook"]), 2, "hook 缺参数"),
                     "用法：flow hook pre-commit|pre-push")
            self.has(self.bad(h.run_cli("python", directory, ["hook", "bad"]), 2, "hook 非法类型"),
                     "用法：flow hook pre-commit|pre-push")
            self.has(self.bad(h.run_cli("python", directory, ["hook", "pre-commit", "x"]), 2, "hook 多余参数"),
                     "用法：flow hook pre-commit|pre-push")
        finally:
            h.cleanup(directory)

    def test_config_errors_exit_2_and_non_git_degradation(self):
        directory = h.temp_dir("nongit")
        try:
            self.ok(h.run_cli("python", directory, ["init", "--lang", "python", "--merge-agents"]), "init non-git")
            h.update_config(directory, lambda c: c["commands"].__setitem__("test", h.passing_command(LANG)))
            self.add_task(directory, valid_task(
                id="ng-1", title="非 git 任务", spec=None, contracts=None, infra=True))
            ver = self.ok(h.run_cli("python", directory, ["verify"]), "verify non-git")
            self.has(ver,
                     "[警告] 作用域与 touches: 非 git 仓库，跳过作用域与 touches 检查",
                     "[警告] 文档同步映射: 非 git 仓库，跳过 docsMap 改动触发检查（仅校验 requiredDocs 存在性）",
                     "[警告] 意图硬门: 非 git 仓库，跳过意图硬门（行为变化/ADR/SPEC）",
                     "校验结果：通过 8，警告 3，失败 0，跳过 0")
            fin = self.ok(h.run_cli("python", directory, ["finish"]), "finish non-git")
            self.has(fin,
                     "[警告] 账本同步: 非 git 仓库，跳过相对 HEAD 的账本同步检查",
                     "校验结果：通过 10，警告 4，失败 0，跳过 0",
                     "自动归档：无")
            hook = self.bad(h.run_cli("python", directory, ["hook", "pre-commit"]), 1, "pre-commit non-git")
            self.has(hook, "[失败] 暂存区: 非 git 仓库，无法运行 pre-commit 检查")

            cfg_file = os.path.join(directory, "flow.config.json")
            cases = [
                ("{bad", "flow.config.json 解析失败："),
                (json.dumps({"version": 2}), "flow.config.json 无效：version 必须为 1"),
                (json.dumps({"language": "go"}), "flow.config.json 无效：language 只能是 node 或 python"),
                (json.dumps({"paths": {"sourceRoots": "src"}}), "paths.sourceRoots 必须是字符串数组"),
                (json.dumps({"behavior": {"deletionThreshold": -1}}), "behavior.deletionThreshold 必须是非负数字"),
                (json.dumps({"checks": [{"name": "x", "command": []}]}), "checks[0].command 必须是非空字符串数组"),
                (json.dumps({"docsMap": [{"match": ""}]}), "docsMap[0].match 必须是非空字符串"),
            ]
            for content, expected in cases:
                h.write_text(cfg_file, content + "\n")
                res = self.bad(h.run_cli("python", directory, ["verify"]), 2, f"config error {expected}")
                self.has(res, expected)
            os.unlink(cfg_file)
            self.has(self.bad(h.run_cli("python", directory, ["verify"]), 2, "missing config"),
                     "未找到 flow.config.json，请先运行 flow init")
        finally:
            h.cleanup(directory)


if __name__ == "__main__":
    unittest.main()
