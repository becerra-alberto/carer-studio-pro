---
id: "8.4"
epic: 8
title: "Atom Review Actions"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["6.2", "6.6"]
---

# Story 8.4 — Atom Review Actions

## User Story
As a GUI user, I want to accept, reject, edit, or mark atoms as confidential through the API so that I can manage my atom library from the browser with a full audit trail of every review action.

## Technical Context

New endpoint: `POST /api/v1/atoms/{id}/review`

This endpoint handles all atom review mutations. It updates the atom's `review_status` and creates an audit trail entry in the `atom_review_history` table (from migration 020).

Request body:
```json
{
  "action": "accept",
  "actor": "user",
  "edited_text": null,
  "notes": null
}
```

`action` is one of: `accept`, `reject`, `edit`, `mark_confidential`.

Action semantics:
- **accept**: Sets `review_status` to `"accepted"`. The atom becomes eligible for retrieval and composition.
- **reject**: Sets `review_status` to `"rejected"`. The atom is excluded from retrievals.
- **edit**: Requires `edited_text` (non-null, non-empty). Updates `text_canonical` to the new text. The old `text_canonical` is preserved in the history row's `notes` field (prefixed with `"Previous text: "`). Sets `review_status` to `"accepted"` (editing implies acceptance).
- **mark_confidential**: Sets `review_status` to `"confidential"`. The atom is excluded from all future retrievals and compositions. This is distinct from `rejected` — confidential atoms contain sensitive information that must never appear in generated output.

The `actor` field records who performed the review (Decision 11 — auditability). Valid values: `"user"`, `"system"`.

Every action creates a row in `atom_review_history` with:
- `atom_id`: The atom being reviewed
- `action`: The action taken
- `actor`: Who performed it
- `previous_status`: The atom's `review_status` before this action
- `new_status`: The atom's `review_status` after this action
- `edited_text`: The new text (for `edit` action), null otherwise
- `notes`: User-provided notes, or auto-generated "Previous text: ..." for edits
- `reviewed_at`: ISO timestamp of the action

The entire operation (status update + history insert) must be wrapped in a single transaction. All database access uses `_get_db_connection()` with try/finally cleanup.

## Acceptance Criteria

### AC1: Accept pending atom
- **Given** an atom with id="atom-1" and `review_status="pending"`
- **When** I call `POST /api/v1/atoms/atom-1/review` with `{"action": "accept", "actor": "user"}`
- **Then** the response is 200, the atom's `review_status` is `"accepted"`, and a history row exists with `action="accept"`, `previous_status="pending"`, `new_status="accepted"`, `actor="user"`

### AC2: Reject atom
- **Given** an atom with id="atom-2" and `review_status="pending"`
- **When** I call `POST /api/v1/atoms/atom-2/review` with `{"action": "reject", "actor": "user", "notes": "Too vague"}`
- **Then** the response is 200, the atom's `review_status` is `"rejected"`, and the history row includes `notes="Too vague"`

### AC3: Edit atom text
- **Given** an atom with id="atom-3", `text_canonical="Old text"`, and `review_status="pending"`
- **When** I call `POST /api/v1/atoms/atom-3/review` with `{"action": "edit", "actor": "user", "edited_text": "New improved text"}`
- **Then** the response is 200, the atom's `text_canonical` is `"New improved text"`, `review_status` is `"accepted"`, and the history row has `edited_text="New improved text"` and `notes` contains `"Previous text: Old text"`

### AC4: Edit without edited_text fails
- **Given** an atom with id="atom-4"
- **When** I call `POST /api/v1/atoms/atom-4/review` with `{"action": "edit", "actor": "user", "edited_text": null}`
- **Then** the response is 422 with an error indicating `edited_text` is required for the `edit` action

### AC5: Mark confidential
- **Given** an atom with id="atom-5" and `review_status="accepted"`
- **When** I call `POST /api/v1/atoms/atom-5/review` with `{"action": "mark_confidential", "actor": "user", "notes": "Contains salary info"}`
- **Then** the response is 200, the atom's `review_status` is `"confidential"`, and the history row has `previous_status="accepted"`, `new_status="confidential"`

### AC6: Nonexistent atom
- **Given** no atom with id="nonexistent" exists
- **When** I call `POST /api/v1/atoms/nonexistent/review` with any valid action
- **Then** the response is 404 with a descriptive error message

### AC7: Actor recorded in history (Decision 11)
- **Given** an atom with id="atom-6"
- **When** I call `POST /api/v1/atoms/atom-6/review` with `{"action": "accept", "actor": "system"}`
- **Then** the history row has `actor="system"`

### AC8: Invalid action value
- **Given** an atom with id="atom-7"
- **When** I call `POST /api/v1/atoms/atom-7/review` with `{"action": "invalid_action", "actor": "user"}`
- **Then** the response is 422 with a validation error

### AC9: Transaction atomicity
- **Given** an atom with id="atom-8"
- **When** the history INSERT would fail (simulated constraint violation)
- **Then** the atom's `review_status` is NOT updated (transaction rolled back)

## Test Definition

### Unit Tests
- `test_review_accept_pending_atom` — Accept a pending atom; verify status change and history row
- `test_review_reject_with_notes` — Reject an atom with notes; verify status and notes in history
- `test_review_edit_updates_text` — Edit atom text; verify `text_canonical` updated, old text preserved in history notes
- `test_review_edit_sets_accepted` — Edit atom; verify `review_status` becomes `"accepted"`
- `test_review_edit_missing_edited_text` — Edit without `edited_text`; verify 422 response
- `test_review_edit_empty_edited_text` — Edit with empty string `edited_text`; verify 422 response
- `test_review_mark_confidential` — Mark atom confidential; verify `review_status="confidential"` and history row
- `test_review_nonexistent_atom` — Review nonexistent atom; verify 404
- `test_review_actor_recorded` — Verify `actor` field written correctly to history for both `"user"` and `"system"`
- `test_review_invalid_action` — Send invalid action value; verify 422
- `test_review_previous_status_captured` — Verify `previous_status` in history matches atom's status before the action
- `test_review_transaction_atomicity` — Verify status and history are committed together (no partial writes)

### Integration/E2E Tests
- Playwright test: start server, create atom via `POST /api/v1/atoms`, then review via `POST /api/v1/atoms/{id}/review`, then fetch via `GET /api/v1/atoms/{id}` and verify status changed. Port 18104.

## Files to Create/Modify
- `server/main.py` — Add `POST /api/v1/atoms/{id}/review` handler with transaction wrapping status update + history insert (modify)
- `server/models.py` — Add `AtomReviewRequest` (with action enum, actor, edited_text, notes) and `AtomReviewResponse` Pydantic models (modify)
