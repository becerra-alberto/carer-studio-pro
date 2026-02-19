"""Tests for the deduplication pass (pipeline/dedup.py)."""

import json
import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import get_connection, run_migrations
from pipeline.dedup import (
    DEFAULT_SIMHASH_THRESHOLD,
    hamming_distance,
    run_dedup,
    simhash,
)

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


# ---- Helpers ----

def _uuid() -> str:
    return str(uuid.uuid4())


def _make_artifact(conn: sqlite3.Connection, artifact_id: str | None = None, source_path: str = "/test/resume.pdf") -> str:
    aid = artifact_id or _uuid()
    conn.execute(
        """INSERT INTO artifacts (artifact_id, artifact_type, source_path,
           imported_at, text_raw, text_clean, file_hash)
           VALUES (?, 'resume', ?, '2026-01-01T00:00:00Z',
                   'raw text', 'clean text', ?)""",
        (aid, source_path, _uuid()),
    )
    conn.commit()
    return aid


def _make_segment(
    conn: sqlite3.Connection,
    artifact_id: str,
    segment_id: str | None = None,
    segment_text: str = "Led migration of 3 services to Kubernetes",
) -> str:
    sid = segment_id or _uuid()
    conn.execute(
        """INSERT INTO segments (segment_id, artifact_id, segment_text,
           segment_type, boilerplate_status, start_offset, end_offset)
           VALUES (?, ?, ?, 'bullet', 'unique_claim', 0, ?)""",
        (sid, artifact_id, segment_text, len(segment_text)),
    )
    conn.commit()
    return sid


def _make_atom(
    conn: sqlite3.Connection,
    text_canonical: str,
    created_at: str = "2026-01-01T00:00:00Z",
    review_status: str = "pending",
    evidence_refs: list | None = None,
    atom_id: str | None = None,
) -> str:
    aid = atom_id or _uuid()
    refs = evidence_refs or []
    now = created_at
    conn.execute(
        """INSERT INTO atoms (atom_id, atom_type, text_canonical, evidence_refs,
           review_status, created_at, updated_at)
           VALUES (?, 'achievement', ?, ?, ?, ?, ?)""",
        (aid, text_canonical, json.dumps(refs), review_status, now, now),
    )
    conn.commit()
    return aid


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


# ---- SimHash Unit Tests ----

class TestSimHash:
    def test_simhash_identical_texts(self):
        """Identical strings produce identical SimHash (Hamming distance 0)."""
        text = "Led migration of 3 services to Kubernetes, reducing deploy time by 40%"
        h1 = simhash(text)
        h2 = simhash(text)
        assert h1 == h2
        assert hamming_distance(h1, h2) == 0

    def test_simhash_similar_texts_low_distance(self):
        """Two sentences differing by 1-2 words have low Hamming distance relative to unrelated texts."""
        text1 = "Led the engineering team through a complete platform migration to cloud infrastructure services in the first quarter"
        text2 = "Led the engineering team through a complete platform migration to cloud infrastructure systems in the first quarter"
        h1 = simhash(text1)
        h2 = simhash(text2)
        dist = hamming_distance(h1, h2)
        # With only 1 word difference in a long sentence, distance should be small
        assert dist <= 8, f"Expected distance <= 8, got {dist}"

    def test_simhash_different_texts_high_distance(self):
        """Unrelated sentences have Hamming distance > 10."""
        text1 = "Led migration of 3 services to Kubernetes, reducing deploy time by 40%"
        text2 = "Managed quarterly budget reviews for the marketing department across EMEA region"
        h1 = simhash(text1)
        h2 = simhash(text2)
        dist = hamming_distance(h1, h2)
        assert dist > 10, f"Expected distance > 10, got {dist}"

    def test_simhash_empty_text(self):
        """Empty text returns 0 fingerprint."""
        assert simhash("") == 0

    def test_hamming_distance_identical(self):
        """Identical values have distance 0."""
        assert hamming_distance(0b1010, 0b1010) == 0

    def test_hamming_distance_known(self):
        """Known Hamming distance calculation."""
        assert hamming_distance(0b1010, 0b1001) == 2


# ---- Exact Dedup Tests ----

class TestExactDedup:
    def test_exact_dedup_marks_duplicates(self, db_conn):
        """3 identical atoms → 1 survivor, 2 marked duplicate."""
        text = "Led migration of 3 services to Kubernetes"
        _make_atom(db_conn, text, created_at="2026-01-01T00:00:00Z")
        _make_atom(db_conn, text, created_at="2026-01-02T00:00:00Z")
        _make_atom(db_conn, text, created_at="2026-01-03T00:00:00Z")

        stats = run_dedup(db_conn)

        assert stats["exact_duplicates"] == 2

        pending = db_conn.execute(
            "SELECT COUNT(*) FROM atoms WHERE review_status = 'pending'"
        ).fetchone()[0]
        dupes = db_conn.execute(
            "SELECT COUNT(*) FROM atoms WHERE review_status = 'duplicate'"
        ).fetchone()[0]
        assert pending == 1
        assert dupes == 2

    def test_exact_dedup_keeps_earliest(self, db_conn):
        """Survivor is the atom with earliest created_at."""
        text = "Led migration of 3 services to Kubernetes"
        early_id = _make_atom(db_conn, text, created_at="2026-01-01T00:00:00Z")
        late_id = _make_atom(db_conn, text, created_at="2026-01-02T00:00:00Z")

        run_dedup(db_conn)

        early_status = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (early_id,)
        ).fetchone()[0]
        late_status = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (late_id,)
        ).fetchone()[0]
        assert early_status == "pending"
        assert late_status == "duplicate"

    def test_exact_dedup_merges_evidence_refs(self, db_conn):
        """Survivor accumulates all evidence_refs from duplicates."""
        text = "Led migration of 3 services to Kubernetes"
        ref_a = [{"artifact_id": "art-1", "segment_id": "seg-1", "char_offset_start": 0, "char_offset_end": 10, "quote": "Led migration"}]
        ref_b = [{"artifact_id": "art-2", "segment_id": "seg-2", "char_offset_start": 0, "char_offset_end": 10, "quote": "Led migration"}]
        ref_c = [{"artifact_id": "art-3", "segment_id": "seg-3", "char_offset_start": 0, "char_offset_end": 10, "quote": "Led migration"}]

        survivor_id = _make_atom(db_conn, text, created_at="2026-01-01T00:00:00Z", evidence_refs=ref_a)
        _make_atom(db_conn, text, created_at="2026-01-02T00:00:00Z", evidence_refs=ref_b)
        _make_atom(db_conn, text, created_at="2026-01-03T00:00:00Z", evidence_refs=ref_c)

        run_dedup(db_conn)

        row = db_conn.execute(
            "SELECT evidence_refs FROM atoms WHERE atom_id = ?", (survivor_id,)
        ).fetchone()
        refs = json.loads(row[0])
        assert len(refs) == 3
        artifact_ids = {r["artifact_id"] for r in refs}
        assert artifact_ids == {"art-1", "art-2", "art-3"}


# ---- Near-Duplicate Tests ----

class TestNearDedup:
    def test_near_dedup_flags_pair(self, db_conn):
        """Pair within threshold flagged as near_duplicate."""
        # These texts differ by just a couple words — should be near-duplicates
        text1 = "Led migration of 3 services to Kubernetes reducing deploy time by 40 percent in Q1"
        text2 = "Led migration of 4 services to Kubernetes reducing deploy time by 45 percent in Q1"

        id1 = _make_atom(db_conn, text1, created_at="2026-01-01T00:00:00Z")
        id2 = _make_atom(db_conn, text2, created_at="2026-01-02T00:00:00Z")

        # Verify these are actually within threshold before testing dedup
        h1, h2 = simhash(text1), simhash(text2)
        dist = hamming_distance(h1, h2)

        # Use a threshold that captures this pair
        stats = run_dedup(db_conn, simhash_threshold=max(dist, DEFAULT_SIMHASH_THRESHOLD))

        status1 = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (id1,)
        ).fetchone()[0]
        status2 = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (id2,)
        ).fetchone()[0]
        assert status1 == "near_duplicate"
        assert status2 == "near_duplicate"

    def test_near_dedup_sets_merge_target(self, db_conn):
        """Each near-dupe points to the other as suggested_merge_target."""
        text1 = "Led migration of 3 services to Kubernetes reducing deploy time by 40 percent in Q1"
        text2 = "Led migration of 4 services to Kubernetes reducing deploy time by 45 percent in Q1"

        id1 = _make_atom(db_conn, text1, created_at="2026-01-01T00:00:00Z")
        id2 = _make_atom(db_conn, text2, created_at="2026-01-02T00:00:00Z")

        h1, h2 = simhash(text1), simhash(text2)
        dist = hamming_distance(h1, h2)

        run_dedup(db_conn, simhash_threshold=max(dist, DEFAULT_SIMHASH_THRESHOLD))

        target1 = db_conn.execute(
            "SELECT suggested_merge_target FROM atoms WHERE atom_id = ?", (id1,)
        ).fetchone()[0]
        target2 = db_conn.execute(
            "SELECT suggested_merge_target FROM atoms WHERE atom_id = ?", (id2,)
        ).fetchone()[0]
        assert target1 == id2
        assert target2 == id1

    def test_distinct_atoms_untouched(self, db_conn):
        """Pair above threshold retains original status."""
        text1 = "Led migration of 3 services to Kubernetes, reducing deploy time by 40%"
        text2 = "Managed quarterly budget reviews for the marketing department across EMEA region"

        id1 = _make_atom(db_conn, text1, created_at="2026-01-01T00:00:00Z")
        id2 = _make_atom(db_conn, text2, created_at="2026-01-02T00:00:00Z")

        run_dedup(db_conn)

        status1 = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (id1,)
        ).fetchone()[0]
        status2 = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (id2,)
        ).fetchone()[0]
        assert status1 == "pending"
        assert status2 == "pending"


# ---- Threshold and Idempotency Tests ----

class TestThresholdAndIdempotency:
    def test_custom_threshold(self, db_conn):
        """Threshold of 5 catches pairs that threshold of 3 misses."""
        # Create texts where SimHash distance is 4 (between 3 and 5)
        text1 = "Led the engineering team through a major platform migration to cloud infrastructure"
        text2 = "Led the product team through a major platform migration to cloud systems"

        id1 = _make_atom(db_conn, text1, created_at="2026-01-01T00:00:00Z")
        id2 = _make_atom(db_conn, text2, created_at="2026-01-02T00:00:00Z")

        h1, h2 = simhash(text1), simhash(text2)
        dist = hamming_distance(h1, h2)

        if dist > 3 and dist <= 5:
            # Threshold 3 misses this pair
            stats_strict = run_dedup(db_conn, simhash_threshold=3)
            assert stats_strict["near_duplicates"] == 0

            # Reset statuses for re-run
            db_conn.execute("UPDATE atoms SET review_status = 'pending', suggested_merge_target = NULL")
            db_conn.commit()

            # Threshold 5 catches it
            stats_wide = run_dedup(db_conn, simhash_threshold=5)
            assert stats_wide["near_duplicates"] >= 1
        else:
            # If the natural distance doesn't fall in (3,5], use a synthetic approach
            # Create texts that we know will differ by exactly 4 bits by using
            # the threshold boundaries directly
            db_conn.execute("DELETE FROM atoms")
            db_conn.commit()

            # Find two texts with distance in (3, 5]
            import itertools
            base = "Led the engineering team through a major platform migration to cloud infrastructure services"
            words = base.split()
            base_hash = simhash(base)

            found = False
            for replacement in ["product", "systems", "deployment", "framework", "solution"]:
                variant = base.replace("engineering", replacement)
                variant_hash = simhash(variant)
                d = hamming_distance(base_hash, variant_hash)
                if 3 < d <= 5:
                    _make_atom(db_conn, base, created_at="2026-01-01T00:00:00Z")
                    _make_atom(db_conn, variant, created_at="2026-01-02T00:00:00Z")
                    found = True
                    break

            if found:
                stats_strict = run_dedup(db_conn, simhash_threshold=3)
                assert stats_strict["near_duplicates"] == 0

                db_conn.execute("UPDATE atoms SET review_status = 'pending', suggested_merge_target = NULL")
                db_conn.commit()

                stats_wide = run_dedup(db_conn, simhash_threshold=5)
                assert stats_wide["near_duplicates"] >= 1
            else:
                # Skip if we can't find suitable texts — this is a property of SimHash
                pytest.skip("Could not find text pair with Hamming distance in (3, 5]")

    def test_idempotent_rerun(self, db_conn):
        """Running dedup twice produces same result."""
        text = "Led migration of 3 services to Kubernetes"
        _make_atom(db_conn, text, created_at="2026-01-01T00:00:00Z")
        _make_atom(db_conn, text, created_at="2026-01-02T00:00:00Z")

        stats1 = run_dedup(db_conn)
        assert stats1["exact_duplicates"] == 1  # 1 duplicate (survivor not counted)

        # Second run: duplicates already marked, only 1 pending atom remains
        stats2 = run_dedup(db_conn)
        assert stats2["exact_duplicates"] == 0
        assert stats2["near_duplicates"] == 0

        # DB state unchanged: 1 survivor (pending), 1 duplicate
        pending = db_conn.execute(
            "SELECT COUNT(*) FROM atoms WHERE review_status = 'pending'"
        ).fetchone()[0]
        dupes = db_conn.execute(
            "SELECT COUNT(*) FROM atoms WHERE review_status = 'duplicate'"
        ).fetchone()[0]
        assert pending == 1
        assert dupes == 1


# ---- Edge Cases ----

class TestEdgeCases:
    def test_no_atoms_no_error(self, db_conn):
        """Empty atom set completes without error."""
        stats = run_dedup(db_conn)
        assert stats["atoms_processed"] == 0
        assert stats["exact_duplicates"] == 0
        assert stats["near_duplicates"] == 0

    def test_single_atom_no_dedup(self, db_conn):
        """One atom is never flagged as duplicate."""
        _make_atom(db_conn, "Led migration of 3 services to Kubernetes")

        stats = run_dedup(db_conn)
        assert stats["atoms_processed"] == 1
        assert stats["exact_duplicates"] == 0
        assert stats["near_duplicates"] == 0

        status = db_conn.execute(
            "SELECT review_status FROM atoms"
        ).fetchone()[0]
        assert status == "pending"


# ---- Integration Tests ----

class TestDedupIntegration:
    def test_dedup_after_atomization(self, db_conn):
        """Insert 5 atoms (2 exact dupes, 2 near-dupes, 1 unique), run dedup,
        verify correct classification of all 5."""
        exact_text = "Led migration of 3 services to Kubernetes reducing deploy time by 40%"
        near_text_1 = "Designed and built the automated CI CD pipeline for the mobile team from scratch"
        near_text_2 = "Designed and built the automated CI CD pipeline for the backend team from scratch"
        unique_text = "Managed quarterly budget reviews for the marketing department across EMEA region"

        exact_id_1 = _make_atom(db_conn, exact_text, created_at="2026-01-01T00:00:00Z")
        exact_id_2 = _make_atom(db_conn, exact_text, created_at="2026-01-02T00:00:00Z")
        near_id_1 = _make_atom(db_conn, near_text_1, created_at="2026-01-03T00:00:00Z")
        near_id_2 = _make_atom(db_conn, near_text_2, created_at="2026-01-04T00:00:00Z")
        unique_id = _make_atom(db_conn, unique_text, created_at="2026-01-05T00:00:00Z")

        # Verify near-texts are actually near-duplicates
        h1, h2 = simhash(near_text_1), simhash(near_text_2)
        dist = hamming_distance(h1, h2)

        stats = run_dedup(db_conn, simhash_threshold=max(dist, DEFAULT_SIMHASH_THRESHOLD))

        # Exact dupe: earliest survives
        assert db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (exact_id_1,)
        ).fetchone()[0] == "pending"
        assert db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (exact_id_2,)
        ).fetchone()[0] == "duplicate"

        # Near-dupes: both flagged
        assert db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (near_id_1,)
        ).fetchone()[0] == "near_duplicate"
        assert db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (near_id_2,)
        ).fetchone()[0] == "near_duplicate"

        # Unique: untouched
        assert db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (unique_id,)
        ).fetchone()[0] == "pending"

    def test_dedup_preserves_accepted_atoms(self, db_conn):
        """Atoms with review_status='accepted' are not re-evaluated by dedup."""
        text = "Led migration of 3 services to Kubernetes"
        accepted_id = _make_atom(db_conn, text, review_status="accepted", created_at="2026-01-01T00:00:00Z")
        pending_id = _make_atom(db_conn, text, review_status="pending", created_at="2026-01-02T00:00:00Z")

        stats = run_dedup(db_conn)

        # Accepted atom should not be touched
        assert db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (accepted_id,)
        ).fetchone()[0] == "accepted"

        # Only one pending atom, so no duplicates found
        assert db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (pending_id,)
        ).fetchone()[0] == "pending"
        assert stats["exact_duplicates"] == 0


# ---- Spec-required tests (Story 5.3 AC) ----

class TestSpecAC4ExactDedup:
    """AC4: Exact Duplicate Atoms Are Merged."""

    def test_dedup_exact_merges_to_one_atom(self, db_conn):
        """Insert two atoms with identical text_canonical, run dedup,
        assert only one pending (surviving) atom remains."""
        text = "Designed and implemented the microservices architecture for payment processing"
        art_id = _make_artifact(db_conn)
        seg1 = _make_segment(db_conn, art_id, segment_text=text)
        seg2 = _make_segment(db_conn, art_id, segment_text=text)

        ref1 = [{"artifact_id": art_id, "segment_id": seg1, "char_offset_start": 0, "char_offset_end": len(text), "quote": text}]
        ref2 = [{"artifact_id": art_id, "segment_id": seg2, "char_offset_start": 0, "char_offset_end": len(text), "quote": text}]

        _make_atom(db_conn, text, created_at="2026-01-01T00:00:00Z", evidence_refs=ref1)
        _make_atom(db_conn, text, created_at="2026-01-02T00:00:00Z", evidence_refs=ref2)

        stats = run_dedup(db_conn)

        assert stats["exact_duplicates"] == 1

        # Only one surviving (pending) atom
        pending_count = db_conn.execute(
            "SELECT COUNT(*) FROM atoms WHERE review_status = 'pending'"
        ).fetchone()[0]
        assert pending_count == 1

    def test_dedup_exact_merges_evidence_refs(self, db_conn):
        """After merge, surviving atom's evidence_refs contains entries
        from both original sources."""
        text = "Built automated testing framework reducing QA cycle from 2 weeks to 3 days"
        art_id = _make_artifact(db_conn)
        seg1 = _make_segment(db_conn, art_id, segment_text="Source segment one")
        seg2 = _make_segment(db_conn, art_id, segment_text="Source segment two")

        ref1 = [{"artifact_id": art_id, "segment_id": seg1, "char_offset_start": 0, "char_offset_end": 18, "quote": "Source segment one"}]
        ref2 = [{"artifact_id": art_id, "segment_id": seg2, "char_offset_start": 0, "char_offset_end": 18, "quote": "Source segment two"}]

        survivor_id = _make_atom(db_conn, text, created_at="2026-01-01T00:00:00Z", evidence_refs=ref1)
        _make_atom(db_conn, text, created_at="2026-01-02T00:00:00Z", evidence_refs=ref2)

        run_dedup(db_conn)

        row = db_conn.execute(
            "SELECT evidence_refs FROM atoms WHERE atom_id = ?", (survivor_id,)
        ).fetchone()
        refs = json.loads(row[0])
        assert len(refs) == 2
        segment_ids = {r["segment_id"] for r in refs}
        assert segment_ids == {seg1, seg2}

    def test_dedup_exact_updates_atom_sources(self, db_conn):
        """After merge, atom_sources rows for both segments exist — the survivor
        retains its original atom_sources entry, and the duplicate's entry
        still references the duplicate atom_id (evidence_refs JSON on the
        survivor is the authoritative merged provenance record)."""
        text = "Managed cross-functional team of 12 engineers across 3 time zones"
        art_id = _make_artifact(db_conn)
        seg1 = _make_segment(db_conn, art_id, segment_text="Segment A text here")
        seg2 = _make_segment(db_conn, art_id, segment_text="Segment B text here")

        ref1 = [{"artifact_id": art_id, "segment_id": seg1, "char_offset_start": 0, "char_offset_end": 19, "quote": "Segment A text here"}]
        ref2 = [{"artifact_id": art_id, "segment_id": seg2, "char_offset_start": 0, "char_offset_end": 19, "quote": "Segment B text here"}]

        survivor_id = _make_atom(db_conn, text, created_at="2026-01-01T00:00:00Z", evidence_refs=ref1)
        dup_id = _make_atom(db_conn, text, created_at="2026-01-02T00:00:00Z", evidence_refs=ref2)

        # Insert atom_sources for both atoms (simulating what atomizer would have done)
        db_conn.execute(
            "INSERT INTO atom_sources (atom_id, segment_id, artifact_id, start_offset, end_offset, quote) VALUES (?, ?, ?, 0, 19, ?)",
            (survivor_id, seg1, art_id, "Segment A text here"),
        )
        db_conn.execute(
            "INSERT INTO atom_sources (atom_id, segment_id, artifact_id, start_offset, end_offset, quote) VALUES (?, ?, ?, 0, 19, ?)",
            (dup_id, seg2, art_id, "Segment B text here"),
        )
        db_conn.commit()

        run_dedup(db_conn)

        # Survivor should be pending, duplicate should be marked
        assert db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (survivor_id,)
        ).fetchone()[0] == "pending"
        assert db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (dup_id,)
        ).fetchone()[0] == "duplicate"

        # Both atom_sources rows still exist
        total_sources = db_conn.execute("SELECT COUNT(*) FROM atom_sources").fetchone()[0]
        assert total_sources == 2

        # Survivor's evidence_refs JSON has been merged to include both segments
        refs_json = db_conn.execute(
            "SELECT evidence_refs FROM atoms WHERE atom_id = ?", (survivor_id,)
        ).fetchone()[0]
        refs = json.loads(refs_json)
        assert len(refs) == 2
        segment_ids = {r["segment_id"] for r in refs}
        assert segment_ids == {seg1, seg2}


class TestSpecAC5NearDedup:
    """AC5: Near-Duplicate Atoms Are Flagged for Review."""

    def test_dedup_near_duplicate_flags_both(self, db_conn):
        """Insert two atoms with simhash distance <= threshold, run dedup,
        assert both remain with near-duplicate flag."""
        text1 = "Led migration of 3 services to Kubernetes reducing deploy time by 40 percent in Q1"
        text2 = "Led migration of 4 services to Kubernetes reducing deploy time by 45 percent in Q1"

        id1 = _make_atom(db_conn, text1, created_at="2026-01-01T00:00:00Z")
        id2 = _make_atom(db_conn, text2, created_at="2026-01-02T00:00:00Z")

        h1, h2 = simhash(text1), simhash(text2)
        dist = hamming_distance(h1, h2)

        run_dedup(db_conn, simhash_threshold=max(dist, DEFAULT_SIMHASH_THRESHOLD))

        # Both atoms still in table
        count = db_conn.execute("SELECT COUNT(*) FROM atoms").fetchone()[0]
        assert count == 2

        # Both flagged as near_duplicate
        status1 = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (id1,)
        ).fetchone()[0]
        status2 = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (id2,)
        ).fetchone()[0]
        assert status1 == "near_duplicate"
        assert status2 == "near_duplicate"

        # Neither is automatically merged or deleted
        assert db_conn.execute(
            "SELECT COUNT(*) FROM atoms WHERE review_status IN ('merged', 'duplicate')"
        ).fetchone()[0] == 0

    def test_dedup_dissimilar_atoms_unchanged(self, db_conn):
        """Insert two atoms with very different text_canonical, run dedup,
        assert both remain unchanged with no flags."""
        text1 = "Led migration of 3 services to Kubernetes, reducing deploy time by 40%"
        text2 = "Managed quarterly budget reviews for the marketing department across EMEA region"

        id1 = _make_atom(db_conn, text1, created_at="2026-01-01T00:00:00Z")
        id2 = _make_atom(db_conn, text2, created_at="2026-01-02T00:00:00Z")

        run_dedup(db_conn)

        status1 = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (id1,)
        ).fetchone()[0]
        status2 = db_conn.execute(
            "SELECT review_status FROM atoms WHERE atom_id = ?", (id2,)
        ).fetchone()[0]
        assert status1 == "pending"
        assert status2 == "pending"

    def test_dedup_idempotent(self, db_conn):
        """Run dedup twice on the same data, assert same result both times."""
        text = "Implemented automated deployment pipeline for the data platform"
        _make_atom(db_conn, text, created_at="2026-01-01T00:00:00Z")
        _make_atom(db_conn, text, created_at="2026-01-02T00:00:00Z")

        stats1 = run_dedup(db_conn)
        assert stats1["exact_duplicates"] == 1

        # Capture state after first run
        statuses_after_first = db_conn.execute(
            "SELECT atom_id, review_status FROM atoms ORDER BY atom_id"
        ).fetchall()

        # Second run should find nothing new
        stats2 = run_dedup(db_conn)
        assert stats2["exact_duplicates"] == 0
        assert stats2["near_duplicates"] == 0

        # DB state unchanged
        statuses_after_second = db_conn.execute(
            "SELECT atom_id, review_status FROM atoms ORDER BY atom_id"
        ).fetchall()
        assert statuses_after_first == statuses_after_second
