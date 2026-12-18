"""Offline tests for the translator's targeted retry of skipped or non-Khmer rows."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from src import translator
from src.app_settings import AppSettings

KHMER_1 = "សួស្តី"
KHMER_2 = "អរគុណ"
KHMER_3 = "ខ្ញុំសុខសប្បាយ"


class _Response:
    status_code = 200
    text = ""

    def __init__(self, text):
        self._text = text

    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": self._text}]}}]}


class _ScriptedClient:
    """Answers each POST with the next scripted text; repeats the last one when exhausted."""

    def __init__(self, *texts):
        self.texts = list(texts)
        self.prompts = []

    def post(self, url, *, headers, json):
        self.prompts.append(json["contents"][0]["parts"][0]["text"])
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        return _Response(text)


def _answer(*pairs):
    return json.dumps([{"id": i, "target_text": t} for i, t in pairs], ensure_ascii=False)


def _rows(*ids):
    return [{"id": i, "start_ms": i * 1000, "end_ms": i * 1000 + 900, "source_text": f"来源 {i}", "target_text": ""} for i in ids]


class TranslatorRetryTests(unittest.TestCase):
    def test_quota_preserves_completed_rows_and_resumes_only_missing_ids(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            checkpoint = Path(folder) / "checkpoint.json"
            options = dict(batch_size=1, api_key="offline", model="mock", checkpoint_path=checkpoint)
            client = _ScriptedClient(_answer((1, KHMER_1)))
            with mock.patch.object(client, "post", side_effect=[
                    _Response(_answer((1, KHMER_1))), translator.TranslationQuotaExhausted("quota")]):
                with self.assertRaisesRegex(RuntimeError, r"ids: \[2\]"):
                    translator.translate_segments(_rows(1, 2), client=client, **options)
            resumed = _ScriptedClient(_answer((2, KHMER_2)))
            rows = translator.translate_segments(_rows(1, 2), client=resumed, **options)
            self.assertEqual([row["target_text"] for row in rows], [KHMER_1, KHMER_2])
            self.assertEqual(len(resumed.prompts), 1)

    def run_translate(self, rows, client):
        settings = AppSettings(gemini_api_key="k", gateway_url="https://example.test/v1beta", translation_model="m")
        out = io.StringIO()
        with mock.patch.object(translator, "load_settings", return_value=settings), contextlib.redirect_stdout(out):
            result = translator.translate_segments(rows, client=client)
        return result, out.getvalue()

    def test_omitted_and_non_khmer_rows_are_retried_by_id_only(self):
        rows = _rows(1, 2, 3)
        client = _ScriptedClient(
            _answer((1, KHMER_1), (3, "你好")),                 # id 2 omitted, id 3 left in Chinese
            _answer((2, KHMER_2), (3, KHMER_3)),                # targeted retry fixes both
        )
        result, log = self.run_translate(rows, client)
        self.assertEqual(len(client.prompts), 2)
        retry = client.prompts[1]
        self.assertIn("2. slot_ms=900", retry)
        self.assertIn("3. slot_ms=900", retry)
        self.assertNotIn("1. slot_ms", retry)
        self.assertIn("Khmer script", retry)
        self.assertEqual([r["target_text"] for r in result], [KHMER_1, KHMER_2, KHMER_3])
        self.assertIn("Retry pass 1: 2 row(s)", log)

    def test_a_row_that_stays_non_khmer_stops_after_the_last_pass_with_a_warning(self):
        rows = _rows(1)
        client = _ScriptedClient(_answer((1, "你好")))
        result, log = self.run_translate(rows, client)
        self.assertEqual(len(client.prompts), 1 + len(translator.RETRY_BATCH_SIZES))
        self.assertEqual(result[0]["target_text"], "你好")
        self.assertIn("invalid Khmer after retries for segment ids: [1]", log)

    def test_a_row_that_never_gets_text_is_an_error(self):
        client = _ScriptedClient("[]")
        with self.assertRaises(RuntimeError) as ctx:
            self.run_translate(_rows(1), client)
        self.assertIn("Translation missing for segment ids: [1]", str(ctx.exception))
        self.assertEqual(len(client.prompts), 1 + len(translator.RETRY_BATCH_SIZES))

    def test_omitted_row_keeps_its_previous_translation_and_is_reported(self):
        rows = _rows(1, 2)
        rows[1]["target_text"] = KHMER_2                        # translated in an earlier run
        client = _ScriptedClient(_answer((1, KHMER_1)))         # model never answers id 2
        result, log = self.run_translate(rows, client)
        self.assertEqual(result[1]["target_text"], KHMER_2)
        self.assertIn("never answered segment ids [2]", log)
    def test_thai_or_cjk_mixed_into_khmer_is_retried_and_replaced(self):
        mixed = "ផ្ទះសំណ\u0e32\u0e01ស័ង្កសី"       # Thai letters inside a Khmer word
        with_cjk = "សួស្តី\u3002"                 # Khmer followed by an ideographic full stop
        client = _ScriptedClient(
            _answer((1, mixed), (2, with_cjk), (3, KHMER_3)),
            _answer((1, KHMER_1), (2, KHMER_2)),
        )
        result, log = self.run_translate(_rows(1, 2, 3), client)
        self.assertEqual(len(client.prompts), 2)
        retry = client.prompts[1]
        self.assertIn("1. slot_ms=900", retry)
        self.assertIn("2. slot_ms=900", retry)
        self.assertNotIn("3. slot_ms", retry)
        self.assertEqual([r["target_text"] for r in result], [KHMER_1, KHMER_2, KHMER_3])
        self.assertIn("Retry pass 1: 2 row(s)", log)

    def test_rows_still_invalid_after_retries_are_listed_with_the_reason(self):
        client = _ScriptedClient(_answer((1, "សួស្តី\u0e32")))
        result, log = self.run_translate(_rows(1), client)
        self.assertIn("invalid Khmer after retries for segment ids: [1]", log)
        self.assertIn("THAI", log)


if __name__ == "__main__":
    unittest.main(verbosity=2)
