---
id: "3.3"
epic: 3
title: "Upgrade Composer to Use Enriched Atoms with Raw Fallback"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: critical
estimation: medium
depends_on: ["3.1", "3.2", "2.1"]
---

# Story 3.3 — Upgrade Composer to Use Enriched Atoms with Raw Fallback

## User Story
As the pipeline orchestrator, I want the composer to automatically use enriched atom text and v2 prompts when enrichments are available, falling back seamlessly to v1 behavior when they are not, so that the upgrade is non-breaking and the system gracefully handles partial enrichment states.

## Technical Context

This story modifies two existing modules to wire enriched atoms through the composition pipeline. The critical design constraint is **backward compatibility**: if no enriched atoms exist (empty `enriched_atoms` table, fresh install, or atoms that were never enriched), the system must produce identical output to current v1 behavior.

### Changes to `pipeline/composer.py`

**`compose_resume()` modifications:**
1. Accept a new `conn` parameter (sqlite3.Connection) to query the enriched_atoms table.
2. For each atom in the selection list, query `enriched_atoms` for a matching `atom_id`.
3. Build an `enriched_atoms_json` payload where each entry contains:
   - `atom_id`: original atom identifier
   - `text`: raw atom text (always present)
   - `enriched_text`: enriched text from `enriched_atoms` table (null if no enrichment exists)
   - `atom_type`: from the atom record
   - `quality_score`: from enrichment scoring (null if no enrichment)
   - `gap_labels`: list of gap labels from enrichment (empty list if none)
4. **Prompt selection logic**: if ANY atom in the selection has enriched data, use `resume_composer_v2.md`. Otherwise, use `resume_composer_v1.md` with the existing atom format.
5. When using v2 prompt, also interpolate `{{career_writing_principles}}` (loaded via `load_prompt('career_writing_principles_v1.md')` and passed in the variables dict to `interpolate()` — see Story 2.3 AC6 for the caller-loads-and-passes pattern), `{{role_archetype}}`, and `{{seniority_level}}` from the analysis.

**`compose_cover_letter()` modifications:**
- Same pattern as resume: accept `conn`, query enrichments, build enriched payload, select v2 or v1 prompt.
- Cover letter v2 prompt does not use `distinct_role_count`.

**`repair_composition()` and `citation_audit()`:**
- No changes needed. `repair_composition` operates on raw JSON output. `citation_audit` checks atom_ids which are unchanged.

### Changes to `pipeline/hybrid_retriever.py`

**`expand_candidates()` modifications:**
1. Accept optional `prefer_enriched: bool = True` parameter.
2. When `prefer_enriched=True`, LEFT JOIN `enriched_atoms` on `atom_id` during candidate loading.
3. If enriched text exists for an atom, populate `ScoredAtom.text` with the enriched text. Store original raw text in a new optional field `ScoredAtom.raw_text`.
4. If no enriched text exists, `ScoredAtom.text` remains the raw text and `raw_text` is None.

**Enrichment score bonus in `constrained_rerank()`:**
- Atoms with a non-null enrichment quality score receive a small ranking bonus (e.g., +0.05 to total_score). The exact value should be a module-level constant `ENRICHMENT_BONUS = 0.05`.
- This ensures enriched atoms are slightly preferred when scores are close, without dominating retrieval.

### Orchestrator Impact (`pipeline/generate.py`)

The `generate.py` orchestrator must pass the `conn` parameter through to `compose_resume()` and `compose_cover_letter()`. It already has access to the database connection. This is a minimal signature change.

### Fallback Decision Tree

```
Has enriched_atoms table? (migration 015 applied)
  No  -> v1 prompt, raw atoms only (pre-Phase 4.5 install)
  Yes -> Any atom in selection has enrichment?
           No  -> v1 prompt, raw atoms only
           Yes -> v2 prompt, enriched_atoms_json with mixed data
```

## Acceptance Criteria

### AC1: Enriched Atoms Loaded When Available
- **Given** the enriched_atoms table has entries for atoms A1, A2, A3
- **When** `compose_resume()` is called with a selection containing A1, A2, A3, A4 (A4 has no enrichment)
- **Then** the enriched_atoms_json passed to the prompt contains enriched_text for A1-A3 and null enriched_text for A4

### AC2: V2 Prompt Selected When Enrichments Exist
- **Given** at least one atom in the selection has an enrichment record
- **When** `compose_resume()` is called
- **Then** `resume_composer_v2.md` is used as the prompt template
- **Then** `{{career_writing_principles}}`, `{{role_archetype}}`, and `{{seniority_level}}` are interpolated

### AC3: V1 Fallback When No Enrichments Exist
- **Given** the enriched_atoms table is empty OR no atoms in the selection have enrichment records
- **When** `compose_resume()` is called
- **Then** `resume_composer_v1.md` is used as the prompt template
- **Then** the atom payload format is identical to current v1 behavior

### AC4: Cover Letter Same Fallback Pattern
- **Given** the same enrichment conditions as AC2 and AC3
- **When** `compose_cover_letter()` is called
- **Then** the same v2/v1 prompt selection logic applies with `cover_letter_composer_v2.md` / `cover_letter_composer_v1.md`

### AC5: Retriever Prefers Enriched Text
- **Given** `prefer_enriched=True` (default) and enriched_atoms has entries for some candidates
- **When** `expand_candidates()` returns ScoredAtom objects
- **Then** atoms with enrichments have `text` set to enriched text and `raw_text` set to original text
- **Then** atoms without enrichments have `text` set to raw text and `raw_text` is None

### AC6: Enrichment Score Bonus in Reranking
- **Given** two atoms with identical base scores, one with enrichment and one without
- **When** `constrained_rerank()` is called
- **Then** the enriched atom ranks higher due to the ENRICHMENT_BONUS

### AC7: Backward Compatibility — No Enriched Table
- **Given** a database that has NOT had migration 015 applied (no enriched_atoms table)
- **When** the composer or retriever is called
- **Then** the system does not crash
- **Then** v1 behavior is used throughout (v1 prompts, raw atoms)

### AC8: Orchestrator Passes Connection
- **Given** `pipeline/generate.py` orchestrator flow
- **When** it calls `compose_resume()` and `compose_cover_letter()`
- **Then** it passes the `conn` parameter from its existing database connection

## Test Definition

### Unit Tests
- Composer with all-enriched atoms selects v2 prompt and builds correct enriched_atoms_json
- Composer with no enriched atoms selects v1 prompt and passes atoms in v1 format
- Composer with mixed enrichment builds enriched_atoms_json with null enriched_text for unenriched atoms
- Retriever with prefer_enriched=True loads enriched text into ScoredAtom.text
- Retriever with prefer_enriched=False ignores enrichments
- Enrichment bonus applied correctly in reranking
- Missing enriched_atoms table triggers fallback without error
- citation_audit still works with enriched atom_ids

### Integration/E2E Tests (if applicable)
- End-to-end generate flow with enriched atoms produces valid ResumeJSON and CoverLetterJSON (mock LLM)
- End-to-end generate flow without enriched atoms produces same output as v1 (regression)

## Implementation Note
`ScoredAtom` in `pipeline/retriever.py` is a **frozen dataclass** (`@dataclass(frozen=True)`). Adding the `raw_text` field requires adding it as an optional field with a default (`raw_text: str | None = None`) to the class definition itself, NOT attempting to set it post-construction. When populating enriched text, use `dataclasses.replace(atom, text=enriched_text, raw_text=atom.text_canonical)` to create a new instance with the substituted fields.

## Files to Create/Modify
- `pipeline/composer.py` — add conn parameter, enrichment loading, v2/v1 prompt selection, enriched_atoms_json building (modify)
- `pipeline/retriever.py` — add `raw_text: str | None = None` field to `ScoredAtom` frozen dataclass (modify)
- `pipeline/hybrid_retriever.py` — add prefer_enriched flag, LEFT JOIN enriched_atoms, enrichment score bonus, use `dataclasses.replace()` for frozen ScoredAtom (modify)
- `pipeline/generate.py` — pass conn to compose_resume() and compose_cover_letter() (modify)
