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
from models import CardBatch, CardInput, format_validation_error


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
