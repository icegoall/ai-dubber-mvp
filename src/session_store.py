"""Save / open a whole set of open tabs as one session file."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .atomic_io import atomic_write_json
from .workspace import is_valid_rel

SESSION_FORMAT = "ai-dubber-session"
SESSION_VERSION = 1
MAX_TABS = 30
MAX_BYTES = 100_000_000


class SessionError(ValueError):
    """A session file that cannot be used."""


def build_session(tabs: list[dict[str, Any]], active: int) -> dict[str, Any]:
    return {"format": SESSION_FORMAT, "version": SESSION_VERSION, "active": int(active), "tabs": tabs}


def save_session(path: str | Path, tabs: list[dict[str, Any]], active: int) -> Path:
    if not tabs:
        raise SessionError("There are no open tabs to save")
    if len(tabs) > MAX_TABS:
        raise SessionError(f"A session can hold at most {MAX_TABS} tabs")
    return atomic_write_json(path, build_session(tabs, active))


def load_session(path: str | Path) -> tuple[list[dict[str, Any]], int]:
    """Return ``(tabs, active_index)``; every tab has ``title``, ``rel`` (or None), ``project``, ``blank``."""
    p = Path(path)
    try:
        if p.stat().st_size > MAX_BYTES:
            raise SessionError("File is too large to be a session")
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise SessionError(f"Could not read the session file: {exc}") from exc
    except ValueError as exc:
        raise SessionError(f"Not a valid session file: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("format") != SESSION_FORMAT:
        raise SessionError("Not an AI Video Dubber session file")
    if int(raw.get("version", 0) or 0) > SESSION_VERSION:
        raise SessionError("This session was made by a newer version of the app")
    items = raw.get("tabs")
    if not isinstance(items, list) or not items:
        raise SessionError("The session has no tabs")
    if len(items) > MAX_TABS:
        raise SessionError(f"The session has more than {MAX_TABS} tabs")

    tabs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(items, 1):
        project = item.get("project") if isinstance(item, dict) else None
        if not isinstance(project, dict) or not isinstance(project.get("timeline", []), list):
            raise SessionError(f"Tab {index} has no valid project data")
        rel = item.get("rel")
        rel = rel if is_valid_rel(rel) and rel not in seen else None   # clashes and bad paths are reassigned
        if rel:
            seen.add(rel)
        title = str(item.get("title") or f"Project {index}")[:60]
        project_path = item.get("project_path")
        tabs.append({"title": title, "rel": rel, "project": project, "blank": bool(item.get("blank")),
                     "project_path": project_path if isinstance(project_path, str) else None})
    try:
        active = int(raw.get("active", 0))
    except (TypeError, ValueError):
        active = 0
    return tabs, min(max(active, 0), len(tabs) - 1)
