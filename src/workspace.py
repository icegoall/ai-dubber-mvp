"""Per-tab working folders.

Every open project (tab) keeps its generated files in its own folder so two tabs never overwrite
each other's speech clips. The first tab keeps using ``temp`` so existing projects keep working.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_REL = "temp"
_CLIP = re.compile(r"^temp(?:/tabs/[^/]+)?/seg_(\d+)\.(mp3|wav)$")
_REL = re.compile(r"^temp(?:/tabs/[A-Za-z0-9_-]+)?$")


def is_valid_rel(rel: object) -> bool:
    """True only for ``temp`` or ``temp/tabs/<id>``; a session file must never point elsewhere."""
    return isinstance(rel, str) and bool(_REL.match(rel))


@dataclass(frozen=True)
class Workspace:
    root: Path
    rel: str = DEFAULT_REL

    def __post_init__(self):
        if not is_valid_rel(self.rel):
            raise ValueError(f"Invalid workspace folder: {self.rel!r}")

    @property
    def dir(self) -> Path:
        return self.root / self.rel

    @property
    def timeline(self) -> Path:
        return self.dir / "timeline.json"

    @property
    def subtitles(self) -> Path:
        return self.dir / "subtitles.ass"

    @property
    def original_audio(self) -> Path:
        return self.dir / "original_audio.wav"

    def clip(self, segment_id: int, suffix: str = "mp3") -> str:
        """Clip path as stored in the timeline (relative, forward slashes)."""
        return f"{self.rel}/seg_{int(segment_id):04d}.{suffix}"

    def reset(self) -> bool:
        """Delete this tab's generated files. Only ``temp/tabs/<id>`` folders are ever removed."""
        import shutil

        if not self.rel.startswith("temp/tabs/") or not self.dir.is_dir():
            return False
        base = (self.root / "temp" / "tabs").resolve()
        if base not in self.dir.resolve().parents:
            return False
        shutil.rmtree(self.dir, ignore_errors=True)
        return True

    def retarget(self, segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Point every row's clip path at this workspace, keeping its number and extension."""
        for seg in segments:
            current = str(seg.get("tts_path") or "").replace("\\", "/")
            match = _CLIP.match(current)
            if not current or match:
                seg["tts_path"] = self.clip(seg.get("id", 0), match.group(2) if match else "mp3")
        return segments


def next_rel(used: set[str]) -> str:
    """First free workspace folder: ``temp`` for the first tab, then ``temp/tabs/2``, ``/3`` ..."""
    if DEFAULT_REL not in used:
        return DEFAULT_REL
    n = 2
    while f"temp/tabs/{n}" in used:
        n += 1
    return f"temp/tabs/{n}"
