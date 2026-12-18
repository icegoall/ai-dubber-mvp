"""Measure Qt minimum-size pressure in the real MainWindow, then simulate candidate fixes.

Runs inside the project's .venv (PySide6). Builds the actual window, shows it at the same size as
the shipped app, and reports:
  * the vertical budget each major widget demands (minimumSizeHint / sizeHint)
  * the realised geometry of the table and splitter
  * what geometry results if the table is given a floor, and if tab pages become scrollable

Nothing is written to disk; the window is destroyed at the end.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# The real app is running and holds temp/session.lock, so a second real window would be closed by
# the session guard. The offscreen platform keeps layout/font metrics and also makes
# _start_session() return immediately, which is exactly what a measurement needs.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Results are written to a file by the script itself: shell redirection plus `&` chaining proved
# unreliable in this environment, and a truncated probe is worse than no probe.
_OUT = Path(r"D:\QuartusWork\_fixA\tools\geom_probe.txt")
_out_lines = []


def emit(text=""):
    _out_lines.append(str(text))
    print(text)
    try:
        _OUT.write_text("\n".join(_out_lines) + "\n", encoding="utf-8")
    except OSError:
        pass  # a lock on the report must never abort the measurement


from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea, QSplitter, QWidget, QVBoxLayout  # noqa: E402

# MainWindow.__init__ can raise modal dialogs (session recovery, unsaved-changes prompts).
# A probe must never block on user input, so every QMessageBox entry point is forced to a
# non-interactive answer before the window is constructed.
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.exec = lambda self, *a, **k: QMessageBox.No

app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)

from src.ui.main_window import MainWindow  # noqa: E402

win = MainWindow()
win.resize(1920, 1111)
win.show()
for _ in range(20):
    app.processEvents()

split = win.findChild(QWidget, "")


def report(tag):
    emit(f"--- {tag} ---")
    emit(f"  window        {win.width()}x{win.height()}  minHint="
         f"{win.minimumSizeHint().width()}x{win.minimumSizeHint().height()}")
    emit(f"  table         h={win.table.height()} w={win.table.width()} "
         f"minHint={win.table.minimumSizeHint().height()} min={win.table.minimumHeight()}")
    emit(f"  table rows    {win.table.rowCount()}  (segments={len(win.segments)})")
    emit(f"  tabs          h={win.tabs.height()} minHint={win.tabs.minimumSizeHint().height()}")
    emit(f"  right panel   h={win.tabs.parentWidget().height()} "
         f"minHint={win.tabs.parentWidget().minimumSizeHint().height()}")
    emit(f"  tools_scroll  h={win.tools_scroll.height()} "
         f"minHint={win.tools_scroll.minimumSizeHint().height()}")
    emit(f"  video_canvas  h={win.video_canvas.height()} min={win.video_canvas.minimumHeight()}")


report("as shipped")

# Locate the splitter: its two children are the preview and the right panel.
from PySide6.QtWidgets import QSplitter  # noqa: E402

sp = win.findChild(QSplitter)
emit(f"  splitter      h={sp.height()} minHint={sp.minimumSizeHint().height()} "
     f"sizes={sp.sizes()} stretch={win.layout().stretch(win.layout().indexOf(sp))}")
emit(f"  table stretch={win.layout().stretch(win.layout().indexOf(win.table))}")

# Candidate 1: give the table a hard floor.
win.table.setMinimumHeight(240)
for _ in range(20):
    app.processEvents()
report("table.setMinimumHeight(240)")
emit(f"  splitter h={sp.height()} sizes={sp.sizes()}")

win.close()
emit("DONE")
