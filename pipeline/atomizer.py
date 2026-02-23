"""Atomization orchestrator.

Queries non-boilerplate segments from the database, invokes the LLM to extract
structured career atoms, validates output against the Pydantic schema, and
stores valid atoms or quarantines failures.

LLM invocations run in parallel via ThreadPoolExecutor. All DB writes remain
on the main thread (sequential) so no WAL mode or thread-safety changes needed.
"""

from __future__ import annotations

import datetime
import json
import logging
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from pydantic import ValidationError

from .llm import LLMInvocationError, LLMParseError, invoke, load_prompt
from .models import AtomizerOutput

logger = logging.getLogger(__name__)

ATOMIZER_PROMPT = "atomizer_v1.md"

# Segment types eligible for atomization
ATOMIZABLE_SEGMENT_TYPES = ("bullet", "paragraph")

# Boilerplate status values that should be skipped
SKIP_BOILERPLATE = ("boilerplate_generic",)


def _fetch_segments(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Query non-boilerplate segments eligible for atomization.

    Uses a LEFT JOIN anti-join on atom_sources to skip segments that already
    have atoms, making atomize() safe to re-run (idempotent).
    """
    placeholders_type = ",".join("?" for _ in ATOMIZABLE_SEGMENT_TYPES)
    placeholders_skip = ",".join("?" for _ in SKIP_BOILERPLATE)
    query = f"""
        SELECT s.segment_id, s.artifact_id, s.segment_text, s.segment_type,
               s.boilerplate_status, s.start_offset, s.end_offset
        FROM segments s
        LEFT JOIN atom_sources asrc ON s.segment_id = asrc.segment_id
        WHERE s.segment_type IN ({placeholders_type})
          AND s.boilerplate_status NOT IN ({placeholders_skip})
          AND asrc.segment_id IS NULL
    """
    params = list(ATOMIZABLE_SEGMENT_TYPES) + list(SKIP_BOILERPLATE)
    rows = conn.execute(query, params).fetchall()
    columns = [
        "segment_id", "artifact_id", "segment_text", "segment_type",
        "boilerplate_status", "start_offset", "end_offset",
    ]
    return [dict(zip(columns, row)) for row in rows]


def _invoke_segment(
    segment: dict[str, Any],
    prompt_name: str,
    claude_cli: str | None,
    json_schema: dict,
) -> tuple[str, Any]:
    """Worker: invoke LLM for one segment. No DB access — thread-safe."""
    try:
        result = invoke(
            prompt_name,
            {
                "segment_id": segment["segment_id"],
                "artifact_id": segment["artifact_id"],
                "segment_text": segment["segment_text"],
            },
            claude_cli=claude_cli,
            json_schema=json_schema,
        )
        return ("ok", result)
    except (LLMParseError, LLMInvocationError) as exc:
        return ("error", exc)


def _store_atom(
    conn: sqlite3.Connection,
    candidate: Any,
    segment: dict[str, Any],
) -> str:
    """Insert a validated atom candidate into the atoms and atom_sources tables.

    Returns the generated atom_id.
    """
    atom_id = str(uuid.uuid4())
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    conn.execute(
        """INSERT INTO atoms (
            atom_id, atom_type, text_canonical, domain_tags, tool_tags,
            strength_score, evidence_refs, review_status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
        (
            atom_id,
            candidate.atom_type.value,
            candidate.text_canonical,
            json.dumps(candidate.domain_tags),
            json.dumps(candidate.tool_tags),
            candidate.strength_score,
            json.dumps([ref.model_dump() for ref in candidate.evidence_refs]),
            now,
            now,
        ),
    )

    # Insert atom_sources for each evidence ref
    for ref in candidate.evidence_refs:
        conn.execute(
            """INSERT INTO atom_sources (
                atom_id, segment_id, artifact_id, start_offset, end_offset, quote
            ) VALUES (?, ?, ?, ?, ?, ?)""",
            (
                atom_id,
                ref.segment_id,
                ref.artifact_id,
                ref.char_offset_start,
                ref.char_offset_end,
                ref.quote,
            ),
        )

    return atom_id


def _store_failure(
    conn: sqlite3.Connection,
    segment: dict[str, Any],
    raw_output: str,
    error_message: str,
    prompt_file: str,
    prompt_hash: str,
) -> None:
    """Insert a failed atomization record."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO failed_atomization (
            segment_id, artifact_id, prompt_file, prompt_version,
            raw_output, schema_error, failed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            segment["segment_id"],
            segment["artifact_id"],
            prompt_file,
            prompt_hash,
            raw_output,
            error_message,
            now,
        ),
    )


def atomize(
    conn: sqlite3.Connection,
    *,
    claude_cli: str | None = None,
    max_workers: int = 4,
    on_progress: Callable[[dict[str, int], int], None] | None = None,
    limit: int | None = None,
) -> dict[str, int]:
    """Run atomization on all eligible segments in the database.

    Args:
        conn: SQLite connection with migrations already applied.
        claude_cli: Optional path to claude CLI (for testing).
        max_workers: Number of concurrent LLM subprocess calls.
        on_progress: Callback(stats, total) invoked after each segment completes.
        limit: If set, process only the first N eligible segments.

    Returns:
        Dict with counts: {'atoms_created': N, 'segments_processed': N,
                           'failures': N}
    """
    segments = _fetch_segments(conn)
    if limit is not None:
        segments = segments[:limit]

    # Get prompt metadata for failure logging
    _, prompt_path, prompt_hash = load_prompt(ATOMIZER_PROMPT)

    json_schema = AtomizerOutput.model_json_schema()

    stats: dict[str, int] = {
        "atoms_created": 0,
        "segments_processed": 0,
        "failures": 0,
    }
    total = len(segments)

    if total == 0:
        return stats

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(_invoke_segment, seg, ATOMIZER_PROMPT, claude_cli, json_schema): seg
            for seg in segments
        }

        for future in as_completed(futures):
            segment = futures[future]
            stats["segments_processed"] += 1
            status, data = future.result()

            if status == "ok":
                raw_output = json.dumps(data)
                try:
                    output = AtomizerOutput.model_validate(data)
                    for candidate in output.candidates:
                        _store_atom(conn, candidate, segment)
                        stats["atoms_created"] += 1
                    conn.commit()
                except ValidationError as exc:
                    logger.warning(
                        "Schema validation failed for segment %s: %s",
                        segment["segment_id"], exc,
                    )
                    _store_failure(conn, segment, raw_output, str(exc), prompt_path, prompt_hash)
                    conn.commit()
                    stats["failures"] += 1
            else:
                exc = data
                if isinstance(exc, LLMParseError):
                    logger.warning("LLM parse error for segment %s: %s", segment["segment_id"], exc)
                    _store_failure(conn, segment, str(exc), str(exc), prompt_path, prompt_hash)
                else:
                    logger.error("LLM invocation error for segment %s: %s", segment["segment_id"], exc)
                    _store_failure(conn, segment, "", str(exc), prompt_path, prompt_hash)
                conn.commit()
                stats["failures"] += 1

            # Progress callback
            if on_progress:
                on_progress(stats, total)

            # Periodic logging
            if stats["segments_processed"] % 10 == 0 or stats["segments_processed"] == total:
                logger.info(
                    "Atomization progress: %d/%d (%.0f%%) — %d atoms, %d failures",
                    stats["segments_processed"], total,
                    100 * stats["segments_processed"] / total,
                    stats["atoms_created"], stats["failures"],
                )

            # Circuit breaker: stop early if failure rate is unsustainable
            if (stats["segments_processed"] >= 20
                    and stats["failures"] > stats["segments_processed"] * 0.5):
                logger.error(
                    "Circuit breaker: failure rate %.0f%% (%d/%d) — cancelling remaining work",
                    100 * stats["failures"] / stats["segments_processed"],
                    stats["failures"], stats["segments_processed"],
                )
                for f in futures:
                    f.cancel()
                break

    return stats
