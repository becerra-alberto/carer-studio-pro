---
id: "15.5"
epic: 15
title: "Lint Score Trends + insights CLI Command"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: medium
depends_on: ["15.3", "15.4"]
---

# Story 15.5 --- Lint Score Trends + `insights` CLI Command

## User Story
As a user, I want to see my lint score trend across recent runs and receive periodic insights about atom freshness, so that I can understand whether my application quality is improving or declining over time.

## Technical Context

This story creates the `pipeline/insights.py` module and the `insights` CLI entry point. The `insights` command aggregates multiple analytics modules into a single coherent report:

1. **Lint score trends** (new, this story) -- from `run_outputs.lint_report_json`.
2. **Company history** (from Story 15.3) -- `company_history()` in `pipeline/dashboard.py`.
3. **Atom usage** (from Story 15.3) -- `atom_usage()` in `pipeline/dashboard.py`.
4. **Archetype analytics** (from Story 15.4) -- `archetype_analytics()` in `pipeline/dashboard.py`.

The `run_outputs` table (`db/migrations/006_runs_pipeline.sql` lines 47--55) stores `lint_report_json` as a TEXT column containing serialized JSON. The linter (`pipeline/linter.py`) produces a `LintResult` model with an `overall_score` field (float, 0.0 to 1.0). To compute weekly averages, the query joins `run_outputs` with `runs` to access `runs.started_at` (the timestamp for grouping by week).

**Lint score trends** computes the average `overall_score` per ISO week for the last 8 weeks. The trend direction is determined by simple linear regression over the weekly averages. If only stdlib is available, the slope is computed manually: `slope = (n * sum(x*y) - sum(x) * sum(y)) / (n * sum(x^2) - sum(x)^2)` where `x` is the week index (0-7) and `y` is the weekly average. If the slope > 0.01, the trend is "improving"; if slope < -0.01, "declining"; otherwise "flat". NumPy is already a project dependency (from Phase 3 embeddings), so `numpy.polyfit(x, y, 1)` is also acceptable.

**Atom freshness** computes the percentage of accepted atoms in each recency bucket:
- Created/updated within 6 months
- Created/updated 6--18 months ago
- Created/updated 18+ months ago

The buckets use `MAX(created_at, updated_at)` from the `atoms` table.

### Key References

- `db/migrations/006_runs_pipeline.sql` lines 47--55 -- `run_outputs` table (`lint_report_json`).
- `db/migrations/006_runs_pipeline.sql` lines 12--27 -- `runs` table (`started_at` for week grouping).
- `db/migrations/001_initial_schema.sql` lines 47--65 -- `atoms` table (`created_at`, `updated_at`, `review_status`).
- `pipeline/dashboard.py` -- `company_history()`, `atom_usage()`, `archetype_analytics()` (Stories 15.1, 15.3, 15.4).
- `pipeline/cli.py` lines 25--69 -- canonical CLI entry point pattern.
- PRD FR-10 -- full specification of lint score trends and the `insights` command.
- PRD G-8 -- goal for surfacing atom usage patterns.

## Acceptance Criteria

### AC1: `insights` CLI Entry Point Exists
- **Given** the pipeline package is installed
- **When** I run `insights --help`
- **Then** the command prints usage information including `--db` and `--debug` options

### AC2: Weekly Lint Score Averages
- **Given** runs across 4 different weeks with known lint scores
- **When** I run `insights`
- **Then** the output includes a table with weekly averages for each week

### AC3: Trend Direction -- Improving
- **Given** weekly lint averages that increase from 0.70 to 0.85 over 6 weeks
- **When** I call `lint_score_trends(conn)`
- **Then** the result includes `trend = "improving"`

### AC4: Trend Direction -- Declining
- **Given** weekly lint averages that decrease from 0.85 to 0.70 over 6 weeks
- **When** I call `lint_score_trends(conn)`
- **Then** the result includes `trend = "declining"`

### AC5: Trend Direction -- Flat
- **Given** weekly lint averages that hover around 0.80 with negligible variation
- **When** I call `lint_score_trends(conn)`
- **Then** the result includes `trend = "flat"`

### AC6: Atom Freshness Buckets
- **Given** 10 accepted atoms: 4 updated within 6 months, 3 updated 6--18 months ago, 3 updated 18+ months ago
- **When** I call `atom_freshness(conn)`
- **Then** the result includes `{"< 6 months": 40.0, "6-18 months": 30.0, "18+ months": 30.0}` (percentages)

### AC7: Insights Report Includes All Sections
- **Given** a database with applications, runs, and atoms
- **When** I run `insights`
- **Then** the output includes sections for: lint score trends, atom freshness, company history, atom usage, and archetype distribution

### AC8: Insufficient Data Handled Gracefully
- **Given** a database with fewer than 2 weeks of run data
- **When** I run `insights`
- **Then** the lint trends section shows "Insufficient data for trend analysis" and no trend direction
- **And** other sections still render normally

### AC9: Empty Database
- **Given** a freshly migrated database with no data
- **When** I run `insights`
- **Then** the output shows "No data available" messages for each section without errors

## Test Definition

### Unit Tests (`tests/unit/test_insights.py` -- create)

- `test_lint_score_trends_weekly_averages` -- Seed runs across 4 weeks with known lint scores (via `run_outputs.lint_report_json`). Call `lint_score_trends(conn)`. Assert weekly averages match expected values.

- `test_lint_score_trends_improving` -- Seed runs with monotonically increasing lint scores across 6 weeks. Assert `trend == "improving"`.

- `test_lint_score_trends_declining` -- Seed runs with monotonically decreasing lint scores across 6 weeks. Assert `trend == "declining"`.

- `test_lint_score_trends_flat` -- Seed runs with constant lint scores. Assert `trend == "flat"`.

- `test_lint_score_trends_insufficient_data` -- Seed runs in only 1 week. Assert result indicates insufficient data.

- `test_atom_freshness_buckets` -- Seed atoms with known `created_at` and `updated_at` dates spanning the three buckets. Call `atom_freshness(conn)`. Assert percentages match expected values.

- `test_atom_freshness_all_recent` -- Seed all atoms within 6 months. Assert `< 6 months` bucket is 100%.

- `test_atom_freshness_empty_db` -- Call on empty DB. Assert no error and empty/zero result.

- `test_insights_format_all_sections` -- Call `format_insights(data)` with a complete data dict. Assert the formatted string contains section headers for all 5 sections.

- `test_insights_cli_entry_point` -- Verify that `insights_cli` function exists in `pipeline.cli` and is callable.

## Files to Create/Modify
- `pipeline/insights.py` -- New module: `lint_score_trends(conn) -> dict`, `atom_freshness(conn) -> dict`, `compile_insights(conn) -> dict`, `format_insights(data) -> str` (create)
- `pipeline/cli.py` -- Add `insights_cli` entry point (modify)
- `pyproject.toml` -- Add `insights = "pipeline.cli:insights_cli"` to `[project.scripts]` (modify)
- `tests/unit/test_insights.py` -- Unit tests for lint trends and atom freshness (create)
