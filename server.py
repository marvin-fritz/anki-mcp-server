from __future__ import annotations

from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field, ValidationError

from anki_client import AnkiClient, AnkiConnectError
from config import DEFAULT_DECK, DEFAULT_MODEL, MAX_CARDS_PER_REQUEST
from models import CardBatch, CardInput, format_validation_error

CardList = Annotated[
    list[CardInput],
    Field(min_length=1, max_length=MAX_CARDS_PER_REQUEST),
]

mcp = FastMCP(
    "Anki",
    instructions=(
        "Zeige Karten zuerst mit preview_cards. Rufe add_cards erst nach "
        "ausdrücklicher Bestätigung des Nutzers auf."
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


if __name__ == "__main__":
    mcp.run()
