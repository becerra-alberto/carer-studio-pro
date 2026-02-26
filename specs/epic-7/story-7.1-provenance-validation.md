---
id: "7.1"
epic: 7
title: "Provenance Validation"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["6.6"]
---

# Story 7.1 — Provenance Validation

## User Story
As a pipeline developer, I want a post-atomization validation step that checks every `atom_sources` row against its source segment so that broken provenance links are detected and flagged rather than silently persisted.

## Technical Context

The atomizer (`pipeline/atomizer.py`) stores `atom_sources` rows with `start_offset`, `end_offset`, and `quote` fields. These reference a slice of the parent segment's `segment_text`. Today, there is no verification that the `quote` actually matches `segment_text[start_offset:end_offset]`. LLM hallucination can produce offsets that don't correspond to real text boundaries, creating broken provenance chains.

This story adds a `validate_provenance()` function in a new `pipeline/provenance.py` module. After each atomization batch commits, the validator runs over all newly created `atom_sources` rows:

```python
def validate_atom_source(source_row, segment_text):
    expected = segment_text[source_row["start_offset"]:source_row["end_offset"]]
    actual = source_row["quote"]
    if expected != actual:
        flag_provenance_mismatch(source_row["id"], expected, actual)
```

Migration 019 (created by Story 6.6) adds two columns to `atom_sources`:
- `provenance_verified INTEGER DEFAULT 0` (0=not checked, 1=verified match, -1=mismatch)
- `provenance_note TEXT` (human-readable note on mismatch, e.g., "quote differs at position 42")

**Key design decisions:**
- Mismatched sources are NOT deleted. The atom remains usable. Provenance mismatch is advisory metadata, not a blocking condition (consistent with Decision 14's advisory-not-blocking philosophy).
- The validator is idempotent: re-running on already-verified rows is safe (re-checks and updates status).
- Validation runs synchronously after `_store_atom()` commits within `atomize()`. Since DB writes already happen on the main thread, this adds no concurrency complexity.
- The GUI (future story) shows a warning icon on atoms with any `provenance_verified=-1` sources.

**Provenance status values:**
| Value | Meaning |
|-------|---------|
| 0 | Not checked (default for pre-existing rows) |
| 1 | Verified match — quote matches segment slice exactly |
| -1 | Mismatch — quote does not match segment slice; `provenance_note` explains |

## Acceptance Criteria

### AC1: Validator matches correct offsets
- **Given** an `atom_sources` row where `quote` equals `segment_text[start_offset:end_offset]`
- **When** `validate_atom_source()` runs on that row
- **Then** `provenance_verified` is set to `1` and `provenance_note` remains `NULL`

### AC2: Validator flags mismatched offsets
- **Given** an `atom_sources` row where `quote` does NOT equal `segment_text[start_offset:end_offset]`
- **When** `validate_atom_source()` runs on that row
- **Then** `provenance_verified` is set to `-1` and `provenance_note` contains a human-readable description of the mismatch including both expected and actual text

### AC3: Mismatched atom not deleted
- **Given** an atom with one or more `atom_sources` rows that have `provenance_verified=-1`
- **When** the validation batch completes
- **Then** the atom row in `atoms` remains intact with its original `review_status` unchanged

### AC4: Validation runs after batch atomization
- **Given** the `atomize()` function processes a batch of segments
- **When** all segments in the batch have been atomized and committed
- **Then** `validate_provenance()` runs on all newly created `atom_sources` rows from that batch and updates their `provenance_verified` status

### AC5: Validator is idempotent
- **Given** `atom_sources` rows that already have `provenance_verified=1`
- **When** `validate_provenance()` runs again on the same rows
- **Then** the rows remain `provenance_verified=1` (no state corruption from re-runs)

### AC6: Out-of-range offsets handled gracefully
- **Given** an `atom_sources` row where `start_offset` or `end_offset` exceeds `len(segment_text)`
- **When** `validate_atom_source()` runs on that row
- **Then** `provenance_verified` is set to `-1` and `provenance_note` indicates "offset out of range" (no exception raised)

### AC7: Batch returns provenance summary
- **Given** a batch of 10 `atom_sources` rows, 8 matching and 2 mismatched
- **When** `validate_provenance()` completes
- **Then** the return value includes counts: `{"verified": 8, "mismatched": 2, "total": 10}`

## Test Definition

### Unit Tests
- `test_validate_correct_offsets` — Create atom_source with quote matching segment_text[start:end]. Verify provenance_verified=1 and provenance_note is NULL after validation.
- `test_validate_mismatched_quote` — Create atom_source with quote that differs from segment_text[start:end]. Verify provenance_verified=-1 and provenance_note contains both expected and actual text.
- `test_mismatched_atom_not_deleted` — Create atom with mismatched atom_source. Run validation. Verify atom row still exists in atoms table with original review_status.
- `test_out_of_range_offsets` — Create atom_source with end_offset > len(segment_text). Verify provenance_verified=-1 with "offset out of range" in provenance_note, no exception raised.
- `test_validation_idempotent` — Run validate_provenance twice on same rows. Verify no status changes on second run, verified=1 rows stay verified=1.
- `test_batch_returns_summary_counts` — Create mix of matching and mismatched atom_sources. Verify return dict has correct verified, mismatched, and total counts.

### Integration/E2E Tests
- `test_atomize_calls_validation` — Run `atomize()` on a test segment with mocked LLM output. Verify that after completion, `atom_sources` rows have `provenance_verified != 0` (validation actually ran). Uses the same isolated temp DB pattern as existing atomizer tests.

## Files to Create/Modify
- `pipeline/provenance.py` — `validate_atom_source()`, `validate_provenance()` batch function, provenance summary return type (create)
- `pipeline/atomizer.py` — Call `validate_provenance()` after each batch commit in `atomize()` (modify)
- `tests/unit/test_provenance_validation.py` — Unit tests for provenance validation logic (create)
