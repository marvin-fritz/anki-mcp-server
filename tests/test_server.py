import asyncio
import json
from pathlib import Path

import pytest

import server as server_module
from anki_client import AnkiConnectError, NoteSnapshot
from card_intelligence import NoteInfo
from server import (
    add_cards_impl as add_cards,
    check_anki_connection_impl as check_anki_connection,
    check_duplicates_impl as check_duplicates,
    create_deck_impl as create_deck,
    get_deck_context_impl as get_deck_context,
    list_decks_impl as list_decks,
    mcp,
    preview_cards_impl as preview_cards,
    search_cards_impl as search_cards,
    update_cards_impl as update_cards,
)


class FakeClient:
    def __init__(
        self,
        decks=None,
        fail_indices=None,
        setup_error=None,
        search_results=None,
        note_ids=None,
        note_infos=None,
        snapshots=None,
        update_fail_ids=None,
    ):
        self.decks = list(decks or [])
        self.fail_indices = set(fail_indices or [])
        self.setup_error = setup_error
        self.added = []
        self.created_decks = []
        self.calls = []
        self.search_results = list(search_results or [])
        self.note_ids = list(note_ids or [])
        self.note_infos = list(note_infos or [])
        self.snapshots = list(snapshots or [])
        self.update_fail_ids = set(update_fail_ids or [])

    def check_connection(self):
        return 6

    def ensure_model(self, model):
        self.calls.append(("ensure_model", model))
        if self.setup_error:
            raise AnkiConnectError(self.setup_error)

    def list_decks(self):
        self.calls.append(("list_decks",))
        return self.decks

    def create_deck(self, deck):
        self.calls.append(("create_deck", deck))
        self.created_decks.append(deck)
        self.decks.append(deck)
        return 42

    def add_card(self, deck, model, card):
        self.calls.append(("add_card", deck, model))
        index = len(self.added)
        self.added.append(card)
        if index in self.fail_indices:
            raise AnkiConnectError("duplicate")
        return 100 + index

    def search_notes(self, text, deck=None, limit=20):
        self.calls.append(("search_notes", text, deck, limit))
        return self.search_results

    def find_model_note_ids(self, deck=None):
        self.calls.append(("find_model_note_ids", deck))
        return self.note_ids

    def get_notes_info(self, note_ids):
        self.calls.append(("get_notes_info", list(note_ids)))
        selected_ids = set(note_ids)
        return [note for note in self.note_infos if note.note_id in selected_ids]

    def get_note_snapshots(self, note_ids):
        self.calls.append(("get_note_snapshots", list(note_ids)))
        selected = set(note_ids)
        return [item for item in self.snapshots if item.note_id in selected]

    def update_note(self, note_id, front, back, tags):
        self.calls.append(("update_note", note_id, front, back, list(tags)))
        if note_id in self.update_fail_ids:
            raise AnkiConnectError("update failed")


def sample_cards():
    return [
        {"front": "Q1", "back": r"A1 \[x\]", "tags": ["math"]},
        {"front": "Q2", "back": "A2"},
    ]


def test_connection_deck_tools_and_errors():
    client = FakeClient(decks=["Z", "Default"])
    assert check_anki_connection(client=client) == {"connected": True, "version": 6}
    assert list_decks(client=client) == {"success": True, "decks": ["Default", "Z"]}
    assert create_deck(" Study ", client=client)["deck"] == "Study"

    failing = FakeClient()
    failing.check_connection = lambda: (_ for _ in ()).throw(
        AnkiConnectError("offline")
    )
    assert check_anki_connection(client=failing) == {
        "connected": False,
        "error": "offline",
    }


@pytest.mark.parametrize("version", [5, 7])
def test_connection_passes_through_reported_anki_version(version):
    client = FakeClient()
    client.check_connection = lambda: version

    assert check_anki_connection(client=client) == {
        "connected": True,
        "version": version,
    }


def test_list_decks_reports_setup_failure_without_raising():
    client = FakeClient()
    client.list_decks = lambda: (_ for _ in ()).throw(AnkiConnectError("offline"))

    assert list_decks(client=client) == {
        "success": False,
        "decks": [],
        "error": "offline",
    }


def test_preview_is_normalized_and_never_uses_client(monkeypatch):
    class ExplodingClient:
        def __init__(self):
            raise AssertionError("preview instantiated Anki client")

    monkeypatch.setattr(server_module, "AnkiClient", ExplodingClient)
    result = preview_cards(" Study ", "Alpha Anki Basic", sample_cards())
    assert result["saved"] is False
    assert result["deck"] == "Study"
    assert result["count"] == 2
    assert result["cards"][0]["back"] == sample_cards()[0]["back"]


def test_preview_reports_indexed_validation_errors_and_warnings():
    invalid = preview_cards(
        "Default", "Alpha Anki Basic", [{"front": "", "back": "A"}]
    )
    assert invalid["success"] is False
    assert invalid["errors"][0]["field"] == "cards.0.front"

    warning = preview_cards(
        "Default", "Alpha Anki Basic", [{"front": "Q", "back": r"\(broken"}]
    )
    assert warning["warnings"][0]["card_index"] == 0


def test_add_cards_validates_before_client_use(monkeypatch):
    class ExplodingClient:
        def __init__(self):
            raise AssertionError("invalid input reached Anki client")

    monkeypatch.setattr(server_module, "AnkiClient", ExplodingClient)
    result = add_cards(
        "Default", "Alpha Anki Basic", [{"front": "", "back": "A"}]
    )
    assert result["success"] is False
    assert result["created"] == 0
    assert result["errors"][0]["field"] == "cards.0.front"


def test_add_cards_creates_deck_and_reports_partial_failure():
    client = FakeClient(decks=["Default"], fail_indices={1})
    result = add_cards("Study", "Alpha Anki Basic", sample_cards(), client=client)
    assert client.created_decks == ["Study"]
    assert len(client.added) == 2
    assert result["success"] is False
    assert result["created"] == 1
    assert result["failed"] == 1
    assert result["note_ids"] == [100]
    assert result["errors"] == [{"card_index": 1, "error": "duplicate"}]


def test_add_cards_ensures_model_before_deck_and_notes():
    client = FakeClient(decks=[])
    result = add_cards("Study", "Alpha Anki Basic", sample_cards(), client=client)
    assert result["created"] == 2
    assert client.calls == [
        ("ensure_model", "Alpha Anki Basic"),
        ("list_decks",),
        ("create_deck", "Study"),
        ("add_card", "Study", "Alpha Anki Basic"),
        ("add_card", "Study", "Alpha Anki Basic"),
    ]


def test_model_setup_failure_prevents_deck_and_note_writes():
    client = FakeClient(decks=[], setup_error="Modellfelder fehlen")
    result = add_cards("Study", "Alpha Anki Basic", sample_cards(), client=client)
    assert result["success"] is False
    assert result["created"] == 0
    assert result["failed"] == 2
    assert result["errors"] == [{"error": "Modellfelder fehlen"}]
    assert client.calls == [("ensure_model", "Alpha Anki Basic")]
    assert client.created_decks == []
    assert client.added == []


def test_preview_uses_canonical_model_without_client_access():
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError("preview touched Anki client")

    result = preview_cards(
        "Default",
        "Alpha Anki Basic",
        sample_cards(),
        client=ExplodingClient(),
    )
    assert result["success"] is True
    assert result["model"] == "Alpha Anki Basic"


def test_add_cards_reports_deck_setup_failure_without_adding_cards():
    client = FakeClient(decks=[])
    client.create_deck = lambda deck: (_ for _ in ()).throw(
        AnkiConnectError("setup failed")
    )

    result = add_cards("Study", "Alpha Anki Basic", sample_cards(), client=client)

    assert result["success"] is False
    assert result["created"] == 0
    assert result["failed"] == 2
    assert result["note_ids"] == []
    assert result["errors"] == [{"error": "setup failed"}]
    assert client.added == []


def test_add_cards_continues_after_a_middle_card_fails():
    cards = [
        {"front": "Q1", "back": "A1"},
        {"front": "Q2", "back": "A2"},
        {"front": "Q3", "back": "A3"},
    ]
    client = FakeClient(decks=["Default"], fail_indices={1})

    result = add_cards("Default", "Alpha Anki Basic", cards, client=client)

    assert len(client.added) == 3
    assert result["created"] == 2
    assert result["failed"] == 1
    assert result["note_ids"] == [100, 102]
    assert result["errors"] == [{"card_index": 1, "error": "duplicate"}]


def test_update_cards_preserves_omitted_fields_and_can_clear_tags():
    client = FakeClient(
        snapshots=[
            NoteSnapshot(
                7,
                "Alpha Anki Basic",
                "Alte Frage",
                "Alte Antwort",
                ("alt",),
            ),
        ]
    )

    result = update_cards(
        [{"note_id": 7, "back": r"Neu \[x^2\]", "tags": []}],
        client=client,
    )

    assert result == {
        "success": True,
        "updated": 1,
        "failed": 0,
        "note_ids": [7],
        "errors": [],
        "warnings": [],
    }
    assert client.calls == [
        ("get_note_snapshots", [7]),
        ("update_note", 7, "Alte Frage", r"Neu \[x^2\]", []),
    ]


def test_update_cards_preflights_missing_foreign_and_invalid_formula_notes():
    client = FakeClient(
        snapshots=[
            NoteSnapshot(2, "Einfach", None, None, ()),
            NoteSnapshot(3, "Alpha Anki Basic", "Q", "A", ()),
            NoteSnapshot(4, "Alpha Anki Basic", "Q4", "A4", ()),
        ]
    )

    result = update_cards(
        [
            {"note_id": 1, "front": "missing"},
            {"note_id": 2, "front": "foreign"},
            {"note_id": 3, "back": r"broken \[x"},
            {"note_id": 4, "front": "Valid"},
        ],
        client=client,
    )

    assert result["updated"] == 1
    assert result["failed"] == 3
    assert result["note_ids"] == [4]
    assert [error["update_index"] for error in result["errors"]] == [0, 1, 2]
    assert [call[0] for call in client.calls] == [
        "get_note_snapshots",
        "update_note",
    ]


def test_update_cards_reports_each_note_when_snapshot_preflight_fails():
    client = FakeClient()

    def fail_snapshot_lookup(note_ids):
        client.calls.append(("get_note_snapshots", list(note_ids)))
        raise AnkiConnectError("offline")

    client.get_note_snapshots = fail_snapshot_lookup

    result = update_cards(
        [
            {"note_id": 7, "front": "Neu"},
            {"note_id": 9, "tags": []},
        ],
        client=client,
    )

    assert result == {
        "success": False,
        "updated": 0,
        "failed": 2,
        "note_ids": [],
        "errors": [
            {"update_index": 0, "note_id": 7, "error": "offline"},
            {"update_index": 1, "note_id": 9, "error": "offline"},
        ],
        "warnings": [],
    }
    assert client.calls == [("get_note_snapshots", [7, 9])]


def test_update_cards_blocks_all_malformed_delimiters_including_preserved_fields():
    client = FakeClient(
        snapshots=[
            NoteSnapshot(1, "Alpha Anki Basic", "bad [$$]x", "A", ()),
            NoteSnapshot(2, "Alpha Anki Basic", "Q", "bad [$]x", ()),
            NoteSnapshot(3, "Alpha Anki Basic", r"bad \[x", "A", ()),
            NoteSnapshot(4, "Alpha Anki Basic", "Q", r"bad \(x", ()),
        ]
    )

    result = update_cards(
        [
            {"note_id": 1, "back": "Neu"},
            {"note_id": 2, "front": "Neu"},
            {"note_id": 3, "tags": ["neu"]},
            {"note_id": 4, "tags": []},
        ],
        client=client,
    )

    assert result["success"] is False
    assert result["updated"] == 0
    assert result["failed"] == 4
    assert result["note_ids"] == []
    assert [error["update_index"] for error in result["errors"]] == [0, 1, 2, 3]
    assert {warning["delimiter"] for warning in result["warnings"]} == {
        "[$$] ... [/$$]",
        "[$] ... [/$]",
        r"\[ ... \]",
        r"\( ... \)",
    }
    assert client.calls == [("get_note_snapshots", [1, 2, 3, 4])]


def test_update_cards_continues_after_middle_transport_failure():
    client = FakeClient(
        snapshots=[
            NoteSnapshot(note_id, "Alpha Anki Basic", f"Q{note_id}", "A", ())
            for note_id in (1, 2, 3)
        ],
        update_fail_ids={2},
    )

    result = update_cards(
        [{"note_id": note_id, "back": "Neu"} for note_id in (1, 2, 3)],
        client=client,
    )

    assert result["success"] is False
    assert result["updated"] == 2
    assert result["failed"] == 1
    assert result["note_ids"] == [1, 3]
    assert result["errors"] == [
        {"update_index": 1, "note_id": 2, "error": "update failed"}
    ]


def test_invalid_update_batch_never_touches_client():
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError("invalid input touched Anki")

    result = update_cards(
        [{"note_id": 1}, {"note_id": 1, "front": "Q"}],
        client=ExplodingClient(),
    )

    assert result["success"] is False
    assert result["updated"] == 0


def test_more_than_one_hundred_cards_are_rejected_before_client_use():
    client = FakeClient()
    result = add_cards(
        "Default",
        "Alpha Anki Basic",
        [{"front": "Q", "back": "A"}] * 101,
        client=client,
    )
    assert result["success"] is False
    assert result["created"] == 0
    assert client.created_decks == []
    assert client.added == []


def test_search_cards_ranks_results_and_is_read_only():
    client = FakeClient(
        search_results=[
            NoteInfo(2, "TCP-Verbindung", "Antwort 2", ("netz",)),
            NoteInfo(1, "Was ist TCP?", "Antwort 1", ("tcp",)),
        ]
    )

    result = search_cards("Was ist TCP?", deck="Netze", limit=10, client=client)

    assert result["success"] is True
    assert result["count"] == 2
    assert [item["note_id"] for item in result["results"]] == [1, 2]
    assert result["results"][0]["similarity"] == 1.0
    assert client.calls == [("search_notes", "Was ist TCP?", "Netze", 10)]
    assert client.added == []
    assert client.created_decks == []


@pytest.mark.parametrize(
    ("function", "args"),
    [
        (search_cards, (" ",)),
        (check_duplicates, (" ", sample_cards())),
        (get_deck_context, (" ",)),
    ],
)
def test_read_tools_validate_before_client_access(function, args):
    class ExplodingClient:
        def __getattribute__(self, name):
            raise AssertionError("invalid input touched Anki client")

    result = function(*args, client=ExplodingClient())

    assert result["success"] is False
    assert result["errors"]


def test_search_cards_reports_anki_errors_without_raising():
    client = FakeClient()
    client.search_notes = lambda *args: (_ for _ in ()).throw(
        AnkiConnectError("offline")
    )

    result = search_cards("TCP", client=client)

    assert result == {
        "success": False,
        "count": 0,
        "results": [],
        "errors": [{"error": "offline"}],
    }


def test_duplicate_check_classifies_cards_and_caps_large_decks():
    note_ids = list(range(1, 5002))
    client = FakeClient(
        note_ids=note_ids,
        note_infos=[
            NoteInfo(1, "Was ist TCP?", "A", ("netz",)),
            NoteInfo(2, "Was ist das TCP-Protokoll?", "B", ("netz",)),
        ],
    )
    cards = [
        {"front": "Was ist TCP?", "back": "Neu"},
        {"front": "Völlig anderes Thema", "back": "Neu"},
    ]

    result = check_duplicates("Netze", cards, client=client)

    assert result["success"] is True
    assert result["total_existing_notes"] == 5001
    assert result["truncated"] is True
    assert result["warnings"]
    assert [item["classification"] for item in result["results"]] == [
        "exact",
        "unique",
    ]
    assert client.calls[0] == ("find_model_note_ids", "Netze")
    assert client.calls[1][0] == "get_notes_info"
    assert len(client.calls[1][1]) == 5000
    assert client.added == []
    assert client.created_decks == []


def test_deck_context_returns_sample_and_tag_summary():
    client = FakeClient(
        note_ids=[3, 1, 2],
        note_infos=[
            NoteInfo(3, "C", "3", ("b",)),
            NoteInfo(1, "A", "1", ("a", "b")),
            NoteInfo(2, "B", "2", ("a",)),
        ],
    )

    result = get_deck_context("Netze", limit=2, client=client)

    assert result["success"] is True
    assert result["total_notes"] == 3
    assert result["truncated"] is False
    assert [card["note_id"] for card in result["cards"]] == [1, 2]
    assert result["top_tags"] == [
        {"tag": "a", "count": 2},
        {"tag": "b", "count": 2},
    ]
    assert result["warnings"] == []
    assert client.added == []
    assert client.created_decks == []


def test_preview_rejects_more_than_one_hundred_cards_without_network(monkeypatch):
    class ExplodingClient:
        def __init__(self):
            raise AssertionError("oversized preview instantiated Anki client")

    monkeypatch.setattr(server_module, "AnkiClient", ExplodingClient)
    result = preview_cards(
        "Default",
        "Alpha Anki Basic",
        [{"front": "Q", "back": "A"}] * 101,
    )

    assert result["success"] is False
    assert result["saved"] is False
    assert result["errors"][0]["field"] == "cards"


def test_fastmcp_server_and_public_schemas_are_registered():
    assert mcp.name == "Anki"
    tools = asyncio.run(mcp.list_tools())
    assert {tool.name for tool in tools} == {
        "check_anki_connection",
        "list_decks",
        "create_deck",
        "preview_cards",
        "add_cards",
        "search_cards",
        "check_duplicates",
        "get_deck_context",
        "update_cards",
    }
    for tool in tools:
        assert "client" not in tool.inputSchema.get("properties", {})


@pytest.mark.parametrize("tool_name", ["preview_cards", "add_cards"])
def test_card_tool_input_schema_is_self_describing(tool_name):
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    schema = tools[tool_name].inputSchema

    assert schema["properties"]["model"]["default"] == "Alpha Anki Basic"
    assert "cards" in schema["required"]
    cards_schema = schema["properties"]["cards"]
    assert cards_schema["type"] == "array"
    assert cards_schema["minItems"] == 1
    assert cards_schema["maxItems"] == 100

    item_schema = cards_schema["items"]
    if "$ref" in item_schema:
        item_schema = schema["$defs"][item_schema["$ref"].rsplit("/", 1)[-1]]
    assert item_schema["type"] == "object"
    assert item_schema["additionalProperties"] is False
    assert set(item_schema["required"]) == {"front", "back"}
    properties = item_schema["properties"]
    assert properties["front"]["type"] == "string"
    assert properties["back"]["type"] == "string"
    assert properties["tags"]["type"] == "array"
    assert properties["tags"]["items"]["type"] == "string"
    assert properties["contains_latex"]["type"] == "boolean"
    for optional_text_field in ("source", "difficulty"):
        assert optional_text_field not in item_schema["required"]
        assert {choice["type"] for choice in properties[optional_text_field]["anyOf"]} == {
            "string",
            "null",
        }


def test_confirmation_policy_is_exposed_to_mcp_clients():
    assert "Bestätigung" in mcp.instructions
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    assert "Bestätigung" in tools["add_cards"].description


def test_update_cards_schema_and_confirmation_policy_are_public():
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    schema = tools["update_cards"].inputSchema

    assert set(schema["required"]) == {"updates"}
    assert schema["properties"]["updates"]["minItems"] == 1
    assert schema["properties"]["updates"]["maxItems"] == 100
    assert "Bestätigung" in tools["update_cards"].description
    assert "update_cards" in mcp.instructions

    item_schema = schema["properties"]["updates"]["items"]
    if "$ref" in item_schema:
        item_schema = schema["$defs"][item_schema["$ref"].rsplit("/", 1)[-1]]
    for field_name in ("front", "back", "tags"):
        property_schema = item_schema["properties"][field_name]
        assert field_name not in item_schema.get("required", [])
        assert "default" not in property_schema
        assert '"null"' not in json.dumps(property_schema)


def test_read_tool_schemas_expose_limits_and_required_fields():
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}

    search_schema = tools["search_cards"].inputSchema
    assert set(search_schema["required"]) == {"text"}
    assert search_schema["properties"]["limit"]["default"] == 20
    assert search_schema["properties"]["limit"]["maximum"] == 100

    duplicate_schema = tools["check_duplicates"].inputSchema
    assert set(duplicate_schema["required"]) == {"cards", "deck"}
    assert duplicate_schema["properties"]["cards"]["maxItems"] == 100

    context_schema = tools["get_deck_context"].inputSchema
    assert set(context_schema["required"]) == {"deck"}
    assert context_schema["properties"]["limit"]["default"] == 30


def test_readme_documents_setup_workflow_and_troubleshooting():
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    required_terms = [
        "AnkiConnect",
        "Claude Desktop",
        "check_anki_connection",
        "list_decks",
        "create_deck",
        "preview_cards",
        "add_cards",
        "search_cards",
        "check_duplicates",
        "get_deck_context",
        "0.78",
        "lexikalisch",
        "Embeddings",
        r"\( ... \)",
        r"\[ ... \]",
        "[$] ... [/$]",
        "[$$] ... [/$$]",
        "Repository",
        "pytest",
        "Troubleshooting",
        "Alpha Anki Basic",
        "automatisch",
    ]
    assert all(term in readme for term in required_terms)


def test_readme_documents_direct_card_editing():
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")

    for term in (
        "update_cards",
        "note_id",
        "100",
        "Bestätigung",
        "Anki-Browser",
        "nicht transaktional",
    ):
        assert term in readme
