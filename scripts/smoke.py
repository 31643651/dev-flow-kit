# -*- coding: utf-8 -*-
"""端到端冒烟：在临时 git 项目上分别跑 Node 与 Python 版核心命令。"""
import json
import os
import shutil
import subprocess
import sys
import time

KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.join(KIT, ".flow-selftest", "smoke")
PY_CLI = os.path.join(KIT, "python", "flow.py")
NODE_CLI = os.path.join(KIT, "node", "bin", "flow.js")


def sh(cmd, cwd, env=None, timeout=60):
    e = os.environ.copy()
    e.update({
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "FLOW_PYTHON": sys.executable,
        "FLOW_NODE": shutil.which("node") or "node",
    })
    if env:
        e.update(env)
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=e, timeout=timeout)
    return r


def run_git(cwd, *args):
    r = sh(["git", "-c", "user.name=T", "-c", "user.email=t@e.com",
            "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args], cwd)
    if r.returncode != 0:
        raise RuntimeError(f"git {args} failed: {r.stdout}{r.stderr}")
    return r


def run_flow(kind, cwd, *args, env=None, timeout=60):
    if kind == "node":
        cmd = ["node", NODE_CLI, *args]
    else:
        cmd = [sys.executable, PY_CLI, *args]
    return sh(cmd, cwd, env=env, timeout=timeout)


def fresh(kind, name):
    d = os.path.join(ROOT, f"{kind}-{name}")
    if os.path.exists(d):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    run_git(d, "init", "-q")
    return d


def step(label, res, expect_status=0, show=False):
    ok = res.returncode == expect_status
    print(f"{'OK ' if ok else 'BAD'} {label}: code={res.returncode} expect={expect_status}")
    if not ok or show:
        out = (res.stdout + res.stderr).strip()
        for line in out.splitlines()[:30]:
            print("    " + line)
    return ok


def main():
    os.makedirs(ROOT, exist_ok=True)
    all_ok = True
    for kind in ("node", "python"):
        lang = "python" if kind == "python" else "node"
        print(f"\n===== {kind} =====")
        d = fresh(kind, "basic")
        all_ok &= step("init", run_flow(kind, d, "init", "--lang", lang, "--merge-agents"))
        all_ok &= step("doctor", run_flow(kind, d, "doctor"))
        task_json = {
            "id": "demo-1",
            "title": "演示任务",
            "acceptance": "verify 通过",
            "spec": "docs/specs/demo.md",
            "contracts": ["tests/contracts/demo.contract.test.js" if lang == "node" else "tests/contracts/test_demo_contract.py"],
            "steps": [
                {"title": "写代码", "touches": ["src/demo.js"]},
                {"title": "收工"},
            ],
        }
        p = os.path.join(d, "task.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(task_json, f, ensure_ascii=False, indent=2)
        all_ok &= step("task add", run_flow(kind, d, "task", "add", "--json", "task.json"))
        all_ok &= step("task list", run_flow(kind, d, "task", "list"))
        all_ok &= step("render", run_flow(kind, d, "task", "render"))
        all_ok &= step("start", run_flow(kind, d, "start", "端到端冒烟：记录用户原始需求"))
        all_ok &= step("step 1 done", run_flow(kind, d, "step", "demo-1", "1", "done"))
        # 准备 spec / contract / 源码
        os.makedirs(os.path.join(d, "docs", "specs"), exist_ok=True)
        with open(os.path.join(d, "docs", "specs", "demo.md"), "w", encoding="utf-8") as f:
            f.write("# 演示\n\n## 摘要\n\n示例。\n")
        os.makedirs(os.path.join(d, "docs", "adr"), exist_ok=True)
        with open(os.path.join(d, "docs", "adr", "0001-demo.md"), "w", encoding="utf-8") as f:
            f.write("# ADR-0001: 演示\n\n## 状态\n\n接受\n\n## 背景\n\n背景\n\n## 决策\n\n决策\n\n## 后果\n\n后果\n")
        all_ok &= step("new-adr", run_flow(kind, d, "new-adr", "第二条决策"))
        # 配置测试命令为必然通过
        cfg_path = os.path.join(d, "flow.config.json")
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        if lang == "node":
            cfg["commands"]["test"] = ["{node}", "-e", "process.exit(0)"]
        else:
            cfg["commands"]["test"] = ["{python}", "-c", "import sys; sys.exit(0)"]
        with open(cfg_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.makedirs(os.path.join(d, "src"), exist_ok=True)
        with open(os.path.join(d, "src", "demo.js"), "w", encoding="utf-8") as f:
            f.write("// demo\n")
        contract_rel = task_json["contracts"][0]
        contract_abs = os.path.join(d, contract_rel)
        os.makedirs(os.path.dirname(contract_abs), exist_ok=True)
        with open(contract_abs, "w", encoding="utf-8") as f:
            f.write("// contract\n")
        all_ok &= step("task done", run_flow(kind, d, "task", "done", "demo-1"))
        all_ok &= step("finish (no commit)", run_flow(kind, d, "finish"), expect_status=1)
        run_git(d, "add", "-A")
        run_git(d, "commit", "-q", "-m", "init")
        all_ok &= step("verify", run_flow(kind, d, "verify"))
        all_ok &= step("finish", run_flow(kind, d, "finish"))
        all_ok &= step("audit", run_flow(kind, d, "audit"))
        all_ok &= step("run echo", run_flow(kind, d, "run", "--", sys.executable, "-c", "print('hi')"))
        # 超时
        all_ok &= step("run timeout", run_flow(kind, d, "run", "--timeout", "1", "--", sys.executable, "-c", "import time; time.sleep(5)"), expect_status=124)
        # 后台
        r = run_flow(kind, d, "run", "--bg", "--", sys.executable, "-c", "import time; time.sleep(2)")
        all_ok &= step("run bg", r)
        all_ok &= step("run ps", run_flow(kind, d, "run", "ps"), show=True)
        time.sleep(2.5)
        all_ok &= step("run ps after", run_flow(kind, d, "run", "ps"), show=True)
        # 迁移
        m = fresh(kind, "migrate")
        shutil.copyfile(os.path.join(KIT, "fixtures", "legacy-tasks.json"), os.path.join(m, "tasks.json"))
        all_ok &= step("migrate", run_flow(kind, m, "migrate"), show=True)
        all_ok &= step("init after migrate", run_flow(kind, m, "init", "--lang", lang), show=True)
        all_ok &= step("doctor after migrate", run_flow(kind, m, "doctor"), show=True)
        print(f"\n===== {kind} done =====")
    print("\nSMOKE RESULT:", "PASS" if all_ok else "FAIL")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
