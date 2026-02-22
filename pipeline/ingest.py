"""Ingestion pipeline: scan inbox, hash, extract, normalize, segment, store.

Orchestrates the full document ingestion flow:
1. Scan inbox for supported files (.pdf, .docx, .txt, .md)
2. SHA-256 hash each file for dedup
3. Skip files whose hash already exists in the artifacts table
4. Extract text via the extractor factory
5. Normalize text_raw into text_clean
6. Store artifact + segments in a single transaction per file
7. Report summary counts
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pipeline.extractors import SUPPORTED_EXTENSIONS, extract
from pipeline.segmenter import segment_text

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Full pipeline orchestrator
# ---------------------------------------------------------------------------

def run_full_pipeline(
    inbox_path: Path,
    db_path: Path,
) -> str:
    """Run the full pipeline: ingest → boilerplate → atomize → dedup.

    Returns a combined summary report string.
    """
    from pipeline.atomizer import atomize
    from pipeline.boilerplate import SegmentInfo, apply_classification_to_db, classify_segments
    from pipeline.db.migrator import get_connection
    from pipeline.dedup import run_dedup

    # Stage 1: Ingestion (manages its own connection)
    ingest_report = run_ingestion(inbox_path, db_path)
    logger.info("Ingestion: %s", ingest_report)

    # Stage 2: Boilerplate classification
    conn = get_connection(str(db_path))
    try:
        rows = conn.execute(
            "SELECT segment_id, artifact_id, segment_text FROM segments"
        ).fetchall()
        segments = [
            SegmentInfo(segment_id=r[0], artifact_id=r[1], text=r[2]) for r in rows
        ]
        bp_count = 0
        if segments:
            results = classify_segments(segments)
            apply_classification_to_db(conn, results)
            bp_count = len(results)
        logger.info("Boilerplate: classified %d segments", bp_count)
    finally:
        conn.close()

    # Stage 3: Atomization
    conn = get_connection(str(db_path))
    try:
        atom_stats = atomize(conn)
        logger.info("Atomization: %s", atom_stats)
    finally:
        conn.close()

    # Stage 4: Deduplication
    conn = get_connection(str(db_path))
    try:
        dedup_stats = run_dedup(conn)
        logger.info("Dedup: %s", dedup_stats)
    finally:
        conn.close()

    # Build combined report
    atoms_created = atom_stats.get("atoms_created", 0)
    segments_processed = atom_stats.get("segments_processed", 0)
    exact_dupes = dedup_stats.get("exact_duplicates", 0)
    near_dupes = dedup_stats.get("near_duplicates", 0)

    report = (
        f"Ingestion: {ingest_report}\n"
        f"Boilerplate: {bp_count} segments classified\n"
        f"Atomization: {atoms_created} atoms from {segments_processed} segments\n"
        f"Dedup: {exact_dupes} exact duplicates, {near_dupes} near-duplicates"
    )
    return report


# ---------------------------------------------------------------------------
# Text normalization
# ---------------------------------------------------------------------------

# Unicode bullets/dashes → ASCII equivalents
_UNICODE_BULLET_MAP: list[tuple[str, str]] = [
    ("\u2022", "- "),   # •
    ("\u25e6", "- "),   # ◦
    ("\u25aa", "- "),   # ▪
    ("\u25b8", "- "),   # ▸
    ("\u25ba", "- "),   # ►
    ("\u2013", "-"),    # –  en-dash
    ("\u2014", "-"),    # —  em-dash
    ("\u2015", "-"),    # ―  horizontal bar
    ("\u2219", "- "),   # ∙  bullet operator
    ("\u00b7", "- "),   # ·  middle dot
]


def _replace_unicode_bullets(text: str) -> str:
    for uc, repl in _UNICODE_BULLET_MAP:
        text = text.replace(uc, repl)
    return text


def _normalize_whitespace(text: str) -> str:
    """Collapse runs of spaces/tabs to single space, normalize line endings to \\n."""
    # Normalize line endings first
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Collapse horizontal whitespace (spaces and tabs) within each line
    lines = text.split("\n")
    lines = [re.sub(r"[ \t]+", " ", line) for line in lines]
    return "\n".join(lines)


def _strip_repeated_headers(text: str) -> str:
    r"""Detect and strip repeated header/footer text across page boundaries.

    Pages are delimited by ``\f`` (form-feed). A line that appears identically
    at the same position (first or last non-blank line) in 2+ pages is considered
    a repeated header or footer and removed from every page.
    """
    if "\f" not in text:
        return text

    pages = text.split("\f")
    if len(pages) < 2:
        return text

    # Extract first and last non-blank lines from each page
    def _first_line(page: str) -> str | None:
        for line in page.split("\n"):
            stripped = line.strip()
            if stripped:
                return stripped
        return None

    def _last_line(page: str) -> str | None:
        for line in reversed(page.split("\n")):
            stripped = line.strip()
            if stripped:
                return stripped
        return None

    # Count occurrences of first-line and last-line across pages
    first_lines: dict[str, int] = {}
    last_lines: dict[str, int] = {}
    for page in pages:
        fl = _first_line(page)
        ll = _last_line(page)
        if fl:
            first_lines[fl] = first_lines.get(fl, 0) + 1
        if ll:
            last_lines[ll] = last_lines.get(ll, 0) + 1

    # Lines repeated in 2+ pages are headers/footers
    repeated_headers = {line for line, count in first_lines.items() if count >= 2}
    repeated_footers = {line for line, count in last_lines.items() if count >= 2}

    cleaned_pages = []
    for page in pages:
        page_lines = page.split("\n")
        result_lines = []
        for line in page_lines:
            stripped = line.strip()
            if stripped in repeated_headers or stripped in repeated_footers:
                continue
            result_lines.append(line)
        cleaned_pages.append("\n".join(result_lines))

    # Rejoin without form-feeds (they are page artifacts, not content)
    return "\n".join(cleaned_pages)


def normalize_text(text_raw: str) -> str:
    """Apply full normalization pipeline: unicode → whitespace → repeated headers."""
    text = _replace_unicode_bullets(text_raw)
    text = _normalize_whitespace(text)
    text = _strip_repeated_headers(text)
    # Final cleanup: strip leading/trailing whitespace, collapse excessive blank lines
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# File hashing
# ---------------------------------------------------------------------------

def compute_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _hash_exists(conn: sqlite3.Connection, file_hash: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM artifacts WHERE file_hash = ?", (file_hash,)
    ).fetchone()
    return row is not None


def _store_artifact_and_segments(
    conn: sqlite3.Connection,
    *,
    file_path: Path,
    file_hash: str,
    file_type: str,
    text_raw: str,
    text_clean: str,
    parse_meta: dict,
) -> str:
    """Insert artifact and its segments inside the caller's transaction.

    Returns the generated artifact_id.
    """
    artifact_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    conn.execute(
        """INSERT INTO artifacts
           (artifact_id, artifact_type, source_path, imported_at,
            text_raw, text_clean, parse_meta, file_hash)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            artifact_id,
            file_type,
            str(file_path),
            now,
            text_raw,
            text_clean,
            json.dumps(parse_meta),
            file_hash,
        ),
    )

    segments = segment_text(text_clean)
    for seg in segments:
        segment_id = str(uuid.uuid4())
        conn.execute(
            """INSERT INTO segments
               (segment_id, artifact_id, segment_text, segment_type,
                start_offset, end_offset)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                segment_id,
                artifact_id,
                seg.text,
                seg.segment_type.value,
                seg.start_offset,
                seg.end_offset,
            ),
        )

    return artifact_id


# ---------------------------------------------------------------------------
# Inbox scanning
# ---------------------------------------------------------------------------

def scan_inbox(inbox_path: Path) -> list[Path]:
    """Return supported files in the inbox directory, sorted by name."""
    if not inbox_path.is_dir():
        logger.warning("Inbox directory does not exist: %s", inbox_path)
        return []
    files = [
        f for f in sorted(inbox_path.iterdir())
        if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    return files


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

def _infer_artifact_type(file_path: Path) -> str:
    """Infer artifact_type from filename heuristics. Defaults to 'other'."""
    name = file_path.stem.lower()
    if "resume" in name or "cv" in name:
        return "resume"
    if "cover" in name:
        return "cover_letter"
    if "perf" in name or "review" in name:
        return "perf_review"
    return "other"


def run_ingestion(
    inbox_path: Path,
    db_path: Path,
) -> str:
    """Run the full ingestion pipeline. Returns a summary report string."""
    from pipeline.db.migrator import get_connection, run_migrations

    # Ensure DB and schema are ready
    db_path.parent.mkdir(parents=True, exist_ok=True)
    run_migrations(str(db_path))

    conn = get_connection(str(db_path))

    try:
        files = scan_inbox(inbox_path)
        total = len(files)
        skipped = 0
        processed = 0
        failed = 0

        for file_path in files:
            file_hash = compute_sha256(file_path)

            if _hash_exists(conn, file_hash):
                skipped += 1
                logger.info("Skipped (already processed): %s", file_path.name)
                continue

            try:
                text_raw, parse_meta = extract(file_path)
                text_clean = normalize_text(text_raw)
                artifact_type = _infer_artifact_type(file_path)

                _store_artifact_and_segments(
                    conn,
                    file_path=file_path,
                    file_hash=file_hash,
                    file_type=artifact_type,
                    text_raw=text_raw,
                    text_clean=text_clean,
                    parse_meta=parse_meta,
                )
                conn.commit()
                processed += 1
                logger.info("Processed: %s", file_path.name)

            except Exception:
                conn.rollback()
                failed += 1
                logger.exception("Failed to process: %s", file_path.name)

        report = (
            f"{total} new files found, {skipped} skipped (already processed), "
            f"{processed} successfully processed, {failed} failed"
        )
        return report
    finally:
        conn.close()
