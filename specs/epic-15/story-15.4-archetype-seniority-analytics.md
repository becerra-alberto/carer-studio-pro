---
id: "15.4"
epic: 15
title: "Role Archetype + Seniority Analytics"
status: pending
source_prd: "tasks/prd-phase4-speed-intelligence.md"
priority: medium
estimation: small
depends_on: ["15.1"]
---

# Story 15.4 --- Role Archetype + Seniority Analytics

## User Story
As a user, I want to see which role archetypes and seniority levels I am targeting in my applications, so that I can detect if I am spreading too thin or consistently applying above or below my intended level.

## Technical Context

The `application_analysis` table (`db/migrations/005_phase2_tables.sql` lines 12--30) stores `role_archetype` and `seniority_level` for each analyzed application. The `role_archetype` CHECK allows: `'engineering'`, `'product'`, `'data'`, `'design'`, `'operations'`, `'leadership'`, `'other'`. The `seniority_level` CHECK allows: `'junior'`, `'mid'`, `'senior'`, `'staff'`, `'principal'`, `'lead'`, `'manager'`, `'director'`, `'vp'`, `'exec'`.

This story adds an `archetype_analytics(conn)` function to `pipeline/dashboard.py` (created by Story 15.1). The function queries `application_analysis` joined with `applications` to compute:

1. **Count by role archetype** -- GROUP BY `role_archetype`, COUNT.
2. **Count by seniority level** -- GROUP BY `seniority_level`, COUNT.
3. **Cross-tabulation** -- archetype x seniority matrix showing how many applications fall in each cell.
4. **Concentration flag** -- if any single archetype accounts for > 60% of total applications, flag it with a warning message (per PRD FR-9).

Only applications with `status = 'confirmed'` in `application_analysis` are counted, since draft analyses have not been validated by the user. The join to `applications` is through `application_analysis.application_id`.

The output formatting is a plain-text table using string formatting. The cross-tabulation renders as a matrix with archetypes as rows and seniority levels as columns, with counts in each cell.

### Key References

- `db/migrations/005_phase2_tables.sql` lines 12--30 -- `application_analysis` table with `role_archetype`, `seniority_level`, and `status` columns.
- `pipeline/dashboard.py` -- module created by Story 15.1; add `archetype_analytics()` here.
- PRD FR-9 -- full specification of archetype and seniority analytics, including the 60% concentration threshold.
- PRD US-9 -- user story for detecting spread/concentration in targeting.

## Acceptance Criteria

### AC1: Count by Archetype
- **Given** 5 confirmed analyses: 3 engineering, 1 product, 1 data
- **When** I call `archetype_analytics(conn)`
- **Then** the result includes `archetype_counts = {"engineering": 3, "product": 1, "data": 1}`

### AC2: Count by Seniority
- **Given** 5 confirmed analyses: 2 senior, 2 staff, 1 lead
- **When** I call `archetype_analytics(conn)`
- **Then** the result includes `seniority_counts = {"senior": 2, "staff": 2, "lead": 1}`

### AC3: Cross-Tabulation
- **Given** 4 confirmed analyses: 2 engineering/senior, 1 engineering/staff, 1 product/senior
- **When** I call `archetype_analytics(conn)`
- **Then** the result includes a matrix showing: engineering/senior=2, engineering/staff=1, product/senior=1, all other cells=0

### AC4: Concentration Flag Triggered
- **Given** 10 confirmed analyses: 7 engineering, 2 product, 1 data (engineering = 70% > 60%)
- **When** I call `archetype_analytics(conn)`
- **Then** the result includes `concentration_warnings` containing "heavily concentrated in engineering"

### AC5: No Concentration Flag Under Threshold
- **Given** 10 confirmed analyses: 5 engineering, 3 product, 2 data (engineering = 50% < 60%)
- **When** I call `archetype_analytics(conn)`
- **Then** `concentration_warnings` is empty

### AC6: Only Confirmed Analyses Counted
- **Given** 3 confirmed and 2 draft analyses
- **When** I call `archetype_analytics(conn)`
- **Then** only the 3 confirmed analyses contribute to the counts

### AC7: Empty Database
- **Given** no confirmed analyses exist
- **When** I call `archetype_analytics(conn)`
- **Then** all counts are 0, the matrix is empty, and no warnings are generated

## Test Definition

### Unit Tests (`tests/unit/test_dashboard.py` -- modify)

- `test_archetype_counts` -- Seed 5 confirmed analyses with known archetypes. Call `archetype_analytics(conn)`. Assert `archetype_counts` matches expected values.

- `test_seniority_counts` -- Seed 5 confirmed analyses with known seniority levels. Call `archetype_analytics(conn)`. Assert `seniority_counts` matches expected values.

- `test_cross_tabulation` -- Seed 4 confirmed analyses with known archetype/seniority combinations. Call `archetype_analytics(conn)`. Assert `matrix` matches expected cell values.

- `test_concentration_flag_above_threshold` -- Seed 10 confirmed analyses with 7 in one archetype. Assert `concentration_warnings` contains the expected warning message.

- `test_concentration_flag_below_threshold` -- Seed 10 confirmed analyses with none exceeding 60%. Assert `concentration_warnings` is empty.

- `test_archetype_excludes_draft` -- Seed 3 confirmed + 2 draft analyses. Assert only 3 are counted.

- `test_archetype_empty_db` -- Call on empty DB. Assert all counts are 0 and no exceptions.

## Files to Create/Modify
- `pipeline/dashboard.py` -- Add `archetype_analytics(conn) -> dict` function (modify)
- `tests/unit/test_dashboard.py` -- Add tests for archetype and seniority analytics (modify)
