from __future__ import annotations

import html
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Sequence

from models import CardInput


HTML_TAG = re.compile(r"<[^>]*>")
DEFAULT_SIMILARITY_THRESHOLD = 0.78
DEFAULT_MAX_MATCHES = 5


@dataclass(frozen=True)
class NoteInfo:
    note_id: int
    front: str
    back: str
    tags: tuple[str, ...]


def normalize_text(text: str) -> str:
    plain = HTML_TAG.sub(" ", html.unescape(text))
    normalized = unicodedata.normalize("NFKC", plain).casefold()
    normalized = "".join(
        character if character.isalnum() else " " for character in normalized
    )
    return " ".join(normalized.split())


def similarity(left: str, right: str) -> float:
    normalized_left = normalize_text(left)
    normalized_right = normalize_text(right)
    if not normalized_left or not normalized_right:
        return 0.0
    return SequenceMatcher(None, normalized_left, normalized_right).ratio()


def serialize_note(note: NoteInfo, score: float | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {
        "note_id": note.note_id,
        "front": note.front,
        "back": note.back,
        "tags": list(note.tags),
    }
    if score is not None:
        result["similarity"] = round(score, 4)
    return result


def classify_duplicates(
    cards: Sequence[CardInput],
    notes: Sequence[NoteInfo],
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    max_matches: int = DEFAULT_MAX_MATCHES,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for card_index, card in enumerate(cards):
        normalized_front = normalize_text(card.front)
        candidates: list[tuple[float, NoteInfo]] = []
        for note in notes:
            score = similarity(card.front, note.front)
            if score >= threshold:
                candidates.append((score, note))
        candidates.sort(key=lambda item: (-item[0], item[1].note_id))
        matches = candidates[:max_matches]
        has_exact = bool(normalized_front) and any(
            normalize_text(note.front) == normalized_front for _, note in matches
        )
        classification = "exact" if has_exact else "similar" if matches else "unique"
        results.append(
            {
                "card_index": card_index,
                "classification": classification,
                "matches": [serialize_note(note, score) for score, note in matches],
            }
        )
    return results


def summarize_tags(
    notes: Sequence[NoteInfo], limit: int = 20
) -> list[dict[str, Any]]:
    counts = Counter(tag for note in notes for tag in note.tags)
    ordered = sorted(
        counts.items(), key=lambda item: (-item[1], item[0].casefold(), item[0])
    )
    return [{"tag": tag, "count": count} for tag, count in ordered[:limit]]
