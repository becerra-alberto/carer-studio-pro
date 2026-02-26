---
id: "8.10"
epic: 8
title: "Strict Type Normalization"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["6.2", "8.1", "8.2", "8.3"]
---

# Story 8.10 — Strict Type Normalization

## User Story
As a GUI developer, I want all numeric score fields in API responses to be guaranteed floats (not strings, ints, or other types) so that the TypeScript frontend can rely on consistent JSON types without defensive parsing.

## Technical Context

Decision 3 mandates strict type stability: all API response fields must be explicitly normalized at the query layer before hitting Pydantic models. No reliance on Pydantic coercion for type correctness.

SQLite stores numbers as either INTEGER or REAL depending on how they were inserted. A score of `4.0` may be stored as INTEGER `4` and returned by `sqlite3` as Python `int(4)`. Pydantic would coerce `int(4)` to `float(4.0)` silently, but this creates a hidden dependency on Pydantic's coercion rules that could break if the model config changes or if the raw dict is used elsewhere.

The fix: every query function that reads score fields must apply explicit `float()` casts before returning the dict to the endpoint handler.

### Fields requiring float normalization

Across all endpoints (existing and new):

| Field | Endpoints |
|-------|-----------|
| `lint_score` | `GET /dashboard`, `GET /applications/search`, `GET /applications/{id}` (Story 8.1) |
| `overall_score` | `GET /atoms` (Story 8.2) |
| `overall` | `GET /atoms/{id}` scores (Story 8.3), `GET /atoms/{atom_id}/scores` |
| `technical_depth` | `GET /atoms/{id}` scores, `GET /atoms/{atom_id}/scores` |
| `commercial_relevance` | `GET /atoms/{id}` scores, `GET /atoms/{atom_id}/scores` |
| `seniority_signal` | `GET /atoms/{id}` scores, `GET /atoms/{atom_id}/scores` |
| `evidence_quality` | `GET /atoms/{id}` scores, `GET /atoms/{atom_id}/scores` |
| `clarity` | `GET /atoms/{id}` scores, `GET /atoms/{atom_id}/scores` |
| `quality_score` | `GET /atoms/{id}` enrichment (Story 8.3), `GET /atoms/{atom_id}/enrichment` |
| `rank_score` | `GET /runs/{run_id}` selection items |
| `avg_lint_score` | `GET /dashboard` |

### Implementation pattern

In every query function (in `pipeline/search.py`, `pipeline/dashboard.py`, `pipeline/atom_ops.py`, and inline queries in `server/main.py`):

```python
# Before returning the dict:
result["lint_score"] = float(row["lint_score"]) if row["lint_score"] is not None else None
```

This pattern is applied to every field listed above. The `None` check preserves nullability for atoms without scores.

### Contract test suite

Create a dedicated test file `tests/unit/test_type_normalization.py` that:
1. Inserts test data with INTEGER values for all score columns (e.g., `INSERT INTO atom_scores ... VALUES (... 4, 3, 4, 3, 4, 4 ...)`).
2. Calls each endpoint via the TestClient.
3. Asserts `isinstance(value, float)` for every score field in the response JSON.

This catches any regression where a new query path skips the float cast.

## Acceptance Criteria

### AC1: lint_score is float in dashboard
- **Given** a dashboard with an application that has `lint_score = 4` (stored as INTEGER in SQLite)
- **When** I call `GET /api/v1/dashboard`
- **Then** `avg_lint_score` in the response is `isinstance(float)`

### AC2: lint_score is float in search results
- **Given** an application with `lint_score = 82` (stored as INTEGER)
- **When** I call `GET /api/v1/applications/search`
- **Then** `results[0].lint_score` is `isinstance(float)`

### AC3: lint_score is float in application detail
- **Given** an application with a run where `lint_score = 82` (stored as INTEGER)
- **When** I call `GET /api/v1/applications/{id}`
- **Then** `runs[0].lint_score` is `isinstance(float)`

### AC4: overall_score is float in atom list
- **Given** an atom with `overall` score of `4` in `atom_scores` (stored as INTEGER)
- **When** I call `GET /api/v1/atoms`
- **Then** `results[0].overall_score` is `isinstance(float)`

### AC5: All 5 dimensions + overall are float in atom detail
- **Given** an atom with all score dimensions stored as INTEGER in `atom_scores`
- **When** I call `GET /api/v1/atoms/{id}`
- **Then** each of `technical_depth`, `commercial_relevance`, `seniority_signal`, `evidence_quality`, `clarity`, and `overall` is `isinstance(float)`

### AC6: quality_score is float in atom detail enrichment
- **Given** an atom with `quality_score = 4` in `enriched_atoms` (stored as INTEGER)
- **When** I call `GET /api/v1/atoms/{id}`
- **Then** `enrichment.quality_score` is `isinstance(float)`

### AC7: rank_score is float in run detail
- **Given** a run with a selection item where `rank_score = 95` (stored as INTEGER)
- **When** I call `GET /api/v1/runs/{run_id}`
- **Then** `selection[0].rank_score` is `isinstance(float)`

### AC8: Null scores preserved
- **Given** an application with no `lint_score` (NULL in SQLite)
- **When** I call `GET /api/v1/applications/search`
- **Then** `results[0].lint_score` is `None` (not 0.0)

### AC9: No Pydantic coercion dependency
- **Given** all score fields are cast at the query layer
- **When** examining the code
- **Then** no endpoint relies on Pydantic `int -> float` coercion for score fields; the float() cast happens before the Pydantic model is constructed

## Test Definition

### Unit Tests (in `tests/unit/test_type_normalization.py`)
- `test_dashboard_avg_lint_score_is_float` — Insert INTEGER lint_score; call dashboard; assert isinstance(float)
- `test_search_lint_score_is_float` — Insert INTEGER lint_score; call search; assert isinstance(float)
- `test_application_detail_lint_score_is_float` — Insert INTEGER lint_score on run; call app detail; assert isinstance(float)
- `test_atom_list_overall_score_is_float` — Insert INTEGER overall; call atom list; assert isinstance(float)
- `test_atom_detail_five_dimensions_are_float` — Insert INTEGER score dimensions; call atom detail; assert all 5 + overall are isinstance(float)
- `test_atom_detail_quality_score_is_float` — Insert INTEGER quality_score; call atom detail enrichment; assert isinstance(float)
- `test_run_detail_rank_score_is_float` — Insert INTEGER rank_score; call run detail; assert isinstance(float)
- `test_null_scores_preserved` — Insert NULL lint_score; call search; assert value is None
- `test_atom_scores_endpoint_dimensions_are_float` — Call `GET /atoms/{id}/scores`; assert all dimensions isinstance(float)
- `test_enrichment_endpoint_quality_score_is_float` — Call `GET /atoms/{id}/enrichment`; assert quality_score isinstance(float)

### Integration/E2E Tests
- Contract tests in `test_type_normalization.py` cover all endpoints via TestClient. No separate Playwright test needed — the unit-level contract tests are the primary verification mechanism.

## Files to Create/Modify
- `pipeline/search.py` — Add explicit `float()` casts to `lint_score` in search results (modify)
- `pipeline/dashboard.py` — Add explicit `float()` cast to `avg_lint_score` (modify)
- `server/main.py` — Add explicit `float()` casts to all score fields in query results across all endpoint handlers (modify)
- `tests/unit/test_type_normalization.py` — Contract test suite asserting `isinstance(float)` for all score fields across all endpoints (create)
