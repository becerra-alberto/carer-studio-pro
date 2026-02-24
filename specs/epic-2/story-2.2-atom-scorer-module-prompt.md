---
id: "2.2"
epic: 2
title: "Atom Scorer Module and Prompt"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: medium
depends_on: ["2.1", "1.3"]
---

# Story 2.2 — Atom Scorer Module and Prompt

## User Story
As a pipeline developer, I want an atom scoring module that evaluates raw atoms across five quality dimensions so that I have a quantitative baseline for each atom before enrichment and can identify which atoms need the most improvement.

## Technical Context
Scoring is performed on **raw atoms** (the `text_canonical` column from the `atoms` table), not on enriched text. This establishes a pre-enrichment baseline. The scorer uses an IntelligenceProvider from the registry (Story 1.3) registered for the `scoring` stage.

**Architecture:**
- `pipeline/atom_scorer.py` exposes two public functions:
  - `score_atom(atom_text: str, atom_type: str, provider: IntelligenceProvider) -> AtomScore` — scores a single atom.
  - `score_atoms_batch(conn: sqlite3.Connection, *, provider: IntelligenceProvider, force: bool = False) -> list[AtomScore]` — scores all accepted atoms that lack a score for the current scorer version. If `force=True`, re-scores all accepted atoms regardless.
- The scorer prompt (`prompts/atom_scorer_v1.md`) defines a 5-dimension rubric:
  - **technical_depth** (1-5): specificity of tools, technologies, architectural decisions.
  - **commercial_relevance** (1-5): connection to business outcomes, revenue, user impact.
  - **seniority_signal** (1-5): evidence of ownership, scope, influence, decision-making authority.
  - **evidence_quality** (1-5): presence of metrics, timelines, team sizes, concrete details.
  - **clarity** (1-5): readability, conciseness, absence of jargon without explanation.
- **overall** = weighted mean of 5 dimensions. Default weights are equal (0.2 each), configurable via `pipeline/config.py` Settings dataclass.
- **gap_labels**: list of strings identifying specific weaknesses (e.g., `"no_metrics"`, `"passive_voice"`, `"vague_scope"`, `"missing_outcome"`, `"no_team_context"`). The prompt defines the full label vocabulary.
- **rationale**: dict with per-dimension reasoning strings for auditability.
- Output JSON schema: `{"technical_depth": float, "commercial_relevance": float, "seniority_signal": float, "evidence_quality": float, "clarity": float, "overall": float, "gap_labels": [...], "rationale": {"technical_depth": "...", ...}}`.
- Fail-closed: if LLM output fails JSON parse or schema validation, the atom is skipped and logged (consistent with project-wide fail-closed rule).

**Prompt design:**
- Includes calibration examples at score levels 1, 3, and 5 for each dimension so the LLM has concrete anchors.
- Atom type is provided as context (e.g., an `achievement` atom is judged differently from a `responsibility` atom).
- Scorer version string is derived from prompt file hash for reproducibility.

## Acceptance Criteria

### AC1: Single Atom Scoring
- **Given** a raw atom text string and atom type
- **When** `score_atom(text, atom_type, provider)` is called
- **Then** it returns an `AtomScore` with all 5 dimension scores as floats between 1.0 and 5.0, an overall score, gap_labels as a list, and rationale as a dict

### AC2: Batch Scoring Skips Already-Scored
- **Given** a database with 5 accepted atoms, 2 of which already have scores for the current scorer version
- **When** `score_atoms_batch(conn, provider=provider)` is called without `force=True`
- **Then** only the 3 unscored atoms are processed and 3 new `AtomScore` records are inserted

### AC3: Force Re-Score
- **Given** a database with 5 accepted atoms, all with existing scores
- **When** `score_atoms_batch(conn, provider=provider, force=True)` is called
- **Then** all 5 atoms are re-scored and their score records are replaced (upsert on unique constraint)

### AC4: Overall Score Calculation
- **Given** dimension scores `{technical_depth: 4, commercial_relevance: 2, seniority_signal: 3, evidence_quality: 5, clarity: 3}`
- **When** overall is computed with default equal weights
- **Then** overall = 3.4 (mean of 4+2+3+5+3 = 17, /5 = 3.4)

### AC5: Gap Label Assignment
- **Given** an atom with text "Worked on backend systems" (vague, no metrics, no outcome)
- **When** scored by the LLM (mocked in tests)
- **Then** gap_labels includes at least `"vague_scope"` and `"no_metrics"`

### AC6: Fail-Closed on Invalid LLM Output
- **Given** the provider returns malformed JSON or missing required fields
- **When** `score_atom()` attempts to parse the response
- **Then** the atom is skipped, the error is logged with atom_id and raw output, and no score record is written

### AC7: Prompt File Follows Registry Conventions
- **Given** the file `prompts/atom_scorer_v1.md` exists
- **When** inspected
- **Then** it has YAML frontmatter with: purpose, input variables (`atom_text`, `atom_type`), expected output schema, version, date. It contains calibration examples for scores 1, 3, and 5 across all dimensions.

## Test Definition

### Unit Tests
- Mock provider returns valid score JSON fixture -> verify `AtomScore` model populated correctly with all fields
- Mock provider returns JSON with `overall` omitted -> verify module computes overall from weighted mean
- Mock provider returns invalid JSON -> verify function raises/returns gracefully, no DB write
- Mock provider returns scores outside 1-5 range -> verify validation rejects
- Batch scoring with mix of scored/unscored atoms -> verify only unscored are processed (count provider invocations)
- Batch scoring with `force=True` -> verify all atoms are processed regardless of existing scores
- Score ordering test: provide two fixture atoms with known quality difference -> verify higher-quality atom gets higher overall score
- Verify scorer_version is derived from prompt file hash (deterministic for same prompt content)
- Verify gap_labels are drawn from defined vocabulary (no freeform strings)

### Integration/E2E Tests
- Score a batch of atoms against a fresh DB with migration 015 applied -> verify atom_scores rows exist with correct foreign keys
- Verify unique constraint: scoring same atom twice with same scorer_version uses upsert, not duplicate insert

## Files to Create/Modify
- `pipeline/atom_scorer.py` — score_atom() and score_atoms_batch() functions (create)
- `prompts/atom_scorer_v1.md` — scoring prompt with 5-dimension rubric and calibration examples (create)
