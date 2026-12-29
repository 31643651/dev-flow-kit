# -*- coding: utf-8 -*-
"""git 只读查询：改动集合、HEAD 文件、提交时间、diff 统计。"""
import subprocess

from .util import norm_path


def run_git(root, args):
    try:
        res = subprocess.run(
            ["git", "-c", "core.quotepath=false", *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return {
            "ok": res.returncode == 0,
            "status": res.returncode,
            "stdout": res.stdout or "",
            "stderr": res.stderr or "",
            "error": None,
        }
    except Exception as e:
        return {"ok": False, "status": 127, "stdout": "", "stderr": str(e), "error": e}


def _norm_paths(paths):
    out = []
    for p in paths or []:
        np = norm_path(p)
        if np:
            out.append(np)
    return out


def is_git_repo(root):
    res = run_git(root, ["rev-parse", "--is-inside-work-tree"])
    return res["ok"] and res["stdout"].strip() == "true"


def has_head(root):
    return run_git(root, ["rev-parse", "--verify", "HEAD"])["ok"]


def get_status_changed(root):
    res = run_git(root, ["status", "--porcelain", "-uall"])
    if not res["ok"]:
        return None
    out = []
    seen = set()
    for line in res["stdout"].splitlines():
        if len(line) < 4:
            continue
        p = line[3:]
        if " -> " in p:
            p = p.split(" -> ")[-1]
        if p.startswith('"') and p.endswith('"'):
            p = p[1:-1]
        np = norm_path(p.strip())
        if np and np not in seen:
            seen.add(np)
            out.append(np)
    return out


def get_staged_changed(root):
    res = run_git(root, ["diff", "--cached", "--name-only"])
    if not res["ok"]:
        return None
    out = []
    seen = set()
    for line in res["stdout"].splitlines():
        np = norm_path(line.strip())
        if np and np not in seen:
            seen.add(np)
            out.append(np)
    return out


def get_head_files(root):
    res = run_git(root, ["ls-tree", "-r", "--name-only", "HEAD"])
    if not res["ok"]:
        return []
    return [norm_path(line.strip()) for line in res["stdout"].splitlines() if line.strip()]


def get_head_file_content(root, rel_path):
    res = run_git(root, ["show", f"HEAD:{norm_path(rel_path)}"])
    if not res["ok"]:
        return None
    return res["stdout"]


def last_change_many(root, rel_paths):
    paths = _norm_paths(rel_paths)
    if not paths:
        return ""
    res = run_git(root, ["log", "-1", "--format=%cI", "--", *paths])
    if not res["ok"]:
        return ""
    return res["stdout"].strip()


def last_change(root, rel_path):
    return last_change_many(root, [rel_path])


def get_diff_deleted_lines(root, source_roots):
    roots = _norm_paths(source_roots)
    if not roots:
        return 0
    res = run_git(root, ["diff", "HEAD", "--numstat", "--", *roots])
    if not res["ok"]:
        return 0
    total = 0
    for line in res["stdout"].splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        try:
            total += int(parts[1])
        except ValueError:
            pass
    return total


def branch_and_head(root):
    branch = run_git(root, ["rev-parse", "--abbrev-ref", "HEAD"])
    hash_res = run_git(root, ["rev-parse", "--short", "HEAD"])
    subject = run_git(root, ["log", "-1", "--format=%s"])
    return {
        "branch": branch["stdout"].strip() if branch["ok"] else "",
        "hash": hash_res["stdout"].strip() if hash_res["ok"] else "",
        "subject": subject["stdout"].strip() if subject["ok"] else "",
    }


class _GitContext:
    """单次门禁/命令执行内的 git 只读查询缓存。"""

    def __init__(self, root):
        self.root = root
        self._cache = {}

    def _memo(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    def run(self, args):
        return run_git(self.root, args)

    def is_git_repo(self):
        return self._memo("is_git_repo", lambda: is_git_repo(self.root))

    def has_head(self):
        return self._memo("has_head", lambda: has_head(self.root))

    def get_status_changed(self):
        return self._memo("status_changed", lambda: get_status_changed(self.root))

    def get_staged_changed(self):
        return self._memo("staged_changed", lambda: get_staged_changed(self.root))

    def get_head_files(self):
        return self._memo("head_files", lambda: get_head_files(self.root))

    def get_head_file_content(self, rel_path):
        rel = norm_path(rel_path)
        return self._memo(
            ("head_content", rel),
            lambda: get_head_file_content(self.root, rel),
        )

    def last_change(self, rel_path):
        rel = norm_path(rel_path)
        return self._memo(("last_change", rel), lambda: last_change(self.root, rel))

    def last_change_many(self, rel_paths):
        paths = _norm_paths(rel_paths)
        if not paths:
            return ""
        return self._memo(
            ("last_change_many", tuple(paths)),
            lambda: last_change_many(self.root, paths),
        )

    def get_diff_deleted_lines(self, source_roots):
        roots = _norm_paths(source_roots)
        if not roots:
            return 0
        return self._memo(
            ("diff_deleted", tuple(roots)),
            lambda: get_diff_deleted_lines(self.root, roots) if self.has_head() else 0,
        )

    def branch_and_head(self):
        return self._memo("branch_and_head", lambda: branch_and_head(self.root))


def create_context(root):
    return _GitContext(root)
