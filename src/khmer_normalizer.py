"""Unicode normalization and strict validation for model-generated Khmer text."""

from __future__ import annotations

import unicodedata

_ZERO_WIDTH = {0x200B, 0x200C, 0x200D}
_KHMER_BLOCKS = ((0x1780, 0x17FF), (0x19E0, 0x19FF))
_COENG = 0x17D2
_CONSONANTS_AND_INDEPENDENT_VOWELS = (0x1780, 0x17B3)
# Inherent vowels, dependent vowels, signs and coeng: they must follow a consonant.
_DEPENDENT = (0x17B4, 0x17D3)
_ATTHACAN = 0x17DD
# Repeating one of these directly after itself is never valid Khmer.
_NO_REPEAT = (0x17B6, 0x17D1)
# CJK punctuation and full-width forms are what a model leaks from a Chinese source line.
_CJK_PUNCTUATION_BLOCKS = ((0x3000, 0x303F), (0xFF00, 0xFFEF))


def normalize_khmer_text(text: object) -> str:
    """Return stripped NFC text while preserving the source's Unicode content."""
    return unicodedata.normalize("NFC", "" if text is None else str(text)).strip()


def _in(cp: int, *ranges: tuple[int, int]) -> bool:
    return any(lo <= cp <= hi for lo, hi in ranges)


def _is_khmer(cp: int) -> bool:
    return _in(cp, *_KHMER_BLOCKS)


def _is_dependent(cp: int) -> bool:
    return _in(cp, _DEPENDENT) or cp == _ATTHACAN


def _script_of(char: str) -> str:
    name = unicodedata.name(char, "")
    return name.split(" ")[0] if name else f"U+{ord(char):04X}"


def khmer_problems(text: object) -> list[str]:
    """List every reason ``text`` is not acceptable Khmer dubbing text (empty means valid).

    Letters and combining marks must be Khmer or plain ASCII Latin. Thai, Chinese,
    Japanese, Korean and other scripts are rejected, as are CJK/full-width
    punctuation, control characters and structurally broken Khmer clusters.
    """
    value = normalize_khmer_text(text)
    if not value:
        return ["empty"]

    problems: list[str] = []
    foreign: dict[str, list[str]] = {}
    for char in value:
        cp = ord(char)
        category = unicodedata.category(char)
        if char in "\n\t" or char.isspace() or cp in _ZERO_WIDTH or _is_khmer(cp):
            continue
        if category[0] in "LM":
            if not (char.isascii() and char.isalpha()):
                foreign.setdefault(_script_of(char), []).append(char)
        elif _in(cp, *_CJK_PUNCTUATION_BLOCKS):
            foreign.setdefault("CJK/full-width punctuation", []).append(char)
        elif category[0] == "C" or category == "Zl" or category == "Zp":
            foreign.setdefault("control/format", []).append(f"U+{cp:04X}")
        elif category[0] == "N" and not char.isascii():
            foreign.setdefault(_script_of(char) + " digits", []).append(char)
    for script, chars in foreign.items():
        shown = "".join(dict.fromkeys(chars))[:8] if script != "control/format" else " ".join(dict.fromkeys(chars))
        problems.append(f"{script}: {shown}")

    previous = ""
    for index, char in enumerate(value):
        cp = ord(char)
        if _is_khmer(cp):
            word_start = not previous or not _is_khmer(ord(previous))
            if word_start and _is_dependent(cp):
                problems.append(f"dependent vowel/sign U+{cp:04X} with no base consonant at position {index}")
            if cp == _COENG:
                following = value[index + 1] if index + 1 < len(value) else ""
                if not following or not _in(ord(following), _CONSONANTS_AND_INDEPENDENT_VOWELS):
                    problems.append(f"coeng at position {index} is not followed by a consonant")
            if previous and ord(previous) == cp and _in(cp, _NO_REPEAT):
                problems.append(f"repeated vowel/sign U+{cp:04X} at position {index}")
        previous = char

    if not any(_in(ord(c), _CONSONANTS_AND_INDEPENDENT_VOWELS) for c in value):
        problems.append("no Khmer letters")
    return problems


def is_valid_khmer(text: object) -> bool:
    return not khmer_problems(text)
