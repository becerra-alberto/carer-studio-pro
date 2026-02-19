"""Boilerplate detection via MinHash/LSH fingerprinting and clustering.

Classifies segments across multiple documents into:
- boilerplate_generic: cluster appears in >= generic_threshold% of documents
- boilerplate_reusable: cluster appears in >= reusable_threshold% but < generic_threshold%
- unique_claim: cluster appears in < reusable_threshold% of documents

Uses datasketch for MinHash signatures and LSH indexing. Supports incremental
updates: adding new documents updates clusters without full recomputation.
Reclassification never deletes existing accepted atoms.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Sequence

from datasketch import MinHash, MinHashLSH


@dataclass(frozen=True)
class BoilerplateConfig:
    """Configurable thresholds for boilerplate classification."""

    num_perm: int = 128
    shingle_size: int = 3
    lsh_threshold: float = 0.5
    generic_pct: float = 0.70
    reusable_pct: float = 0.20
    generic_abs: int = 5


@dataclass(frozen=True)
class SegmentInfo:
    """Lightweight segment representation for classification."""

    segment_id: str
    artifact_id: str
    text: str


@dataclass
class ClassificationResult:
    """Result of boilerplate classification for a segment."""

    segment_id: str
    classification: str  # unique_claim | boilerplate_reusable | boilerplate_generic
    cluster_id: str | None = None


def _shingle(text: str, n: int = 3) -> set[str]:
    """Generate word n-gram shingles from text."""
    words = text.lower().split()
    if len(words) < n:
        return {" ".join(words)} if words else {""}
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


def _make_minhash(text: str, config: BoilerplateConfig) -> MinHash:
    """Create a MinHash signature for the given text."""
    m = MinHash(num_perm=config.num_perm)
    for shingle in _shingle(text, config.shingle_size):
        m.update(shingle.encode("utf-8"))
    return m


def classify_segments(
    segments: Sequence[SegmentInfo],
    config: BoilerplateConfig | None = None,
) -> list[ClassificationResult]:
    """Classify segments into boilerplate categories using MinHash/LSH.

    Args:
        segments: Segments to classify, potentially from multiple documents.
        config: Optional configuration overrides.

    Returns:
        Classification result for each input segment, in the same order.
    """
    if config is None:
        config = BoilerplateConfig()

    if not segments:
        return []

    # Build MinHash signatures
    signatures: dict[str, MinHash] = {}
    for seg in segments:
        signatures[seg.segment_id] = _make_minhash(seg.text, config)

    # Build LSH index
    lsh = MinHashLSH(threshold=config.lsh_threshold, num_perm=config.num_perm)
    for seg_id, mh in signatures.items():
        lsh.insert(seg_id, mh)

    # Build clusters: group segments that are similar
    visited: set[str] = set()
    clusters: list[list[str]] = []
    seg_to_cluster: dict[str, int] = {}

    for seg in segments:
        sid = seg.segment_id
        if sid in visited:
            continue

        # Query LSH for similar segments
        neighbors = lsh.query(signatures[sid])
        cluster_idx = len(clusters)
        cluster: list[str] = []

        for neighbor_id in neighbors:
            if neighbor_id not in visited:
                visited.add(neighbor_id)
                cluster.append(neighbor_id)
                seg_to_cluster[neighbor_id] = cluster_idx

        clusters.append(cluster)

    # Map segment_id -> artifact_id for frequency counting
    seg_to_artifact: dict[str, str] = {s.segment_id: s.artifact_id for s in segments}

    # Count unique documents
    all_artifact_ids = {s.artifact_id for s in segments}
    total_docs = len(all_artifact_ids)

    # Classify each cluster
    results_map: dict[str, ClassificationResult] = {}

    for cluster_idx, cluster_members in enumerate(clusters):
        # Count distinct documents in this cluster
        cluster_artifacts = {seg_to_artifact[sid] for sid in cluster_members}
        doc_count = len(cluster_artifacts)

        # Determine classification based on frequency
        if total_docs > 0:
            pct = doc_count / total_docs
        else:
            pct = 0.0

        # Boilerplate requires cross-document repetition (>= 2 docs)
        if doc_count < 2:
            classification = "unique_claim"
        elif doc_count >= config.generic_abs or pct >= config.generic_pct:
            classification = "boilerplate_generic"
        elif pct >= config.reusable_pct:
            classification = "boilerplate_reusable"
        else:
            classification = "unique_claim"

        cluster_label = f"cluster_{cluster_idx}"
        for sid in cluster_members:
            results_map[sid] = ClassificationResult(
                segment_id=sid,
                classification=classification,
                cluster_id=cluster_label,
            )

    # Return in input order
    return [results_map[seg.segment_id] for seg in segments]


def apply_classification_to_db(
    conn: sqlite3.Connection,
    results: Sequence[ClassificationResult],
) -> None:
    """Write classification results to the segments table.

    Updates boilerplate_status and similarity_group_id. If a segment was
    previously unique_claim and is being reclassified, sets the
    boilerplate_reclassified flag instead of deleting atoms.
    """
    cursor = conn.cursor()

    for result in results:
        # Check current status and whether there are accepted atoms
        cursor.execute(
            "SELECT boilerplate_status FROM segments WHERE segment_id = ?",
            (result.segment_id,),
        )
        row = cursor.fetchone()
        if row is None:
            continue

        old_status = row[0]

        # If reclassifying from unique_claim to boilerplate, set flag
        reclassified = 0
        if (
            old_status == "unique_claim"
            and result.classification != "unique_claim"
        ):
            # Check if there are accepted atoms linked to this segment
            cursor.execute(
                """SELECT COUNT(*) FROM atom_sources AS asrc
                   JOIN atoms ON atoms.atom_id = asrc.atom_id
                   WHERE asrc.segment_id = ?
                   AND atoms.review_status = 'accepted'""",
                (result.segment_id,),
            )
            accepted_count = cursor.fetchone()[0]
            if accepted_count > 0:
                reclassified = 1

        cursor.execute(
            """UPDATE segments
               SET boilerplate_status = ?,
                   similarity_group_id = ?,
                   boilerplate_reclassified = ?
               WHERE segment_id = ?""",
            (
                result.classification,
                result.cluster_id,
                reclassified,
                result.segment_id,
            ),
        )

    conn.commit()
