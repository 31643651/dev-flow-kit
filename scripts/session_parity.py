# -*- coding: utf-8 -*-
"""V1.1 并行会话跨语言一致性验证脚本（零第三方依赖，Python 3.9+）。"""
import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z")
REQ_ID_RE = re.compile(r"\breq-[0-9A-Za-z_-]+\b")
SESSION_ID_RE = re.compile(r"\bs-[0-9A-Za-z_-]{4,}\b")


def normalize_text(text, root):
    value = text.replace("\r\n", "\n").replace("\r", "\n")
    if root:
        variants = [root, root.replace("\\", "/").replace("/", "\\"), root.replace("\\", "/")]
        for v in variants:
            if v:
                value = value.replace(v, "<ROOT>")
    value = ISO_RE.sub("<TIME>", value)
    value = REQ_ID_RE.sub("<REQ_ID>", value)
    value = SESSION_ID_RE.sub("<SESSION_ID>", value)
    value = re.sub(r"language=(?:node|python)", "language=<LANG>", value)
    value = re.sub(r"(最近提交[:：]\s*)[0-9a-fA-F]{7,40}", r"\1<COMMIT>", value)
    return value


def normalize_json_value(value):
    if isinstance(value, dict):
        return {str(k): normalize_json_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize_json_value(v) for v in value]
    if isinstance(value, str):
        return normalize_text(value, "")
    return value


def git_env():
    env = os.environ.copy()
    env.update({
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    })
    return env


def run_git(directory, args, env_extra=None):
    env = git_env()
    if env_extra:
        env.update(env_extra)
    res = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
        cwd=directory, capture_output=True, text=True, encoding="utf-8",
        errors="replace", env=env,
    )
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败：\n{res.stdout}{res.stderr}")
    return res


def write_text(path, content):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def write_json(path, value):
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def read_json(path):
    return json.loads(read_text(path))


class ParityRunner:
    def __init__(self, kit_root, node_exe, python_exe, base_dir):
        self.kit_root = os.path.abspath(kit_root)
        self.node_exe = node_exe
        self.python_exe = python_exe
        self.base_dir = base_dir
        self.node_cli = os.path.join(self.kit_root, "node", "bin", "flow.js")
        self.python_cli = os.path.join(self.kit_root, "python", "flow.py")
        self.projects = {}

    def cli_cmd(self, kind):
        if kind == "node":
            return [self.node_exe, self.node_cli]
        return [self.python_exe, self.python_cli]

    def run_cli(self, kind, directory, args):
        env = os.environ.copy()
        env.update({
            "FLOW_PYTHON": self.python_exe,
            "FLOW_NODE": self.node_exe,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
            "GIT_CEILING_DIRECTORIES": self.kit_root,
        })
        res = subprocess.run(
            [*self.cli_cmd(kind), *args],
            cwd=directory,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            env=env,
        )
        return {
            "status": res.returncode,
            "stdout": res.stdout or "",
            "stderr": res.stderr or "",
        }

    def setup_project(self, kind, lang):
        directory = tempfile.mkdtemp(prefix=f"{kind}-", dir=self.base_dir)
        run_git(directory, ["init", "-q"])
        self.projects[kind] = directory
        result = self.run_cli(kind, directory, ["init", "--lang", lang, "--merge-agents"])
        return directory, result

    def prepare_baseline(self, directory):
        cfg_path = os.path.join(directory, "flow.config.json")
        cfg = read_json(cfg_path)
        cfg["commands"]["test"] = ["git", "version"]
        cfg["commands"]["fastTest"] = []
        cfg["commands"]["uiCheck"] = []
        cfg["checks"] = []
        cfg["docsMap"] = []
        write_json(cfg_path, cfg)
        write_text(os.path.join(directory, "docs", "specs", "demo.md"),
                   "# 示例主题\n\n当前行为摘要。\n")
        write_text(os.path.join(directory, "docs", "specs", "demo.history.md"),
                   "# 历史\n\n## 2026-10-01 初始\n\n- 建立。\n")
        write_text(os.path.join(directory, "contracts", "demo.txt"), "契约占位\n")
        write_text(os.path.join(directory, "src", "a.txt"), "line1\nline2\n")
        write_text(os.path.join(directory, "src", "b.txt"), "line1\nline2\n")
        run_git(directory, ["add", "-A"])
        run_git(directory, ["commit", "-q", "-m", "baseline"])

    def snapshot(self, directory):
        root_files = [
            ".flow/sessions.json",
            "docs/flow/requirements.md",
            "CURRENT_TASK.md",
            "tasks/index.json",
        ]
        rels = []
        for rel in root_files:
            if os.path.isfile(os.path.join(directory, rel)):
                rels.append(rel)
        for name in sorted(os.listdir(directory)):
            if name.startswith("CURRENT_TASK") and name.endswith(".md"):
                rels.append(name)
        active_dir = os.path.join(directory, "tasks", "active")
        if os.path.isdir(active_dir):
            for name in sorted(os.listdir(active_dir)):
                if name.endswith(".json"):
                    rels.append(f"tasks/active/{name}")
        out = {}
        for rel in sorted(set(rels)):
            full = os.path.join(directory, rel)
            text = read_text(full)
            if rel.endswith(".json"):
                try:
                    normalized = json.dumps(
                        normalize_json_value(json.loads(text)),
                        ensure_ascii=False, sort_keys=True, indent=2,
                    )
                except Exception:
                    normalized = normalize_text(text, directory)
            else:
                normalized = normalize_text(text, directory)
            out[rel] = normalized
        return out

    def normalized_result(self, directory, result):
        return {
            "status": result["status"],
            "stdout": normalize_text(result["stdout"], directory),
            "stderr": normalize_text(result["stderr"], directory),
        }

    def execute_step(self, name, args, pre_action=None):
        outputs = {}
        snapshots = {}
        for kind in ("node", "python"):
            directory = self.projects[kind]
            if pre_action:
                pre_action(kind, directory)
            result = self.run_cli(kind, directory, args)
            outputs[kind] = self.normalized_result(directory, result)
            snapshots[kind] = self.snapshot(directory)
        if outputs["node"] != outputs["python"]:
            detail = [f"步骤 {name} 输出不一致：{args}"]
            detail.append(f"Node 状态：{outputs['node']['status']}")
            detail.append(f"Python 状态：{outputs['python']['status']}")
            for stream in ("stdout", "stderr"):
                if outputs["node"][stream] != outputs["python"][stream]:
                    diff = difflib.unified_diff(
                        outputs["node"][stream].splitlines(),
                        outputs["python"][stream].splitlines(),
                        fromfile=f"node-{stream}", tofile=f"python-{stream}", lineterm="",
                    )
                    detail.extend(diff)
            raise AssertionError("\n".join(detail))
        if snapshots["node"] != snapshots["python"]:
            detail = [f"步骤 {name} 生成文件不一致：{args}"]
            keys = sorted(set(snapshots["node"]) | set(snapshots["python"]))
            for key in keys:
                nv = snapshots["node"].get(key)
                pv = snapshots["python"].get(key)
                if nv == pv:
                    continue
                detail.append(f"文件差异：{key}")
                if nv is None:
                    detail.append("  Node 缺少该文件")
                if pv is None:
                    detail.append("  Python 缺少该文件")
                if nv is not None and pv is not None:
                    detail.extend(difflib.unified_diff(
                        nv.splitlines(), pv.splitlines(),
                        fromfile="node", tofile="python", lineterm="",
                    ))
            raise AssertionError("\n".join(detail))
        return outputs["node"]

    def modify_sources(self, kind, directory):
        write_text(os.path.join(directory, "src", "a.txt"), "line1\nline2\nline3\n")
        write_text(os.path.join(directory, "src", "b.txt"), "line1\nline2\nline3\n")


def task_json(tid, title, acceptance, touches):
    return json.dumps({
        "id": tid,
        "title": title,
        "acceptance": acceptance,
        "spec": "docs/specs/demo.md",
        "contracts": ["contracts/demo.txt"],
        "steps": [{"title": "实现", "status": "todo", "touches": [touches]}],
    }, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(description="dev-flow-kit V1.1 并行会话跨语言一致性验证")
    parser.add_argument("--root", default=os.getcwd(), help="套件根目录（默认当前目录）")
    parser.add_argument("--node", default="node", help="Node 可执行文件（默认 node）")
    parser.add_argument("--python", default=sys.executable, help="Python 可执行文件（默认当前解释器）")
    args = parser.parse_args()

    root = os.path.abspath(args.root)
    base_dir = os.path.join(root, ".flow-selftest", "parity")
    if os.path.isdir(base_dir):
        shutil.rmtree(base_dir, ignore_errors=True)
    os.makedirs(base_dir, exist_ok=True)
    runner = ParityRunner(root, args.node, args.python, base_dir)
    created = []
    try:
        setups = {}
        for kind, lang in (("node", "node"), ("python", "python")):
            directory, result = runner.setup_project(kind, lang)
            created.append(directory)
            setups[kind] = runner.normalized_result(directory, result)
        if setups["node"] != setups["python"]:
            diff = difflib.unified_diff(
                json.dumps(setups["node"], ensure_ascii=False, indent=2).splitlines(),
                json.dumps(setups["python"], ensure_ascii=False, indent=2).splitlines(),
                fromfile="node-init", tofile="python-init", lineterm="",
            )
            raise AssertionError("步骤 init 输出不一致：\n" + "\n".join(diff))
        for directory in created:
            runner.prepare_baseline(directory)

        runner.execute_step("session-new-alpha", ["session", "new", "--id", "alpha"])
        runner.execute_step("session-new-beta", ["session", "new", "--id", "beta"])
        runner.execute_step("session-list", ["session", "list"])
        runner.execute_step("session-show-alpha", ["session", "show", "alpha"])
        runner.execute_step("start-alpha", ["start", "--session", "alpha", "并行需求一"])
        runner.execute_step("start-beta", ["start", "--session", "beta", "--recover", "并行需求二"])
        runner.execute_step("task-add-TA", [
            "task", "add", "--session", "alpha",
            "--json", task_json("TA", "任务甲", "甲完成", "src/a.txt"),
        ])
        runner.execute_step("task-add-TB", [
            "task", "add", "--session", "beta",
            "--json", task_json("TB", "任务乙", "乙完成", "src/b.txt"),
        ])
        runner.execute_step("step-TB-done", ["step", "TB", "1", "done", "--session", "beta"])
        runner.execute_step("claim-conflict", ["session", "claim", "TA", "--session", "beta"])
        runner.execute_step("modify-sources", ["session", "list"], pre_action=runner.modify_sources)
        runner.execute_step("verify-alpha", ["verify", "--session", "alpha"])
        runner.execute_step("finish-alpha", ["finish", "--session", "alpha"])
        runner.execute_step("verify-beta", ["verify", "--session", "beta"])
        runner.execute_step("task-done-TA", ["task", "done", "TA", "--session", "alpha"])
        runner.execute_step("task-done-TB", ["task", "done", "TB", "--session", "beta"])
        runner.execute_step("close-alpha", ["session", "close", "alpha", "--force"])
        runner.execute_step("close-beta", ["session", "close", "beta", "--force"])
        runner.execute_step("session-list-all", ["session", "list", "--all"])
        runner.execute_step("session-show-beta", ["session", "show", "beta"])
        runner.execute_step("reuse-closed", ["session", "new", "--id", "alpha"])
        print("跨语言一致性验证通过")
        return 0
    except AssertionError as e:
        print("跨语言一致性验证失败：", file=sys.stderr)
        print(str(e), file=sys.stderr)
        return 1
    finally:
        for path in created:
            shutil.rmtree(path, ignore_errors=True)
        try:
            if os.path.isdir(base_dir) and not os.listdir(base_dir):
                os.rmdir(base_dir)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
