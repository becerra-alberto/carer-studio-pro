---
id: "10.1"
epic: 10
title: "Restructure golden fixtures into per-fixture subdirectories"
status: pending
source_prd: "tasks/prd-phase3-retrieval-regression.md"
priority: critical
estimation: medium
depends_on: []
---

# Story 10.1 — Restructure golden fixtures into per-fixture subdirectories

## User Story
As a developer building the regression harness, I want golden test fixtures organized into per-fixture subdirectories so that the regression runner can iterate over multiple distinct role archetypes, each with its own JD, atoms, expected outputs, and thresholds.

## Technical Context

The current `tests/golden/` directory is flat and contains files for a single "Senior Data Engineer" fixture:

```
tests/golden/
  atoms.json                     # 14 atoms (golden-001 through golden-014)
  jd_text.txt                    # Senior Data Engineer JD at Acme Analytics Corp
  expected_analysis.json         # role_archetype=data, seniority=senior, 9 keywords, 6 must-haves
  expected_ranking.json          # 14 atoms ranked by retriever formula
  expected_lint_scores.json      # pass=true, keyword_coverage=1.0, quantification_rate=0.6667
  mock_jd_analysis_response.json # LLM mock matching expected_analysis.json
  mock_resume_response.json      # LLM mock: 3 experiences, skills, education
  mock_cover_letter_response.json # LLM mock: opening + 2 body paragraphs + closing
  golden_shim.py                 # Detects prompt type, returns matching mock_*_response.json
```

The existing `tests/integration/test_golden_run.py` references these flat paths via `GOLDEN_DIR = Path(__file__).resolve().parent.parent / "golden"`. It loads `atoms.json`, `jd_text.txt`, `expected_analysis.json`, `expected_ranking.json`, `expected_lint_scores.json`, and the three mock response files directly from `GOLDEN_DIR`.

This story migrates the flat files into `tests/golden/senior_data_engineer/` and creates two additional fixtures (`engineering_manager/` and `staff_consultant/`), each with a consistent file structure matching FR-11 in the PRD. The shared `golden_shim.py` stays at `tests/golden/golden_shim.py` but is updated to resolve fixture-specific mock files by accepting a fixture directory parameter.

### Target structure
```
tests/golden/
  golden_shim.py                          # Shared shim, updated to accept fixture dir
  conftest.py                             # Shared pytest fixtures for loading golden data (optional)
  senior_data_engineer/
    jd.txt                                # Renamed from jd_text.txt
    atoms.json                            # Existing 14 atoms (unchanged content)
    expected_analysis.json                # Existing (unchanged content)
    expected_selection.json               # Renamed from expected_ranking.json
    thresholds.json                       # New: minimum acceptable lint scores
    metadata.json                         # New: fixture name, role, company, notes
    mock_jd_analysis_response.json        # Existing mock (unchanged)
    mock_resume_response.json             # Existing mock (unchanged)
    mock_cover_letter_response.json       # Existing mock (unchanged)
  engineering_manager/
    jd.txt                                # Engineering Manager JD (new, realistic)
    atoms.json                            # >= 15 atoms covering management + technical
    expected_analysis.json                # role_archetype=leadership, seniority=manager
    expected_selection.json               # Expected atom ranking
    thresholds.json                       # Threshold values
    metadata.json                         # Fixture metadata
    mock_jd_analysis_response.json        # LLM mock for JD analysis
    mock_resume_response.json             # LLM mock for resume composition
    mock_cover_letter_response.json       # LLM mock for cover letter composition
  staff_consultant/
    jd.txt                                # Staff Consultant JD (new, realistic)
    atoms.json                            # >= 15 atoms covering consulting + strategy
    expected_analysis.json                # role_archetype=other or operations, seniority=staff
    expected_selection.json               # Expected atom ranking
    thresholds.json                       # Threshold values
    metadata.json                         # Fixture metadata
    mock_jd_analysis_response.json        # LLM mock for JD analysis
    mock_resume_response.json             # LLM mock for resume composition
    mock_cover_letter_response.json       # LLM mock for cover letter composition
```

### File naming changes
- `jd_text.txt` -> `jd.txt` (PRD-specified name)
- `expected_ranking.json` -> `expected_selection.json` (PRD-specified name)
- `expected_lint_scores.json` content absorbed into `thresholds.json` (threshold minimums) and lint expectations kept in mock response validation

### New file schemas

**`metadata.json`:**
```json
{
  "fixture_name": "senior_data_engineer",
  "role_title": "Senior Data Engineer",
  "company": "Acme Analytics Corp",
  "role_archetype": "data",
  "seniority_level": "senior",
  "date_created": "2026-02-22",
  "notes": "Migrated from Phase 2 flat golden files."
}
```

**`thresholds.json`:**
```json
{
  "min_keyword_coverage": 0.70,
  "min_quantification_rate": 0.50,
  "max_estimated_pages_resume": 2.0,
  "required_must_haves_covered": 4,
  "required_atom_types_present": ["achievement", "project"]
}
```

### Atom fixture design for new fixtures
- `engineering_manager/atoms.json`: 16+ atoms spanning leadership, project, achievement, responsibility, process_system_design types. Domain tags: engineering management, team building, technical strategy, agile, cross-functional. Tool tags: jira, confluence, github, python.
- `staff_consultant/atoms.json`: 15+ atoms spanning achievement, project, skill_evidence, process_system_design, leadership types. Domain tags: strategy, consulting, stakeholder management, data analysis, transformation. Tool tags: powerpoint, excel, sql, tableau, python.

All atom_ids in new fixtures use the `em-NNN` prefix for engineering_manager and `sc-NNN` prefix for staff_consultant to avoid collision with existing `golden-NNN` IDs.

### Mock composition response validation (CRITICAL)

All `mock_resume_response.json` and `mock_cover_letter_response.json` files MUST produce valid output when validated against the Pydantic models `pipeline.models.composition.ResumeJSON` and `pipeline.models.composition.CoverLetterJSON` respectively. The regression runner (Story 11.1) feeds these mock responses into `lint_outputs()`, which operates on the raw dict structure. If the mock responses don't conform to the expected schema, the regression runner will fail.

Required structure for `mock_resume_response.json`:
- `header` with `name`, `email`, `phone`, `location`, `linkedin_url`
- `summary` with `text` and `atom_ids` (list of atom_ids from the fixture's atoms.json top-12)
- `experiences` with `company`, `title`, `start_date`, `end_date`, `location`, `bullets` (each with `text`, `atom_ids`, `keywords_covered`)
- `skills` with `categories` (each with `category`, `skills` list) and `atom_ids`
- `education` list

Required structure for `mock_cover_letter_response.json`:
- `recipient` with `company`, `name`, `title`
- `opening` with `text` and `atom_ids`
- `body_paragraphs` (>= 2) each with `text`, `must_haves_addressed`, `atom_ids`
- `closing` with `text` and `atom_ids`

Every `atom_ids` field must reference atom_ids that exist in the fixture's `expected_selection.json` top-N.

## Acceptance Criteria

### AC1: Pre-flight check
- **Given** the current codebase on the feature branch
- **When** I inspect `tests/golden/` directory
- **Then** the flat files (`atoms.json`, `jd_text.txt`, `expected_analysis.json`, `expected_ranking.json`, `expected_lint_scores.json`, `mock_*.json`) exist at the top level, confirming this is the correct starting state for migration

### AC2: Senior Data Engineer fixture migrated correctly
- **Given** the existing flat golden files
- **When** the restructure is complete
- **Then** all existing file content is preserved in `tests/golden/senior_data_engineer/` with renamed filenames (`jd.txt`, `expected_selection.json`), the old flat files are removed from the top level, and `metadata.json` and `thresholds.json` are added with valid schemas

### AC3: Two new fixtures created with realistic content
- **Given** the fixture structure defined in the PRD (FR-11)
- **When** `tests/golden/engineering_manager/` and `tests/golden/staff_consultant/` are created
- **Then** each fixture contains all required files (`jd.txt`, `atoms.json`, `expected_analysis.json`, `expected_selection.json`, `thresholds.json`, `metadata.json`, `mock_jd_analysis_response.json`, `mock_resume_response.json`, `mock_cover_letter_response.json`), each `atoms.json` has >= 15 atoms, each atom has all required fields (`atom_id`, `atom_type`, `text_canonical`, `review_status`, `role_id`, `domain_tags`, `tool_tags`), and `atom_type` values are valid per the taxonomy in `pipeline/models/atom_type.py`

### AC4: golden_shim.py updated for per-fixture resolution
- **Given** the shim at `tests/golden/golden_shim.py`
- **When** the shim receives a fixture directory path (via environment variable `GOLDEN_FIXTURE_DIR` or command-line argument)
- **Then** it loads mock response files from that specific fixture subdirectory instead of from its own parent directory, and it falls back to the current behavior (loading from `GOLDEN_DIR`) if no fixture directory is specified

### AC5: Existing integration test passes with new paths
- **Given** the updated `tests/integration/test_golden_run.py`
- **When** `pytest tests/integration/test_golden_run.py` is run
- **Then** all existing golden run tests (AC1-AC9 in the test file) pass using the `tests/golden/senior_data_engineer/` subdirectory path, with `GOLDEN_DIR` updated to point at the fixture subdirectory

### AC6: Cross-fixture atom_id consistency validated
- **Given** each fixture's `atoms.json`, `expected_selection.json`, and `mock_*_response.json`
- **When** atom_ids are cross-referenced within each fixture
- **Then** all atom_ids referenced in `expected_selection.json` exist in `atoms.json`, all atom_ids in mock composition responses exist in `expected_selection.json` top-N, and no atom_id collisions exist across fixtures

## Test Definition

### Unit Tests
- **test_fixture_structure_validation**: For each fixture subdirectory, assert all 9 required files exist, `atoms.json` parses as valid JSON with >= 15 atoms per fixture (14 for legacy `senior_data_engineer`), `metadata.json` has required keys (`fixture_name`, `role_title`, `company`, `role_archetype`, `seniority_level`, `date_created`, `notes`), `thresholds.json` has required keys (`min_keyword_coverage`, `min_quantification_rate`, `max_estimated_pages_resume`, `required_must_haves_covered`, `required_atom_types_present`)
- **test_atom_type_taxonomy**: For each fixture, all `atom_type` values in `atoms.json` are valid members of the atom type taxonomy (`achievement`, `project`, `responsibility`, `leadership`, `skill_evidence`, `process_system_design`)
- **test_cross_fixture_atom_id_uniqueness**: Collect all atom_ids across all 3 fixtures and assert zero collisions
- **test_intra_fixture_atom_id_consistency**: For each fixture, atom_ids in `expected_selection.json` are a subset of atom_ids in `atoms.json`; atom_ids in mock resume and cover letter responses are subsets of the top-N from `expected_selection.json`
- **test_golden_shim_fixture_dir_resolution**: Set `GOLDEN_FIXTURE_DIR` env var to a specific fixture directory, invoke the shim with a resume prompt, and assert it loads from that directory

## Files to Create/Modify
- `tests/golden/senior_data_engineer/jd.txt` -- renamed content from `tests/golden/jd_text.txt` (create)
- `tests/golden/senior_data_engineer/atoms.json` -- moved from `tests/golden/atoms.json` (create)
- `tests/golden/senior_data_engineer/expected_analysis.json` -- moved from `tests/golden/expected_analysis.json` (create)
- `tests/golden/senior_data_engineer/expected_selection.json` -- renamed from `tests/golden/expected_ranking.json` (create)
- `tests/golden/senior_data_engineer/thresholds.json` -- new threshold file (create)
- `tests/golden/senior_data_engineer/metadata.json` -- new metadata file (create)
- `tests/golden/senior_data_engineer/mock_jd_analysis_response.json` -- moved from flat (create)
- `tests/golden/senior_data_engineer/mock_resume_response.json` -- moved from flat (create)
- `tests/golden/senior_data_engineer/mock_cover_letter_response.json` -- moved from flat (create)
- `tests/golden/engineering_manager/` -- all 9 files (create)
- `tests/golden/staff_consultant/` -- all 9 files (create)
- `tests/golden/golden_shim.py` -- updated to accept fixture directory (modify)
- `tests/golden/expected_lint_scores.json` -- removed after migration (delete)
- `tests/golden/jd_text.txt` -- removed after migration (delete)
- `tests/golden/atoms.json` -- removed after migration (delete)
- `tests/golden/expected_analysis.json` -- removed after migration (delete)
- `tests/golden/expected_ranking.json` -- removed after migration (delete)
- `tests/golden/mock_jd_analysis_response.json` -- removed after migration (delete)
- `tests/golden/mock_resume_response.json` -- removed after migration (delete)
- `tests/golden/mock_cover_letter_response.json` -- removed after migration (delete)
- `tests/integration/test_golden_run.py` -- updated `GOLDEN_DIR` path and any file name references (modify)
