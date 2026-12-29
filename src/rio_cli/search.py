"""Finding things by what someone types: by name first, then by description."""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple


class Hit(NamedTuple):
    score: int
    """Lower is better. From ``DESCRIBED`` up, it's the description that matched."""
    label: list[int]
    note: list[int]
    """Which letters matched, to highlight."""


EXACT, INITIALS, DESCRIBED = 0, 5, 6


def match(query: str, label: str, note: str = "") -> Hit | None:
    query, text, about = query.casefold().strip(), label.casefold(), note.casefold()
    if not query or text == query:
        return Hit(EXACT, list(range(len(query))), [])
    at = text.find(query)
    if at >= 0:
        score = 1 if at == 0 else 2 if not text[at - 1].isalnum() else 3
        return Hit(score, list(range(at, at + len(query))), [])
    words = query.split()
    if all(word in text for word in words):
        return Hit(4, _letters(words, text), [])
    if letters := _initials(query.replace(" ", ""), text):
        return Hit(INITIALS, letters, [])
    if all(word in text or word in about for word in words):
        return Hit(DESCRIBED, _letters(words, text), _letters(words, about))
    return None


def _letters(words: list[str], text: str) -> list[int]:
    return sorted({text.find(w) + i for w in words if w in text for i in range(len(w))})


def _initials(query: str, text: str) -> list[int] | None:
    """The starts of words, as in ``s16so`` for S16 Superstars Off."""
    letters: list[int] = []
    for char in query:
        start = letters[-1] + 1 if letters else 0
        if letters and text[start : start + 1] == char:
            letters.append(start)
            continue
        for at in range(start, len(text)):
            if text[at] == char and (at == 0 or not text[at - 1].isalnum()):
                letters.append(at)
                break
        else:
            return None
    return letters


def best(hits: Iterable[Hit]) -> bool:
    """Whether any hit is a proper match, which makes initials only noise."""
    return any(hit.score < INITIALS for hit in hits)
