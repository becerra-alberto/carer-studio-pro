---
id: "3.3"
epic: 3
title: "Implement Boilerplate Detection via MinHash/LSH"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["1.3", "3.2"]
---

# Story 3.3 — Implement Boilerplate Detection via MinHash/LSH

## User Story
As a pipeline operator, I want repeated boilerplate segments automatically detected and classified so that the atomizer focuses on unique career claims and does not waste LLM calls on generic text that appears across many documents.

## Technical Context
Uses the `datasketch` library for MinHash fingerprinting and LSH (Locality-Sensitive Hashing) clustering. Each segment's `text` is shingled (word n-grams, default n=3), hashed into a MinHash signature, and indexed into an LSH forest. Segments that cluster together across multiple documents are classified by frequency:

- **boilerplate_generic** (cluster appears in >= 5 documents or >= 70% of all documents): Excluded from atomization entirely
- **boilerplate_reusable** (cluster appears in 2-4 documents or 20-69%): Stored as style references only, not atomized
- **unique_claim** (cluster size 1 or < 20%): Candidates for atomization

Thresholds are configurable. The classifier is re-runnable incrementally: adding new documents updates clusters without full recomputation. Critically, reclassification never deletes existing accepted atoms — if a previously unique segment is later reclassified as boilerplate, its atoms retain their status but the segment gets a `boilerplate_reclassified` flag for informational purposes.

LSH similarity threshold defaults to 0.5 (Jaccard similarity). MinHash num_perm defaults to 128.

## Acceptance Criteria

### AC1: Segments Fingerprinted and Indexed
- **Given** a set of segments from multiple processed documents
- **When** the boilerplate detector runs
- **Then** each segment has a MinHash signature stored and is indexed in the LSH structure

### AC2: High-Frequency Clusters Classified as Generic Boilerplate
- **Given** 10 documents where 8 contain the segment "References available upon request"
- **When** the boilerplate detector classifies segments
- **Then** that segment is classified as `boilerplate_generic` in all 8 documents

### AC3: Moderate-Frequency Clusters Classified as Reusable Boilerplate
- **Given** 10 documents where 3 contain a near-identical "objective statement" segment
- **When** the boilerplate detector classifies segments
- **Then** those segments are classified as `boilerplate_reusable`

### AC4: Unique Segments Classified as Unique Claims
- **Given** a segment that appears in only 1 document and has no near-duplicates
- **When** the boilerplate detector classifies segments
- **Then** that segment is classified as `unique_claim`

### AC5: Incremental Re-run Does Not Delete Accepted Atoms
- **Given** a segment previously classified as `unique_claim` with an accepted atom
- **When** new documents are added and reclassification changes it to `boilerplate_reusable`
- **Then** the segment's classification updates but the existing accepted atom is not deleted or modified; the segment receives a `boilerplate_reclassified` informational flag

## Test Definition

### Unit Tests
- `test_minhash_signature_deterministic`: Same text produces same MinHash signature across runs
- `test_minhash_similar_texts_high_similarity`: Two nearly identical texts have Jaccard similarity > 0.7
- `test_minhash_different_texts_low_similarity`: Two unrelated texts have Jaccard similarity < 0.3
- `test_classify_generic_boilerplate`: Segment in >= 70% of docs classified as boilerplate_generic
- `test_classify_reusable_boilerplate`: Segment in 20-69% of docs classified as boilerplate_reusable
- `test_classify_unique_claim`: Segment in < 20% of docs classified as unique_claim
- `test_threshold_boundary_generic`: Segment at exactly 70% threshold classified as boilerplate_generic
- `test_threshold_boundary_reusable`: Segment at exactly 20% threshold classified as boilerplate_reusable
- `test_configurable_thresholds`: Custom thresholds override defaults
- `test_incremental_update`: Adding new documents updates clusters without full recomputation
- `test_reclassification_preserves_accepted_atoms`: Accepted atoms not deleted on reclassification
- `test_empty_segment_list`: Empty input returns empty classification
- `test_single_document`: Single document classifies all segments as unique_claim

### Integration/E2E Tests (if applicable)
- `test_boilerplate_pipeline_10_resumes`: Process 10 resume fixtures with known repeated sections, verify generic/reusable/unique classification distribution matches expectations

## Files to Create/Modify
- `pipeline/boilerplate.py` — MinHash/LSH fingerprinting, clustering, and classification with configurable thresholds (create)
