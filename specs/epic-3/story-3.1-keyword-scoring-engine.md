---
id: "3.1"
epic: 3
title: "Keyword Scoring Engine"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["1.1", "1.2", "1.3"]
batch: 2
---

# Story 3.1 — Keyword Scoring Engine

## User Story

As a job seeker generating tailored application assets, I want atoms from my knowledge base to be scored and ranked against a confirmed JD analysis so that the most relevant career evidence is selected for resume and cover letter composition.

## Technical Context

This story creates `pipeline/retriever.py`, the core retrieval module for Module D. It implements fully deterministic, keyword-based scoring with no embeddings (Phase 2 constraint). Given a confirmed `application_analysis` record and the atom database, it produces a ranked list of atoms sorted by composite score.

The scoring pipeline evaluates every eligible atom (those with `review_status='accepted'` and `confidential != 1`) against the JD analysis using five scoring components and two multipliers:

**Scoring Components (weighted by rubric):**
1. `keyword_coverage_score` -- Count of JD `keywords` appearing in `atom.text_canonical + atom.domain_tags + atom.tool_tags` (concatenated, case-insensitive, word-boundary matching), divided by total JD keyword count. Weight: `rubric.keyword_coverage`.
2. `domain_fit_score` -- Tag overlap between atom tags (`domain_tags + tool_tags`) and JD `keywords`, normalised to 0-1. Weight: `rubric.domain_fit`.
3. `impact_score` -- Uses `atom.strength_score` directly (0.0-1.0, default 0.0 if NULL). Weight: `rubric.impact`.
4. `leadership_score` -- 1.0 if `atom.atom_type == 'leadership'`, else 0.0. Weight: `rubric.leadership`.

**Multipliers (applied after weighted sum):**
5. `recency_multiplier` -- `atom.recency_score` (0.0-1.0, default 0.5 if NULL). Applied as a tiebreaker multiplier.
6. `diversity_penalty` -- Exponential decay `settings.diversity_penalty_factor^n` (default `0.85^n`) where `n` is the zero-indexed count of atoms already selected from the same `role_id`. The base value is read from `Settings.diversity_penalty_factor` (defined in Story 1.3, default 0.85, overridable via `CARER_DIVERSITY_PENALTY_FACTOR`). This prevents all selected atoms clustering around a single role. For atoms with `role_id IS NULL`, each is treated as a unique role (no penalty).

**Final score formula:**
```
final_score = (kc * rubric.keyword_coverage
             + df * rubric.domain_fit
             + im * rubric.impact
             + ld * rubric.leadership) * recency_multiplier * diversity_penalty
```

Atoms are ranked by `final_score` descending. Ties are broken by `atom_id` (lexicographic, ascending) for determinism.

Top N atoms are selected where N is configurable per output type:
- Resume: default 12
- Cover letter: default 5 (drawn from the same ranked list, not re-scored)

These defaults are read from `pipeline/config.py` (`Settings` dataclass, fields `resume_top_n` and `cover_letter_top_n` defined in Story 1.3) and overridable via environment variables `CARER_RESUME_TOP_N` and `CARER_COVER_LETTER_TOP_N`.

**Keyword matching rules:**
- Case-insensitive comparison.
- Word-boundary matching using `re.search(r'\b' + re.escape(keyword.lower()) + r'\b', text.lower())`.
- Tags stored as JSON arrays in SQLite are parsed with `json.loads()` and joined with spaces before matching.
- Multi-word keywords are matched as exact phrases (e.g., "data pipeline" matches "built data pipeline" but not "data-driven pipeline").

**Key architectural decisions:**
- All scoring functions are pure functions (no side effects, no DB writes). They accept atom dicts and analysis dicts, return scores.
- The top-level `rank_atoms()` function accepts a `sqlite3.Connection` and an `application_analysis` dict, queries eligible atoms, scores them, and returns a ranked list of `ScoredAtom` dataclass instances.
- `ScoredAtom` is a frozen dataclass containing: `atom_id`, `role_id`, `atom_type`, `text_canonical`, `final_score`, `keyword_coverage_score`, `domain_fit_score`, `impact_score`, `leadership_score`, `recency_multiplier`, `diversity_penalty`, `keywords_covered` (list of matched keywords).

## Acceptance Criteria

### AC1: Deterministic Ranking
- **Given** a set of atoms in the database with `review_status='accepted'` and `confidential=0`, and a confirmed `application_analysis` with rubric weights
- **When** `rank_atoms()` is called twice with the same inputs
- **Then** both calls return identical rankings (same order, same scores to floating point equality)

### AC2: Keyword Coverage Scoring
- **Given** an atom whose `text_canonical` contains 3 out of 10 JD keywords (case-insensitive, word-boundary)
- **When** `keyword_coverage_score()` is computed
- **Then** the score is 0.3

### AC3: Domain Fit Scoring
- **Given** an atom with `domain_tags=["python", "aws"]` and `tool_tags=["terraform"]`, and JD keywords `["python", "kubernetes", "terraform", "go"]`
- **When** `domain_fit_score()` is computed
- **Then** the score is `2/4 = 0.5` (python and terraform overlap, aws and kubernetes/go do not)

### AC4: Impact Score Passthrough
- **Given** an atom with `strength_score=0.85`
- **When** `impact_score()` is computed
- **Then** the score is 0.85

### AC5: Leadership Score Binary
- **Given** an atom with `atom_type='leadership'`
- **When** `leadership_score()` is computed
- **Then** the score is 1.0
- **And** for any other `atom_type`, the score is 0.0

### AC6: Diversity Penalty
- **Given** 4 atoms sharing `role_id='role-A'`, ranked 1st, 3rd, 5th, 8th by base score
- **When** diversity penalties are applied during selection
- **Then** the 1st atom from role-A gets penalty `0.85^0 = 1.0`, the 2nd gets `0.85^1 = 0.85`, the 3rd gets `0.85^2 = 0.7225`, the 4th gets `0.85^3 = 0.614125` (using `settings.diversity_penalty_factor`, default 0.85)

### AC7: Eligibility Filter
- **Given** atoms with `review_status='pending'`, `review_status='rejected'`, or `confidential=1`
- **When** `rank_atoms()` queries the database
- **Then** those atoms are excluded from scoring entirely

### AC8: Configurable Top N
- **Given** 20 eligible atoms
- **When** `rank_atoms()` is called with `top_n=5`
- **Then** exactly 5 atoms are returned, corresponding to the top 5 by final score

### AC9: Null Score Defaults
- **Given** an atom with `strength_score=NULL` and `recency_score=NULL`
- **When** scores are computed
- **Then** `impact_score` defaults to 0.0 and `recency_multiplier` defaults to 0.5

### AC10: Word Boundary Matching
- **Given** JD keyword `"data"` and atom text `"database management"`
- **When** keyword matching is performed
- **Then** `"data"` does NOT match `"database"` (word boundary enforcement)

## Test Definition

### Unit Tests

File: `tests/unit/test_retriever.py`

- `test_keyword_coverage_score_basic` -- Atom text contains 3/10 keywords. Assert score == 0.3. **(AC2)**
- `test_keyword_coverage_score_case_insensitive` -- Keywords in mixed case match atom text in different case. Assert all matched. **(AC2)**
- `test_keyword_coverage_score_word_boundary` -- Keyword "data" does not match "database". Keyword "go" does not match "goland". **(AC10)**
- `test_keyword_coverage_score_multi_word_keyword` -- Keyword "data pipeline" matches atom text containing "data pipeline design" but not "data-driven pipeline". **(AC2, AC10)**
- `test_keyword_coverage_score_includes_tags` -- Keywords found in `domain_tags` and `tool_tags` are counted, not just `text_canonical`. **(AC2)**
- `test_keyword_coverage_score_zero_keywords` -- Empty JD keywords list returns 0.0 (division by zero guard). **(AC2)**
- `test_domain_fit_score_partial_overlap` -- 2 of 4 keywords overlap with atom tags. Assert score == 0.5. **(AC3)**
- `test_domain_fit_score_no_overlap` -- No tags match any keyword. Assert score == 0.0. **(AC3)**
- `test_domain_fit_score_full_overlap` -- All atom tags match keywords. Assert score == 1.0. **(AC3)**
- `test_impact_score_passthrough` -- strength_score=0.85 returns 0.85. **(AC4)**
- `test_impact_score_null_default` -- strength_score=None returns 0.0. **(AC9)**
- `test_leadership_score_leadership_type` -- atom_type='leadership' returns 1.0. **(AC5)**
- `test_leadership_score_non_leadership_type` -- atom_type='achievement' returns 0.0. **(AC5)**
- `test_recency_multiplier_null_default` -- recency_score=None returns 0.5. **(AC9)**
- `test_diversity_penalty_same_role` -- 4 atoms from same role get penalties 1.0, 0.85, 0.7225, 0.614125 (using default diversity_penalty_factor=0.85). **(AC6)**
- `test_diversity_penalty_null_role_id` -- Atoms with role_id=None each get penalty 1.0 (treated as unique roles). **(AC6)**
- `test_rank_atoms_deterministic` -- Call rank_atoms() twice with identical DB state and analysis. Assert identical results. **(AC1)**
- `test_rank_atoms_excludes_non_accepted` -- Atoms with review_status != 'accepted' are absent from results. **(AC7)**
- `test_rank_atoms_excludes_confidential` -- Atoms with confidential=1 are absent from results. **(AC7)**
- `test_rank_atoms_top_n` -- 20 eligible atoms, top_n=5. Assert len(result) == 5. **(AC8)**
- `test_rank_atoms_top_n_exceeds_available` -- 3 eligible atoms, top_n=12. Assert len(result) == 3 (no padding). **(AC8)**
- `test_final_score_formula` -- Manually compute expected final_score for a known atom and analysis. Assert match within 1e-9 tolerance. **(AC1)**
- `test_tie_breaking_by_atom_id` -- Two atoms with identical final scores. Assert the one with lexicographically smaller atom_id ranks first. **(AC1)**

## Files to Create/Modify

- `pipeline/retriever.py` -- New module: `keyword_coverage_score()`, `domain_fit_score()`, `impact_score()`, `leadership_score()`, `ScoredAtom` dataclass, `rank_atoms()` function with eligibility filter, scoring, diversity penalty, and top-N selection (create)
- `pipeline/config.py` -- Uses `resume_top_n` and `cover_letter_top_n` settings already defined by Story 1.3 (no modification needed)
- `tests/unit/test_retriever.py` -- New test file with 23 unit tests covering all scoring functions, eligibility, determinism, and edge cases (create)
