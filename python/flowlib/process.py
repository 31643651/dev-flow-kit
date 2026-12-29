# -*- coding: utf-8 -*-
"""进程治理：PID 存活判断、进程树终止、后台注册表与 Job Object 防护。"""
import ctypes
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time

from .util import ensure_dir, now_iso, read_json, write_json_atomic, norm_path, fail


def flow_dir_abs(root, cfg):
    return os.path.abspath(os.path.join(root, cfg["paths"]["flowDir"]))


def run_dir_abs(root, cfg):
    return os.path.join(flow_dir_abs(root, cfg), "run")


def logs_dir_abs(root, cfg):
    return os.path.join(flow_dir_abs(root, cfg), "logs")


def registry_file(root, cfg, run_id):
    return os.path.join(run_dir_abs(root, cfg), f"{run_id}.json")


def new_run_id():
    return f"r-{int(time.time() * 1000)}-{secrets.token_hex(3)}"


def _num_text(value):
    """按 JS Number 的常见显示格式输出数字（1.0 -> 1）。"""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def is_pid_alive(pid):
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            from ctypes import wintypes
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            kernel32.GetExitCodeProcess.restype = wintypes.BOOL
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                return ctypes.get_last_error() == 5
            try:
                code = wintypes.DWORD()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def kill_tree(pid):
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            creationflags=creationflags,
        )
        return
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def _create_kill_job(pid):
    """Windows：创建 KILL_ON_JOB_CLOSE 的 Job Object 并绑定进程；失败返回 None 降级。"""
    if os.name != "nt":
        return None
    try:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_ulonglong),
                ("WriteOperationCount", ctypes.c_ulonglong),
                ("OtherOperationCount", ctypes.c_ulonglong),
                ("ReadTransferCount", ctypes.c_ulonglong),
                ("WriteTransferCount", ctypes.c_ulonglong),
                ("OtherTransferCount", ctypes.c_ulonglong),
            ]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        try:
            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = 0x00002000
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
            kernel32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
            ]
            kernel32.SetInformationJobObject.restype = wintypes.BOOL
            ok = kernel32.SetInformationJobObject(
                job, JOBOBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                ctypes.byref(info), ctypes.sizeof(info),
            )
            if not ok:
                kernel32.CloseHandle(job)
                return None
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            handle = kernel32.OpenProcess(0x0100 | 0x0001, False, pid)
            if not handle:
                kernel32.CloseHandle(job)
                return None
            try:
                kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
                kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
                ok = kernel32.AssignProcessToJobObject(job, handle)
            finally:
                kernel32.CloseHandle(handle)
            if not ok:
                kernel32.CloseHandle(job)
                return None
            return job
        except Exception:
            try:
                kernel32.CloseHandle(job)
            except Exception:
                pass
            return None
    except Exception:
        return None


def _terminate_kill_job(job):
    if not job or os.name != "nt":
        return
    try:
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateJobObject.restype = wintypes.BOOL
        kernel32.TerminateJobObject(job, 1)
    except Exception:
        pass


def _close_kill_job(job):
    if not job or os.name != "nt":
        return
    try:
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle(job)
    except Exception:
        pass


def list_registry(root, cfg, clean_dead=True):
    directory = run_dir_abs(root, cfg)
    alive = []
    removed = []
    invalid = []
    if not os.path.isdir(directory):
        return {"alive": alive, "removed": removed, "invalid": invalid}
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".json"):
            continue
        file = os.path.join(directory, name)
        try:
            entry = read_json(file)
        except Exception:
            invalid.append(name)
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("pid"), int) or isinstance(entry.get("pid"), bool) or not entry.get("id"):
            invalid.append(name)
            continue
        if is_pid_alive(entry["pid"]):
            alive.append(entry)
        elif clean_dead:
            try:
                os.unlink(file)
            except OSError:
                pass
            removed.append(entry.get("id") or name)
    return {"alive": alive, "removed": removed, "invalid": invalid}


def run_foreground(root, cmd, timeout_sec):
    kwargs = {}
    if os.name != "nt":
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(cmd, cwd=root, **kwargs)
    except OSError as e:
        sys.stderr.write(f"命令启动失败：{e}\n")
        return 127
    job = _create_kill_job(proc.pid) if os.name == "nt" else None
    try:
        try:
            code = proc.wait(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            sys.stderr.write(f"命令超时（{_num_text(timeout_sec)} 秒），正在终止进程树：pid={proc.pid}\n")
            if job:
                _terminate_kill_job(job)
            if is_pid_alive(proc.pid):
                kill_tree(proc.pid)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=2)
                except Exception:
                    pass
            return 124
        if code is None:
            return 1
        return code if code >= 0 else 1
    finally:
        if job:
            _close_kill_job(job)


def run_background(root, cfg, cmd, run_id=None):
    run_id = run_id or new_run_id()
    logs_dir = logs_dir_abs(root, cfg)
    ensure_dir(logs_dir)
    ensure_dir(run_dir_abs(root, cfg))
    log_file = os.path.join(logs_dir, f"{run_id}.log")
    kwargs = {
        "cwd": root,
        "stdin": subprocess.DEVNULL,
        "stderr": subprocess.STDOUT,
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        kwargs["start_new_session"] = True
    try:
        with open(log_file, "ab") as log_f:
            proc = subprocess.Popen(cmd, stdout=log_f, **kwargs)
    except OSError as e:
        fail(f"后台命令启动失败：{e}", 127)
    entry = {
        "id": run_id,
        "cmd": cmd,
        "pid": proc.pid,
        "startedAt": now_iso(),
        "log": norm_path(os.path.relpath(log_file, root)),
    }
    write_json_atomic(registry_file(root, cfg, run_id), entry)
    return entry


def stop_run(root, cfg, run_id):
    if not re.fullmatch(r"[A-Za-z0-9._-]+", str(run_id)) or run_id in (".", ".."):
        fail(f"非法的 runId：{run_id}", 2)
    file = registry_file(root, cfg, run_id)
    if not os.path.exists(file):
        fail(f"未找到后台进程：{run_id}")
    try:
        entry = read_json(file)
    except Exception as e:
        fail(f"进程注册表解析失败：{e}")
    if not isinstance(entry, dict) or not isinstance(entry.get("pid"), int) or isinstance(entry.get("pid"), bool):
        fail(f"进程注册表格式无效：{run_id}")
    pid = entry.get("pid")
    was_alive = is_pid_alive(pid)
    if was_alive:
        kill_tree(pid)
    try:
        os.unlink(file)
    except OSError:
        pass
    return {"id": run_id, "pid": pid, "wasAlive": was_alive}
