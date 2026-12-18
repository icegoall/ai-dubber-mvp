"""Wave 1a: atomic writes, preset folders/export/import, session guard, close/recovery wiring."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QMessageBox

import src.ui.main_window as ui
from src import atomic_io, session_guard
from src.project_store import (PresetError, clean_part, create_preset_folder, delete_preset, delete_preset_folder,
                               export_preset, import_preset, list_preset_folders, list_presets, load_preset,
                               move_preset, save_preset)
from src.session_guard import CRASHED, CLEAN, RUNNING_ELSEWHERE, SessionGuard
from src.timeline import new_segment, save_timeline
from src.ui.preset_dialog import PresetManagerDialog

APP = QApplication.instance() or QApplication([])
PRESET = {"mix_config": {"bgm_volume": 0.5}, "subtitle_style": {"font_size": 40}, "default_voice": "F"}


class AtomicIoTests(unittest.TestCase):
    def test_write_replaces_and_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "sub" / "a.json"
            atomic_io.atomic_write_json(target, {"k": "សួស្តី"})
            atomic_io.atomic_write_json(target, {"k": 2})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"k": 2})
            self.assertEqual([p.name for p in target.parent.iterdir()], ["a.json"])

    def test_unserializable_data_leaves_the_old_file_intact(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "a.json"
            atomic_io.atomic_write_json(target, {"ok": True})
            with self.assertRaises(TypeError):
                atomic_io.atomic_write_json(target, {"bad": object()})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True})
            self.assertEqual([p.name for p in Path(td).iterdir()], ["a.json"])

    def test_failed_swap_keeps_old_content_and_cleans_the_temp_file(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "a.json"
            atomic_io.atomic_write_json(target, {"v": 1})
            with mock.patch("os.replace", side_effect=PermissionError("locked")), mock.patch("time.sleep"):
                with self.assertRaises(PermissionError):
                    atomic_io.atomic_write_json(target, {"v": 2})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"v": 1})
            self.assertEqual([p.name for p in Path(td).iterdir()], ["a.json"])

    def test_swap_is_retried_when_windows_holds_the_file_briefly(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "a.json"
            real = os.replace
            calls = {"n": 0}

            def flaky(src, dst):
                calls["n"] += 1
                if calls["n"] < 3:
                    raise PermissionError("busy")
                return real(src, dst)

            with mock.patch("os.replace", side_effect=flaky), mock.patch("time.sleep"):
                atomic_io.atomic_write_json(target, {"v": 3})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"v": 3})
            self.assertEqual(calls["n"], 3)


class PresetStoreTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name) / "presets"

    def test_unsafe_names_are_rejected_and_nothing_is_written_outside(self):
        for bad in ("../evil", "a/b/c", "..", "con", "NUL", "x?y", "tab\tname", "trailing.", "", "   ", "a" * 81):
            with self.subTest(name=bad):
                with self.assertRaises(PresetError):
                    save_preset(bad, PRESET, self.root)
        self.assertFalse((Path(self.td.name) / "evil.json").exists())
        self.assertEqual(list_presets(self.root), [])

    def test_khmer_and_spaces_in_names_are_allowed(self):
        save_preset("ភាគ ទី១", PRESET, self.root)
        create_preset_folder("Drama A", self.root)
        save_preset("Drama A/ep 1", PRESET, self.root)
        self.assertEqual(load_preset("ភាគ ទី១", self.root), PRESET)
        self.assertEqual(list_presets(self.root), sorted(["Drama A/ep 1", "ភាគ ទី១"], key=str.lower))

    def test_folder_listing_move_and_collision(self):
        save_preset("one", PRESET, self.root)
        save_preset("two", PRESET, self.root)
        create_preset_folder("Series A", self.root)
        self.assertEqual(move_preset("one", "Series A", self.root), "Series A/one")
        self.assertEqual(list_presets(self.root), ["Series A/one", "two"])
        save_preset("one", PRESET, self.root)
        with self.assertRaises(PresetError):
            move_preset("one", "Series A", self.root)           # would overwrite
        self.assertEqual(sorted(list_presets(self.root)), ["Series A/one", "one", "two"])
        delete_preset("one", self.root)
        self.assertEqual(move_preset("Series A/one", "", self.root), "one")       # back to the top level
        self.assertEqual(list_presets(self.root), ["one", "two"])
        move_preset("one", "Series A", self.root)
        with self.assertRaises(PresetError):
            delete_preset_folder("Series A", self.root)         # not empty
        delete_preset("Series A/one", self.root)
        delete_preset_folder("Series A", self.root)
        self.assertEqual(list_preset_folders(self.root), [])

    def test_export_import_round_trip_and_unique_names(self):
        save_preset("episode", {**PRESET, "tts_engine": "edge-tts"}, self.root)
        (Path(self.td.name) / "share").mkdir()
        dest = export_preset("episode", Path(self.td.name) / "share" / "episode", self.root)
        self.assertEqual(dest.suffix, ".dd")
        raw = json.loads(dest.read_text(encoding="utf-8"))
        self.assertEqual((raw["format"], raw["version"], raw["name"]), ("ai-dubber-preset", 1, "episode"))
        other = Path(self.td.name) / "other"
        self.assertEqual(import_preset(dest, other), ("episode", []))
        self.assertEqual(import_preset(dest, other)[0], "episode (2)")     # never overwrites
        self.assertEqual(load_preset("episode", other)["default_voice"], "F")

    def test_import_filters_unknown_keys_and_rejects_bad_files(self):
        crafted = Path(self.td.name) / "crafted.json"
        crafted.write_text(json.dumps({"format": "ai-dubber-preset", "version": 1, "name": "../../bad",
                                       "preset": {**PRESET, "video_path": "C:/secret", "timeline": [1]}}), encoding="utf-8")
        name, ignored = import_preset(crafted, self.root)
        self.assertNotIn("/", name)                                  # slashes in the file's own name cannot make folders
        saved = self.root / f"{name}.json"
        self.assertTrue(saved.is_file())
        self.assertIn(self.root.resolve(), saved.resolve().parents)  # lands inside the presets folder
        self.assertEqual(sorted(p.name for p in self.root.parent.iterdir()), ["crafted.json", "presets"])   # nothing escaped
        self.assertEqual(ignored, ["timeline", "video_path"])
        self.assertNotIn("video_path", load_preset(name, self.root))
        for text, why in (("not json", "invalid"), ("[1,2]", "list"), ("{}", "empty"),
                          (json.dumps({"format": "ai-dubber-preset", "version": 99, "preset": PRESET}), "newer")):
            with self.subTest(why=why):
                path = Path(self.td.name) / f"{why}.dd"
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(PresetError):
                    import_preset(path, self.root)
        big = Path(self.td.name) / "big.dd"
        big.write_bytes(b" " * 1_000_001)
        with self.assertRaises(PresetError):
            import_preset(big, self.root)

    def test_clean_part(self):
        self.assertEqual(clean_part("  ok name "), "ok name")


class SessionGuardTests(unittest.TestCase):
    def test_clean_start_then_release_removes_the_lock(self):
        with tempfile.TemporaryDirectory() as td:
            guard = SessionGuard(Path(td) / "session.lock")
            self.assertEqual(guard.acquire(), CLEAN)
            self.assertTrue((Path(td) / "session.lock").exists())
            guard.release()
            self.assertFalse((Path(td) / "session.lock").exists())

    def test_leftover_lock_from_a_dead_process_is_a_crash(self):
        with tempfile.TemporaryDirectory() as td:
            dead = subprocess.Popen([sys.executable, "-c", "pass"])
            dead.wait()
            lock = Path(td) / "session.lock"
            lock.write_text(json.dumps({"pid": dead.pid, "token": None}), encoding="utf-8")
            self.assertEqual(SessionGuard(lock).acquire(), CRASHED)

    def test_a_live_other_process_blocks_a_second_window(self):
        with tempfile.TemporaryDirectory() as td:
            other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
            self.addCleanup(other.wait); self.addCleanup(other.kill)
            lock = Path(td) / "session.lock"
            lock.write_text(json.dumps({"pid": other.pid, "token": session_guard.process_start_token(other.pid)}), encoding="utf-8")
            guard = SessionGuard(lock)
            self.assertEqual(guard.acquire(), RUNNING_ELSEWHERE)
            guard.release()                                   # must not delete the other window's lock
            self.assertTrue(lock.exists())

    def test_a_reused_pid_with_a_different_start_time_is_a_crash(self):
        with tempfile.TemporaryDirectory() as td:
            lock = Path(td) / "session.lock"
            other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
            self.addCleanup(other.wait); self.addCleanup(other.kill)
            real_token = session_guard.process_start_token(other.pid)
            self.assertIsNotNone(real_token)
            lock.write_text(json.dumps({"pid": other.pid, "token": real_token + 12345}), encoding="utf-8")
            self.assertEqual(SessionGuard(lock).acquire(), CRASHED)

    def test_corrupt_lock_file_counts_as_a_crash_not_an_exception(self):
        with tempfile.TemporaryDirectory() as td:
            lock = Path(td) / "session.lock"
            lock.write_text("{{{", encoding="utf-8")
            self.assertEqual(SessionGuard(lock).acquire(), CRASHED)


class WindowSessionTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        (self.root / "temp").mkdir()
        (self.root / "config").mkdir()
        self.rows = []
        for i in range(1, 4):
            seg = new_segment(i, i * 1000, i * 1000 + 800, "M", f"source {i}")
            seg["target_text"] = "សួស្តី"
            self.rows.append(seg)
        old = (ui.ROOT, ui.TIMELINE, ui.AUTOSAVE, ui.settings_path)
        ui.ROOT, ui.TIMELINE, ui.AUTOSAVE = self.root, self.root / "temp" / "timeline.json", self.root / "temp" / "autosave.dubproj.json"
        ui.settings_path = lambda: self.root / "config" / "settings.json"
        self.addCleanup(lambda: [setattr(ui, n, v) for n, v in zip(("ROOT", "TIMELINE", "AUTOSAVE", "settings_path"), old)])
        # A real modal box would wait for a click forever, so a regression would hang the suite instead of
        # failing it. Default every box to "No"/"OK"; tests that care patch it again and assert on the calls.
        for name, answer in (("question", QMessageBox.No), ("critical", QMessageBox.Ok),
                             ("warning", QMessageBox.Ok), ("information", QMessageBox.Ok)):
            patcher = mock.patch.object(QMessageBox, name, return_value=answer)
            patcher.start()
            self.addCleanup(patcher.stop)

    def window(self, lock_pid=None, lock_token=None):
        lock = self.root / "temp" / "session.lock"
        if lock_pid is not None:
            lock.write_text(json.dumps({"pid": lock_pid, "token": lock_token}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "windows"}):
            win = ui.MainWindow()
        self.addCleanup(self._dispose, win)
        return win

    @staticmethod
    def _dispose(win):
        """Close, release the media player and let Qt delete the window before the interpreter exits."""
        win.close()
        win.player.stop()
        win.player.setSource(QUrl())
        win.deleteLater()
        APP.processEvents()

    def write_autosave(self, rows=None):
        ui.save_project(ui.AUTOSAVE, {"video_path": "", "timeline": rows or self.rows, "output_name": "r.mp4",
                                      "output_folder": "D:/exports/series-a"})

    def test_crash_prompts_and_yes_restores_everything(self):
        self.write_autosave()
        dead = subprocess.Popen([sys.executable, "-c", "pass"]); dead.wait()
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as ask:
            win = self.window(dead.pid)
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(len(win.segments), 3)
        self.assertEqual(win.output_folder.text(), "D:/exports/series-a")

    def test_crash_prompt_no_keeps_the_backup_under_a_new_name_and_starts_empty(self):
        self.write_autosave()
        dead = subprocess.Popen([sys.executable, "-c", "pass"]); dead.wait()
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            win = self.window(dead.pid)
        self.assertEqual(win.segments, [])
        self.assertFalse(ui.AUTOSAVE.exists())
        self.assertEqual(len(list(ui.AUTOSAVE.parent.glob("autosave_discarded_*.dubproj.json"))), 1)

    def test_clean_exit_restores_without_asking(self):
        self.write_autosave()
        with mock.patch.object(QMessageBox, "question") as ask:
            win = self.window()
        ask.assert_not_called()
        self.assertEqual(len(win.segments), 3)

    def test_second_window_is_blocked_and_never_touches_the_first_windows_files(self):
        self.write_autosave()
        before = ui.AUTOSAVE.read_bytes()
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(other.wait); self.addCleanup(other.kill)
        with mock.patch.object(QMessageBox, "critical") as warn:
            win = self.window(other.pid, session_guard.process_start_token(other.pid))
            win.close()
        warn.assert_called_once()
        self.assertEqual(win.segments, [])
        self.assertEqual(ui.AUTOSAVE.read_bytes(), before)
        self.assertTrue((self.root / "temp" / "session.lock").exists())

    def test_close_writes_the_final_backup_and_removes_the_lock(self):
        win = self.window()
        win.segments = [dict(r) for r in self.rows]
        self.assertTrue((self.root / "temp" / "session.lock").exists())
        win.close()
        self.assertFalse((self.root / "temp" / "session.lock").exists())
        self.assertEqual(len(json.loads(ui.AUTOSAVE.read_text(encoding="utf-8"))["timeline"]), 3)

    def test_close_asks_when_a_job_is_running_and_no_keeps_the_window(self):
        win = self.window()
        win.worker_handle = mock.Mock()
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            self.assertFalse(win.close())
        self.assertTrue((self.root / "temp" / "session.lock").exists())
        win.worker_handle = None

    def test_export_folder_drives_the_render_path_and_round_trips_in_the_project(self):
        win = self.window()
        win.output_folder.setText("")
        self.assertEqual(win.output_path(), self.root / "output" / "dubbed.mp4")
        win.output_folder.setText("exports")
        win.output_name.setText("../sneaky/ep1.mp4")
        self.assertEqual(win.output_path(), self.root / "exports" / "ep1.mp4")
        win.output_folder.setText(str(self.root / "abs"))
        self.assertEqual(win.output_path(), self.root / "abs" / "ep1.mp4")
        self.assertEqual(win._project_data()["output_folder"], str(self.root / "abs"))

    def test_presets_save_apply_in_folders_and_delete_through_the_window(self):
        win = self.window()
        win.output_folder.setText("D:/exports/a")
        self.assertTrue(win.save_preset_as("Drama A/base"))
        with mock.patch.object(QMessageBox, "warning") as warn:       # a real modal box would block the test run
            self.assertFalse(win.save_preset_as("../escape"))
        warn.assert_called_once()
        self.assertEqual(list_presets(self.root / "presets"), ["Drama A/base"])
        self.assertEqual(load_preset("Drama A/base", self.root / "presets")["output_folder"], "D:/exports/a")
        win.output_folder.setText("")
        win.presets.setCurrentText("Drama A/base")
        win.apply_selected_preset()
        self.assertEqual(win.output_folder.text(), "D:/exports/a")
        win.delete_selected_preset()
        self.assertEqual(list_presets(self.root / "presets"), [])


class PresetDialogTests(unittest.TestCase):
    def test_every_button_operation_works_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "presets"
            save_preset("alpha", PRESET, root)
            with mock.patch.object(QMessageBox, "warning") as warn, mock.patch.object(QMessageBox, "information"):
                dlg = PresetManagerDialog(None, root)
                self.assertEqual(dlg.do_new_folder("Series A"), "Series A")
                self.assertIsNone(dlg.do_new_folder("bad/name"))
                self.assertEqual(dlg.do_move("alpha", "Series A"), "Series A/alpha")
                exported = dlg.do_export("Series A/alpha", Path(td) / "alpha")
                self.assertEqual(exported.suffix, ".dd")
                self.assertEqual(dlg.do_import(exported, "Series A"), "Series A/alpha (2)")   # never overwrites
                self.assertEqual(list_presets(root), ["Series A/alpha", "Series A/alpha (2)"])
                self.assertEqual(dlg.tree.topLevelItemCount(), 1)                    # the folder
                self.assertEqual(dlg.tree.topLevelItem(0).childCount(), 2)           # both presets are shown inside it
                self.assertTrue(dlg.do_delete("Series A/alpha"))
                self.assertFalse(dlg.do_delete_folder("Series A"))                   # still holds "alpha (2)"
                self.assertTrue(dlg.do_delete("Series A/alpha (2)"))
                self.assertTrue(dlg.do_delete_folder("Series A"))
                self.assertEqual(list_presets(root), [])
                self.assertEqual(list_preset_folders(root), [])
                self.assertEqual(warn.call_count, 2)          # bad folder name + non-empty folder, nothing else
                dlg.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
