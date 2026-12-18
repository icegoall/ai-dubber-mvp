"""Step-marked probe: find where MainWindow construction ends the process."""
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

OUT = Path(r"D:\QuartusWork\_fixA\tools\steps.txt")
lines = []


def emit(text=""):
    lines.append(str(text))
    try:
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


emit("step 1: imports")
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.exec = lambda self, *a, **k: QMessageBox.No

emit("step 2: QApplication")
app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
emit("step 3: import MainWindow")
from src.ui.main_window import MainWindow  # noqa: E402

emit("step 4: construct")
try:
    win = MainWindow()
except BaseException as exc:  # noqa: BLE001
    emit("CONSTRUCTION RAISED: " + repr(exc))
    emit(traceback.format_exc())
    emit("EXIT CODE WOULD BE 3")
    sys.exit(3)
emit("step 5: constructed")
emit(f"  rows={win.table.rowCount()} segments={len(win.segments)}")
emit(f"  table h={win.table.height()} min={win.table.minimumHeight()}")
emit("step 6: resize+show")
win.resize(1920, 1111)
win.show()
for _ in range(30):
    app.processEvents()
emit("step 7: after events")
emit(f"  table h={win.table.height()} w={win.table.width()}")
emit(f"  table minHint={win.table.minimumSizeHint().height()}")
emit(f"  window {win.width()}x{win.height()}")
emit(f"  window minHint h={win.minimumSizeHint().height()}")
emit(f"  rows={win.table.rowCount()}")
emit("DONE")
