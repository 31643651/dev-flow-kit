# -*- coding: utf-8 -*-
"""把 dev-flow-kit 整理导出为干净的 dist 目录，供上传 GitHub 使用。"""
import os
import shutil
import sys

KIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TARGET = os.path.join(os.path.dirname(KIT_ROOT), "dist")

SKIP_DIRS = {".flow-selftest", "__pycache__", ".git"}
SKIP_FILES = {".DS_Store", "Thumbs.db"}
SKIP_SUFFIXES = (".pyc", ".pyo")

DIST_GITIGNORE = """# 测试与运行临时产物
.flow-selftest/
**/__pycache__/
*.pyc
*.pyo
.flow/
"""


def should_skip_dir(name):
    return name in SKIP_DIRS


def should_skip_file(name):
    return name in SKIP_FILES or name.endswith(SKIP_SUFFIXES)


def collect_files(source):
    files = []
    for current, dirs, names in os.walk(source):
        dirs[:] = sorted(d for d in dirs if not should_skip_dir(d))
        for name in sorted(names):
            if should_skip_file(name):
                continue
            full = os.path.join(current, name)
            files.append(os.path.relpath(full, source))
    return files


def export_dist(target):
    target = os.path.abspath(target)
    if os.path.basename(target) != "dist":
        raise SystemExit(f"导出目标必须是名为 dist 的目录：{target}")
    if target == KIT_ROOT or KIT_ROOT.startswith(target + os.sep):
        raise SystemExit(f"导出目标不能覆盖套件目录：{target}")
    if os.path.exists(target):
        shutil.rmtree(target)
    os.makedirs(target)

    files = collect_files(KIT_ROOT)
    for rel in files:
        src = os.path.join(KIT_ROOT, rel)
        dst = os.path.join(target, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)

    with open(os.path.join(target, ".gitignore"), "w", encoding="utf-8", newline="\n") as f:
        f.write(DIST_GITIGNORE)
    print(f"已导出 {len(files)} 个文件到 {target}")
    print("已写入 .gitignore，已排除 .flow-selftest / __pycache__ / *.pyc")
    return 0


def main(argv):
    target = argv[1] if len(argv) > 1 else DEFAULT_TARGET
    return export_dist(target)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
