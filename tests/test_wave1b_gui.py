"""Wave 1b: tabs keep their own folder and rows, settings search, real low-spec behaviour."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QListWidget, QLineEdit

import src.ui.main_window as ui
from src.app_settings import AppSettings, load_settings, save_settings
from src.settings_search import SettingEntry, search_settings
from src.timeline import load_timeline, new_segment, save_timeline

APP = QApplication.instance() or QApplication([])
KHMER = "សួស្តី"


def rows(count):
    return [new_segment(i, i * 1000, i * 1000 + 800, "M", f"source {i}") for i in range(1, count + 1)]


class Wave1bGuiTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "temp").mkdir()
        (self.root / "config").mkdir()
        (self.root / "presets").mkdir()
        self.old = (ui.ROOT, ui.TIMELINE, ui.AUTOSAVE, ui.settings_path)
        ui.ROOT = self.root
        ui.TIMELINE = self.root / "temp" / "timeline.json"
        ui.AUTOSAVE = self.root / "temp" / "autosave.dubproj.json"
        ui.settings_path = lambda: self.root / "config" / "settings.json"
        save_timeline(rows(3), ui.TIMELINE)
        self.window = ui.MainWindow()
        self.addCleanup(self.window.close)

    def tearDown(self):
        ui.ROOT, ui.TIMELINE, ui.AUTOSAVE, ui.settings_path = self.old

    def _save_settings(self, **overrides):
        values = dict(gemini_api_key="k", gateway_url="https://example.test/v1beta",
                      translation_model="gemini-3.1-flash-lite", default_khmer_font="Leelawadee UI",
                      ffmpeg_path="", ffprobe_path="", low_spec_mode=False, autosave_enabled=True,
                      default_save_dir="")
        values.update(overrides)
        save_settings(AppSettings(**values), self.root / "config" / "settings.json")

    def test_a_second_tab_uses_its_own_folder_and_does_not_touch_the_first(self):
        self.assertEqual(len(self.window.segments), 3)
        first = self.window.tab_manager.current
        self.window.new_tab()
        self.assertEqual(self.window.workspace.rel, "temp/tabs/2")
        self.assertEqual(self.window.tab_manager.workspace(first).rel, "temp")
        self.window.tab_bar.setCurrentIndex(0)
        self.assertEqual(len(self.window.segments), 3)
        self.assertEqual(load_timeline(self.root / "temp" / "timeline.json"), rows(3))

    def test_the_worker_is_told_the_active_tab_workspace(self):
        self.window.new_tab()
        self.window.video_path = str(self.root / "clip.mp4")   # render needs a video, or a modal blocks
        captured = {}
        real = ui.WorkerHandle

        class Recorder:
            def __init__(self, action, **kwargs):
                captured.update(kwargs)
                self.worker = mock.Mock()
                self.thread = mock.Mock()

        with mock.patch.object(ui, "WorkerHandle", Recorder):
            self.window.start_job("render")
        self.assertEqual(captured["work_dir"], "temp/tabs/2")
        self.assertEqual(Path(captured["timeline_path"]), self.root / "temp" / "tabs" / "2" / "timeline.json")
        # The window's cleanup closes it; drop the fake job first so closeEvent does not raise a
        # modal "Job still running" box that no test event loop could answer.
        self.window.worker_handle = None

    def test_switching_tabs_keeps_undo_history_per_tab(self):
        self.window.undo()                      # history should stay empty: nothing was edited
        self.assertEqual(self.window._history, [])
        self.window.table.selectRow(0)          # split acts on the current row
        self.window.split_selected()
        self.assertEqual(len(self.window.segments), 4)
        self.window.new_tab()
        self.assertEqual(self.window._history, [])
        self.window.tab_bar.setCurrentIndex(0)
        self.assertEqual(len(self.window.segments), 4)
        self.assertEqual(len(self.window._history), 1)

    def test_blank_project_has_no_video_but_keeps_text_editing(self):
        tab = self.window.new_blank_tab()
        self.assertTrue(tab.blank)
        self.assertEqual(self.window.video_path, "")
        self.assertEqual(self.window.table.rowCount(), 0)
        self.window.add_row()
        self.assertEqual(len(self.window.segments), 1)
        self.assertEqual(self.window.video_path, "")

    def test_default_save_folder_is_editable_and_survives_a_settings_round_trip(self):
        self._save_settings(default_save_dir="C:/dubs")
        settings = load_settings(self.root / "config" / "settings.json")
        self.assertEqual(settings.default_save_dir, "C:/dubs")
        dialog = ui.SettingsDialog(self.window, settings, self.root / "config" / "settings.json")
        self.assertEqual(dialog.default_folder.text(), "C:/dubs")
        self.addCleanup(dialog.close)

    def test_low_spec_changes_real_behaviour_and_is_labelled_honestly(self):
        self._save_settings(low_spec_mode=True)
        window = ui.MainWindow()
        self.addCleanup(window.close)
        self.assertEqual(window.playback_timer.interval(), 500)
        self.assertIn("500 ms", window.low_spec_hint.text())
        self._save_settings(low_spec_mode=False)
        window.apply_settings(load_settings(self.root / "config" / "settings.json"))
        self.assertEqual(window.playback_timer.interval(), 250)


class SettingsSearchTests(unittest.TestCase):
    def setUp(self):
        self.entries = [
            SettingEntry("api_key", "API & General", "Gemini API Key", "gemini google translate token"),
            SettingEntry("font", "API & General", "Default Khmer Font", "khmer unicode typeface"),
            SettingEntry("low_spec", "API & General", "Low-Spec Smooth Mode", "slow pc performance"),
            SettingEntry("autosave", "API & General", "2-Minute Autosave", "backup crash recovery"),
            SettingEntry("default_folder", "API & General", "Default Save Folder", "projects where files go"),
            SettingEntry("logs", "Application Logs", "Application Logs", "log pane history"),
            SettingEntry("engines", "Hardware & Engines", "Hardware & Engines", "gpu vram torch demucs"),
        ]

    def test_search_matches_by_label_keyword_and_tab(self):
        self.assertEqual(search_settings(self.entries, "font")[0].key, "font")
        self.assertEqual(search_settings(self.entries, "crash")[0].key, "autosave")
        self.assertEqual(search_settings(self.entries, "hardware")[0].tab, "Hardware & Engines")
        self.assertEqual(search_settings(self.entries, "translate key")[0].key, "api_key")

    def test_search_is_empty_for_garbage_and_multi_word_requires_every_word(self):
        self.assertEqual(search_settings(self.entries, "zzzz"), [])
        self.assertEqual(search_settings(self.entries, "khmer autosave"), [])
        self.assertEqual(search_settings(self.entries, ""), [])

    def test_the_dialog_shows_results_and_jumps_to_the_tab(self):
        from src.ui.settings_dialog import SettingsDialog
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "temp").mkdir()
        (root / "config").mkdir()
        (root / "presets").mkdir()
        ui.ROOT = root
        self.addCleanup(setattr, ui, "ROOT", ui.ROOT)
        window = ui.MainWindow()
        self.addCleanup(window.close)
        dialog = SettingsDialog(window, AppSettings(gemini_api_key="k"), root / "config" / "settings.json")
        self.addCleanup(dialog.close)
        dialog.search_edit.setText("hardware")
        self.assertGreater(dialog.search_results.count(), 0)
        dialog.search_results.setCurrentRow(0)
        dialog.open_result(dialog.search_results.item(0))
        self.assertEqual(dialog.tabs.tabText(dialog.tabs.currentIndex()), "Hardware & Engines")


if __name__ == "__main__":
    unittest.main(verbosity=2)
