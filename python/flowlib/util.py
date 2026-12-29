# -*- coding: utf-8 -*-
"""通用工具：错误类型、日期、原子写入、文件锁、路径与 glob。"""
from contextlib import contextmanager
from datetime import datetime, date, timezone
from functools import lru_cache
import json
import os
import re
import secrets
import shutil
import time


class FlowError(Exception):
    """带退出码的流程错误。"""

    def __init__(self, message, exit_code=1):
        super().__init__(message)
        self.exit_code = exit_code


def fail(message, exit_code=1):
    """抛出带退出码的错误。"""
    raise FlowError(message, exit_code)


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def today_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def is_date_str(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def days_between(date_str, today=None):
    today = today or today_str()
    a = date.fromisoformat(date_str)
    b = date.fromisoformat(today)
    return (b - a).days


def ensure_dir(path):
    if path:
        os.makedirs(path, exist_ok=True)


def read_text_if_exists(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
            return f.read()
    except FileNotFoundError:
        return None


def read_json(path):
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
        return json.loads(f.read())


def write_text_atomic(path, content):
    """临时文件 + 原子替换，统一 UTF-8（无 BOM）与 LF。"""
    directory = os.path.dirname(path) or "."
    ensure_dir(directory)
    tmp = os.path.join(directory, f".tmp-{os.getpid()}-{secrets.token_hex(4)}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    try:
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json_atomic(path, obj):
    write_text_atomic(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def copy_if_missing(src, dest):
    ensure_dir(os.path.dirname(dest) or ".")
    if not os.path.exists(dest):
        shutil.copyfile(src, dest)
        return True
    return False


def to_posix(path):
    return str(path).replace("\\", "/")


def norm_path(path):
    p = to_posix(path)
    if p.startswith("./"):
        p = p[2:]
    p = re.sub(r"/+$", "", p)
    return p


def path_overlap(a, b):
    na = norm_path(a)
    nb = norm_path(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    return na.startswith(nb + "/") or nb.startswith(na + "/")


@lru_cache(maxsize=256)
def _compile_glob(g):
    out = ["^"]
    i = 0
    special = ".+^${}()|[]\\"
    while i < len(g):
        c = g[i]
        if c == "*":
            if i + 1 < len(g) and g[i + 1] == "*":
                i += 1
                if i + 1 < len(g) and g[i + 1] == "/":
                    i += 1
                    out.append("(?:.*/)?")
                else:
                    out.append(".*")
            else:
                out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c in special:
            out.append("\\" + c)
        else:
            out.append(c)
        i += 1
    out.append("$")
    return re.compile("".join(out))


def glob_to_regex(glob):
    return _compile_glob(norm_path(glob))


def resolve_from_root(root, path):
    if os.path.isabs(path):
        return path
    return os.path.abspath(os.path.join(root, path))


def acquire_lock(flow_dir, timeout_ms=5000, stale_ms=30000):
    ensure_dir(flow_dir)
    lock_file = os.path.join(flow_dir, "lock")
    deadline = time.time() + timeout_ms / 1000.0
    while True:
        try:
            fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                data = json.dumps({"pid": os.getpid(), "at": now_iso()}).encode("utf-8")
                os.write(fd, data)
            finally:
                os.close(fd)
            return lock_file
        except FileExistsError:
            try:
                st = os.stat(lock_file)
                if time.time() - st.st_mtime > stale_ms / 1000.0:
                    try:
                        os.unlink(lock_file)
                        continue
                    except OSError:
                        continue
            except FileNotFoundError:
                continue
            if time.time() > deadline:
                fail(f"获取文件锁超时：{lock_file}", 1)
            time.sleep(0.05)


def release_lock(lock_file):
    try:
        os.unlink(lock_file)
    except OSError:
        pass


@contextmanager
def locked(flow_dir, timeout_ms=5000, stale_ms=30000):
    lock_file = acquire_lock(flow_dir, timeout_ms, stale_ms)
    try:
        yield
    finally:
        release_lock(lock_file)
