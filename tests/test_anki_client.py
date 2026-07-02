import json
from urllib.error import URLError

import pytest

from anki_client import AnkiClient, AnkiConnectError, NoteSnapshot
from card_intelligence import NoteInfo
from models import CardInput


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.entered = False
        self.exited = False

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, *args):
        self.exited = True
        return False

    def read(self):
        if isinstance(self.payload, bytes):
            return self.payload
        return json.dumps(self.payload).encode("utf-8")


def transport_with(payload, captured):
    def transport(request, timeout):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        captured["raw_body"] = request.data
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["response"] = FakeResponse(payload)
        return captured["response"]

    return transport


def test_version_request_uses_anki_protocol_v6():
    captured = {}
    client = AnkiClient(
        transport=transport_with({"result": 6, "error": None}, captured)
    )

    assert client.check_connection() == 6
    assert captured["body"] == {"action": "version", "version": 6, "params": {}}
    assert captured["url"] == "http://localhost:8765"
    assert captured["timeout"] > 0
    assert captured["response"].entered is True
    assert captured["response"].exited is True


def test_transport_receives_timeout_as_keyword_argument():
    captured = {}

    def transport(request, *, timeout):
        captured["timeout"] = timeout
        return FakeResponse({"result": 6, "error": None})

    client = AnkiClient(transport=transport)

    assert client.check_connection() == 6
    assert captured["timeout"] > 0


def test_rejects_non_local_endpoint_without_calling_transport():
    transport_called = False

    def transport(request, timeout):
        nonlocal transport_called
        transport_called = True
        return FakeResponse({"result": 6, "error": None})

    with pytest.raises(AnkiConnectError, match="localhost"):
        AnkiClient(url="https://example.com", transport=transport)

    assert transport_called is False


@pytest.mark.parametrize(
    "timeout",
    [None, float("nan"), float("inf"), float("-inf"), 0, -1, True, False, "5"],
)
def test_rejects_non_positive_non_finite_or_non_real_timeout(timeout):
    with pytest.raises(ValueError, match="Timeout"):
        AnkiClient(timeout=timeout)


@pytest.mark.parametrize(
    "timeout",
    [None, float("nan"), float("inf"), float("-inf"), 0, -1, True, False, "5"],
)
def test_rejects_invalid_timeout_mutation_without_calling_transport(timeout):
    transport_called = False

    def transport(request, request_timeout):
        nonlocal transport_called
        transport_called = True
        return FakeResponse({"result": 6, "error": None})

    client = AnkiClient(transport=transport)
    client.timeout = timeout

    with pytest.raises(AnkiConnectError, match="Timeout"):
        client.check_connection()

    assert transport_called is False


def test_deck_operations_and_card_payload_preserve_content():
    responses = iter(
        [
            {"result": ["Z", "Default"], "error": None},
            {"result": 42, "error": None},
            {"result": 99, "error": None},
        ]
    )
    bodies = []
    raw_bodies = []

    def transport(request, timeout):
        bodies.append(json.loads(request.data.decode("utf-8")))
        raw_bodies.append(request.data)
        return FakeResponse(next(responses))

    client = AnkiClient(transport=transport)
    assert client.list_decks() == ["Default", "Z"]
    assert client.create_deck("Übung") == 42
    card = CardInput(
        front=r"<b>Frage</b>: ä \(x\) C:\Temp",
        back=r"Lösung: ö \[y\]",
        tags=["mathe"],
    )
    assert client.add_card("Übung", "Basic", card) == 99
    note = bodies[2]["params"]["note"]
    assert note == {
        "deckName": "Übung",
        "modelName": "Basic",
        "fields": {"Front": card.front, "Back": card.back},
        "tags": ["mathe"],
        "options": {"allowDuplicate": False},
    }
    assert "Übung".encode() in raw_bodies[2]
    assert "<b>Frage</b>" in note["fields"]["Front"]
    assert r"C:\Temp" in note["fields"]["Front"]
    assert rb"\\(x\\)" in raw_bodies[2]


def test_version_accepts_integer_compatible_string():
    client = AnkiClient(transport=transport_with({"result": "6", "error": None}, {}))

    assert client.check_connection() == 6


@pytest.mark.parametrize("result", [True, 6.5, "six", None, [], {}])
def test_invalid_version_result_is_an_understandable_protocol_error(result):
    client = AnkiClient(
        transport=transport_with({"result": result, "error": None}, {})
    )

    with pytest.raises(AnkiConnectError, match="Version.*ungültig"):
        client.check_connection()


@pytest.mark.parametrize("result", [None, {}, "Default", ["Default", 2]])
def test_invalid_deck_list_result_is_an_understandable_protocol_error(result):
    client = AnkiClient(
        transport=transport_with({"result": result, "error": None}, {})
    )

    with pytest.raises(AnkiConnectError, match="Deckliste.*ungültig"):
        client.list_decks()


@pytest.mark.parametrize(
    ("operation", "result"),
    [
        ("create_deck", True),
        ("create_deck", "42"),
        ("add_card", False),
        ("add_card", 9.5),
    ],
)
def test_invalid_note_or_deck_id_is_an_understandable_protocol_error(operation, result):
    client = AnkiClient(
        transport=transport_with({"result": result, "error": None}, {})
    )

    with pytest.raises(AnkiConnectError, match="ID.*ungültig"):
        if operation == "create_deck":
            client.create_deck("Study")
        else:
            client.add_card("Study", "Basic", CardInput(front="Q", back="A"))


@pytest.mark.parametrize(
    ("transport", "message"),
    [
        (
            lambda request, timeout: (_ for _ in ()).throw(URLError("refused")),
            "nicht erreichbar",
        ),
        (transport_with({"result": None, "error": "duplicate"}, {}), "duplicate"),
        (transport_with({"unexpected": True}, {}), "ungültig"),
        (transport_with(b"not json", {}), "ungültiges JSON"),
    ],
)
def test_transport_and_protocol_errors_are_understandable(transport, message):
    client = AnkiClient(transport=transport)

    with pytest.raises(AnkiConnectError, match=message):
        client.check_connection()


def test_model_operations_use_fixed_language_independent_payload():
    responses = iter(
        [
            {"result": ["Einfach", "Alpha Anki Basic"], "error": None},
            {"result": ["Front", "Back"], "error": None},
            {
                "result": {"name": "Alpha Anki Basic", "id": 123},
                "error": None,
            },
        ]
    )
    bodies = []

    def transport(request, *, timeout):
        bodies.append(json.loads(request.data.decode("utf-8")))
        return FakeResponse(next(responses))

    client = AnkiClient(transport=transport)
    assert client.list_models() == ["Alpha Anki Basic", "Einfach"]
    assert client.get_model_field_names("Alpha Anki Basic") == ["Front", "Back"]
    assert client.create_model("Alpha Anki Basic")["name"] == "Alpha Anki Basic"
    assert bodies[0]["action"] == "modelNames"
    assert bodies[1] == {
        "action": "modelFieldNames",
        "version": 6,
        "params": {"modelName": "Alpha Anki Basic"},
    }
    assert bodies[2]["action"] == "createModel"
    params = bodies[2]["params"]
    assert params["modelName"] == "Alpha Anki Basic"
    assert params["inOrderFields"] == ["Front", "Back"]
    assert params["cardTemplates"] == [
        {
            "Name": "Card 1",
            "Front": "{{Front}}",
            "Back": "{{FrontSide}}\n\n<hr id=answer>\n\n{{Back}}",
        }
    ]
    assert isinstance(params["css"], str) and params["css"].strip()


def test_create_model_builds_a_fresh_template_payload_each_time():
    payloads = []
    second_templates = None

    def request(action, params=None):
        nonlocal second_templates
        assert action == "createModel"
        payloads.append(params)
        if len(payloads) == 1:
            params["cardTemplates"].append({"Name": "Injected"})
        else:
            second_templates = list(params["cardTemplates"])
        return {"name": "Alpha Anki Basic", "id": 123}

    client = AnkiClient()
    client.request = request
    try:
        client.create_model("Alpha Anki Basic")
        client.create_model("Alpha Anki Basic")
    finally:
        payloads[0]["cardTemplates"].pop()

    assert payloads[0]["cardTemplates"] is not payloads[1]["cardTemplates"]
    assert second_templates == [
        {
            "Name": "Card 1",
            "Front": "{{Front}}",
            "Back": "{{FrontSide}}\n\n<hr id=answer>\n\n{{Back}}",
        }
    ]


def test_ensure_model_creates_missing_model_once_and_validates_fields():
    responses = iter(
        [
            {"result": ["Einfach"], "error": None},
            {"result": {"name": "Alpha Anki Basic", "id": 123}, "error": None},
            {"result": ["Front", "Back"], "error": None},
        ]
    )
    actions = []

    def transport(request, *, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        actions.append(payload["action"])
        return FakeResponse(next(responses))

    AnkiClient(transport=transport).ensure_model("Alpha Anki Basic")
    assert actions == ["modelNames", "createModel", "modelFieldNames"]


def test_ensure_model_accepts_concurrent_creation_after_create_error():
    responses = iter(
        [
            {"result": ["Einfach"], "error": None},
            {"result": None, "error": "model name already exists"},
            {"result": ["Einfach", "Alpha Anki Basic"], "error": None},
            {"result": ["Front", "Back"], "error": None},
        ]
    )
    actions = []

    def transport(request, *, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        actions.append(payload["action"])
        return FakeResponse(next(responses))

    AnkiClient(transport=transport).ensure_model("Alpha Anki Basic")
    assert actions == [
        "modelNames",
        "createModel",
        "modelNames",
        "modelFieldNames",
    ]


def test_ensure_model_reraises_create_error_when_model_remains_absent():
    responses = iter(
        [
            {"result": ["Einfach"], "error": None},
            {"result": None, "error": "permission denied"},
            {"result": ["Einfach"], "error": None},
        ]
    )
    actions = []

    def transport(request, *, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        actions.append(payload["action"])
        return FakeResponse(next(responses))

    with pytest.raises(AnkiConnectError, match="permission denied"):
        AnkiClient(transport=transport).ensure_model("Alpha Anki Basic")

    assert actions == ["modelNames", "createModel", "modelNames"]


def test_ensure_model_preserves_create_error_when_recheck_fails():
    responses = iter(
        [
            {"result": ["Einfach"], "error": None},
            {"result": None, "error": "create failed"},
            {"result": None, "error": "recheck offline"},
        ]
    )
    actions = []

    def transport(request, *, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        actions.append(payload["action"])
        return FakeResponse(next(responses))

    with pytest.raises(AnkiConnectError, match="create failed"):
        AnkiClient(transport=transport).ensure_model("Alpha Anki Basic")

    assert actions == ["modelNames", "createModel", "modelNames"]


def test_ensure_model_does_not_recreate_compatible_model():
    responses = iter(
        [
            {"result": ["Alpha Anki Basic"], "error": None},
            {"result": ["Front", "Back"], "error": None},
        ]
    )
    actions = []

    def transport(request, *, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        actions.append(payload["action"])
        return FakeResponse(next(responses))

    AnkiClient(transport=transport).ensure_model("Alpha Anki Basic")
    assert actions == ["modelNames", "modelFieldNames"]


def test_ensure_model_rejects_existing_incompatible_model():
    responses = iter(
        [
            {"result": ["Alpha Anki Basic"], "error": None},
            {"result": ["Vorderseite", "Rückseite"], "error": None},
        ]
    )

    def transport(request, *, timeout):
        return FakeResponse(next(responses))

    client = AnkiClient(transport=transport)
    with pytest.raises(AnkiConnectError, match="Front.*Back"):
        client.ensure_model("Alpha Anki Basic")


@pytest.mark.parametrize(
    ("method", "response"),
    [
        ("list_models", {"result": "Alpha Anki Basic", "error": None}),
        ("get_model_field_names", {"result": ["Front", 3], "error": None}),
        ("create_model", {"result": 123, "error": None}),
        ("create_model", {"result": {}, "error": None}),
        ("create_model", {"result": {"name": "Wrong"}, "error": None}),
    ],
)
def test_invalid_model_results_are_understandable(method, response):
    client = AnkiClient(transport=transport_with(response, {}))
    with pytest.raises(AnkiConnectError, match="Modell|Feld"):
        if method == "list_models":
            client.list_models()
        elif method == "get_model_field_names":
            client.get_model_field_names("Alpha Anki Basic")
        else:
            client.create_model("Alpha Anki Basic")


def test_find_notes_and_notes_info_use_exact_payloads():
    responses = iter(
        [
            {"result": [7], "error": None},
            {
                "result": [
                    {
                        "noteId": 7,
                        "tags": ["network"],
                        "modelName": "Alpha Anki Basic",
                        "fields": {
                            "Front": {"value": "Was ist TCP?", "order": 0},
                            "Back": {"value": "Ein Transportprotokoll.", "order": 1},
                        },
                    }
                ],
                "error": None,
            },
        ]
    )
    bodies = []

    def transport(request, *, timeout):
        bodies.append(json.loads(request.data.decode("utf-8")))
        return FakeResponse(next(responses))

    client = AnkiClient(transport=transport)
    assert client.find_notes('note:"Alpha Anki Basic"') == [7]
    assert client.get_notes_info([7]) == [
        NoteInfo(
            note_id=7,
            front="Was ist TCP?",
            back="Ein Transportprotokoll.",
            tags=("network",),
        )
    ]
    assert bodies == [
        {
            "action": "findNotes",
            "version": 6,
            "params": {"query": 'note:"Alpha Anki Basic"'},
        },
        {
            "action": "notesInfo",
            "version": 6,
            "params": {"notes": [7]},
        },
    ]


def test_get_notes_info_empty_list_skips_transport():
    def transport(request, *, timeout):
        raise AssertionError("notesInfo transport was called")

    assert AnkiClient(transport=transport).get_notes_info([]) == []


def test_search_notes_escapes_input_limits_ids_and_sorts_notes():
    captured = []
    responses = iter(
        [
            {"result": [3, 1, 2], "error": None},
            {
                "result": [
                    {
                        "noteId": 3,
                        "tags": [],
                        "modelName": "Alpha Anki Basic",
                        "fields": {
                            "Front": {"value": "TCP drei"},
                            "Back": {"value": "A3"},
                        },
                    },
                    {
                        "noteId": 1,
                        "tags": ["tcp"],
                        "modelName": "Alpha Anki Basic",
                        "fields": {
                            "Front": {"value": "TCP eins"},
                            "Back": {"value": "A1"},
                        },
                    },
                ],
                "error": None,
            },
        ]
    )

    def transport(request, *, timeout):
        captured.append(json.loads(request.data.decode("utf-8")))
        return FakeResponse(next(responses))

    notes = AnkiClient(transport=transport).search_notes(
        'TCP "Handshake" \\ Pfad', 'Netz "A"', limit=2
    )

    assert [note.note_id for note in notes] == [1, 3]
    assert captured[0]["params"]["query"] == (
        'note:"Alpha Anki Basic" deck:"Netz \\"A\\"" '
        '"TCP \\"Handshake\\" \\\\ Pfad"'
    )
    assert captured[1]["params"] == {"notes": [3, 1]}


def test_find_model_note_ids_has_no_raw_query_input():
    captured = {}
    client = AnkiClient(
        transport=transport_with({"result": [1, 2], "error": None}, captured)
    )

    assert client.find_model_note_ids("Study") == [1, 2]
    assert captured["body"]["params"]["query"] == (
        'note:"Alpha Anki Basic" deck:"Study"'
    )


@pytest.mark.parametrize("result", [[True], [1, "2"], "1", None])
def test_find_notes_rejects_invalid_results(result):
    client = AnkiClient(transport=transport_with({"result": result, "error": None}, {}))
    with pytest.raises(AnkiConnectError, match="Notiz-IDs"):
        client.find_notes('note:"Alpha Anki Basic"')


def test_notes_info_filters_empty_and_foreign_models():
    client = AnkiClient(
        transport=transport_with(
            {
                "result": [
                    {},
                    {
                        "noteId": 2,
                        "tags": [],
                        "modelName": "Einfach",
                        "fields": {},
                    },
                ],
                "error": None,
            },
            {},
        )
    )
    assert client.get_notes_info([1, 2]) == []


@pytest.mark.parametrize(
    "entry",
    [
        "invalid",
        {"noteId": True, "tags": [], "modelName": "Alpha Anki Basic", "fields": {}},
        {"noteId": 1, "tags": [2], "modelName": "Alpha Anki Basic", "fields": {}},
        {
            "noteId": 1,
            "tags": [],
            "modelName": "Alpha Anki Basic",
            "fields": {"Front": {"value": "Q"}},
        },
        {
            "noteId": 1,
            "tags": [],
            "modelName": "Alpha Anki Basic",
            "fields": {
                "Front": {"value": "Q"},
                "Back": {"value": 2},
            },
        },
    ],
)
def test_notes_info_rejects_malformed_canonical_entries(entry):
    client = AnkiClient(
        transport=transport_with({"result": [entry], "error": None}, {})
    )
    with pytest.raises(AnkiConnectError, match="Notizinformationen"):
        client.get_notes_info([1])


def test_note_snapshots_preserve_foreign_model_identity():
    client = AnkiClient(
        transport=transport_with(
            {
                "result": [
                    {},
                    {
                        "noteId": 2,
                        "tags": ["legacy"],
                        "modelName": "Einfach",
                        "fields": {},
                    },
                    {
                        "noteId": 3,
                        "tags": ["math"],
                        "modelName": "Alpha Anki Basic",
                        "fields": {
                            "Front": {"value": "Q"},
                            "Back": {"value": "A"},
                        },
                    },
                ],
                "error": None,
            },
            {},
        )
    )

    assert client.get_note_snapshots([1, 2, 3]) == [
        NoteSnapshot(2, "Einfach", None, None, ("legacy",)),
        NoteSnapshot(3, "Alpha Anki Basic", "Q", "A", ("math",)),
    ]


def test_update_note_uses_exact_update_note_payload():
    captured = {}
    client = AnkiClient(
        transport=transport_with({"result": None, "error": None}, captured)
    )

    client.update_note(7, r"Frage \(x\)", "Antwort", ["math"])

    assert captured["body"] == {
        "action": "updateNote",
        "version": 6,
        "params": {
            "note": {
                "id": 7,
                "fields": {"Front": r"Frage \(x\)", "Back": "Antwort"},
                "tags": ["math"],
            }
        },
    }


@pytest.mark.parametrize("result", [False, 0, {}, []])
def test_update_note_rejects_unexpected_results(result):
    client = AnkiClient(
        transport=transport_with({"result": result, "error": None}, {})
    )

    with pytest.raises(AnkiConnectError, match="Aktualisierung"):
        client.update_note(7, "Q", "A", [])
