"""Detect an unclean exit and keep two windows from overwriting each other's work.

A small lock file records the owning process. A clean exit removes it. If it is still
there on the next start and its process is gone, the last session did not exit cleanly.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .atomic_io import atomic_write_json

CLEAN, CRASHED, RUNNING_ELSEWHERE = "clean", "crashed", "running_elsewhere"


def _kernel32():
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    return k32


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

_QUERY_LIMITED = 0x1000
_STILL_ACTIVE = 259
_ACCESS_DENIED = 5


def process_start_token(pid: int) -> int | None:
    """Start time of ``pid`` (Windows FILETIME), used to tell a reused PID from the original."""
    if os.name == "posix" and pid > 0:
        # Linux /proc field 22 is the process start time in ticks since boot.
        try:
            return int(Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()[19])
        except (OSError, IndexError, ValueError):
            return None
    if os.name != "nt" or pid <= 0:
        return None
    k32 = _kernel32()
    handle = k32.OpenProcess(_QUERY_LIMITED, False, pid)
    if not handle:
        return None
    try:
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not k32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited),
                                   ctypes.byref(kernel), ctypes.byref(user)):
            return None
        return (created.dwHighDateTime << 32) | created.dwLowDateTime
    finally:
        k32.CloseHandle(handle)


def process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        k32 = _kernel32()
        handle = k32.OpenProcess(_QUERY_LIMITED, False, pid)
        if not handle:
            return ctypes.get_last_error() == _ACCESS_DENIED
        try:
            code = wintypes.DWORD()
            return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == _STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class SessionGuard:
    def __init__(self, lock_path):
        self.path = Path(lock_path)
        self.held = False

    def _read(self):
        """None when there is no lock file; ``{}`` when it exists but is unreadable."""
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def acquire(self) -> str:
        info = self._read()
        state = CLEAN
        if info is not None:
            pid = int(info.get("pid", 0) or 0)
            token = info.get("token")
            same_process = pid > 0 and process_alive(pid) and (
                token is None or process_start_token(pid) in (None, token))
            state = RUNNING_ELSEWHERE if same_process and pid != os.getpid() else CRASHED
        if state != RUNNING_ELSEWHERE:
            atomic_write_json(self.path, {"pid": os.getpid(), "token": process_start_token(os.getpid()),
                                          "started": time.time()})
            self.held = True
        return state

    def release(self) -> None:
        if not self.held:
            return
        info = self._read()
        if info is not None and int(info.get("pid", 0) or 0) == os.getpid():
            self.path.unlink(missing_ok=True)
        self.held = False
