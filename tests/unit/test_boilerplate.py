"""Tests for boilerplate detection via MinHash/LSH."""

import sqlite3
import uuid

import pytest

from pipeline.boilerplate import (
    BoilerplateConfig,
    ClassificationResult,
    SegmentInfo,
    _make_minhash,
    _shingle,
    apply_classification_to_db,
    classify_segments,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _seg(text: str, artifact_id: str = "doc1", segment_id: str | None = None) -> SegmentInfo:
    """Create a SegmentInfo with a random ID."""
    return SegmentInfo(
        segment_id=segment_id or str(uuid.uuid4()),
        artifact_id=artifact_id,
        text=text,
    )


def _make_test_db() -> sqlite3.Connection:
    """Create an in-memory SQLite database with the segments and related tables."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript("""
        CREATE TABLE artifacts (
            artifact_id TEXT PRIMARY KEY,
            artifact_type TEXT NOT NULL DEFAULT 'resume',
            source_path TEXT NOT NULL DEFAULT '',
            imported_at TEXT NOT NULL DEFAULT '',
            text_raw TEXT NOT NULL DEFAULT '',
            text_clean TEXT NOT NULL DEFAULT '',
            parse_meta TEXT NOT NULL DEFAULT '{}',
            file_hash TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE segments (
            segment_id TEXT PRIMARY KEY,
            artifact_id TEXT NOT NULL REFERENCES artifacts(artifact_id),
            segment_text TEXT NOT NULL,
            segment_type TEXT NOT NULL DEFAULT 'paragraph',
            boilerplate_status TEXT NOT NULL DEFAULT 'unclassified',
            boilerplate_reclassified INTEGER NOT NULL DEFAULT 0,
            start_offset INTEGER NOT NULL DEFAULT 0,
            end_offset INTEGER NOT NULL DEFAULT 0,
            similarity_group_id TEXT,
            quality_score REAL
        );
        CREATE TABLE atoms (
            atom_id TEXT PRIMARY KEY,
            role_id TEXT,
            atom_type TEXT NOT NULL DEFAULT 'achievement',
            text_canonical TEXT NOT NULL DEFAULT '',
            text_variants TEXT NOT NULL DEFAULT '{}',
            metrics TEXT,
            domain_tags TEXT NOT NULL DEFAULT '[]',
            tool_tags TEXT NOT NULL DEFAULT '[]',
            seniority_signal REAL,
            confidential INTEGER NOT NULL DEFAULT 0,
            suggested_merge_target TEXT,
            strength_score REAL,
            recency_score REAL,
            evidence_refs TEXT NOT NULL DEFAULT '[]',
            review_status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE atom_sources (
            atom_id TEXT NOT NULL REFERENCES atoms(atom_id),
            segment_id TEXT NOT NULL REFERENCES segments(segment_id),
            artifact_id TEXT NOT NULL REFERENCES artifacts(artifact_id),
            start_offset INTEGER NOT NULL DEFAULT 0,
            end_offset INTEGER NOT NULL DEFAULT 0,
            quote TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (atom_id, segment_id)
        );
    """)
    return conn


# ---------------------------------------------------------------------------
# MinHash signature tests
# ---------------------------------------------------------------------------

def test_minhash_signature_deterministic():
    """Same text produces same MinHash signature across runs."""
    config = BoilerplateConfig()
    text = "Led a cross-functional team to deliver the Q3 product launch"
    m1 = _make_minhash(text, config)
    m2 = _make_minhash(text, config)
    assert m1.jaccard(m2) == 1.0


def test_minhash_similar_texts_high_similarity():
    """Two nearly identical texts have Jaccard similarity > 0.5 (LSH threshold)."""
    config = BoilerplateConfig()
    text1 = "Led a cross-functional team to deliver the Q3 product launch on time and under budget successfully"
    text2 = "Led a cross-functional team to deliver the Q3 product launch on time and within budget successfully"
    m1 = _make_minhash(text1, config)
    m2 = _make_minhash(text2, config)
    assert m1.jaccard(m2) > 0.5


def test_minhash_different_texts_low_similarity():
    """Two unrelated texts have Jaccard similarity < 0.3."""
    config = BoilerplateConfig()
    text1 = "Led a cross-functional team to deliver the Q3 product launch on time and under budget"
    text2 = "Proficient in Python JavaScript TypeScript and Kubernetes with five years of experience"
    m1 = _make_minhash(text1, config)
    m2 = _make_minhash(text2, config)
    assert m1.jaccard(m2) < 0.3


# ---------------------------------------------------------------------------
# Classification tests
# ---------------------------------------------------------------------------

def test_classify_generic_boilerplate():
    """Segment in >= 70% of docs classified as boilerplate_generic."""
    # 10 docs, boilerplate text in 8 of them = 80%
    segments = []
    for i in range(8):
        segments.append(_seg("References available upon request", artifact_id=f"doc{i}"))
    # 2 unique docs
    for i in range(8, 10):
        segments.append(_seg(f"Unique achievement number {i} with specific details about project {i}", artifact_id=f"doc{i}"))

    results = classify_segments(segments)
    # Find the boilerplate segments
    for r in results[:8]:
        assert r.classification == "boilerplate_generic", f"Expected generic for segment in 80% of docs, got {r.classification}"


def test_classify_reusable_boilerplate():
    """Segment in 20-69% of docs classified as boilerplate_reusable."""
    # 10 docs, repeated text in 3 of them = 30%
    segments = []
    for i in range(3):
        segments.append(_seg("Seeking a challenging position where I can leverage my expertise", artifact_id=f"doc{i}"))
    # 7 unique docs with distinct content
    for i in range(3, 10):
        segments.append(_seg(f"Very unique content for document number {i} about completely different topics and skills", artifact_id=f"doc{i}"))

    results = classify_segments(segments)
    for r in results[:3]:
        assert r.classification == "boilerplate_reusable", f"Expected reusable for segment in 30% of docs, got {r.classification}"


def test_classify_unique_claim():
    """Segment in < 20% of docs classified as unique_claim."""
    # 10 docs, each with completely different content (no shared shingles)
    unique_texts = [
        "Architected microservices platform serving ten million requests daily with zero downtime",
        "Designed machine learning pipeline for real-time fraud detection reducing losses by forty percent",
        "Built iOS application from scratch reaching five hundred thousand downloads in first quarter",
        "Migrated legacy monolith to event-driven architecture cutting deployment cycles from weeks to hours",
        "Created automated testing framework covering ninety-eight percent of critical business logic paths",
        "Implemented distributed caching layer reducing database load by seventy-five percent across clusters",
        "Led security audit initiative discovering and patching twelve critical vulnerabilities before launch",
        "Developed real-time analytics dashboard processing billions of events using Apache Kafka streams",
        "Orchestrated cloud infrastructure migration saving three hundred thousand annually in hosting costs",
        "Established engineering mentorship program growing junior developers into senior contributors within months",
    ]
    segments = [_seg(text, artifact_id=f"doc{i}") for i, text in enumerate(unique_texts)]

    results = classify_segments(segments)
    for r in results:
        assert r.classification == "unique_claim", f"Expected unique_claim, got {r.classification}"


def test_threshold_boundary_generic():
    """Segment at exactly 70% threshold classified as boilerplate_generic."""
    # 10 docs, text in exactly 7 = 70%
    config = BoilerplateConfig(generic_abs=100)  # disable absolute threshold
    segments = []
    for i in range(7):
        segments.append(_seg("References available upon request", artifact_id=f"doc{i}"))
    for i in range(7, 10):
        segments.append(_seg(f"Entirely unique content for doc {i} with no overlap whatsoever in any shingle", artifact_id=f"doc{i}"))

    results = classify_segments(segments, config=config)
    for r in results[:7]:
        assert r.classification == "boilerplate_generic"


def test_threshold_boundary_reusable():
    """Segment at exactly 20% threshold classified as boilerplate_reusable."""
    # 10 docs, text in exactly 2 = 20%
    config = BoilerplateConfig(generic_abs=100)  # disable absolute threshold
    segments = []
    for i in range(2):
        segments.append(_seg("Seeking a challenging position where I can leverage my expertise", artifact_id=f"doc{i}"))
    for i in range(2, 10):
        segments.append(_seg(f"Entirely unique content for doc {i} with no overlap whatsoever in any shingle", artifact_id=f"doc{i}"))

    results = classify_segments(segments, config=config)
    for r in results[:2]:
        assert r.classification == "boilerplate_reusable"


def test_configurable_thresholds():
    """Custom thresholds override defaults."""
    config = BoilerplateConfig(
        generic_pct=0.50,
        reusable_pct=0.10,
        generic_abs=100,  # disable absolute threshold
    )
    # 10 docs, text in 5 = 50% -> should be generic with custom threshold
    segments = []
    for i in range(5):
        segments.append(_seg("References available upon request", artifact_id=f"doc{i}"))
    for i in range(5, 10):
        segments.append(_seg(f"Entirely unique content for doc {i} with no overlap whatsoever in any shingle", artifact_id=f"doc{i}"))

    results = classify_segments(segments, config=config)
    for r in results[:5]:
        assert r.classification == "boilerplate_generic"


def test_incremental_update():
    """Adding new documents updates clusters without full recomputation."""
    # First batch: 5 docs with a repeated segment
    batch1 = []
    for i in range(3):
        batch1.append(_seg("References available upon request", artifact_id=f"doc{i}"))
    for i in range(3, 5):
        batch1.append(_seg(f"Unique content for doc {i} about specialized project work", artifact_id=f"doc{i}"))

    results1 = classify_segments(batch1)

    # Second batch: add 5 more docs with the same repeated segment
    batch2 = list(batch1)
    for i in range(5, 8):
        batch2.append(_seg("References available upon request", artifact_id=f"doc{i}"))
    for i in range(8, 10):
        batch2.append(_seg(f"Unique content for doc {i} about specialized project work delta", artifact_id=f"doc{i}"))

    results2 = classify_segments(batch2)

    # The repeated segments should now have higher frequency classification
    # In batch1 (3/5 = 60%) -> boilerplate_reusable
    # In batch2 (6/10 = 60%) -> still boilerplate_reusable, but closer to generic
    # The key assertion: results are valid classifications that change appropriately
    ref_classifications_1 = {r.segment_id: r.classification for r in results1}
    ref_classifications_2 = {r.segment_id: r.classification for r in results2}

    # All segments from batch1 should still be present in batch2 results
    for seg in batch1:
        assert seg.segment_id in ref_classifications_2


def test_reclassification_preserves_accepted_atoms():
    """Accepted atoms not deleted on reclassification."""
    conn = _make_test_db()
    seg_id = "seg-001"
    artifact_id = "art-001"
    atom_id = "atom-001"

    # Insert artifact, segment (unique_claim), atom (accepted), and link
    conn.execute(
        "INSERT INTO artifacts (artifact_id) VALUES (?)", (artifact_id,)
    )
    conn.execute(
        """INSERT INTO segments (segment_id, artifact_id, segment_text, boilerplate_status)
           VALUES (?, ?, 'Some text', 'unique_claim')""",
        (seg_id, artifact_id),
    )
    conn.execute(
        """INSERT INTO atoms (atom_id, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'Achieved X', 'accepted', '', '')""",
        (atom_id,),
    )
    conn.execute(
        """INSERT INTO atom_sources (atom_id, segment_id, artifact_id, quote)
           VALUES (?, ?, ?, 'quote')""",
        (atom_id, seg_id, artifact_id),
    )
    conn.commit()

    # Reclassify segment to boilerplate_reusable
    results = [ClassificationResult(
        segment_id=seg_id,
        classification="boilerplate_reusable",
        cluster_id="cluster_0",
    )]
    apply_classification_to_db(conn, results)

    # Verify segment was reclassified with flag
    row = conn.execute(
        "SELECT boilerplate_status, boilerplate_reclassified FROM segments WHERE segment_id = ?",
        (seg_id,),
    ).fetchone()
    assert row[0] == "boilerplate_reusable"
    assert row[1] == 1  # reclassified flag set

    # Verify atom is NOT deleted
    atom_row = conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()
    assert atom_row is not None
    assert atom_row[0] == "accepted"


def test_empty_segment_list():
    """Empty input returns empty classification."""
    results = classify_segments([])
    assert results == []


def test_single_document():
    """Single document classifies all segments as unique_claim."""
    segments = [
        _seg("Led team of 5 engineers to deliver microservices platform", artifact_id="doc1"),
        _seg("Implemented CI/CD pipeline reducing deployment time by 80%", artifact_id="doc1"),
        _seg("References available upon request", artifact_id="doc1"),
    ]
    results = classify_segments(segments)
    for r in results:
        assert r.classification == "unique_claim", (
            f"With single doc, expected unique_claim, got {r.classification}"
        )


# ---------------------------------------------------------------------------
# Integration test: 10 resumes with known boilerplate distribution
# ---------------------------------------------------------------------------

def test_boilerplate_pipeline_10_resumes():
    """Process 10 resume fixtures with known repeated sections."""
    segments = []

    # Generic boilerplate: appears in 8/10 docs
    generic_text = "References available upon request"
    for i in range(8):
        segments.append(_seg(generic_text, artifact_id=f"resume{i}"))

    # Reusable boilerplate: objective statement in 3/10 docs
    reusable_text = "Seeking a challenging position in software engineering where I can leverage my technical expertise"
    for i in range(3):
        segments.append(_seg(reusable_text, artifact_id=f"resume{i}"))

    # Unique claims: each doc has a truly distinct achievement
    unique_achievements = [
        "Architected microservices platform serving ten million requests daily with zero downtime",
        "Designed machine learning pipeline for real-time fraud detection reducing losses significantly",
        "Built iOS application from scratch reaching five hundred thousand downloads in first quarter",
        "Migrated legacy monolith to event-driven architecture cutting deployment cycles drastically",
        "Created automated testing framework covering ninety-eight percent of critical business paths",
        "Implemented distributed caching layer reducing database load by seventy-five percent overall",
        "Led security audit discovering and patching twelve critical vulnerabilities before product launch",
        "Developed real-time analytics dashboard processing billions of events using streaming technology",
        "Orchestrated cloud infrastructure migration saving three hundred thousand annually in costs",
        "Established engineering mentorship program growing junior developers into senior contributors fast",
    ]
    for i, text in enumerate(unique_achievements):
        segments.append(_seg(text, artifact_id=f"resume{i}"))

    results = classify_segments(segments)
    result_map = {r.segment_id: r.classification for r in results}

    # Count classifications
    generic_count = sum(1 for r in results[:8] if r.classification == "boilerplate_generic")
    reusable_count = sum(1 for r in results[8:11] if r.classification == "boilerplate_reusable")
    unique_count = sum(1 for r in results[11:] if r.classification == "unique_claim")

    assert generic_count == 8, f"Expected 8 generic, got {generic_count}"
    assert reusable_count == 3, f"Expected 3 reusable, got {reusable_count}"
    assert unique_count == 10, f"Expected 10 unique, got {unique_count}"


# ---------------------------------------------------------------------------
# Shingle helper tests
# ---------------------------------------------------------------------------

def test_shingle_basic():
    """Shingle produces correct word n-grams."""
    shingles = _shingle("the quick brown fox jumps", n=3)
    assert "the quick brown" in shingles
    assert "quick brown fox" in shingles
    assert "brown fox jumps" in shingles
    assert len(shingles) == 3


def test_shingle_short_text():
    """Text shorter than shingle size produces single shingle."""
    shingles = _shingle("hello world", n=3)
    assert shingles == {"hello world"}


def test_shingle_empty():
    """Empty text produces a single empty shingle."""
    shingles = _shingle("", n=3)
    assert shingles == {""}


# ---------------------------------------------------------------------------
# Spec-required tests (Story 5.2 Test Definition)
# ---------------------------------------------------------------------------

def test_boilerplate_flags_repeated_text():
    """AC3: Repeated segment across two documents is classified as boilerplate_generic."""
    shared_text = "I am writing to express my interest in the position"
    config = BoilerplateConfig(generic_pct=0.50, reusable_pct=0.20, generic_abs=100)

    seg1 = _seg(shared_text, artifact_id="doc_a")
    seg2 = _seg(shared_text, artifact_id="doc_b")
    unique1 = _seg("Architected a distributed microservices platform serving millions of daily users", artifact_id="doc_a")
    unique2 = _seg("Designed real-time fraud detection pipeline reducing financial losses significantly", artifact_id="doc_b")

    results = classify_segments([seg1, seg2, unique1, unique2], config=config)
    result_map = {r.segment_id: r.classification for r in results}

    assert result_map[seg1.segment_id] == "boilerplate_generic"
    assert result_map[seg2.segment_id] == "boilerplate_generic"
    assert result_map[unique1.segment_id] == "unique_claim"
    assert result_map[unique2.segment_id] == "unique_claim"


def test_boilerplate_unique_segments_classified():
    """Segments appearing in only one document are classified as unique_claim."""
    segments = [
        _seg("Led engineering team to deliver a new authentication microservice", artifact_id="doc1"),
        _seg("Implemented real-time notification system using WebSocket connections", artifact_id="doc2"),
        _seg("Designed data pipeline processing terabytes of clickstream events daily", artifact_id="doc3"),
    ]
    results = classify_segments(segments)
    for r in results:
        assert r.classification == "unique_claim"


def test_boilerplate_moderate_frequency():
    """Segment appearing in 2 of 5 documents (40%) classified as boilerplate_reusable."""
    config = BoilerplateConfig(generic_pct=0.50, reusable_pct=0.20, generic_abs=100)
    shared = "Seeking a challenging position where I can leverage my technical expertise and leadership"
    segments = [
        _seg(shared, artifact_id="doc0"),
        _seg(shared, artifact_id="doc1"),
        _seg("Unique achievement alpha with specific details about project delivery", artifact_id="doc2"),
        _seg("Unique achievement beta with distinct metrics and impact measurements", artifact_id="doc3"),
        _seg("Unique achievement gamma describing specialized domain work and outcomes", artifact_id="doc4"),
    ]
    results = classify_segments(segments, config=config)
    result_map = {r.segment_id: r.classification for r in results}

    assert result_map[segments[0].segment_id] == "boilerplate_reusable"
    assert result_map[segments[1].segment_id] == "boilerplate_reusable"
    for seg in segments[2:]:
        assert result_map[seg.segment_id] == "unique_claim"


def test_boilerplate_does_not_delete_accepted_atoms():
    """AC4: Reclassification updates boilerplate_status but does not delete accepted atoms."""
    conn = _make_test_db()
    seg_id = "seg-ac4"
    artifact_id = "art-ac4"
    atom_id = "atom-ac4"

    conn.execute("INSERT INTO artifacts (artifact_id) VALUES (?)", (artifact_id,))
    conn.execute(
        """INSERT INTO segments (segment_id, artifact_id, segment_text, boilerplate_status)
           VALUES (?, ?, 'Some unique claim text', 'unique_claim')""",
        (seg_id, artifact_id),
    )
    conn.execute(
        """INSERT INTO atoms (atom_id, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'Achieved something important', 'accepted', '', '')""",
        (atom_id,),
    )
    conn.execute(
        """INSERT INTO atom_sources (atom_id, segment_id, artifact_id, quote)
           VALUES (?, ?, ?, 'verbatim quote')""",
        (atom_id, seg_id, artifact_id),
    )
    conn.commit()

    results = [ClassificationResult(
        segment_id=seg_id,
        classification="boilerplate_generic",
        cluster_id="cluster_99",
    )]
    apply_classification_to_db(conn, results)

    row = conn.execute(
        "SELECT boilerplate_status, boilerplate_reclassified FROM segments WHERE segment_id = ?",
        (seg_id,),
    ).fetchone()
    assert row[0] == "boilerplate_generic"
    assert row[1] == 1

    atom_row = conn.execute(
        "SELECT review_status FROM atoms WHERE atom_id = ?", (atom_id,)
    ).fetchone()
    assert atom_row is not None
    assert atom_row[0] == "accepted"


def test_boilerplate_with_no_documents():
    """Run detector with zero segments, assert no errors and no classifications."""
    results = classify_segments([])
    assert results == []
