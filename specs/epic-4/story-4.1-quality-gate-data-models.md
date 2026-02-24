---
id: "4.1"
epic: 4
title: "Quality Gate Data Models"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: high
estimation: small
depends_on: ["2.1"]
---

# Story 4.1 — Quality Gate Data Models

## User Story
As a pipeline developer, I want well-defined data models for the quality gate output so that quality evaluation results are structured, serializable, and consistent with the rest of the pipeline's data model conventions.

## Technical Context
The quality gate produces per-bullet scores and an overall verdict. These models capture that output in a form that can be serialized to JSON (for storage in `run_outputs.lint_report_json`), merged into the existing `LintResult`, and displayed at HITL Gate C.

Models use Pydantic `BaseModel` to stay consistent with server response models and enable automatic JSON schema generation. The pass/fail threshold is configurable: by default, composition fails the quality gate if more than 30% of bullets score below 3.0 on a 5.0 scale.

Key design decisions:
- `BulletQualityScore` is per-bullet, identified by location string (e.g., "experience[0].bullets[2]") so the HITL display and repair loop can reference specific bullets.
- `QualityGateResult` is the top-level envelope returned by the evaluator. It carries the provider name for provenance logging.
- Score dimensions (technical_depth, commercial_relevance, seniority_signal, evidence_quality, clarity) are each 0.0-5.0 floats. `overall` is the weighted mean.
- `revision_instruction` on each bullet is optional; populated only when the bullet fails, giving the repair prompt a targeted instruction.

## Acceptance Criteria

### AC1: BulletQualityScore schema completeness
- **Given** a `BulletQualityScore` instance
- **When** all fields are populated
- **Then** it contains: `location` (str), `technical_depth` (float), `commercial_relevance` (float), `seniority_signal` (float), `evidence_quality` (float), `clarity` (float), `overall` (float), `issues` (list[str]), and `revision_instruction` (str | None)

### AC2: QualityGateResult schema completeness
- **Given** a `QualityGateResult` instance
- **When** all fields are populated
- **Then** it contains: `quality_pass` (bool), `quality_provider` (str), `overall_score` (float), `bullet_scores` (list[BulletQualityScore]), `quality_failures` (list[str]), and `quality_warnings` (list[str])

### AC3: JSON round-trip serialization
- **Given** a fully populated `QualityGateResult`
- **When** serialized to JSON and deserialized back
- **Then** the reconstructed object is equal to the original

### AC4: Configurable pass/fail threshold
- **Given** a `QualityGateResult` with 10 bullets, 4 of which score below 3.0
- **When** evaluated against the default threshold (30%)
- **Then** `quality_pass` is `False` (40% > 30%)
- **Given** the same result evaluated against a threshold of 50%
- **Then** `quality_pass` is `True` (40% < 50%)

### AC5: Score range validation
- **Given** a `BulletQualityScore` with a dimension value outside 0.0-5.0
- **When** the model is instantiated
- **Then** a validation error is raised

## Test Definition

### Unit Tests
- Instantiate `BulletQualityScore` with valid data; assert all fields accessible and correctly typed.
- Instantiate `BulletQualityScore` with out-of-range score (e.g., 6.0); assert `ValidationError`.
- Instantiate `QualityGateResult` with mixed passing/failing bullets; verify `quality_pass` logic against threshold.
- JSON round-trip: `QualityGateResult.model_dump_json()` then `QualityGateResult.model_validate_json()`; assert equality.
- Verify `revision_instruction` is `None` for passing bullets and populated for failing bullets.

## Files to Create/Modify
- `pipeline/models/quality.py` — Define `BulletQualityScore` and `QualityGateResult` Pydantic models with field validators (create)
