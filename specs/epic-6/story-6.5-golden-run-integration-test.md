---
id: "6.5"
epic: 6
title: "Golden Run Integration Test"
status: pending
source_prd: "phase2_prd_prompt.md"
priority: critical
estimation: large
depends_on: ["6.1", "6.2"]
batch: 8
---

# Story 6.5 --- Golden Run Integration Test

## User Story
As a developer, I want a golden fixture set and a deterministic integration test that exercises the full generation pipeline end-to-end so that Phase 2 has a single, definitive test validating that every module works together correctly with known inputs and expected outputs.

## Technical Context

### Golden Fixture Set

Create a comprehensive set of golden fixtures in `tests/golden/` that represent a complete, realistic pipeline execution. These fixtures serve as the single source of truth for integration testing. All data is fictional (per OSS-safe coding defaults).

#### `tests/golden/jd_text.txt`

A realistic job description for a "Senior Data Engineer" position at "Acme Analytics Corp". The JD should contain:
- 5-6 must-have requirements (Python, SQL, data pipeline design, cloud experience, etc.)
- 3-4 nice-to-haves (specific frameworks, certifications)
- 4-5 responsibilities
- Clear seniority signals (senior-level)
- Keywords that map to atom tags in the fixture atom set
- At least one dealbreaker (e.g., "must be authorized to work in the US")

Length: 300-500 words, realistic enough to produce meaningful analysis.

#### `tests/golden/atoms.json`

An array of 12+ atom records with the following characteristics:
- All atoms have `review_status = 'accepted'` and `confidentiality != 'private'` (eligible for retrieval).
- Mix of atom types: at least 2 achievements, 2 projects, 2 skill_evidence, 1 leadership, 1 responsibility, 1 process_system_design.
- Each atom has `text_canonical`, `domain_tags`, `tool_tags`, `strength_score` (0.0-1.0), `recency_score` (0.0-1.0), `metrics` (where applicable), and `role_id`.
- At least 3 distinct `role_id` values to test the diversity penalty.
- Tags overlap with the JD keywords to ensure meaningful retrieval scores.
- At least 2 atoms that do NOT match any JD keywords (to verify they rank low or are excluded).
- Fictional data: company names like "Acme Corp", "Globex Inc", "Initech"; person name "Jane Doe".

#### `tests/golden/expected_analysis.json`

The expected output of the JD analyzer for the golden JD text:
- `must_haves`: 5-6 items matching the JD.
- `nice_to_haves`: 3-4 items.
- `responsibilities`: 4-5 items.
- `keywords`: 10-15 extracted terms.
- `role_archetype`: `"data"` or `"engineering"`.
- `seniority_level`: `"senior"`.
- `rubric`: Weights summing to 1.0 (e.g., `keyword_coverage: 0.35, domain_fit: 0.30, impact: 0.25, leadership: 0.10`).
- `dealbreakers`: At least 1 item.

This fixture is used to pre-seed the `application_analysis` table with `status = 'confirmed'`, bypassing the LLM-driven analysis step (since the golden test validates the pipeline, not the LLM output quality).

#### `tests/golden/expected_ranking.json`

The expected ranked order of atoms given the golden analysis and golden atom set:
- Array of objects: `[{"atom_id": "...", "rank_position": 1, "rank_score": 0.94, "keywords_covered": [...]}]`.
- Covers the top 12 atoms (resume selection size).
- Scores are computed by applying the retriever's deterministic scoring formula to the fixture data. The test author must manually compute these scores to ensure the retriever implementation matches.
- Also includes the coverage checklist: which `must_haves` are covered and by which atoms.

#### `tests/golden/expected_lint_scores.json`

Expected lint report for the golden composition outputs:
- `pass`: true (the golden composition is designed to pass lint).
- `keyword_coverage`: A specific percentage (e.g., 0.82).
- `quantification_rate`: A specific percentage (e.g., 0.60).
- `repetition_count`: 0.
- `estimated_resume_pages`: A value (e.g., 1.5).
- `estimated_cover_letter_pages`: A value (e.g., 0.8).
- `readability_grade`: A value below 14 (e.g., 11.2).

#### `tests/golden/mock_jd_analysis_response.json`

Pre-computed LLM response for the JD analysis prompt. This is the raw JSON that `claude -p` would return. Must match `expected_analysis.json` after Pydantic validation. Used by the LLM shim when the analysis prompt is detected.

#### `tests/golden/mock_resume_response.json`

Pre-computed LLM response for the resume composition prompt:
- Valid `resume.json` schema with header, summary, experience (3+ entries), skills, education.
- Every bullet and section cites `atom_id`s from the golden atom set.
- No bullet exceeds 25 words, summary under 60 words.
- Keywords from the analysis appear in bullets.
- All `atom_id` references are in the top-12 selection.

#### `tests/golden/mock_cover_letter_response.json`

Pre-computed LLM response for the cover letter composition prompt:
- Valid `cover_letter.json` schema with recipient, opening, body (2+ paragraphs), closing.
- Every section cites `atom_id`s from the top-5 selection.
- At least one body paragraph addresses a `must_have`.
- No paragraph exceeds its word limit.

### Test Implementation: `tests/integration/test_golden_run.py`

The golden run test:

1. **Setup**: Create a temporary directory and SQLite database. Apply all migrations. Seed the database with:
   - A fixture application record (company: "Acme Analytics Corp", role: "Senior Data Engineer", JD from `jd_text.txt`).
   - The golden atoms from `atoms.json` (inserted into `atoms` table with `review_status = 'accepted'`).
   - Roles referenced by the atoms (inserted into `roles` table).
   - The golden analysis from `expected_analysis.json` (inserted into `application_analysis` with `status = 'confirmed'`).

2. **Configure LLM shim**: Set `CLAUDE_CLI_PATH` to a shim script that returns the appropriate golden mock response based on the prompt content (detects whether it is a resume composition, cover letter composition, or repair prompt). The shim reads from `tests/golden/mock_*.json`.

3. **Execute pipeline**: Call `run_generation_pipeline(conn, application_id, skip_hitl=True, claude_cli=shim_path)` or invoke via the CLI: `generate-assets --application_id <uuid> --skip-hitl --db <temp_db>`.

4. **Assert outputs**:
   - Run status is `success`.
   - `run_selection` contains the expected atoms in the expected rank order (matching `expected_ranking.json`).
   - All `atom_id`s in the composition outputs are present in `run_selection`.
   - Lint report scores match `expected_lint_scores.json` within tolerance.
   - Delivery directory exists and contains 6 files: resume.pdf, cover_letter.pdf, resume.json, cover_letter.json, lint_report.json, run_summary.md.
   - `run_summary.md` contains: run_id, all atom IDs used, keyword coverage percentage, must-haves coverage, lint scores, prompt versions, delivery path.
   - resume.json and cover_letter.json in the delivery directory match the mock responses.
   - PDFs are valid (non-zero size, start with `%PDF` magic bytes).

5. **Teardown**: Remove the temporary directory and database.

### LLM Shim Script

Create or extend the existing test shim at `tests/fixtures/claude_shim.sh` (or `tests/golden/golden_shim.sh`) to:
- Read the prompt from stdin or the `-p` argument.
- Detect the prompt type by checking for keywords (e.g., "resume" in the prompt selects `mock_resume_response.json`, "cover letter" selects `mock_cover_letter_response.json`).
- Output the corresponding golden mock JSON to stdout.
- Exit 0.

This shim must handle the `--json-schema` flag (accept and ignore it, since the mock response is already schema-conformant).

## Acceptance Criteria

### AC1: Golden Fixture Set is Complete and Consistent
- **Given** all golden fixture files exist in `tests/golden/`
- **When** the atom_ids referenced in `expected_ranking.json`, `mock_resume_response.json`, and `mock_cover_letter_response.json` are checked
- **Then** every referenced atom_id exists in `atoms.json`, and the ranking scores in `expected_ranking.json` can be independently verified by applying the retriever scoring formula to the atoms and analysis

### AC2: Golden Run Produces Successful Status
- **Given** the golden fixtures are seeded in a temp database and the LLM shim is configured
- **When** `run_generation_pipeline()` is called with `skip_hitl=True`
- **Then** the run status is `success` and `ended_at` is set

### AC3: Ranking Matches Expected Order
- **Given** the golden atoms and analysis are seeded
- **When** the retriever produces a ranked list
- **Then** the top-12 atom IDs and their rank positions match `expected_ranking.json`

### AC4: All Atom IDs in Outputs from Selection
- **Given** the pipeline has completed successfully
- **When** all `atom_id` references in `resume.json` and `cover_letter.json` are collected
- **Then** every referenced `atom_id` exists in the `run_selection` table for this run

### AC5: Lint Scores Match Expected Values
- **Given** the golden composition outputs are linted
- **When** the lint report is compared to `expected_lint_scores.json`
- **Then** all numeric scores match within a tolerance of 0.05

### AC6: Delivery Directory Contains All 6 Files
- **Given** the pipeline has completed successfully
- **When** the delivery directory is listed
- **Then** it contains exactly: resume.pdf, cover_letter.pdf, resume.json, cover_letter.json, lint_report.json, run_summary.md

### AC7: PDFs are Valid
- **Given** resume.pdf and cover_letter.pdf exist in the delivery directory
- **When** the first 4 bytes of each file are read
- **Then** they start with `%PDF` (PDF magic bytes) and file size is greater than 0

### AC8: run_summary.md Contains All Required Fields
- **Given** the pipeline has completed successfully
- **When** `run_summary.md` is read
- **Then** it contains: run_id, application_id, company name, role title, date, list of atom IDs with types, keyword coverage percentage, must-haves coverage (covered/total), lint pass/fail with scores, prompt version hashes, model identifiers, delivery path

### AC9: Deterministic Across Repeated Runs
- **Given** the golden test is run twice with identical fixtures
- **When** the ranking, lint scores, and delivery structure are compared
- **Then** they are identical (the pipeline is deterministic for the same inputs)

## Test Definition

### Integration Tests
- `test_golden_run_success`: Full pipeline execution with golden fixtures. Assert run status=success, all 6 output files exist, ranking matches expected, lint scores match, atom IDs in outputs are all from selection.
- `test_golden_run_ranking_order`: Extract run_selection rows. Assert atom IDs and rank_positions match `expected_ranking.json`.
- `test_golden_run_citation_integrity`: Parse resume.json and cover_letter.json from delivery dir. Collect all atom_ids. Assert every atom_id is in run_selection.
- `test_golden_run_lint_scores`: Parse lint_report.json from delivery dir. Compare scores to `expected_lint_scores.json` within tolerance.
- `test_golden_run_delivery_structure`: Assert delivery directory path follows `~/Documents/JobApps/acme_analytics_corp/senior_data_engineer/YYYY-MM-DD/` pattern. Assert 6 files present.
- `test_golden_run_pdfs_valid`: Read first 4 bytes of each PDF. Assert `%PDF` header. Assert file size > 1000 bytes (non-trivial content).
- `test_golden_run_summary_fields`: Read run_summary.md. Assert presence of: run_id, atom IDs, keyword coverage, must-haves coverage, lint scores, prompt versions, delivery path.
- `test_golden_run_deterministic`: Run the pipeline twice with fresh temp DBs but identical fixtures. Assert run_selection rankings are identical.
- `test_golden_fixture_consistency`: Load atoms.json and expected_ranking.json. Verify every atom_id in ranking exists in atoms. Verify atom_ids in mock_resume_response.json are all in ranking top-12.

## Files to Create/Modify
- `tests/golden/jd_text.txt` --- Realistic fixture JD for Senior Data Engineer at Acme Analytics Corp (create)
- `tests/golden/atoms.json` --- 12+ fixture atoms with diverse types, tags, scores, and role associations (create)
- `tests/golden/expected_analysis.json` --- Expected JD analysis output matching the golden JD (create)
- `tests/golden/expected_ranking.json` --- Expected ranked atom order with scores and coverage checklist (create)
- `tests/golden/expected_lint_scores.json` --- Expected lint report scores for the golden composition (create)
- `tests/golden/mock_resume_response.json` --- Pre-computed valid resume composition LLM response (create)
- `tests/golden/mock_cover_letter_response.json` --- Pre-computed valid cover letter composition LLM response (create)
- `tests/golden/mock_jd_analysis_response.json` --- Pre-computed valid JD analysis LLM response (create)
- `tests/integration/test_golden_run.py` --- Integration test executing full --skip-hitl pipeline against golden fixtures (create)
