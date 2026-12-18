"""Shared timeline data contract for the dubbing pipeline.

Every pipeline stage reads and writes ``temp/timeline.json``, a JSON array of
segment objects.  The canonical schema is documented in ``PROJECT.md`` and is
reproduced here for convenience::

    {
        "id": 1,                  # 1-based segment index
        "start_ms": 1200,         # start on the source video timeline (ms)
        "end_ms": 4500,           # end on the source video timeline (ms)
        "speaker": "M",           # "M" or "F"
        "source_text": "...",     # original dialogue line
        "target_text": "...",     # translated Khmer dialogue line
        "tts_path": "temp/seg_0001.mp3"  # generated speech clip
    }

``target_text`` and ``tts_path`` are populated by later stages; the transcription
stage leaves ``target_text`` empty and sets ``tts_path`` to the path the TTS
stage is expected to write.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_TIMELINE = "temp/timeline.json"


def new_segment(
    segment_id: int,
    start_ms: int,
    end_ms: int,
    speaker: str,
    source_text: str,
) -> dict[str, Any]:
    """Build one timeline segment using the canonical field names."""
    segment_id = int(segment_id)
    return {
        "id": segment_id,
        "start_ms": int(start_ms),
        "end_ms": int(end_ms),
        "speaker": speaker,
        "source_text": source_text,
        "target_text": "",
        "tts_path": f"temp/seg_{segment_id:04d}.mp3",
    }


def load_timeline(path: str | Path = DEFAULT_TIMELINE) -> list[dict[str, Any]]:
    """Load the timeline, returning an empty list when it does not exist yet."""
    p = Path(path)
    if not p.exists():
        return []
    with p.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise ValueError(f"Timeline {p} must contain a JSON array")
    return data


def save_timeline(
    segments: list[dict[str, Any]], path: str | Path = DEFAULT_TIMELINE
) -> None:
    """Atomically write the timeline so an interrupted run never corrupts it."""
    from .atomic_io import atomic_write_json

    atomic_write_json(path, segments)


def all_have_text(segments: list[dict[str, Any]], field: str) -> bool:
    """True when every segment has a non-empty value for ``field``."""
    return bool(segments) and all(bool(seg.get(field, "").strip()) for seg in segments)


def all_have_files(segments: list[dict[str, Any]], field: str) -> bool:
    """True when every segment has a non-empty ``field`` path that exists."""
    if not segments:
        return False
    for seg in segments:
        value = seg.get(field, "")
        if not value or not Path(value).exists():
            return False
    return True
