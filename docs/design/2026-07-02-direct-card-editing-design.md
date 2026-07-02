# Direct Card Editing Design

## Goal

Claude can update the front, back, and tags of up to 100 existing Anki notes in
one confirmed operation. The feature targets notes using the dedicated
`Alpha Anki Basic` model and preserves every field that the request omits.

## User Workflow

1. Claude locates notes with `search_cards` or `get_deck_context` and obtains
   their stable `note_id` values.
2. Claude explains the intended changes and waits for explicit user
   confirmation.
3. Claude calls `update_cards` once with one or more update objects.
4. The tool reports updated note IDs and indexed errors for skipped or failed
   updates.

There is deliberately no separate preview tool. The MCP server instructions
and tool description make confirmation mandatory, as they already do for
`add_cards`. This is a conversational safety policy; the MCP protocol itself
cannot prove that a human confirmation occurred.

## Public Tool Contract

`update_cards(updates)` accepts between 1 and 100 update objects. Each object
contains:

- `note_id`: required positive integer; identifies exactly one note.
- `front`: optional non-blank string.
- `back`: optional non-blank string.
- `tags`: optional list of strings, normalized like tags on new cards. An empty
  list intentionally removes all tags.

At least one of `front`, `back`, or `tags` must be present. Omitted properties
remain unchanged. A batch must not contain the same `note_id` twice.

The result contains `success`, `updated`, `failed`, `note_ids`, `errors`, and
`warnings`. Errors include `update_index` and, when known, `note_id`, so Claude
can associate every result with its request.

## Validation and Data Flow

The server validates the full input schema before contacting Anki. It then
fetches all referenced notes in one `notesInfo` request and builds each complete
after-state by merging the patch with the current Front, Back, and tags.

Only notes whose `modelName` is `Alpha Anki Basic` are eligible. Missing notes,
foreign note models, duplicate IDs, blank Front or Back values, and malformed
formula delimiters are rejected before that note is written. Formula validation
covers the four existing delimiter forms:

- `\( ... \)`
- `\[ ... \]`
- `[$] ... [/$]`
- `[$$] ... [/$$]`

Valid updates are sent sequentially through AnkiConnect's `updateNote` action,
which supports fields and tags in one request. The request always supplies the
complete validated Front, Back, and tag state. One AnkiConnect failure does not
prevent later valid updates from being attempted.

AnkiConnect warns that a note currently open in Anki's browser editor might not
refresh correctly. The README and error guidance tell users to close the note
editor before updating.

## Components

### Models

Add patch and batch input models to `models.py`. They own normalization,
positive-ID validation, the requirement for at least one changed property, the
100-update limit, and duplicate-ID rejection.

### Anki Client

Extend `AnkiClient` with a typed method that calls `updateNote` and accepts a
validated complete note state. Existing endpoint restrictions, timeout
handling, and protocol error conversion remain unchanged.

The note-reading layer must retain enough information to distinguish a missing
note from a note using a foreign model. The public update feature must never
silently treat either case as success.

### MCP Server

Add `update_cards_impl` for injectable tests and an `update_cards` MCP wrapper.
The implementation performs preflight reads, after-state construction, formula
validation, sequential writes, and structured partial-failure reporting. MCP
instructions require explicit confirmation before both `add_cards` and
`update_cards`.

### Documentation

Document the new tool, request shape, confirmation policy, formula safeguards,
partial-failure behavior, and Anki browser-editor caveat in `README.md`.

## Error Handling

- Schema errors cause zero writes and use the existing structured Pydantic
  error format.
- Missing or foreign-model notes are skipped with indexed errors.
- Invalid resulting content is skipped before its write.
- Transport or AnkiConnect errors are reported per note; processing continues.
- `success` is true only when every requested update succeeds.
- `updated + failed` always equals the number of requested updates after schema
  validation.

Batch updates are not globally transactional because AnkiConnect does not
provide a transaction spanning multiple notes. In addition, AnkiConnect may
apply a note's fields before its tags and does not roll those fields back if the
tag update fails. This limitation is explicit in the documentation and result
structure; the returned error must not claim that such a note remained wholly
unchanged.

## Testing

Tests cover:

- input schemas and the 1–100 batch boundary;
- rejection of empty patches, duplicate IDs, invalid IDs, and blank fields;
- preservation of omitted fields and explicit removal of all tags;
- rejection of missing and foreign-model notes;
- all supported formula delimiter checks on the merged after-state;
- exact `updateNote` payloads;
- continuation and structured results after a middle update fails;
- validation before writes;
- registration of the new MCP tool and its confirmation language;
- README coverage and regression of all existing tools.

Final verification runs the complete test suite, compilation, diff checks, and
a read-only live AnkiConnect compatibility check when Anki is available. No
existing user note is modified during automated verification.
