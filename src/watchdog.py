"""Record where the app is stuck when the UI stops responding, and capture native crashes.

A background thread watches a heartbeat that the UI thread refreshes from a timer. If the
heartbeat goes quiet for ``stall_seconds`` the stacks of every thread are written to a log
file once per stall, so a freeze that cannot be reproduced still leaves evidence.
"""
from __future__ import annotations

import faulthandler
import threading
import time
from pathlib import Path

MAX_LOG_BYTES = 1_000_000


class StallWatchdog:
    def __init__(self, log_path, stall_seconds: float = 8.0, check_interval: float = 1.0, catch_crashes: bool = True):
        self.path = Path(log_path)
        self.stall_seconds = stall_seconds
        self.check_interval = check_interval
        self.catch_crashes = catch_crashes
        self.dump_count = 0
        self._last = time.monotonic()
        self._dumped = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._file = None

    def beat(self) -> None:
        self._last = time.monotonic()
        self._dumped = False

    def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and self.path.stat().st_size > MAX_LOG_BYTES:
            self.path.replace(self.path.with_suffix(".old"))
        self._file = open(self.path, "a", encoding="utf-8", buffering=1)
        if self.catch_crashes:
            faulthandler.enable(self._file, all_threads=True)
        self.beat()
        self._thread = threading.Thread(target=self._run, name="stall-watchdog", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self.check_interval):
            idle = time.monotonic() - self._last
            if idle >= self.stall_seconds and not self._dumped:
                self._dumped = True
                self.dump_count += 1
                try:
                    self._file.write(f"\n=== UI stalled for {idle:.0f}s at {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
                    faulthandler.dump_traceback(self._file, all_threads=True)
                except (OSError, ValueError):
                    return

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        if self.catch_crashes:
            faulthandler.disable()
        if self._file is not None:
            self._file.close()
            self._file = None
