import json

import pytest
from pydantic import ValidationError

from config import (
    ANKI_CONNECT_TIMEOUT_SECONDS,
    ANKI_CONNECT_URL,
    ANKI_CONNECT_VERSION,
    DEFAULT_DECK,
    DEFAULT_MODEL,
    MAX_CARDS_PER_REQUEST,
)
from models import (
    CardBatch,
    CardInput,
    CardUpdateBatch,
    CardUpdateInput,
    format_validation_error,
)


def test_safe_configuration_defaults():
    assert ANKI_CONNECT_URL == "http://localhost:8765"
    assert ANKI_CONNECT_VERSION == 6
    assert ANKI_CONNECT_TIMEOUT_SECONDS > 0
    assert DEFAULT_DECK == "Default"
    assert DEFAULT_MODEL == "Alpha Anki Basic"
    assert MAX_CARDS_PER_REQUEST == 100


def test_card_rejects_blank_front_and_back():
    with pytest.raises(ValidationError) as exc_info:
        CardInput(front="  ", back="\n")
    locations = {tuple(error["loc"]) for error in exc_info.value.errors()}
    assert locations == {("front",), ("back",)}


def test_card_preserves_text_and_normalizes_tags():
    front = r"Preis bei \(x < y\)?"
    back = r"\[P = S_0 - Ke^{-rT}\] & <b>Intuition</b>"
    card = CardInput(
        front=front,
        back=back,
        tags=[" finance ", "", "finance", "options"],
        source=" Lecture 1 ",
        difficulty=" bachelor ",
    )
    assert card.front == front
    assert card.back == back
    assert card.tags == ["finance", "options"]
    assert card.source == "Lecture 1"
    assert card.difficulty == "bachelor"


def test_batch_defaults_and_rejects_other_models():
    batch = CardBatch(cards=[CardInput(front="Q", back="A")])
    assert batch.deck == "Default"
    assert batch.model == "Alpha Anki Basic"
    with pytest.raises(ValidationError, match="Alpha Anki Basic"):
        CardBatch(model="Basic", cards=[CardInput(front="Q", back="A")])
    with pytest.raises(ValidationError, match="Alpha Anki Basic"):
        CardBatch(model="Einfach", cards=[CardInput(front="Q", back="A")])


def test_batch_requires_one_to_one_hundred_cards():
    card = CardInput(front="Q", back="A")
    with pytest.raises(ValidationError):
        CardBatch(cards=[])
    with pytest.raises(ValidationError):
        CardBatch(cards=[card] * 101)


def test_validation_errors_are_json_compatible_and_indexed():
    try:
        CardBatch(cards=[{"front": "", "back": "A"}])
    except ValidationError as error:
        formatted = format_validation_error(error)
    assert formatted[0]["field"] == "cards.0.front"
    assert isinstance(formatted[0]["message"], str)


def test_card_update_distinguishes_omitted_values_from_empty_tags():
    update = CardUpdateInput(note_id=7, tags=[])

    assert update.to_patch() == {"tags": []}
    assert "front" not in update.to_patch()
    assert "back" not in update.to_patch()


def test_card_update_preserves_text_and_normalizes_tags():
    update = CardUpdateInput(
        note_id=7,
        front=r"Neue Frage \(x\)",
        back="Neue Antwort",
        tags=[" mathe ", "", "mathe", "prüfung"],
    )

    assert update.to_patch() == {
        "front": r"Neue Frage \(x\)",
        "back": "Neue Antwort",
        "tags": ["mathe", "prüfung"],
    }


def test_card_update_schema_marks_patch_fields_omittable_but_non_null():
    schema = CardUpdateInput.model_json_schema()

    for field_name in ("front", "back", "tags"):
        property_schema = schema["properties"][field_name]
        assert field_name not in schema.get("required", [])
        assert "default" not in property_schema
        assert '"null"' not in json.dumps(property_schema)


@pytest.mark.parametrize(
    "payload",
    [
        {"note_id": 0, "front": "Q"},
        {"note_id": True, "front": "Q"},
        {"note_id": 1},
        {"note_id": 1, "front": None},
        {"note_id": 1, "back": "  "},
        {"note_id": 1, "tags": None},
    ],
)
def test_card_update_rejects_invalid_or_empty_patches(payload):
    with pytest.raises(ValidationError):
        CardUpdateInput(**payload)


def test_card_update_batch_requires_one_to_one_hundred_unique_notes():
    update = CardUpdateInput(note_id=1, front="Q")

    with pytest.raises(ValidationError):
        CardUpdateBatch(updates=[])
    with pytest.raises(ValidationError):
        CardUpdateBatch(updates=[update] * 101)
    with pytest.raises(ValidationError, match="mehrfach"):
        CardUpdateBatch(
            updates=[update, CardUpdateInput(note_id=1, back="A")]
        )
