"""State for every open project (tab) and the rules for opening, closing and switching them.

This module has no Qt dependency so the tab logic can be tested on its own. The window keeps
exactly one ``Tab`` active and copies its fields in and out when the user switches.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .workspace import DEFAULT_REL, Workspace, next_rel

MAX_TABS = 30


@dataclass
class Tab:
    title: str
    rel: str
    segments: list[dict[str, Any]] = field(default_factory=list)
    settings: dict[str, Any] = field(default_factory=dict)   # the project dict minus the timeline
    video_path: str = ""
    srt_path: str = ""
    project_path: str | None = None
    last_render: str | None = None
    blank: bool = False
    dirty: bool = False
    history: list = field(default_factory=list)
    redo: list = field(default_factory=list)
    history_state: list = field(default_factory=list)

    def to_project(self) -> dict[str, Any]:
        data = dict(self.settings)
        data["video_path"] = self.video_path
        data["timeline"] = self.segments
        return data

    def to_session_item(self) -> dict[str, Any]:
        return {"title": self.title, "rel": self.rel, "blank": self.blank,
                "project_path": self.project_path, "project": self.to_project()}


class TabManager:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.tabs: list[Tab] = []
        self.active = -1

    # ---- queries -----------------------------------------------------------------------------
    def __len__(self) -> int:
        return len(self.tabs)

    @property
    def current(self) -> Tab | None:
        return self.tabs[self.active] if 0 <= self.active < len(self.tabs) else None

    def workspace(self, tab: Tab | None = None) -> Workspace:
        tab = tab or self.current
        return Workspace(self.root, tab.rel if tab else DEFAULT_REL)

    def unique_title(self, wanted: str) -> str:
        used = {t.title for t in self.tabs}
        if wanted not in used:
            return wanted
        n = 2
        while f"{wanted} ({n})" in used:
            n += 1
        return f"{wanted} ({n})"

    def any_dirty(self) -> list[Tab]:
        return [t for t in self.tabs if t.dirty]

    # ---- changes -----------------------------------------------------------------------------
    def add(self, title: str = "Project", rel: str | None = None, **fields) -> Tab:
        if len(self.tabs) >= MAX_TABS:
            raise ValueError(f"At most {MAX_TABS} tabs can be open")
        used = {t.rel for t in self.tabs}
        if rel is None or rel in used:
            rel = next_rel(used)
        tab = Tab(self.unique_title(title), rel, **fields)
        self.tabs.append(tab)
        self.active = len(self.tabs) - 1
        return tab

    def close(self, index: int) -> Tab:
        """Remove a tab; its generated files go too, except the shared first folder."""
        if not 0 <= index < len(self.tabs):
            raise IndexError(index)
        tab = self.tabs.pop(index)
        Workspace(self.root, tab.rel).reset()
        if not self.tabs:
            self.active = -1
        elif index < self.active or self.active >= len(self.tabs):
            self.active = max(0, min(self.active - (1 if index <= self.active else 0), len(self.tabs) - 1))
        return tab

    def move(self, src: int, dst: int) -> None:
        """Reorder tabs (drag and drop); the active tab stays the same tab."""
        if not (0 <= src < len(self.tabs) and 0 <= dst < len(self.tabs)) or src == dst:
            return
        active_tab = self.current
        self.tabs.insert(dst, self.tabs.pop(src))
        self.active = self.tabs.index(active_tab) if active_tab else -1

    def select(self, index: int) -> None:
        if not 0 <= index < len(self.tabs):
            raise IndexError(index)
        self.active = index

    def snapshot(self) -> list[dict[str, Any]]:
        return json.loads(json.dumps([t.to_session_item() for t in self.tabs], ensure_ascii=False))
