from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton, QStyleOptionViewItem

from scripts.generate_icon import ICON_SIZES, generate_app_icons
from src.ui.main_window import MainWindow


APP = QApplication.instance() or QApplication([])
ROOT = Path(__file__).resolve().parents[1]


class ReleasePackagingTests(unittest.TestCase):
    def test_generator_writes_png_and_six_entry_ico(self):
        with tempfile.TemporaryDirectory() as temp:
            ico_path, png_path = generate_app_icons(Path(temp))
            ico = ico_path.read_bytes()
            self.assertTrue(png_path.is_file())
            self.assertEqual(png_path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(ico[:4], b"\x00\x00\x01\x00")
            reserved, kind, count = struct.unpack_from("<HHH", ico, 0)
            self.assertEqual((reserved, kind, count), (0, 1, 6))
            self.assertEqual(count, len(ICON_SIZES))
            offsets = []
            for index, expected_size in enumerate(ICON_SIZES):
                width, height, colors, reserved, planes, depth, byte_count, offset = struct.unpack_from(
                    "<BBBBHHII", ico, 6 + 16 * index
                )
                dimension = 0 if expected_size == 256 else expected_size
                self.assertEqual((width, height), (dimension, dimension))
                self.assertEqual((colors, reserved, planes, depth), (0, 0, 1, 32))
                self.assertEqual(ico[offset:offset + 8], b"\x89PNG\r\n\x1a\n")
                self.assertGreater(byte_count, 8)
                offsets.append((offset, byte_count))
            self.assertEqual(offsets[0][0], 6 + 16 * count)
            self.assertTrue(all(offsets[i][0] + offsets[i][1] == offsets[i + 1][0] for i in range(count - 1)))
            self.assertEqual(offsets[-1][0] + offsets[-1][1], len(ico))

    def test_build_dry_run_adds_assets_and_executable_icon(self):
        result = subprocess.run(
            [sys.executable, "build_windows.py", "--dry-run", "--skip-ffmpeg"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        spec_path = ROOT / "AIDubberStudio.spec"
        spec = spec_path.read_text(encoding="utf-8")
        self.assertIn("assets", spec)
        self.assertIn("icon='assets/icon.ico'", spec)
        self.assertIn("COLLECT(", spec)
        self.assertIn('"PySide6.QtMultimedia"', spec)
        self.assertIn('"PySide6.QtMultimediaWidgets"', spec)
        self.assertIn('"edge_tts"', spec)
        self.assertIn('"httpx"', spec)
        self.assertIn('"faster_whisper"', spec)
        self.assertIn('"ctranslate2"', spec)
        # ctranslate2 is deliberately no longer collected wholesale: collect_all() pulled in
        # ctranslate2.converters.* -> transformers -> the torch metadata chain. Only the
        # packages with no heavy dependencies are fully collected now.
        self.assertIn('("faster_whisper", "edge_tts")', spec)
        self.assertIn('collect_dynamic_libs("ctranslate2")', spec)
        for runtime_module in ("ctranslate2._ext", "ctranslate2.models",
                               "ctranslate2.extensions"):
            self.assertIn(f'"{runtime_module}"', spec)
        self.assertIn("collect_all(package_name)", spec)
        self.assertIn("except Exception:", spec)
        for excluded in ("torch", "torchaudio", "demucs", "voxcpm", "onnxruntime", "rapidocr"):
            self.assertIn(repr(excluded), spec)

    def test_inno_setup_script_has_user_install_and_runtime_exclusions(self):
        installer = ROOT / "installer.iss"
        self.assertTrue(installer.is_file())
        content = installer.read_text(encoding="utf-8")
        self.assertIn("SetupIconFile=assets\\icon.ico", content)
        self.assertIn("{localappdata}\\Programs\\AIDubberStudio", content)
        self.assertIn("config\\settings.json", content)
        self.assertIn("temp\\*", content)
        self.assertIn("PrivilegesRequired=lowest", content)

    def test_user_docs_and_ignore_rules_are_present(self):
        readme = ROOT / "README.md"
        ignore = ROOT / ".gitignore"
        self.assertTrue(readme.is_file() and readme.stat().st_size > 0)
        self.assertTrue(ignore.is_file() and ignore.stat().st_size > 0)
        readme_text = readme.read_text(encoding="utf-8")
        for feature in ("VoxCPM2", "Series Glossary", "Batch", "ISCC.exe", "GEMINI_API_KEY", "gemini-3.5-flash-lite"):
            self.assertIn(feature, readme_text)
        ignore_text = ignore.read_text(encoding="utf-8")
        for pattern in (".env", "config/settings.json", "temp/", "output/", "input/", "dist/", "build/", "installer_out/", "__pycache__/", "*.pyc", ".pytest_cache/"):
            self.assertIn(pattern, ignore_text)

    def test_release_script_parameters_and_powershell_ast(self):
        release_script = ROOT / "release.ps1"
        self.assertTrue(release_script.is_file() and release_script.stat().st_size > 0)
        script_text = release_script.read_text(encoding="utf-8")
        self.assertIn("[switch]$SkipTests", script_text)
        self.assertIn("[switch]$DryRun", script_text)
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        self.assertIsNotNone(powershell, "PowerShell is required for release.ps1 AST validation")
        literal_path = str(release_script).replace("'", "''")
        command = (
            "$tokens=$null; $parseErrors=$null; "
            f"[System.Management.Automation.Language.Parser]::ParseFile('{literal_path}',[ref]$tokens,[ref]$parseErrors) | Out-Null; "
            "if ($parseErrors.Count -gt 0) { $parseErrors | ForEach-Object { Write-Error $_.Message }; exit 1 }; "
            "Write-Output 'AST parse OK'"
        )
        result = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-Command", command],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("AST parse OK", result.stdout)

    def test_main_window_loads_a_non_null_icon(self):
        self.assertTrue((ROOT / "assets" / "icon.ico").is_file())
        window = MainWindow()
        try:
            self.assertFalse(window.windowIcon().isNull())
        finally:
            window.close()

    def test_studio_ui_typography_empty_state_and_drag_drop(self):
        window = MainWindow()
        try:
            window.segments = [{
                "id": 1, "start_ms": 0, "end_ms": 1800, "speaker": "M",
                "source_text": "你好", "target_text": "សួស្តី េ ៀ ្",
                "tts_path": "temp/missing.mp3", "keep_original": False,
            }]
            window.populate_table()
            window.resize(1400, 900)
            window.show()
            APP.processEvents()

            self.assertGreaterEqual(APP.font().pixelSize(), 13)
            self.assertGreaterEqual(window.font().pixelSize(), 13)
            self.assertGreaterEqual(window.table.verticalHeader().defaultSectionSize(), 44)
            self.assertGreaterEqual(window.table.item(0, 5).font().pixelSize(), 15)
            self.assertGreaterEqual(window.table.columnWidth(7), 160)
            self.assertTrue(window.video_placeholder.isVisible())
            self.assertTrue(window.acceptDrops())
            self.assertIn("No Video Loaded", window.video_placeholder.text())
            labels = [window.tabs.tabText(index) for index in range(window.tabs.count())]
            labels.extend(button.text() for button in window.findChildren(QPushButton))
            self.assertFalse([label for label in labels if "_" in label], labels)
            self.assertEqual(window.find_btn.text(), "Find & Replace")
            self.assertEqual(window.tabs.tabText(0), "Audio & Voices")
            self.assertEqual(window.tabs.tabText(1), "Visuals & Subtitles")
            self.assertEqual(window.run_btn.text(), "Auto-Dub All (1→4)")

            delegate = window.table.itemDelegateForColumn(5)
            editor = delegate.createEditor(window, QStyleOptionViewItem(), window.table.model().index(0, 5))
            self.assertGreaterEqual(editor.font().pixelSize(), 15)
            self.assertGreaterEqual(window.max_tts_speed.font().pixelSize(), 13)
        finally:
            window.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
