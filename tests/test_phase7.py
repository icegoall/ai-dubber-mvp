from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
import importlib.util
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import src.app_settings as app_settings
import src.ui.main_window as ui
from src.app_settings import AppSettings, load_settings, resolve_ffmpeg_binaries, save_settings
from src.diagnostics import collect_diagnostics, format_diagnostics_report
from src.ui.main_window import MainWindow
from src.ui.settings_dialog import SettingsDialog


APP = QApplication.instance() or QApplication([])
ROOT = Path(__file__).resolve().parents[1]


class Phase7Tests(unittest.TestCase):
    def test_source_and_frozen_root_resolution(self):
        self.assertEqual(app_settings.get_app_root(), ROOT)
        with tempfile.TemporaryDirectory() as temp:
            install = Path(temp) / "install"
            resource = Path(temp) / "_internal"
            with mock.patch.object(app_settings.sys, "frozen", True, create=True), \
                    mock.patch.object(app_settings.sys, "executable", str(install / "AIDubberStudio.exe")), \
                    mock.patch.object(app_settings.sys, "_MEIPASS", str(resource), create=True):
                self.assertEqual(app_settings.get_app_root(), (install / "AIDubberStudio.exe").resolve().parent)
                self.assertEqual(app_settings.get_resource_root(), resource)

    def test_settings_round_trip_env_fallback_and_ffmpeg_precedence(self):
        defaults = AppSettings()
        self.assertEqual(defaults.gateway_url, "https://generativelanguage.googleapis.com/v1beta")
        self.assertEqual(defaults.translation_model, "gemini-3.8-flash")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / "config" / "settings.json"
            settings = AppSettings(
                gemini_api_key="saved-key",
                translation_model="gemini-3.8-flash",
                default_khmer_font="Noto Sans Khmer",
                ffmpeg_path=str(root / "explicit" / "ffmpeg.exe"),
                ffprobe_path=str(root / "explicit" / "ffprobe.exe"),
                low_spec_mode=True,
                autosave_enabled=False,
            )
            Path(settings.ffmpeg_path).parent.mkdir()
            Path(settings.ffmpeg_path).write_bytes(b"ffmpeg")
            Path(settings.ffprobe_path).write_bytes(b"ffprobe")
            save_settings(settings, config)
            self.assertEqual(load_settings(config), settings)
            self.assertEqual(settings.rayu_api_key, "saved-key")
            settings.rayu_api_key = "alias-key"
            self.assertEqual(settings.gemini_api_key, "alias-key")
            settings.rayu_api_key = "saved-key"

            with mock.patch.object(app_settings, "get_app_root", return_value=root), mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
                (root / ".env").write_text("GEMINI_API_KEY=dotenv-key\n", encoding="utf-8")
                config.write_text(json.dumps({"rayu_api_key": "legacy-key", "gateway_url": app_settings.LEGACY_GATEWAY_URL, "translation_model": "deepseek-v4.1-flash"}), encoding="utf-8")
                migrated = load_settings(config)
                self.assertEqual(migrated.gemini_api_key, "legacy-key")
                self.assertEqual(migrated.gateway_url, app_settings.DEFAULT_GATEWAY_URL)
                self.assertEqual(migrated.translation_model, "gemini-3.8-flash")
                saved_config = json.loads(config.read_text(encoding="utf-8"))
                self.assertNotIn("rayu_api_key", saved_config)
                self.assertEqual(saved_config["gemini_api_key"], "legacy-key")

                config.write_text(json.dumps({"gemini_api_key": "", "gateway_url": app_settings.DEFAULT_GATEWAY_URL}), encoding="utf-8")
                self.assertEqual(load_settings(config).gemini_api_key, "dotenv-key")
                with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "environment-key"}):
                    self.assertEqual(load_settings(config).gemini_api_key, "environment-key")

                bundled = root / "bin"
                bundled.mkdir(exist_ok=True)
                suffix = ".exe" if os.name == "nt" else ""
                (bundled / ("ffmpeg" + suffix)).write_bytes(b"bundled ffmpeg")
                (bundled / ("ffprobe" + suffix)).write_bytes(b"bundled ffprobe")
                with mock.patch.object(app_settings.shutil, "which", side_effect=lambda name: f"PATH-{name}"):
                    explicit = resolve_ffmpeg_binaries(settings)
                    self.assertEqual(explicit, (str(Path(settings.ffmpeg_path).resolve()), str(Path(settings.ffprobe_path).resolve())))
                    bundled_result = resolve_ffmpeg_binaries(AppSettings())
                    self.assertTrue(Path(bundled_result[0]).samefile(bundled / ("ffmpeg" + suffix)))
                    self.assertTrue(Path(bundled_result[1]).samefile(bundled / ("ffprobe" + suffix)))
                    (bundled / ("ffmpeg" + suffix)).unlink()
                    (bundled / ("ffprobe" + suffix)).unlink()
                    self.assertEqual(resolve_ffmpeg_binaries(AppSettings()), ("PATH-ffmpeg", "PATH-ffprobe"))

    def test_diagnostics_and_report_have_required_fields(self):
        result = collect_diagnostics(AppSettings())
        self.assertGreaterEqual(result["cpu_cores"], 1)
        self.assertTrue("ram_gb" in result)
        self.assertTrue(result["ffmpeg"] and result["ffprobe"])
        self.assertIn(result["smart_tier"], ("High-Speed GPU", "Balanced", "Safe / Low-Spec PC"))
        self.assertIsInstance(result["recommendation"], dict)
        self.assertTrue(result["engines"])
        for engine in result["engines"]:
            self.assertTrue({"name", "installed", "install_hint", "purpose"}.issubset(engine))
        detector_modules = {
            "faster-whisper": ("faster_whisper",),
            "demucs": ("demucs",),
            "rapidocr": ("rapidocr", "rapidocr_onnxruntime"),
            "onnxruntime": ("onnxruntime",),
            "silero_vad_lite": ("silero_vad_lite",),
        }
        for engine in result["engines"]:
            if engine["name"] in detector_modules:
                expected = any(importlib.util.find_spec(name) is not None for name in detector_modules[engine["name"]])
                self.assertEqual(engine["installed"], expected, engine["name"])
        report = format_diagnostics_report(result)
        self.assertIn(result["smart_tier"], report)
        self.assertIn("FFmpeg", report)

    def test_main_window_is_lazy_and_toolbar_fits_laptop_width(self):
        probe = r'''
import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtMultimedia import QMediaPlayer
app = QApplication([])
from src.ui.main_window import MainWindow
window = MainWindow()
optional_roots = {"torch", "torchaudio", "faster_whisper", "ctranslate2", "demucs", "voxcpm", "rapidocr", "rapidocr_onnxruntime"}
loaded_optional = optional_roots.intersection(sys.modules)
assert not loaded_optional, f"MainWindow initialization imported optional engines: {loaded_optional}"
from src.diagnostics import collect_diagnostics
collect_diagnostics()
loaded_optional = optional_roots.intersection(sys.modules)
assert not loaded_optional, f"Diagnostics imported optional engines: {loaded_optional}"
window.resize(1280, 900)
window.show()
app.processEvents()
assert window.width() <= 1280, f"toolbar forced window wider than 1280px: {window.width()}"
clipped = [(button.text(), button.width(), button.sizeHint().width())
           for button in window.top_toolbar_buttons
           if button.width() < button.sizeHint().width()]
assert not clipped, f"clipped toolbar buttons: {clipped}; window width={window.width()}"
assert window.table.verticalHeader().defaultSectionSize() >= 36
assert window.table.columnWidth(7) >= 150
assert not window.playback_timer.isActive(), "playback timer started while idle"
assert window.player.playbackState() != QMediaPlayer.PlayingState, "video auto-played on startup"
window.on_playback_state_changed(QMediaPlayer.PlayingState)
assert window.playback_timer.isActive(), "playback timer did not start during playback"
window.on_playback_state_changed(QMediaPlayer.PausedState)
assert not window.playback_timer.isActive(), "playback timer stayed active while paused"
window.on_playback_state_changed(QMediaPlayer.PlayingState)
window.on_playback_state_changed(QMediaPlayer.StoppedState)
assert not window.playback_timer.isActive(), "playback timer stayed active while stopped"
window.player.pause()
app.processEvents()
assert not window.playback_timer.isActive(), "playback timer stayed active while paused"
has_torch = "torch" in sys.modules
print(f"torch_imported={has_torch};window_width={window.width()};row_height={window.table.verticalHeader().defaultSectionSize()};actions_width={window.table.columnWidth(7)};playback_timer_active={window.playback_timer.isActive()}")
window.close()
'''
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        result = subprocess.run(
            [sys.executable, "-c", probe], cwd=ROOT, env=env,
            capture_output=True, text=True, timeout=45,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("torch_imported=False", result.stdout)

    def test_build_dry_run_writes_onedir_spec_and_exclusions(self):
        completed = subprocess.run(
            [sys.executable, "build_windows.py", "--dry-run", "--skip-ffmpeg"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        spec = ROOT / "AIDubberStudio.spec"
        self.assertTrue(spec.is_file())
        contents = spec.read_text(encoding="utf-8")
        self.assertIn("COLLECT(", contents)
        self.assertIn('console=False', contents)
        for excluded in ("torch", "torchaudio", "demucs", "voxcpm", "onnxruntime", "rapidocr"):
            self.assertIn(repr(excluded), contents)
        self.assertNotIn(".env'", contents)

    def test_offscreen_settings_dialog_saves_and_copies_report(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            old = (ui.ROOT, ui.TIMELINE, ui.AUTOSAVE, ui.settings_path)
            ui.ROOT = root
            ui.TIMELINE = root / "temp" / "timeline.json"
            ui.AUTOSAVE = root / "temp" / "autosave.dubproj.json"
            ui.settings_path = lambda: root / "config" / "settings.json"
            try:
                window = MainWindow()
                dialog = SettingsDialog(window, window.settings, window.settings_path)
                self.assertEqual(dialog.tabs.count(), 2)
                dialog.tabs.setCurrentIndex(1)
                dialog.refresh_btn.click()
                dialog.copy_btn.click()
                self.assertIn("Hardware & Dependency Diagnostics", APP.clipboard().text())
                dialog.tabs.setCurrentIndex(0)
                dialog.api_key.setText("phase7-test-key")
                self.assertEqual(dialog.api_key.placeholderText(), "AIza...")
                self.assertEqual(dialog.gateway.text(), app_settings.DEFAULT_GATEWAY_URL)
                self.assertGreaterEqual(dialog.model.count(), 4)
                dialog.model.setCurrentIndex(dialog.model.findData("gemini-3.1-flash-lite"))
                dialog.font.setCurrentText("Noto Sans Khmer")
                dialog.low_spec.setChecked(True)
                dialog.autosave.setChecked(False)
                saved = dialog.save()
                self.assertTrue(saved.low_spec_mode)
                self.assertFalse(saved.autosave_enabled)
                self.assertFalse(window.autosave_timer.isActive())
                self.assertIn("font-family:'Segoe UI'", APP.styleSheet())
                self.assertEqual(window.subtitle_font.currentText(), "Noto Sans Khmer")
                persisted = load_settings(root / "config" / "settings.json")
                self.assertEqual(persisted.gemini_api_key, "phase7-test-key")
                self.assertEqual(persisted.translation_model, "gemini-3.1-flash-lite")
                dialog.close()
                window.close()
            finally:
                ui.ROOT, ui.TIMELINE, ui.AUTOSAVE, ui.settings_path = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
