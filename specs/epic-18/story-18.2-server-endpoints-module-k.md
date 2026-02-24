---
id: "18.2"
epic: 18
title: "Server Endpoints for Module K (Atom Health & Operations)"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: high
estimation: medium
depends_on: ["16.1", "16.2", "16.4"]
---

# Story 18.2 --- Server Endpoints for Module K (Atom Health & Operations)

## User Story
As a future UI consumer, I want HTTP endpoints for atom health reporting, manual atom creation, and atom retirement so that a browser-based or extension-based frontend can access Module K functionality without invoking CLI commands.

## Technical Context

The FastAPI server (`server/main.py`) already exposes a comprehensive set of endpoints (see Story 18.1 Technical Context for the full list). This story adds three more endpoints that expose Module K pipeline functions as HTTP APIs per PRD FR-22.

### Endpoint 1: `GET /atoms/health`

Returns the atom database health report as JSON by calling `atom_health_report(conn)` from `pipeline/atom_health.py` (created in Story 16.1). The function returns a dict with keys: `last_created_at`, `last_updated_at`, `recency_buckets`, `pending_count`, `unquantified_count`, `zero_selection_count`, `retired_count`, `coverage_gaps`.

Response model: `AtomHealthResponse`:
- `last_ingestion_date: Optional[str]` -- most recent atom `created_at` timestamp, or null if no atoms.
- `last_updated_date: Optional[str]` -- most recent atom `updated_at` timestamp, or null.
- `recency_buckets: dict[str, int]` -- bucket labels (`<6mo`, `6-18mo`, `18-36mo`, `3+yr`) mapped to counts of accepted atoms.
- `pending_count: int` -- atoms with `review_status = 'pending'`.
- `unquantified_count: int` -- accepted atoms with no metrics (`metrics IS NULL OR metrics = '' OR metrics = '{}'`).
- `zero_selection_count: int` -- accepted non-retired atoms never selected in any run.
- `retired_count: int` -- atoms with `retirement_status = 'retired'`.
- `coverage_gaps: list[CoverageGap]` -- roles with no accepted non-retired atoms.

`CoverageGap`:
- `role_id: str`
- `company: str`
- `title: str`

### Endpoint 2: `POST /atoms`

Creates a manual atom by calling `add_atom(conn, atom_type, text, role_id, tags)` from `pipeline/atom_ops.py` (created in Story 16.2). The function validates the atom type against the `AtomType` enum, validates the role_id if provided, creates the atom with `review_status = 'pending'` and `manual_entry` source, and returns the new `atom_id`.

Request model: `CreateAtomRequest`:
- `atom_type: str` -- must be a valid `AtomType` enum value (achievement, project, responsibility, leadership, skill_evidence, process_system_design).
- `text_canonical: str` -- the atom text (non-empty, min_length=1).
- `role_id: Optional[str] = None` -- optional role to associate the atom with.
- `tags: Optional[list[str]] = None` -- optional list of domain tags.

Response model: `CreateAtomResponse`:
- `atom_id: str` -- UUID of the newly created atom.
- `atom_type: str`
- `text_canonical: str`
- `review_status: str` -- always `'pending'`.
- `created_at: str` -- ISO timestamp.

Error handling:
- 422 if `atom_type` is invalid (the pipeline function raises `ValueError` with "Invalid atom_type").
- 422 if `text_canonical` is empty (caught by Pydantic `min_length=1` or pipeline `ValueError`).
- 404 if `role_id` is provided but not found (the pipeline function raises `ValueError` with "Role not found").

### Endpoint 3: `PATCH /atoms/{atom_id}/retire`

Retires an atom by calling `retire_atom(conn, atom_id, reason)` from `pipeline/atom_ops.py` (extended in Story 16.4). The function sets `retirement_status = 'retired'` and optionally records a reason. The retired atom is excluded from all retrieval paths but its provenance and historical data remain intact.

Request model: `RetireAtomRequest`:
- `reason: Optional[str] = None` -- optional human-readable reason for retirement.

Response model: `RetireAtomResponse`:
- `atom_id: str`
- `retirement_status: str` -- always `'retired'`.
- `retirement_reason: Optional[str]`
- `text_canonical_preview: str` -- first 80 characters of the atom's text.
- `updated_at: str` -- ISO timestamp of the update.

Error handling:
- 404 if `atom_id` not found (the pipeline function raises `ValueError` with "Atom not found").

### Key References

- `server/main.py` lines 24--59 -- imports, module-level state, `_get_db_connection()` helper.
- `server/main.py` lines 140--147 -- FastAPI app setup.
- `server/models.py` -- existing Pydantic models.
- `pipeline/atom_health.py` -- `atom_health_report(conn) -> dict` (Story 16.1).
- `pipeline/atom_ops.py` -- `add_atom(conn, atom_type, text, role_id, tags) -> str` (Story 16.2), `retire_atom(conn, atom_id, reason) -> dict` (Story 16.4).
- `pipeline/models/atom_type.py` -- `AtomType` StrEnum with six valid values.
- `tests/unit/test_server.py` -- existing TestClient-based test patterns.
- PRD FR-22 -- full specification of Module K server endpoints.

## Acceptance Criteria

### AC1: GET /atoms/health Returns Complete Report
- **Given** a database with atoms in various states (accepted, pending, retired) and roles
- **When** I send `GET /atoms/health`
- **Then** I receive HTTP 200 with a JSON body containing `last_ingestion_date`, `recency_buckets`, `pending_count`, `unquantified_count`, `zero_selection_count`, `retired_count`, `coverage_gaps`

### AC2: GET /atoms/health Correct Counts
- **Given** 10 accepted atoms (2 with zero selections, 1 retired), 3 pending atoms, and 2 roles (1 with no accepted atoms)
- **When** I send `GET /atoms/health`
- **Then** `pending_count = 3`, `retired_count = 1`, `zero_selection_count = 2`, and `coverage_gaps` contains the 1 uncovered role

### AC3: GET /atoms/health Empty Database
- **Given** a freshly migrated database with no atoms or roles
- **When** I send `GET /atoms/health`
- **Then** I receive HTTP 200 with all counts at 0, null dates, empty recency buckets, and empty coverage gaps

### AC4: POST /atoms Creates Valid Atom
- **Given** the server is running with a valid DB
- **When** I send `POST /atoms` with body `{"atom_type": "achievement", "text_canonical": "Increased revenue by 40%"}`
- **Then** I receive HTTP 201 with `atom_id` (UUID), `atom_type = "achievement"`, `review_status = "pending"`, and non-null `created_at`

### AC5: POST /atoms With Role and Tags
- **Given** a role with `role_id = 'role-1'` exists in the database
- **When** I send `POST /atoms` with body `{"atom_type": "skill_evidence", "text_canonical": "Built ML pipeline", "role_id": "role-1", "tags": ["machine learning", "python"]}`
- **Then** I receive HTTP 201 with the new atom linked to `role-1` and tags stored in `domain_tags`

### AC6: POST /atoms Invalid Atom Type
- **Given** the server is running
- **When** I send `POST /atoms` with body `{"atom_type": "invalid", "text_canonical": "some text"}`
- **Then** I receive HTTP 422 with a detail message containing "Invalid atom_type"

### AC7: POST /atoms Empty Text
- **Given** the server is running
- **When** I send `POST /atoms` with body `{"atom_type": "achievement", "text_canonical": ""}`
- **Then** I receive HTTP 422 (Pydantic validation failure for min_length)

### AC8: POST /atoms Role Not Found
- **Given** no role with `role_id = 'nonexistent'` exists
- **When** I send `POST /atoms` with body `{"atom_type": "achievement", "text_canonical": "text", "role_id": "nonexistent"}`
- **Then** I receive HTTP 404 with "Role not found"

### AC9: PATCH /atoms/{id}/retire Succeeds
- **Given** an accepted atom with `atom_id = 'atom-1'`
- **When** I send `PATCH /atoms/atom-1/retire` with body `{"reason": "Outdated technology"}`
- **Then** I receive HTTP 200 with `retirement_status = "retired"`, `retirement_reason = "Outdated technology"`, and a preview of the atom text

### AC10: PATCH /atoms/{id}/retire Without Reason
- **Given** an accepted atom
- **When** I send `PATCH /atoms/{id}/retire` with body `{}`
- **Then** I receive HTTP 200 with `retirement_status = "retired"` and `retirement_reason = null`

### AC11: PATCH /atoms/{id}/retire Not Found
- **Given** no atom with `atom_id = 'nonexistent'`
- **When** I send `PATCH /atoms/nonexistent/retire` with body `{}`
- **Then** I receive HTTP 404

### AC12: All Responses Validated via Pydantic
- **Given** any of the three new endpoints is called
- **When** the response is returned
- **Then** the response body conforms to its declared Pydantic `response_model`

## Test Definition

### Unit Tests (`tests/unit/test_server.py` -- modify)

- `test_atom_health_endpoint_structure` -- Use `client` fixture. Seed DB with atoms (accepted, pending, retired) and roles. Send `GET /atoms/health`. Assert 200 with all required keys present.

- `test_atom_health_endpoint_counts` -- Seed DB with specific atom states. Send `GET /atoms/health`. Assert `pending_count`, `retired_count`, `zero_selection_count` match expected values.

- `test_atom_health_endpoint_empty_db` -- Use `client` with empty DB. Send `GET /atoms/health`. Assert 200 with all counts at 0.

- `test_atom_health_endpoint_coverage_gaps` -- Seed roles and atoms (some roles uncovered). Send `GET /atoms/health`. Assert `coverage_gaps` lists the uncovered roles.

- `test_create_atom_endpoint` -- Send `POST /atoms` with valid payload. Assert 201 with `atom_id` (UUID), `review_status = 'pending'`.

- `test_create_atom_with_role_and_tags` -- Seed a role. Send `POST /atoms` with `role_id` and `tags`. Assert 201 with correct atom.

- `test_create_atom_invalid_type` -- Send `POST /atoms` with `atom_type = 'bogus'`. Assert 422.

- `test_create_atom_empty_text` -- Send `POST /atoms` with `text_canonical = ''`. Assert 422.

- `test_create_atom_role_not_found` -- Send `POST /atoms` with a nonexistent `role_id`. Assert 404.

- `test_retire_atom_endpoint` -- Seed an accepted atom. Send `PATCH /atoms/{id}/retire` with `{"reason": "test"}`. Assert 200 with `retirement_status = 'retired'`.

- `test_retire_atom_without_reason` -- Seed an accepted atom. Send `PATCH /atoms/{id}/retire` with `{}`. Assert 200 with `retirement_reason = null`.

- `test_retire_atom_not_found` -- Send `PATCH /atoms/nonexistent/retire`. Assert 404.

- `test_retire_atom_reflects_in_health` -- Seed atoms. Retire one via `PATCH`. Send `GET /atoms/health`. Assert `retired_count` increased by 1.

## Files to Create/Modify
- `server/main.py` -- Add `GET /atoms/health`, `POST /atoms`, `PATCH /atoms/{atom_id}/retire` endpoints; import `pipeline.atom_health` and `pipeline.atom_ops` (modify)
- `server/models.py` -- Add `AtomHealthResponse`, `CoverageGap`, `CreateAtomRequest`, `CreateAtomResponse`, `RetireAtomRequest`, `RetireAtomResponse` Pydantic models (modify)
- `tests/unit/test_server.py` -- Add unit tests for the three new endpoints using TestClient (modify)
