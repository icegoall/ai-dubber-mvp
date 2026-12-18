"""GUI/pipeline wiring: one source of truth for the reference render, and worker pass-through.

These tests never touch FFmpeg: every stage that would run it is replaced with a recorder, so
they assert only what the GUI hands the pipeline and what PipelineWorker forwards.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from src.app_settings import (AppSettings, burn_subs_from_settings, load_settings,
                              mix_config_from_settings, save_settings,
                              subtitle_style_from_settings)
from src.ui.workers import (PipelineWorker, accepts_keyword, call_with_optional_kwargs)

APP = QApplication.instance() or QApplication([])


class AppSettingsRenderDefaultsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        self.path = self.root / "config" / "settings.json"

    def test_shipped_render_defaults_are_the_dataclass_defaults(self):
        settings = AppSettings()
        self.assertEqual(settings.render_bgm_volume, 0.0)
        self.assertEqual(settings.render_voice_volume, 1.8)
        self.assertTrue(settings.render_ducking_enabled)
        self.assertEqual(settings.render_ducking_strength, "strong")
        self.assertTrue(settings.render_burn_subs)
        self.assertEqual(settings.render_font, "Leelawadee UI")
        self.assertEqual(settings.render_font_size, 24)
        self.assertEqual(settings.render_outline, 2)
        self.assertEqual(settings.render_margin_v, 10)
        self.assertEqual(settings.render_final_speed, 1.0)

    def test_save_and_load_round_trips_the_render_defaults(self):
        settings = AppSettings(gemini_api_key="k", render_voice_volume=1.55,
                               render_burn_subs=False, render_font_size=30,
                               render_ducking_strength="medium", render_final_speed=1.1)
        save_settings(settings, self.path)
        loaded = load_settings(self.path)
        self.assertEqual(loaded.render_bgm_volume, 0.0)
        self.assertEqual(loaded.render_voice_volume, 1.55)
        self.assertFalse(loaded.render_burn_subs)
        self.assertEqual(loaded.render_font_size, 30)
        self.assertEqual(loaded.render_ducking_strength, "medium")
        self.assertEqual(loaded.render_final_speed, 1.1)
        self.assertEqual(loaded.render_font, "Leelawadee UI")
        self.assertEqual(loaded.render_outline, 2)
        self.assertEqual(loaded.render_margin_v, 10)

    def test_a_legacy_settings_file_without_the_new_keys_still_loads(self):
        # Exactly the shape the previous release wrote.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "gemini_api_key": "legacy", "gateway_url": "https://example.test/v1beta",
            "translation_model": "gemini-3.8-flash", "default_khmer_font": "Khmer OS Battambang",
            "ffmpeg_path": "", "ffprobe_path": "", "low_spec_mode": False,
            "autosave_enabled": True, "default_save_dir": "",
        }), encoding="utf-8")
        loaded = load_settings(self.path)
        self.assertEqual(loaded.gemini_api_key, "legacy")
        self.assertEqual(loaded.render_bgm_volume, 0.0)
        self.assertEqual(loaded.render_voice_volume, 1.8)
        self.assertTrue(loaded.render_ducking_enabled)
        self.assertEqual(loaded.render_ducking_strength, "strong")
        self.assertTrue(loaded.render_burn_subs)
        self.assertEqual(loaded.render_font_size, 24)
        self.assertEqual(loaded.render_outline, 2)
        self.assertEqual(loaded.render_margin_v, 10)
        self.assertEqual(loaded.render_final_speed, 1.0)
        # The app-wide Khmer font is honoured as the subtitle font on upgrade.
        self.assertEqual(loaded.render_font, "Khmer OS Battambang")

    def test_a_missing_file_yields_the_shipped_defaults(self):
        loaded = load_settings(self.root / "config" / "does_not_exist.json")
        self.assertEqual(loaded.render_bgm_volume, 0.0)
        self.assertTrue(loaded.render_burn_subs)

    def test_a_hand_edited_settings_file_cannot_break_the_render(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({
            "render_ducking_strength": "INSANE", "render_final_speed": 9.5,
        }), encoding="utf-8")
        loaded = load_settings(self.path)
        self.assertEqual(loaded.render_ducking_strength, "INSANE")
        self.assertEqual(loaded.render_final_speed, 9.5)
        config = mix_config_from_settings(loaded)
        self.assertEqual(config.ducking_strength, "strong")
        self.assertEqual(config.final_speed, 1.25)


class SettingsToMixConfigTests(unittest.TestCase):
    def test_shipped_mix_config(self):
        config = mix_config_from_settings(AppSettings())
        self.assertAlmostEqual(config.bgm_volume, 0.0)
        self.assertTrue(config.original_muted, "the shipped mix must mute the original soundtrack")
        self.assertAlmostEqual(config.voice_volume, 1.8)
        self.assertTrue(config.ducking_enabled)
        self.assertEqual(config.ducking_strength, "strong")
        self.assertEqual(config.final_speed, 1.0)

    def test_gui_widget_overrides_win_over_the_settings_defaults(self):
        config = mix_config_from_settings(
            AppSettings(), bgm_volume=0.5, voice_volume=1.2,
            ducking_strength="light", final_speed=1.15)
        self.assertAlmostEqual(config.bgm_volume, 0.5)
        self.assertAlmostEqual(config.voice_volume, 1.2)
        self.assertEqual(config.ducking_strength, "light")
        self.assertEqual(config.final_speed, 1.15)

    def test_none_overrides_are_ignored(self):
        config = mix_config_from_settings(AppSettings(), bgm_volume=None)
        self.assertAlmostEqual(config.bgm_volume, 0.0)

    def test_reference_subtitle_style_and_burn_flag(self):
        settings = AppSettings()
        style = subtitle_style_from_settings(settings)
        self.assertEqual(style["font"], "Leelawadee UI")
        self.assertEqual(style["font_size"], 24)
        self.assertEqual(style["color"], "&H00FFFFFF")
        self.assertEqual(style["outline"], 2)
        self.assertEqual(style["margin_v"], 10)
        self.assertTrue(burn_subs_from_settings(settings))
        overridden = subtitle_style_from_settings(settings, font="Segoe UI", margin_v=40)
        self.assertEqual(overridden["font"], "Segoe UI")
        self.assertEqual(overridden["margin_v"], 40)
        self.assertEqual(overridden["font_size"], 24)


class OptionalKeywordCompatibilityTests(unittest.TestCase):
    """The text lane owns translate_segments/build_timeline; older signatures must still run."""

    def test_accepts_keyword_detects_supported_and_unsupported(self):
        def old(a, b=1):  # noqa: ANN001
            return a, b

        def new(a, *, checkpoint_path=None):  # noqa: ANN001
            return a, checkpoint_path

        def catch_all(a, **kwargs):  # noqa: ANN001
            return a, kwargs

        self.assertFalse(accepts_keyword(old, "checkpoint_path"))
        self.assertTrue(accepts_keyword(new, "checkpoint_path"))
        self.assertTrue(accepts_keyword(catch_all, "anything"))

    def test_optional_keyword_is_passed_when_supported(self):
        seen = {}

        def translate(segments, *, series_profile=None, checkpoint_path=None):
            seen.update(checkpoint_path=checkpoint_path, series_profile=series_profile)
            return segments

        call_with_optional_kwargs(translate, [1], series_profile={"a": 1},
                                  optional={"checkpoint_path": "temp/cp.json"})
        self.assertEqual(seen["checkpoint_path"], "temp/cp.json")

    def test_optional_keyword_is_dropped_when_the_signature_lacks_it(self):
        def translate(segments, *, series_profile=None):
            return segments, series_profile

        result = call_with_optional_kwargs(translate, [1], series_profile=None,
                                           optional={"checkpoint_path": "temp/cp.json"})
        self.assertEqual(result, ([1], None))

    def test_unreadable_signature_falls_back_on_type_error(self):
        """A C-level callable hides its signature, so the TypeError fallback protects it."""
        def opaque(value):   # stands in for a wrapper whose signature cannot be read
            return value

        with mock.patch("src.ui.workers.inspect.signature",
                        side_effect=ValueError("no signature")):
            self.assertIsNone(accepts_keyword(opaque, "checkpoint_path"))
            self.assertEqual(call_with_optional_kwargs(
                opaque, 1, optional={"checkpoint_path": "x"}), 1)


class _Recorder(mock.Mock):
    """Mock that records calls and returns a predictable value."""

    def __init__(self, return_value=None, **kwargs):
        super().__init__(return_value=return_value, **kwargs)


class PipelineWorkerWiringTests(unittest.TestCase):
    """Render and translate stages forward the user's choices, with no FFmpeg involved."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        self.work_dir = self.root / "temp"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.video = self.root / "clip.mp4"
        self.video.write_bytes(b"\0" * 32)
        self.output = self.root / "output" / "dubbed.mp4"
        self.output.parent.mkdir(parents=True, exist_ok=True)

    def test_translation_receives_a_workspace_checkpoint_path(self):
        worker = PipelineWorker("translate", segments=[{"id": 1, "source_text": "a"}],
                                work_dir=str(self.work_dir),
                                timeline_path=str(self.work_dir / "timeline.json"))
        translate = _Recorder()

        class Translator:
            translate_segments = staticmethod(translate)

        with mock.patch("src.translator.translate_segments", translate):
            worker._execute()

        translate.assert_called_once()
        args, kwargs = translate.call_args
        self.assertEqual(kwargs["checkpoint_path"],
                         str(self.work_dir / "translation_checkpoint.json"))
        self.assertIs(args[0], worker.segments)

    def test_translation_still_runs_when_the_signature_has_no_checkpoint(self):
        worker = PipelineWorker("translate", segments=[{"id": 1}],
                                work_dir=str(self.work_dir))
        recorded = {}

        def old_translate(segments, *, series_profile=None):
            recorded["segments"] = segments
            return segments

        with mock.patch("src.translator.translate_segments", old_translate):
            worker._execute()
        self.assertIs(recorded["segments"], worker.segments)

    def test_render_forwards_burn_subs_mix_config_and_audio_choices(self):
        from src.audio_mixer import MixConfig

        config = MixConfig(bgm_volume=0.31, voice_volume=1.7,
                           ducking_strength="medium", final_speed=1.05)
        style = {"font": "Leelawadee UI", "font_size": 24, "margin_v": 10}
        segments = [{"id": 1, "start_ms": 0, "end_ms": 1000, "tts_path": "x.mp3",
                     "target_text": "សួស្តី"}]
        worker = PipelineWorker(
            "render", video=str(self.video), segments=segments,
            keep_original=True, mix_config=config, separation_mode="demucs_bgm",
            burn_subs=True, subtitle_style=style,
            cover_box={"enabled": False}, output_path=str(self.output),
            work_dir=str(self.work_dir), timeline_path=str(self.work_dir / "timeline.json"))

        extract = _Recorder(return_value=str(self.work_dir / "original_audio.wav"))
        mix = _Recorder(return_value=self.output)
        with mock.patch("src.audio_mixer.extract_original_audio", extract), \
                mock.patch("src.audio_mixer.mix", mix):
            result = worker._execute()

        self.assertEqual(result, str(self.output))
        extract.assert_called_once_with(str(self.video), self.work_dir / "original_audio.wav")
        mix.assert_called_once()
        _, kwargs = mix.call_args
        self.assertTrue(kwargs["burn_subs"])
        self.assertTrue(kwargs["keep_original_vocals"])
        self.assertEqual(kwargs["separation_mode"], "demucs_bgm")
        self.assertIs(kwargs["config"], config)
        self.assertEqual(kwargs["subtitle_style"], style)
        self.assertEqual(kwargs["work_dir"], str(self.work_dir))
        # The ASS is written into this tab's workspace, next to the timeline.
        self.assertEqual(kwargs["subtitle_path"], str(self.work_dir / "subtitles.ass"))

    def test_render_defaults_to_a_muted_mix_config_when_none_is_given(self):
        from src.audio_mixer import MixConfig

        worker = PipelineWorker("render", video=str(self.video), segments=[],
                                output_path=str(self.output), work_dir=str(self.work_dir))
        mix = _Recorder(return_value=self.output)
        with mock.patch("src.audio_mixer.extract_original_audio",
                        _Recorder(return_value="temp/original_audio.wav")), \
                mock.patch("src.audio_mixer.mix", mix):
            worker._execute()

        _, kwargs = mix.call_args
        config = kwargs["config"]
        self.assertIsInstance(config, MixConfig)
        self.assertAlmostEqual(config.bgm_volume, 0.0)
        self.assertAlmostEqual(config.voice_volume, 1.8)
        self.assertEqual(config.ducking_strength, "strong")
        self.assertFalse(kwargs["burn_subs"])   # the worker defaults; the GUI passes True

    def test_transcription_keeps_work_dir_and_prefers_captions(self):
        worker = PipelineWorker("transcribe", video=str(self.video), voice="M",
                                work_dir="temp",
                                timeline_path=str(self.work_dir / "timeline.json"))
        build = _Recorder(return_value=[{"id": 1, "start_ms": 0, "end_ms": 1000,
                                         "source_text": "a", "tts_path": "t.mp3"}])
        with mock.patch("src.transcriber.build_timeline", build), \
                mock.patch("src.translator.group_dialogue_segments",
                           _Recorder(side_effect=lambda rows: rows)):
            worker._execute()

        build.assert_called_once()
        _, kwargs = build.call_args
        self.assertEqual(kwargs["work_dir"], "temp")
        self.assertTrue(kwargs["prefer_captions"])


class MainWindowRenderDefaultsTests(unittest.TestCase):
    """A fresh window opens on the shipped render (original muted), and a saved project still wins."""

    def setUp(self):
        import src.ui.main_window as ui

        self.ui = ui
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))
        for name in ("temp", "config", "presets"):
            (self.root / name).mkdir()
        self.old = (ui.ROOT, ui.TIMELINE, ui.AUTOSAVE, ui.settings_path)
        ui.ROOT = self.root
        ui.TIMELINE = self.root / "temp" / "timeline.json"
        ui.AUTOSAVE = self.root / "temp" / "autosave.dubproj.json"
        ui.settings_path = lambda: self.root / "config" / "settings.json"
        self.addCleanup(self._restore)
        self.window = ui.MainWindow()
        self.addCleanup(self.window.close)

    def _restore(self):
        (self.ui.ROOT, self.ui.TIMELINE, self.ui.AUTOSAVE,
         self.ui.settings_path) = self.old

    def test_a_fresh_window_uses_the_shipped_render(self):
        window = self.window
        self.assertTrue(window.burn_subs.isChecked(), "Khmer subtitles are burned by default")
        self.assertTrue(window.keep_vocals.isChecked())
        self.assertEqual(window.separation.currentData(), "center_cancel")
        self.assertEqual(window.bgm_slider.value(), 0)
        self.assertEqual(window.voice_slider.value(), 180)
        self.assertTrue(window.ducking.isChecked())
        self.assertEqual(window.duck_strength.currentText().lower(), "strong")
        self.assertEqual(window.final_speed.currentText(), "1.0x")
        self.assertEqual(window.subtitle_font.currentText(), "Leelawadee UI")
        self.assertEqual(window.font_size.value(), 24)
        self.assertEqual(window.outline.value(), 2)
        self.assertEqual(window.margin_slider.value(), 10)

    def test_a_project_without_saved_style_keeps_the_shipped_defaults(self):
        self.window.load_project_data({"video_path": "", "timeline": [],
                                       "mix_config": {}, "subtitle_style": {}})
        self.assertTrue(self.window.burn_subs.isChecked())
        self.assertTrue(self.window.keep_vocals.isChecked())
        self.assertEqual(self.window.bgm_slider.value(), 0)
        self.assertEqual(self.window.voice_slider.value(), 180)
        self.assertEqual(self.window.final_speed.currentText(), "1.0x")

    def test_user_choices_round_trip_through_project_data(self):
        self.window.burn_subs.setChecked(False)
        self.window.keep_vocals.setChecked(False)
        self.window.bgm_slider.setValue(55)
        self.window.voice_slider.setValue(120)
        self.window.duck_strength.setCurrentText("Light")
        self.window.final_speed.setCurrentText("1.1x")
        self.window.margin_slider.setValue(44)
        self.window.separation.setCurrentIndex(self.window.separation.findData("demucs_bgm"))
        data = self.window._project_data()

        self.window.load_project_data({"video_path": "", "timeline": [],
                                       "mix_config": {}, "subtitle_style": {}})
        self.assertTrue(self.window.burn_subs.isChecked())   # defaults restored first
        self.window.load_project_data(data)
        self.assertFalse(self.window.burn_subs.isChecked())
        self.assertFalse(self.window.keep_vocals.isChecked())
        self.assertEqual(self.window.bgm_slider.value(), 55)
        self.assertEqual(self.window.voice_slider.value(), 120)
        self.assertEqual(self.window.duck_strength.currentText().lower(), "light")
        self.assertEqual(self.window.final_speed.currentText(), "1.1x")
        self.assertEqual(self.window.margin_slider.value(), 44)
        self.assertEqual(self.window.separation.currentData(), "demucs_bgm")

    def test_start_job_hands_the_shipped_render_to_the_worker(self):
        self.window.video_path = str(self.root / "clip.mp4")
        captured = {}

        class Recorder:
            def __init__(self, action, **kwargs):
                captured.update(kwargs)
                captured["action"] = action
                self.worker = mock.Mock()
                self.thread = mock.Mock()

        with mock.patch.object(self.ui, "WorkerHandle", Recorder):
            self.window.start_job("run_all")

        self.assertEqual(captured["action"], "run_all")
        self.assertTrue(captured["burn_subs"])
        self.assertTrue(captured["keep_original"])
        self.assertEqual(captured["separation_mode"], "center_cancel")
        config = captured["mix_config"]
        self.assertAlmostEqual(config.bgm_volume, 0.0)
        self.assertAlmostEqual(config.voice_volume, 1.8)
        self.assertEqual(config.ducking_strength, "strong")
        self.assertEqual(config.final_speed, 1.0)
        self.assertEqual(captured["subtitle_style"]["margin_v"], 10)
        self.assertEqual(captured["subtitle_style"]["font"], "Leelawadee UI")
        self.window.worker_handle = None


if __name__ == "__main__":
    unittest.main(verbosity=2)
