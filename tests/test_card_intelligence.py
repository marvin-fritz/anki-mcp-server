from card_intelligence import (
    NoteInfo,
    classify_duplicates,
    normalize_text,
    similarity,
    summarize_tags,
)
from models import CardInput


def note(note_id, front, tags=(), back="Antwort"):
    return NoteInfo(note_id=note_id, front=front, back=back, tags=tuple(tags))


def test_normalize_text_removes_markup_entities_punctuation_and_spacing():
    assert normalize_text(" <b>ÄPFEL</b>&nbsp;–  Größe?! ") == "äpfel grösse"
    assert normalize_text("ＴＣＰ   Handshake") == "tcp handshake"


def test_similarity_uses_normalized_text():
    assert similarity("<b>Was ist TCP?</b>", "was ist tcp") == 1.0
    assert similarity("Was ist TCP?", "Erkläre UDP") < 0.78


def test_classify_duplicates_returns_exact_similar_and_unique():
    existing = [
        note(20, "Was ist TCP?", ["network"]),
        note(10, "Was ist das TCP?", ["network", "transport"]),
        note(30, "Was ist UDP?", ["network"]),
    ]
    cards = [
        CardInput(front="was ist tcp", back="A"),
        CardInput(front="Was ist ein TCP?", back="A"),
        CardInput(front="Wie funktioniert DNS?", back="A"),
    ]

    results = classify_duplicates(cards, existing)

    assert [result["classification"] for result in results] == [
        "exact",
        "similar",
        "unique",
    ]
    assert results[0]["matches"][0]["note_id"] == 20
    assert results[0]["matches"][0]["similarity"] == 1.0
    assert results[1]["matches"][0]["similarity"] >= 0.78
    assert results[2]["matches"] == []


def test_duplicate_matches_are_sorted_and_limited_to_five():
    existing = [note(note_id, "Was ist TCP" + "?" * note_id) for note_id in range(9, 0, -1)]
    card = CardInput(front="Was ist TCP", back="A")

    matches = classify_duplicates([card], existing)[0]["matches"]

    assert len(matches) == 5
    scores = [match["similarity"] for match in matches]
    assert scores == sorted(scores, reverse=True)
    tied = [match["note_id"] for match in matches if match["similarity"] == 1.0]
    assert tied == sorted(tied)


def test_tag_summary_orders_by_count_then_name_and_limits_results():
    notes = [
        note(1, "A", ["tcp", "network"]),
        note(2, "B", ["Network", "tcp"]),
        note(3, "C", ["udp"]),
    ]

    assert summarize_tags(notes, limit=2) == [
        {"tag": "tcp", "count": 2},
        {"tag": "Network", "count": 1},
    ]
