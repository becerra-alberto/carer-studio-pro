---
id: "2.1"
epic: 2
title: "Enrichment Data Models and Database Migration"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: critical
estimation: small
depends_on: ["1.1"]
---

# Story 2.1 — Enrichment Data Models and Database Migration

## User Story
As a pipeline developer, I want structured data models for enriched atoms and atom scores, backed by a proper database migration, so that the scorer and enricher modules have a stable persistence layer to read from and write to.

## Technical Context
Raw atoms live in the `atoms` table and are never overwritten. Enrichment produces a separate `enriched_atoms` record per (atom_id, enrichment_version) pair, preserving full history of enrichment attempts. Scoring is independent of enrichment — scores are computed against raw atom text to establish a baseline before any transformation.

**Key design decisions:**
- `EnrichedAtom` and `AtomScore` are frozen dataclasses in `pipeline/models/enrichment.py`, mirroring the project's existing model pattern (see `pipeline/models/atom.py`).
- `enriched_atoms` table uses a UUID primary key (`enrichment_id`) and a unique constraint on `(atom_id, enrichment_version)` to prevent duplicate enrichments for the same version.
- `atom_scores` table uses a UUID primary key (`score_id`) and a unique constraint on `(atom_id, scorer_version)` to prevent duplicate scores for the same scorer version.
- `review_verdict` is a text column with allowed values: `pending_review`, `passed`, `flagged`, `accepted`, `reverted`. The adversarial reviewer (Story 2.4) sets this; human review can override.
- Both tables reference `atoms(atom_id)` as a foreign key. No cascading deletes — if an atom is retired, its enrichments and scores remain for audit.
- Migration number: 015, following the existing 14 migrations in `db/migrations/`.
- `pipeline/models/__init__.py` is updated to re-export the new model classes for convenient imports.

**Deferred:** Cross-provider comparison views and benchmarking tables. The `provider_name` and `model_id` columns are present for future use but no comparison workflow is built in this story.

## Acceptance Criteria

### AC1: EnrichedAtom Dataclass
- **Given** the `pipeline/models/enrichment.py` module exists
- **When** a developer imports `EnrichedAtom`
- **Then** it is a frozen dataclass with fields: `enrichment_id: str`, `atom_id: str`, `enriched_text: str`, `enrichment_version: str`, `provider_name: str`, `model_id: str`, `score_technical_depth: float`, `score_commercial_relevance: float`, `score_seniority_signal: float`, `score_evidence_quality: float`, `score_clarity: float`, `score_overall: float`, `gap_labels: list[str]`, `transformations_applied: list[str]`, `support_flags: list[str]`, `metric_placeholders: list[str]`, `review_verdict: str` (default `'pending_review'`), `review_reasons: list[str]`, `reviewer_provider: str | None`, `created_at: str`, `updated_at: str`

### AC2: AtomScore Dataclass
- **Given** the `pipeline/models/enrichment.py` module exists
- **When** a developer imports `AtomScore`
- **Then** it is a frozen dataclass with fields: `score_id: str`, `atom_id: str`, `scorer_version: str`, `provider_name: str`, `model_id: str`, `technical_depth: float`, `commercial_relevance: float`, `seniority_signal: float`, `evidence_quality: float`, `clarity: float`, `overall: float`, `gap_labels: list[str]`, `rationale: dict`, `created_at: str`

### AC3: Database Migration 015
- **Given** the migration file `db/migrations/015_enrichment_and_scores.sql` exists
- **When** the migration runner executes it against a database with migrations 001-014 applied
- **Then** two new tables are created:
  - `enriched_atoms` with all columns specified in the technical context, FK to `atoms(atom_id)`, unique constraint on `(atom_id, enrichment_version)`
  - `atom_scores` with all columns specified in the technical context, FK to `atoms(atom_id)`, unique constraint on `(atom_id, scorer_version)`

### AC4: Model Re-exports
- **Given** `pipeline/models/__init__.py` is updated
- **When** a developer writes `from pipeline.models import EnrichedAtom, AtomScore`
- **Then** both classes are importable without error

### AC5: JSON Columns Default to Empty
- **Given** a new row is inserted into `enriched_atoms` or `atom_scores`
- **When** JSON columns (`gap_labels`, `transformations_applied`, `support_flags`, `metric_placeholders`, `review_reasons`, `rationale`) are not explicitly set
- **Then** they default to `'[]'` or `'{}'` as appropriate (never NULL)

## Test Definition

### Unit Tests
- Import `EnrichedAtom` and `AtomScore` from `pipeline.models.enrichment` — verify fields and defaults
- Import both from `pipeline.models` — verify re-export works
- `EnrichedAtom` with `review_verdict='pending_review'` default — verify construction without explicit value
- Verify `EnrichedAtom` and `AtomScore` are frozen (attempt mutation raises `FrozenInstanceError`)

### Integration/E2E Tests
- Apply migration 015 on a fresh DB (via `_open_fresh_db`) — verify tables exist with correct columns
- Insert a row into `enriched_atoms` — verify unique constraint on `(atom_id, enrichment_version)` rejects duplicates
- Insert a row into `atom_scores` — verify unique constraint on `(atom_id, scorer_version)` rejects duplicates
- Verify foreign key constraint: inserting into `enriched_atoms` with a nonexistent `atom_id` fails when `PRAGMA foreign_keys=ON`

## Files to Create/Modify
- `pipeline/models/enrichment.py` — EnrichedAtom and AtomScore frozen dataclasses (create)
- `db/migrations/015_enrichment_and_scores.sql` — enriched_atoms and atom_scores tables (create)
- `pipeline/models/__init__.py` — add re-exports for EnrichedAtom, AtomScore (modify)
