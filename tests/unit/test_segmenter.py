"""Tests for the deterministic text segmenter."""

from pipeline.segmenter import Segment, SegmentType, segment_text


# ---------------------------------------------------------------------------
# Bullet detection
# ---------------------------------------------------------------------------

def test_bullet_dash_detected():
    text = "- First item\n- Second item\n- Third item"
    segs = segment_text(text)
    assert len(segs) == 3
    for seg in segs:
        assert seg.segment_type == SegmentType.BULLET


def test_bullet_asterisk_detected():
    text = "* Build pipeline\n* Deploy service"
    segs = segment_text(text)
    assert len(segs) == 2
    for seg in segs:
        assert seg.segment_type == SegmentType.BULLET


def test_bullet_numbered_detected():
    text = "1. First step\n2. Second step"
    segs = segment_text(text)
    assert len(segs) == 2
    for seg in segs:
        assert seg.segment_type == SegmentType.BULLET


# ---------------------------------------------------------------------------
# Header detection
# ---------------------------------------------------------------------------

def test_header_all_caps():
    text = "WORK EXPERIENCE"
    segs = segment_text(text)
    assert len(segs) == 1
    assert segs[0].segment_type == SegmentType.HEADER


def test_header_common_titles():
    for title in ("Education", "Skills", "Summary"):
        segs = segment_text(title)
        assert len(segs) == 1, f"Failed for '{title}'"
        assert segs[0].segment_type == SegmentType.HEADER, f"Failed for '{title}'"


def test_header_length_limit():
    long_caps = "A" * 80
    segs = segment_text(long_caps)
    assert len(segs) == 1
    assert segs[0].segment_type != SegmentType.HEADER


# ---------------------------------------------------------------------------
# Contact block
# ---------------------------------------------------------------------------

def test_contact_block_email_phone():
    text = "john@example.com\n555-123-4567\nlinkedin.com/in/johndoe"
    segs = segment_text(text)
    assert len(segs) == 1
    assert segs[0].segment_type == SegmentType.CONTACT_BLOCK


# ---------------------------------------------------------------------------
# Signature
# ---------------------------------------------------------------------------

def test_signature_detected():
    text = "Best regards,\nJohn Doe"
    segs = segment_text(text)
    assert len(segs) == 1
    assert segs[0].segment_type == SegmentType.SIGNATURE


# ---------------------------------------------------------------------------
# Boilerplate candidate
# ---------------------------------------------------------------------------

def test_boilerplate_candidate():
    text = "References available upon request."
    segs = segment_text(text)
    assert len(segs) == 1
    assert segs[0].segment_type == SegmentType.BOILERPLATE_CANDIDATE


# ---------------------------------------------------------------------------
# Paragraph (default)
# ---------------------------------------------------------------------------

def test_paragraph_default():
    text = "Led a cross-functional team to deliver the Q3 product launch on time and under budget."
    segs = segment_text(text)
    assert len(segs) == 1
    assert segs[0].segment_type == SegmentType.PARAGRAPH


# ---------------------------------------------------------------------------
# Merging / splitting behavior
# ---------------------------------------------------------------------------

def test_adjacent_bullets_separate():
    text = "- Alpha\n- Beta\n- Gamma"
    segs = segment_text(text)
    assert len(segs) == 3
    assert all(s.segment_type == SegmentType.BULLET for s in segs)
    assert segs[0].text == "- Alpha"
    assert segs[1].text == "- Beta"
    assert segs[2].text == "- Gamma"


def test_adjacent_paragraphs_merged():
    text = "First line of prose.\nSecond line continues the thought.\nThird line wraps up."
    segs = segment_text(text)
    assert len(segs) == 1
    assert segs[0].segment_type == SegmentType.PARAGRAPH
    assert segs[0].text == text


# ---------------------------------------------------------------------------
# Offset integrity
# ---------------------------------------------------------------------------

def test_offset_integrity():
    text = (
        "EXPERIENCE\n\n"
        "- Led team of 5 engineers\n"
        "- Shipped product on time\n\n"
        "Regular paragraph text here.\n"
        "Continues on this line."
    )
    segs = segment_text(text)
    for seg in segs:
        assert text[seg.start_offset:seg.end_offset] == seg.text, (
            f"Offset mismatch for {seg.segment_type}: "
            f"expected {seg.text!r}, got {text[seg.start_offset:seg.end_offset]!r}"
        )


def test_no_overlapping_offsets():
    text = (
        "SKILLS\n\n"
        "- Python\n"
        "- JavaScript\n\n"
        "Some paragraph.\n\n"
        "References available upon request."
    )
    segs = segment_text(text)
    for i in range(len(segs) - 1):
        assert segs[i].end_offset <= segs[i + 1].start_offset, (
            f"Overlap: seg[{i}] ends at {segs[i].end_offset}, "
            f"seg[{i+1}] starts at {segs[i+1].start_offset}"
        )


def test_document_order():
    text = "HEADER\n\nParagraph one.\n\n- Bullet one\n- Bullet two"
    segs = segment_text(text)
    for i in range(len(segs) - 1):
        assert segs[i].start_offset < segs[i + 1].start_offset


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

def test_empty_input():
    assert segment_text("") == []


def test_single_line():
    text = "Just one line."
    segs = segment_text(text)
    assert len(segs) == 1
    assert segs[0].text == text
    assert segs[0].start_offset == 0
    assert segs[0].end_offset == len(text)


def test_blank_lines_split_segments():
    text = "First paragraph.\n\nSecond paragraph."
    segs = segment_text(text)
    assert len(segs) == 2
    assert segs[0].text == "First paragraph."
    assert segs[1].text == "Second paragraph."


# ---------------------------------------------------------------------------
# Integration: realistic resume
# ---------------------------------------------------------------------------

def test_segment_real_resume():
    resume = (
        "JOHN DOE\n"
        "john.doe@email.com\n"
        "555-867-5309\n"
        "linkedin.com/in/johndoe\n\n"
        "PROFESSIONAL SUMMARY\n\n"
        "Experienced software engineer with 10 years of expertise in\n"
        "building scalable distributed systems and leading engineering teams.\n\n"
        "WORK EXPERIENCE\n\n"
        "Senior Software Engineer, Acme Corp\n"
        "January 2020 - Present\n\n"
        "- Architected microservices platform serving 10M requests/day\n"
        "- Led migration from monolith to event-driven architecture\n"
        "- Mentored 4 junior engineers through onboarding program\n\n"
        "EDUCATION\n\n"
        "B.S. Computer Science, State University, 2014\n\n"
        "SKILLS\n\n"
        "- Python\n"
        "- Kubernetes\n"
        "- PostgreSQL\n\n"
        "References available upon request."
    )
    segs = segment_text(resume)

    types_found = {s.segment_type for s in segs}
    assert SegmentType.CONTACT_BLOCK in types_found
    assert SegmentType.HEADER in types_found
    assert SegmentType.BULLET in types_found
    assert SegmentType.PARAGRAPH in types_found
    assert SegmentType.BOILERPLATE_CANDIDATE in types_found

    # Offset integrity for all segments
    for seg in segs:
        assert resume[seg.start_offset:seg.end_offset] == seg.text

    # No overlaps
    for i in range(len(segs) - 1):
        assert segs[i].end_offset <= segs[i + 1].start_offset

    # Document order
    for i in range(len(segs) - 1):
        assert segs[i].start_offset < segs[i + 1].start_offset
