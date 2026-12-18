"""Batch-translate the timeline into Khmer through Google's Gemini API."""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from .app_settings import DEFAULT_GATEWAY_URL, DEFAULT_TRANSLATION_MODEL, load_settings
from .khmer_normalizer import is_valid_khmer, khmer_problems, normalize_khmer_text

GEMINI_BASE_URL = DEFAULT_GATEWAY_URL
MODEL = DEFAULT_TRANSLATION_MODEL
MAX_ATTEMPTS = 4
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
# Batch sizes for the targeted retry passes over rows the model skipped or answered with invalid Khmer.
# Keep retrying the handful of rows that still contain another script after the
# grouped retry; singleton prompts give the model another chance to transliterate.
RETRY_BATCH_SIZES = (4, 1, 1)

SYSTEM_PROMPT = (
    "You are a professional Chinese-to-Cambodian Khmer dialogue translator. "
    "Translate complete phrases and sentences into clear, everyday Cambodian Khmer "
    "that a Cambodian viewer can understand on first hearing. Use natural spoken "
    "Phnom Penh phrasing, not literal word-for-word calques. Preserve meaning, "
    "speaker intent, negation, numbers, and conversational tone. Explain Chinese "
    "foods, delivery work, and local idioms with short familiar Khmer wording when "
    "there is no direct equivalent. Ignore standalone filler sounds such as 哦, 啊, "
    "阿, 诶, 嗯, and 呃; do not transliterate them. If a filler is embedded in a "
    "sentence, omit the empty filler and translate the full sentence naturally. "
    "When a line includes an OCR caption and a Whisper transcript for context, "
    "treat the OCR caption as the source of truth and use Whisper only to resolve "
    "unclear context. "
    "Never invent details or explain your choices. Reply with JSON only."
)

_INTERJECTIONS = {"哦", "噢", "喔", "啊", "阿", "诶", "欸", "哎", "唉", "嗯", "呃", "唔", "哼", "呀", "哎呀"}
_INTERJECTION_CHARS = set("哦噢喔啊阿诶欸哎唉嗯呃唔哼呀")
_PUNCTUATION = " \t\r\n，。！？、,.!?;；:：…~～"
# OCR occasionally returns a lone numeral as a caption of its own ("8", "23", "1.5",
# "￥8"). These marks may surround a number, but no letter or Chinese character may
# appear, otherwise the fragment is real dialogue that merely mentions a number.
_NUMERIC_NOISE_MARKS = set(".,，．。!！?？;；:：、…~～_-—+/\\|%￥¥$€£#*()（）[]【】{}<>《》'\"·℃°")

# Recurring terms of this series (Shanghai food-delivery life). These are the Khmer
# wordings a Cambodian viewer actually hears in the accepted dub, so they are always sent
# to the model and the common misspellings are repaired afterwards. A series glossary
# overrides an entry with the same ``source_term`` and may add new entries.
DEFAULT_GLOSSARY: list[dict[str, Any]] = [
    {"source_term": "外卖 / 跑外卖", "target_khmer": "ដឹកអាហារតាមកម្មង់", "note": "food-delivery work"},
    {"source_term": "单子 / 订单", "target_khmer": "កម្មង់", "note": "delivery order"},
    {"source_term": "豆腐", "target_khmer": "តៅហ៊ូ", "forbidden_variants": ["តៅហូ"]},
    {"source_term": "豆芽", "target_khmer": "សណ្តែកដុះ", "forbidden_variants": ["សណ្ដែកដុះ"]},
    {"source_term": "凉拌豆芽", "target_khmer": "សណ្តែកដុះជ្រក់"},
    {"source_term": "换电池 / 换电", "target_khmer": "ប្តូរថ្ម", "note": "battery swapping"},
    {"source_term": "电池", "target_khmer": "ថ្ម"},
    {"source_term": "电柜", "target_khmer": "ទូដាក់ថ្ម", "note": "battery cabinet"},
    {"source_term": "兄弟们", "target_khmer": "បងប្អូន"},
    {"source_term": "老板娘", "target_khmer": "បងស្រីម្ចាស់ហាង"},
    {"source_term": "开饭", "target_khmer": "ញ៉ាំបាយ"},
    {"source_term": "葱花", "target_khmer": "ខ្ទឹមស្លឹក"},
    {"source_term": "洋葱", "target_khmer": "ខ្ទឹមបារាំង"},
    {"source_term": "油条", "target_khmer": "នំប៉័ងចៀនវែង"},
    {"source_term": "胡辣汤", "target_khmer": "ស៊ុបហឹរចិន"},
    {"source_term": "鲫鱼豆腐汤", "target_khmer": "ស៊ុបត្រីជាមួយតៅហ៊ូ"},
    {"source_term": "护膝", "target_khmer": "ឧបករណ៍រុំជង្គង់", "note": "knee pads"},
    {"source_term": "扫码", "target_khmer": "ស្កេន"},
    {"source_term": "房租", "target_khmer": "ថ្លៃជួលផ្ទះ"},
    {"source_term": "上海", "target_khmer": "សៀងហៃ"},
]

# Default checkpoint so a long episode resumes instead of paying for every batch again.
# ``translate_segments(..., checkpoint_path=None)`` disables it.
DEFAULT_CHECKPOINT_PATH = "temp/translation_checkpoint.json"


class TranslationQuotaExhausted(RuntimeError):
    """Gemini refused a call because the API quota is exhausted (HTTP 429)."""


class _RetryableGeminiError(RuntimeError):
    def __init__(self, message: str, *, quota: bool = False, retry_after: float | None = None):
        super().__init__(message)
        self.quota = quota
        self.retry_after = retry_after


class _InvalidTranslationResponse(RuntimeError):
    """A response that may be easier for Gemini to produce one row at a time."""


_QUOTA_MARKERS = ("resource_exhausted", "resource exhausted", "quota", "429")


def is_quota_error(value: Any) -> bool:
    """True when ``value`` describes an exhausted Gemini quota rather than a transient fault."""
    text = str(value or "").lower()
    return any(marker in text for marker in _QUOTA_MARKERS)


def _merged_glossary(series_profile: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Default domain glossary plus the series glossary, series entries winning by source term."""
    merged: dict[str, dict[str, Any]] = {}
    for entry in DEFAULT_GLOSSARY:
        merged[str(entry["source_term"])] = dict(entry)
    for entry in (series_profile or {}).get("glossary") or []:
        if isinstance(entry, dict) and entry.get("source_term"):
            merged[str(entry["source_term"])] = dict(entry)
    return list(merged.values())


def apply_glossary_postprocess(text: object, series_profile: dict[str, Any] | None = None) -> str:
    """Replace forbidden Khmer variants with the canonical glossary spelling."""
    result = str(text or "")
    entries = sorted(
        _merged_glossary(series_profile),
        key=lambda entry: max((len(v) for v in entry.get("forbidden_variants") or []), default=0),
        reverse=True,
    )
    for entry in entries:
        canonical = str(entry.get("target_khmer") or "")
        if not canonical:
            continue
        for variant in entry.get("forbidden_variants") or []:
            if variant:
                result = result.replace(str(variant), canonical)
    return result


def _glossary_prompt(series_profile: dict[str, Any] | None) -> str:
    from .series_profile import format_glossary_prompt

    return format_glossary_prompt({"glossary": _merged_glossary(series_profile)})


def _source_hash(text: Any) -> str:
    return hashlib.sha256(str(text or "").strip().encode("utf-8")).hexdigest()[:16]


def _checkpoint_key(segment: dict[str, Any]) -> str:
    return str(int(segment.get("id", 0)))


def _load_checkpoint(path: str | Path | None) -> dict[str, dict[str, Any]]:
    """Read ``{id: {hash, target_text}}`` from the checkpoint file; unreadable files are ignored."""
    if path is None:
        return {}
    file_path = Path(path)
    if not file_path.is_file():
        return {}
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[translator] Ignoring unreadable translation checkpoint {file_path} ({exc})")
        return {}
    rows = data.get("rows") if isinstance(data, dict) else None
    return rows if isinstance(rows, dict) else {}


def _save_checkpoint(path: str | Path | None, rows: dict[str, dict[str, Any]]) -> None:
    """Persist finished rows; an empty set of rows removes the file so nothing stale survives."""
    if path is None:
        return
    file_path = Path(path)
    if not rows:
        file_path.unlink(missing_ok=True)
        return
    from .atomic_io import atomic_write_json

    atomic_write_json(file_path, {"version": 1, "rows": rows})


def _store_checkpoint(path: str | Path | None, segments: list[dict[str, Any]]) -> int:
    """Save every row that has valid Khmer text; returns how many rows still lack it."""
    if path is None:
        return 0
    rows: dict[str, dict[str, Any]] = {}
    outstanding = 0
    for segment in segments:
        if not str(segment.get("source_text") or "").strip():
            continue
        if segment.get("keep_original"):
            continue  # filler rows keep the original audio; there is nothing to save
        text = normalize_khmer_text(segment.get("target_text"))
        if is_valid_khmer(text):
            rows[_checkpoint_key(segment)] = {
                "hash": _source_hash(segment.get("source_text")),
                "target_text": text,
            }
        else:
            outstanding += 1
    _save_checkpoint(path, rows)
    return outstanding


def _restore_checkpoint(segments: list[dict[str, Any]],
                        checkpoint: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Re-apply saved translations whose source text is unchanged; returns the resumed rows."""
    resumed: list[dict[str, Any]] = []
    for segment in segments:
        entry = checkpoint.get(_checkpoint_key(segment))
        if not isinstance(entry, dict):
            continue
        if entry.get("hash") != _source_hash(segment.get("source_text")):
            continue  # the source text changed, so the saved Khmer no longer matches it
        text = normalize_khmer_text(entry.get("target_text"))
        if not is_valid_khmer(text):
            continue
        # The timeline may hold a hand-edited line; that edit wins over the saved copy,
        # but the row is still finished so it is not paid for again.
        if not is_valid_khmer(segment.get("target_text")):
            segment["target_text"] = text
        resumed.append(segment)
    return resumed


def is_standalone_interjection(text: str) -> bool:
    compact = "".join(str(text or "").split()).strip(_PUNCTUATION)
    return bool(compact) and (compact in _INTERJECTIONS or all(ch in _INTERJECTION_CHARS for ch in compact))


def is_numeric_noise(text: str) -> bool:
    """True when a caption is only a number ("8", "2024", "8,", "1.5", "￥8").

    Such a fragment carries no speech, so dubbing it would read a meaningless digit.
    Anything holding a letter or Chinese character is dialogue and stays.
    """
    compact = "".join(str(text or "").split())
    if not any(ch.isdigit() for ch in compact):
        return False
    return all(ch.isdigit() or ch in _NUMERIC_NOISE_MARKS for ch in compact)


def _remove_standalone_interjections(text: str) -> str:
    source = str(text or "")
    kept = []
    for token in source.split():
        if not is_standalone_interjection(token):
            kept.append(token)
    source = " ".join(kept)
    filler = "哦噢喔啊阿诶欸哎唉嗯呃唔哼呀"
    boundary = re.escape(_PUNCTUATION)
    source = re.sub(
        rf"(^|[{boundary}])[{filler}]+(?=$|[{boundary}])",
        r"\1",
        source,
    )
    return source.strip(_PUNCTUATION)


def group_dialogue_segments(segments: list[dict[str, Any]], *, max_span_ms: int = 8000,
                            max_chars: int = 100, max_gap_ms: int = 1000) -> list[dict[str, Any]]:
    """Join adjacent Whisper fragments into short dubbing phrases and drop solo fillers."""
    cleaned = []
    for original in sorted(segments, key=lambda s: int(s.get("start_ms", 0))):
        source = str(original.get("source_text") or "").strip()
        if is_standalone_interjection(source) or is_numeric_noise(source):
            continue
        source = _remove_standalone_interjections(source)
        if not source:
            continue
        row = dict(original)
        row["source_text"] = source
        row["target_text"] = ""
        cleaned.append(row)

    groups: list[list[dict[str, Any]]] = []
    for row in cleaned:
        if not groups:
            groups.append([row])
            continue
        current = groups[-1]
        first, last = current[0], current[-1]
        contiguous = int(row.get("start_ms", 0)) - int(last.get("end_ms", 0)) <= max_gap_ms
        same_speaker = row.get("speaker", "M") == last.get("speaker", "M")
        span = int(row.get("end_ms", 0)) - int(first.get("start_ms", 0))
        chars = sum(len(str(s.get("source_text", ""))) for s in current) + len(str(row.get("source_text", "")))
        if contiguous and same_speaker and span <= max_span_ms and chars <= max_chars:
            current.append(row)
        else:
            groups.append([row])

    result = []
    for new_id, group in enumerate(groups, 1):
        merged = dict(group[0])
        merged.update({
            "id": new_id,
            "start_ms": min(int(s["start_ms"]) for s in group),
            "end_ms": max(int(s["end_ms"]) for s in group),
            "source_text": " ".join(str(s["source_text"]).strip() for s in group),
            "target_text": "",
            "tts_path": f"temp/seg_{new_id:04d}.mp3",
            "source_segment_ids": [s.get("id") for s in group],
        })
        # A phrase built from both caption and ASR rows must say so, otherwise the row
        # looks fully caption-derived when part of it was only heard by Whisper.
        kinds = [str(s.get("source_kind")) for s in group if s.get("source_kind")]
        if len(kinds) == len(group):
            merged["source_kind"] = kinds[0] if len(set(kinds)) == 1 else "ocr+asr"
        asr_parts = [str(s["asr_text"]).strip() for s in group if s.get("asr_text")]
        if asr_parts:
            merged["asr_text"] = " ".join(asr_parts)
        result.append(merged)
    return result


def get_client(api_key: str | None = None) -> httpx.Client:
    """Create a reusable HTTP client; API credentials are sent per request."""
    key = api_key if api_key is not None else load_settings().gemini_api_key
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Add it in Settings or set the "
            "GEMINI_API_KEY environment variable."
        )
    return httpx.Client(timeout=120.0)


def _format_lines(batch: list[dict[str, Any]]) -> str:
    lines = []
    for segment in batch:
        slot_ms = max(0, int(segment["end_ms"]) - int(segment["start_ms"]))
        line = f'{segment["id"]}. slot_ms={slot_ms} | "{segment["source_text"]}"'
        asr_text = str(segment.get("asr_text") or "").strip()
        if asr_text and asr_text != str(segment["source_text"]).strip():
            line += f' | speech-to-text for context: "{asr_text}"'
        lines.append(line)
    return "\n".join(lines)


def _build_payload(
    batch: list[dict[str, Any]],
    series_profile: dict[str, Any] | None = None,
    model: str = MODEL,
    strict: bool = False,
) -> dict[str, Any]:
    # ``model`` remains in the signature for older callers; Gemini selects it
    # from the generateContent URL rather than the request body.
    del model

    glossary = _glossary_prompt(series_profile)
    user_prompt = (
        "Translate each line below into natural, conversational Khmer for video "
        "dubbing.\n"
        "Rules:\n"
        "- Keep each line concise enough to be spoken within its time slot "
        "(slot_ms).\n"
        "- Return a JSON object with a translations array containing exactly one "
        'object per line: {"translations": [{"id": <int>, "target_text": "<Khmer>"}]}.\n'
        "- Translate the complete phrase naturally; never translate the line as isolated word fragments.\n"
        "- Do not translate or transliterate a standalone filler (哦, 啊, 阿, 诶, 嗯, 呃); "
        "omit empty fillers inside a sentence and translate the sentence as a whole.\n"
        "- Write each non-empty target_text in Khmer script. Never return the source language.\n"
        "- Use only Khmer letters, digits and ordinary punctuation. Never mix in Thai, Chinese, "
        "Japanese or Korean characters, and never use full-width punctuation.\n"
        "- Use the same ids as the input and output JSON only.\n\n"
        + (
            "These lines were skipped or answered without Khmer script earlier. "
            "Translate every one of them into Khmer script now.\n\n"
            if strict else ""
        )
        + "Lines:\n" + _format_lines(batch) + ("\n\n" + glossary if glossary else "")
    )
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        # Ask Gemini to enforce valid JSON rather than relying only on the prompt.
        # This matters for longer Khmer batches where raw newlines inside quoted
        # strings can otherwise make the whole response unparsable.
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }


MAX_RETRY_WAIT = 90.0   # never sleep longer than this for one retry
QUOTA_ATTEMPTS = 6      # a per-minute quota needs more patience than a network blip


def _retry_delay_seconds(response: Any) -> float | None:
    """Seconds Gemini asks us to wait (RetryInfo.retryDelay or a Retry-After header), or None."""
    header = getattr(response, "headers", None) or {}
    try:
        value = header.get("retry-after") if hasattr(header, "get") else None
        if value is not None:
            return float(value)
    except (TypeError, ValueError):
        pass
    try:
        for detail in (response.json().get("error", {}).get("details") or []):
            if str(detail.get("@type", "")).endswith("RetryInfo"):
                text = str(detail.get("retryDelay", "")).strip().lower()
                if text.endswith("ms"):
                    return float(text[:-2]) / 1000.0
                return float(text.rstrip("s"))
    except (TypeError, ValueError, AttributeError):
        pass
    return None


def _post_with_retry(
    client: httpx.Client,
    payload: dict[str, Any],
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str = MODEL,
) -> dict[str, Any]:
    """Call Gemini with bounded retries for transport and interaction failures."""
    settings = load_settings()
    key = api_key if api_key is not None else settings.gemini_api_key
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set. Add it in Settings or the environment.")
    api_base = (base_url or settings.gateway_url or GEMINI_BASE_URL).rstrip("/")
    use_interactions = model == "gemini-3.8-flash"
    url = f"{api_base}/interactions" if use_interactions else f"{api_base}/models/{model}:generateContent"
    headers = {"Content-Type": "application/json", "x-goog-api-key": key}
    delay = 1.0
    last_error: Exception | None = None
    wait_hint: float | None = None
    quota_blocked = False
    limit = MAX_ATTEMPTS
    attempt = 0
    while attempt < limit:
        attempt += 1
        wait_hint = None
        quota_blocked = False
        try:
            request_payload = payload
            if use_interactions:
                system = "\n".join(
                    part.get("text", "")
                    for part in payload.get("systemInstruction", {}).get("parts", [])
                )
                prompt = "\n".join(
                    part.get("text", "")
                    for part in payload.get("contents", [{}])[0].get("parts", [])
                )
                schema = {
                    "type": "object",
                    "properties": {
                        "translations": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "integer"},
                                    "target_text": {"type": "string"},
                                },
                                "required": ["id", "target_text"],
                            },
                        }
                    },
                    "required": ["translations"],
                }
                request_payload = {
                    "model": model,
                    "input": f"{system}\n\n{prompt}",
                    "background": True,
                    "store": True,
                    "generation_config": {"thinking_level": "low"},
                    "response_format": {
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": schema,
                    },
                }
            response = client.post(url, headers=headers, json=request_payload)
            if response.status_code == 200:
                result = response.json()
                if use_interactions:
                    interaction_id = result.get("id")
                    started = time.monotonic()
                    last_notice = started
                    while result.get("status") not in {"completed", "failed", "incomplete"}:
                        if not interaction_id:
                            raise RuntimeError("Gemini translation interaction has no ID to poll.")
                        if time.monotonic() - started > 600:
                            raise _RetryableGeminiError("Gemini translation interaction timed out after 10 minutes.")
                        time.sleep(5)
                        result_response = client.get(
                            f"{api_base}/interactions/{interaction_id}", headers=headers
                        )
                        if result_response.status_code != 200:
                            status = result_response.status_code
                            message = (
                                f"Gemini interaction poll HTTP {status}: "
                                f"{result_response.text.replace(key, '[redacted]')[:300]}"
                            )
                            quota = status == 429 or is_quota_error(result_response.text)
                            if quota or 500 <= status < 600:
                                raise _RetryableGeminiError(
                                    message, quota=quota, retry_after=_retry_delay_seconds(result_response)
                                )
                            raise RuntimeError(message)
                        result = result_response.json()
                        if time.monotonic() - last_notice >= 30:
                            print(
                                f"[translator] Gemini 3.8 Flash is still translating "
                                f"(interaction {result.get('status', 'in progress')})."
                            )
                            last_notice = time.monotonic()
                    if result.get("status") != "completed":
                        errors = str(result.get("errors", []))
                        message = (
                            f"Gemini translation interaction ended with status "
                            f"{result.get('status')}: {errors.replace(key, '[redacted]')}"
                        )
                        quota = is_quota_error(errors)
                        if quota or any(marker in errors.lower() for marker in ("unavailable", "high demand")):
                            raise _RetryableGeminiError(message, quota=quota)
                        raise RuntimeError(message)
                    text = "\n".join(
                        str(block.get("text", ""))
                        for step in result.get("steps", [])
                        if step.get("type") == "model_output"
                        for block in step.get("content", [])
                        if block.get("type") == "text"
                    )
                    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}
                return result
            if response.status_code in RETRYABLE_STATUS:
                last_error = RuntimeError(f"HTTP {response.status_code}: {response.text.replace(key, '[redacted]')[:200]}")
                # Google reports an exhausted quota either as HTTP 429 or as a
                # RESOURCE_EXHAUSTED body, so both must get the patient retry budget.
                if response.status_code == 429 or is_quota_error(response.text):
                    quota_blocked = True
                    limit = max(limit, QUOTA_ATTEMPTS)
                    wait_hint = _retry_delay_seconds(response)
            else:
                if is_quota_error(response.text):
                    raise TranslationQuotaExhausted(
                        f"Gemini API HTTP {response.status_code} reports an exhausted "
                        f"quota: {response.text.replace(key, '[redacted]')[:300]}"
                    )
                raise RuntimeError(
                    f"Gemini API HTTP {response.status_code}: {response.text.replace(key, '[redacted]')[:300]}"
                )
        except _RetryableGeminiError as exc:
            last_error = exc
            if exc.quota:
                quota_blocked = True
                limit = max(limit, QUOTA_ATTEMPTS)
            wait_hint = exc.retry_after
        except httpx.RequestError as exc:
            last_error = RuntimeError(str(exc).replace(key, '[redacted]'))
        if attempt >= limit:
            break
        pause = min(MAX_RETRY_WAIT, wait_hint + 1.0) if wait_hint is not None else delay
        if wait_hint is not None:
            print(f"[translator] Gemini quota limit reached; waiting {pause:.0f}s before attempt {attempt + 1}/{limit}")
        time.sleep(pause)
        delay *= 2
    if quota_blocked:
        raise TranslationQuotaExhausted(
            f"Gemini translation failed after {attempt} attempts because the API quota is "
            f"exhausted (RESOURCE_EXHAUSTED / HTTP 429): {last_error}"
        )
    raise RuntimeError(
        f"Gemini API failed after {attempt} attempts: {last_error}. "
        "Retry Translate to resume from the checkpoint, or choose another Gemini model in Settings."
    )


def _extract_text(response: dict[str, Any]) -> str:
    """Return the text parts from Gemini's first candidate."""
    candidates = response.get("candidates") or []
    if candidates:
        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        return "\n".join(str(part.get("text", "")) for part in parts if part.get("text"))
    return ""


def _extract_json_array(text: str) -> list[Any] | None:
    """Best-effort extraction of a JSON array from a model response."""
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("translations", "results", "data"):
            if isinstance(data.get(key), list):
                return data[key]
        if "id" in data or "target_text" in data:
            return [data]

    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end > start:
        try:
            data = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            return None
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and ("id" in data or "target_text" in data):
            return [data]
    return None


def _apply_translations(batch: list[dict[str, Any]], data: list[Any]) -> set[int]:
    """Write normalized target text onto segments, matching by id then order.

    Returns the ids that received new text. A row the model skipped keeps its
    current value so the caller can retry exactly that row.
    """
    by_id: dict[int, str] = {}
    ordered: list[str] = []
    for item in data:
        if isinstance(item, dict):
            raw_id = item.get("id")
            text = item.get("target_text") or item.get("translation") or item.get("text") or ""
            text = normalize_khmer_text(text)
            try:
                by_id[int(raw_id)] = text
            except (TypeError, ValueError):
                ordered.append(text)
        elif isinstance(item, str):
            ordered.append(normalize_khmer_text(item))

    updated: set[int] = set()
    for offset, segment in enumerate(batch):
        text = by_id.get(int(segment["id"]))
        if not text and offset < len(ordered):
            text = ordered[offset]
        if text:
            segment["target_text"] = normalize_khmer_text(text)
            updated.add(int(segment["id"]))
    return updated


def _translate_batch(
    client: httpx.Client,
    batch: list[dict[str, Any]],
    series_profile=None,
    model=MODEL,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    strict: bool = False,
) -> set[int]:
    payload = _build_payload(batch, series_profile, model, strict)
    response = _post_with_retry(
        client, payload, api_key=api_key, base_url=base_url, model=model
    )
    raw = _extract_text(response)
    data = _extract_json_array(raw)
    if data is None:
        detail = raw.replace(api_key, "[redacted]") if api_key else raw
        raise _InvalidTranslationResponse(f"Could not parse Gemini translation JSON response:\n{detail[:500]}")
    updated = _apply_translations(batch, data)
    for segment in batch:
        segment["target_text"] = normalize_khmer_text(
            apply_glossary_postprocess(segment.get("target_text", ""), series_profile)
        )
    return updated


def _needs_translation(segment: dict[str, Any], fresh: set[int]) -> bool:
    """True when a row got no new answer this run or its answer is not valid Khmer."""
    return int(segment["id"]) not in fresh or not is_valid_khmer(segment.get("target_text"))


def translate_segments(
    segments: list[dict[str, Any]],
    batch_size: int = 8,
    model: str | None = None,
    series_profile: dict[str, Any] | None = None,
    client: httpx.Client | None = None,
    api_key: str | None = None,
    checkpoint_path: str | Path | None = DEFAULT_CHECKPOINT_PATH,
) -> list[dict[str, Any]]:
    """Translate every segment's ``source_text`` into ``target_text`` in place.

    Optional ``client`` and ``api_key`` arguments keep tests and callers able
    to inject an offline HTTP transport without changing translation logic.

    ``checkpoint_path`` stores finished rows (id + source-text hash) so a re-run
    resumes instead of paying for every batch again; ``None`` disables it. A row
    whose source text changed never receives the saved Khmer text.
    """
    settings = load_settings()
    model = model or settings.translation_model or MODEL
    key = api_key if api_key is not None else settings.gemini_api_key
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Add it in Settings or set the "
            "GEMINI_API_KEY environment variable."
        )
    if client is not None and checkpoint_path == DEFAULT_CHECKPOINT_PATH:
        # An injected client is an offline transport (tests, batch runs that manage
        # their own HTTP layer). Sharing the app-wide default checkpoint with such a
        # run would serve another timeline's text, so only an explicit path is used.
        checkpoint_path = None
    owns_client = client is None
    if client is None:
        client = get_client(key)
    try:
        # A row that is only a filler or a bare number keeps the original audio: no Khmer
        # subtitle and no TTS clip, but the row itself stays so its keep_original flag is
        # explicit.
        filler_rows: set[int] = set()
        for segment in segments:
            if (is_standalone_interjection(segment.get("source_text", ""))
                    or is_numeric_noise(segment.get("source_text", ""))):
                segment["target_text"] = ""
                segment["keep_original"] = True
                filler_rows.add(id(segment))
                continue
            segment["source_text"] = _remove_standalone_interjections(segment.get("source_text", ""))
            if not (segment.get("source_text") or "").strip():
                segment["target_text"] = ""
                segment["keep_original"] = True
                filler_rows.add(id(segment))
        pending = [segment for segment in segments
                   if (segment.get("source_text") or "").strip() and id(segment) not in filler_rows]

        resumed = _restore_checkpoint(pending, _load_checkpoint(checkpoint_path))
        if resumed:
            print(f"[translator] Resumed {len(resumed)} completed row(s); skipping them this run")
        fresh: set[int] = {int(segment["id"]) for segment in resumed}
        pending = [segment for segment in pending if int(segment["id"]) not in fresh]
        if not pending:
            _store_checkpoint(checkpoint_path, segments)
            return segments

        call = dict(api_key=key, base_url=settings.gateway_url)
        try:
            for start in range(0, len(pending), batch_size):
                batch = pending[start : start + batch_size]
                print(
                    f"[translator] Translating batch {start // batch_size + 1} "
                    f"({len(batch)} lines) with {model}"
                )
                try:
                    fresh |= _translate_batch(client, batch, series_profile, model, **call)
                except TranslationQuotaExhausted:
                    raise
                except _InvalidTranslationResponse:
                    # Last resort: translate line by line so one bad row cannot
                    # discard the rest of a batch.
                    for segment in batch:
                        if int(segment["id"]) not in fresh:
                            fresh |= _translate_batch(client, [segment], series_profile, model, **call)
                _store_checkpoint(checkpoint_path, segments)

            # Targeted retries: only rows the model omitted or answered without Khmer script.
            for pass_no, size in enumerate(RETRY_BATCH_SIZES, start=1):
                todo = [segment for segment in pending if _needs_translation(segment, fresh)]
                if not todo:
                    break
                print(
                    f"[translator] Retry pass {pass_no}: {len(todo)} row(s) skipped or not in "
                    f"Khmer script: ids {[int(s['id']) for s in todo]}"
                )
                for start in range(0, len(todo), size):
                    try:
                        fresh |= _translate_batch(
                            client, todo[start : start + size], series_profile, model, strict=True, **call
                        )
                    except TranslationQuotaExhausted:
                        raise
                    except _InvalidTranslationResponse as exc:
                        print(f"[translator] Retry batch failed: {exc}")
                _store_checkpoint(checkpoint_path, segments)

            empty = [segment["id"] for segment in pending if not (segment.get("target_text") or "").strip()]
            if empty:
                raise RuntimeError(f"Translation missing for segment ids: {empty}")
            invalid = [segment for segment in pending if not is_valid_khmer(segment.get("target_text"))]
            if invalid:
                print(f"[translator] WARNING: invalid Khmer after retries for segment ids: {[s['id'] for s in invalid]}")
                for segment in invalid[:10]:
                    print(f"[translator]   id {segment['id']}: {'; '.join(khmer_problems(segment.get('target_text')))}")
            stale = [segment["id"] for segment in pending if int(segment["id"]) not in fresh]
            if stale:
                print(f"[translator] WARNING: model never answered segment ids {stale}; kept their previous text")
            _store_checkpoint(checkpoint_path, segments)
            return segments
        except TranslationQuotaExhausted as exc:
            # Never hand partial work back as if it were translated. Keep what finished so the
            # next run resumes, and tell the operator exactly what is missing.
            _store_checkpoint(checkpoint_path, segments)
            remaining = [
                segment["id"] for segment in pending
                if not is_valid_khmer(segment.get("target_text"))
            ]
            raise RuntimeError(
                f"Khmer translation is incomplete: Gemini RESOURCE_EXHAUSTED (API quota "
                f"exhausted) after {len(pending) - len(remaining)} of {len(pending)} row(s). "
                f"{len(remaining)} row(s) still need translation (ids: {remaining}). "
                f"Nothing unfinished was written to the timeline. "
                f"Finished rows were saved to {checkpoint_path or 'the timeline'}; "
                f"run translation again later to resume. Underlying error: {exc}"
            ) from exc
        except RuntimeError:
            _store_checkpoint(checkpoint_path, segments)
            raise
    finally:
        if owns_client:
            client.close()
