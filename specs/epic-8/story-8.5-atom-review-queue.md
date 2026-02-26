---
id: "8.5"
epic: 8
title: "Atom Review Queue"
status: pending
source_prd: "_PRDs/phase4.6_prd_prompt.md"
priority: medium
estimation: medium
depends_on: ["6.2"]
---

# Story 8.5 — Atom Review Queue

## User Story
As a GUI user, I want an endpoint that returns atoms needing review, organized by priority category (pending vs. near-duplicate), so that I can work through my review queue efficiently without manually searching for unreviewed atoms.

## Technical Context

New endpoint: `GET /api/v1/atoms/review-queue`

This endpoint serves the GUI's Atom Review Queue view. It returns two priority-ordered lists:

1. **pending**: Atoms with `review_status = 'pending'`, ordered by `created_at` descending (newest first, so recently ingested atoms get reviewed first).
2. **near_duplicate**: Atoms flagged as near-duplicates during atomization. These are identified by the `dedup_status` column (value `'near_duplicate'`) in the `atoms` table, with the `duplicate_of` field pointing to the atom they are similar to. The `similarity` score is stored in the `dedup_similarity` column.

Implementation details:
- The `pending` query: `SELECT atom_id, text_canonical, atom_type, created_at FROM atoms WHERE review_status = 'pending' ORDER BY created_at DESC`
- The `near_duplicate` query: `SELECT atom_id, text_canonical, duplicate_of, dedup_similarity as similarity FROM atoms WHERE dedup_status = 'near_duplicate' AND review_status = 'pending' ORDER BY dedup_similarity DESC` (highest similarity first, so the most obvious duplicates are shown at top)
- `total_pending` and `total_near_duplicate` are counts from each query (not limited), so the GUI can show badge counts.
- The results arrays themselves are limited to a reasonable default (e.g., 100 items each) to avoid returning thousands of atoms. The GUI can paginate within the queue if needed in a future story.
- All database access uses `_get_db_connection()` with try/finally cleanup.

Response shape:
```json
{
  "pending": [
    { "atom_id": "uuid", "text_canonical": "...", "atom_type": "...", "created_at": "..." }
  ],
  "near_duplicate": [
    {
      "atom_id": "uuid",
      "text_canonical": "...",
      "duplicate_of": "uuid",
      "similarity": 0.92
    }
  ],
  "total_pending": 5,
  "total_near_duplicate": 2
}
```

## Acceptance Criteria

### AC1: Pending atoms returned
- **Given** a database with 5 atoms with `review_status='pending'` and 3 atoms with `review_status='accepted'`
- **When** I call `GET /api/v1/atoms/review-queue`
- **Then** the response is 200 with `pending` containing exactly 5 items and `total_pending: 5`

### AC2: Near-duplicate atoms returned
- **Given** a database with 2 atoms flagged as `dedup_status='near_duplicate'` with `review_status='pending'`
- **When** I call `GET /api/v1/atoms/review-queue`
- **Then** the response is 200 with `near_duplicate` containing 2 items, each with `duplicate_of` and `similarity` fields, and `total_near_duplicate: 2`

### AC3: Empty queue
- **Given** a database with no pending atoms and no near-duplicates
- **When** I call `GET /api/v1/atoms/review-queue`
- **Then** the response is 200 with `pending: []`, `near_duplicate: []`, `total_pending: 0`, `total_near_duplicate: 0`

### AC4: Pending ordering (newest first)
- **Given** 3 pending atoms created at T1, T2, T3 (T3 newest)
- **When** I call `GET /api/v1/atoms/review-queue`
- **Then** `pending[0].created_at` is T3, `pending[2].created_at` is T1

### AC5: Near-duplicate ordering (highest similarity first)
- **Given** 2 near-duplicate atoms with similarity 0.85 and 0.92
- **When** I call `GET /api/v1/atoms/review-queue`
- **Then** `near_duplicate[0].similarity` is 0.92

### AC6: Accepted near-duplicates excluded
- **Given** a near-duplicate atom that has already been reviewed (`review_status='accepted'`)
- **When** I call `GET /api/v1/atoms/review-queue`
- **Then** that atom does NOT appear in the `near_duplicate` array

### AC7: Totals reflect unfiltered counts
- **Given** 150 pending atoms
- **When** I call `GET /api/v1/atoms/review-queue`
- **Then** `total_pending: 150` even if the `pending` array is capped at 100 items

## Test Definition

### Unit Tests
- `test_review_queue_pending_atoms` — Create 5 pending atoms and 3 accepted; verify only pending returned with correct count
- `test_review_queue_near_duplicates` — Create 2 near-duplicate atoms; verify returned with `duplicate_of` and `similarity`
- `test_review_queue_empty` — No pending or near-duplicate atoms; verify empty arrays and zero counts
- `test_review_queue_pending_ordering` — Create atoms at different timestamps; verify newest-first ordering
- `test_review_queue_near_duplicate_ordering` — Create near-duplicates with different similarity; verify highest-first ordering
- `test_review_queue_excludes_accepted_near_duplicates` — Create accepted near-duplicate; verify not in queue
- `test_review_queue_total_counts` — Create 150 pending atoms; verify `total_pending=150` regardless of result array size

### Integration/E2E Tests
- Playwright test: start server, create pending atoms via `POST /api/v1/atoms`, then `GET /api/v1/atoms/review-queue` and verify response shape. Port 18104.

## Files to Create/Modify
- `server/main.py` — Add `GET /api/v1/atoms/review-queue` handler (modify)
- `server/models.py` — Add `PendingAtomItem`, `NearDuplicateAtomItem`, `AtomReviewQueueResponse` Pydantic models (modify)
