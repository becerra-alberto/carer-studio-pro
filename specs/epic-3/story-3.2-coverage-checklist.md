---
id: "3.2"
epic: 3
title: "Coverage Checklist Computation"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: high
estimation: small
depends_on: ["3.1"]
batch: 3
---

# Story 3.2 — Coverage Checklist Computation

## User Story

As a job seeker reviewing my atom selection, I want to see which must-have requirements from the JD are covered by my selected atoms so that I can identify gaps before composition begins and make informed swap/add decisions at HITL Gate B.

## Technical Context

This story adds the `coverage_checklist()` function to `pipeline/retriever.py`. It is a pure deterministic function -- no LLM involved, no database writes.

After `rank_atoms()` selects the top N atoms, `coverage_checklist()` evaluates each entry in `application_analysis.must_haves` against the selected atom set. For each must-have requirement, it checks whether at least one selected atom's `text_canonical`, `domain_tags`, or `tool_tags` contains a keyword match for that must-have string.

**Matching logic:**
- Each must-have string is tokenized into individual words (split on whitespace, lowercased).
- Stop words (a, an, the, in, of, and, or, with, for, to, on, at, by, is, are, be, has, have, had) are removed.
- For each remaining token, a word-boundary match (`re.search(r'\b' + re.escape(token) + r'\b', text, re.IGNORECASE)`) is attempted against the atom's concatenated searchable text (`text_canonical + ' ' + ' '.join(domain_tags) + ' ' + ' '.join(tool_tags)`).
- A must-have is considered "covered" if **all** non-stop-word tokens in the must-have match at least one selected atom.
- The function also records which `atom_id`s contributed to covering each must-have (all atoms that matched at least one token).

**Return type:**
```python
@dataclass(frozen=True)
class CoverageItem:
    must_have: str          # Original must-have string from analysis
    covered: bool           # True if all tokens matched at least one atom
    covering_atom_ids: list[str]  # atom_ids of atoms that matched
    matched_tokens: list[str]     # Tokens that matched
    unmatched_tokens: list[str]   # Tokens that did not match any atom
```

The function signature:
```python
def coverage_checklist(
    must_haves: list[str],
    selected_atoms: list[ScoredAtom],
) -> list[CoverageItem]:
```

**Design decisions:**
- The function accepts `ScoredAtom` instances (output of `rank_atoms()`), not raw DB rows. This keeps it decoupled from the database.
- Token matching reuses the same word-boundary regex pattern from `keyword_coverage_score()` to maintain consistency.
- Uncovered must-haves are not a blocking failure -- they are surfaced at HITL Gate B for user acknowledgement (story 3.4).

## Acceptance Criteria

### AC1: Fully Covered Must-Have
- **Given** a must-have `"Python programming experience"` and a selected atom with `text_canonical` containing `"5 years of Python programming across multiple projects"`
- **When** `coverage_checklist()` is called
- **Then** the corresponding `CoverageItem` has `covered=True` and `covering_atom_ids` includes that atom's ID

### AC2: Uncovered Must-Have
- **Given** a must-have `"Kubernetes cluster management"` and no selected atom mentioning `"kubernetes"` or `"cluster"` in text or tags
- **When** `coverage_checklist()` is called
- **Then** the corresponding `CoverageItem` has `covered=False` and `covering_atom_ids` is empty

### AC3: Partial Token Match
- **Given** a must-have `"Stakeholder management experience"` and a selected atom mentioning `"stakeholder"` but no atom mentioning `"management"` (after stop word removal, the relevant tokens are `stakeholder`, `management`, `experience`)
- **When** `coverage_checklist()` is called
- **Then** the `CoverageItem` has `covered=False`, `matched_tokens` includes `"stakeholder"`, and `unmatched_tokens` includes `"management"` and/or `"experience"`

### AC4: Tag-Based Coverage
- **Given** a must-have `"AWS cloud infrastructure"` and a selected atom with `domain_tags=["aws", "cloud"]` (no mention in text_canonical)
- **When** `coverage_checklist()` is called
- **Then** the must-have is covered via tag matches

### AC5: Stop Word Filtering
- **Given** a must-have `"Experience with data engineering and ETL"` (stop words: "with", "and")
- **When** tokens are extracted
- **Then** only `["experience", "data", "engineering", "etl"]` are used for matching

### AC6: Case Insensitivity
- **Given** a must-have `"React.js"` and an atom with `tool_tags=["react.js"]`
- **When** matching is performed
- **Then** the match succeeds regardless of case differences

### AC7: Multiple Covering Atoms
- **Given** a must-have `"Python"` and three selected atoms all mentioning Python
- **When** `coverage_checklist()` is called
- **Then** `covering_atom_ids` contains all three atom IDs

### AC8: Empty Must-Haves List
- **Given** an empty `must_haves` list
- **When** `coverage_checklist()` is called
- **Then** an empty list is returned

### AC9: Deterministic Output
- **Given** the same must-haves and selected atoms
- **When** `coverage_checklist()` is called twice
- **Then** both calls return identical results

## Test Definition

### Unit Tests

File: `tests/unit/test_retriever.py` (appended to existing file from story 3.1)

- `test_coverage_fully_covered` -- Must-have "Python programming" covered by atom text. Assert `covered=True`, atom_id in `covering_atom_ids`. **(AC1)**
- `test_coverage_uncovered` -- Must-have "Kubernetes" with no matching atom. Assert `covered=False`, empty `covering_atom_ids`. **(AC2)**
- `test_coverage_partial_tokens` -- Must-have with 3 tokens, only 1 matched. Assert `covered=False`, correct `matched_tokens` and `unmatched_tokens`. **(AC3)**
- `test_coverage_via_tags` -- Must-have matched through domain_tags/tool_tags. Assert `covered=True`. **(AC4)**
- `test_coverage_stop_word_filtering` -- Must-have with stop words. Assert stop words excluded from token matching. **(AC5)**
- `test_coverage_case_insensitive` -- Mixed-case must-have matches lowercase tags. Assert `covered=True`. **(AC6)**
- `test_coverage_multiple_covering_atoms` -- Three atoms all match keyword. Assert all three in `covering_atom_ids`. **(AC7)**
- `test_coverage_empty_must_haves` -- Empty list returns empty result. **(AC8)**
- `test_coverage_deterministic` -- Two calls with same inputs return identical results. **(AC9)**
- `test_coverage_word_boundary` -- Must-have "data" does not match atom text "database". **(AC1, word boundary)**

## Files to Create/Modify

- `pipeline/retriever.py` -- Add `CoverageItem` dataclass and `coverage_checklist()` function (modify)
- `tests/unit/test_retriever.py` -- Add 10 coverage checklist tests (modify)
