"""Embedding model wrapper and build pipeline.

Provides:
- EmbeddingModel: Lazy-loaded singleton around all-MiniLM-L6-v2
- build_embeddings: Batch-generate embeddings for accepted atoms
- embed_query: Generate a query embedding from arbitrary text
- compute_and_store_jd_embedding: Lazy JD embedding with DB caching
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import sqlite3
import uuid

import numpy as np

logger = logging.getLogger(__name__)

MODEL_NAME = "all-MiniLM-L6-v2"
EMBEDDING_DIM = 384


class EmbeddingModel:
    """Lazy-loaded singleton wrapper around sentence-transformers/all-MiniLM-L6-v2.

    CPU-only, deterministic (torch.no_grad), 384-dimensional float32 output.
    """

    _instance: EmbeddingModel | None = None
    _model = None

    def __new__(cls) -> EmbeddingModel:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def _load(self):
        if self._model is None:
            import torch
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(MODEL_NAME, device="cpu")
            self._model.eval()
            logger.info("Loaded embedding model: %s", MODEL_NAME)

    def encode(self, text: str) -> np.ndarray:
        """Encode a single text string into a 384-dim float32 vector."""
        self._load()
        import torch

        with torch.no_grad():
            embedding = self._model.encode(text, convert_to_numpy=True)
        return embedding.astype(np.float32)


def build_embeddings(
    conn: sqlite3.Connection,
    rebuild_all: bool = False,
) -> dict:
    """Generate embeddings for all accepted atoms.

    Args:
        conn: SQLite connection with migrations applied.
        rebuild_all: If True, regenerate all embeddings regardless of hash state.

    Returns:
        Summary dict: {"total_atoms": N, "new": N, "refreshed": N, "skipped": N}
    """
    model = EmbeddingModel()

    rows = conn.execute(
        "SELECT atom_id, text_canonical FROM atoms WHERE review_status = 'accepted'"
        " AND (retirement_status IS NULL)"
    ).fetchall()

    total = len(rows)
    new_count = 0
    refreshed_count = 0
    skipped_count = 0

    for atom_id, text_canonical in rows:
        text_hash = hashlib.sha256(text_canonical.encode()).hexdigest()

        existing = conn.execute(
            "SELECT embedding_id, text_canonical_hash FROM atom_embeddings WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()

        if existing and not rebuild_all:
            _, existing_hash = existing
            if existing_hash == text_hash:
                skipped_count += 1
                logger.debug("skip atom_id=%s (hash unchanged)", atom_id)
                continue
            action = "refresh"
        elif existing:
            action = "refresh"
        else:
            action = "new"

        embedding = model.encode(text_canonical)
        embedding_blob = embedding.tobytes()
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        embedding_id = str(uuid.uuid4())

        conn.execute(
            """INSERT OR REPLACE INTO atom_embeddings
               (embedding_id, atom_id, embedding, text_canonical_hash, model_version, generated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (embedding_id, atom_id, embedding_blob, text_hash, MODEL_NAME, now),
        )
        conn.commit()

        if action == "new":
            new_count += 1
        else:
            refreshed_count += 1

        logger.debug("%s atom_id=%s model=%s", action, atom_id, MODEL_NAME)

    return {
        "total_atoms": total,
        "new": new_count,
        "refreshed": refreshed_count,
        "skipped": skipped_count,
    }


def embed_query(text: str) -> np.ndarray:
    """Generate a 384-dim float32 query embedding from arbitrary text.

    Args:
        text: The text to embed (e.g., concatenated must_haves + keywords).

    Returns:
        numpy array of shape (384,) with dtype float32.
    """
    model = EmbeddingModel()
    return model.encode(text)


def compute_and_store_jd_embedding(
    conn: sqlite3.Connection,
    application_id: str,
) -> np.ndarray:
    """Compute or retrieve the cached JD embedding for an application.

    If jd_embedding is already stored (non-NULL), deserializes and returns it.
    Otherwise, generates from must_haves + keywords, stores in DB, and returns.

    Args:
        conn: SQLite connection with migrations applied.
        application_id: The application_id to look up in application_analysis.

    Returns:
        numpy array of shape (384,) with dtype float32.

    Raises:
        ValueError: If no application_analysis row exists for the given ID.
    """
    row = conn.execute(
        "SELECT must_haves, keywords, jd_embedding FROM application_analysis WHERE application_id = ?",
        (application_id,),
    ).fetchone()

    if row is None:
        raise ValueError(f"No application_analysis found for application_id={application_id}")

    must_haves_raw, keywords_raw, jd_embedding_blob = row

    if jd_embedding_blob is not None:
        return np.frombuffer(jd_embedding_blob, dtype=np.float32).copy()

    must_haves = json.loads(must_haves_raw)
    keywords = json.loads(keywords_raw)
    query_text = " ".join(must_haves) + " " + " ".join(keywords)

    embedding = embed_query(query_text)

    conn.execute(
        "UPDATE application_analysis SET jd_embedding = ? WHERE application_id = ?",
        (embedding.tobytes(), application_id),
    )
    conn.commit()

    return embedding
