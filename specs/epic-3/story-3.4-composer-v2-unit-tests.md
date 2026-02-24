---
id: "3.4"
epic: 3
title: "Composer v2 Unit Tests"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["3.3"]
---

# Story 3.4 — Composer v2 Unit Tests

## User Story
As a developer, I want comprehensive unit tests for the composer v2 upgrade so that I can verify the enrichment wiring, prompt selection, and fallback behavior without manual testing.

## Technical Context

This story creates a new test file `tests/unit/test_composer_v2.py` that validates the wiring changes introduced in Story 3.3. These tests do NOT evaluate prompt quality or LLM output quality — that is a manual iteration concern. They verify:

1. **Correct prompt selection** — v2 prompt chosen when enrichments exist, v1 when they do not.
2. **Correct data passed to LLM** — enriched_atoms_json is correctly constructed with both raw and enriched text.
3. **Fallback behavior** — graceful degradation when enriched_atoms table is empty, missing, or partially populated.
4. **Retriever enrichment loading** — ScoredAtom.text populated with enriched text when available.
5. **Citation audit compatibility** — citation_audit works with enriched atoms.

### Test Infrastructure

- All tests use an isolated temp SQLite database (via `tmp_path` fixture or `tempfile`).
- The temp DB has migrations applied up through 015 (the enriched_atoms migration from Story 2.1).
- LLM calls are mocked by patching `pipeline.llm.invoke` to return pre-defined JSON matching ResumeJSON / CoverLetterJSON schemas.
- Fixture atoms: create 5-6 test atoms in the `atoms` table, with enrichments for 3-4 of them in `enriched_atoms`.
- Fixture analysis: create an ApplicationAnalysis with role_archetype and seniority_level set.

### Test DB Setup Pattern

```python
@pytest.fixture
def enriched_db(tmp_path):
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_path))
    # Apply migrations 001 through 015
    apply_migrations(conn, up_to=15)
    # Insert fixture atoms
    insert_fixture_atoms(conn)
    # Insert enrichments for some atoms
    insert_fixture_enrichments(conn)
    yield conn
    conn.close()

@pytest.fixture
def raw_only_db(tmp_path):
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(str(db_path))
    apply_migrations(conn, up_to=15)
    insert_fixture_atoms(conn)
    # No enrichments inserted
    yield conn
    conn.close()
```

### Mock LLM Pattern

```python
MOCK_RESUME_JSON = {
    "sections": [...],  # Valid ResumeJSON structure
}

@patch("pipeline.llm.invoke", return_value=json.dumps(MOCK_RESUME_JSON))
def test_compose_resume_with_enriched_atoms(mock_invoke, enriched_db):
    result = compose_resume(analysis, atoms, conn=enriched_db, ...)
    # Assert mock_invoke was called with v2 prompt path
    call_args = mock_invoke.call_args
    assert "resume_composer_v2" in call_args[...]
```

## Acceptance Criteria

### AC1: V2 Prompt Selected with Enriched Atoms
- **Given** a test DB with atoms and enrichments
- **When** `compose_resume()` is called with the enriched DB connection
- **Then** the test verifies that `llm.invoke` was called with the `resume_composer_v2.md` prompt file path

### AC2: V1 Fallback with No Enrichments
- **Given** a test DB with atoms but no enrichments
- **When** `compose_resume()` is called
- **Then** the test verifies that `llm.invoke` was called with the `resume_composer_v1.md` prompt file path

### AC3: Mixed Enrichment Handling
- **Given** a test DB with 5 atoms where 3 have enrichments and 2 do not
- **When** `compose_resume()` is called
- **Then** the enriched_atoms_json passed to the prompt contains enriched_text for the 3 enriched atoms and null enriched_text for the 2 raw atoms
- **Then** all 5 atoms have their raw text present in the `text` field

### AC4: Cover Letter Same Pattern
- **Given** the same enriched and raw-only DB fixtures
- **When** `compose_cover_letter()` is called under both conditions
- **Then** v2 prompt is selected with enrichments, v1 without — mirroring resume behavior

### AC5: Retriever Enriched Text Loading
- **Given** a test DB with enrichments for some atoms
- **When** `expand_candidates()` is called with `prefer_enriched=True`
- **Then** ScoredAtom objects for enriched atoms have `text` set to enriched text and `raw_text` set to original
- **Then** ScoredAtom objects for non-enriched atoms have `text` set to raw text and `raw_text` is None

### AC6: Retriever Raw-Only Mode
- **Given** a test DB with enrichments
- **When** `expand_candidates()` is called with `prefer_enriched=False`
- **Then** all ScoredAtom objects have `text` set to raw text regardless of enrichment availability

### AC7: Citation Audit Compatibility
- **Given** a composition result from v2 prompt with enriched atoms
- **When** `citation_audit()` is called with the result and original atom_ids
- **Then** the audit passes (atom_ids are preserved through enrichment)

### AC8: Missing Table Graceful Fallback
- **Given** a test DB with migrations only up to 014 (no enriched_atoms table)
- **When** `compose_resume()` is called
- **Then** no exception is raised
- **Then** v1 prompt is used with raw atoms

### AC9: All Tests Pass from Clean State
- **Given** a fresh clone with dependencies installed
- **When** `pytest tests/unit/test_composer_v2.py` is run
- **Then** all tests pass without requiring real LLM calls, real DB, or network access

## Test Definition

### Unit Tests

**Prompt selection tests:**
- `test_compose_resume_uses_v2_with_enriched_atoms` — enriched DB -> v2 prompt
- `test_compose_resume_uses_v1_without_enrichments` — raw-only DB -> v1 prompt
- `test_compose_cover_letter_uses_v2_with_enriched_atoms` — enriched DB -> v2 prompt
- `test_compose_cover_letter_uses_v1_without_enrichments` — raw-only DB -> v1 prompt

**Data wiring tests:**
- `test_enriched_atoms_json_contains_both_texts` — enriched atoms have both text and enriched_text
- `test_enriched_atoms_json_null_for_unenriched` — unenriched atoms have null enriched_text
- `test_enriched_atoms_json_includes_quality_scores` — quality_score present for enriched atoms
- `test_enriched_atoms_json_includes_gap_labels` — gap_labels list present for enriched atoms

**Retriever tests:**
- `test_retriever_loads_enriched_text_by_default` — prefer_enriched=True populates enriched text
- `test_retriever_raw_mode_ignores_enrichments` — prefer_enriched=False uses raw text
- `test_retriever_enrichment_bonus_applied` — enriched atoms get ENRICHMENT_BONUS in reranking
- `test_retriever_mixed_enrichment_ranking` — partially enriched selection ranks correctly

**Fallback tests:**
- `test_fallback_no_enriched_table` — pre-015 migration DB falls back to v1
- `test_fallback_empty_enriched_table` — 015 applied but no rows falls back to v1

**Citation tests:**
- `test_citation_audit_with_enriched_atoms` — atom_ids preserved through enrichment path

### Integration/E2E Tests (if applicable)
- None. This story is unit tests only. Integration tests for the full generate flow are covered by existing regression harness tests.

## Files to Create/Modify
- `tests/unit/test_composer_v2.py` — comprehensive unit tests for composer v2 enrichment wiring, prompt selection, fallback behavior, retriever enrichment loading, and citation audit compatibility (create)
