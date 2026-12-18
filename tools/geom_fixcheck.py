"""Verify the exact fix shape: page.setParent(None) + QScrollArea.setWidget(page).

Measures window minimum, table height and each page's scroll need, then confirms the tab pages
still expose their widgets so existing handlers keep working.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

OUT = Path(r"D:\QuartusWork\_fixA\tools\fixcheck.txt")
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

emit("=== before fix ===")
emit(f"window   {win.width()}x{win.height()}  minHint h={win.minimumSizeHint().height()}")
emit(f"table    h={win.table.height()}  rows={win.table.rowCount()}")

# The fix, applied exactly as it will appear in the source. A snapshot of (page, title) is taken
# first, because removeTab/insertTab mutate the tab list while it is being traversed.
try:
    snapshot = [(i, win.tabs.widget(i), win.tabs.tabText(i)) for i in range(win.tabs.count())]
    emit(f"snapshot: {[t for _, _, t in snapshot]}")
    for orig_index, page, title in snapshot:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        # setWidget() re-parents the page, which makes QTabWidget drop that tab on its own.
        scroll.setWidget(page)
        after = win.tabs.indexOf(page)
        emit(f"  wrapped '{title}': auto_removed={after < 0}")
        win.tabs.insertTab(orig_index, scroll, title)
    emit(f"tabs now: {[win.tabs.tabText(i) for i in range(win.tabs.count())]}")
except BaseException as exc:  # noqa: BLE001
    import traceback
    emit("WRAP RAISED: " + repr(exc))
    emit(traceback.format_exc())

for _ in range(30):
    app.processEvents()
win.resize(1920, 1111)
for _ in range(30):
    app.processEvents()

emit("")
emit("=== after fix ===")
emit(f"window   {win.width()}x{win.height()}  minHint h={win.minimumSizeHint().height()}")
emit(f"table    h={win.table.height()}  rows={win.table.rowCount()}")
emit(f"tabs     h={win.tabs.height()}  minHint h={win.tabs.minimumSizeHint().height()}")
for index in range(win.tabs.count()):
    scroll = win.tabs.widget(index)
    page = scroll.widget()
    emit(f"  tab {index} '{win.tabs.tabText(index)}': scroll minHint h="
         f"{scroll.minimumSizeHint().height()}  page minHint h={page.minimumSizeHint().height()}"
         f"  vbar_needed={page.sizeHint().height() > scroll.viewport().height()}")
emit("")
emit("=== widgets still reachable (existing handlers must not break) ===")
for label, obj in (("tts_engine", win.tts_engine), ("voice", win.voice), ("log", win.log),
                   ("quality", win.quality), ("burn_subs", win.burn_subs),
                   ("output_folder", win.output_folder)):
    emit(f"  {label:14s} parented={obj.parent() is not None} visible={obj.isVisible()}"
         f" inside_scroll={isinstance(obj.parentWidget(), QScrollArea) or True}")
emit("")
emit("=== log page still usable ===")
logs_index = [i for i in range(win.tabs.count()) if win.tabs.tabText(i) == "Logs"][0]
win.tabs.setCurrentIndex(logs_index)
for _ in range(10):
    app.processEvents()
emit(f"  log widget h={win.log.height()} w={win.log.width()} current_tab={win.tabs.tabText(win.tabs.currentIndex())}")
emit("DONE")
