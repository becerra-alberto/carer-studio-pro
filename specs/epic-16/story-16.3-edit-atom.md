---
id: "16.3"
epic: 16
title: "Edit Atom CLI via $EDITOR"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["16.2"]
---

# Story 16.3 — Edit Atom CLI via $EDITOR

## User Story
As a user, I want to edit an existing atom's text and metadata in my preferred text editor, so that I can refine atom quality without re-running ingestion, and have the embedding automatically flagged as stale when the canonical text changes.

## Technical Context

Currently, atoms can only be edited inline during the review queue (`review-atoms` command, `pipeline/review.py` line 174: `action_edit`), which overwrites `text_canonical` and auto-accepts the atom. There is no way to edit an already-accepted atom's metadata fields (type, tags, metrics) or to make surgical edits to the canonical text.

This story adds `edit_atom(conn, atom_id)` to `pipeline/atom_ops.py` (created in Story 16.2) and adds the `edit-atom` CLI entry point. The function loads the atom's editable fields into a temporary JSON file, opens it in `$EDITOR`, and on save validates, updates the DB, and handles embedding staleness.

### $EDITOR Pattern

The `_edit_flow` pattern in `pipeline/hitl.py` (line 179) provides a reference for field-level editing, but it uses inline prompts. This story uses the more standard Unix pattern:

1. Load editable fields into a dict: `text_canonical`, `atom_type`, `metrics`, `domain_tags`, `tool_tags`.
2. Write the dict to a temp file as formatted JSON (with `json.dumps(..., indent=2)`).
3. Record the file's mtime before opening.
4. Open the file in `$EDITOR` (default: `vi`) via `subprocess.run([editor, tmp_path])`.
5. After the editor exits:
   - If mtime is unchanged or file is empty: no-op (abort).
   - Otherwise: read, parse, validate, and update.

### Embedding Staleness

When `text_canonical` changes, the atom's semantic embedding is no longer accurate. The function detects this by comparing the old and new `text_canonical` values. If they differ, it deletes the corresponding row from `atom_embeddings` (if one exists). The next `build-embeddings` run will regenerate it.

This requires the `atom_embeddings` table from `db/migrations/007_atom_embeddings.sql` (Story 8.1). The DELETE is a best-effort operation: if the table does not exist (e.g., embeddings not yet built), the deletion is silently skipped.

### Validation Rules

- `atom_type`: Must be a valid `AtomType` enum value.
- `text_canonical`: Must be a non-empty string.
- `metrics`: Must be `null` or a valid JSON object (dict).
- `domain_tags`: Must be a JSON array of strings.
- `tool_tags`: Must be a JSON array of strings.

### Key References

- `pipeline/atom_ops.py` -- Module created in Story 16.2. `edit_atom` is added here.
- `pipeline/hitl.py` lines 169-265 -- `_EDITABLE_FIELDS` and `_edit_flow` as reference for field editing and validation.
- `pipeline/review.py` line 174 -- `action_edit` showing the existing inline edit pattern.
- `pipeline/models/atom_type.py` -- `AtomType` StrEnum for validation.
- `db/migrations/001_initial_schema.sql` lines 47-65 -- atoms table columns.
- `db/migrations/007_atom_embeddings.sql` -- `atom_embeddings` table with `atom_id` FK.
- `pipeline/cli.py` -- existing CLI entry point pattern.

## Acceptance Criteria

### AC1: `edit_atom` Loads Correct Fields
- **Given** an accepted atom with known values for `text_canonical`, `atom_type`, `metrics`, `domain_tags`, `tool_tags`
- **When** `edit_atom` writes the temp file
- **Then** the temp file contains a JSON object with exactly those five fields and their current values

### AC2: Successful Edit Updates DB
- **Given** the user modifies `text_canonical` in the editor and saves
- **When** `edit_atom` processes the saved file
- **Then** the atom's `text_canonical` is updated in the DB and `updated_at` is refreshed to the current timestamp

### AC3: Atom Type Change Validated
- **Given** the user changes `atom_type` to `"leadership"` (valid)
- **When** `edit_atom` validates the change
- **Then** the update succeeds and `atom_type` is `"leadership"` in the DB

### AC4: Invalid Atom Type Rejected
- **Given** the user changes `atom_type` to `"invalid"`
- **When** `edit_atom` validates the change
- **Then** the edit is rejected with an error message listing valid types and no DB update occurs

### AC5: Empty Text Canonical Rejected
- **Given** the user clears `text_canonical` to `""`
- **When** `edit_atom` validates the change
- **Then** the edit is rejected with an error message and no DB update occurs

### AC6: Unchanged File Is No-Op
- **Given** the user opens the editor and exits without saving changes
- **When** `edit_atom` checks the file mtime
- **Then** no DB update occurs and the function returns without error

### AC7: Text Change Deletes Embedding
- **Given** an atom with an existing `atom_embeddings` row
- **When** the user changes `text_canonical` and saves
- **Then** the `atom_embeddings` row for that atom is deleted

### AC8: Text Unchanged Preserves Embedding
- **Given** an atom with an existing `atom_embeddings` row
- **When** the user edits only `domain_tags` (not `text_canonical`) and saves
- **Then** the `atom_embeddings` row is NOT deleted

### AC9: Atom Not Found Error
- **Given** I call `edit_atom(conn, 'nonexistent-uuid')`
- **When** the function queries the DB
- **Then** a `ValueError` is raised: "Atom not found: nonexistent-uuid"

### AC10: CLI Entry Point Works
- **Given** the package is installed
- **When** I run `edit-atom --atom-id <valid_uuid> --db <test_db>`
- **Then** the editor opens with the atom's fields in JSON format

## Test Definition

### $EDITOR Mocking Strategy

All tests that invoke `edit_atom` must mock the `$EDITOR` subprocess. The recommended pattern:

1. Create a small Python helper script (e.g., `tests/fixtures/mock_editor.py`) that reads a temp file path as `sys.argv[1]`, modifies the JSON content according to an environment variable `MOCK_EDITOR_ACTION` (e.g., `change_text`, `change_type`, `clear_text`, `noop`), and writes the result back.
2. In each test, set `os.environ["EDITOR"]` to `sys.executable + " tests/fixtures/mock_editor.py"` and `os.environ["MOCK_EDITOR_ACTION"]` to the desired action.
3. Alternatively, use `unittest.mock.patch("subprocess.run")` to intercept the editor call and directly modify the temp file in the mock's `side_effect` function. This is simpler but less realistic.
4. For the "no change" test, the mock editor should read the file and exit without writing -- or touch the file without modifying content (to keep mtime unchanged, use `os.utime` to reset it after reading).

### Unit Tests

- `test_edit_atom_loads_fields` -- Seed an atom. Mock `$EDITOR` with a script that copies the temp file to a known path and exits. Assert the copied JSON contains the five expected fields with correct values.

- `test_edit_atom_updates_db` -- Seed an atom. Mock `$EDITOR` with a script that modifies `text_canonical` in the temp file. Call `edit_atom`. Assert the DB row has the new `text_canonical` and a refreshed `updated_at`.

- `test_edit_atom_type_change` -- Seed an atom with `atom_type='achievement'`. Mock editor to change it to `'project'`. Assert DB row has `atom_type='project'`.

- `test_edit_atom_invalid_type` -- Seed an atom. Mock editor to set `atom_type='bogus'`. Assert `edit_atom` prints an error and DB row is unchanged.

- `test_edit_atom_empty_text` -- Seed an atom. Mock editor to set `text_canonical=''`. Assert `edit_atom` prints an error and DB row is unchanged.

- `test_edit_atom_no_change` -- Seed an atom. Mock editor to exit without modifying the file (preserve mtime). Assert `edit_atom` returns without DB update. Verify `updated_at` is unchanged.

- `test_edit_atom_stales_embedding` -- Seed an atom and an `atom_embeddings` row. Mock editor to change `text_canonical`. Call `edit_atom`. Assert `atom_embeddings` row for this atom is deleted.

- `test_edit_atom_preserves_embedding` -- Seed an atom and an `atom_embeddings` row. Mock editor to change only `domain_tags`. Call `edit_atom`. Assert `atom_embeddings` row still exists.

- `test_edit_atom_not_found` -- Call `edit_atom(conn, 'no-such-id')`. Assert raises `ValueError` containing "Atom not found".

- `test_edit_atom_metrics_validation` -- Seed an atom. Mock editor to set `metrics` to a string (invalid). Assert edit is rejected. Mock editor to set `metrics` to `{"revenue": "$1M"}` (valid). Assert edit succeeds.

- `test_edit_atom_tags_validation` -- Seed an atom. Mock editor to set `domain_tags` to `"not an array"`. Assert edit is rejected. Mock to set it to `["ml", "data"]`. Assert edit succeeds.

- `test_cli_edit_atom_not_found` -- Use `subprocess.run` to invoke `edit-atom --atom-id nonexistent --db <temp_db>`. Assert exit code 1 and stderr contains "Atom not found".

## Files to Create/Modify
- `pipeline/atom_ops.py` -- Add `edit_atom(conn, atom_id)` function (modify)
- `pipeline/cli.py` -- Add `edit_atom_cli(argv)` entry point (modify)
- `pyproject.toml` -- Add `edit-atom = "pipeline.cli:edit_atom_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_atom_ops.py` -- Add edit_atom unit tests (modify)
