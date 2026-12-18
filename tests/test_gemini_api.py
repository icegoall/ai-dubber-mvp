from __future__ import annotations

import unittest
from unittest import mock

from src.app_settings import AppSettings
from src import translator
from src.ui.settings_dialog import ApiTestWorker


class _Response:
    status_code = 200
    text = ""

    def __init__(self, text):
        self.json_text = text

    def json(self):
        return {
            "candidates": [
                {"content": {"parts": [{"text": self.json_text}]}}
            ]
        }


class _Client:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, *, headers, json):
        self.calls.append({"url": url, "headers": headers, "json": json})
        return self.response


class GeminiApiTests(unittest.TestCase):
    def test_mocked_generate_content_translation_and_glossary(self):
        settings = AppSettings(
            gemini_api_key="test-gemini-key",
            gateway_url="https://example.test/v1beta/",
            translation_model="gemini-3.1-flash-lite",
        )
        client = _Client(_Response(
            "```json\n[{\"id\": 7, \"target_text\": \"តួអង្គ លីន ហេង\"}]\n```"
        ))
        segments = [{
            "id": 7, "start_ms": 100, "end_ms": 1900,
            "source_text": "Name enters the room", "target_text": "",
        }]
        profile = {
            "glossary": [{
                "source_term": "Name", "target_khmer": "លីន ហ្វឹង",
                "forbidden_variants": ["លីន ហេង"],
            }]
        }
        with mock.patch.object(translator, "load_settings", return_value=settings):
            translated = translator.translate_segments(
                segments, series_profile=profile, client=client
            )

        self.assertEqual(translated[0]["target_text"], "តួអង្គ លីន ហ្វឹង")
        self.assertEqual(len(client.calls), 1)
        call = client.calls[0]
        self.assertEqual(
            call["url"],
            "https://example.test/v1beta/models/gemini-3.1-flash-lite:generateContent",
        )
        self.assertEqual(
            call["headers"],
            {"Content-Type": "application/json", "x-goog-api-key": "test-gemini-key"},
        )
        self.assertEqual(
            set(call["json"]), {"systemInstruction", "contents", "generationConfig"}
        )
        self.assertEqual(call["json"]["generationConfig"],
                         {"temperature": 0.2, "responseMimeType": "application/json"})
        self.assertIn("Name enters the room", call["json"]["contents"][0]["parts"][0]["text"])
        self.assertIn("លីន ហ្វឹង", call["json"]["contents"][0]["parts"][0]["text"])

    def test_settings_api_check_uses_gemini_models_get(self):
        worker = ApiTestWorker("https://example.test/v1beta/", "AIza-test")
        result = []
        worker.finished.connect(lambda ok, message: result.append((ok, message)))
        response = mock.Mock(status_code=200, text="")
        with mock.patch("httpx.get", return_value=response) as get:
            worker.run()
        get.assert_called_once_with(
            "https://example.test/v1beta/models?pageSize=1",
            headers={"x-goog-api-key": "AIza-test"},
            timeout=12,
        )
        self.assertEqual(result, [(True, "Connected to Gemini API")])

    def test_settings_api_check_reports_http_error_body(self):
        worker = ApiTestWorker("https://example.test/v1beta", "bad-key")
        result = []
        worker.finished.connect(lambda ok, message: result.append((ok, message)))
        with mock.patch("httpx.get", return_value=mock.Mock(status_code=403, text="invalid key")):
            worker.run()
        self.assertEqual(result, [(False, "HTTP 403: invalid key")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
