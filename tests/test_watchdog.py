from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from src.watchdog import MAX_LOG_BYTES, StallWatchdog


class StallWatchdogTests(unittest.TestCase):
    def make(self, td, **kwargs):
        wd = StallWatchdog(Path(td) / "logs" / "ui_stalls.log", stall_seconds=0.2, check_interval=0.05,
                           catch_crashes=False, **kwargs)
        wd.start()
        self.addCleanup(wd.stop)
        return wd

    def test_a_silent_ui_thread_is_dumped_once_per_stall(self):
        with tempfile.TemporaryDirectory() as td:
            wd = self.make(td)
            time.sleep(0.8)                      # the "UI thread" never beats
            self.assertEqual(wd.dump_count, 1)
            text = wd.path.read_text(encoding="utf-8")
            self.assertEqual(text.count("=== UI stalled"), 1)
            self.assertIn("most recent call first", text)
            wd.stop()

    def test_a_beating_ui_thread_is_never_dumped(self):
        with tempfile.TemporaryDirectory() as td:
            wd = self.make(td)
            end = time.monotonic() + 0.7
            while time.monotonic() < end:
                wd.beat()
                time.sleep(0.03)
            self.assertEqual(wd.dump_count, 0)
            wd.stop()
            self.assertEqual(wd.path.read_text(encoding="utf-8"), "")

    def test_a_second_stall_after_recovery_is_dumped_again(self):
        with tempfile.TemporaryDirectory() as td:
            wd = self.make(td)
            time.sleep(0.6)
            self.assertEqual(wd.dump_count, 1)
            wd.beat()                            # the UI recovered
            time.sleep(0.6)
            self.assertEqual(wd.dump_count, 2)
            wd.stop()

    def test_an_oversized_log_is_rotated_on_start(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "logs" / "ui_stalls.log"
            log.parent.mkdir()
            log.write_bytes(b"x" * (MAX_LOG_BYTES + 1))
            wd = self.make(td)
            wd.stop()
            self.assertTrue(log.with_suffix(".old").exists())
            self.assertLess(log.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
