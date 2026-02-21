"""Tests for review_atoms CLI — simulated stdin for all interactive actions.

Validates accept, edit, reject, confidential, merge, skip, and resume behaviors
by calling run_review() with io.StringIO objects in place of sys.stdin/sys.stdout.
"""

from __future__ import annotations

import io
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from pipeline.review import (
    _ensure_review_meta,
    _get_last_reviewed_id,
    run_review,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


def _setup_db() -> sqlite3.Connection:
    """Create an in-memory DB with schema applied."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    for sql_file in sorted(MIGRATIONS_DIR.iterdir()):
        if sql_file.suffix == ".sql":
            conn.executescript(sql_file.read_text())
            conn.execute("PRAGMA foreign_keys = ON")
    _ensure_review_meta(conn)
    return conn


def _insert_artifact(conn: sqlite3.Connection) -> str:
    aid = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO artifacts (artifact_id, artifact_type, source_path, imported_at,
           text_raw, text_clean, parse_meta, file_hash)
           VALUES (?, 'resume', '/tmp/test_resume.pdf', ?, 'raw text', 'clean text', '{}', ?)""",
        (aid, now, str(uuid.uuid4())),
    )
    conn.commit()
    return aid


def _insert_segment(conn: sqlite3.Connection, artifact_id: str) -> str:
    sid = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO segments (segment_id, artifact_id, segment_text, segment_type,
           start_offset, end_offset)
           VALUES (?, ?, 'Sample segment text', 'bullet', 0, 20)""",
        (sid, artifact_id),
    )
    conn.commit()
    return sid


def _insert_atom(
    conn: sqlite3.Connection,
    artifact_id: str,
    segment_id: str,
    *,
    atom_id: str | None = None,
    text_canonical: str = "Sample atom text",
    atom_type: str = "leadership",
    suggested_merge_target: str | None = None,
    evidence_refs: list | None = None,
) -> str:
    aid = atom_id or str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    refs = evidence_refs or [
        {
            "artifact_id": artifact_id,
            "segment_id": segment_id,
            "char_offset_start": 0,
            "char_offset_end": 20,
            "quote": "Sample atom text",
        }
    ]
    conn.execute(
        """INSERT INTO atoms (atom_id, atom_type, text_canonical, domain_tags, tool_tags,
           strength_score, evidence_refs, review_status, confidential, suggested_merge_target,
           created_at, updated_at)
           VALUES (?, ?, ?, '["engineering"]', '["python"]', 0.85, ?, 'pending', 0, ?, ?, ?)""",
        (aid, atom_type, text_canonical, json.dumps(refs), suggested_merge_target, now, now),
    )
    conn.execute(
        """INSERT INTO atom_sources (atom_id, segment_id, artifact_id, start_offset, end_offset, quote)
           VALUES (?, ?, ?, 0, 20, 'Sample atom text')""",
        (aid, segment_id, artifact_id),
    )
    conn.commit()
    return aid


def _create_atom(conn: sqlite3.Connection, **kwargs) -> tuple[str, str, str]:
    """Create artifact -> segment -> atom chain. Returns (artifact_id, segment_id, atom_id)."""
    artifact_id = _insert_artifact(conn)
    segment_id = _insert_segment(conn, artifact_id)
    atom_id = _insert_atom(conn, artifact_id, segment_id, **kwargs)
    return artifact_id, segment_id, atom_id


def _get_atom_status(conn: sqlite3.Connection, atom_id: str) -> tuple:
    row = conn.execute(
        "SELECT review_status, text_canonical, confidential FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    return row


# ---------------------------------------------------------------------------
# AC1: Queue order
# ---------------------------------------------------------------------------


def test_atoms_presented_in_rowid_order():
    """Seeds 3 pending atoms, skips all, asserts IDs appear in rowid (insertion) order."""
    conn = _setup_db()
    _, _, atom1 = _create_atom(conn, text_canonical="First atom")
    _, _, atom2 = _create_atom(conn, text_canonical="Second atom")
    _, _, atom3 = _create_atom(conn, text_canonical="Third atom")

    inp = io.StringIO("s\ns\ns\n")
    out = io.StringIO()
    run_review(conn, input_fn=inp, output_fn=out)

    output = out.getvalue()

    # All three atoms must appear in the output
    assert "First atom" in output
    assert "Second atom" in output
    assert "Third atom" in output

    # Verify insertion order: First atom appears before Second, Second before Third
    pos1 = output.index("First atom")
    pos2 = output.index("Second atom")
    pos3 = output.index("Third atom")
    assert pos1 < pos2 < pos3


# ---------------------------------------------------------------------------
# AC2: Accept
# ---------------------------------------------------------------------------


def test_accept_sets_review_status_accepted():
    """Seeds 1 pending atom, accepts it, asserts review_status='accepted'."""
    conn = _setup_db()
    _, _, atom_id = _create_atom(conn)

    inp = io.StringIO("a\n")
    out = io.StringIO()
    run_review(conn, input_fn=inp, output_fn=out)

    row = _get_atom_status(conn, atom_id)
    assert row[0] == "accepted"


# ---------------------------------------------------------------------------
# AC3: Edit
# ---------------------------------------------------------------------------


def test_edit_updates_text_and_accepts():
    """Seeds 1 pending atom with known text, edits it, asserts new text and accepted status."""
    conn = _setup_db()
    _, _, atom_id = _create_atom(conn, text_canonical="Original text")

    inp = io.StringIO("e\nNew canonical text\n")
    out = io.StringIO()
    run_review(conn, input_fn=inp, output_fn=out)

    row = _get_atom_status(conn, atom_id)
    assert row[1] == "New canonical text"
    assert row[0] == "accepted"


# ---------------------------------------------------------------------------
# AC4: Reject, confidential, skip
# ---------------------------------------------------------------------------


def test_reject_sets_review_status_rejected():
    """Seeds 1 pending atom, rejects it, asserts review_status='rejected'."""
    conn = _setup_db()
    _, _, atom_id = _create_atom(conn)

    inp = io.StringIO("r\n")
    out = io.StringIO()
    run_review(conn, input_fn=inp, output_fn=out)

    row = _get_atom_status(conn, atom_id)
    assert row[0] == "rejected"


def test_confidential_sets_flag_and_accepts():
    """Seeds 1 pending atom, marks confidential, asserts accepted and confidential=1."""
    conn = _setup_db()
    _, _, atom_id = _create_atom(conn)

    inp = io.StringIO("c\n")
    out = io.StringIO()
    run_review(conn, input_fn=inp, output_fn=out)

    row = conn.execute(
        "SELECT review_status, confidential FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()
    assert row[0] == "accepted"
    assert row[1] == 1


def test_skip_leaves_status_unchanged():
    """Seeds 1 pending atom, skips it, asserts review_status remains 'pending'."""
    conn = _setup_db()
    _, _, atom_id = _create_atom(conn)

    inp = io.StringIO("s\n")
    out = io.StringIO()
    run_review(conn, input_fn=inp, output_fn=out)

    row = _get_atom_status(conn, atom_id)
    assert row[0] == "pending"


def test_reject_confidential_skip_sequence():
    """Seeds 3 atoms, applies r/c/s in order, asserts correct per-atom state."""
    conn = _setup_db()
    _, _, atom1 = _create_atom(conn, text_canonical="Atom one")
    _, _, atom2 = _create_atom(conn, text_canonical="Atom two")
    _, _, atom3 = _create_atom(conn, text_canonical="Atom three")

    inp = io.StringIO("r\nc\ns\n")
    out = io.StringIO()
    run_review(conn, input_fn=inp, output_fn=out)

    row1 = conn.execute(
        "SELECT review_status, confidential FROM atoms WHERE atom_id = ?", (atom1,)
    ).fetchone()
    row2 = conn.execute(
        "SELECT review_status, confidential FROM atoms WHERE atom_id = ?", (atom2,)
    ).fetchone()
    row3 = conn.execute(
        "SELECT review_status, confidential FROM atoms WHERE atom_id = ?", (atom3,)
    ).fetchone()

    assert row1[0] == "rejected"
    assert row2[0] == "accepted"
    assert row2[1] == 1
    assert row3[0] == "pending"


# ---------------------------------------------------------------------------
# AC5: Merge
# ---------------------------------------------------------------------------


def test_merge_keeps_current_as_canonical():
    """Seeds 2 atoms (A with merge target -> B). Input 'm\\n1\\n' keeps A as canonical."""
    conn = _setup_db()
    art_id = _insert_artifact(conn)
    seg_a = _insert_segment(conn, art_id)
    seg_b = _insert_segment(conn, art_id)

    refs_a = [{"artifact_id": art_id, "segment_id": seg_a, "char_offset_start": 0, "char_offset_end": 10, "quote": "ref A"}]
    refs_b = [{"artifact_id": art_id, "segment_id": seg_b, "char_offset_start": 0, "char_offset_end": 10, "quote": "ref B"}]

    # Pre-generate B's ID so A can reference it as suggested_merge_target
    b_id = str(uuid.uuid4())

    # Insert A first (lower rowid → appears first in queue), pointing to B
    atom_a = _insert_atom(
        conn, art_id, seg_a,
        text_canonical="Current atom A",
        evidence_refs=refs_a,
        suggested_merge_target=b_id,
    )
    # Insert B with the pre-generated ID
    atom_b = _insert_atom(
        conn, art_id, seg_b,
        atom_id=b_id,
        text_canonical="Target atom B",
        evidence_refs=refs_b,
    )

    # m=merge, 1=keep current (A) as canonical; second atom (B) has no more input → session ends
    inp = io.StringIO("m\n1\n")
    out = io.StringIO()
    run_review(conn, input_fn=inp, output_fn=out)

    row_a = conn.execute(
        "SELECT review_status, evidence_refs FROM atoms WHERE atom_id = ?", (atom_a,)
    ).fetchone()
    row_b = conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (atom_b,)
    ).fetchone()

    assert row_a[0] == "accepted"
    assert row_b[0] == "rejected"

    merged_refs = json.loads(row_a[1])
    seg_ids = {ref["segment_id"] for ref in merged_refs}
    assert seg_a in seg_ids
    assert seg_b in seg_ids


def test_merge_keeps_target_as_canonical():
    """Seeds 2 atoms (A with merge target -> B). Input 'm\\n2\\n' keeps B as canonical."""
    conn = _setup_db()
    art_id = _insert_artifact(conn)
    seg_a = _insert_segment(conn, art_id)
    seg_b = _insert_segment(conn, art_id)

    refs_a = [{"artifact_id": art_id, "segment_id": seg_a, "char_offset_start": 0, "char_offset_end": 10, "quote": "ref A"}]
    refs_b = [{"artifact_id": art_id, "segment_id": seg_b, "char_offset_start": 0, "char_offset_end": 10, "quote": "ref B"}]

    b_id = str(uuid.uuid4())

    atom_a = _insert_atom(
        conn, art_id, seg_a,
        text_canonical="Current atom A",
        evidence_refs=refs_a,
        suggested_merge_target=b_id,
    )
    atom_b = _insert_atom(
        conn, art_id, seg_b,
        atom_id=b_id,
        text_canonical="Target atom B",
        evidence_refs=refs_b,
    )

    # m=merge, 2=keep target (B) as canonical
    inp = io.StringIO("m\n2\n")
    out = io.StringIO()
    run_review(conn, input_fn=inp, output_fn=out)

    row_a = conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (atom_a,)
    ).fetchone()
    row_b = conn.execute(
        "SELECT review_status, evidence_refs FROM atoms WHERE atom_id = ?", (atom_b,)
    ).fetchone()

    assert row_a[0] == "rejected"
    assert row_b[0] == "accepted"

    merged_refs = json.loads(row_b[1])
    seg_ids = {ref["segment_id"] for ref in merged_refs}
    assert seg_a in seg_ids
    assert seg_b in seg_ids


# ---------------------------------------------------------------------------
# Resume
# ---------------------------------------------------------------------------


def test_resume_skips_already_reviewed_atoms():
    """Seeds 3 atoms. First session accepts atom1. Second session starts from atom2."""
    conn = _setup_db()
    _, _, atom1 = _create_atom(conn, text_canonical="Atom one")
    _, _, atom2 = _create_atom(conn, text_canonical="Atom two")
    _, _, atom3 = _create_atom(conn, text_canonical="Atom three")

    # Session 1: accept first atom only (input exhausted after that)
    inp1 = io.StringIO("a\n")
    out1 = io.StringIO()
    run_review(conn, input_fn=inp1, output_fn=out1)

    # Verify _review_meta records atom1 as last reviewed
    last_id = _get_last_reviewed_id(conn)
    assert last_id == atom1

    # Session 2: starts from atom2 (atom1 is accepted, no longer pending)
    inp2 = io.StringIO("a\n")
    out2 = io.StringIO()
    run_review(conn, input_fn=inp2, output_fn=out2)

    output2 = out2.getvalue()
    assert "Atom two" in output2

    # atom2 should now be accepted
    row2 = conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (atom2,)
    ).fetchone()
    assert row2[0] == "accepted"

    # atom1 remains accepted, atom3 remains pending
    row1 = conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (atom1,)
    ).fetchone()
    row3 = conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (atom3,)
    ).fetchone()
    assert row1[0] == "accepted"
    assert row3[0] == "pending"


# ---------------------------------------------------------------------------
# Graceful exit on empty input
# ---------------------------------------------------------------------------


def test_empty_input_ends_session_gracefully():
    """Seeds 1 pending atom, provides empty input, asserts no error and pending status."""
    conn = _setup_db()
    _, _, atom_id = _create_atom(conn)

    inp = io.StringIO("")
    out = io.StringIO()

    # Must not raise
    run_review(conn, input_fn=inp, output_fn=out)

    row = _get_atom_status(conn, atom_id)
    assert row[0] == "pending"
