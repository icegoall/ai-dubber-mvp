"""Worker shutdown: cooperative cancellation, bounded waiting, never destroy a running QThread.

These tests target the QThread lifecycle only. They do not exercise the dubbing pipeline itself.
"""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication, QMessageBox

import src.ui.main_window as ui
from src.ui.workers import PipelineWorker, WorkerHandle

APP = QApplication.instance() or QApplication([])


class SlowWorker(PipelineWorker):
    """Test double whose stage blocks, so cancellation has to be requested mid-job."""

    def _execute(self):
        self._raise_if_cancelled("slow stage")
        time.sleep(5)
        return "done"


class ResponsiveWorker(PipelineWorker):
    """Test double that keeps polling, so it can honour the cancellation request."""

    def _execute(self):
        for _ in range(500):
            self._raise_if_cancelled("responsive stage")
            time.sleep(0.01)
        return "done"


class CooperativeCancellationTests(unittest.TestCase):
    def setUp(self):
        self.handles = []
        self.addCleanup(self._stop_all)

    def _stop_all(self):
        for handle in self.handles:
            try:
                handle.stop_thread()
            except Exception:
                pass
        # Let Qt actually delete the threads and workers before the interpreter exits.
        APP.processEvents()

    def _handle(self, action="run_all", worker_class=ResponsiveWorker, **kwargs):
        handle = WorkerHandle.__new__(WorkerHandle)
        handle.thread = QThread()
        handle.worker = worker_class(action, **kwargs)
        handle.worker.moveToThread(handle.thread)
        handle.thread.started.connect(handle.worker.run)
        handle.worker.finished.connect(handle.thread.quit)
        handle.worker.error.connect(handle.thread.quit)
        handle.thread.finished.connect(handle.worker.deleteLater)
        handle.thread.finished.connect(handle.thread.deleteLater)
        handle.cancelled = False
        handle.thread.start()
        self.handles.append(handle)
        return handle

    def _wait_running(self, handle, timeout=5):
        deadline = time.monotonic() + timeout
        while not handle.thread.isRunning() and time.monotonic() < deadline:
            time.sleep(0.02)
        return handle.thread.isRunning()

    def test_cancel_sets_the_request_and_is_reported(self):
        worker = PipelineWorker("render")
        self.assertFalse(worker.cancelled)
        worker.cancel()
        self.assertTrue(worker.cancelled)
        with self.assertRaises(InterruptedError):
            worker._raise_if_cancelled("rendering")

    def test_a_cancelled_job_stops_at_the_stage_boundary_and_the_thread_finishes(self):
        handle = self._handle()
        self.assertTrue(self._wait_running(handle))
        start = time.monotonic()
        handle.stop_thread()
        # Cooperative stop never blocks past its budget and never terminates the thread.
        self.assertLess(time.monotonic() - start, WorkerHandle.COOPERATIVE_WAIT_MS / 1000.0 + 1.0)
        with mock.patch.object(QThread, "terminate") as terminate:
            handle.stop_thread()
        terminate.assert_not_called()
        APP.processEvents()

    def test_a_finished_thread_is_left_alone(self):
        handle = self._handle(worker_class=PipelineWorker, action="transcribe", video="")
        deadline = time.monotonic() + 10
        while handle.thread.isRunning() and time.monotonic() < deadline:
            time.sleep(0.02)
        # A thread that already stopped must not be terminated.
        with mock.patch.object(QThread, "terminate") as terminate:
            handle.stop_thread()
        terminate.assert_not_called()
        APP.processEvents()

    def test_terminate_is_only_explicit_and_never_called_by_stop(self):
        handle = self._handle()
        self.assertTrue(self._wait_running(handle))
        with mock.patch.object(QThread, "terminate") as terminate:
            handle.stop_thread()
        terminate.assert_not_called()
        handle.terminate()
        APP.processEvents()

    def test_cancel_is_non_blocking_and_never_raises(self):
        handle = self._handle()
        self.assertTrue(self._wait_running(handle))
        start = time.monotonic()
        handle.cancel()
        self.assertLess(time.monotonic() - start, 1.0, "cancel() blocked")
        self.assertTrue(handle.cancelled)
        self.assertTrue(handle.worker.cancelled)
        handle.stop_thread()
        APP.processEvents()


class CloseEventShutdownTests(unittest.TestCase):
    """Closing a window with a live job must stop the thread and keep the confirmation behaviour."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        (self.root / "temp").mkdir()
        (self.root / "config").mkdir()
        self.old = (ui.ROOT, ui.TIMELINE, ui.AUTOSAVE, ui.settings_path)
        ui.ROOT = self.root
        ui.TIMELINE = self.root / "temp" / "timeline.json"
        ui.AUTOSAVE = self.root / "temp" / "autosave.dubproj.json"
        ui.settings_path = lambda: self.root / "config" / "settings.json"
        self.addCleanup(lambda: (setattr(ui, "ROOT", self.old[0]), setattr(ui, "TIMELINE", self.old[1]),
                                 setattr(ui, "AUTOSAVE", self.old[2]), setattr(ui, "settings_path", self.old[3])))

    def test_stop_worker_uses_the_handle_when_it_supports_cooperative_stop(self):
        window = ui.MainWindow()
        self.addCleanup(window.close)
        handle = mock.Mock()
        handle.stop_thread = mock.Mock()
        window.worker_handle = handle
        window._stop_worker()
        handle.stop_thread.assert_called_once()
        self.assertIsNone(window.worker_handle)

    def test_stop_worker_clears_a_handle_without_stop_thread(self):
        window = ui.MainWindow()
        self.addCleanup(window.close)
        window.worker_handle = mock.Mock(spec=[])   # no stop_thread, no thread
        window._stop_worker()
        self.assertIsNone(window.worker_handle)

    def test_close_with_a_running_job_stops_the_thread_and_accepts(self):
        window = ui.MainWindow()
        handle = mock.Mock()
        window.worker_handle = handle
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as ask:
            window.close()
        ask.assert_called_once()
        handle.stop_thread.assert_called_once()
        self.assertIsNone(window.worker_handle)
        window.deleteLater()

    def test_close_with_no_job_does_not_ask(self):
        window = ui.MainWindow()
        with mock.patch.object(QMessageBox, "question") as ask:
            window.close()
        ask.assert_not_called()
        window.deleteLater()

    def test_a_cancelled_job_is_reported_as_stopped_not_failed(self):
        window = ui.MainWindow()
        self.addCleanup(window.close)
        with mock.patch.object(QMessageBox, "critical") as critical:
            window.job_error(InterruptedError("Cancelled before rendering"))
        critical.assert_not_called()
        self.assertEqual(window.status_label.text(), "Stopped")


if __name__ == "__main__":
    unittest.main(verbosity=2)
