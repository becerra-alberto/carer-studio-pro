"""Deterministic text segmenter with type classification and offset tracking.

Splits normalized document text (text_clean) into typed segments with precise
character offsets. No LLM calls — purely rules-based classification using regex.

Segment types: bullet, paragraph, header, contact_block, signature, boilerplate_candidate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class SegmentType(StrEnum):
    """Segment type taxonomy matching the SQLite CHECK constraint."""

    BULLET = "bullet"
    PARAGRAPH = "paragraph"
    HEADER = "header"
    CONTACT_BLOCK = "contact_block"
    SIGNATURE = "signature"
    BOILERPLATE_CANDIDATE = "boilerplate_candidate"


@dataclass(frozen=True)
class Segment:
    """A classified text segment with offset tracking back to text_clean."""

    segment_type: SegmentType
    text: str
    start_offset: int
    end_offset: int


# ---------------------------------------------------------------------------
# Classification patterns
# ---------------------------------------------------------------------------

# Bullet: lines starting with -, *, +, numbered (1. / 1) / a) / a. ), or unicode bullets
_BULLET_RE = re.compile(
    r"^(?:"
    r"[-*+•◦▪▸►–—]\s"        # dash, asterisk, plus, unicode bullets
    r"|"
    r"\d+[.)]\s"              # numbered: 1. or 1)
    r"|"
    r"[a-zA-Z][.)]\s"         # lettered: a. or a)
    r")",
)

# Common resume/CV section headings (case-insensitive match)
_HEADER_TITLES = {
    "experience", "work experience", "professional experience",
    "education", "skills", "summary", "professional summary",
    "objective", "career objective", "certifications", "certificates",
    "awards", "honors", "publications", "projects", "volunteer",
    "volunteer experience", "languages", "interests", "references",
    "technical skills", "core competencies", "qualifications",
    "training", "affiliations", "professional affiliations",
    "accomplishments", "activities", "extracurricular activities",
}

_HEADER_MAX_LEN = 60

# Contact patterns
_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
_PHONE_RE = re.compile(
    r"(?:\+?\d{1,3}[-.\s]?)?"  # optional country code
    r"(?:\(?\d{2,4}\)?[-.\s]?)?"  # optional area code
    r"\d{3,4}[-.\s]?\d{3,4}"  # main number
)
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_LINKEDIN_RE = re.compile(r"linkedin\.com/in/\S+", re.IGNORECASE)

# Signature patterns
_SIGNATURE_PHRASES = re.compile(
    r"^(?:sincerely|best regards|regards|warm regards|kind regards|"
    r"yours truly|yours faithfully|respectfully|thank you|thanks|cheers"
    r")[\s,]*$",
    re.IGNORECASE,
)

# Boilerplate phrases
_BOILERPLATE_PHRASES = [
    "references available upon request",
    "references available on request",
    "equal opportunity employer",
    "authorized to work",
    "eligible to work",
    "willing to relocate",
    "open to relocation",
]


# ---------------------------------------------------------------------------
# Line-level classification
# ---------------------------------------------------------------------------

def _is_bullet(line: str) -> bool:
    return bool(_BULLET_RE.match(line))


def _is_header(line: str) -> bool:
    stripped = line.strip()
    if len(stripped) > _HEADER_MAX_LEN:
        return False
    if stripped.isupper() and len(stripped) >= 2:
        return True
    if stripped.lower().rstrip(":") in _HEADER_TITLES:
        return True
    return False


def _is_contact_line(line: str) -> bool:
    """Check if a line contains contact information."""
    return bool(
        _EMAIL_RE.search(line)
        or _PHONE_RE.search(line)
        or _URL_RE.search(line)
        or _LINKEDIN_RE.search(line)
    )


def _is_signature_line(line: str) -> bool:
    return bool(_SIGNATURE_PHRASES.match(line.strip()))


def _is_boilerplate(line: str) -> bool:
    lower = line.strip().lower().rstrip(".")
    return any(bp in lower for bp in _BOILERPLATE_PHRASES)


def _classify_line(line: str) -> SegmentType:
    """Classify a single non-blank line into a segment type."""
    if _is_bullet(line):
        return SegmentType.BULLET
    if _is_boilerplate(line):
        return SegmentType.BOILERPLATE_CANDIDATE
    if _is_signature_line(line):
        return SegmentType.SIGNATURE
    if _is_header(line):
        return SegmentType.HEADER
    if _is_contact_line(line):
        return SegmentType.CONTACT_BLOCK
    return SegmentType.PARAGRAPH


# ---------------------------------------------------------------------------
# Block grouping and merging
# ---------------------------------------------------------------------------

def _split_into_blocks(text: str) -> list[tuple[int, list[tuple[int, str]]]]:
    """Split text into blocks separated by blank lines.

    Returns a list of blocks where each block is:
        (block_start_offset, [(line_start_offset, line_text), ...])
    """
    blocks: list[tuple[int, list[tuple[int, str]]]] = []
    current_lines: list[tuple[int, str]] = []
    current_start = 0

    pos = 0
    for line in text.split("\n"):
        if line.strip():
            if not current_lines:
                current_start = pos
            current_lines.append((pos, line))
        else:
            if current_lines:
                blocks.append((current_start, current_lines))
                current_lines = []
        pos += len(line) + 1  # +1 for the newline

    if current_lines:
        blocks.append((current_start, current_lines))

    return blocks


def segment_text(text_clean: str) -> list[Segment]:
    """Segment text_clean into typed segments with offset tracking.

    Rules:
    - Blank lines act as segment boundaries.
    - Each bullet is its own segment (not merged with adjacent bullets).
    - Adjacent lines of the same non-bullet type within a block are merged.
    - Contact lines in a block are merged into a single contact_block.
    - Signature detection: lines following a signature phrase within the same
      block are included in the signature segment.

    Returns segments in document order with non-overlapping offsets.
    """
    if not text_clean:
        return []

    blocks = _split_into_blocks(text_clean)
    segments: list[Segment] = []

    for _block_start, block_lines in blocks:
        # Classify each line
        classified: list[tuple[int, str, SegmentType]] = []
        for offset, line in block_lines:
            line_type = _classify_line(line)
            classified.append((offset, line, line_type))

        # Check if this block is a contact block (2+ contact lines)
        contact_count = sum(1 for _, _, t in classified if t == SegmentType.CONTACT_BLOCK)
        if contact_count >= 2:
            # Merge entire block as contact_block
            start = classified[0][0]
            end = classified[-1][0] + len(classified[-1][1])
            merged_text = text_clean[start:end]
            segments.append(Segment(
                segment_type=SegmentType.CONTACT_BLOCK,
                text=merged_text,
                start_offset=start,
                end_offset=end,
            ))
            continue

        # Check for signature block: if any line is a signature phrase,
        # treat it and all following lines in the block as signature
        signature_start_idx = None
        for i, (_, _, line_type) in enumerate(classified):
            if line_type == SegmentType.SIGNATURE:
                signature_start_idx = i
                break

        if signature_start_idx is not None:
            # Lines before the signature phrase are processed normally
            pre_sig = classified[:signature_start_idx]
            sig_lines = classified[signature_start_idx:]

            # Process pre-signature lines
            _emit_segments(pre_sig, text_clean, segments)

            # Emit signature segment
            start = sig_lines[0][0]
            end = sig_lines[-1][0] + len(sig_lines[-1][1])
            segments.append(Segment(
                segment_type=SegmentType.SIGNATURE,
                text=text_clean[start:end],
                start_offset=start,
                end_offset=end,
            ))
            continue

        # Normal processing
        _emit_segments(classified, text_clean, segments)

    return segments


def _emit_segments(
    classified: list[tuple[int, str, SegmentType]],
    text_clean: str,
    segments: list[Segment],
) -> None:
    """Emit segments from classified lines, merging adjacent same-type non-bullet lines."""
    if not classified:
        return

    i = 0
    while i < len(classified):
        offset, line, line_type = classified[i]

        # Bullets are always individual segments
        if line_type == SegmentType.BULLET:
            segments.append(Segment(
                segment_type=SegmentType.BULLET,
                text=line,
                start_offset=offset,
                end_offset=offset + len(line),
            ))
            i += 1
            continue

        # Merge adjacent lines of the same type
        merge_start = offset
        merge_end = offset + len(line)
        j = i + 1
        while j < len(classified) and classified[j][2] == line_type and line_type != SegmentType.BULLET:
            merge_end = classified[j][0] + len(classified[j][1])
            j += 1

        segments.append(Segment(
            segment_type=line_type,
            text=text_clean[merge_start:merge_end],
            start_offset=merge_start,
            end_offset=merge_end,
        ))
        i = j
