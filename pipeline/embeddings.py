"""Embedding model wrapper and build pipeline (Module G, Story 8.3).

Provides:
- EmbeddingModel: Lazy-loaded, CPU-only singleton wrapper around
  sentence-transformers/all-MiniLM-L6-v2.
- build_embeddings(): Computes and stores semantic vectors for all
  accepted atoms, with incremental skip/refresh logic.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import uuid
from datetime import datetime, timezone

import numpy as np

logger = logging.getLogger(__name__)

MODEL_VERSION = "all-MiniLM-L6-v2"
EMBEDDING_DIM = 384


class EmbeddingModel:
    """Lazy-loaded, CPU-only singleton for sentence embedding inference.

    The underlying SentenceTransformer model is not loaded until the first
    call to encode(). All inference runs inside torch.no_grad() context.
    Output is a numpy.float32 array of shape (384,).
    """

    _instance: EmbeddingModel | None = None
    _model = None

    def __new__(cls) -> EmbeddingModel:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def _load_model(self) -> None:
        if self._model is not None:
            return
        from sentence_transformers import SentenceTransformer

        self._model = SentenceTransformer(MODEL_VERSION, device="cpu")
        logger.info("Loaded SentenceTransformer model: %s", MODEL_VERSION)

    def encode(self, text: str) -> np.ndarray:
        """Encode a single text string into a 384-dim float32 vector.

        Args:
            text: The text to encode.

        Returns:
            numpy.ndarray of shape (384,) with dtype float32.
        """
        self._load_model()
        import torch

        with torch.no_grad():
            embedding = self._model.encode(text, convert_to_numpy=True)
        return embedding.astype(np.float32)


def build_embeddings(
    conn: sqlite3.Connection,
    rebuild_all: bool = False,
) -> dict:
    """Compute and store embeddings for all accepted atoms.

    For each accepted atom:
    - Computes SHA-256 hash of text_canonical.
    - Checks atom_embeddings for existing row with matching atom_id and hash.
    - Skips if hash matches (unless rebuild_all=True).
    - Regenerates if hash differs (stale) or no row exists (new).
    - Stores embedding as raw float32 BLOB via INSERT OR REPLACE.

    All writes are wrapped in a single transaction.

    Args:
        conn: Open SQLite connection with migrations 001-007 applied.
        rebuild_all: If True, regenerate all embeddings regardless of hash.

    Returns:
        Summary dict with keys: total_atoms, new, refreshed, skipped.
    """
    model = EmbeddingModel()

    # Fetch all accepted atoms
    rows = conn.execute(
        "SELECT atom_id, text_canonical FROM atoms WHERE review_status = 'accepted'"
    ).fetchall()

    total_atoms = len(rows)
    new_count = 0
    refreshed_count = 0
    skipped_count = 0

    # Fetch existing embeddings for comparison
    existing = {}
    for row in conn.execute(
        "SELECT atom_id, text_canonical_hash, generated_at FROM atom_embeddings"
    ).fetchall():
        existing[row[0]] = {"hash": row[1], "generated_at": row[2]}

    # Process each atom
    for atom_id, text_canonical in rows:
        text_hash = hashlib.sha256(text_canonical.encode()).hexdigest()

        if atom_id in existing and not rebuild_all:
            if existing[atom_id]["hash"] == text_hash:
                # Hash matches — skip
                skipped_count += 1
                logger.debug("skip atom_id=%s model=%s", atom_id, MODEL_VERSION)
                continue
            else:
                action = "refresh"
        elif atom_id in existing and rebuild_all:
            action = "refresh"
        else:
            action = "new"

        # Generate embedding
        embedding = model.encode(text_canonical)
        embedding_blob = embedding.tobytes()
        now = datetime.now(timezone.utc).isoformat()

        conn.execute(
            """INSERT OR REPLACE INTO atom_embeddings
               (embedding_id, atom_id, embedding, text_canonical_hash, model_version, generated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                str(uuid.uuid4()),
                atom_id,
                embedding_blob,
                text_hash,
                MODEL_VERSION,
                now,
            ),
        )

        if action == "new":
            new_count += 1
            logger.info("new atom_id=%s model=%s", atom_id, MODEL_VERSION)
        else:
            refreshed_count += 1
            logger.info("refresh atom_id=%s model=%s", atom_id, MODEL_VERSION)

    conn.commit()

    summary = {
        "total_atoms": total_atoms,
        "new": new_count,
        "refreshed": refreshed_count,
        "skipped": skipped_count,
    }
    logger.info("build_embeddings complete: %s", summary)
    return summary
