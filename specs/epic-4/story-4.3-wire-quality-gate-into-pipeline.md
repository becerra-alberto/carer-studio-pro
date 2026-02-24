---
id: "4.3"
epic: 4
title: "Wire Quality Gate into Generation Pipeline"
status: pending
source_prd: "tasks/prd-phase45-intelligence-writing.md"
priority: critical
estimation: medium
depends_on: ["4.2"]
---

# Story 4.3 — Wire Quality Gate into Generation Pipeline

## User Story
As a job applicant, I want the quality gate to run automatically after structural linting so that I receive both structural and writing quality feedback before my final review at Gate C, with an option to skip it for fast iteration.

## Technical Context
The generation pipeline in `pipeline/generate.py` currently flows: retrieve atoms, compose, structural lint, HITL Gate C, render, deliver. This story inserts the quality gate between structural lint and Gate C.

**Pipeline modification (generate.py):**
After `lint_outputs()` returns a passing `LintResult`, call `evaluate_quality()`. If the quality gate fails (too many weak bullets), call `repair_quality()` once on the failing bullets, substitute the repaired bullets back into the composed output, then re-evaluate. If it still fails after one repair attempt, proceed to Gate C with the quality failures visible (the user decides whether to continue). This mirrors the single-pass structural repair pattern in `pipeline/composer.py`.

**LintResult extension (pipeline/models/lint.py):**
Extend `LintResult` with optional quality fields: `quality_pass` (bool | None), `quality_scores` (list[BulletQualityScore] | None), `quality_failures` (list[str] | None), `quality_warnings` (list[str] | None), `quality_provider` (str | None), `overall_quality_score` (float | None). When quality gate is skipped, these remain `None`. A helper method `merged_pass` returns `True` only if both `pass_` and `quality_pass` are `True` (or quality is `None` when skipped).

**HITL Gate C update (pipeline/hitl.py):**
Display quality gate results alongside structural lint. Show: quality PASS/FAIL badge, overall quality score, per-bullet quality breakdown (location, score, issues), revision instructions for failing bullets, and quality provider name. If quality gate was skipped, show "[Quality gate skipped]".

**Skip flag:**
`--skip-quality-gate` CLI flag on the `generate-assets` command. When set, the quality gate step is bypassed entirely. Useful for fast iteration where the user only wants structural checks.

**Storage:**
The merged `LintResult` (including quality fields) is serialized to `run_outputs.lint_report_json`, preserving full provenance for later analysis.

## Acceptance Criteria

### AC1: Quality gate runs after structural lint
- **Given** structural lint passes
- **When** generation pipeline proceeds
- **Then** `evaluate_quality()` is called with the composed resume, cover letter, analysis, and enriched atoms (if available)

### AC2: Quality gate failure triggers single repair
- **Given** quality gate returns `quality_pass=False`
- **When** the pipeline processes the failure
- **Then** `repair_quality()` is called once with the failing bullets and their revision instructions, the repaired bullets are substituted into the composed output, and `evaluate_quality()` is called again on the updated output

### AC3: Repair failure proceeds to Gate C with warnings
- **Given** quality gate fails after the repair attempt
- **When** the pipeline moves to Gate C
- **Then** the HITL display shows quality failures, and the user can choose to continue or abort

### AC4: LintResult extended with quality fields
- **Given** a `LintResult` after quality gate execution
- **When** the result is inspected
- **Then** it contains `quality_pass`, `quality_scores`, `quality_failures`, `quality_warnings`, `quality_provider`, and `overall_quality_score` fields

### AC5: merged_pass logic
- **Given** a `LintResult` with `pass_=True` and `quality_pass=False`
- **When** `merged_pass` is called
- **Then** it returns `False`
- **Given** a `LintResult` with `pass_=True` and `quality_pass=None` (quality skipped)
- **When** `merged_pass` is called
- **Then** it returns `True`

### AC6: Skip flag bypasses quality gate
- **Given** the `--skip-quality-gate` flag is set
- **When** the generation pipeline runs
- **Then** `evaluate_quality()` is never called, quality fields in `LintResult` are `None`, and the HITL display shows "[Quality gate skipped]"

### AC7: HITL Gate C displays quality information
- **Given** quality gate has run and produced results
- **When** Gate C is displayed
- **Then** the display includes: quality PASS/FAIL status, overall quality score, per-bullet scores with locations, issues for failing bullets, revision instructions, and the quality provider name

### AC8: Merged lint report persisted
- **Given** generation completes (regardless of quality pass/fail)
- **When** `run_outputs.lint_report_json` is examined
- **Then** it contains both structural and quality lint data

## Test Definition

### Unit Tests
- Mock `evaluate_quality` to return passing result; assert pipeline proceeds to Gate C without calling `repair_quality`.
- Mock `evaluate_quality` to return failing result, mock `repair_quality` to return improved bullets, mock second `evaluate_quality` to return passing; assert repair was called once and second evaluation used repaired output.
- Mock both `evaluate_quality` calls to return failing; assert pipeline proceeds to Gate C with quality failures in lint result.
- Set `--skip-quality-gate`; assert `evaluate_quality` never called and quality fields are `None`.
- Verify `LintResult.merged_pass` returns correct values for all combinations of `pass_` and `quality_pass`.
- Verify serialized `lint_report_json` includes quality fields.

### Integration Tests
- End-to-end generation with mock LLM provider; assert final lint report contains both structural and quality sections.

## Files to Create/Modify
- `pipeline/generate.py` — Add quality gate step after structural lint, add `--skip-quality-gate` flag (modify)
- `pipeline/models/lint.py` — Extend `LintResult` with quality fields and `merged_pass` method (modify)
- `pipeline/linter.py` — Add merge helper to combine `LintResult` and `QualityGateResult` (modify)
- `pipeline/hitl.py` — Update Gate C display to show quality gate results (modify)
