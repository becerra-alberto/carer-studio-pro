---
id: "3.6"
epic: 3
title: "Implement Deduplication Pass with Exact Hash and SimHash Near-Duplicate Detection"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["3.5"]
---

# Story 3.6 — Implement Deduplication Pass with Exact Hash and SimHash Near-Duplicate Detection

## User Story
As a job seeker, I want duplicate and near-duplicate career atoms automatically detected so that my atom library stays clean — exact copies are merged transparently, and near-duplicates are flagged for my review rather than silently discarded.

## Technical Context
Deduplication runs as a post-atomization pass over all atoms with `review_status="pending"`. Two strategies:

**Exact duplicates** — Hash `text_canonical` with SHA-256. Atoms sharing the same hash are exact duplicates. The earliest-created atom is the "survivor"; later duplicates are marked `review_status="duplicate"` and their `evidence_refs` are merged into the survivor (union of all source references). This is fully automatic — no human review needed.

**Near-duplicates** — Compute SimHash on `text_canonical` (64-bit fingerprint). Pairs with Hamming distance <= configurable threshold (default 3 bits) are flagged as near-duplicates. These are NOT auto-merged. Instead, both atoms are added to the review queue with `review_status="near_duplicate"` and a `suggested_merge_target` pointing to the other atom. The user decides during HITL review (Story 3.7).

Conservative design principle: false positives (incorrectly merging distinct atoms) are worse than false negatives (missing a duplicate). The SimHash threshold is intentionally tight. Only exact-match dedup is automatic.

SimHash implementation uses token-level features (word unigrams) weighted equally.

## Acceptance Criteria

### AC1: Exact Duplicates Merged Automatically
- **Given** 3 atoms with identical `text_canonical` from different source documents
- **When** the dedup pass runs
- **Then** the earliest atom survives with `review_status="pending"`, the other 2 are marked `review_status="duplicate"`, and the survivor's `evidence_refs` contains all 3 source references

### AC2: Near-Duplicates Flagged for Review
- **Given** 2 atoms with SimHash Hamming distance of 2 (within default threshold of 3)
- **When** the dedup pass runs
- **Then** both atoms are marked `review_status="near_duplicate"` with `suggested_merge_target` pointing to each other, and neither is auto-merged or deleted

### AC3: Distinct Atoms Left Untouched
- **Given** 2 atoms with SimHash Hamming distance of 10 (well above threshold)
- **When** the dedup pass runs
- **Then** both atoms retain their original `review_status` with no dedup flags

### AC4: Evidence Refs Merged Correctly on Exact Dedup
- **Given** atom A from resume.pdf page 1 and atom B (exact duplicate) from coverletter.docx page 2
- **When** exact dedup merges B into A
- **Then** A's `evidence_refs` includes both `(resume.pdf, page 1, offsets)` and `(coverletter.docx, page 2, offsets)`

### AC5: Configurable Thresholds and Idempotent Re-runs
- **Given** a custom SimHash threshold of 5 bits passed via configuration
- **When** the dedup pass runs
- **Then** near-duplicate detection uses the custom threshold; running dedup again on already-deduped atoms produces no changes

## Test Definition

### Unit Tests
- `test_simhash_identical_texts`: Identical strings produce identical SimHash (Hamming distance 0)
- `test_simhash_similar_texts_low_distance`: Two sentences differing by 1-2 words have Hamming distance <= 5
- `test_simhash_different_texts_high_distance`: Unrelated sentences have Hamming distance > 10
- `test_exact_dedup_marks_duplicates`: 3 identical atoms → 1 survivor, 2 marked duplicate
- `test_exact_dedup_keeps_earliest`: Survivor is the atom with earliest created_at
- `test_exact_dedup_merges_evidence_refs`: Survivor accumulates all evidence_refs
- `test_near_dedup_flags_pair`: Pair within threshold flagged as near_duplicate
- `test_near_dedup_sets_merge_target`: Each near-dupe points to the other as suggested_merge_target
- `test_distinct_atoms_untouched`: Pair above threshold retains original status
- `test_custom_threshold`: Threshold of 5 catches pairs that threshold of 3 misses
- `test_idempotent_rerun`: Running dedup twice produces same result
- `test_no_atoms_no_error`: Empty atom set completes without error
- `test_single_atom_no_dedup`: One atom is never flagged as duplicate

### Integration/E2E Tests (if applicable)
- `test_dedup_after_atomization`: Insert 5 atoms (2 exact dupes, 2 near-dupes, 1 unique), run dedup, verify correct classification of all 5
- `test_dedup_preserves_accepted_atoms`: Atoms with `review_status="accepted"` are not re-evaluated by dedup

## Files to Create/Modify
- `pipeline/dedup.py` — SimHash computation, exact hash dedup with evidence merge, near-duplicate detection and flagging, configurable thresholds (create)
