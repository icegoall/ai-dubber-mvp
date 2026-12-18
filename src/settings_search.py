"""Search index for the Settings dialog: type a word, see which tab and setting holds it."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SettingEntry:
    key: str          # stable id; the dialog maps it to a widget
    tab: str          # name of the tab the setting lives on
    label: str        # text the user sees next to the control
    keywords: str = ""  # extra words people might type


def _norm(text: str) -> str:
    return " ".join(str(text).lower().replace("-", " ").replace("_", " ").split())


def search_settings(entries: list[SettingEntry], query: str) -> list[SettingEntry]:
    """Entries matching every word of ``query`` in the label, tab or keywords, best matches first."""
    words = _norm(query).split()
    if not words:
        return []
    scored = []
    for position, entry in enumerate(entries):
        label, hay = _norm(entry.label), _norm(f"{entry.label} {entry.tab} {entry.keywords}")
        if all(word in hay for word in words):
            # label hits outrank tab/keyword hits; earlier rows win ties
            score = sum(2 if word in label else 1 for word in words)
            scored.append((-score, position, entry))
    return [entry for _s, _p, entry in sorted(scored, key=lambda item: item[:2])]
