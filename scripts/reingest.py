#!/usr/bin/env python3
"""Re-ingestion script — clears stale data, re-runs ingestion with OCR, atomises, dedups.

Designed to be run externally (outside Claude Code) so that `claude -p`
subprocess calls from the atomizer don't nest inside the parent session.

Outputs:
  - Console log (INFO)
  - data/reingest.log (DEBUG)
  - data/reingest_report.json (machine-readable summary)
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

# Ensure project root is on sys.path so `pipeline` is importable
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.atomizer import atomize
from pipeline.boilerplate import SegmentInfo, apply_classification_to_db, classify_segments
from pipeline.config import Settings
from pipeline.db.migrator import get_connection, run_migrations
from pipeline.dedup import run_dedup
from pipeline.ingest import run_ingestion

logger = logging.getLogger("reingest")


def _make_progress_writer(progress_file: Path, start_time: float):
    """Return a callback that writes atomization progress to a JSON file."""
    def _write(stats: dict, total: int) -> None:
        elapsed = time.time() - start_time
        rate = stats["segments_processed"] / elapsed if elapsed > 0 else 0
        remaining = (total - stats["segments_processed"]) / rate if rate > 0 else 0
        data = {
            "stage": "atomization",
            **stats,
            "segments_total": total,
            "percent_complete": round(100 * stats["segments_processed"] / total, 1) if total else 0,
            "elapsed_seconds": round(elapsed, 1),
            "estimated_remaining_seconds": round(remaining, 1),
        }
        progress_file.write_text(json.dumps(data, indent=2) + "\n")
    return _write


def _setup_logging(log_file: Path) -> None:
    """Configure dual logging: console (INFO) + file (DEBUG)."""
    log_file.parent.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    # Console handler
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    root.addHandler(ch)

    # File handler
    fh = logging.FileHandler(log_file, mode="w")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )
    root.addHandler(fh)


def _clear_failed_atomizations(conn) -> int:
    """Delete all records from failed_atomization. Returns count deleted."""
    count = conn.execute("SELECT COUNT(*) FROM failed_atomization").fetchone()[0]
    if count:
        conn.execute("DELETE FROM failed_atomization")
        conn.commit()
    return count


def _clear_artifacts_without_text(conn) -> int:
    """Delete artifacts (and their segments) where text_raw is empty.

    These are the scanned PDFs that yielded no text before OCR was added.
    Re-ingestion will re-process them with OCR.
    """
    rows = conn.execute(
        "SELECT artifact_id FROM artifacts"
        " WHERE TRIM(REPLACE(REPLACE(REPLACE(text_raw, X'0C', ''), char(10), ''), char(13), '')) = ''"
        "    OR text_raw IS NULL"
    ).fetchall()
    if not rows:
        return 0

    ids = [r[0] for r in rows]
    placeholders = ",".join("?" for _ in ids)

    # Delete segments first (FK constraint)
    conn.execute(f"DELETE FROM segments WHERE artifact_id IN ({placeholders})", ids)
    # Delete the empty artifacts so they get re-hashed and re-ingested
    # We also need to remove the file_hash entry so ingestion doesn't skip them
    conn.execute(f"DELETE FROM artifacts WHERE artifact_id IN ({placeholders})", ids)
    conn.commit()
    return len(ids)


def _db_counts(conn) -> dict:
    """Snapshot of key table counts."""
    tables = ["artifacts", "segments", "atoms", "atom_sources", "failed_atomization"]
    counts = {}
    for t in tables:
        counts[t] = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: S608
    return counts


def main() -> None:
    settings = Settings()
    db_path = settings.db_path_resolved
    inbox_path = settings.inbox_path_resolved
    data_dir = db_path.parent
    log_file = data_dir / "reingest.log"
    report_file = data_dir / "reingest_report.json"

    _setup_logging(log_file)

    logger.info("=== Re-ingestion pipeline starting ===")
    logger.info("DB: %s", db_path)
    logger.info("Inbox: %s", inbox_path)

    t0 = time.time()
    report: dict = {"stages": {}}

    # Ensure migrations applied
    run_migrations(str(db_path))

    conn = get_connection(str(db_path))
    try:
        before = _db_counts(conn)
        report["before"] = before
        logger.info("Before: %s", before)

        # Stage 0: Clear stale data
        cleared_failures = _clear_failed_atomizations(conn)
        cleared_empty = _clear_artifacts_without_text(conn)
        report["stages"]["clear"] = {
            "failed_atomization_deleted": cleared_failures,
            "empty_artifacts_deleted": cleared_empty,
        }
        logger.info(
            "Cleared %d failed_atomization records, %d empty artifacts",
            cleared_failures,
            cleared_empty,
        )
    finally:
        conn.close()

    # Stage 1: Re-ingest (picks up OCR-enhanced text for scanned PDFs)
    logger.info("--- Stage 1: Ingestion ---")
    ingest_report = run_ingestion(inbox_path, db_path)
    report["stages"]["ingest"] = ingest_report
    logger.info("Ingestion: %s", ingest_report)

    # Stage 2: Boilerplate classification
    logger.info("--- Stage 2: Boilerplate ---")
    conn = get_connection(str(db_path))
    try:
        rows = conn.execute(
            "SELECT segment_id, artifact_id, segment_text FROM segments"
        ).fetchall()
        segments = [
            SegmentInfo(segment_id=r[0], artifact_id=r[1], text=r[2]) for r in rows
        ]
        bp_count = 0
        if segments:
            results = classify_segments(segments)
            apply_classification_to_db(conn, results)
            bp_count = len(results)
        report["stages"]["boilerplate"] = {"segments_classified": bp_count}
        logger.info("Boilerplate: classified %d segments", bp_count)
    finally:
        conn.close()

    # Stage 3: Atomization (idempotent — skips already-atomized segments)
    logger.info("--- Stage 3: Atomization (max_workers=%d) ---", settings.max_workers)
    conn = get_connection(str(db_path))
    try:
        progress_file = data_dir / "reingest_progress.json"
        progress_writer = _make_progress_writer(progress_file, time.time())
        atom_stats = atomize(
            conn,
            max_workers=settings.max_workers,
            on_progress=progress_writer,
        )
        report["stages"]["atomize"] = atom_stats
        logger.info("Atomization: %s", atom_stats)
    finally:
        conn.close()

    # Stage 4: Deduplication
    logger.info("--- Stage 4: Dedup ---")
    conn = get_connection(str(db_path))
    try:
        dedup_stats = run_dedup(conn)
        report["stages"]["dedup"] = dedup_stats
        logger.info("Dedup: %s", dedup_stats)
    finally:
        conn.close()

    # Final snapshot
    conn = get_connection(str(db_path))
    try:
        after = _db_counts(conn)
        report["after"] = after
        logger.info("After: %s", after)
    finally:
        conn.close()

    elapsed = round(time.time() - t0, 1)
    report["elapsed_seconds"] = elapsed

    # Write JSON report
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(json.dumps(report, indent=2) + "\n")
    logger.info("Report written to %s", report_file)
    logger.info("=== Re-ingestion complete in %.1fs ===", elapsed)


if __name__ == "__main__":
    main()
