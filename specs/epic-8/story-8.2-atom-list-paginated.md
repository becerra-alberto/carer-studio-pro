---
id: "8.2"
epic: 8
title: "Atom List (Paginated + Filtered)"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: high
estimation: medium
depends_on: ["6.2"]
---

# Story 8.2 — Atom List (Paginated + Filtered)

## User Story
As a GUI developer, I want a paginated, filterable endpoint for listing atoms so that the Atoms view can display large atom collections with server-side filtering without loading the entire dataset into the browser.

## Technical Context

New endpoint: `GET /api/v1/atoms`

This is the primary data source for the GUI's Atoms view. It supports a rich set of query parameters for server-side filtering and standard offset/limit pagination.

Query parameters:
- `type` (str, optional) — Filter by `atom_type` enum value (e.g., `achievement`, `project`)
- `review_status` (str, optional) — Filter by `review_status` (e.g., `pending`, `accepted`, `rejected`, `confidential`)
- `role_id` (str, optional) — Filter by role association via `atom_roles` join table
- `q` (str, optional) — Full-text search on `text_canonical` using SQLite `LIKE` with `COLLATE NOCASE`
- `has_scores` (bool, optional) — Filter to atoms with (`true`) or without (`false`) a row in `atom_scores`
- `has_enrichment` (bool, optional) — Filter to atoms with (`true`) or without (`false`) a row in `enriched_atoms`
- `min_score` (float, optional) — Filter to atoms with `overall` score >= value (requires join to `atom_scores`)
- `limit` (int, optional) — Results per page, range 1-200, default 50
- `offset` (int, optional) — Number of results to skip, default 0

Implementation details:
- Build the SQL query dynamically based on which filters are present, using parameterized queries to prevent injection.
- Use LEFT JOINs to `atom_scores` and `enriched_atoms` so that atoms without scores/enrichments are still returned when `has_scores`/`has_enrichment` is not set to `true`.
- The `selection_count` field counts the number of rows in `run_selections` for that atom.
- `overall_score` must be explicitly cast to `float` before Pydantic serialization (Decision 3).
- `enrichment_verdict` comes from the latest `enriched_atoms` row's `review_verdict`.
- Run a `COUNT(*)` query (without LIMIT/OFFSET) to get the total for pagination metadata.
- All database access uses `_get_db_connection()` with try/finally cleanup.

Response shape:
```json
{
  "results": [
    {
      "atom_id": "uuid",
      "text_canonical": "...",
      "atom_type": "achievement",
      "review_status": "accepted",
      "created_at": "...",
      "overall_score": 4.2,
      "has_enrichment": true,
      "enrichment_verdict": "passed",
      "selection_count": 3
    }
  ],
  "total": 147,
  "limit": 50,
  "offset": 0
}
```

## Acceptance Criteria

### AC1: Pagination with defaults
- **Given** a database with 60 atoms
- **When** I call `GET /api/v1/atoms` with no parameters
- **Then** the response is 200 with `limit: 50`, `offset: 0`, `total: 60`, and `results` containing 50 items

### AC2: Pagination with explicit offset and limit
- **Given** a database with 60 atoms
- **When** I call `GET /api/v1/atoms?limit=20&offset=20`
- **Then** the response contains 20 results starting from the 21st atom, `total: 60`, `offset: 20`

### AC3: Filter by atom type
- **Given** a database with 10 achievement atoms and 5 project atoms
- **When** I call `GET /api/v1/atoms?type=achievement`
- **Then** the response contains only achievement atoms, `total: 10`

### AC4: Filter by has_scores
- **Given** a database with 8 atoms that have scores and 4 that do not
- **When** I call `GET /api/v1/atoms?has_scores=true`
- **Then** the response contains only the 8 atoms with scores, `total: 8`

### AC5: Full-text search
- **Given** atoms with text_canonical containing "distributed systems" and others without
- **When** I call `GET /api/v1/atoms?q=distributed`
- **Then** the response contains only atoms whose text_canonical matches, and `total` reflects the filtered count

### AC6: overall_score is float (Decision 3)
- **Given** an atom with an `overall` score of `4.2` in the `atom_scores` table
- **When** I call `GET /api/v1/atoms`
- **Then** `results[].overall_score` is a float, verified with `isinstance(value, float)`

### AC7: Combined filters
- **Given** atoms with various types, scores, and enrichment statuses
- **When** I call `GET /api/v1/atoms?type=achievement&has_scores=true&min_score=3.5`
- **Then** the response contains only achievement atoms with overall score >= 3.5

### AC8: Limit range validation
- **Given** any atom database state
- **When** I call `GET /api/v1/atoms?limit=500`
- **Then** the response is 422 (validation error) because limit exceeds maximum of 200

### AC9: Empty results
- **Given** no atoms match the given filters
- **When** I call `GET /api/v1/atoms?type=nonexistent_type`
- **Then** the response is 200 with `results: []`, `total: 0`

## Test Definition

### Unit Tests
- `test_atom_list_default_pagination` — Create 60 atoms; verify default limit=50, offset=0, total=60
- `test_atom_list_explicit_pagination` — Create 60 atoms; limit=20, offset=20; verify 20 results at correct offset
- `test_atom_list_filter_by_type` — Create mixed types; filter by `achievement`; verify correct subset
- `test_atom_list_filter_by_has_scores` — Create atoms with and without scores; filter `has_scores=true`; verify correct subset
- `test_atom_list_filter_by_has_enrichment` — Create atoms with and without enrichment; filter `has_enrichment=true`; verify correct subset
- `test_atom_list_full_text_search` — Create atoms with known text; search with `q`; verify matches
- `test_atom_list_min_score_filter` — Create atoms with varying scores; filter with `min_score=3.5`; verify only high-scoring atoms returned
- `test_atom_list_combined_filters` — Apply type + has_scores + min_score simultaneously; verify AND semantics
- `test_atom_list_overall_score_is_float` — Verify `overall_score` in response is `isinstance(float)`
- `test_atom_list_limit_validation` — Request limit=500; verify 422 response
- `test_atom_list_empty_results` — Filter with no matches; verify empty results with total=0
- `test_atom_list_selection_count` — Create atom selected in 3 runs; verify `selection_count: 3`

### Integration/E2E Tests
- Playwright test: start server, create atoms via `POST /api/v1/atoms`, then `GET /api/v1/atoms?type=achievement` and verify filtered pagination. Port 18104.

## Files to Create/Modify
- `server/main.py` — Add `GET /api/v1/atoms` handler with dynamic query builder (modify)
- `server/models.py` — Add `AtomListItem`, `AtomListResponse` Pydantic models (modify)
