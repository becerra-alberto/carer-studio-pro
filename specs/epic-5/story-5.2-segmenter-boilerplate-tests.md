---
id: "5.2"
epic: 5
title: "Unit Tests for Segmenter and Boilerplate Detection"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["3.2", "3.3", "4.2"]
---

# Story 5.2 — Unit Tests for Segmenter and Boilerplate Detection

## User Story
As a developer, I want unit tests for the segmenter and boilerplate detector so that I can verify text is correctly split into typed segments with accurate offsets, and repeated boilerplate across documents is reliably identified and classified.

## Technical Context
These tests validate the segmenter (Story 3.2) and boilerplate detector (Story 3.3). The segmenter takes `text_clean` from an artifact and produces typed segments (`bullet`, `paragraph`, `header`, `contact_block`, `signature`, `boilerplate_candidate`) with character offsets. The boilerplate detector uses minhash/LSH fingerprinting (via `datasketch`) to classify segments across multiple documents as `unique_claim`, `boilerplate_reusable`, or `boilerplate_generic`.

Test strategy:
- Segmenter tests use controlled input strings with known structure (headers, bullets, paragraphs) and assert correct segment types and offset ranges.
- Offset accuracy is critical: `text_clean[start_offset:end_offset]` must exactly reconstruct the segment text.
- Boilerplate tests process multiple documents where some segments are deliberately duplicated (using the boilerplate text from the DOCX fixture) and verify correct classification.
- Tests use the `temp_db` fixture for any DB interactions and never access real user directories.

## Acceptance Criteria

### AC1: Segmenter Produces Correct Segment Types
- **Given** a `text_clean` string containing a header line, two bullet points, and a paragraph
- **When** the segmenter processes the text
- **Then** it produces segments with types: at least one `header`, at least two `bullet`, and at least one `paragraph`, each with non-empty `segment_text`

### AC2: Segment Offsets Accurately Reconstruct Text
- **Given** any segment produced by the segmenter with `start_offset` and `end_offset`
- **When** `text_clean[start_offset:end_offset]` is evaluated
- **Then** the result exactly matches the segment's `segment_text` with no off-by-one errors

### AC3: Boilerplate Detection Flags Repeated Segments
- **Given** two documents where the segment "I am writing to express my interest in the position" appears in both
- **When** boilerplate detection runs across all segments from both documents
- **Then** the repeated segment is classified as `boilerplate_generic` (appears in >50% of documents) and unique segments are classified as `unique_claim`

### AC4: Boilerplate Classification Preserves Existing Accepted Atoms
- **Given** a segment previously classified as `unique_claim` with an accepted atom
- **When** a new document is added and boilerplate detection re-runs, causing reclassification
- **Then** the existing accepted atom is not deleted or modified; only the segment's `boilerplate_status` is updated

### AC5: Segmenter Handles Edge Cases Gracefully
- **Given** an empty string, a string with only whitespace, or a single-line string
- **When** the segmenter processes the input
- **Then** it returns an empty list for empty/whitespace input, and a single `paragraph` segment for a single-line input, without raising exceptions

## Test Definition

### Unit Tests
- `test_segmenter_identifies_header`: Input text starting with `"WORK EXPERIENCE\n"`, assert first segment type is `header`.
- `test_segmenter_identifies_bullets`: Input text with `"- Led migration to cloud\n- Reduced latency by 30%"`, assert two `bullet` segments.
- `test_segmenter_identifies_paragraph`: Input text with a multi-sentence block, assert `paragraph` type.
- `test_segmenter_identifies_contact_block`: Input text with `"John Doe | john@example.com | (555) 123-4567"`, assert `contact_block` type.
- `test_segment_offset_accuracy`: For each segment in output, assert `text_clean[seg.start_offset:seg.end_offset] == seg.segment_text`.
- `test_segment_offsets_are_contiguous`: Assert no gaps or overlaps between consecutive segments (offsets cover the full input).
- `test_segment_offsets_within_bounds`: Assert all `start_offset >= 0` and `end_offset <= len(text_clean)`.
- `test_segmenter_empty_input`: Pass `""`, assert returns empty list.
- `test_segmenter_whitespace_only`: Pass `"   \n\n  "`, assert returns empty list.
- `test_segmenter_single_line`: Pass `"Built CI/CD pipeline for 50-person team"`, assert one `paragraph` or `bullet` segment.
- `test_boilerplate_flags_repeated_text`: Create segments from two documents sharing identical text, run detector, assert shared segment is `boilerplate_generic`.
- `test_boilerplate_unique_segments_classified`: Segments appearing in only one document are classified as `unique_claim`.
- `test_boilerplate_moderate_frequency`: Segment appearing in 2 of 5 documents (40%) classified as `boilerplate_reusable` (between 20-50%).
- `test_boilerplate_does_not_delete_accepted_atoms`: Insert an accepted atom linked to a segment, re-run boilerplate detection with new docs, assert atom still exists with `review_status=accepted`.
- `test_boilerplate_with_no_documents`: Run detector with zero segments, assert no errors and no classifications.

### Integration/E2E Tests (if applicable)
- `test_segmenter_on_fixture_pdf_text`: Extract text from `sample_resume.pdf`, segment it, assert at least 3 segments with valid types and offsets.

## Files to Create/Modify
- `tests/unit/test_segmenter.py` — Unit tests for segmenter: segment type classification, offset accuracy, edge cases (create)
- `tests/unit/test_boilerplate.py` — Unit tests for boilerplate detection: classification thresholds, re-run safety, edge cases (create)
