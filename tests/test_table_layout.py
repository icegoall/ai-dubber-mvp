"""Regression: a tall tab page must not shrink the subtitle table to a header-only strip.

The shipped window reported ``minimumSizeHint().height() == 1136`` because the tab pages demanded
up to 594 px each. On a 1200 px screen the usable height is ~1111 px, so Qt honoured the window
minimum and squeezed the only flexible widget, the subtitle table, down to its 70 px floor: the
table showed a header and no row, even though ``self.segments`` and ``self.table.rowCount()`` held
164-190 rows. The data was never missing; it had nowhere to draw.

``MainWindow._make_tab_pages_scrollable`` wraps each page in a QScrollArea, which caps a page's
minimum at its viewport height. The window minimum drops to 815 px and the table gets real height.

Geometry is checked on the real window, because that is the only place the bug is observable.
"""
from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QScrollArea, QWidget  # noqa: E402

APP = QApplication.instance() or QApplication([])

# A 1200 px screen leaves about this much height for the window once the taskbar and title bar are
# accounted for. The window minimum must stay below it, or the table is guaranteed to be crushed.
USABLE_HEIGHT = 1111
TABLE_USABLE_HEIGHT = 120  # header plus at least one 46 px row, with slack


class TabPageScrollTests(unittest.TestCase):
    def setUp(self):
        from src.ui import main_window as ui

        self.ui = ui
        self.window = ui.MainWindow()
        self.window.resize(1920, USABLE_HEIGHT)
        self.window.show()
        for _ in range(30):
            APP.processEvents()

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        for _ in range(5):
            APP.processEvents()

    def test_window_minimum_height_fits_a_1200px_screen(self):
        minimum = self.window.minimumSizeHint().height()
        self.assertLess(
            minimum, USABLE_HEIGHT,
            f"window minimum height {minimum} px does not fit a 1200 px screen ({USABLE_HEIGHT} px "
            "usable); Qt will crush the subtitle table instead of the window")

    def test_subtitle_table_keeps_drawable_height(self):
        height = self.window.table.height()
        self.assertGreaterEqual(
            height, TABLE_USABLE_HEIGHT,
            f"subtitle table rendered only {height} px tall, which is a header without a row")

    def test_table_row_count_matches_loaded_segments(self):
        self.assertEqual(
            self.window.table.rowCount(), len(self.window.segments),
            "table rows and loaded segments disagree, so the table is not showing the data it has")

    def test_every_tab_page_is_inside_a_scroll_area(self):
        tabs = self.window.tabs
        self.assertEqual(tabs.count(), 4, "expected the four standard tabs")
        titles = [tabs.tabText(index) for index in range(tabs.count())]
        self.assertEqual(
            titles, ["Audio & Voices", "Visuals & Subtitles", "Export", "Logs"],
            "tab order changed while wrapping pages in scroll areas")
        for index in range(tabs.count()):
            with self.subTest(tab=titles[index]):
                page = tabs.widget(index)
                self.assertIsInstance(page, QScrollArea)
                self.assertIsInstance(page.widget(), QWidget)
                self.assertTrue(page.widgetResizable())

    def test_tab_widgets_stay_reachable_for_existing_handlers(self):
        """The wrapper must not orphan the widgets that handlers and tests touch by name."""
        window = self.window
        for name in ("tts_engine", "voice", "log", "quality", "burn_subs", "output_folder",
                     "separation", "keep_vocals", "duck_strength"):
            with self.subTest(widget=name):
                widget = getattr(window, name)
                self.assertIsNotNone(widget.parent(), f"{name} lost its parent")
                # The widget must still belong to this window's tab pages, not to a discarded
                # wrapper, otherwise edits would be written to a detached object.
                self.assertIn(
                    widget, window.tabs.findChildren(type(widget)),
                    f"{name} is no longer inside the tab widget")

    def test_log_page_still_lays_out_its_text_edit(self):
        tabs = self.window.tabs
        logs_index = [i for i in range(tabs.count()) if tabs.tabText(i) == "Logs"][0]
        tabs.setCurrentIndex(logs_index)
        for _ in range(15):
            APP.processEvents()
        self.assertEqual(tabs.tabText(tabs.currentIndex()), "Logs")
        self.assertGreater(self.window.log.width(), 100, "log text edit collapsed horizontally")
        self.assertGreater(self.window.log.height(), 50, "log text edit collapsed vertically")


if __name__ == "__main__":
    unittest.main(verbosity=2)
