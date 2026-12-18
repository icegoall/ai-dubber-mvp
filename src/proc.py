"""Shared subprocess settings for FFmpeg, ffprobe and Demucs calls."""
from __future__ import annotations

import os
import subprocess


def text_kwargs() -> dict:
    """Keyword arguments for ``subprocess.run`` that capture UTF-8 text safely.

    Windows decodes child output with the ANSI code page (for example GBK) by
    default, so a Chinese or Khmer file name echoed in FFmpeg's log raises
    ``UnicodeDecodeError`` inside the reader thread. Decode as UTF-8 and
    replace undecodable bytes instead, and keep a console window from flashing.
    """
    kwargs: dict = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return kwargs
