from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from config import DEFAULT_DECK, DEFAULT_MODEL, MAX_CARDS_PER_REQUEST


@dataclass(frozen=True)
class LatexWarning:
    field: str
    delimiter: str
    message: str


DELIMITERS = (
    ("[$$]", "[/$$]", "[$$] ... [/$$]"),
    ("[$]", "[/$]", "[$] ... [/$]"),
    (r"\[", r"\]", r"\[ ... \]"),
    (r"\(", r"\)", r"\( ... \)"),
)


def _delimiters_are_balanced(text: str, opening: str, closing: str) -> bool:
    position = 0
    while position < len(text):
        open_at = text.find(opening, position)
        close_at = text.find(closing, position)
        if open_at == -1 and close_at == -1:
            break
        if close_at != -1 and (open_at == -1 or close_at < open_at):
            return False
        content_at = open_at + len(opening)
        close_at = text.find(closing, content_at)
        if close_at == -1:
            return False
        next_open_at = text.find(opening, content_at)
        if next_open_at != -1 and next_open_at < close_at:
            return False
        position = close_at + len(closing)
    return True


def find_latex_warnings(text: str, field: str) -> list[LatexWarning]:
    warnings: list[LatexWarning] = []
    for opening, closing, label in DELIMITERS:
        if not _delimiters_are_balanced(text, opening, closing):
            warnings.append(
                LatexWarning(
                    field=field,
                    delimiter=label,
                    message=(
                        "Nicht geschlossene oder falsch angeordnete "
                        f"Formelbegrenzung: {label}"
                    ),
                )
            )
    return warnings


def normalize_tags(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw_value in values:
        value = raw_value.strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _remove_schema_default(schema: dict[str, Any]) -> None:
    schema.pop("default", None)


class CardInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    front: str
    back: str
    tags: list[str] = Field(default_factory=list)
    contains_latex: bool = False
    source: str | None = None
    difficulty: str | None = None

    @field_validator("front", "back")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("darf nicht leer sein")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values: list[str]) -> list[str]:
        return normalize_tags(values)

    @field_validator("source", "difficulty")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @model_validator(mode="after")
    def infer_contains_latex(self) -> CardInput:
        if "contains_latex" not in self.model_fields_set:
            combined = self.front + "\n" + self.back
            self.contains_latex = any(
                token in combined
                for opening, closing, _ in DELIMITERS
                for token in (opening, closing)
            )
        return self

    def latex_warnings(self, card_index: int) -> list[dict[str, object]]:
        warnings = find_latex_warnings(self.front, "front")
        warnings.extend(find_latex_warnings(self.back, "back"))
        return [{"card_index": card_index, **asdict(warning)} for warning in warnings]

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


class CardUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note_id: int = Field(gt=0, strict=True)
    front: str | SkipJsonSchema[None] = Field(
        default=None, json_schema_extra=_remove_schema_default
    )
    back: str | SkipJsonSchema[None] = Field(
        default=None, json_schema_extra=_remove_schema_default
    )
    tags: list[str] | SkipJsonSchema[None] = Field(
        default=None, json_schema_extra=_remove_schema_default
    )

    @field_validator("front", "back")
    @classmethod
    def reject_blank_or_null_text(cls, value: str | None) -> str:
        if value is None or not value.strip():
            raise ValueError("darf nicht leer oder null sein")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_update_tags(cls, values: list[str] | None) -> list[str]:
        if values is None:
            raise ValueError("Tags dürfen nicht null sein")
        return normalize_tags(values)

    @model_validator(mode="after")
    def require_change(self) -> CardUpdateInput:
        if not ({"front", "back", "tags"} & self.model_fields_set):
            raise ValueError("Mindestens ein Feld muss geändert werden")
        return self

    def to_patch(self) -> dict[str, object]:
        return {
            name: getattr(self, name)
            for name in ("front", "back", "tags")
            if name in self.model_fields_set
        }


class CardUpdateBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    updates: list[CardUpdateInput] = Field(
        min_length=1, max_length=MAX_CARDS_PER_REQUEST
    )

    @model_validator(mode="after")
    def reject_duplicate_note_ids(self) -> CardUpdateBatch:
        note_ids = [update.note_id for update in self.updates]
        if len(note_ids) != len(set(note_ids)):
            raise ValueError("Eine Notiz-ID darf nicht mehrfach vorkommen")
        return self


class CardBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deck: str = DEFAULT_DECK
    model: str = DEFAULT_MODEL
    cards: list[CardInput] = Field(min_length=1, max_length=MAX_CARDS_PER_REQUEST)

    @field_validator("deck")
    @classmethod
    def normalize_deck(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Deckname darf nicht leer sein")
        return normalized

    @field_validator("model")
    @classmethod
    def require_canonical_model(cls, value: str) -> str:
        normalized = value.strip()
        if normalized != DEFAULT_MODEL:
            raise ValueError(
                f"Nur der Notiztyp {DEFAULT_MODEL} wird unterstützt"
            )
        return normalized


class SearchCardsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    deck: str | None = None
    limit: int = Field(default=20, ge=1, le=100)

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Suchtext darf nicht leer sein")
        return normalized

    @field_validator("deck")
    @classmethod
    def normalize_optional_deck(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("Deckname darf nicht leer sein")
        return normalized


class DuplicateCheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deck: str
    cards: list[CardInput] = Field(
        min_length=1, max_length=MAX_CARDS_PER_REQUEST
    )

    @field_validator("deck")
    @classmethod
    def normalize_deck(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Deckname darf nicht leer sein")
        return normalized


class DeckContextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deck: str
    limit: int = Field(default=30, ge=1, le=100)

    @field_validator("deck")
    @classmethod
    def normalize_deck(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Deckname darf nicht leer sein")
        return normalized


def format_validation_error(error: ValidationError) -> list[dict[str, object]]:
    return [
        {
            "field": ".".join(str(part) for part in item["loc"]),
            "message": item["msg"],
            "type": item["type"],
        }
        for item in error.errors(include_url=False, include_input=False)
    ]
