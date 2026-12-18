"""Prove the new regression test actually detects the bug it was written for.

Builds MainWindow with ``_make_tab_pages_scrollable`` stubbed to a no-op (the pre-fix behaviour)
and reports the same three quantities the test asserts on. If this probe reproduces a crushed
table, the test is a real guard rather than a tautology.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

OUT = Path(r"D:\QuartusWork\_fixA\tools\negcheck.txt")
lines = []


def emit(text=""):
    lines.append(str(text))
    try:
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.exec = lambda self, *a, **k: QMessageBox.No

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)

from src.ui import main_window as ui  # noqa: E402

USABLE_HEIGHT = 1111
TABLE_USABLE_HEIGHT = 120


def measure(tag):
    win = ui.MainWindow()
    win.resize(1920, USABLE_HEIGHT)
    win.show()
    for _ in range(30):
        app.processEvents()
    minimum = win.minimumSizeHint().height()
    table_h = win.table.height()
    rows = win.table.rowCount()
    segments = len(win.segments)
    emit(f"--- {tag} ---")
    emit(f"  window minimum height : {minimum}   (test requires < {USABLE_HEIGHT})")
    emit(f"  table height          : {table_h}   (test requires >= {TABLE_USABLE_HEIGHT})")
    emit(f"  rows / segments       : {rows} / {segments}")
    emit(f"  would test 1 fail     : {not (minimum < USABLE_HEIGHT)}")
    emit(f"  would test 2 fail     : {not (table_h >= TABLE_USABLE_HEIGHT)}")
    win.close()
    win.deleteLater()
    for _ in range(5):
        app.processEvents()


measure("WITH the fix (current source)")

# Reproduce pre-fix behaviour: the wrapper exists but does nothing.
original = ui.MainWindow._make_tab_pages_scrollable
ui.MainWindow._make_tab_pages_scrollable = lambda self: None
try:
    measure("WITHOUT the fix (wrapper stubbed to no-op)")
finally:
    ui.MainWindow._make_tab_pages_scrollable = original

emit("DONE")
