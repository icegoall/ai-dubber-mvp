"""Regression tests for step 4 (Render MP4) and the TTS step that feeds it.

These run real FFmpeg/ffprobe processes; only the edge-tts network call is faked.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from edge_tts.exceptions import NoAudioReceived

from src import audio_mixer, audio_separator, tts_engine
from src.audio_mixer import MixConfig
from src.proc import text_kwargs
from src.ui.workers import PipelineWorker

FFMPEG = audio_mixer.FFMPEG
FFPROBE = audio_mixer.FFPROBE
KHMER = "សួស្តី តើថ្ងៃនេះអ្នកសុខសប្បាយទេ?"
HAVE_FFMPEG = bool(shutil.which(FFMPEG) or Path(FFMPEG).is_file()) and bool(shutil.which(FFPROBE) or Path(FFPROBE).is_file())


def ff(*args):
    result = subprocess.run([FFMPEG, "-y", "-v", "error", *map(str, args)], **text_kwargs())
    if result.returncode:
        raise AssertionError(result.stderr)


def probe(path):
    result = subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], **text_kwargs())
    data = json.loads(result.stdout)
    return {s["codec_type"]: s for s in data["streams"]}, float(data["format"]["duration"])


@unittest.skipUnless(HAVE_FFMPEG, "FFmpeg tools unavailable")
class RenderPipelineTests(unittest.TestCase):
    def setUp(self):
        self._cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        os.chdir(self.dir)  # the mixer writes scratch files under ./temp
        self.video = self.dir / "视频 q'uote [1],a=b;c.mp4"  # Chinese, quote, brackets, comma
        ff("-f", "lavfi", "-i", "testsrc2=size=240x320:rate=24:duration=4",
           "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=4",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", self.video)
        self.clip = self.dir / "clip.wav"
        ff("-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=0.6", "-ac", "1", self.clip)
        self.original = audio_mixer.extract_original_audio(self.video, self.dir / "original.wav")

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def rows(self):
        return [
            {"id": 1, "start_ms": 300, "end_ms": 1500, "speaker": "M", "source_text": "你好，今天怎么样？",
             "target_text": KHMER, "tts_path": str(self.clip)},
            {"id": 2, "start_ms": 2000, "end_ms": 3500, "speaker": "F", "source_text": "我很好",
             "target_text": "ខ្ញុំសុខសប្បាយ អរគុណ។", "tts_path": str(self.clip)},
        ]

    def assert_valid_mp4(self, path, min_bytes=10_000):
        path = Path(path)
        self.assertTrue(path.is_file())
        self.assertGreater(path.stat().st_size, min_bytes)
        streams, duration = probe(path)
        self.assertIn("video", streams)
        self.assertIn("audio", streams)
        self.assertGreater(duration, 1)
        return streams, duration

    def test_burned_khmer_subtitles_with_mixed_audio_in_an_awkward_folder(self):
        out_dir = self.dir / "出力 o'dir [x],y"
        subs = out_dir / "subs.ass"
        out = audio_mixer.mix(self.video, self.rows(), out_dir / "dubbed.mp4", original_wav=self.original,
                              burn_subs=True, subtitle_path=subs,
                              config=MixConfig(original_in_gaps=True, min_gap_sec=0.3),
                              cover_box={"enabled": True, "x": 0.1, "y": 0.7, "w": 0.8, "h": 0.2}, cover_mode="blur")
        self.assert_valid_mp4(out)
        raw = subs.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "ASS file must be UTF-8 with BOM")
        text = raw.decode("utf-8-sig")
        self.assertIn(KHMER, text)
        # 240x320 portrait video: PlayRes must follow the video, not stay 1920x1080.
        self.assertIn("PlayResX: 810", text)
        self.assertIn("PlayResY: 1080", text)

    def test_final_speed_with_and_without_subtitles(self):
        for burn in (False, True):
            with self.subTest(burn_subs=burn):
                out = audio_mixer.mix(self.video, self.rows(), self.dir / f"speed_{burn}.mp4", original_wav=self.original,
                                      burn_subs=burn, subtitle_path=self.dir / "s.ass", config=MixConfig(final_speed=1.25))
                _, duration = self.assert_valid_mp4(out)
                self.assertLess(duration, 3.5)  # 4 s source played 1.25x faster

    def test_missing_required_speech_blocks_render(self):
        rows = self.rows() + [
            {"id": 3, "start_ms": 3600, "end_ms": 3900, "speaker": "M", "source_text": "x", "target_text": "", "tts_path": "temp/missing.mp3"},
            {"id": 4, "start_ms": -50, "end_ms": 200, "speaker": "M", "source_text": "x", "target_text": "x", "tts_path": ""},
        ]
        original_rows = json.loads(json.dumps(rows))
        with self.assertRaisesRegex(RuntimeError,"Row 3"):
            audio_mixer.mix(self.video, rows, self.dir / "partial.mp4", original_wav=self.original)
        self.assertEqual(rows, original_rows, "mix() must not add helper keys to the caller's timeline")
        for case in ([], [dict(rows[0], tts_path="")]):
            with self.subTest(rows=len(case)):
                with self.assertRaises(RuntimeError):
                    audio_mixer.mix(self.video, case, self.dir / "none.mp4", original_wav=self.original)

    def test_fixed_export_uses_only_the_stem_and_positions_khmer_inside_blur(self):
        from array import array
        from math import cos, pi, sin
        from src.app_settings import AppSettings, render_options

        background = self.dir / "background.wav"
        ff("-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4", background)
        # Legacy projects may request no cover and a return to original audio in gaps.
        options = render_options(AppSettings(), {
            "keep_original_vocals": True, "separation_mode": "center_cancel",
            "mix_config": {"original_in_gaps": True},
            "subtitle_style": {"burn_subs": False}, "cover_box": {"enabled": False},
        })
        self.assertTrue(options["burn_subs"])
        self.assertEqual(options["cover_mode"], "blur")
        self.assertFalse(options["config"].original_in_gaps)
        subs = self.dir / "fixed.ass"
        with mock.patch.object(audio_separator, "_demucs_command", return_value=["demucs"]), \
             mock.patch.object(audio_separator, "_run_demucs", side_effect=lambda *args:
                               shutil.copyfile(background, args[-1])):
            out = audio_mixer.mix(self.video, self.rows(), self.dir / "fixed.mp4",
                                  original_wav=self.original, subtitle_path=subs, **options)
        self.assert_valid_mp4(out)
        self.assertIn(r"{\an5\pos(405,913)}", subs.read_text(encoding="utf-8-sig"))
        graph = Path("temp/filter_complex.txt").read_text(encoding="utf-8")
        self.assertIn("gblur=", graph)
        self.assertIn("[covered]ass=", graph)
        # Measure outside the synthesized speech. At 440 Hz the extracted bed is present.
        # The original input's 220 Hz marker must be absent.
        samples = array("f", subprocess.check_output([
            FFMPEG, "-v", "error", "-ss", "3.6", "-i", str(out), "-t", "0.2",
            "-ar", "8000", "-ac", "1", "-f", "f32le", "-"
        ]))
        def level(hz):
            step = 2 * pi * hz / 8000
            return abs(sum(v * complex(cos(step * i), sin(step * i)) for i, v in enumerate(samples)))
        self.assertGreater(level(440), 1)
        self.assertLess(level(220), level(440) * .02)

    def test_fixed_export_fails_closed_without_demucs(self):
        from src.app_settings import AppSettings, render_options

        original = self.dir / "dubbed.mp4"
        original.write_bytes(b"existing")
        with mock.patch.object(audio_separator, "_demucs_command", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "requires Demucs"):
                audio_mixer.mix(self.video, self.rows(), original, **render_options(AppSettings()))
        self.assertEqual(original.read_bytes(), b"existing")
        self.assertEqual(list(self.dir.glob("dubbed_candidate_*.mp4")), [])

    def test_source_level_at_both_ends_and_peak_under_loud_speech(self):
        from array import array
        import math

        def samples(path, start, length):
            raw = subprocess.check_output([FFMPEG, "-v", "error", "-ss", str(start),
                "-i", str(path), "-t", str(length), "-ar", "192000",
                "-ac", "2", "-f", "f32le", "-"])
            return array("f", raw)[::2]

        def rms(values):
            return math.sqrt(sum(x*x for x in values) / len(values))

        ff("-f", "lavfi", "-i", "sine=frequency=880:duration=0.6", "-af", "volume=6", self.clip)
        out = audio_mixer.mix(self.video, self.rows(), self.dir / "loud.mp4", original_wav=self.original)
        for start in (.02, 3.7):
            self.assertAlmostEqual(rms(samples(out, start, .2)) /
                                   rms(samples(self.original, start, .2)), .28, delta=.015)
        self.assertLess(max(map(abs, samples(out, .3, .6))), 1)
        self.assertGreater(max(map(abs, samples(out, .3, .6))), .6)

    def test_preview_uses_planned_range_and_preserves_existing_output(self):
        target = self.dir / "existing.mp4"
        target.write_bytes(b"existing")
        preview = audio_mixer.mix(self.video, self.rows(), target, original_wav=self.original,
                                  preview_id=2, config=MixConfig(ducking_enabled=False))
        self.assertEqual(target.read_bytes(), b"existing")
        self.assert_valid_mp4(preview)
        self.assertAlmostEqual(audio_mixer.probe_duration(preview), 2.5, delta=.08)

    def test_locked_output_falls_back_to_a_timestamped_name(self):
        if os.name != "nt":
            self.skipTest("exclusive file locks are a Windows behaviour")
        import ctypes
        from ctypes import wintypes
        target = self.dir / "dubbed.mp4"
        shutil.copyfile(self.video, target)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        handle = k32.CreateFileW(str(target), 0x80000000, 0x1, None, 3, 0x80, None)  # read, share-read only
        size = target.stat().st_size
        try:
            out = audio_mixer.mix(self.video, self.rows(), target, original_wav=self.original)
        finally:
            k32.CloseHandle(handle)
        self.assertNotEqual(out.name, "dubbed.mp4")
        self.assertRegex(out.name, r"^dubbed_khmer_\d{8}_\d{6}\.mp4$")
        self.assert_valid_mp4(out)
        self.assertEqual(target.stat().st_size, size)

    def test_ffmpeg_failure_reports_command_and_stderr_tail(self):
        with self.assertRaises(RuntimeError) as ctx:
            audio_mixer.run([FFMPEG, "-v", "error", "-i", str(self.dir / "does_not_exist.mp4"), "-f", "null", "-"])
        message = str(ctx.exception)
        self.assertIn("Command:", message)
        self.assertIn("does_not_exist.mp4", message)
        self.assertIn("Last 25 lines of stderr", message)

    def test_missing_ffmpeg_gives_an_actionable_message(self):
        with self.assertRaises(RuntimeError) as ctx:
            audio_mixer.run([str(self.dir / "no_such_ffmpeg.exe"), "-version"])
        self.assertIn("Install FFmpeg", str(ctx.exception))

    def test_non_utf8_ffmpeg_output_never_raises_unicode_errors(self):
        kwargs = text_kwargs()
        self.assertEqual(kwargs["encoding"], "utf-8")
        self.assertEqual(kwargs["errors"], "replace")
        if os.name == "nt":
            self.assertTrue(kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW)

    def test_demucs_failure_falls_back_to_center_channel(self):
        failing = [FFMPEG, "-v", "error", "-i", "definitely_missing_input.wav", "-f", "null", "-"]
        messages = []
        with mock.patch.object(audio_separator, "_demucs_command", return_value=failing):
            self.assertIsNone(audio_separator.separate_background(self.video, "demucs_bgm", cache_dir=self.dir / "cache", log=messages.append))
        self.assertTrue(any("falling back" in m for m in messages), messages)
        with mock.patch.object(audio_separator, "_demucs_command", return_value=failing):
            self.assert_valid_mp4(audio_mixer.mix(self.video, self.rows(), self.dir / "demucs.mp4", original_wav=self.original,
                                                  separation_mode="demucs_sfx_only"))


class TtsFailureTests(unittest.TestCase):
    class FakeCommunicate:
        def __init__(self, text, voice, **kwargs):
            self.text = text

        async def save(self, path):
            if not any("\u1780" <= ch <= "\u17ff" for ch in self.text):
                raise NoAudioReceived("no audio")
            Path(path).write_bytes(b"ID3" + b"\0" * 200)

    def run_tts(self, rows):
        with mock.patch.object(tts_engine.edge_tts, "Communicate", self.FakeCommunicate), \
                mock.patch.object(tts_engine.asyncio, "sleep", mock.AsyncMock()):
            asyncio.run(tts_engine._run(rows, 2))

    def test_unspeakable_rows_are_reported_not_fatal(self):
        with tempfile.TemporaryDirectory() as td:
            rows = [{"id": i, "speaker": "M", "target_text": text, "tts_path": str(Path(td) / f"seg_{i:04d}.mp3")}
                    for i, text in enumerate([KHMER, "上海跑外卖", "go go"], 1)]
            self.run_tts(rows)
            self.assertTrue(Path(rows[0]["tts_path"]).is_file())
            self.assertNotIn("tts_error", rows[0])
            for row in rows[1:]:
                self.assertFalse(Path(row["tts_path"]).exists())
                self.assertIn("NoAudioReceived", row["tts_error"])

    def test_every_row_failing_is_still_an_error(self):
        with tempfile.TemporaryDirectory() as td:
            rows = [{"id": 1, "speaker": "M", "target_text": "上海", "tts_path": str(Path(td) / "seg_0001.mp3")}]
            with self.assertRaises(RuntimeError):
                self.run_tts(rows)

    def test_edge_1006_connection_close_is_retried(self):
        with tempfile.TemporaryDirectory() as td:
            calls = []

            class ClosesOnce:
                def __init__(self, text, voice, **kwargs):
                    pass

                async def save(self, path):
                    calls.append(path)
                    if len(calls) == 1:
                        raise NoAudioReceived("The service closed the connection before sending any audio (close code 1006)")
                    Path(path).write_bytes(b"ID3" + b"\0" * 200)

            row = {"id": 1, "speaker": "M", "target_text": KHMER, "tts_path": str(Path(td) / "seg_0001.mp3")}
            sleeps = mock.AsyncMock()
            with mock.patch.object(tts_engine.edge_tts, "Communicate", ClosesOnce), \
                    mock.patch.object(tts_engine.asyncio, "sleep", sleeps):
                self.assertTrue(asyncio.run(tts_engine._synthesize_one(row, asyncio.Semaphore(1))))
            self.assertEqual(len(calls), 2)
            self.assertEqual(sleeps.await_args_list, [mock.call(1.5)])
            self.assertTrue(Path(row["tts_path"]).is_file())

    def test_strict_mode_rejects_partial_tts_success(self):
        with tempfile.TemporaryDirectory() as td:
            rows = [
                {"id": 1, "speaker": "M", "target_text": KHMER, "tts_path": str(Path(td) / "seg_0001.mp3")},
                {"id": 2, "speaker": "M", "target_text": "上海跑外卖", "tts_path": str(Path(td) / "seg_0002.mp3")},
            ]
            with mock.patch.object(tts_engine.edge_tts, "Communicate", self.FakeCommunicate), \
                    mock.patch.object(tts_engine.asyncio, "sleep", mock.AsyncMock()):
                with self.assertRaisesRegex(RuntimeError, "1 row\\(s\\).*2"):
                    asyncio.run(tts_engine._run(rows, 1, strict=True))
            self.assertTrue(Path(rows[0]["tts_path"]).is_file())
            self.assertFalse(Path(rows[1]["tts_path"]).exists())

    def test_locked_clip_is_published_under_a_new_name(self):
        with tempfile.TemporaryDirectory() as td:
            output = Path(td) / "seg_0001.mp3"
            output.write_bytes(b"old clip")
            row = {"id": 1, "speaker": "M", "target_text": KHMER, "tts_path": str(output)}
            replace = Path.replace

            def fail_when_replacing_locked_clip(source, target):
                if Path(target) == output and source.suffix == ".part":
                    raise PermissionError("simulated Windows media file lock")
                return replace(source, target)

            with mock.patch.object(tts_engine.edge_tts, "Communicate", self.FakeCommunicate), \
                    mock.patch.object(Path, "replace", fail_when_replacing_locked_clip):
                self.assertTrue(asyncio.run(tts_engine._synthesize_one(row, asyncio.Semaphore(1))))
            replacement = Path(row["tts_path"])
            self.assertNotEqual(replacement, output)
            self.assertEqual(output.read_bytes(), b"old clip")
            self.assertTrue(replacement.is_file())

    def test_auto_dub_rejects_non_khmer_translation(self):
        worker = PipelineWorker("run_all")
        with self.assertRaisesRegex(RuntimeError, "translation.*valid Khmer"):
            worker._require_khmer_targets([{"id": 43, "target_text": "เต้าหูนี"}], "translation")


if __name__ == "__main__":
    unittest.main(verbosity=2)
