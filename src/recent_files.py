"""Recently used project and session files (config/recent.json)."""
from __future__ import annotations

import json
from pathlib import Path

from .atomic_io import atomic_write_json

LIMIT = 10
KINDS = ("project", "session")


def _read(file) -> dict[str, list[str]]:
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: [p for p in v if isinstance(p, str)] for k, v in data.items() if k in KINDS and isinstance(v, list)} \
        if isinstance(data, dict) else {}


def add_recent(file, kind: str, path: str | Path, limit: int = LIMIT) -> None:
    if kind not in KINDS:
        raise ValueError(f"Unknown kind: {kind}")
    data = _read(file)
    full = str(Path(path).resolve())
    items = [p for p in data.get(kind, []) if p.lower() != full.lower()]
    data[kind] = ([full] + items)[:limit]
    atomic_write_json(file, data)


def list_recent(file, kind: str) -> list[str]:
    """Most recent first, skipping files that no longer exist."""
    return [p for p in _read(file).get(kind, []) if Path(p).is_file()]


def clear_recent(file, kind: str | None = None) -> None:
    data = _read(file)
    for k in ([kind] if kind else list(KINDS)):
        data.pop(k, None)
    atomic_write_json(file, data)
