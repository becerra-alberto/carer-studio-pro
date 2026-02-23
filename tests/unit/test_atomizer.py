"""Tests for the atomization orchestrator (pipeline/atomizer.py)."""

import json
import sqlite3
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from pipeline.atomizer import (
    ATOMIZABLE_SEGMENT_TYPES,
    SKIP_BOILERPLATE,
    atomize,
    _fetch_segments,
    _store_atom,
    _store_failure,
)
from pipeline.db.migrator import get_connection, run_migrations
from pipeline.llm import LLMInvocationError, LLMParseError
from pipeline.models import AtomCandidate, AtomizerOutput, EvidenceRef

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


# ---- Helpers ----

def _uuid() -> str:
    return str(uuid.uuid4())


def _make_artifact(conn: sqlite3.Connection, artifact_id: str | None = None) -> str:
    aid = artifact_id or _uuid()
    conn.execute(
        """INSERT INTO artifacts (artifact_id, artifact_type, source_path,
           imported_at, text_raw, text_clean, file_hash)
           VALUES (?, 'resume', '/test/resume.pdf', '2026-01-01T00:00:00Z',
                   'raw text', 'clean text', ?)""",
        (aid, _uuid()),
    )
    conn.commit()
    return aid


def _make_segment(
    conn: sqlite3.Connection,
    artifact_id: str,
    segment_id: str | None = None,
    segment_type: str = "bullet",
    boilerplate_status: str = "unique_claim",
    segment_text: str = "Led migration of 3 services to Kubernetes, reducing deploy time by 40%",
) -> str:
    sid = segment_id or _uuid()
    conn.execute(
        """INSERT INTO segments (segment_id, artifact_id, segment_text,
           segment_type, boilerplate_status, start_offset, end_offset)
           VALUES (?, ?, ?, ?, ?, 0, ?)""",
        (sid, artifact_id, segment_text, segment_type, boilerplate_status, len(segment_text)),
    )
    conn.commit()
    return sid


def _valid_llm_response(segment_id: str, artifact_id: str) -> dict:
    """Return a valid AtomizerOutput dict for testing."""
    return {
        "segment_id": segment_id,
        "candidates": [
            {
                "text_canonical": "Led migration of 3 services to Kubernetes, reducing deploy time by 40%",
                "atom_type": "achievement",
                "confidence": 0.92,
                "domain_tags": ["cloud", "infrastructure"],
                "tool_tags": ["kubernetes", "docker"],
                "strength_score": 0.85,
                "evidence_refs": [
                    {
                        "artifact_id": artifact_id,
                        "segment_id": segment_id,
                        "char_offset_start": 0,
                        "char_offset_end": 72,
                        "quote": "Led migration of 3 services to Kubernetes, reducing deploy time by 40%",
                    }
                ],
            }
        ],
    }


def _empty_fields_response(segment_id: str, artifact_id: str) -> dict:
    """Return structurally valid JSON with empty strings for required fields."""
    return {
        "segment_id": segment_id,
        "candidates": [
            {
                "text_canonical": "",
                "atom_type": "achievement",
                "confidence": 0.5,
                "domain_tags": [],
                "tool_tags": [],
                "evidence_refs": [
                    {
                        "artifact_id": artifact_id,
                        "segment_id": segment_id,
                        "char_offset_start": 0,
                        "char_offset_end": 10,
                        "quote": "",
                    }
                ],
            }
        ],
    }


def _zero_atoms_response(segment_id: str) -> dict:
    """Return a valid AtomizerOutput with zero candidates."""
    return {
        "segment_id": segment_id,
        "candidates": [],
    }


def _invalid_schema_response(segment_id: str) -> dict:
    """Return JSON that parses but fails Pydantic validation (missing atom_type)."""
    return {
        "segment_id": segment_id,
        "candidates": [
            {
                "text_canonical": "Something",
                # atom_type missing
                "confidence": 0.5,
                "evidence_refs": [
                    {
                        "artifact_id": "art-001",
                        "segment_id": segment_id,
                        "char_offset_start": 0,
                        "char_offset_end": 9,
                        "quote": "Something",
                    }
                ],
            }
        ],
    }


# ---- Fixtures ----

@pytest.fixture
def tmp_db(tmp_path):
    return str(tmp_path / "test.db")


@pytest.fixture
def migrated_db(tmp_db):
    run_migrations(tmp_db, MIGRATIONS_DIR)
    return tmp_db


@pytest.fixture
def db_conn(migrated_db):
    conn = get_connection(migrated_db)
    yield conn
    conn.close()


# ---- Unit Tests ----

class TestAtomizerValidOutput:
    def test_atomizer_valid_output_stores_atom(self, db_conn):
        """Valid schema-conformant output creates pending atom record."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        llm_response = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=llm_response):
            stats = atomize(db_conn)

        assert stats["atoms_created"] == 1
        assert stats["failures"] == 0

        row = db_conn.execute(
            "SELECT atom_type, text_canonical, review_status FROM atoms"
        ).fetchone()
        assert row is not None
        assert row[0] == "achievement"
        assert "migration" in row[1]
        assert row[2] == "pending"

    def test_atomizer_atom_has_evidence_refs(self, db_conn):
        """Stored atom links back to source segment and artifact."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        llm_response = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=llm_response):
            atomize(db_conn)

        # Check atom_sources join table
        row = db_conn.execute(
            "SELECT segment_id, artifact_id, quote FROM atom_sources"
        ).fetchone()
        assert row is not None
        assert row[0] == seg_id
        assert row[1] == art_id
        assert "migration" in row[2]

        # Check evidence_refs JSON on atom
        atom_row = db_conn.execute(
            "SELECT evidence_refs FROM atoms"
        ).fetchone()
        refs = json.loads(atom_row[0])
        assert len(refs) == 1
        assert refs[0]["segment_id"] == seg_id
        assert refs[0]["artifact_id"] == art_id


class TestAtomizerFailures:
    def test_atomizer_invalid_schema_quarantined(self, db_conn):
        """Missing required field triggers failed_atomization entry."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        bad_response = _invalid_schema_response(seg_id)

        with patch("pipeline.atomizer.invoke", return_value=bad_response):
            stats = atomize(db_conn)

        assert stats["failures"] == 1
        assert stats["atoms_created"] == 0

        row = db_conn.execute(
            "SELECT segment_id, raw_output, schema_error FROM failed_atomization"
        ).fetchone()
        assert row is not None
        assert row[0] == seg_id
        assert "atom_type" in row[2].lower() or "field required" in row[2].lower()

    def test_atomizer_no_atom_on_failure(self, db_conn):
        """Failed validation creates zero atom records."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        bad_response = _invalid_schema_response(seg_id)

        with patch("pipeline.atomizer.invoke", return_value=bad_response):
            atomize(db_conn)

        count = db_conn.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
        assert count == 0

    def test_atomizer_continues_after_failure(self, db_conn):
        """One failed segment does not block subsequent segments."""
        art_id = _make_artifact(db_conn)
        seg1 = _make_segment(db_conn, art_id, segment_text="Bad segment text")
        seg2 = _make_segment(db_conn, art_id, segment_text="Good segment text")

        bad_resp = _invalid_schema_response(seg1)
        good_resp = _valid_llm_response(seg2, art_id)

        def mock_invoke(prompt_name, variables, **kwargs):
            if variables["segment_id"] == seg1:
                return bad_resp
            return good_resp

        with patch("pipeline.atomizer.invoke", side_effect=mock_invoke):
            stats = atomize(db_conn)

        assert stats["atoms_created"] == 1
        assert stats["failures"] == 1
        assert stats["segments_processed"] == 2

    def test_atomizer_handles_parse_error(self, db_conn):
        """LLMParseError is caught and quarantined."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)

        with patch("pipeline.atomizer.invoke", side_effect=LLMParseError("Not JSON")):
            stats = atomize(db_conn)

        assert stats["failures"] == 1
        assert stats["atoms_created"] == 0

        row = db_conn.execute(
            "SELECT schema_error FROM failed_atomization"
        ).fetchone()
        assert row is not None
        assert "Not JSON" in row[0]

    def test_atomizer_handles_invocation_error(self, db_conn):
        """LLMInvocationError is caught and quarantined."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)

        with patch("pipeline.atomizer.invoke", side_effect=LLMInvocationError("exit 1")):
            stats = atomize(db_conn)

        assert stats["failures"] == 1
        row = db_conn.execute(
            "SELECT schema_error FROM failed_atomization"
        ).fetchone()
        assert "exit 1" in row[0]


class TestSegmentFiltering:
    def test_atomizer_skips_boilerplate_segments(self, db_conn):
        """Segments typed as boilerplate_generic are not sent to LLM."""
        art_id = _make_artifact(db_conn)
        _make_segment(db_conn, art_id, boilerplate_status="boilerplate_generic")

        with patch("pipeline.atomizer.invoke") as mock_invoke:
            stats = atomize(db_conn)
            mock_invoke.assert_not_called()

        assert stats["segments_processed"] == 0

    def test_atomizer_skips_header_segments(self, db_conn):
        """Header segments are not eligible for atomization."""
        art_id = _make_artifact(db_conn)
        _make_segment(db_conn, art_id, segment_type="header")

        with patch("pipeline.atomizer.invoke") as mock_invoke:
            stats = atomize(db_conn)
            mock_invoke.assert_not_called()

    def test_atomizer_processes_unique_claim_bullet(self, db_conn):
        """Bullet segments with unique_claim status are processed."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(
            db_conn, art_id,
            segment_type="bullet",
            boilerplate_status="unique_claim",
        )
        resp = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            stats = atomize(db_conn)

        assert stats["segments_processed"] == 1

    def test_atomizer_processes_paragraph_unclassified(self, db_conn):
        """Paragraph segments with unclassified status are processed."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(
            db_conn, art_id,
            segment_type="paragraph",
            boilerplate_status="unclassified",
        )
        resp = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            stats = atomize(db_conn)

        assert stats["segments_processed"] == 1


# ---- Integration Tests ----

class TestAtomizerIntegration:
    def test_atomize_bullet_segment_end_to_end(self, db_conn):
        """Create a real bullet segment, run atomizer with mocked LLM returning
        valid JSON, verify atom in DB with correct evidence_refs."""
        art_id = _make_artifact(db_conn)
        seg_text = "Led migration of 3 services to Kubernetes, reducing deploy time by 40%"
        seg_id = _make_segment(db_conn, art_id, segment_text=seg_text)

        resp = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            stats = atomize(db_conn)

        assert stats["atoms_created"] == 1
        assert stats["failures"] == 0

        # Verify atom record
        atom = db_conn.execute(
            "SELECT atom_id, atom_type, text_canonical, review_status FROM atoms"
        ).fetchone()
        assert atom is not None
        assert atom[1] == "achievement"
        assert atom[3] == "pending"

        # Verify atom_sources link
        source = db_conn.execute(
            "SELECT segment_id, artifact_id, start_offset, end_offset, quote FROM atom_sources WHERE atom_id = ?",
            (atom[0],),
        ).fetchone()
        assert source is not None
        assert source[0] == seg_id
        assert source[1] == art_id
        assert source[2] == 0
        assert source[3] == 72

    def test_atomize_with_mixed_results(self, db_conn):
        """3 segments: 1 valid, 1 invalid schema, 1 non-JSON.
        Verify 1 atom + 2 failed_atomization entries."""
        art_id = _make_artifact(db_conn)
        seg1 = _make_segment(db_conn, art_id, segment_text="Good segment")
        seg2 = _make_segment(db_conn, art_id, segment_text="Bad schema segment")
        seg3 = _make_segment(db_conn, art_id, segment_text="Non-JSON segment")

        valid_resp = _valid_llm_response(seg1, art_id)
        invalid_resp = _invalid_schema_response(seg2)

        call_count = 0

        def mock_invoke(prompt_name, variables, **kwargs):
            nonlocal call_count
            call_count += 1
            sid = variables["segment_id"]
            if sid == seg1:
                return valid_resp
            elif sid == seg2:
                return invalid_resp
            else:
                raise LLMParseError("Not valid JSON")

        with patch("pipeline.atomizer.invoke", side_effect=mock_invoke):
            stats = atomize(db_conn)

        assert stats["atoms_created"] == 1
        assert stats["failures"] == 2
        assert stats["segments_processed"] == 3

        atom_count = db_conn.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
        assert atom_count == 1

        fail_count = db_conn.execute("SELECT COUNT(*) FROM failed_atomization").fetchone()[0]
        assert fail_count == 2

    def test_failed_atomization_queryable(self, db_conn):
        """Failed entries can be queried by segment_id for retry/debugging."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        bad_resp = _invalid_schema_response(seg_id)

        with patch("pipeline.atomizer.invoke", return_value=bad_resp):
            atomize(db_conn)

        rows = db_conn.execute(
            "SELECT segment_id, raw_output, schema_error, prompt_file, prompt_version, failed_at "
            "FROM failed_atomization WHERE segment_id = ?",
            (seg_id,),
        ).fetchall()
        assert len(rows) == 1
        row = rows[0]
        assert row[0] == seg_id
        assert row[1]  # raw_output not empty
        assert row[2]  # schema_error not empty
        assert row[3]  # prompt_file not empty
        assert row[4]  # prompt_version not empty
        assert row[5]  # failed_at not empty


# ---- Spec-required tests (Story 5.3 AC) ----

class TestSpecAC1ValidOutput:
    """AC1: Valid LLM Output Produces Correct Atom with Evidence Refs."""

    def test_atomizer_valid_response_writes_atom(self, db_conn):
        """Process segment with valid shim response, query atoms table,
        assert one row with expected atom_type and text_canonical."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        resp = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            stats = atomize(db_conn)

        assert stats["atoms_created"] == 1
        row = db_conn.execute(
            "SELECT atom_type, text_canonical FROM atoms"
        ).fetchone()
        assert row is not None
        assert row[0] == "achievement"
        assert row[1] == "Led migration of 3 services to Kubernetes, reducing deploy time by 40%"

    def test_atomizer_valid_response_writes_evidence_refs(self, db_conn):
        """Assert evidence_refs JSON contains artifact_id, segment_id,
        start_offset, end_offset, and non-empty quote."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        resp = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            atomize(db_conn)

        atom_row = db_conn.execute("SELECT evidence_refs FROM atoms").fetchone()
        refs = json.loads(atom_row[0])
        assert len(refs) == 1
        ref = refs[0]
        assert ref["artifact_id"] == art_id
        assert ref["segment_id"] == seg_id
        assert ref["char_offset_start"] == 0
        assert ref["char_offset_end"] == 72
        assert len(ref["quote"]) > 0

    def test_atomizer_valid_response_writes_atom_sources(self, db_conn):
        """Query atom_sources table, assert one row linking the atom to its
        source segment with correct offsets and quote."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        resp = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            atomize(db_conn)

        row = db_conn.execute(
            "SELECT atom_id, segment_id, artifact_id, start_offset, end_offset, quote "
            "FROM atom_sources"
        ).fetchone()
        assert row is not None
        assert row[1] == seg_id
        assert row[2] == art_id
        assert row[3] == 0
        assert row[4] == 72
        assert "migration" in row[5]

        # Verify the atom_id in atom_sources matches the atoms table
        atom_id = db_conn.execute("SELECT atom_id FROM atoms").fetchone()[0]
        assert row[0] == atom_id

    def test_atomizer_valid_response_sets_pending_review(self, db_conn):
        """Assert new atom has review_status='pending'."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        resp = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            atomize(db_conn)

        status = db_conn.execute(
            "SELECT review_status FROM atoms"
        ).fetchone()[0]
        assert status == "pending"

    def test_atomizer_zero_atoms_response_is_valid(self, db_conn):
        """Shim returns {"atoms": []}, assert no atom row written and no error logged."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        resp = _zero_atoms_response(seg_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            stats = atomize(db_conn)

        assert stats["atoms_created"] == 0
        assert stats["failures"] == 0
        assert stats["segments_processed"] == 1

        atom_count = db_conn.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
        assert atom_count == 0

        fail_count = db_conn.execute("SELECT COUNT(*) FROM failed_atomization").fetchone()[0]
        assert fail_count == 0


class TestSpecAC2MalformedJSON:
    """AC2: Malformed JSON Triggers Fail-Closed — No DB Write."""

    def test_atomizer_malformed_json_no_db_write(self, db_conn):
        """Trigger malformed JSON (LLMParseError), assert atoms table has zero rows."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)

        with patch("pipeline.atomizer.invoke", side_effect=LLMParseError("Not valid JSON: {broken")):
            stats = atomize(db_conn)

        assert stats["failures"] == 1
        atom_count = db_conn.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
        assert atom_count == 0
        source_count = db_conn.execute("SELECT COUNT(*) FROM atom_sources").fetchone()[0]
        assert source_count == 0

    def test_atomizer_malformed_json_logs_failure(self, db_conn):
        """Assert failed_atomization queue contains an entry with the raw LLM output."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)

        with patch("pipeline.atomizer.invoke", side_effect=LLMParseError("Not valid JSON: {broken")):
            atomize(db_conn)

        row = db_conn.execute(
            "SELECT segment_id, raw_output, schema_error FROM failed_atomization"
        ).fetchone()
        assert row is not None
        assert row[0] == seg_id
        assert "Not valid JSON" in row[2]


class TestSpecAC3EmptyFields:
    """AC3: Empty Required Fields Trigger Validation Failure."""

    def test_atomizer_empty_fields_no_db_write(self, db_conn):
        """Trigger empty fields, assert atoms table has zero rows."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        resp = _empty_fields_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            stats = atomize(db_conn)

        assert stats["failures"] == 1
        assert stats["atoms_created"] == 0

        atom_count = db_conn.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
        assert atom_count == 0

    def test_atomizer_empty_fields_logs_schema_error(self, db_conn):
        """Assert failure log mentions the specific empty required field."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        resp = _empty_fields_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            atomize(db_conn)

        row = db_conn.execute(
            "SELECT schema_error FROM failed_atomization"
        ).fetchone()
        assert row is not None
        error_text = row[0].lower()
        # Empty text_canonical or empty quote should trigger validation error
        assert "text_canonical" in error_text or "quote" in error_text or "empty" in error_text or "min_length" in error_text


class TestSpecContinuation:
    """AC2 continuation: processing continues to the next segment."""

    def test_atomizer_continues_after_failure(self, db_conn):
        """Process two segments: first triggers malformed JSON, second is valid.
        Assert one atom exists and one failure is logged."""
        art_id = _make_artifact(db_conn)
        seg1 = _make_segment(db_conn, art_id, segment_text="First segment text")
        seg2 = _make_segment(db_conn, art_id, segment_text="Second segment text")

        good_resp = _valid_llm_response(seg2, art_id)

        def mock_invoke(prompt_name, variables, **kwargs):
            if variables["segment_id"] == seg1:
                raise LLMParseError("Not valid JSON")
            return good_resp

        with patch("pipeline.atomizer.invoke", side_effect=mock_invoke):
            stats = atomize(db_conn)

        assert stats["atoms_created"] == 1
        assert stats["failures"] == 1
        assert stats["segments_processed"] == 2

        atom_count = db_conn.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
        assert atom_count == 1

        fail_count = db_conn.execute("SELECT COUNT(*) FROM failed_atomization").fetchone()[0]
        assert fail_count == 1


class TestAtomizerIdempotency:
    """Atomizer skips segments that already have atoms (via atom_sources anti-join)."""

    def test_fetch_segments_skips_already_atomized(self, db_conn):
        """A segment with an existing atom_sources entry is not returned by _fetch_segments."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)

        # Simulate an already-atomized segment by inserting into atoms + atom_sources
        atom_id = _uuid()
        now = "2026-01-01T00:00:00Z"
        db_conn.execute(
            """INSERT INTO atoms (atom_id, atom_type, text_canonical, domain_tags,
               tool_tags, strength_score, evidence_refs, review_status, created_at, updated_at)
               VALUES (?, 'achievement', 'some text', '[]', '[]', 0.8, '[]', 'pending', ?, ?)""",
            (atom_id, now, now),
        )
        db_conn.execute(
            """INSERT INTO atom_sources (atom_id, segment_id, artifact_id,
               start_offset, end_offset, quote)
               VALUES (?, ?, ?, 0, 10, 'some text')""",
            (atom_id, seg_id, art_id),
        )
        db_conn.commit()

        segments = _fetch_segments(db_conn)
        assert len(segments) == 0

    def test_atomize_idempotent_skips_existing(self, db_conn):
        """Running atomize() twice on the same segment does not create duplicate atoms."""
        art_id = _make_artifact(db_conn)
        seg_id = _make_segment(db_conn, art_id)
        resp = _valid_llm_response(seg_id, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp):
            stats1 = atomize(db_conn)

        assert stats1["atoms_created"] == 1

        # Second run — segment should be skipped
        with patch("pipeline.atomizer.invoke") as mock_invoke:
            stats2 = atomize(db_conn)
            mock_invoke.assert_not_called()

        assert stats2["segments_processed"] == 0
        assert stats2["atoms_created"] == 0

        # Still exactly 1 atom in DB
        count = db_conn.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
        assert count == 1

    def test_new_segments_still_processed(self, db_conn):
        """After atomizing seg1, adding seg2 and re-running processes only seg2."""
        art_id = _make_artifact(db_conn)
        seg1 = _make_segment(db_conn, art_id, segment_text="First segment with enough text")
        resp1 = _valid_llm_response(seg1, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp1):
            atomize(db_conn)

        # Add a new segment
        seg2 = _make_segment(db_conn, art_id, segment_text="Second segment with different text")
        resp2 = _valid_llm_response(seg2, art_id)

        with patch("pipeline.atomizer.invoke", return_value=resp2) as mock_invoke:
            stats = atomize(db_conn)

        assert stats["segments_processed"] == 1
        assert stats["atoms_created"] == 1
        # invoke called exactly once (for seg2 only)
        assert mock_invoke.call_count == 1

        total_atoms = db_conn.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
        assert total_atoms == 2
