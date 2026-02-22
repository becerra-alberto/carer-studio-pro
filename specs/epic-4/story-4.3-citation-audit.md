---
id: "4.3"
epic: 4
title: "Citation Audit Engine"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: small
depends_on: ["4.1"]
batch: 4
---

# Story 4.3 --- Citation Audit Engine

## User Story
As a job applicant, I want every atom reference in my composed resume and cover letter to be verified against the confirmed selection set so that no uncited or fabricated atom references make it into my final documents.

## Technical Context

The citation audit is a deterministic, post-validation check that runs after Pydantic schema validation succeeds on a composition output. It is fully independent of the LLM --- it is pure Python logic operating on the validated Pydantic model and the `run_selection` atom ID set.

### Architecture decisions

- **`citation_audit()` is a standalone function** in `pipeline/composer.py`. It accepts two arguments: `output` (a validated `ResumeJSON` or `CoverLetterJSON` instance) and `selection_atom_ids` (a `set[str]` of atom IDs from `run_selection` for the current run).
- **Return type**: `CitationAuditResult` --- a simple dataclass or Pydantic model with:
  - `passed: bool`
  - `cited_ids: set[str]` --- all atom_ids found in the composition output
  - `uncited_selection_ids: set[str]` --- atoms in the selection that were never referenced (informational, not a failure)
  - `outside_ids: set[str]` --- atom_ids referenced in the output that are NOT in the selection set (failure if non-empty)
  - `violations: list[str]` --- human-readable violation descriptions
- **Failure semantics**: if `outside_ids` is non-empty, the audit fails. This is treated the same as a schema validation failure --- it halts composition and enters the repair loop (story 4.4). The audit does NOT fail for uncited selection atoms; those are informational warnings surfaced at HITL Gate C.
- **Atom ID collection**: the function traverses the Pydantic model tree to collect all `atom_ids` arrays:
  - Resume: `summary.atom_ids` + all `bullet.atom_ids` across all experience entries + `skills.atom_ids`
  - Cover letter: `opening.atom_ids` + all `body[].atom_ids` + `closing.atom_ids`
- **Integration point**: `compose_resume()` and `compose_cover_letter()` both call `citation_audit()` after successful Pydantic validation. If the audit fails, they raise `CompositionError` with the violation details, which triggers the repair loop.

### Key files

- `pipeline/composer.py` --- add `citation_audit()`, `CitationAuditResult` model.
- `tests/unit/test_composer.py` --- citation audit test cases.

## Acceptance Criteria

### AC1: All referenced atom_ids exist in selection set
- **Given** a validated `ResumeJSON` that references atom_ids `["a1", "a2", "a3"]` and the selection set is `{"a1", "a2", "a3", "a4"}`
- **When** `citation_audit(resume, selection_atom_ids)` is called
- **Then** the result has `passed=True`, `outside_ids` is empty, `cited_ids == {"a1", "a2", "a3"}`, and `uncited_selection_ids == {"a4"}`

### AC2: Outside atom_id detected and audit fails
- **Given** a validated `ResumeJSON` referencing atom_ids `["a1", "a2", "a999"]` and the selection set is `{"a1", "a2", "a3"}`
- **When** `citation_audit(resume, selection_atom_ids)` is called
- **Then** the result has `passed=False`, `outside_ids == {"a999"}`, and `violations` contains a message identifying `"a999"` as not in the selection set

### AC3: Cover letter audit works identically
- **Given** a validated `CoverLetterJSON` referencing atom_ids across opening, body paragraphs, and closing
- **When** `citation_audit(cover_letter, selection_atom_ids)` is called
- **Then** atom_ids are collected from all sections (opening, every body paragraph, closing) and verified against the selection set

### AC4: Empty selection set fails for any citation
- **Given** a validated `ResumeJSON` referencing `["a1"]` and the selection set is empty
- **When** `citation_audit(resume, set())` is called
- **Then** the result has `passed=False` and `outside_ids == {"a1"}`

### AC5: Audit failure triggers CompositionError in compose functions
- **Given** `compose_resume()` receives a valid LLM response that passes Pydantic validation but contains an atom_id not in the selection set
- **When** the citation audit runs inside `compose_resume()`
- **Then** `CompositionError` is raised with the audit violations in the error details

### AC6: Duplicate atom_ids across sections are handled correctly
- **Given** a resume where the same `atom_id` "a1" appears in both the summary and a bullet
- **When** `citation_audit()` collects atom_ids
- **Then** `cited_ids` contains `"a1"` once (set semantics), and the audit does not double-count or raise errors for the duplication

## Test Definition

### Unit Tests

- `test_citation_audit_all_ids_in_selection`: Build a `ResumeJSON` fixture with 3 atom_ids all in the selection set. Assert `passed=True`, `outside_ids` is empty.
- `test_citation_audit_outside_id_detected`: Build a `ResumeJSON` fixture with one atom_id not in the selection. Assert `passed=False`, `outside_ids == {"bad-id"}`, and `violations` is non-empty.
- `test_citation_audit_cover_letter_collects_all_sections`: Build a `CoverLetterJSON` with atom_ids in opening, 2 body paragraphs, and closing. Assert all are collected in `cited_ids`.
- `test_citation_audit_empty_selection_fails`: Pass an empty selection set with any output citing an atom. Assert `passed=False`.
- `test_citation_audit_uncited_selection_is_informational`: Selection has 5 atoms, output only cites 3. Assert `passed=True` and `uncited_selection_ids` has 2 entries.
- `test_citation_audit_duplicate_atom_ids_no_error`: Same atom_id in summary and a bullet. Assert `passed=True` and `cited_ids` contains it once.
- `test_compose_resume_citation_failure_raises`: Mock `llm.invoke` to return a response with an outside atom_id. Assert `compose_resume()` raises `CompositionError` with citation violation.
- `test_compose_cover_letter_citation_failure_raises`: Same pattern for `compose_cover_letter()`.

## Files to Create/Modify

- `pipeline/composer.py` --- Add `citation_audit()` function and `CitationAuditResult` model; integrate audit call into `compose_resume()` and `compose_cover_letter()` (modify)
- `tests/unit/test_composer.py` --- Citation audit unit tests (create)
