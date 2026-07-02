from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from numbers import Real
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from card_intelligence import NoteInfo
from config import (
    ANKI_CONNECT_TIMEOUT_SECONDS,
    ANKI_CONNECT_URL,
    ANKI_CONNECT_VERSION,
    DEFAULT_MODEL,
)
from models import CardInput

Transport = Callable[[Request, float], Any]

MODEL_FIELDS = ("Front", "Back")
MODEL_CSS = """.card {
  font-family: arial;
  font-size: 20px;
  text-align: center;
  color: black;
  background-color: white;
}
"""
MODEL_TEMPLATE_NAME = "Card 1"
MODEL_TEMPLATE_FRONT = "{{Front}}"
MODEL_TEMPLATE_BACK = "{{FrontSide}}\n\n<hr id=answer>\n\n{{Back}}"


@dataclass(frozen=True)
class NoteSnapshot:
    note_id: int
    model_name: str
    front: str | None
    back: str | None
    tags: tuple[str, ...]


class AnkiConnectError(RuntimeError):
    pass


class AnkiClient:
    def __init__(
        self,
        url: str = ANKI_CONNECT_URL,
        timeout: float = ANKI_CONNECT_TIMEOUT_SECONDS,
        transport: Transport = urlopen,
    ) -> None:
        self._validate_endpoint(url)
        if not self._timeout_is_valid(timeout):
            raise ValueError("Timeout muss eine endliche positive Zahl sein.")
        self.url = url
        self.timeout = float(timeout)
        self.transport = transport

    def request(self, action: str, params: dict[str, Any] | None = None) -> Any:
        self._validate_endpoint(self.url)
        if not self._timeout_is_valid(self.timeout):
            raise AnkiConnectError("Timeout muss eine endliche positive Zahl sein.")
        payload = {
            "action": action,
            "version": ANKI_CONNECT_VERSION,
            "params": params or {},
        }
        request = Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self.transport(request, timeout=self.timeout) as response:
                decoded = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            raise AnkiConnectError(
                "AnkiConnect ist nicht erreichbar. Bitte Anki öffnen und das Add-on prüfen."
            ) from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise AnkiConnectError("AnkiConnect lieferte ungültiges JSON.") from error

        if not isinstance(decoded, dict) or "result" not in decoded or "error" not in decoded:
            raise AnkiConnectError("Die Antwort von AnkiConnect ist ungültig.")
        if decoded["error"] is not None:
            raise AnkiConnectError(f"AnkiConnect-Fehler: {decoded['error']}")
        return decoded["result"]

    @staticmethod
    def _validate_endpoint(url: str) -> None:
        if url != ANKI_CONNECT_URL:
            raise AnkiConnectError(
                f"AnkiConnect darf nur lokal unter {ANKI_CONNECT_URL} angesprochen werden."
            )

    @staticmethod
    def _timeout_is_valid(timeout: Any) -> bool:
        return (
            not isinstance(timeout, bool)
            and isinstance(timeout, Real)
            and math.isfinite(timeout)
            and timeout > 0
        )

    def check_connection(self) -> int:
        result = self.request("version")
        if isinstance(result, bool):
            raise AnkiConnectError("Die Version von AnkiConnect ist ungültig.")
        if isinstance(result, int):
            return result
        if isinstance(result, str):
            try:
                return int(result)
            except ValueError:
                pass
        raise AnkiConnectError("Die Version von AnkiConnect ist ungültig.")

    def list_decks(self) -> list[str]:
        result = self.request("deckNames")
        if not isinstance(result, list) or not all(
            isinstance(deck, str) for deck in result
        ):
            raise AnkiConnectError("Die Deckliste von AnkiConnect ist ungültig.")
        return sorted(result)

    def create_deck(self, deck_name: str) -> int:
        result = self.request("createDeck", {"deck": deck_name})
        return self._require_integer_id(result)

    def list_models(self) -> list[str]:
        result = self.request("modelNames")
        if not isinstance(result, list) or not all(
            isinstance(model, str) for model in result
        ):
            raise AnkiConnectError("Die Modellliste von AnkiConnect ist ungültig.")
        return sorted(result)

    def get_model_field_names(self, model_name: str) -> list[str]:
        result = self.request("modelFieldNames", {"modelName": model_name})
        if not isinstance(result, list) or not all(
            isinstance(field, str) for field in result
        ):
            raise AnkiConnectError("Die Modellfelder von AnkiConnect sind ungültig.")
        return result

    def create_model(self, model_name: str) -> dict[str, Any]:
        result = self.request(
            "createModel",
            {
                "modelName": model_name,
                "inOrderFields": list(MODEL_FIELDS),
                "css": MODEL_CSS,
                "cardTemplates": [
                    {
                        "Name": MODEL_TEMPLATE_NAME,
                        "Front": MODEL_TEMPLATE_FRONT,
                        "Back": MODEL_TEMPLATE_BACK,
                    }
                ],
            },
        )
        if not isinstance(result, dict) or result.get("name") != model_name:
            raise AnkiConnectError("Das von AnkiConnect erstellte Modell ist ungültig.")
        return result

    def ensure_model(self, model_name: str) -> None:
        if model_name not in self.list_models():
            try:
                self.create_model(model_name)
            except AnkiConnectError as create_error:
                try:
                    model_exists = model_name in self.list_models()
                except AnkiConnectError:
                    raise create_error
                if not model_exists:
                    raise create_error
        fields = self.get_model_field_names(model_name)
        missing = [field for field in MODEL_FIELDS if field not in fields]
        if missing:
            joined = ", ".join(missing)
            raise AnkiConnectError(
                f"Der Notiztyp {model_name} benötigt die Felder Front und Back; "
                f"fehlend: {joined}."
            )

    @staticmethod
    def _quote_search(value: str) -> str:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'

    @classmethod
    def _build_search_query(
        cls, text: str | None = None, deck: str | None = None
    ) -> str:
        parts = [f"note:{cls._quote_search(DEFAULT_MODEL)}"]
        if deck is not None:
            parts.append(f"deck:{cls._quote_search(deck)}")
        if text is not None:
            parts.append(cls._quote_search(text))
        return " ".join(parts)

    def find_notes(self, query: str) -> list[int]:
        result = self.request("findNotes", {"query": query})
        if not isinstance(result, list) or not all(
            isinstance(note_id, int) and not isinstance(note_id, bool)
            for note_id in result
        ):
            raise AnkiConnectError("Die Notiz-IDs von AnkiConnect sind ungültig.")
        return result

    def find_model_note_ids(self, deck: str | None = None) -> list[int]:
        return self.find_notes(self._build_search_query(deck=deck))

    def get_note_snapshots(self, note_ids: list[int]) -> list[NoteSnapshot]:
        if not note_ids:
            return []
        result = self.request("notesInfo", {"notes": note_ids})
        if not isinstance(result, list):
            raise AnkiConnectError("Die Notizinformationen von AnkiConnect sind ungültig.")

        snapshots: list[NoteSnapshot] = []
        for entry in result:
            if entry == {}:
                continue
            if not isinstance(entry, dict):
                raise AnkiConnectError(
                    "Die Notizinformationen von AnkiConnect sind ungültig."
                )

            note_id = entry.get("noteId")
            model_name = entry.get("modelName")
            tags = entry.get("tags")
            fields = entry.get("fields")
            if (
                isinstance(note_id, bool)
                or not isinstance(note_id, int)
                or not isinstance(model_name, str)
                or not isinstance(tags, list)
                or not all(isinstance(tag, str) for tag in tags)
                or not isinstance(fields, dict)
            ):
                raise AnkiConnectError(
                    "Die Notizinformationen von AnkiConnect sind ungültig."
                )

            front: str | None = None
            back: str | None = None
            if model_name == DEFAULT_MODEL:
                front_field = fields.get("Front")
                back_field = fields.get("Back")
                if (
                    not isinstance(front_field, dict)
                    or not isinstance(front_field.get("value"), str)
                    or not isinstance(back_field, dict)
                    or not isinstance(back_field.get("value"), str)
                ):
                    raise AnkiConnectError(
                        "Die Notizinformationen von AnkiConnect sind ungültig."
                    )
                front = front_field["value"]
                back = back_field["value"]
            snapshots.append(
                NoteSnapshot(note_id, model_name, front, back, tuple(tags))
            )
        return snapshots

    def get_notes_info(self, note_ids: list[int]) -> list[NoteInfo]:
        return [
            NoteInfo(
                note_id=snapshot.note_id,
                front=snapshot.front,
                back=snapshot.back,
                tags=snapshot.tags,
            )
            for snapshot in self.get_note_snapshots(note_ids)
            if snapshot.model_name == DEFAULT_MODEL
            and snapshot.front is not None
            and snapshot.back is not None
        ]

    def update_note(
        self, note_id: int, front: str, back: str, tags: list[str]
    ) -> None:
        result = self.request(
            "updateNote",
            {
                "note": {
                    "id": note_id,
                    "fields": {"Front": front, "Back": back},
                    "tags": tags,
                }
            },
        )
        if result is not None:
            raise AnkiConnectError(
                "AnkiConnect bestätigte die Aktualisierung nicht."
            )

    def search_notes(
        self, text: str, deck: str | None = None, limit: int = 20
    ) -> list[NoteInfo]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("Suchlimit muss zwischen 1 und 100 liegen.")
        note_ids = self.find_notes(self._build_search_query(text=text, deck=deck))
        notes = self.get_notes_info(note_ids[:limit])
        return sorted(notes, key=lambda note: note.note_id)

    def add_card(self, deck: str, model: str, card: CardInput) -> int:
        note = {
            "deckName": deck,
            "modelName": model,
            "fields": {"Front": card.front, "Back": card.back},
            "tags": card.tags,
            "options": {"allowDuplicate": False},
        }
        result = self.request("addNote", {"note": note})
        return self._require_integer_id(result)

    @staticmethod
    def _require_integer_id(result: Any) -> int:
        if isinstance(result, bool) or not isinstance(result, int):
            raise AnkiConnectError("Die von AnkiConnect gelieferte ID ist ungültig.")
        return result
