"""Deduplication pass for career atoms.

Runs as a post-atomization pass over atoms with review_status='pending'.
Two strategies:

1. Exact duplicates — SHA-256 hash of text_canonical. Atoms sharing the same
   hash are exact duplicates. The earliest-created atom survives; later
   duplicates are marked review_status='duplicate' and their evidence_refs
   are merged into the survivor.

2. Near-duplicates — 64-bit SimHash on text_canonical (word unigrams, equal
   weight). Pairs with Hamming distance <= configurable threshold (default 3)
   are flagged as near_duplicate with suggested_merge_target pointing to
   each other.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import re
import sqlite3
from collections import defaultdict

logger = logging.getLogger(__name__)

DEFAULT_SIMHASH_THRESHOLD = 3


def _tokenize(text: str) -> list[str]:
    """Split text into lowercase word tokens (unigrams)."""
    return re.findall(r"[a-z0-9]+", text.lower())


def simhash(text: str, hashbits: int = 64) -> int:
    """Compute a 64-bit SimHash fingerprint from word unigrams.

    Each token is hashed with MD5 (truncated to hashbits), then weighted
    equally (+1/-1 per bit position). Final fingerprint is the sign of
    each bit's accumulated weight.
    """
    tokens = _tokenize(text)
    if not tokens:
        return 0

    weights = [0] * hashbits

    for token in tokens:
        h = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) & ((1 << hashbits) - 1)
        for i in range(hashbits):
            if h & (1 << i):
                weights[i] += 1
            else:
                weights[i] -= 1

    fingerprint = 0
    for i in range(hashbits):
        if weights[i] > 0:
            fingerprint |= (1 << i)
    return fingerprint


def hamming_distance(a: int, b: int) -> int:
    """Compute the Hamming distance between two integers (popcount of XOR)."""
    return bin(a ^ b).count("1")


def _fetch_pending_atoms(conn: sqlite3.Connection) -> list[dict]:
    """Fetch all atoms with review_status='pending', ordered by created_at."""
    rows = conn.execute(
        """SELECT atom_id, text_canonical, evidence_refs, created_at
           FROM atoms
           WHERE review_status = 'pending'
           ORDER BY created_at ASC"""
    ).fetchall()
    columns = ["atom_id", "text_canonical", "evidence_refs", "created_at"]
    return [dict(zip(columns, row)) for row in rows]


def _text_hash(text: str) -> str:
    """SHA-256 hash of text_canonical for exact duplicate detection."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _merge_evidence_refs(existing_json: str, new_json: str) -> str:
    """Merge two JSON evidence_refs arrays, deduplicating by (artifact_id, segment_id)."""
    existing = json.loads(existing_json)
    new = json.loads(new_json)

    seen = set()
    merged = []
    for ref in existing + new:
        key = (ref.get("artifact_id"), ref.get("segment_id"))
        if key not in seen:
            seen.add(key)
            merged.append(ref)

    return json.dumps(merged)


def run_dedup(
    conn: sqlite3.Connection,
    *,
    simhash_threshold: int = DEFAULT_SIMHASH_THRESHOLD,
) -> dict[str, int]:
    """Run deduplication pass on all pending atoms.

    Args:
        conn: SQLite connection with migrations applied.
        simhash_threshold: Maximum Hamming distance for near-duplicate
            detection (default 3).

    Returns:
        Dict with counts: {'exact_duplicates': N, 'near_duplicates': N,
                           'atoms_processed': N}
    """
    atoms = _fetch_pending_atoms(conn)

    stats = {
        "exact_duplicates": 0,
        "near_duplicates": 0,
        "atoms_processed": len(atoms),
    }

    if not atoms:
        return stats

    # --- Phase 1: Exact dedup via SHA-256 of text_canonical ---
    hash_groups: dict[str, list[dict]] = defaultdict(list)
    for atom in atoms:
        h = _text_hash(atom["text_canonical"])
        hash_groups[h].append(atom)

    # Track atom_ids that were marked as exact duplicates (skip in near-dedup)
    exact_dup_ids: set[str] = set()
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    for h, group in hash_groups.items():
        if len(group) < 2:
            continue

        # Survivor is first (earliest created_at, already sorted)
        survivor = group[0]
        duplicates = group[1:]

        # Merge evidence_refs from all duplicates into survivor
        merged_refs = survivor["evidence_refs"]
        for dup in duplicates:
            merged_refs = _merge_evidence_refs(merged_refs, dup["evidence_refs"])

        conn.execute(
            "UPDATE atoms SET evidence_refs = ?, updated_at = ? WHERE atom_id = ?",
            (merged_refs, now, survivor["atom_id"]),
        )

        for dup in duplicates:
            conn.execute(
                "UPDATE atoms SET review_status = 'duplicate', updated_at = ? WHERE atom_id = ?",
                (now, dup["atom_id"]),
            )
            exact_dup_ids.add(dup["atom_id"])
            stats["exact_duplicates"] += 1

    # --- Phase 2: Near-duplicate detection via SimHash ---
    # Only consider atoms still pending (not exact duplicates)
    remaining = [a for a in atoms if a["atom_id"] not in exact_dup_ids]

    # Compute SimHash for each remaining atom
    fingerprints = [(atom, simhash(atom["text_canonical"])) for atom in remaining]

    # Track already-flagged pairs to avoid redundant updates
    flagged: set[str] = set()

    for i in range(len(fingerprints)):
        for j in range(i + 1, len(fingerprints)):
            atom_a, hash_a = fingerprints[i]
            atom_b, hash_b = fingerprints[j]
            dist = hamming_distance(hash_a, hash_b)

            if dist <= simhash_threshold and dist > 0:
                aid_a = atom_a["atom_id"]
                aid_b = atom_b["atom_id"]

                if aid_a not in flagged:
                    conn.execute(
                        """UPDATE atoms
                           SET review_status = 'near_duplicate',
                               suggested_merge_target = ?,
                               updated_at = ?
                           WHERE atom_id = ?""",
                        (aid_b, now, aid_a),
                    )
                    flagged.add(aid_a)

                if aid_b not in flagged:
                    conn.execute(
                        """UPDATE atoms
                           SET review_status = 'near_duplicate',
                               suggested_merge_target = ?,
                               updated_at = ?
                           WHERE atom_id = ?""",
                        (aid_a, now, aid_b),
                    )
                    flagged.add(aid_b)

                stats["near_duplicates"] += 1

    conn.commit()
    return stats
