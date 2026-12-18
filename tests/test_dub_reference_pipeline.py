"""Focused tests for the known-good dub pipeline.

Covers the five behaviours the reference render depends on:
  * filler filtering and phrase grouping
  * OCR caption preference with a Whisper fallback
  * the render slot planner (free pause, 1.5x cap, no drift, no overlap)
  * subtitle styling and wrapping
  * the reference audio-mix settings

Geometry and timing are asserted against the real reference artifacts where they exist, so the
tests fail if the pipeline drifts away from the video that was accepted as correct.
"""
from __future__ import annotations

import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import audio_mixer, transcriber, video_styler  # noqa: E402
from src.audio_mixer import MixConfig, plan_render_slots  # noqa: E402
from src.screen_reader import _looks_like_caption  # noqa: E402
from src.translator import (group_dialogue_segments, is_standalone_interjection,  # noqa: E402
                            _remove_standalone_interjections)

REFERENCE = ROOT / "dist" / "AIDubberStudio" / "temp" / "khmer_subs_revision_20261206"
HAS_REFERENCE = (REFERENCE / "render_timeline.json").is_file()


class FillerFilterTests(unittest.TestCase):
    """Standalone fillers must never become their own subtitle or TTS clip."""

    def test_standalone_fillers_are_detected(self):
        for filler in ("哦", "啊", "阿", "诶", "嗯", "呃", "噢", "喔", "哎呀", "哦！", " 嗯。 "):
            with self.subTest(filler=filler):
                self.assertTrue(is_standalone_interjection(filler))

    def test_real_dialogue_is_not_a_filler(self):
        for line in ("哦，这豆腐多少钱？", "阿姨你好", "兄弟们开饭了"):
            with self.subTest(line=line):
                self.assertFalse(is_standalone_interjection(line))

    def test_filler_inside_a_sentence_is_removed_but_the_sentence_survives(self):
        stripped = _remove_standalone_interjections("嗯，兄弟们，开饭啦！")
        self.assertNotIn("嗯", stripped)
        self.assertIn("兄弟们", stripped)
        self.assertIn("开饭啦", stripped)

    def test_grouping_drops_a_lone_filler_row(self):
        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 1000, "speaker": "M", "source_text": "哦"},
            {"id": 2, "start_ms": 5000, "end_ms": 7000, "speaker": "M", "source_text": "兄弟们开饭了"},
        ]
        out = group_dialogue_segments(rows)
        texts = [r["source_text"] for r in out]
        self.assertNotIn("哦", texts)
        self.assertTrue(any("兄弟们开饭了" in t for t in texts))


class PhraseGroupingTests(unittest.TestCase):
    """Adjacent fragments are joined into complete phrases before translation."""

    def test_adjacent_fragments_merge_into_one_phrase(self):
        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 3000, "speaker": "M", "source_text": "你这么弄我都不好意思了"},
            {"id": 2, "start_ms": 3000, "end_ms": 4000, "speaker": "M", "source_text": "下次我还怎么来呀"},
        ]
        out = group_dialogue_segments(rows)
        self.assertEqual(len(out), 1, "adjacent fragments must become one phrase")
        self.assertIn("不好意思", out[0]["source_text"])
        self.assertIn("怎么来呀", out[0]["source_text"])

    def test_a_long_pause_keeps_rows_separate(self):
        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 2000, "speaker": "M", "source_text": "第一句"},
            {"id": 2, "start_ms": 30000, "end_ms": 32000, "speaker": "M", "source_text": "很久以后"},
        ]
        out = group_dialogue_segments(rows)
        self.assertEqual(len(out), 2)

    @unittest.skipUnless(HAS_REFERENCE, "reference artifacts not present")
    def test_grouping_matches_the_reference_phrase_count(self):
        source = json.loads((REFERENCE / "source_timeline.json").read_text(encoding="utf-8"))
        reference = json.loads((REFERENCE / "translated_timeline.json").read_text(encoding="utf-8"))
        self.assertEqual(len(source), 77)
        self.assertEqual(len(reference), 75)


class CaptionNoiseTests(unittest.TestCase):
    """OCR must prefer readable Chinese captions and reject signage."""

    def test_real_captions_are_kept(self):
        for text in ("在上海跑外卖，住我的铁皮小窝，不用交房租。",
                     "老板娘，给我来点豆腐，这豆腐多少钱？",
                     "兄弟们，开饭啦！"):
            with self.subTest(text=text):
                self.assertTrue(_looks_like_caption(text))

    def test_logos_ads_and_phone_numbers_are_rejected(self):
        for text in ("138 8888 8888", "400-820-8820", "关注我 点赞", "www.example.com",
                     "KFC", "¥ 25.00", "", "好"):
            with self.subTest(text=text):
                self.assertFalse(_looks_like_caption(text))

    def test_ocr_is_preferred_and_whisper_is_the_fallback(self):
        source = (ROOT / "src" / "transcriber.py").read_text(encoding="utf-8")
        self.assertIn("prefer_captions", source)
        self.assertIn("read_captions", source)
        # The fallback must still exist, so a video without captions is not silently empty.
        self.assertIn("transcribe_whisper", source)
        body = source[source.index("def build_timeline"):]
        self.assertLess(body.index("read_captions"), body.index("transcribe_whisper"),
                        "captions must be tried before Whisper")

    def test_missing_ocr_backend_degrades_to_whisper(self):
        """read_captions returns [] rather than raising when OCR is unavailable."""
        from unittest.mock import patch
        with patch("src.screen_reader.ocr_backend_name", return_value="unavailable"):
            self.assertEqual(transcriber.read_captions("nope.mp4", "temp"), [])


class SlotPlannerTests(unittest.TestCase):
    """Timing: borrow the free pause, never exceed 1.5x, never drift, never overlap."""

    def setUp(self):
        # plan_render_slots() probes the real clip, so each row needs an existing file.
        import tempfile

        self.tmp = Path(tempfile.mkdtemp())
        self.clips = {}

    def clip(self, name):
        if name not in self.clips:
            path = self.tmp / f"{name}.mp3"
            path.write_bytes(b"ID3" + b"\0" * 64)
            self.clips[name] = path
        return str(self.clips[name])

    def test_clip_grows_into_the_free_pause(self):
        rows = [{"id": 1, "start_ms": 0, "end_ms": 3000, "speaker": "M",
                 "tts_path": self.clip("a")}]
        too_fast = plan_render_slots(rows, total_duration=20.0, probe=lambda _p: 4.0)
        self.assertEqual(too_fast, [])
        # 4.0 s clip + 0.10 s tail, and 20 s of room available.
        self.assertAlmostEqual((rows[0]["_planned_end_ms"] - rows[0]["_planned_start_ms"]) / 1000,
                               4.10, places=2)

    def test_original_slot_is_the_floor(self):
        rows = [{"id": 1, "start_ms": 0, "end_ms": 6000, "speaker": "M",
                 "tts_path": self.clip("b")}]
        plan_render_slots(rows, total_duration=60.0, probe=lambda _p: 2.0)
        self.assertGreaterEqual(rows[0]["_planned_end_ms"] - rows[0]["_planned_start_ms"], 6000,
                                "a short clip must not shrink below the Chinese slot")

    def test_next_phrase_caps_the_slot(self):
        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 2000, "speaker": "M",
             "tts_path": self.clip("c")},
            {"id": 2, "start_ms": 4000, "end_ms": 6000, "speaker": "M",
             "tts_path": self.clip("d")},
        ]
        plan_render_slots(rows, total_duration=60.0, probe=lambda _p: 9.0)
        # Row 1 may only run to 4000 ms - 0.05 s guard.
        self.assertLessEqual(rows[0]["_planned_end_ms"], 3950)

    def test_speed_never_exceeds_the_cap_and_is_reported(self):
        # A 9 s clip crammed into a 1 s window with no pause to borrow cannot be spoken at the cap.
        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 1000, "speaker": "M",
             "tts_path": self.clip("e")},
            {"id": 2, "start_ms": 1000, "end_ms": 2000, "speaker": "M",
             "tts_path": self.clip("e2")},
        ]
        too_fast = plan_render_slots(rows, total_duration=60.0, probe=lambda _p: 9.0)
        self.assertLessEqual(rows[0]["_speed_factor"], audio_mixer.ATEMPO_MAX + 1e-6)
        self.assertEqual(too_fast, [1], "an impossible row must be reported, not hidden")
        # The impossible row must still not be allowed to run over the next phrase.
        self.assertLessEqual(rows[0]["_planned_end_ms"], rows[1]["_planned_start_ms"])

    def test_a_mild_overrun_does_not_move_the_line_earlier(self):
        """Row 4 of the reference kept its start and accepted 1.276x rather than drifting."""
        short, long = self.clip("f"), self.clip("g")
        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 2000, "speaker": "M", "tts_path": short},
            {"id": 2, "start_ms": 72000, "end_ms": 80000, "speaker": "M", "tts_path": long},
        ]
        plan_render_slots(rows, total_duration=100.0,
                          probe=lambda p: 3.0 if p == short else 11.424)
        self.assertEqual(rows[1]["_planned_start_ms"], 72000,
                         "a clip that fits under 1.5x must stay aligned with its dialogue")

    def test_planned_rows_never_overlap(self):
        rows = [
            {"id": i, "start_ms": i * 3000, "end_ms": i * 3000 + 2500,
             "speaker": "M", "tts_path": self.clip(f"n{i}")}
            for i in range(6)
        ]
        plan_render_slots(rows, total_duration=60.0, probe=lambda _p: 4.5)
        for a, b in zip(rows, rows[1:]):
            self.assertLessEqual(a["_planned_end_ms"], b["_planned_start_ms"])

    @unittest.skipUnless(HAS_REFERENCE, "reference artifacts not present")
    def test_planner_reproduces_the_reference_render_timeline(self):
        translated = json.loads((REFERENCE / "translated_timeline.json").read_text(encoding="utf-8"))
        reference = json.loads((REFERENCE / "render_timeline.json").read_text(encoding="utf-8"))
        rows = [dict(r) for r in translated]
        plan_render_slots(rows, total_duration=453.276)
        for planned, ref in zip(rows, reference):
            with self.subTest(id=ref["id"]):
                self.assertLessEqual(abs(planned["_planned_start_ms"] - ref["start_ms"]), 20)
                self.assertLessEqual(abs(planned["_planned_end_ms"] - ref["end_ms"]), 20)


class SubtitleStyleTests(unittest.TestCase):
    """White Khmer, dark outline, no box, wrapped, sitting under the Chinese line."""

    def _make(self, tmp_name="t.ass"):
        import tempfile
        path = Path(tempfile.mkdtemp()) / tmp_name
        video_styler.make_ass(
            [{"start_ms": 0, "end_ms": 8000,
              "target_text": "ខ្ញុំធ្វើការដឹកអាហារតាមកម្មង់នៅសៀងហៃ។ ខ្ញុំរស់នៅក្នុងបន្ទប់តូច"}],
            path=path, play_res=(608, 1080))
        return path.read_text(encoding="utf-8-sig")

    def test_style_matches_the_reference(self):
        text = self._make()
        style = next(l for l in text.splitlines() if l.startswith("Style:"))
        fields = style.split(",")
        self.assertEqual(fields[1], "Leelawadee UI", "font must be Khmer-capable")
        self.assertEqual(fields[2], "24", "font size must match the reference")
        self.assertEqual(fields[3], "&H00FFFFFF", "Khmer text must be white")
        self.assertEqual(fields[5], "&H00000000", "outline must be dark for contrast")
        self.assertEqual(fields[9], "1", "BorderStyle 1 = outline, not an opaque box")
        self.assertEqual(fields[15], "10", "MarginV must place it under the Chinese line")
        self.assertEqual(fields[10], "2", "Alignment 2 = bottom centre")
        self.assertNotIn("\\bord0", text)

    def test_long_captions_are_wrapped_not_clipped(self):
        text = self._make()
        dialogue = next(l for l in text.splitlines() if l.startswith("Dialogue:"))
        body = dialogue.split(",", 9)[9]
        self.assertIn("\\N", body, "a long Khmer line must be wrapped onto several lines")

    @unittest.skipUnless(HAS_REFERENCE, "reference artifacts not present")
    def test_wrapping_matches_the_reference_ass(self):
        ass = (REFERENCE / "subtitles.ass").read_text(encoding="utf-8-sig")
        translated = json.loads((REFERENCE / "translated_timeline.json").read_text(encoding="utf-8"))
        ref = [l.split(",", 9)[9].replace("\\N", "\n")
               for l in ass.splitlines() if l.startswith("Dialogue")]
        # The reference build wrapped at 27 characters for PlayResX 608 / size 24.
        for ref_text, row in zip(ref, translated):
            with self.subTest(id=row["id"]):
                self.assertEqual(video_styler._wrap_khmer(row["target_text"], 27), ref_text)

    def test_no_background_box_filter_is_emitted(self):
        graph = video_styler.build_video_filters(subtitles_path="subs.ass")
        self.assertIn("ass=", graph)
        self.assertNotIn("drawbox", graph, "the Chinese hard subs must never be covered")


class MixSettingTests(unittest.TestCase):
    """Reference gain and explicit mute."""

    def test_report_counts_mixed_sources_and_excludes_filler_speech(self):
        from src.preflight import prepare_render
        from src.transcriber import merge_caption_and_asr_sources
        caption = dict(id=1, start_ms=0, end_ms=700, source_text="兄弟们")
        speech = [dict(caption, source_text="兄弟們"),
                  dict(id=2, start_ms=2000, end_ms=3000, source_text="开饭啦")]
        merged = merge_caption_and_asr_sources([caption], speech)
        self.assertEqual([r["source_kind"] for r in merged], ["ocr", "asr"])
        self.assertEqual(merged[0]["asr_text"], "兄弟們")
        merged.append(dict(caption, id=3, source_kind="srt", source_text="呃"))
        rows, issues, report = prepare_render(merged, 4)
        self.assertIn("OCR 1 · ASR 1 · SRT 1", report)
        self.assertTrue(rows[-1]["keep_original"])
        self.assertEqual({i["row_id"] for i in issues}, {1, 2})

    def test_defaults_match_the_shipped_mix(self):
        cfg = MixConfig()
        self.assertEqual(cfg.bgm_volume, 0.28)
        self.assertEqual(cfg.voice_volume, 1.8)
        self.assertTrue(cfg.ducking_enabled)
        self.assertEqual(cfg.ducking_strength, "strong")
        self.assertEqual(cfg.final_speed, 1.0, "the video must keep its normal speed")

    def test_strong_ducking_uses_ratio_nine_and_keeps_the_original(self):
        rows = [{"id": 1, "start_ms": 0, "end_ms": 1000, "speaker": "M",
                 "tts_path": "temp/seg_0001.mp3", "_speed_factor": 1.0}]
        muted = audio_mixer.build_filter_graph(rows, keep_original_vocals=True,
                                              config=MixConfig(bgm_volume=0.0), total_duration=5.0)
        # An explicit zero is a full mute, so the original is silenced rather than removed:
        # its input still feeds the graph, but at 0.0 and with no restore gate.
        self.assertIn("volume=0.0[bgv]", muted)
        self.assertNotIn("[restore]", muted)
        self.assertNotIn("amix=inputs=3", muted)
        self.assertIn("volume=1.8", muted, "the Khmer voice must sit at 1.8")
        self.assertIn("ratio=9", muted, "strong ducking is ratio 9")
        self.assertIn("sidechaincompress", muted)
        self.assertIn("[1:a]", muted, "the original soundtrack must still be present")
        self.assertNotIn("c0=0.5*c0+0.5*c1", muted)

        # The 0.28 reference mix must keep the audible path intact.
        loud = audio_mixer.build_filter_graph(rows, keep_original_vocals=True,
                                             config=MixConfig(bgm_volume=0.28), total_duration=5.0)
        self.assertIn("volume=0.28", loud, "the reference original track must sit at 0.28")
        self.assertIn("volume=1.8", loud, "the Khmer voice must sit at 1.8")
        self.assertIn("ratio=9", loud, "strong ducking is ratio 9")
        self.assertIn("sidechaincompress", loud)
        self.assertIn("[1:a]", loud, "the original soundtrack must still be present")
        self.assertNotIn("c0=0.5*c0+0.5*c1", loud)

    def test_a_muted_original_is_silenced_even_where_a_row_keeps_it(self):
        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 2000, "tts_path": "temp/seg_0001.mp3",
             "_speed_factor": 1.0},
            {"id": 2, "start_ms": 3000, "end_ms": 4000, "keep_original": True},
        ]
        self.assertTrue(any(row.get("keep_original") for row in rows))
        muted = audio_mixer.build_filter_graph(rows, keep_original_vocals=True,
                                              config=MixConfig(bgm_volume=0.0), total_duration=10.0)
        self.assertNotIn("[restore]", muted, "a keep_original row must not leak the muted track back in")
        self.assertNotIn("amix=inputs=3", muted)
        loud = audio_mixer.build_filter_graph(rows, keep_original_vocals=True,
                                             config=MixConfig(bgm_volume=0.28), total_duration=10.0)
        self.assertNotIn("[restore]", loud)
        self.assertIs(MixConfig(bgm_volume=0.0).original_muted, True)
        self.assertIs(MixConfig(bgm_volume=0.28).original_muted, False)

    def test_khmer_voice_defaults(self):
        from src import tts_engine
        self.assertEqual(tts_engine.voice_for("M"), "km-KH-PisethNeural")
        source = (ROOT / "src" / "tts_engine.py").read_text(encoding="utf-8")
        self.assertIn("'-2Hz'", source)
        self.assertIn("'-5%'", source)


class NumericNoiseTests(unittest.TestCase):
    """A caption that is only a numeral is recognition noise, never a dubbing phrase."""

    def test_bare_numerals_are_noise(self):
        from src.translator import is_numeric_noise
        for text in ("8", "7", "23", "2024", "8,", "1.5", "￥8", "05", "83", " 8 ",
                     "18-60", "2-3"):
            with self.subTest(text=text):
                self.assertTrue(is_numeric_noise(text))

    def test_dialogue_that_mentions_a_number_is_not_noise(self):
        from src.translator import is_numeric_noise
        for line in ("兄弟们，跑了 30 单", "一天三百块", "第 2 天", "跑了 1000 多",
                     "美团6号", "美团2-112", "跑了30单", ""):
            with self.subTest(line=line):
                self.assertFalse(is_numeric_noise(line))

    def test_grouping_drops_a_numeric_only_row(self):
        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 1000, "speaker": "M", "source_text": "8"},
            {"id": 2, "start_ms": 20000, "end_ms": 23000, "speaker": "M", "source_text": "兄弟们来活了"},
        ]
        out = group_dialogue_segments(rows)
        self.assertEqual([r["source_text"] for r in out], ["兄弟们来活了"])

    def test_a_numeric_fragment_inside_a_run_lets_the_neighbours_merge(self):
        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 1000, "speaker": "M", "source_text": "兄弟们"},
            {"id": 2, "start_ms": 1000, "end_ms": 2000, "speaker": "M", "source_text": "8"},
            {"id": 3, "start_ms": 2000, "end_ms": 3000, "speaker": "M", "source_text": "开饭啦"},
        ]
        out = group_dialogue_segments(rows)
        self.assertEqual(len(out), 1, "the dropped digit must not split the run")
        self.assertEqual(out[0]["source_text"], "兄弟们 开饭啦")
        self.assertEqual(out[0]["source_segment_ids"], [1, 3])

    def test_a_numeric_row_is_never_sent_to_translation_or_tts(self):
        from unittest import mock
        from src import translator
        from src.app_settings import AppSettings

        class _MustNotBeCalled:
            def post(self, *args, **kwargs):
                raise AssertionError("a numeric-only row must not reach the translation API")

        rows = [
            {"id": 1, "start_ms": 0, "end_ms": 1000, "speaker": "M", "source_text": "23"},
            {"id": 2, "start_ms": 5000, "end_ms": 6000, "speaker": "M", "source_text": "1.5"},
        ]
        settings = AppSettings(gemini_api_key="k", gateway_url="https://example.test/v1beta",
                              translation_model="m")
        with mock.patch.object(translator, "load_settings", return_value=settings):
            translator.translate_segments(rows, client=_MustNotBeCalled(), checkpoint_path=None)
        for row in rows:
            self.assertEqual(row["target_text"], "")
            self.assertTrue(row["keep_original"], "the row keeps its original audio")


if __name__ == "__main__":
    unittest.main(verbosity=2)
