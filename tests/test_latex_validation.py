import pytest

from models import CardInput, find_latex_warnings


@pytest.mark.parametrize(
    "text",
    [
        r"Inline \(x+y\)",
        r"Block \[x+y\]",
        "Classic [$]x+y[/$]",
        "Classic block [$$]x+y[/$$]",
        r"Two \(x\) and \(y\)",
    ],
)
def test_valid_formula_delimiters_have_no_warnings(text):
    assert find_latex_warnings(text, "back") == []


@pytest.mark.parametrize(
    ("text", "delimiter"),
    [
        (r"Broken \(x+y", r"\( ... \)"),
        (r"Broken x+y\]", r"\[ ... \]"),
        ("Broken [$]x+y", "[$] ... [/$]"),
        ("Broken x+y[/$$]", "[$$] ... [/$$]"),
    ],
)
def test_broken_formula_delimiters_create_field_warning(text, delimiter):
    warnings = find_latex_warnings(text, "back")
    assert warnings[0].field == "back"
    assert warnings[0].delimiter == delimiter


@pytest.mark.parametrize(
    ("text", "delimiter"),
    [
        ("[$][$]x[/$]", "[$] ... [/$]"),
        ("[$$][$$]x[/$$]", "[$$] ... [/$$]"),
        (r"\(\(x\)", r"\( ... \)"),
        (r"\[\[x\]", r"\[ ... \]"),
    ],
)
def test_repeated_opening_delimiter_creates_warning(text, delimiter):
    warnings = find_latex_warnings(text, "back")
    assert any(warning.delimiter == delimiter for warning in warnings)


def test_card_infers_latex_and_keeps_explicit_flag():
    inferred = CardInput(front="Q", back=r"\[x\]")
    explicit = CardInput(front="Q", back="plain", contains_latex=False)
    assert inferred.contains_latex is True
    assert explicit.contains_latex is False


def test_warning_contains_card_index_without_changing_text():
    text = r"Original \frac{x}{y} and broken \(z"
    card = CardInput(front="Q", back=text)
    warnings = card.latex_warnings(card_index=3)
    assert card.back == text
    assert warnings[0]["card_index"] == 3
    assert warnings[0]["field"] == "back"
