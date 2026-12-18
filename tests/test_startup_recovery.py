"""Startup recovery must never replace a fresher temp/timeline.json with the autosave's older copy."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import src.ui.main_window as ui
from src.timeline import load_timeline, new_segment, save_timeline

APP = QApplication.instance() or QApplication([])
KHMER = "សួស្តី"


def rows(count):
    out = []
    for i in range(1, count + 1):
        seg = new_segment(i, i * 1000, i * 1000 + 800, "M", f"source {i}")
        seg["target_text"] = KHMER
        out.append(seg)
    return out


class StartupRecoveryTests(unittest.TestCase):
    def build_window(self, root, timeline_rows, autosave_rows):
        (root / "temp").mkdir(parents=True)
        (root / "config").mkdir()
        if timeline_rows is not None:
            save_timeline(timeline_rows, root / "temp" / "timeline.json")
        autosave = {"video_path": "", "timeline": autosave_rows, "output_name": "recovered.mp4", "max_tts_speed": 1.25}
        (root / "temp" / "autosave.dubproj.json").write_text(json.dumps(autosave, ensure_ascii=False), encoding="utf-8")
        old = (ui.ROOT, ui.TIMELINE, ui.AUTOSAVE, ui.settings_path)
        ui.ROOT, ui.TIMELINE, ui.AUTOSAVE = root, root / "temp" / "timeline.json", root / "temp" / "autosave.dubproj.json"
        ui.settings_path = lambda: root / "config" / "settings.json"
        self.addCleanup(lambda: setattr(ui, "ROOT", old[0]) or setattr(ui, "TIMELINE", old[1])
                        or setattr(ui, "AUTOSAVE", old[2]) or setattr(ui, "settings_path", old[3]))
        # Recovery is skipped on the offscreen platform; the platform plugin is already loaded, so only this check changes.
        with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "windows"}):
            window = ui.MainWindow()
        self.addCleanup(window.close)
        return window

    def test_a_fresher_timeline_survives_startup_and_settings_are_still_recovered(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fresh = rows(5)
            window = self.build_window(root, fresh, rows(2))
            self.assertEqual(len(window.segments), 5)
            self.assertEqual(load_timeline(root / "temp" / "timeline.json"), fresh)
            self.assertEqual(window.output_name.text(), "recovered.mp4")
            self.assertAlmostEqual(window.max_tts_speed.value(), 1.25)

    def test_the_autosave_timeline_is_used_when_no_timeline_file_exists(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            window = self.build_window(root, None, rows(2))
            self.assertEqual(len(window.segments), 2)
            self.assertEqual(len(load_timeline(root / "temp" / "timeline.json")), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
