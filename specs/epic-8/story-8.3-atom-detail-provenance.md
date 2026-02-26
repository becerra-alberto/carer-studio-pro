---
id: "8.3"
epic: 8
title: "Atom Detail with Provenance Chain"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["6.2", "7.1"]
---

# Story 8.3 — Atom Detail with Provenance Chain

## User Story
As a GUI developer, I want a single endpoint that returns the full atom record with its complete provenance chain, scores, enrichments, and selection history so that the Atom Detail view can trace every bullet back to its source document.

## Technical Context

New endpoint: `GET /api/v1/atoms/{id}`

This is the most data-rich endpoint in the API. It joins across six tables to build a complete provenance chain: `atoms` -> `atom_sources` -> `segments` -> `artifacts`, plus `atom_scores`, `enriched_atoms`, and `run_selections` joined with `runs` and `applications`.

The provenance chain is the core value proposition of Phase 4.6: every bullet in the final output must be traceable through enriched text -> raw atom -> verbatim quote -> source segment -> original document.

Implementation details:
- **sources**: JOIN `atom_sources` -> `segments` -> `artifacts`. Each source includes the verbatim `quote`, character offsets, the full `segment_text`, and the artifact's `source_path` and display name. The `provenance_verified` flag comes from migration 019.
- **scores**: Single row from `atom_scores` for this atom (latest by `scored_at` if multiple exist). Includes all 5 dimensions, `overall`, `gap_labels` (JSON array), `scorer_version`, `provider_name`, `model_name` (Decision 1), and `triggered_by`. All score dimensions and `overall` must be explicitly cast to `float` (Decision 3).
- **enrichment**: Single row from `enriched_atoms` (latest by `enriched_at`). Includes `enriched_text`, `quality_score` (cast to `float`, Decision 3), `review_verdict`, `violations` (JSON array), `provider_name`, `model_name` (Decision 1), `triggered_by`, `enrichment_version`.
- **selection_history**: JOIN `run_selections` -> `runs` -> `applications`. Each entry includes the `run_id`, `application_company`, `application_title`, `selected_at`, and `enrichment_version` used during that run.
- When a sub-object has no data (no scores row, no enrichment row), return `null` for that field — not a 404.
- All database access uses `_get_db_connection()` with try/finally cleanup.

Response shape:
```json
{
  "atom_id": "uuid",
  "text_canonical": "...",
  "atom_type": "achievement",
  "review_status": "accepted",
  "created_at": "...",
  "sources": [
    {
      "segment_id": "uuid",
      "quote": "...",
      "start_offset": 120,
      "end_offset": 245,
      "provenance_verified": 1,
      "segment_text": "...",
      "artifact_id": "uuid",
      "source_path": "user_docs/resume_2024.pdf",
      "artifact_name": "resume_2024.pdf"
    }
  ],
  "scores": {
    "scorer_version": 1,
    "scored_at": "...",
    "provider_name": "claude_subprocess",
    "model_name": "haiku",
    "triggered_by": "auto_orchestration",
    "technical_depth": 4.0,
    "commercial_relevance": 3.5,
    "seniority_signal": 4.2,
    "evidence_quality": 3.8,
    "clarity": 4.5,
    "overall": 4.0,
    "gap_labels": ["no_metrics"]
  },
  "enrichment": {
    "enrichment_version": 2,
    "enriched_text": "...",
    "quality_score": 4.1,
    "review_verdict": "passed",
    "violations": [],
    "provider_name": "claude_subprocess",
    "model_name": "sonnet",
    "triggered_by": "user",
    "enriched_at": "..."
  },
  "selection_history": [
    {
      "run_id": "uuid",
      "application_company": "Stripe",
      "application_title": "Senior Backend Engineer",
      "selected_at": "...",
      "enrichment_version": 2
    }
  ]
}
```

## Acceptance Criteria

### AC1: Full provenance chain
- **Given** an atom with sources, scores, enrichment, and selection history all populated
- **When** I call `GET /api/v1/atoms/{id}`
- **Then** the response is 200 with all nested objects (`sources`, `scores`, `enrichment`, `selection_history`) fully populated and matching the schema

### AC2: Provenance source includes artifact metadata
- **Given** an atom linked via `atom_sources` to a segment from an artifact at `user_docs/resume_2024.pdf`
- **When** I call `GET /api/v1/atoms/{id}`
- **Then** `sources[0]` includes `artifact_id`, `source_path: "user_docs/resume_2024.pdf"`, and `artifact_name: "resume_2024.pdf"`

### AC3: Atom without scores
- **Given** an atom with id="atom-1" that has sources but no `atom_scores` row
- **When** I call `GET /api/v1/atoms/atom-1`
- **Then** the response is 200 with `scores: null` and other fields populated

### AC4: Atom without enrichment
- **Given** an atom with id="atom-2" that has sources and scores but no `enriched_atoms` row
- **When** I call `GET /api/v1/atoms/atom-2`
- **Then** the response is 200 with `enrichment: null` and other fields populated

### AC5: Nonexistent atom
- **Given** no atom with id="nonexistent" exists
- **When** I call `GET /api/v1/atoms/nonexistent`
- **Then** the response is 404 with a descriptive error message

### AC6: provider_name and model_name present (Decision 1)
- **Given** an atom with scores scored by provider "claude_subprocess" and model "haiku"
- **When** I call `GET /api/v1/atoms/{id}`
- **Then** `scores.provider_name` is `"claude_subprocess"` and `scores.model_name` is `"haiku"`

### AC7: All score dimensions are float (Decision 3)
- **Given** an atom with scores where dimensions are stored as various numeric types in SQLite
- **When** I call `GET /api/v1/atoms/{id}`
- **Then** each of `technical_depth`, `commercial_relevance`, `seniority_signal`, `evidence_quality`, `clarity`, and `overall` is `isinstance(float)`

### AC8: quality_score is float (Decision 3)
- **Given** an atom with enrichment where `quality_score` is stored in SQLite
- **When** I call `GET /api/v1/atoms/{id}`
- **Then** `enrichment.quality_score` is `isinstance(float)`

### AC9: Selection history includes application context
- **Given** an atom that was selected in a run for application "Stripe / Senior Backend Engineer"
- **When** I call `GET /api/v1/atoms/{id}`
- **Then** `selection_history[0]` includes `application_company: "Stripe"` and `application_title: "Senior Backend Engineer"`

## Test Definition

### Unit Tests
- `test_atom_detail_full_provenance_chain` — Create atom with sources, scores, enrichment, and selection history; verify all nested objects present and correctly shaped
- `test_atom_detail_sources_include_artifact_metadata` — Verify `source_path` and `artifact_name` in sources array
- `test_atom_detail_no_scores` — Create atom without scores row; verify `scores: null`
- `test_atom_detail_no_enrichment` — Create atom without enrichment row; verify `enrichment: null`
- `test_atom_detail_not_found` — Request nonexistent atom; verify 404
- `test_atom_detail_provider_name_model_name` — Verify `provider_name` and `model_name` present in scores and enrichment (Decision 1)
- `test_atom_detail_score_dimensions_are_float` — Verify all 5 dimensions + overall are `isinstance(float)` (Decision 3)
- `test_atom_detail_quality_score_is_float` — Verify `enrichment.quality_score` is `isinstance(float)` (Decision 3)
- `test_atom_detail_selection_history_includes_app_context` — Verify selection history entries include company and title from the application
- `test_atom_detail_gap_labels_is_list` — Verify `scores.gap_labels` is a list (parsed from JSON column)
- `test_atom_detail_violations_is_list` — Verify `enrichment.violations` is a list (parsed from JSON column)

### Integration/E2E Tests
- Playwright test: start server, create atom with full provenance chain via direct DB setup, then `GET /api/v1/atoms/{id}` and verify nested response shape. Port 18104.

## Files to Create/Modify
- `server/main.py` — Add `GET /api/v1/atoms/{id}` handler with multi-table JOIN queries (modify)
- `server/models.py` — Add `AtomSource`, `AtomScoreDetail`, `AtomEnrichmentDetail`, `AtomSelectionEntry`, `AtomDetailResponse` Pydantic models (modify)
