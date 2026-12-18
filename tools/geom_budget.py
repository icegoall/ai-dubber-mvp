"""Find which widget forces the 1136 px window minimum, and test the scroll-area fix.

Reports each tab page's minimum height demand, then simulates wrapping every tab page in a
QScrollArea to see whether the window minimum drops enough for the table to regain real height.
"""
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

OUT = Path(r"D:\QuartusWork\_fixA\tools\budget.txt")
lines = []


def emit(text=""):
    lines.append(str(text))
    try:
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea  # noqa: E402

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
for _ in range(30):
    app.processEvents()

emit("=== baseline (as shipped) ===")
emit(f"window            {win.width()}x{win.height()}   minHint h={win.minimumSizeHint().height()}")
emit(f"table             h={win.table.height()}  minHint h={win.table.minimumSizeHint().height()}")
emit(f"rows              {win.table.rowCount()}")
emit("")
emit("=== minimum height demand per part ===")
for label, w in (("toolbar/pipeline", win.pipeline_scroll),
                 ("tabs (right panel)", win.tabs),
                 ("tools_row scroll", win.tools_scroll),
                 ("table", win.table),
                 ("video_canvas", win.video_canvas)):
    emit(f"  {label:22s} h={w.height():4d}  minHint h={w.minimumSizeHint().height():4d}")
emit("")
emit("=== each tab page minimum height ===")
for i in range(win.tabs.count()):
    page = win.tabs.widget(i)
    emit(f"  tab {i} '{win.tabs.tabText(i)}': page minHint h={page.minimumSizeHint().height()}"
         f"  layout min h={page.layout().minimumSize().height()}")
emit("")

# Simulate wrapping each page in a scroll area, the standard fix for over-tall tab pages.
emit("=== simulation: every tab page wrapped in a QScrollArea ===")
try:
    from PySide6.QtWidgets import QWidget  # noqa: E402

    for i in range(win.tabs.count()):
        page = win.tabs.widget(i)
        title = win.tabs.tabText(i)
        inner = QWidget()
        inner_layout = page.layout()
        # Move the page's children into a fresh inner widget by re-parenting the layout.
        holder = QWidget()
        holder.setLayout(inner_layout)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        win.tabs.removeTab(i)
        win.tabs.insertTab(i, scroll, title)
    for _ in range(30):
        app.processEvents()
    win.resize(1920, 1111)
    for _ in range(30):
        app.processEvents()
    emit(f"window            {win.width()}x{win.height()}   minHint h={win.minimumSizeHint().height()}")
    emit(f"table             h={win.table.height()}  minHint h={win.table.minimumSizeHint().height()}")
    emit(f"tabs              h={win.tabs.height()}  minHint h={win.tabs.minimumSizeHint().height()}")
    for i in range(win.tabs.count()):
        w = win.tabs.widget(i)
        emit(f"  tab {i} '{win.tabs.tabText(i)}' minHint h={w.minimumSizeHint().height()}")
except BaseException as exc:  # noqa: BLE001
    emit("SIMULATION RAISED: " + repr(exc))
    emit(traceback.format_exc())

emit("DONE")
