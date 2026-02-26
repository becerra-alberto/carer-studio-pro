---
id: "7.3"
epic: 7
title: "Lint Metric Labels"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: medium
estimation: small
depends_on: ["6.2"]
---

# Story 7.3 — Lint Metric Labels

## User Story
As a GUI developer, I want a server-provided mapping from machine-readable lint metric keys to human-readable labels so that the lint dashboard renders user-friendly column headers without hardcoding label strings in TypeScript.

## Technical Context

The linter (`pipeline/linter.py`) produces a `LintScores` model with field names like `keyword_coverage`, `quantification_rate`, `repetition_count`, `estimated_resume_pages`, `estimated_cover_letter_pages`, and `readability_grade`. Additionally, the quality gate produces `overall_quality_score`, and the linter computes composite lint scores that the dashboard presents.

These machine-readable keys are meaningful to developers but not to users. The GUI needs human-readable labels for column headers, tooltips, and score breakdowns. Rather than hardcoding these strings in the React SPA (which would require a TypeScript rebuild for every label change), this story creates a single-source-of-truth label mapping on the backend.

**Label mapping:**

```python
LINT_METRIC_LABELS = {
    "keyword_coverage": "Keyword Coverage",
    "quantification_rate": "Quantification Rate",
    "repetition_score": "Repetition Score",
    "bullet_length_score": "Bullet Length",
    "section_completeness": "Section Completeness",
    "readability_grade": "Readability Grade",
    "page_count_score": "Page Count",
    "overall": "Overall Score",
}
```

**Key design decisions:**
- The mapping lives in `pipeline/lint_labels.py` as a module-level constant dict. It is importable by both the server endpoint and by tests that verify completeness against linter output keys.
- Decision 3 (strict type stability) applies: the endpoint returns `dict[str, str]` — all values are strings, no `None`, no nested objects.
- The endpoint is `GET /api/v1/lint/labels` (under the `/api/v1` prefix established by Story 6.2). It returns the mapping directly as the response body with a 200 status.
- The mapping is intentionally a superset: it includes composite score keys (`repetition_score`, `bullet_length_score`, `section_completeness`, `page_count_score`, `overall`) that the dashboard computes from raw `LintScores` fields. This allows the GUI to look up labels for both raw and derived metrics.
- Future label additions require only a Python dict update and server restart — no frontend rebuild.

**Relationship to LintScores fields:**

| LINT_METRIC_LABELS key | LintScores field | Notes |
|------------------------|------------------|-------|
| `keyword_coverage` | `keyword_coverage` | Direct 1:1 |
| `quantification_rate` | `quantification_rate` | Direct 1:1 |
| `repetition_score` | `repetition_count` | Dashboard normalizes count to 0-1 score |
| `bullet_length_score` | (computed) | Derived from bullet length check |
| `section_completeness` | (computed) | Derived from section completeness check |
| `readability_grade` | `readability_grade` | Direct 1:1 |
| `page_count_score` | `estimated_resume_pages` | Dashboard normalizes to 0-1 score |
| `overall` | (computed) | Weighted composite of all metrics |

## Acceptance Criteria

### AC1: Label mapping module exists
- **Given** the `pipeline/lint_labels.py` module exists
- **When** a developer imports `LINT_METRIC_LABELS`
- **Then** it is a `dict[str, str]` with 8 entries covering all dashboard-visible lint metrics

### AC2: All expected keys present
- **Given** the `LINT_METRIC_LABELS` dict
- **When** checked against the expected key set
- **Then** it contains exactly: `keyword_coverage`, `quantification_rate`, `repetition_score`, `bullet_length_score`, `section_completeness`, `readability_grade`, `page_count_score`, `overall`

### AC3: All values are non-empty strings
- **Given** the `LINT_METRIC_LABELS` dict
- **When** iterating over all values
- **Then** every value is a `str` with `len(v.strip()) > 0` (Decision 3: strict type stability, no None values)

### AC4: Endpoint returns 200 with mapping
- **Given** the server is running with the `/api/v1` prefix
- **When** `GET /api/v1/lint/labels` is called
- **Then** the response is 200 with `Content-Type: application/json` and the body is the `LINT_METRIC_LABELS` dict

### AC5: Endpoint response matches module constant
- **Given** the `LINT_METRIC_LABELS` dict in `pipeline/lint_labels.py`
- **When** `GET /api/v1/lint/labels` returns its response
- **Then** the JSON response body is byte-for-byte equivalent to `json.dumps(LINT_METRIC_LABELS)` (single source of truth, no drift)

### AC6: No labels hardcoded in GUI
- **Given** the GUI TypeScript source (future stories)
- **When** rendering lint metric column headers
- **Then** the labels are fetched from `GET /api/v1/lint/labels` and not hardcoded in `.ts`/`.tsx` files (verified by code review, not automated test)

## Test Definition

### Unit Tests
- `test_labels_dict_has_all_keys` — Verify `LINT_METRIC_LABELS` contains all 8 expected keys: `keyword_coverage`, `quantification_rate`, `repetition_score`, `bullet_length_score`, `section_completeness`, `readability_grade`, `page_count_score`, `overall`.
- `test_labels_values_are_nonempty_strings` — Iterate over `LINT_METRIC_LABELS.values()` and assert each is a `str` with `len(v.strip()) > 0`.
- `test_labels_no_unexpected_keys` — Verify `LINT_METRIC_LABELS` has exactly 8 entries (no extra keys that the GUI wouldn't know about).
- `test_endpoint_returns_200` — Call `GET /api/v1/lint/labels` via TestClient. Verify status 200 and response is valid JSON.
- `test_endpoint_response_matches_constant` — Call `GET /api/v1/lint/labels` via TestClient. Parse response JSON. Assert it equals `LINT_METRIC_LABELS` from the module import.

### Integration/E2E Tests
- `test_lint_labels_endpoint_live` — Start the server, hit `GET /api/v1/lint/labels`, verify 200 response with 8 key-value pairs. Can be folded into the API prefix e2e tests from Story 6.2.

## Files to Create/Modify
- `pipeline/lint_labels.py` — `LINT_METRIC_LABELS` dict mapping machine-readable keys to human-readable labels (create)
- `server/main.py` — Add `GET /api/v1/lint/labels` endpoint returning the label mapping (modify)
- `tests/unit/test_lint_labels.py` — Unit tests for label dict completeness and endpoint response (create)
