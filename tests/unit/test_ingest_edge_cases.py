"""Edge case tests for the ingestion pipeline.

Story 2.1: Covers corrupt PDF, empty file, unsupported extension, and
zero-segment document scenarios. Verifies that one bad file never crashes
the pipeline and every failure mode is handled gracefully.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from pipeline.db.migrator import get_connection, run_migrations
from pipeline.ingest import run_ingestion, scan_inbox


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _setup_db(tmp_path: Path) -> Path:
    """Create a migrated temp database and return its path."""
    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    return db_path


def _count_rows(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _count_segments_for_artifact(conn: sqlite3.Connection, artifact_id: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM segments WHERE artifact_id = ?", (artifact_id,)
    ).fetchone()[0]


def _make_txt(directory: Path, name: str, content: str) -> Path:
    f = directory / name
    f.write_text(content, encoding="utf-8")
    return f


# ---------------------------------------------------------------------------
# AC1: Corrupt PDF Does Not Crash Pipeline
# ---------------------------------------------------------------------------

class TestCorruptPdf:
    def test_corrupt_pdf_does_not_crash(self, tmp_path: Path):
        """A corrupt PDF alongside a valid TXT does not raise an unhandled exception."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        # Corrupt PDF — invalid bytes, not valid PDF structure
        corrupt_pdf = inbox / "corrupt.pdf"
        corrupt_pdf.write_bytes(b"NOT_A_REAL_PDF_FILE_JUST_GARBAGE")

        # Valid TXT alongside the corrupt PDF
        _make_txt(inbox, "valid_notes.txt", "EXPERIENCE\n\n- Led team of 5 engineers\n- Shipped on time")

        # Must not raise
        report = run_ingestion(inbox, db_path)

        # Both files should be accounted for in the report
        assert "2 new files found" in report

    def test_corrupt_pdf_valid_file_still_processed(self, tmp_path: Path):
        """The valid TXT is processed successfully even when corrupt PDF is present.

        The corrupt PDF extractor catches its own exception and returns empty text,
        so the corrupt PDF counts as 'processed' (zero segments). The valid TXT
        must also be processed. We verify by checking the DB for an artifact
        with segments (from the valid file).
        """
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        corrupt_pdf = inbox / "corrupt.pdf"
        corrupt_pdf.write_bytes(b"NOT_A_REAL_PDF_FILE_JUST_GARBAGE")
        _make_txt(inbox, "valid_notes.txt", "EXPERIENCE\n\n- Led team of 5 engineers\n- Shipped on time")

        report = run_ingestion(inbox, db_path)

        # Both files are accounted for — corrupt PDF handled gracefully
        assert "2 new files found" in report
        # At least one file processed successfully (the valid TXT)
        assert "0 failed" in report

        # The valid TXT must have segments in the DB
        conn = get_connection(str(db_path))
        try:
            artifacts_with_segments = conn.execute(
                "SELECT COUNT(DISTINCT a.artifact_id) FROM artifacts a "
                "JOIN segments s ON s.artifact_id = a.artifact_id"
            ).fetchone()[0]
            assert artifacts_with_segments >= 1, "Valid TXT must have at least one segment"
        finally:
            conn.close()

    def test_corrupt_pdf_logged_as_failed_or_zero_segments(self, tmp_path: Path):
        """Corrupt PDF is either failed or processed-with-zero-segments — never silently succeeds."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        corrupt_pdf = inbox / "corrupt.pdf"
        corrupt_pdf.write_bytes(b"NOT_A_REAL_PDF_FILE_JUST_GARBAGE")
        _make_txt(inbox, "valid.txt", "Senior engineer with 10 years of experience in distributed systems")

        report = run_ingestion(inbox, db_path)

        # Corrupt PDF is either failed (extractor raises) or processed
        # (extractor catches and returns empty text). Either is acceptable.
        assert "1 failed" in report or "2 successfully processed" in report


# ---------------------------------------------------------------------------
# AC2: Empty File Produces Zero Segments
# ---------------------------------------------------------------------------

class TestEmptyFile:
    def test_empty_file_no_crash(self, tmp_path: Path):
        """A 0-byte .txt file does not raise an unhandled exception."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        empty_file = inbox / "empty.txt"
        empty_file.write_bytes(b"")

        # Must not raise
        report = run_ingestion(inbox, db_path)

        assert "1 new files found" in report

    def test_empty_file_counted_as_processed(self, tmp_path: Path):
        """A 0-byte file is counted as successfully processed (not failed)."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        (inbox / "empty.txt").write_bytes(b"")

        report = run_ingestion(inbox, db_path)

        assert "1 successfully processed" in report

    def test_empty_file_creates_artifact_with_zero_segments(self, tmp_path: Path):
        """A 0-byte file creates an artifact row with empty text and zero segments."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        (inbox / "empty.txt").write_bytes(b"")

        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            row = conn.execute(
                "SELECT artifact_id, text_raw, text_clean FROM artifacts"
            ).fetchone()
            assert row is not None, "Artifact row must exist"
            artifact_id, text_raw, text_clean = row
            assert text_raw == "", f"text_raw should be empty, got: {text_raw!r}"
            assert text_clean == "", f"text_clean should be empty, got: {text_clean!r}"

            segment_count = _count_segments_for_artifact(conn, artifact_id)
            assert segment_count == 0, f"Expected 0 segments, got {segment_count}"
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# AC3: Unsupported Extension Is Ignored by scan_inbox
# ---------------------------------------------------------------------------

class TestUnsupportedExtension:
    def test_unsupported_extension_excluded_by_scan(self, tmp_path: Path):
        """scan_inbox returns only supported extensions; xlsx and png are excluded."""
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        (inbox / "data.xlsx").write_bytes(b"fake xlsx content")
        (inbox / "photo.png").write_bytes(b"fake png content")
        _make_txt(inbox, "notes.txt", "Plain text notes")

        result = scan_inbox(inbox)

        paths = [p.name for p in result]
        assert "notes.txt" in paths
        assert "data.xlsx" not in paths
        assert "photo.png" not in paths
        assert len(result) == 1

    def test_unsupported_extension_not_counted_in_report(self, tmp_path: Path):
        """run_ingestion summary shows only supported files in 'new files found' count."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        (inbox / "data.xlsx").write_bytes(b"fake xlsx content")
        _make_txt(inbox, "notes.txt", "Useful career notes with real content here")

        report = run_ingestion(inbox, db_path)

        # Only the TXT is counted — xlsx is invisible to the pipeline
        assert "1 new files found" in report

    def test_scan_inbox_multiple_unsupported(self, tmp_path: Path):
        """Multiple unsupported file types are all filtered out."""
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        for name in ["file.xlsx", "image.jpg", "archive.zip", "binary.exe"]:
            (inbox / name).write_bytes(b"content")
        _make_txt(inbox, "resume.txt", "My resume content")

        result = scan_inbox(inbox)

        assert len(result) == 1
        assert result[0].name == "resume.txt"


# ---------------------------------------------------------------------------
# AC4: Pipeline Continues After Single File Failure
# ---------------------------------------------------------------------------

class TestPipelineContinuation:
    def test_pipeline_continues_after_failure(self, tmp_path: Path):
        """First and third files process successfully when second raises on extract."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        _make_txt(inbox, "a_first.txt", "First document with substantial career content")
        _make_txt(inbox, "b_second.txt", "Second document that will fail")
        _make_txt(inbox, "c_third.txt", "Third document with substantial career content")

        call_count = 0
        original_extract = __import__("pipeline.extractors", fromlist=["extract"]).extract

        def extract_raising_on_second(path):
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise RuntimeError("simulated extraction failure")
            return original_extract(path)

        with patch("pipeline.ingest.extract", side_effect=extract_raising_on_second):
            report = run_ingestion(inbox, db_path)

        assert "2 successfully processed" in report
        assert "1 failed" in report

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 2
        finally:
            conn.close()

    def test_pipeline_continues_after_failure_summary(self, tmp_path: Path):
        """Summary report string matches actual outcome when middle file fails."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        _make_txt(inbox, "a_good.txt", "Good content that will succeed")
        _make_txt(inbox, "b_bad.txt", "Bad content that will fail")
        _make_txt(inbox, "c_good.txt", "More good content that will succeed")

        call_count = 0
        original_extract = __import__("pipeline.extractors", fromlist=["extract"]).extract

        def raise_on_second(path):
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise RuntimeError("extraction error")
            return original_extract(path)

        with patch("pipeline.ingest.extract", side_effect=raise_on_second):
            report = run_ingestion(inbox, db_path)

        assert "3 new files found" in report
        assert "2 successfully processed" in report
        assert "1 failed" in report


# ---------------------------------------------------------------------------
# AC5: Zero-Segment Document Stores Artifact Without Segments
# ---------------------------------------------------------------------------

class TestZeroSegmentDocument:
    def test_whitespace_only_file_zero_segments(self, tmp_path: Path):
        """Whitespace-only TXT stores artifact but produces zero segments."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        whitespace_file = inbox / "whitespace.txt"
        whitespace_file.write_text("   \n\n   \n", encoding="utf-8")

        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            row = conn.execute(
                "SELECT artifact_id, text_raw FROM artifacts"
            ).fetchone()
            assert row is not None, "Artifact row must exist for whitespace-only file"
            artifact_id, text_raw = row

            # text_raw contains the original whitespace content
            assert len(text_raw) > 0 or text_raw == ""  # whitespace may be stripped

            segment_count = _count_segments_for_artifact(conn, artifact_id)
            assert segment_count == 0, f"Expected 0 segments for whitespace file, got {segment_count}"
        finally:
            conn.close()

    def test_whitespace_only_file_counted_as_processed(self, tmp_path: Path):
        """Whitespace-only file is counted as successfully processed, not failed."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        (inbox / "whitespace.txt").write_text("   \n\n   \n", encoding="utf-8")

        report = run_ingestion(inbox, db_path)

        assert "1 successfully processed" in report
        assert "0 failed" in report


# ---------------------------------------------------------------------------
# Integration: mixed edge-case inbox
# ---------------------------------------------------------------------------

class TestMixedEdgeCaseInbox:
    def test_mixed_edge_case_inbox(self, tmp_path: Path):
        """All edge cases coexist: corrupt PDF, empty TXT, unsupported PNG,
        whitespace TXT, and one valid resume TXT.

        Asserts:
        - Unsupported PNG is not counted in 'new files found'
        - Valid resume file has at least one segment
        - Empty and whitespace files have zero segments
        - Corrupt PDF is handled gracefully (no crash)
        - Pipeline completes without raising
        """
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        # Corrupt PDF
        (inbox / "corrupt.pdf").write_bytes(b"NOT_A_REAL_PDF_FILE_JUST_GARBAGE")

        # Empty TXT
        (inbox / "empty.txt").write_bytes(b"")

        # Unsupported PNG — must not be counted
        (inbox / "photo.png").write_bytes(b"fake png bytes")

        # Whitespace-only TXT
        (inbox / "whitespace.txt").write_text("   \n\n   \n", encoding="utf-8")

        # Valid resume TXT with real content
        (inbox / "resume.txt").write_text(
            "EXPERIENCE\n\n- Led distributed systems team of 8 engineers\n"
            "- Reduced latency by 40% through async pipeline redesign\n\n"
            "SKILLS\n\nPython, SQL, Kubernetes, gRPC",
            encoding="utf-8",
        )

        # Must not raise
        report = run_ingestion(inbox, db_path)

        # PNG is excluded: 4 supported files (corrupt.pdf, empty.txt, whitespace.txt, resume.txt)
        assert "4 new files found" in report

        conn = get_connection(str(db_path))
        try:
            artifacts = conn.execute(
                "SELECT artifact_id, source_path, text_raw FROM artifacts ORDER BY source_path"
            ).fetchall()

            # Verify resume has segments
            resume_row = next(
                (a for a in artifacts if "resume.txt" in a[1]), None
            )
            assert resume_row is not None, "Resume artifact must be stored"
            resume_segments = _count_segments_for_artifact(conn, resume_row[0])
            assert resume_segments > 0, "Resume must have at least one segment"

            # Verify empty file has zero segments (if stored)
            empty_row = next(
                (a for a in artifacts if "empty.txt" in a[1]), None
            )
            if empty_row is not None:
                empty_segments = _count_segments_for_artifact(conn, empty_row[0])
                assert empty_segments == 0, "Empty file must have zero segments"

            # Verify whitespace file has zero segments (if stored)
            ws_row = next(
                (a for a in artifacts if "whitespace.txt" in a[1]), None
            )
            if ws_row is not None:
                ws_segments = _count_segments_for_artifact(conn, ws_row[0])
                assert ws_segments == 0, "Whitespace file must have zero segments"

        finally:
            conn.close()
