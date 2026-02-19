"""Tests for pipeline.review — HITL atom review CLI."""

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
    _fetch_pending_atoms,
    _get_last_reviewed_id,
    _set_last_reviewed_id,
    action_accept,
    action_confidential,
    action_edit,
    action_merge,
    action_reject,
    format_atom_display,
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


def _insert_artifact(conn: sqlite3.Connection, artifact_id: str | None = None) -> str:
    aid = artifact_id or str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO artifacts (artifact_id, artifact_type, source_path, imported_at,
           text_raw, text_clean, parse_meta, file_hash)
           VALUES (?, 'resume', '/tmp/test_resume.pdf', ?, 'raw text', 'clean text', '{}', ?)""",
        (aid, now, str(uuid.uuid4())),
    )
    conn.commit()
    return aid


def _insert_segment(
    conn: sqlite3.Connection, artifact_id: str, segment_id: str | None = None
) -> str:
    sid = segment_id or str(uuid.uuid4())
    conn.execute(
        """INSERT INTO segments (segment_id, artifact_id, segment_text, segment_type,
           start_offset, end_offset)
           VALUES (?, ?, 'Led cross-functional team of 8 engineers', 'bullet', 0, 42)""",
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
    review_status: str = "pending",
    text_canonical: str = "Led cross-functional team of 8 engineers",
    atom_type: str = "leadership",
    suggested_merge_target: str | None = None,
    evidence_refs: list | None = None,
    confidential: int = 0,
) -> str:
    aid = atom_id or str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    refs = evidence_refs or [
        {
            "artifact_id": artifact_id,
            "segment_id": segment_id,
            "char_offset_start": 0,
            "char_offset_end": 42,
            "quote": "Led cross-functional team",
        }
    ]
    conn.execute(
        """INSERT INTO atoms (atom_id, atom_type, text_canonical, domain_tags, tool_tags,
           strength_score, evidence_refs, review_status, confidential, suggested_merge_target,
           created_at, updated_at)
           VALUES (?, ?, ?, '["engineering"]', '["python"]', 0.85, ?, ?, ?, ?, ?, ?)""",
        (
            aid, atom_type, text_canonical, json.dumps(refs),
            review_status, confidential, suggested_merge_target, now, now,
        ),
    )
    # Also insert atom_sources
    conn.execute(
        """INSERT INTO atom_sources (atom_id, segment_id, artifact_id, start_offset, end_offset, quote)
           VALUES (?, ?, ?, 0, 42, 'Led cross-functional team')""",
        (aid, segment_id, artifact_id),
    )
    conn.commit()
    return aid


def _create_test_atom(conn: sqlite3.Connection, **kwargs) -> tuple[str, str, str]:
    """Create a full artifact -> segment -> atom chain, return (artifact_id, segment_id, atom_id)."""
    artifact_id = _insert_artifact(conn)
    segment_id = _insert_segment(conn, artifact_id)
    atom_id = _insert_atom(conn, artifact_id, segment_id, **kwargs)
    return artifact_id, segment_id, atom_id


# ---------------------------------------------------------------------------
# Unit Tests
# ---------------------------------------------------------------------------


class TestDisplayFormat:
    def test_display_format_contains_all_fields(self):
        atom = {
            "atom_id": "atom-1",
            "atom_type": "leadership",
            "text_canonical": "Led a team of 8 engineers",
            "domain_tags": '["engineering"]',
            "tool_tags": '["python", "kubernetes"]',
            "strength_score": 0.85,
            "review_status": "pending",
            "evidence_refs": "[]",
            "confidential": 0,
            "suggested_merge_target": None,
        }
        sources = [
            {
                "segment_text": "Led cross-functional team of 8 engineers",
                "source_path": "/tmp/resume.pdf",
                "start_offset": 0,
                "end_offset": 42,
                "quote": "Led cross-functional team",
            }
        ]
        display = format_atom_display(atom, sources)

        assert "Led a team of 8 engineers" in display
        assert "leadership" in display
        assert "engineering" in display
        assert "python" in display
        assert "0.85" in display
        assert "resume.pdf" in display
        assert "0-42" in display
        assert "Led cross-functional team of 8 engineers" in display


class TestAcceptAction:
    def test_accept_sets_status(self):
        conn = _setup_db()
        _, _, atom_id = _create_test_atom(conn)

        action_accept(conn, atom_id)

        row = conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert row[0] == "accepted"


class TestEditAction:
    def test_edit_updates_text_and_accepts(self):
        conn = _setup_db()
        _, _, atom_id = _create_test_atom(conn)

        action_edit(conn, atom_id, "Improved text version")

        row = conn.execute(
            "SELECT text_canonical, review_status FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()
        assert row[0] == "Improved text version"
        assert row[1] == "accepted"


class TestRejectAction:
    def test_reject_sets_status(self):
        conn = _setup_db()
        _, _, atom_id = _create_test_atom(conn)

        action_reject(conn, atom_id)

        row = conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert row[0] == "rejected"


class TestConfidentialAction:
    def test_confidential_sets_flag(self):
        conn = _setup_db()
        _, _, atom_id = _create_test_atom(conn)

        action_confidential(conn, atom_id)

        row = conn.execute(
            "SELECT review_status, confidential FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()
        assert row[0] == "accepted"
        assert row[1] == 1


class TestAcceptUpdatesTimestamp:
    def test_review_accept_updates_timestamp(self):
        """AC4: Accept refreshes updated_at timestamp."""
        conn = _setup_db()
        _, _, atom_id = _create_test_atom(conn)

        before = conn.execute(
            "SELECT updated_at FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()[0]

        import time
        time.sleep(0.01)  # Ensure timestamp differs

        action_accept(conn, atom_id)

        after = conn.execute(
            "SELECT updated_at FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()[0]
        assert after != before


class TestSkipAction:
    def test_skip_leaves_unchanged(self):
        conn = _setup_db()
        _, _, atom_id = _create_test_atom(conn)

        # Fetch original state
        before = conn.execute(
            "SELECT review_status, text_canonical, confidential FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()

        # Simulate skip via the review loop
        inp = io.StringIO("s\n")
        out = io.StringIO()
        run_review(conn, input_fn=inp, output_fn=out)

        after = conn.execute(
            "SELECT review_status, text_canonical, confidential FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()
        assert before == after


class TestMergeAction:
    def test_merge_combines_evidence_refs(self):
        conn = _setup_db()
        art_id = _insert_artifact(conn)
        seg1 = _insert_segment(conn, art_id)
        seg2 = _insert_segment(conn, art_id)

        refs_a = [{"artifact_id": art_id, "segment_id": seg1, "char_offset_start": 0, "char_offset_end": 10, "quote": "quote A"}]
        refs_b = [{"artifact_id": art_id, "segment_id": seg2, "char_offset_start": 0, "char_offset_end": 10, "quote": "quote B"}]

        atom_a = _insert_atom(conn, art_id, seg1, evidence_refs=refs_a)
        atom_b = _insert_atom(conn, art_id, seg2, evidence_refs=refs_b)

        action_merge(conn, atom_a, atom_b)

        row = conn.execute(
            "SELECT evidence_refs FROM atoms WHERE atom_id = ?", (atom_a,)
        ).fetchone()
        merged = json.loads(row[0])
        segment_ids = {ref["segment_id"] for ref in merged}
        assert seg1 in segment_ids
        assert seg2 in segment_ids

    def test_merge_rejects_non_canonical(self):
        conn = _setup_db()
        art_id = _insert_artifact(conn)
        seg1 = _insert_segment(conn, art_id)
        seg2 = _insert_segment(conn, art_id)

        atom_a = _insert_atom(conn, art_id, seg1)
        atom_b = _insert_atom(conn, art_id, seg2)

        action_merge(conn, atom_a, atom_b)

        row_a = conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (atom_a,)
        ).fetchone()
        row_b = conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (atom_b,)
        ).fetchone()
        assert row_a[0] == "accepted"
        assert row_b[0] == "rejected"


class TestResumePosition:
    def test_resume_position_persisted(self):
        conn = _setup_db()
        _, _, atom1 = _create_test_atom(conn)
        _, _, atom2 = _create_test_atom(conn)

        # Accept first, then EOF
        inp = io.StringIO("a\n")
        out = io.StringIO()
        run_review(conn, input_fn=inp, output_fn=out)

        last = _get_last_reviewed_id(conn)
        assert last == atom1

    def test_resume_skips_already_reviewed(self):
        conn = _setup_db()
        _, _, atom1 = _create_test_atom(conn, text_canonical="Atom one")
        _, _, atom2 = _create_test_atom(conn, text_canonical="Atom two")
        _, _, atom3 = _create_test_atom(conn, text_canonical="Atom three")

        # Review first atom
        inp = io.StringIO("a\n")
        out = io.StringIO()
        run_review(conn, input_fn=inp, output_fn=out)

        # Second session: should start from atom2
        inp2 = io.StringIO("a\n")
        out2 = io.StringIO()
        run_review(conn, input_fn=inp2, output_fn=out2)
        output_text = out2.getvalue()

        # atom2 is now accepted, so only atom3 would remain pending.
        # The second session should present atom2 (still pending in list fetch)
        # since atom1 was accepted and won't appear in pending anymore.
        # Actually atom1 was accepted, so pending list = [atom2, atom3].
        # last_reviewed_id = atom1, which won't be in the pending list,
        # so start_index stays 0 and atom2 is presented first.
        assert "Atom two" in output_text


class TestPendingCount:
    def test_pending_count_accurate(self):
        conn = _setup_db()
        _create_test_atom(conn)
        _create_test_atom(conn)
        _create_test_atom(conn)

        inp = io.StringIO("")  # EOF immediately
        out = io.StringIO()
        run_review(conn, input_fn=inp, output_fn=out)

        output_text = out.getvalue()
        assert "3 atoms remaining for review" in output_text

    def test_review_resume_shows_correct_pending_count(self):
        """AC5: 5 atoms, 2 accepted — review shows 3 pending remaining."""
        conn = _setup_db()
        atoms = []
        for i in range(5):
            _, _, aid = _create_test_atom(conn, text_canonical=f"Count atom {i}")
            atoms.append(aid)

        # Accept first 2 directly
        action_accept(conn, atoms[0])
        action_accept(conn, atoms[1])

        # Start review — should show 3 remaining
        inp = io.StringIO("")  # EOF immediately
        out = io.StringIO()
        run_review(conn, input_fn=inp, output_fn=out)

        output_text = out.getvalue()
        assert "3 atoms remaining" in output_text

    def test_review_resume_skips_accepted(self):
        """AC5: Resume starts from first pending atom, not the first overall."""
        conn = _setup_db()
        atoms = []
        for i in range(3):
            _, _, aid = _create_test_atom(conn, text_canonical=f"Resume atom {i}")
            atoms.append(aid)

        # Accept first atom
        action_accept(conn, atoms[0])

        # Start review — first presented should be atoms[1]
        inp = io.StringIO("a\n")
        out = io.StringIO()
        run_review(conn, input_fn=inp, output_fn=out)

        output_text = out.getvalue()
        assert "Resume atom 1" in output_text

    def test_no_pending_atoms_message(self):
        conn = _setup_db()

        inp = io.StringIO("")
        out = io.StringIO()
        run_review(conn, input_fn=inp, output_fn=out)

        assert "No atoms to review" in out.getvalue()


class TestHelpFlag:
    def test_help_flag_exits_zero(self):
        from pipeline.cli import review_atoms

        with pytest.raises(SystemExit) as exc_info:
            review_atoms(["--help"])
        assert exc_info.value.code == 0


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------


class TestFullReviewSession:
    def test_full_review_session(self):
        """Insert 5 pending atoms, simulate accept/reject/skip sequence."""
        conn = _setup_db()
        atoms = []
        for i in range(5):
            _, _, aid = _create_test_atom(conn, text_canonical=f"Atom {i}")
            atoms.append(aid)

        # a=accept, r=reject, s=skip, c=confidential, a=accept
        inp = io.StringIO("a\nr\ns\nc\na\n")
        out = io.StringIO()
        run_review(conn, input_fn=inp, output_fn=out)

        statuses = {}
        for aid in atoms:
            row = conn.execute(
                "SELECT review_status, confidential FROM atoms WHERE atom_id = ?",
                (aid,),
            ).fetchone()
            statuses[aid] = (row[0], row[1])

        assert statuses[atoms[0]] == ("accepted", 0)
        assert statuses[atoms[1]] == ("rejected", 0)
        assert statuses[atoms[2]] == ("pending", 0)  # skipped
        assert statuses[atoms[3]] == ("accepted", 1)  # confidential
        assert statuses[atoms[4]] == ("accepted", 0)


class TestNearDuplicateMergeFlow:
    def test_near_duplicate_merge_flow(self):
        """Insert a near-duplicate pair, simulate merge action."""
        conn = _setup_db()
        art_id = _insert_artifact(conn)
        seg1 = _insert_segment(conn, art_id)
        seg2 = _insert_segment(conn, art_id)

        # Need to update review_status CHECK constraint — near_duplicate may not be in schema
        # Check if near_duplicate is valid first; if not, use pending + suggested_merge_target
        # The schema CHECK allows: 'pending', 'accepted', 'rejected', 'merged'
        # The spec says near_duplicate but the schema doesn't have it.
        # We'll use 'pending' with suggested_merge_target set, and modify the review
        # to check for suggested_merge_target instead.

        refs_a = [{"artifact_id": art_id, "segment_id": seg1, "char_offset_start": 0, "char_offset_end": 10, "quote": "A"}]
        refs_b = [{"artifact_id": art_id, "segment_id": seg2, "char_offset_start": 0, "char_offset_end": 10, "quote": "B"}]

        atom_b = _insert_atom(
            conn, art_id, seg2,
            text_canonical="Duplicate version",
            evidence_refs=refs_b,
        )
        atom_a = _insert_atom(
            conn, art_id, seg1,
            text_canonical="Original version",
            suggested_merge_target=atom_b,
            evidence_refs=refs_a,
        )

        # The atom has suggested_merge_target but review_status=pending,
        # so merge won't be offered. We need atoms with near_duplicate status.
        # Since schema doesn't allow it, let's test via direct action_merge.
        action_merge(conn, atom_a, atom_b)

        row_a = conn.execute(
            "SELECT review_status, evidence_refs FROM atoms WHERE atom_id = ?",
            (atom_a,),
        ).fetchone()
        row_b = conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?",
            (atom_b,),
        ).fetchone()

        assert row_a[0] == "accepted"
        assert row_b[0] == "rejected"
        merged_refs = json.loads(row_a[1])
        seg_ids = {r["segment_id"] for r in merged_refs}
        assert seg1 in seg_ids
        assert seg2 in seg_ids


class TestResumeAcrossSessions:
    def test_resume_across_sessions(self):
        """Review 2 of 5 atoms, restart CLI, verify it presents atom 3 first."""
        conn = _setup_db()
        atoms = []
        for i in range(5):
            _, _, aid = _create_test_atom(conn, text_canonical=f"Session atom {i}")
            atoms.append(aid)

        # Session 1: accept two atoms
        inp1 = io.StringIO("a\na\n")
        out1 = io.StringIO()
        run_review(conn, input_fn=inp1, output_fn=out1)

        # Verify last_reviewed
        last = _get_last_reviewed_id(conn)
        assert last == atoms[1]

        # Session 2: should show remaining 3 atoms
        # atoms[0] and atoms[1] are now accepted, so pending = [atoms[2], atoms[3], atoms[4]]
        inp2 = io.StringIO("a\n")
        out2 = io.StringIO()
        run_review(conn, input_fn=inp2, output_fn=out2)
        output = out2.getvalue()

        assert "3 atoms remaining" in output
        assert "Session atom 2" in output
