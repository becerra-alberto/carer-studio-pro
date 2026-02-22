---
id: "1.3"
epic: 1
title: "Phase 2 Configuration Settings"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: small
depends_on: []
---

# Story 1.3 — Phase 2 Configuration Settings

## User Story
As a developer, I want Phase 2 configurable values added to the Settings dataclass so that retrieval limits, lint thresholds, page limits, delivery paths, and template directories are centrally managed with sensible defaults and environment variable overrides, matching the Phase 1 configuration pattern.

## Technical Context
Phase 1 established `pipeline/config.py` as a frozen dataclass (`Settings`) with fields backed by environment variable readers (`_env`, `_env_bool`, `_env_int`). Each field has a hardcoded default that can be overridden by a `CARER_*` environment variable.

Phase 2 adds a `_env_float` helper for float-typed settings and extends `Settings` with the following fields, all prefixed with `CARER_` for environment variable overrides:

| Field | Type | Default | Env Var | PRD Source |
|-------|------|---------|---------|------------|
| `resume_top_n` | int | 12 | `CARER_RESUME_TOP_N` | Retriever: top N atoms for resume |
| `cover_letter_top_n` | int | 5 | `CARER_COVER_LETTER_TOP_N` | Retriever: top N atoms for cover letter |
| `diversity_penalty_factor` | float | 0.85 | `CARER_DIVERSITY_PENALTY_FACTOR` | Retriever: diminishing returns multiplier per duplicate role |
| `keyword_coverage_threshold` | float | 0.70 | `CARER_KEYWORD_COVERAGE_THRESHOLD` | Linter: minimum keyword coverage ratio |
| `quantification_rate_threshold` | float | 0.50 | `CARER_QUANTIFICATION_RATE_THRESHOLD` | Linter: minimum bullet quantification ratio |
| `readability_max_grade` | float | 14.0 | `CARER_READABILITY_MAX_GRADE` | Linter: max Flesch-Kincaid grade level for cover letter |
| `max_resume_pages` | int | 2 | `CARER_MAX_RESUME_PAGES` | Linter: max estimated resume pages |
| `max_cover_letter_pages` | int | 1 | `CARER_MAX_COVER_LETTER_PAGES` | Linter: max estimated cover letter pages |
| `delivery_base_path` | str | `~/Documents/JobApps` | `CARER_DELIVERY_BASE_PATH` | Deliverer: base directory for output files |
| `template_dir` | str | `templates/` | `CARER_TEMPLATE_DIR` | Renderer: directory containing HTML/CSS templates |

A new `_env_float` helper follows the same pattern as `_env_int`: reads the env var, returns default if empty, otherwise converts to float. The `delivery_base_path` gets a `delivery_base_path_resolved` property (like `db_path_resolved`) that expands `~` and resolves to an absolute path. Similarly, `template_dir` gets a `template_dir_resolved` property.

The dataclass remains frozen. No validation beyond type conversion is performed at the config level -- downstream modules validate semantic constraints (e.g., thresholds must be 0-1).

## Acceptance Criteria

### AC1: All Phase 2 Fields Have Correct Defaults
- **Given** no `CARER_*` environment variables are set for Phase 2 settings
- **When** `Settings()` is instantiated
- **Then** `resume_top_n == 12`, `cover_letter_top_n == 5`, `diversity_penalty_factor == 0.85`, `keyword_coverage_threshold == 0.70`, `quantification_rate_threshold == 0.50`, `readability_max_grade == 14.0`, `max_resume_pages == 2`, `max_cover_letter_pages == 1`, `delivery_base_path == "~/Documents/JobApps"`, `template_dir == "templates/"`

### AC2: Environment Variable Overrides Work
- **Given** `CARER_RESUME_TOP_N=20` is set in the environment
- **When** `Settings()` is instantiated
- **Then** `resume_top_n == 20` and all other fields retain their defaults

### AC3: Float Settings Parse Correctly
- **Given** `CARER_KEYWORD_COVERAGE_THRESHOLD=0.80` is set
- **When** `Settings()` is instantiated
- **Then** `keyword_coverage_threshold == 0.80` and the value is of type `float`

### AC4: delivery_base_path_resolved Expands Tilde
- **Given** `delivery_base_path` is `~/Documents/JobApps` (the default)
- **When** `settings.delivery_base_path_resolved` is accessed
- **Then** it returns an absolute `Path` with `~` expanded to the user's home directory, and `is_absolute()` returns True

### AC5: template_dir_resolved Returns Absolute Path
- **Given** `template_dir` is `templates/` (the default, a relative path)
- **When** `settings.template_dir_resolved` is accessed
- **Then** it returns an absolute `Path` resolved relative to the current working directory

### AC6: Phase 1 Settings Unchanged
- **Given** no environment variables are set
- **When** `Settings()` is instantiated
- **Then** Phase 1 defaults are preserved: `db_path == "data/pipeline.db"`, `inbox_path == "user_docs/"`, `server_port == 8099`, `log_level == "INFO"`, `debug == False`

## Test Definition

### Unit Tests
- `test_phase2_defaults` -- Instantiate Settings with no CARER_* env vars; assert all 10 Phase 2 fields match their documented defaults.
- `test_resume_top_n_env_override` -- Set `CARER_RESUME_TOP_N=20`; assert `settings.resume_top_n == 20`.
- `test_cover_letter_top_n_env_override` -- Set `CARER_COVER_LETTER_TOP_N=8`; assert `settings.cover_letter_top_n == 8`.
- `test_diversity_penalty_factor_env_override` -- Set `CARER_DIVERSITY_PENALTY_FACTOR=0.90`; assert `settings.diversity_penalty_factor == 0.90`.
- `test_keyword_coverage_threshold_env_override` -- Set `CARER_KEYWORD_COVERAGE_THRESHOLD=0.80`; assert `settings.keyword_coverage_threshold == 0.80`.
- `test_quantification_rate_threshold_env_override` -- Set `CARER_QUANTIFICATION_RATE_THRESHOLD=0.60`; assert `settings.quantification_rate_threshold == 0.60`.
- `test_readability_max_grade_env_override` -- Set `CARER_READABILITY_MAX_GRADE=12.0`; assert `settings.readability_max_grade == 12.0`.
- `test_max_resume_pages_env_override` -- Set `CARER_MAX_RESUME_PAGES=3`; assert `settings.max_resume_pages == 3`.
- `test_max_cover_letter_pages_env_override` -- Set `CARER_MAX_COVER_LETTER_PAGES=2`; assert `settings.max_cover_letter_pages == 2`.
- `test_delivery_base_path_env_override` -- Set `CARER_DELIVERY_BASE_PATH=/tmp/jobs`; assert `settings.delivery_base_path == "/tmp/jobs"`.
- `test_template_dir_env_override` -- Set `CARER_TEMPLATE_DIR=/opt/templates`; assert `settings.template_dir == "/opt/templates"`.
- `test_delivery_base_path_resolved_expands_tilde` -- With default delivery_base_path, assert `delivery_base_path_resolved` is absolute and does not contain `~`.
- `test_template_dir_resolved_is_absolute` -- With default template_dir, assert `template_dir_resolved` is absolute.
- `test_float_env_parsing_returns_float` -- Set `CARER_DIVERSITY_PENALTY_FACTOR=0.75`; assert `isinstance(settings.diversity_penalty_factor, float)`.
- `test_float_env_empty_returns_default` -- Set `CARER_DIVERSITY_PENALTY_FACTOR=`; assert default 0.85 is returned.
- `test_phase1_defaults_preserved` -- With no env vars, assert Phase 1 fields (db_path, inbox_path, server_port, log_level, debug) retain their original defaults.
- `test_settings_still_frozen` -- Attempt to assign a new value to a Settings field; assert `FrozenInstanceError` is raised.

### Integration/E2E Tests (if applicable)
- None required. Configuration is purely a unit-level concern; downstream modules that consume these settings are tested in their own stories.

## Files to Create/Modify
- `pipeline/config.py` -- Add `_env_float` helper function; add 10 new Phase 2 fields to Settings dataclass; add `delivery_base_path_resolved` and `template_dir_resolved` properties (modify)
- `tests/unit/test_config.py` -- Add tests for all Phase 2 defaults, env overrides, float parsing, path resolution, and Phase 1 backward compatibility (modify)
