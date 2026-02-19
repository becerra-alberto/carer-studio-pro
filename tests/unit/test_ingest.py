"""Tests for pipeline.ingest — hashing, normalization, orchestration, CLI."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from pipeline.db.migrator import get_connection, run_migrations
from pipeline.ingest import (
    compute_sha256,
    normalize_text,
    run_ingestion,
    scan_inbox,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _setup_db(tmp_path: Path) -> Path:
    """Create a migrated temp database and return its path."""
    db_path = tmp_path / "test.db"
    run_migrations(str(db_path))
    return db_path


def _make_txt(directory: Path, name: str, content: str) -> Path:
    f = directory / name
    f.write_text(content, encoding="utf-8")
    return f


def _make_pdf(directory: Path, name: str, text: str) -> Path:
    """Create a simple single-page PDF with extractable text."""
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    path = directory / name
    c = canvas.Canvas(str(path), pagesize=letter)
    y = 750
    for line in text.split("\n"):
        c.drawString(72, y, line)
        y -= 14
    c.save()
    return path


def _make_docx(directory: Path, name: str, paragraphs: list[str]) -> Path:
    """Create a DOCX with given paragraphs."""
    from docx import Document

    path = directory / name
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    doc.save(str(path))
    return path


def _count_rows(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ---------------------------------------------------------------------------
# Unit: SHA-256 hash
# ---------------------------------------------------------------------------

class TestSHA256:
    def test_sha256_hash_computation(self, tmp_path: Path):
        """Known file content produces expected hash."""
        f = tmp_path / "hello.txt"
        content = b"hello world"
        f.write_bytes(content)
        expected = hashlib.sha256(content).hexdigest()
        assert compute_sha256(f) == expected

    def test_sha256_different_content_different_hash(self, tmp_path: Path):
        f1 = tmp_path / "a.txt"
        f2 = tmp_path / "b.txt"
        f1.write_bytes(b"aaa")
        f2.write_bytes(b"bbb")
        assert compute_sha256(f1) != compute_sha256(f2)


# ---------------------------------------------------------------------------
# Unit: Hash-based skip
# ---------------------------------------------------------------------------

class TestHashSkip:
    def test_skip_existing_hash(self, tmp_path: Path):
        """File with existing hash in DB is not re-extracted."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        _make_txt(inbox, "doc.txt", "some content")

        # First run: processes the file
        report1 = run_ingestion(inbox, db_path)
        assert "1 successfully processed" in report1

        # Second run: skips the same file
        report2 = run_ingestion(inbox, db_path)
        assert "1 skipped (already processed)" in report2
        assert "0 successfully processed" in report2

    def test_hash_skip_existing_file(self, tmp_path: Path):
        """AC1: File with existing hash is skipped, no new rows inserted."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "doc.txt", "some content")

        run_ingestion(inbox, db_path)
        conn = get_connection(str(db_path))
        try:
            count_before = _count_rows(conn, "artifacts")
            seg_before = _count_rows(conn, "segments")
        finally:
            conn.close()

        # Second run — same file
        run_ingestion(inbox, db_path)
        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == count_before
            assert _count_rows(conn, "segments") == seg_before
        finally:
            conn.close()

    def test_hash_skip_logs_message(self, tmp_path: Path, caplog):
        """AC1: Log contains 'already processed' when file is skipped."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "doc.txt", "some content")

        run_ingestion(inbox, db_path)

        import logging
        with caplog.at_level(logging.INFO, logger="pipeline.ingest"):
            run_ingestion(inbox, db_path)

        assert any("already processed" in rec.message.lower() for rec in caplog.records)

    def test_hash_skip_new_file_processed(self, tmp_path: Path):
        """AC2: One already-processed file and one new file — only new file ingested."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "existing.txt", "already here")

        run_ingestion(inbox, db_path)

        # Add a new file
        _make_txt(inbox, "new_file.txt", "brand new content")

        report = run_ingestion(inbox, db_path)
        assert "1 skipped (already processed)" in report
        assert "1 successfully processed" in report

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 2
        finally:
            conn.close()

    def test_hash_computed_correctly(self, tmp_path: Path):
        """SHA-256 stored in DB matches manual computation of the file."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        f = _make_txt(inbox, "resume.txt", "Senior engineer at ACME Corp")

        expected_hash = compute_sha256(f)

        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            stored_hash = conn.execute(
                "SELECT file_hash FROM artifacts"
            ).fetchone()[0]
            assert stored_hash == expected_hash
        finally:
            conn.close()

    def test_hash_skip_modified_file_reprocessed(self, tmp_path: Path):
        """Modified file (different hash) is re-ingested as new artifact."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        f = _make_txt(inbox, "doc.txt", "original content")

        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 1
        finally:
            conn.close()

        # Modify the file content (different hash)
        f.write_text("modified content entirely different", encoding="utf-8")

        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 2
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Unit: Text normalization
# ---------------------------------------------------------------------------

class TestNormalization:
    def test_normalize_unicode_bullets(self):
        """Unicode bullet \u2022 replaced with '- ', en-dash \u2013 with '-'."""
        text = "\u2022 First item\n\u2013 Second"
        result = normalize_text(text)
        assert "\u2022" not in result
        assert "\u2013" not in result
        assert "- First item" in result
        assert "- Second" in result

    def test_normalize_whitespace(self):
        """Multiple spaces/tabs collapsed, line endings unified to \\n."""
        text = "hello   world\t\there\r\nnext line\rthird"
        result = normalize_text(text)
        assert "  " not in result
        assert "\t" not in result
        assert "\r" not in result
        assert "hello world here" in result
        assert "next line\nthird" in result

    def test_strip_repeated_headers(self):
        """Text with identical header on 3 pages has headers removed in text_clean."""
        pages = [
            "ACME Corp Resume\nExperience at Company A",
            "ACME Corp Resume\nExperience at Company B",
            "ACME Corp Resume\nExperience at Company C",
        ]
        text = "\f".join(pages)
        result = normalize_text(text)
        assert "ACME Corp Resume" not in result
        assert "Experience at Company A" in result
        assert "Experience at Company B" in result
        assert "Experience at Company C" in result

    def test_normalize_preserves_single_spaces(self):
        text = "hello world"
        assert normalize_text(text) == "hello world"

    def test_normalize_collapses_excessive_blank_lines(self):
        text = "line1\n\n\n\n\nline2"
        result = normalize_text(text)
        assert result == "line1\n\nline2"


# ---------------------------------------------------------------------------
# Unit: Artifact record fields
# ---------------------------------------------------------------------------

class TestArtifactRecord:
    def test_artifact_record_fields(self, tmp_path: Path):
        """Stored artifact has all required fields."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "resume.txt", "Senior engineer at ACME Corp")

        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            row = conn.execute(
                "SELECT artifact_id, artifact_type, source_path, imported_at, "
                "text_raw, text_clean, parse_meta, file_hash FROM artifacts"
            ).fetchone()
            assert row is not None
            artifact_id, artifact_type, source_path, imported_at, text_raw, text_clean, parse_meta, file_hash = row
            assert artifact_id  # non-empty UUID
            assert artifact_type == "resume"  # filename heuristic
            assert "resume.txt" in source_path
            assert imported_at  # non-empty timestamp
            assert text_raw  # non-empty
            assert text_clean  # non-empty
            assert json.loads(parse_meta) is not None  # valid JSON
            assert len(file_hash) == 64  # SHA-256 hex
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Unit: Segments stored with artifact_id
# ---------------------------------------------------------------------------

class TestSegmentStorage:
    def test_segments_stored_with_artifact_id(self, tmp_path: Path):
        """Segments reference correct artifact_id."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "doc.txt", "EXPERIENCE\n\n- Led team of 5\n- Shipped product")

        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            artifact_id = conn.execute(
                "SELECT artifact_id FROM artifacts"
            ).fetchone()[0]
            segments = conn.execute(
                "SELECT artifact_id, segment_text, segment_type FROM segments"
            ).fetchall()
            assert len(segments) >= 1
            for seg_artifact_id, _text, _type in segments:
                assert seg_artifact_id == artifact_id
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Unit: Transaction rollback on error
# ---------------------------------------------------------------------------

class TestTransactionSafety:
    def test_transaction_rollback_on_error(self, tmp_path: Path):
        """Simulated segmenter error leaves no partial records."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "bad.txt", "Some content that will fail")

        with patch("pipeline.ingest.segment_text", side_effect=RuntimeError("boom")):
            report = run_ingestion(inbox, db_path)

        assert "1 failed" in report

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 0
            assert _count_rows(conn, "segments") == 0
        finally:
            conn.close()

    def test_transaction_rollback_on_artifact_error(self, tmp_path: Path):
        """Monkeypatch segment insertion to raise, assert artifacts table unchanged."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "bad.txt", "Content that will fail during segmentation")

        with patch("pipeline.ingest.segment_text", side_effect=RuntimeError("boom")):
            run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 0
        finally:
            conn.close()

    def test_transaction_rollback_on_segment_error(self, tmp_path: Path):
        """Artifact INSERT succeeds but segment insert raises — both tables unchanged."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "bad.txt", "Content that will fail during segmentation")

        with patch("pipeline.ingest.segment_text", side_effect=RuntimeError("segment boom")):
            run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 0
            assert _count_rows(conn, "segments") == 0
        finally:
            conn.close()

    def test_transaction_rollback_preserves_existing_data(self, tmp_path: Path):
        """Pre-populated artifact survives a failed ingest of a new file."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        # Successfully ingest one file first
        _make_txt(inbox, "good.txt", "Good content")
        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 1
            existing_id = conn.execute("SELECT artifact_id FROM artifacts").fetchone()[0]
        finally:
            conn.close()

        # Add a new file that will fail
        _make_txt(inbox, "new_bad.txt", "Will fail")
        with patch("pipeline.ingest.segment_text", side_effect=RuntimeError("boom")):
            run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            # Existing artifact is untouched
            assert _count_rows(conn, "artifacts") == 1
            surviving_id = conn.execute("SELECT artifact_id FROM artifacts").fetchone()[0]
            assert surviving_id == existing_id
        finally:
            conn.close()

    def test_transaction_success_commits_all(self, tmp_path: Path):
        """Successful ingest commits both artifact and segments."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "doc.txt", "EXPERIENCE\n\n- Led team of 5\n- Shipped product")

        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 1
            assert _count_rows(conn, "segments") >= 1
            # Verify segments reference the correct artifact
            artifact_id = conn.execute("SELECT artifact_id FROM artifacts").fetchone()[0]
            seg_artifact_ids = [
                row[0] for row in conn.execute("SELECT artifact_id FROM segments").fetchall()
            ]
            assert all(aid == artifact_id for aid in seg_artifact_ids)
        finally:
            conn.close()

    def test_processing_continues_after_failure(self, tmp_path: Path):
        """Failed file does not block subsequent files."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "a_good.txt", "Good content here")
        _make_txt(inbox, "b_bad.txt", "Bad content")
        _make_txt(inbox, "c_good.txt", "More good content")

        call_count = 0
        original_segment_text = __import__("pipeline.segmenter", fromlist=["segment_text"]).segment_text

        def failing_on_second(text):
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise RuntimeError("segmentation failed")
            return original_segment_text(text)

        with patch("pipeline.ingest.segment_text", side_effect=failing_on_second):
            report = run_ingestion(inbox, db_path)

        assert "1 failed" in report
        assert "2 successfully processed" in report

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 2
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Unit: Summary report counts
# ---------------------------------------------------------------------------

class TestSummaryReport:
    def test_summary_report_counts(self, tmp_path: Path):
        """Report string matches actual skip/process/fail counts."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        _make_txt(inbox, "a.txt", "content a")
        _make_txt(inbox, "b.txt", "content b")
        _make_txt(inbox, "c.txt", "content c")

        # First run: all new
        report = run_ingestion(inbox, db_path)
        assert report == "3 new files found, 0 skipped (already processed), 3 successfully processed, 0 failed"

        # Second run: all skipped
        report2 = run_ingestion(inbox, db_path)
        assert report2 == "3 new files found, 3 skipped (already processed), 0 successfully processed, 0 failed"


# ---------------------------------------------------------------------------
# Integration: end-to-end
# ---------------------------------------------------------------------------

class TestEndToEnd:
    def test_ingest_end_to_end(self, tmp_path: Path):
        """Place 3 fixture files in a temp inbox, run ingest, verify DB."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        _make_txt(inbox, "notes.txt", "EXPERIENCE\n\n- Led migration project\n- Reduced costs by 30%")
        _make_txt(inbox, "skills.md", "SKILLS\n\nPython, SQL, Docker")
        _make_txt(inbox, "summary.txt", "Senior engineer with 10 years experience")

        report = run_ingestion(inbox, db_path)
        assert "3 successfully processed" in report

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 3
            assert _count_rows(conn, "segments") > 0
        finally:
            conn.close()

    def test_ingest_idempotent(self, tmp_path: Path):
        """Run ingest twice on same files, verify no duplicates on second run."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "doc.txt", "Some career content")

        run_ingestion(inbox, db_path)
        run_ingestion(inbox, db_path)

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 1
        finally:
            conn.close()

    def test_ingest_mixed_formats(self, tmp_path: Path):
        """Inbox with one PDF, one DOCX, one TXT — all processed."""
        db_path = _setup_db(tmp_path)
        inbox = tmp_path / "inbox"
        inbox.mkdir()

        _make_txt(inbox, "notes.txt", "Plain text notes")
        _make_pdf(inbox, "resume.pdf", "Senior Engineer\nACME Corp")
        _make_docx(inbox, "cover.docx", ["Dear Hiring Manager", "I am writing to apply."])

        report = run_ingestion(inbox, db_path)
        assert "3 successfully processed" in report

        conn = get_connection(str(db_path))
        try:
            assert _count_rows(conn, "artifacts") == 3
            types = {
                row[0]
                for row in conn.execute("SELECT artifact_type FROM artifacts").fetchall()
            }
            assert "resume" in types
            assert "cover_letter" in types
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# CLI: --help flag
# ---------------------------------------------------------------------------

class TestCLI:
    def test_help_flag(self):
        """ingest_artifacts --help exits 0 and prints usage text."""
        from pipeline.cli import ingest_artifacts

        with pytest.raises(SystemExit) as exc_info:
            ingest_artifacts(["--help"])
        assert exc_info.value.code == 0

    def test_cli_runs_with_custom_paths(self, tmp_path: Path, capsys):
        """CLI accepts --db and --inbox flags."""
        from pipeline.cli import ingest_artifacts

        db_path = tmp_path / "test.db"
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        _make_txt(inbox, "doc.txt", "Hello world")

        ingest_artifacts(["--db", str(db_path), "--inbox", str(inbox)])
        captured = capsys.readouterr()
        assert "1 successfully processed" in captured.out
