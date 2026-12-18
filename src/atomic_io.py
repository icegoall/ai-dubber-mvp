"""Crash-safe file writes shared by projects, presets, settings, voices and timelines."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any


def atomic_write_text(path: str | Path, text: str, encoding: str = "utf-8", retries: int = 6) -> Path:
    """Write ``text`` so readers see either the old file or the new one, never a partial file.

    The data goes to a uniquely named temp file in the same folder, is flushed to disk,
    then swapped in with ``os.replace``. Windows can refuse the swap for a moment while an
    antivirus scanner or media player holds the target, so the swap is retried briefly.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(retries):
            try:
                os.replace(tmp, target)
                return target
            except PermissionError:
                if attempt == retries - 1:
                    raise
                time.sleep(0.05 * (attempt + 1))
        return target
    finally:
        tmp.unlink(missing_ok=True)


def atomic_write_json(path: str | Path, data: Any, indent: int = 2) -> Path:
    """Serialize first, then write atomically, so a serialization error never touches the file."""
    return atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=indent) + "\n")
