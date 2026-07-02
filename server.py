from __future__ import annotations

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field, ValidationError

from anki_client import AnkiClient, AnkiConnectError
from card_intelligence import (
    NoteInfo,
    classify_duplicates,
    serialize_note,
    similarity,
    summarize_tags,
)
from config import DEFAULT_DECK, DEFAULT_MODEL, MAX_CARDS_PER_REQUEST
from models import (
    CardBatch,
    CardInput,
    CardUpdateBatch,
    CardUpdateInput,
    DeckContextInput,
    DuplicateCheckInput,
    SearchCardsInput,
    format_validation_error,
)

CardList = Annotated[
    list[CardInput],
    Field(min_length=1, max_length=MAX_CARDS_PER_REQUEST),
]
UpdateList = Annotated[
    list[CardUpdateInput],
    Field(min_length=1, max_length=MAX_CARDS_PER_REQUEST),
]
MAX_ANALYSIS_NOTES = 5_000
TRUNCATION_WARNING = (
    "Das Deck enthält mehr als 5000 passende Notizen. "
    "Die Analyse wurde auf die ersten 5000 begrenzt."
)

mcp = FastMCP(
    "Anki",
    instructions=(
        "Nutze get_deck_context vor der Kartenerstellung und prüfe neue Karten "
        "mit check_duplicates. Zeige neue Karten anschließend mit preview_cards. "
        "Rufe add_cards oder update_cards erst nach ausdrücklicher Bestätigung "
        "des Nutzers auf."
    ),
)


def _client(client: AnkiClient | None) -> AnkiClient:
    return client if client is not None else AnkiClient()


def _parse_batch(
    deck: str,
    model: str,
    cards: list[dict[str, Any]],
) -> tuple[CardBatch | None, list[dict[str, object]] | None]:
    try:
        return CardBatch(deck=deck, model=model, cards=cards), None
    except ValidationError as error:
        return None, format_validation_error(error)


def _warnings(batch: CardBatch) -> list[dict[str, object]]:
    return [
        warning
        for index, card in enumerate(batch.cards)
        for warning in card.latex_warnings(index)
    ]


def check_anki_connection_impl(
    client: AnkiClient | None = None,
) -> dict[str, Any]:
    """Prüft, ob das lokale AnkiConnect erreichbar ist."""
    try:
        return {"connected": True, "version": _client(client).check_connection()}
    except AnkiConnectError as error:
        return {"connected": False, "error": str(error)}


def list_decks_impl(client: AnkiClient | None = None) -> dict[str, Any]:
    """Listet vorhandene Anki-Decks auf."""
    try:
        return {"success": True, "decks": sorted(_client(client).list_decks())}
    except AnkiConnectError as error:
        return {"success": False, "decks": [], "error": str(error)}


def create_deck_impl(
    deck_name: str,
    client: AnkiClient | None = None,
) -> dict[str, Any]:
    """Erstellt ein Deck, nachdem sein Name validiert wurde."""
    batch, errors = _parse_batch(
        deck_name,
        DEFAULT_MODEL,
        [{"front": "validation", "back": "validation"}],
    )
    if errors:
        return {"success": False, "errors": errors}

    assert batch is not None
    try:
        deck_id = _client(client).create_deck(batch.deck)
        return {"success": True, "deck": batch.deck, "deck_id": deck_id}
    except AnkiConnectError as error:
        return {"success": False, "deck": batch.deck, "error": str(error)}


def preview_cards_impl(
    deck: str = DEFAULT_DECK,
    model: str = DEFAULT_MODEL,
    cards: list[dict[str, Any]] | None = None,
    client: AnkiClient | None = None,
) -> dict[str, Any]:
    """Validiert und zeigt Karten an, ohne etwas in Anki zu speichern."""
    del client
    batch, errors = _parse_batch(deck, model, cards or [])
    if errors:
        return {"success": False, "saved": False, "errors": errors}

    assert batch is not None
    return {
        "success": True,
        "deck": batch.deck,
        "model": batch.model,
        "count": len(batch.cards),
        "cards": [card.to_dict() for card in batch.cards],
        "warnings": _warnings(batch),
        "saved": False,
    }


def add_cards_impl(
    deck: str = DEFAULT_DECK,
    model: str = DEFAULT_MODEL,
    cards: list[dict[str, Any]] | None = None,
    client: AnkiClient | None = None,
) -> dict[str, Any]:
    """Speichert validierte Karten erst nach ausdrücklicher Nutzerbestätigung."""
    batch, errors = _parse_batch(deck, model, cards or [])
    if errors:
        return {
            "success": False,
            "created": 0,
            "failed": 0,
            "note_ids": [],
            "errors": errors,
        }

    assert batch is not None
    warnings = _warnings(batch)
    anki = _client(client)
    try:
        anki.ensure_model(batch.model)
        if batch.deck not in anki.list_decks():
            anki.create_deck(batch.deck)
    except AnkiConnectError as error:
        return {
            "success": False,
            "created": 0,
            "failed": len(batch.cards),
            "note_ids": [],
            "errors": [{"error": str(error)}],
            "warnings": warnings,
        }

    note_ids: list[int] = []
    card_errors: list[dict[str, object]] = []
    for index, card in enumerate(batch.cards):
        try:
            note_ids.append(anki.add_card(batch.deck, batch.model, card))
        except AnkiConnectError as error:
            card_errors.append({"card_index": index, "error": str(error)})

    return {
        "success": not card_errors,
        "created": len(note_ids),
        "failed": len(card_errors),
        "note_ids": note_ids,
        "errors": card_errors,
        "warnings": warnings,
    }


def update_cards_impl(
    updates: list[dict[str, Any]] | None,
    client: AnkiClient | None = None,
) -> dict[str, Any]:
    """Aktualisiert bestätigte bestehende Karten direkt in Anki."""
    try:
        batch = CardUpdateBatch(updates=updates or [])
    except ValidationError as error:
        return {
            "success": False,
            "updated": 0,
            "failed": 0,
            "note_ids": [],
            "errors": format_validation_error(error),
            "warnings": [],
        }

    anki = _client(client)
    try:
        snapshots = anki.get_note_snapshots(
            [update.note_id for update in batch.updates]
        )
    except AnkiConnectError as error:
        return {
            "success": False,
            "updated": 0,
            "failed": len(batch.updates),
            "note_ids": [],
            "errors": [
                {
                    "update_index": index,
                    "note_id": update.note_id,
                    "error": str(error),
                }
                for index, update in enumerate(batch.updates)
            ],
            "warnings": [],
        }

    by_id = {snapshot.note_id: snapshot for snapshot in snapshots}
    valid: list[tuple[int, int, CardInput]] = []
    errors: list[dict[str, object]] = []
    warnings: list[dict[str, object]] = []
    for index, update in enumerate(batch.updates):
        snapshot = by_id.get(update.note_id)
        if snapshot is None:
            errors.append(
                {
                    "update_index": index,
                    "note_id": update.note_id,
                    "error": "Notiz nicht gefunden",
                }
            )
            continue
        if snapshot.model_name != DEFAULT_MODEL:
            errors.append(
                {
                    "update_index": index,
                    "note_id": update.note_id,
                    "error": f"Nur {DEFAULT_MODEL} darf bearbeitet werden",
                }
            )
            continue

        patch = update.to_patch()
        if snapshot.front is None or snapshot.back is None:
            errors.append(
                {
                    "update_index": index,
                    "note_id": update.note_id,
                    "error": "Notiz besitzt keine gültigen Front-/Back-Felder",
                }
            )
            continue
        front = patch["front"] if "front" in patch else snapshot.front
        back = patch["back"] if "back" in patch else snapshot.back
        tags = patch["tags"] if "tags" in patch else list(snapshot.tags)
        assert isinstance(front, str)
        assert isinstance(back, str)
        assert isinstance(tags, list)
        try:
            after = CardInput(front=front, back=back, tags=tags)
        except ValidationError as error:
            errors.append(
                {
                    "update_index": index,
                    "note_id": update.note_id,
                    "error": "Ungültiger Karteninhalt",
                    "details": format_validation_error(error),
                }
            )
            continue
        formula_warnings = after.latex_warnings(index)
        if formula_warnings:
            for warning in formula_warnings:
                warning["update_index"] = warning.pop("card_index")
            warnings.extend(formula_warnings)
            errors.append(
                {
                    "update_index": index,
                    "note_id": update.note_id,
                    "error": "Ungültige Formelbegrenzung",
                }
            )
            continue
        valid.append((index, update.note_id, after))

    note_ids: list[int] = []
    for index, note_id, after in valid:
        try:
            anki.update_note(note_id, after.front, after.back, after.tags)
            note_ids.append(note_id)
        except AnkiConnectError as error:
            errors.append(
                {
                    "update_index": index,
                    "note_id": note_id,
                    "error": str(error),
                }
            )

    errors.sort(key=lambda item: int(item.get("update_index", -1)))
    return {
        "success": not errors,
        "updated": len(note_ids),
        "failed": len(batch.updates) - len(note_ids),
        "note_ids": note_ids,
        "errors": errors,
        "warnings": warnings,
    }


def search_cards_impl(
    text: str,
    deck: str | None = None,
    limit: int = 20,
    client: AnkiClient | None = None,
) -> dict[str, Any]:
    """Sucht lesend nach Karten und sortiert Treffer nach Frontähnlichkeit."""
    try:
        request = SearchCardsInput(text=text, deck=deck, limit=limit)
    except ValidationError as error:
        return {
            "success": False,
            "count": 0,
            "results": [],
            "errors": format_validation_error(error),
        }

    try:
        notes = _client(client).search_notes(
            request.text, request.deck, request.limit
        )
    except AnkiConnectError as error:
        return {
            "success": False,
            "count": 0,
            "results": [],
            "errors": [{"error": str(error)}],
        }

    ranked = sorted(
        ((similarity(request.text, note.front), note) for note in notes),
        key=lambda item: (-item[0], item[1].note_id),
    )
    results = [serialize_note(note, score) for score, note in ranked]
    return {"success": True, "count": len(results), "results": results}


def _analysis_notes(
    deck: str, client: AnkiClient | None
) -> tuple[list[NoteInfo], int, bool]:
    anki = _client(client)
    note_ids = anki.find_model_note_ids(deck)
    total = len(note_ids)
    truncated = total > MAX_ANALYSIS_NOTES
    notes = anki.get_notes_info(note_ids[:MAX_ANALYSIS_NOTES])
    return notes, total, truncated


def check_duplicates_impl(
    deck: str,
    cards: list[dict[str, Any]] | None,
    client: AnkiClient | None = None,
) -> dict[str, Any]:
    """Prüft Karten lesend auf exakte oder lexikalisch ähnliche Frontseiten."""
    try:
        request = DuplicateCheckInput(deck=deck, cards=cards or [])
    except ValidationError as error:
        return {
            "success": False,
            "results": [],
            "errors": format_validation_error(error),
        }

    try:
        notes, total, truncated = _analysis_notes(request.deck, client)
    except AnkiConnectError as error:
        return {
            "success": False,
            "deck": request.deck,
            "results": [],
            "errors": [{"error": str(error)}],
        }

    results = classify_duplicates(request.cards, notes)
    return {
        "success": True,
        "deck": request.deck,
        "count": len(results),
        "results": results,
        "total_existing_notes": total,
        "truncated": truncated,
        "warnings": [TRUNCATION_WARNING] if truncated else [],
    }


def get_deck_context_impl(
    deck: str,
    limit: int = 30,
    client: AnkiClient | None = None,
) -> dict[str, Any]:
    """Liefert lesend eine Kartenstichprobe und häufige Tags eines Decks."""
    try:
        request = DeckContextInput(deck=deck, limit=limit)
    except ValidationError as error:
        return {
            "success": False,
            "cards": [],
            "top_tags": [],
            "errors": format_validation_error(error),
        }

    try:
        notes, total, truncated = _analysis_notes(request.deck, client)
    except AnkiConnectError as error:
        return {
            "success": False,
            "deck": request.deck,
            "cards": [],
            "top_tags": [],
            "errors": [{"error": str(error)}],
        }

    ordered_notes = sorted(notes, key=lambda note: note.note_id)
    return {
        "success": True,
        "deck": request.deck,
        "total_notes": total,
        "cards": [
            serialize_note(note) for note in ordered_notes[: request.limit]
        ],
        "top_tags": summarize_tags(notes),
        "truncated": truncated,
        "warnings": [TRUNCATION_WARNING] if truncated else [],
    }


@mcp.tool()
def check_anki_connection() -> dict[str, Any]:
    """Prüft, ob das lokale AnkiConnect erreichbar ist."""
    return check_anki_connection_impl()


@mcp.tool()
def list_decks() -> dict[str, Any]:
    """Listet vorhandene Anki-Decks auf."""
    return list_decks_impl()


@mcp.tool()
def create_deck(deck_name: str) -> dict[str, Any]:
    """Erstellt ein neues Anki-Deck."""
    return create_deck_impl(deck_name)


@mcp.tool()
def preview_cards(
    cards: CardList,
    deck: str = DEFAULT_DECK,
    model: str = DEFAULT_MODEL,
) -> dict[str, Any]:
    """Validiert Karten und zeigt sie an, ohne etwas zu speichern."""
    return preview_cards_impl(
        deck,
        model,
        [card.model_dump() for card in cards],
    )


@mcp.tool()
def add_cards(
    cards: CardList,
    deck: str = DEFAULT_DECK,
    model: str = DEFAULT_MODEL,
) -> dict[str, Any]:
    """Speichert Karten nach ausdrücklicher Bestätigung des Nutzers."""
    return add_cards_impl(
        deck,
        model,
        [card.model_dump() for card in cards],
    )


@mcp.tool()
def update_cards(updates: UpdateList) -> dict[str, Any]:
    """Aktualisiert Karten erst nach ausdrücklicher Bestätigung des Nutzers."""
    return update_cards_impl(
        [update.model_dump(exclude_unset=True) for update in updates]
    )


@mcp.tool()
def search_cards(
    text: Annotated[str, Field(min_length=1)],
    deck: str | None = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    """Sucht vorhandene Karten optional innerhalb eines Decks."""
    return search_cards_impl(text, deck, limit)


@mcp.tool()
def check_duplicates(
    cards: CardList,
    deck: Annotated[str, Field(min_length=1)],
) -> dict[str, Any]:
    """Prüft neue Karten lesend auf exakte und ähnliche Frontseiten."""
    return check_duplicates_impl(
        deck,
        [card.model_dump() for card in cards],
    )


@mcp.tool()
def get_deck_context(
    deck: Annotated[str, Field(min_length=1)],
    limit: Annotated[int, Field(ge=1, le=100)] = 30,
) -> dict[str, Any]:
    """Liefert eine lesende Stichprobe und häufige Tags eines Decks."""
    return get_deck_context_impl(deck, limit)


if __name__ == "__main__":
    mcp.run()
