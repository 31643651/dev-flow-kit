# -*- coding: utf-8 -*-
"""行为变化口径：源码删除行、删除定义、goldens 变化；新 ADR 识别。"""
import ast
import os
import posixpath
import re

from .util import read_text_if_exists, norm_path, path_overlap
from . import gitutil

JS_KEYWORDS = {
    "if", "for", "while", "switch", "catch", "function", "return", "with", "do",
    "else", "try", "finally", "new", "typeof", "delete", "await", "yield",
}

_JS_PATTERNS = [
    re.compile(r"(?:^|[^\w$])function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", re.MULTILINE),
    re.compile(r"(?:^|[^\w$])class\s+([A-Za-z_$][A-Za-z0-9_$]*)", re.MULTILINE),
    re.compile(
        r"(?:^|[^\w$])(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*"
        r"(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][A-Za-z0-9_$]*\s*=>)",
        re.MULTILINE,
    ),
    re.compile(r"\bexports\.([A-Za-z_$][A-Za-z0-9_$]*)\s*=", re.MULTILINE),
    re.compile(r"^[ \t]*(?:async[ \t]+)?([A-Za-z_$][A-Za-z0-9_$]*)[ \t]*\([^)]*\)[ \t]*\{", re.MULTILINE),
]

_PY_PATTERN = re.compile(r"^[ \t]*(?:async[ \t]+)?(?:def|class)[ \t]+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)


def extract_js_definitions(text):
    out = set()
    for pattern in _JS_PATTERNS:
        for m in pattern.finditer(text):
            name = m.group(1)
            if name not in JS_KEYWORDS:
                out.add(name)
    return out


def extract_python_definitions_regex(text):
    return {m.group(1) for m in _PY_PATTERN.finditer(text)}


def extract_python_definitions(text):
    """优先用 AST 提取函数/类定义名，语法错误时退回正则。"""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return extract_python_definitions_regex(text)
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
    return out


def extract_definitions(rel_path, text):
    if posixpath.splitext(norm_path(rel_path))[1] == ".py":
        return extract_python_definitions(text)
    return extract_js_definitions(text)


def is_source_path(cfg, rel):
    return any(path_overlap(root, rel) for root in (cfg["paths"].get("sourceRoots") or []))


def is_goldens_path(cfg, rel):
    if not path_overlap(cfg["paths"]["goldensDir"], rel):
        return False
    base = posixpath.basename(norm_path(rel))
    if base.startswith("_"):
        return False
    return base.endswith(".json")


def is_adr_path(cfg, rel):
    if not path_overlap(cfg["paths"]["adrDir"], rel):
        return False
    base = posixpath.basename(norm_path(rel))
    return re.fullmatch(r"[0-9]{4}-.+\.md", base) is not None


def has_adr_sections(text):
    for heading in ("状态", "背景", "决策", "后果"):
        if not re.search(rf"^##\s*{heading}\s*$", text, re.MULTILINE):
            return False
    return True


def compute_behavior(root, cfg, changed_files, git_ctx=None):
    g = git_ctx or gitutil.create_context(root)
    if not g.is_git_repo():
        return {
            "skipped": True,
            "reason": "非 git 仓库，跳过行为变化检测",
            "deletedLines": 0,
            "removedFunctions": [],
            "goldensChanged": False,
            "behaviorChanged": False,
            "newAdrs": [],
            "invalidNewAdrs": [],
            "threshold": cfg["behavior"]["deletionThreshold"],
        }
    git_has_head = g.has_head()
    threshold = cfg["behavior"]["deletionThreshold"]
    deleted_lines = g.get_diff_deleted_lines(cfg["paths"].get("sourceRoots") or [])
    removed_functions = []
    if git_has_head:
        for rel in changed_files:
            if not is_source_path(cfg, rel):
                continue
            old_text = g.get_head_file_content(rel)
            if old_text is None:
                continue
            new_text = read_text_if_exists(os.path.join(root, rel))
            if new_text is None:
                new_text = ""
            old_defs = extract_definitions(rel, old_text)
            new_defs = extract_definitions(rel, new_text)
            for name in old_defs:
                if name not in new_defs:
                    removed_functions.append(f"{rel}:{name}")
        removed_functions.sort()
    goldens_changed = any(is_goldens_path(cfg, f) for f in changed_files)
    new_adrs = []
    invalid_new_adrs = []
    for rel in changed_files:
        if not is_adr_path(cfg, rel):
            continue
        full = os.path.join(root, rel)
        if not os.path.isfile(full):
            continue
        # 只有相对 HEAD 新增的 ADR 才算“本轮新增”；修改旧 ADR 不能充当新决策
        if git_has_head and g.get_head_file_content(rel) is not None:
            continue
        text = read_text_if_exists(full) or ""
        if has_adr_sections(text):
            new_adrs.append(rel)
        else:
            invalid_new_adrs.append(rel)
    new_adrs.sort()
    invalid_new_adrs.sort()
    behavior_changed = (
        deleted_lines > threshold or len(removed_functions) > 0 or goldens_changed
    )
    return {
        "skipped": False,
        "gitHasHead": git_has_head,
        "threshold": threshold,
        "deletedLines": deleted_lines,
        "removedFunctions": removed_functions,
        "goldensChanged": goldens_changed,
        "behaviorChanged": behavior_changed,
        "newAdrs": new_adrs,
        "invalidNewAdrs": invalid_new_adrs,
    }
