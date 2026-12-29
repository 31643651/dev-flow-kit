# -*- coding: utf-8 -*-
"""自测辅助：临时项目、CLI 调用、git 夹具与配置改写。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

KIT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
NODE_CLI = os.path.join(KIT_ROOT, "node", "bin", "flow.js")
PY_CLI = os.path.join(KIT_ROOT, "python", "flow.py")
FIXTURES = os.path.join(KIT_ROOT, "fixtures")
SELFTEST_ROOT = os.path.join(KIT_ROOT, ".flow-selftest")
PYTHON = sys.executable


def _find_node():
    env_node = os.environ.get("FLOW_NODE")
    if env_node:
        return env_node
    return shutil.which("node") or "node"


NODE = _find_node()


def temp_dir(prefix="case"):
    base = os.path.join(SELFTEST_ROOT, "python")
    os.makedirs(base, exist_ok=True)
    return tempfile.mkdtemp(prefix=f"{prefix}-", dir=base)


def cleanup(path):
    shutil.rmtree(path, ignore_errors=True)


def run_cli(kind, cwd, args, env=None, timeout=30):
    env2 = os.environ.copy()
    env2.update({
        "FLOW_PYTHON": PYTHON,
        "FLOW_NODE": NODE,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "GIT_CEILING_DIRECTORIES": SELFTEST_ROOT,
    })
    if env:
        env2.update(env)
    if kind == "node":
        cmd = [NODE, NODE_CLI, *args]
    else:
        cmd = [PYTHON, PY_CLI, *args]
    res = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env2,
    )
    return {
        "status": res.returncode,
        "stdout": res.stdout,
        "stderr": res.stderr,
        "output": res.stdout + res.stderr,
    }


def git(cwd, args, date=None, allow_fail=False):
    env = os.environ.copy()
    env.update({
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    })
    if date:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    res = subprocess.run(
        [
            "git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
            "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
            *args,
        ],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    if res.returncode != 0 and not allow_fail:
        raise AssertionError(f"git {' '.join(args)} 失败：\n{res.stdout}{res.stderr}")
    return {"status": res.returncode, "stdout": res.stdout, "stderr": res.stderr}


def init_git(directory):
    git(directory, ["init", "-q"])


def commit_all(directory, message, date=None):
    git(directory, ["add", "-A"])
    git(directory, ["commit", "-q", "-m", message], date=date)


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def write_text(path, content):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def read_json(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return json.loads(f.read())


def write_json(path, value):
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def update_config(directory, mutate):
    path = os.path.join(directory, "flow.config.json")
    cfg = read_json(path)
    mutate(cfg)
    write_json(path, cfg)
    return cfg


def init_project(kind, lang=None, git_repo=True, prefix="proj"):
    directory = temp_dir(prefix)
    if git_repo:
        init_git(directory)
    res = run_cli(kind, directory, ["init", "--lang", lang or kind])
    if res["status"] != 0:
        raise AssertionError(f"init 失败：{res['output']}")
    return directory


def passing_command(lang):
    if lang == "python":
        return ["{python}", "-c", "import sys; sys.exit(0)"]
    return ["{node}", "-e", "process.exit(0)"]


def failing_command(lang):
    if lang == "python":
        return ["{python}", "-c", "import sys; sys.exit(1)"]
    return ["{node}", "-e", "process.exit(1)"]


def contract_rel(lang, topic="demo"):
    if lang == "python":
        return f"tests/contracts/test_{topic}_contract.py"
    return f"test/contracts/{topic}.contract.test.js"


def source_rel(lang, topic="demo"):
    return f"src/{topic}.py" if lang == "python" else f"src/{topic}.js"


def goldens_rel(lang, topic="demo"):
    if lang == "python":
        return f"tests/contracts/goldens/{topic}.json"
    return f"test/contracts/goldens/{topic}.json"


def spec_rel(topic="demo"):
    return f"docs/specs/{topic}.md"


def default_source(lang):
    if lang == "python":
        return "def keep():\n    return 1\n\n\ndef removable():\n    return 2\n\n\ntail = 3\n"
    return "function keep() {\n  return 1;\n}\n\nfunction removable() {\n  return 2;\n}\n\nconst tail = 3;\n"


def baseline_project(kind, lang=None, prefix="base", install_hooks=False,
                     test_command=None, fast_test_command=None, ui_command=None,
                     checks=None, docs_map=None, mutate_config=None,
                     before_commit=None, source_content=None):
    actual_lang = lang or ("python" if kind == "python" else "node")
    directory = temp_dir(prefix)
    init_git(directory)
    init_args = ["init", "--lang", actual_lang, "--merge-agents"]
    if install_hooks:
        init_args.append("--install-hooks")
    res = run_cli(kind, directory, init_args)
    if res["status"] != 0:
        raise AssertionError(f"baseline init 失败：{res['output']}")

    def mutate(cfg):
        cfg["commands"]["test"] = list(test_command or passing_command(actual_lang))
        cfg["commands"]["fastTest"] = list(fast_test_command or [])
        cfg["commands"]["uiCheck"] = list(ui_command or [])
        cfg["checks"] = list(checks or [])
        cfg["docsMap"] = list(docs_map or [])
        if mutate_config:
            mutate_config(cfg)

    update_config(directory, mutate)
    write_text(os.path.join(directory, spec_rel("demo")), "# 示例主题\n\n当前行为摘要。\n")
    write_text(os.path.join(directory, "docs/specs/demo.history.md"),
               "# 历史\n\n## 2026-10-01 初始\n\n- 建立。\n")
    write_text(os.path.join(directory, contract_rel(actual_lang, "demo")),
               "# 契约占位\n" if actual_lang == "python" else "// 契约占位\n")
    write_text(os.path.join(directory, source_rel(actual_lang, "demo")),
               source_content or default_source(actual_lang))
    if before_commit:
        before_commit(directory)
    commit_all(directory, "baseline")
    return directory


def reset_project(directory):
    git(directory, ["reset", "--hard", "HEAD"])
    git(directory, ["clean", "-fd"])


def _proc_module():
    python_dir = os.path.join(KIT_ROOT, "python")
    if python_dir not in sys.path:
        sys.path.insert(0, python_dir)
    from flowlib import process as proc
    return proc


def pid_alive(pid):
    return _proc_module().is_pid_alive(pid)


def kill_pid(pid):
    if pid:
        _proc_module().kill_tree(pid)


def wait_for(predicate, timeout=5.0, interval=0.05):
    import time
    deadline = time.time() + timeout
    while True:
        if predicate():
            return True
        if time.time() >= deadline:
            return False
        time.sleep(interval)
