---
id: "3.2"
epic: 3
title: "Implement Text Segmenter with Type Classification and Offset Tracking"
status: pending
source_prd: "tasks/prd-job-app-asset-pipeline.md"
priority: high
estimation: medium
depends_on: ["1.4"]
---

# Story 3.2 — Implement Text Segmenter with Type Classification and Offset Tracking

## User Story
As a pipeline operator, I want raw document text to be split into typed segments with precise offset tracking so that each segment can be independently classified, deduplicated, and traced back to its exact location in the source document.

## Technical Context
The segmenter is purely deterministic — no LLM calls. It takes `text_clean` (the normalized text from ingestion) and produces a list of `Segment` objects, each with `segment_type`, `text`, `start_offset`, and `end_offset` relative to `text_clean`. Segment types are: `bullet`, `paragraph`, `header`, `contact_block`, `signature`, and `boilerplate_candidate`.

Classification is rules-based using regex patterns:
- **bullet**: Lines starting with `- `, `* `, `+ `, numbered patterns (`1.`, `a)`, etc.), or unicode bullet characters
- **header**: Short lines (< 60 chars) matching common section headings (Experience, Education, Skills, Summary, etc.) or lines that are ALL CAPS
- **contact_block**: Clusters of lines containing email patterns, phone numbers, URLs, LinkedIn URLs
- **signature**: Short trailing blocks with name-like patterns, "Sincerely", "Best regards", etc.
- **boilerplate_candidate**: Repeated formulaic phrases ("References available upon request", "Equal opportunity employer", etc.)
- **paragraph**: Default for everything else — contiguous non-blank lines not matching other types

Segments are produced in document order. Adjacent lines of the same type are merged into a single segment. Blank lines act as segment boundaries.

## Acceptance Criteria

### AC1: Bullet Segments Identified with Offsets
- **Given** `text_clean` containing a section with 3 bullet points prefixed by `- `
- **When** the segmenter processes the text
- **Then** each bullet is returned as a separate segment with `segment_type="bullet"`, and `start_offset`/`end_offset` map back to the exact substring in `text_clean`

### AC2: Headers Detected by Pattern and Length
- **Given** `text_clean` containing lines "WORK EXPERIENCE", "Education", and "SKILLS & TOOLS"
- **When** the segmenter processes the text
- **Then** each is classified as `segment_type="header"` and paragraphs following them are separate segments

### AC3: Contact Block Clustering
- **Given** `text_clean` with a block containing an email address, phone number, and LinkedIn URL on consecutive lines
- **When** the segmenter processes the text
- **Then** the block is returned as a single segment with `segment_type="contact_block"`

### AC4: Offset Integrity Across All Segments
- **Given** any `text_clean` input
- **When** the segmenter produces segments
- **Then** for every segment, `text_clean[segment.start_offset:segment.end_offset] == segment.text`, segments are in document order, and no offsets overlap

### AC5: Graceful Handling of Edge Cases
- **Given** empty `text_clean`, single-line text, or text with no recognizable patterns
- **When** the segmenter processes the text
- **Then** empty input returns an empty list; single-line returns one segment; unrecognized text defaults to `segment_type="paragraph"`

## Test Definition

### Unit Tests
- `test_bullet_dash_detected`: Lines starting with `- ` classified as bullet
- `test_bullet_asterisk_detected`: Lines starting with `* ` classified as bullet
- `test_bullet_numbered_detected`: Lines starting with `1. `, `2. ` classified as bullet
- `test_header_all_caps`: "WORK EXPERIENCE" classified as header
- `test_header_common_titles`: "Education", "Skills", "Summary" classified as header
- `test_header_length_limit`: Line of 80+ chars not classified as header even if caps
- `test_contact_block_email_phone`: Block with email + phone merged as contact_block
- `test_signature_detected`: "Best regards,\nJohn Doe" classified as signature
- `test_boilerplate_candidate`: "References available upon request" classified as boilerplate_candidate
- `test_paragraph_default`: Regular prose text classified as paragraph
- `test_adjacent_bullets_separate`: Each bullet is its own segment, not merged
- `test_adjacent_paragraphs_merged`: Contiguous non-blank prose lines merge into one paragraph
- `test_offset_integrity`: For all segments, slicing text_clean by offsets reproduces segment text
- `test_no_overlapping_offsets`: No two segments have overlapping offset ranges
- `test_document_order`: Segments returned in ascending start_offset order
- `test_empty_input`: Empty string returns empty list
- `test_single_line`: Single line returns one segment
- `test_blank_lines_split_segments`: Blank lines create segment boundaries

### Integration/E2E Tests (if applicable)
- `test_segment_real_resume`: Segment a real resume text fixture, verify mix of headers, bullets, paragraphs, and contact_block present

## Files to Create/Modify
- `pipeline/segmenter.py` — Segment dataclass, segmenter function with rules-based classification and offset tracking (create)
