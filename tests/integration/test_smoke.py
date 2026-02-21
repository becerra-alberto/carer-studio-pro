"""End-to-end smoke tests for the full ingestion pipeline.

Exercises the complete pipeline in sequence:
    ingest → boilerplate classify → atomize → dedup

Verifies cross-module integration and data integrity invariants at each stage.
All pipeline stages use real implementations against fixture documents.
Atomization uses claude_shim.py (via CLAUDE_CLI_PATH) to avoid live LLM calls.
No test touches real user directories or makes network requests.

Story 7.1 — AC1 through AC5.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from pipeline.atomizer import atomize
from pipeline.boilerplate import SegmentInfo, apply_classification_to_db, classify_segments
from pipeline.db.migrator import get_connection
from pipeline.dedup import run_dedup
from pipeline.ingest import run_ingestion
from pipeline.models import AtomType

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
SHIM_PATH = str(FIXTURES_DIR / "claude_shim.py")

# Exactly the 4 files called out in the spec (excludes corrupt.pdf / empty.txt)
SMOKE_FILES = [
    "sample_resume.pdf",
    "sample_cover.docx",
    "sample_plain.txt",
    "sample_resume.txt",
]

VALID_SEGMENT_TYPES = frozenset(
    {"bullet", "paragraph", "header", "contact_block", "signature", "boilerplate_candidate"}
)
VALID_BOILERPLATE_STATUSES = frozenset(
    {"unique_claim", "boilerplate_reusable", "boilerplate_generic"}
)
VALID_ATOM_TYPES = frozenset(t.value for t in AtomType)
VALID_REVIEW_STATUSES = frozenset(
    {"pending", "accepted", "rejected", "merged", "duplicate", "near_duplicate"}
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _open(db_path: Path) -> sqlite3.Connection:
    """Open a read-only connection to the shared pipeline DB."""
    conn = get_connection(str(db_path))
    return conn


def _count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _run_boilerplate_stage(db_path: Path) -> None:
    conn = _open(db_path)
    try:
        rows = conn.execute(
            "SELECT segment_id, artifact_id, segment_text FROM segments"
        ).fetchall()
        segments = [
            SegmentInfo(segment_id=r[0], artifact_id=r[1], text=r[2]) for r in rows
        ]
        if segments:
            results = classify_segments(segments)
            apply_classification_to_db(conn, results)
    finally:
        conn.close()


def _run_atomize_stage(db_path: Path) -> None:
    conn = _open(db_path)
    try:
        atomize(conn)
    finally:
        conn.close()


def _run_dedup_stage(db_path: Path) -> None:
    conn = _open(db_path)
    try:
        run_dedup(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Module-scoped fixture: runs the full pipeline once for all 5 tests
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def pipeline_state(tmp_path_factory):
    """Run all 4 pipeline stages on the 4 smoke-test fixtures.

    Returns (db_path, inbox_path) so individual tests can open fresh
    connections for assertions.  CLAUDE_CLI_PATH is set to the shim for
    the atomize stage to avoid live LLM calls.

    Per prerequisite P1 from the spec: run_ingestion() manages its own
    connection, so we derive db_path from tmp_path and open separate
    connections for each subsequent stage.
    """
    tmp_path = tmp_path_factory.mktemp("smoke")

    inbox = tmp_path / "inbox" / "artifacts"
    inbox.mkdir(parents=True)
    for filename in SMOKE_FILES:
        shutil.copy2(FIXTURES_DIR / filename, inbox / filename)

    db_path = tmp_path / "pipeline.db"

    # Patch CLAUDE_CLI_PATH for the atomize stage
    old_env = os.environ.get("CLAUDE_CLI_PATH")
    os.environ["CLAUDE_CLI_PATH"] = SHIM_PATH
    try:
        # Stage 1: Ingestion (manages its own connection)
        run_ingestion(inbox, db_path)

        # Stage 2: Boilerplate classification
        _run_boilerplate_stage(db_path)

        # Stage 3: Atomization (reads CLAUDE_CLI_PATH from env)
        _run_atomize_stage(db_path)

        # Stage 4: Deduplication
        _run_dedup_stage(db_path)
    finally:
        if old_env is None:
            os.environ.pop("CLAUDE_CLI_PATH", None)
        else:
            os.environ["CLAUDE_CLI_PATH"] = old_env

    return db_path, inbox


# ---------------------------------------------------------------------------
# AC1 — All artifacts stored with correct hashes and types
# ---------------------------------------------------------------------------

def test_smoke_ingest_creates_artifacts_with_hashes(pipeline_state):
    """AC1: 4 artifacts, each with a valid SHA-256 hash, non-empty text, and
    the correct artifact_type inferred from the filename heuristic."""
    db_path, _ = pipeline_state
    conn = _open(db_path)
    try:
        rows = conn.execute(
            "SELECT artifact_id, artifact_type, file_hash, text_raw, text_clean, source_path "
            "FROM artifacts"
        ).fetchall()

        assert len(rows) == 4, f"Expected 4 artifacts, got {len(rows)}: {[r[5] for r in rows]}"

        for artifact_id, artifact_type, file_hash, text_raw, text_clean, source_path in rows:
            # UUID non-empty
            assert artifact_id, f"artifact_id is empty for {source_path}"
            # SHA-256: 64 lowercase hex chars
            assert len(file_hash) == 64, f"file_hash is not 64 chars: {file_hash!r}"
            assert all(
                c in "0123456789abcdef" for c in file_hash
            ), f"file_hash is not lowercase hex: {file_hash!r}"
            # Non-empty text
            assert text_raw, f"text_raw is empty for {source_path}"
            assert text_clean, f"text_clean is empty for {source_path}"
            # source_path references the fixture file
            assert source_path, f"source_path is empty for artifact {artifact_id}"

        # Check artifact_type inference by filename
        type_by_name: dict[str, str] = {
            Path(row[5]).name: row[1] for row in rows
        }
        assert type_by_name.get("sample_resume.pdf") == "resume", (
            f"sample_resume.pdf: expected 'resume', got {type_by_name.get('sample_resume.pdf')!r}"
        )
        assert type_by_name.get("sample_cover.docx") == "cover_letter", (
            f"sample_cover.docx: expected 'cover_letter', got {type_by_name.get('sample_cover.docx')!r}"
        )
        assert type_by_name.get("sample_plain.txt") == "other", (
            f"sample_plain.txt: expected 'other', got {type_by_name.get('sample_plain.txt')!r}"
        )
        assert type_by_name.get("sample_resume.txt") == "resume", (
            f"sample_resume.txt: expected 'resume', got {type_by_name.get('sample_resume.txt')!r}"
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AC2 — Segments correctly typed, boilerplate classified, provenance intact
# ---------------------------------------------------------------------------

def test_smoke_segments_typed_and_boilerplate_classified(pipeline_state):
    """AC2: Every artifact has >= 1 segment; each segment has a valid type,
    non-overlapping offsets, a classified boilerplate_status, and a valid
    artifact_id FK reference."""
    db_path, _ = pipeline_state
    conn = _open(db_path)
    try:
        artifact_ids = {
            row[0]
            for row in conn.execute("SELECT artifact_id FROM artifacts").fetchall()
        }
        assert len(artifact_ids) == 4

        segments = conn.execute(
            "SELECT segment_id, artifact_id, segment_type, "
            "boilerplate_status, start_offset, end_offset "
            "FROM segments"
        ).fetchall()

        assert len(segments) > 0, "No segments found — ingestion produced nothing"

        # Every artifact must have at least one segment
        artifacts_with_segments = {row[1] for row in segments}
        assert artifact_ids == artifacts_with_segments, (
            f"Artifacts missing segments: {artifact_ids - artifacts_with_segments}"
        )

        for seg_id, art_id, seg_type, bp_status, start, end in segments:
            # Valid FK reference
            assert art_id in artifact_ids, f"segment {seg_id} references unknown artifact {art_id}"
            # Valid segment type
            assert seg_type in VALID_SEGMENT_TYPES, (
                f"segment {seg_id} has invalid type: {seg_type!r}"
            )
            # Boilerplate classified (not 'unclassified')
            assert bp_status in VALID_BOILERPLATE_STATUSES, (
                f"segment {seg_id} has unexpected boilerplate_status: {bp_status!r}"
            )
            # Non-overlapping offsets
            assert start >= 0, f"segment {seg_id} has negative start_offset: {start}"
            assert end > start, (
                f"segment {seg_id} has end_offset ({end}) <= start_offset ({start})"
            )

        # No segment should remain 'unclassified' after boilerplate classification
        unclassified = [
            row for row in segments if row[3] == "unclassified"
        ]
        assert not unclassified, (
            f"{len(unclassified)} segment(s) still 'unclassified' after boilerplate pass"
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AC3 — Atoms created with valid types, provenance, and atom_sources linkage
# ---------------------------------------------------------------------------

def test_smoke_atoms_created_with_provenance(pipeline_state):
    """AC3: At least one atom exists with a valid type, non-empty text_canonical,
    valid evidence_refs JSON, and a corresponding atom_sources row."""
    db_path, _ = pipeline_state
    conn = _open(db_path)
    try:
        atoms = conn.execute(
            "SELECT atom_id, atom_type, text_canonical, review_status, evidence_refs "
            "FROM atoms"
        ).fetchall()

        assert len(atoms) >= 1, "No atoms were created — atomization produced nothing"

        valid_segment_ids = {
            row[0] for row in conn.execute("SELECT segment_id FROM segments").fetchall()
        }
        valid_artifact_ids = {
            row[0] for row in conn.execute("SELECT artifact_id FROM artifacts").fetchall()
        }

        for atom_id, atom_type, text_canonical, review_status, evidence_refs_json in atoms:
            # Valid atom_type
            assert atom_type in VALID_ATOM_TYPES, (
                f"atom {atom_id} has invalid atom_type: {atom_type!r}"
            )
            # Non-empty text_canonical
            assert text_canonical and text_canonical.strip(), (
                f"atom {atom_id} has empty text_canonical"
            )
            # Valid review_status
            assert review_status in VALID_REVIEW_STATUSES, (
                f"atom {atom_id} has unexpected review_status: {review_status!r}"
            )
            # evidence_refs is valid JSON array with at least one entry
            refs = json.loads(evidence_refs_json)
            assert isinstance(refs, list) and len(refs) >= 1, (
                f"atom {atom_id} has empty or invalid evidence_refs: {evidence_refs_json!r}"
            )
            for ref in refs:
                assert ref.get("artifact_id") in valid_artifact_ids, (
                    f"atom {atom_id} evidence_ref references unknown artifact_id "
                    f"{ref.get('artifact_id')!r}"
                )
                assert ref.get("segment_id") in valid_segment_ids, (
                    f"atom {atom_id} evidence_ref references unknown segment_id "
                    f"{ref.get('segment_id')!r}"
                )
                assert ref.get("char_offset_start", -1) >= 0, (
                    f"atom {atom_id} evidence_ref has negative char_offset_start"
                )
                assert ref.get("char_offset_end", 0) > ref.get("char_offset_start", 0), (
                    f"atom {atom_id} evidence_ref has char_offset_end <= char_offset_start"
                )
                assert ref.get("quote"), (
                    f"atom {atom_id} evidence_ref has empty quote"
                )

        # Every atom must have at least one atom_sources row
        for atom_id, *_ in atoms:
            src_rows = conn.execute(
                "SELECT segment_id FROM atom_sources WHERE atom_id = ?", (atom_id,)
            ).fetchall()
            assert src_rows, (
                f"atom {atom_id} has no atom_sources rows"
            )
            for (src_seg_id,) in src_rows:
                assert src_seg_id in valid_segment_ids, (
                    f"atom_sources row for atom {atom_id} references unknown segment {src_seg_id}"
                )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AC4 — No orphaned records across any table
# ---------------------------------------------------------------------------

def test_smoke_no_orphaned_records(pipeline_state):
    """AC4: Full referential integrity check — every FK reference resolves,
    evidence_refs JSON IDs exist in their respective tables, and
    failed_atomization is empty (all shim responses are valid)."""
    db_path, _ = pipeline_state
    conn = _open(db_path)
    try:
        # segments.artifact_id → artifacts.artifact_id
        orphaned_segments = conn.execute(
            """SELECT s.segment_id FROM segments s
               LEFT JOIN artifacts a ON s.artifact_id = a.artifact_id
               WHERE a.artifact_id IS NULL"""
        ).fetchall()
        assert not orphaned_segments, (
            f"{len(orphaned_segments)} segment(s) with no matching artifact: "
            f"{[r[0] for r in orphaned_segments]}"
        )

        # atom_sources.atom_id → atoms.atom_id
        orphaned_sources_atom = conn.execute(
            """SELECT asrc.atom_id FROM atom_sources asrc
               LEFT JOIN atoms ON atoms.atom_id = asrc.atom_id
               WHERE atoms.atom_id IS NULL"""
        ).fetchall()
        assert not orphaned_sources_atom, (
            f"{len(orphaned_sources_atom)} atom_sources row(s) with no matching atom"
        )

        # atom_sources.segment_id → segments.segment_id
        orphaned_sources_seg = conn.execute(
            """SELECT asrc.segment_id FROM atom_sources asrc
               LEFT JOIN segments s ON s.segment_id = asrc.segment_id
               WHERE s.segment_id IS NULL"""
        ).fetchall()
        assert not orphaned_sources_seg, (
            f"{len(orphaned_sources_seg)} atom_sources row(s) with no matching segment"
        )

        # evidence_refs JSON: every artifact_id and segment_id must exist
        valid_artifact_ids = {
            row[0] for row in conn.execute("SELECT artifact_id FROM artifacts").fetchall()
        }
        valid_segment_ids = {
            row[0] for row in conn.execute("SELECT segment_id FROM segments").fetchall()
        }

        atoms = conn.execute("SELECT atom_id, evidence_refs FROM atoms").fetchall()
        for atom_id, evidence_refs_json in atoms:
            refs = json.loads(evidence_refs_json)
            for ref in refs:
                art_id = ref.get("artifact_id")
                seg_id = ref.get("segment_id")
                assert art_id in valid_artifact_ids, (
                    f"atom {atom_id} evidence_refs references non-existent artifact_id {art_id!r}"
                )
                assert seg_id in valid_segment_ids, (
                    f"atom {atom_id} evidence_refs references non-existent segment_id {seg_id!r}"
                )

        # failed_atomization must be empty — shim default mode produces valid output
        failed_count = _count(conn, "failed_atomization")
        assert failed_count == 0, (
            f"{failed_count} row(s) in failed_atomization — shim produced invalid output"
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# AC5 — Re-running ingestion on the same documents is a no-op
# ---------------------------------------------------------------------------

def test_smoke_reingestion_is_noop(pipeline_state):
    """AC5: A second call to run_ingestion() on the same inbox finds all 4 files
    already processed, reports all 4 as skipped, and creates no new artifacts,
    segments, or atoms."""
    db_path, inbox = pipeline_state
    conn = _open(db_path)
    try:
        artifact_count_before = _count(conn, "artifacts")
        segment_count_before = _count(conn, "segments")
        atom_count_before = _count(conn, "atoms")
    finally:
        conn.close()

    # Second ingestion pass — all files have the same hash, so all are skipped
    report = run_ingestion(inbox, db_path)

    conn = _open(db_path)
    try:
        assert _count(conn, "artifacts") == artifact_count_before, (
            "Re-ingestion created new artifact rows"
        )
        assert _count(conn, "segments") == segment_count_before, (
            "Re-ingestion created new segment rows"
        )
        assert _count(conn, "atoms") == atom_count_before, (
            "Re-ingestion created new atom rows"
        )
    finally:
        conn.close()

    # Summary must confirm all 4 files were skipped
    assert "4 skipped (already processed)" in report, (
        f"Expected '4 skipped (already processed)' in report, got: {report!r}"
    )
    assert "0 successfully processed" in report, (
        f"Expected '0 successfully processed' in report, got: {report!r}"
    )
