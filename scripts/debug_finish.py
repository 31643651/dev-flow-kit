# -*- coding: utf-8 -*-
"""调试：复现 finish 流程并抓取 UTF-8 输出。"""
import json
import os
import shutil
import subprocess
import sys

KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BASE = os.path.join(KIT, ".flow-selftest", "debug")
PY_CLI = os.path.join(KIT, "python", "flow.py")
NODE_CLI = os.path.join(KIT, "node", "bin", "flow.js")


def sh(cmd, cwd):
    e = os.environ.copy()
    e.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
              "FLOW_PYTHON": sys.executable, "FLOW_NODE": shutil.which("node") or "node"})
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=e, timeout=60)
    return r


def git(cwd, *args):
    r = sh(["git", "-c", "user.name=T", "-c", "user.email=t@e.com",
            "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args], cwd)
    if r.returncode != 0:
        raise RuntimeError(r.stdout + r.stderr)


def flow(kind, cwd, *args):
    cmd = ["node", NODE_CLI, *args] if kind == "node" else [sys.executable, PY_CLI, *args]
    return sh(cmd, cwd)


def run_one(kind, log):
    lang = kind
    d = os.path.join(BASE, kind)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    git(d, "init", "-q")
    flow(kind, d, "init", "--lang", lang, "--merge-agents")
    task = {
        "id": "demo-1", "title": "演示任务", "acceptance": "verify 通过",
        "spec": "docs/specs/demo.md",
        "contracts": ["tests/contracts/demo.contract.test.js" if lang == "node" else "tests/contracts/test_demo_contract.py"],
        "steps": [{"title": "写代码", "touches": ["src/demo.js"]}, {"title": "收工"}],
    }
    with open(os.path.join(d, "task.json"), "w", encoding="utf-8") as f:
        json.dump(task, f, ensure_ascii=False, indent=2)
    flow(kind, d, "task", "add", "--json", "task.json")
    flow(kind, d, "step", "demo-1", "1", "done")
    cfg_path = os.path.join(d, "flow.config.json")
    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["commands"]["test"] = (["{node}", "-e", "process.exit(0)"] if lang == "node"
                               else ["{python}", "-c", "import sys; sys.exit(0)"])
    with open(cfg_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.makedirs(os.path.join(d, "docs", "specs"), exist_ok=True)
    with open(os.path.join(d, "docs", "specs", "demo.md"), "w", encoding="utf-8") as f:
        f.write("# 演示\n")
    c = os.path.join(d, task["contracts"][0])
    os.makedirs(os.path.dirname(c), exist_ok=True)
    with open(c, "w", encoding="utf-8") as f:
        f.write("// c\n")
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    with open(os.path.join(d, "src", "demo.js"), "w", encoding="utf-8") as f:
        f.write("// x\n")
    flow(kind, d, "task", "done", "demo-1")
    r1 = flow(kind, d, "finish")
    log.write(f"\n===== {kind} finish-before-commit code={r1.returncode} =====\n")
    log.write(r1.stdout + r1.stderr + "\n")
    git(d, "add", "-A")
    git(d, "commit", "-q", "-m", "init")
    r2 = flow(kind, d, "finish")
    log.write(f"\n===== {kind} finish-after-commit code={r2.returncode} =====\n")
    log.write(r2.stdout + r2.stderr + "\n")


def main():
    os.makedirs(BASE, exist_ok=True)
    with open(os.path.join(os.path.dirname(__file__), "out.log"), "w", encoding="utf-8") as log:
        run_one("node", log)
        run_one("python", log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
