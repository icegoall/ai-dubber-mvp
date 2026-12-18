"""Wave 1a blockers found in the audit: Gemini 429 waiting, Khmer voice ids, UTF-8 subprocess output."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import translator
from src.app_settings import AppSettings
from src.voice_profiles import _slug, detect_gender, import_voice_samples, list_voice_profiles


class _Resp:
    def __init__(self, status, body, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}
        self.text = json.dumps(body) if isinstance(body, dict) else str(body)

    def json(self):
        return self._body


def _quota_body(delay="6s"):
    return {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota",
                      "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}}


OK = _Resp(200, {"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})


class _Client:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), 0

    def post(self, url, *, headers, json):
        self.calls += 1
        return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]


class QuotaWaitTests(unittest.TestCase):
    def post(self, client):
        settings = AppSettings(gemini_api_key="k", gateway_url="https://example.test/v1beta", translation_model="m")
        sleeps = []
        with mock.patch.object(translator, "load_settings", return_value=settings), \
                mock.patch.object(translator.time, "sleep", side_effect=sleeps.append):
            return translator._post_with_retry(client, {}, model="m"), sleeps

    def test_waits_as_long_as_google_asks_then_succeeds(self):
        client = _Client(_Resp(429, _quota_body("6s")), _Resp(429, _quota_body("2.5s")), OK)
        result, sleeps = self.post(client)
        self.assertEqual(result, OK.json())
        self.assertEqual(sleeps, [7.0, 3.5])             # retryDelay + 1 s margin, not the old 1 s and 2 s

    def test_quota_errors_get_more_attempts_than_other_errors(self):
        client = _Client(*[_Resp(429, _quota_body("1s"))] * 20)
        with self.assertRaises(RuntimeError) as ctx:
            self.post(client)
        self.assertEqual(client.calls, translator.QUOTA_ATTEMPTS)
        self.assertIn(f"after {translator.QUOTA_ATTEMPTS} attempts", str(ctx.exception))

    def test_a_huge_delay_is_capped(self):
        client = _Client(_Resp(429, _quota_body("3600s")), OK)
        _, sleeps = self.post(client)
        self.assertEqual(sleeps, [translator.MAX_RETRY_WAIT])

    def test_retry_after_header_and_milliseconds_are_understood(self):
        self.assertEqual(translator._retry_delay_seconds(_Resp(429, {}, {"retry-after": "12"})), 12.0)
        self.assertEqual(translator._retry_delay_seconds(_Resp(429, _quota_body("1500ms"))), 1.5)
        self.assertIsNone(translator._retry_delay_seconds(_Resp(429, "not json")))
        self.assertIsNone(translator._retry_delay_seconds(_Resp(429, {"error": {"details": [{"retryDelay": "x"}]}})))

    def test_server_errors_keep_the_short_backoff_and_four_attempts(self):
        client = _Client(*[_Resp(503, {"error": {}})] * 20)
        with self.assertRaises(RuntimeError):
            _, _ = self.post(client)
        self.assertEqual(client.calls, translator.MAX_ATTEMPTS)

    def test_other_client_errors_fail_at_once(self):
        client = _Client(_Resp(400, {"error": {"message": "bad request"}}))
        with self.assertRaises(RuntimeError) as ctx:
            self.post(client)
        self.assertEqual(client.calls, 1)
        self.assertIn("HTTP 400", str(ctx.exception))


class VoiceNameTests(unittest.TestCase):
    def test_khmer_names_keep_their_letters_and_marks(self):
        self.assertEqual(_slug("សំឡេង ស្រី 1"), "សំឡេង_ស្រី_1")
        self.assertEqual(_slug("Lin Feng"), "lin_feng")
        self.assertEqual(_slug("  --a--b--  "), "a_b")
        with self.assertRaises(ValueError):
            _slug("???")

    def test_gender_from_english_and_khmer_names(self):
        for name, expected in (("female_1.wav", "F"), ("Female", "F"), ("សំឡេង ស្រី", "F"), ("male voice", "M"),
                               ("ប្រុស ចាស់", "M"), ("woman", "M"), ("femaleish", "F"), ("", "M")):
            with self.subTest(name=name):
                self.assertEqual(detect_gender(name), expected)
        self.assertEqual(detect_gender("Female"), "F")            # "female" must not be read as "male"

    def test_importing_a_khmer_named_sample_works(self):
        import shutil
        import subprocess
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg not available")
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "សំឡេង ស្រី.wav"
            subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=0.5", str(src)], check=True)
            created = import_voice_samples([src], Path(td) / "voices")
            self.assertEqual(created[0]["gender"], "F")
            self.assertEqual(created[0]["id"], "សំឡេង_ស្រី")
            self.assertEqual(list_voice_profiles(Path(td) / "voices")[0]["name"], "សំឡេង ស្រី")
            self.assertTrue(Path(created[0]["reference_wav"]).is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
