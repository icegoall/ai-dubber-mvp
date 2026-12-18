"""Regression: the worker's ``finished`` slot must not run on the worker thread.

A lambda connected to a Qt signal has no QObject receiver, so Qt cannot queue the call and
invokes it directly on the emitting thread. That made ``job_finished`` execute inside the
worker thread, where it called ``populate_table`` on the Qt table widget; the process then
froze at 100% and had to be killed (the stall dump pointed at
``populate_table <- load_segments <- job_finished <- workers.py:83``).

The fix binds ``finished`` to the named method ``MainWindow._on_worker_finished``. These
tests assert the wiring statically and then prove the affinity behaviour with a minimal
QObject of the same shape, so they stay fast and cannot hang the suite.
"""
from __future__ import annotations

import ast
import os
import pathlib
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
ROOT = pathlib.Path(__file__).resolve().parents[1]


def _pump(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.005)


class FinishedWiringTests(unittest.TestCase):
    """Static guarantee about how main_window connects the worker signal."""

    def test_finished_is_connected_to_a_named_method(self):
        source = (ROOT / "src" / "ui" / "main_window.py").read_text(encoding="utf-8")
        tree = ast.parse(source)

        connected_to_lambda = []
        connected_targets = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if getattr(func, "attr", None) != "connect":
                continue
            # looking for  <something>.finished.connect(<target>)
            owner = func.value
            if getattr(owner, "attr", None) != "finished":
                continue
            if not node.args:
                continue
            target = node.args[0]
            if isinstance(target, ast.Lambda):
                connected_to_lambda.append(ast.dump(target)[:120])
            else:
                connected_targets.append(getattr(target, "attr", None) or "?")

        self.assertEqual(
            connected_to_lambda, [],
            "a lambda connected to .finished runs on the worker thread and freezes the UI",
        )
        self.assertIn(
            "_on_worker_finished", connected_targets,
            "finished must bind to MainWindow._on_worker_finished",
        )

    def test_window_persists_the_action_for_the_slot(self):
        source = (ROOT / "src" / "ui" / "main_window.py").read_text(encoding="utf-8")
        self.assertIn("self._job_action=action", source)
        self.assertIn("def _on_worker_finished(self,result)", source)


class EmittingThread(QObject):
    """Minimal stand-in with the same signal/thread shape as PipelineWorker."""

    finished = Signal(object)

    def run(self):
        self.finished.emit("payload")


class Receiver(QObject):
    """Same shape as MainWindow: a named method, not a lambda."""

    def __init__(self):
        super().__init__()
        self.calls = []

    def on_worker_finished(self, result):
        self.calls.append((QThread.currentThread(), result))


class ThreadAffinityTests(unittest.TestCase):
    def test_named_slot_runs_on_the_receiver_thread(self):
        receiver = Receiver()
        worker = EmittingThread()
        thread = QThread()
        worker.moveToThread(thread)
        worker.finished.connect(receiver.on_worker_finished)
        thread.started.connect(worker.run)

        thread.start()
        _pump(3.0)
        thread.quit()
        thread.wait(3000)

        self.assertEqual(len(receiver.calls), 1, "the slot never ran")
        ran_on, payload = receiver.calls[0]
        self.assertEqual(payload, "payload")
        self.assertIs(
            ran_on, APP.thread(),
            "slot executed on the worker thread; widget access there freezes the UI",
        )


if __name__ == "__main__":
    unittest.main()
