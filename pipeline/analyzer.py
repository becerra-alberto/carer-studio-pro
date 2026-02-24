"""JD Analyzer module (Module C).

Analyzes a captured job description by invoking the JD analyzer LLM prompt,
validates the output against the ApplicationAnalysis Pydantic model, and
writes a draft analysis record to the application_analysis table.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import sqlite3
from typing import Any

from pydantic import ValidationError

from .llm import LLMInvocationError, LLMParseError, invoke, load_prompt
from .models.analysis import ApplicationAnalysis

logger = logging.getLogger(__name__)

JD_ANALYZER_PROMPT = "jd_analyzer_v1.md"
MODEL_IDENTIFIER = "claude"


def analyze_jd(
    conn: sqlite3.Connection,
    application_id: str,
    *,
    claude_cli: str | None = None,
    skip_hitl: bool = False,
    no_cache: bool = False,
) -> dict[str, Any]:
    """Analyze a captured job description and store a draft analysis record.

    Args:
        conn: SQLite connection with migrations already applied.
        application_id: UUID of the application to analyze.
        claude_cli: Optional path to the claude CLI binary (for testing).
        skip_hitl: Reserved for future HITL gate integration (unused here).

    Returns:
        Dict containing all fields of the written application_analysis record.

    Raises:
        ValueError: If the application is not found or has a missing/empty description,
                    company, or job_title.
        LLMInvocationError: If the claude -p subprocess exits with a non-zero code.
        LLMParseError: If the LLM output cannot be parsed as valid JSON.
        ValidationError: If the parsed JSON fails ApplicationAnalysis validation
                         (e.g., empty must_haves, invalid rubric weights).
    """
    # --- Step 1: Fetch application record ---
    row = conn.execute(
        "SELECT description, company, job_title FROM applications WHERE application_id = ?",
        (application_id,),
    ).fetchone()

    if row is None:
        raise ValueError(f"Application not found: {application_id!r}")

    description, company, job_title = row

    if not description or not description.strip():
        raise ValueError(
            f"Application {application_id!r} has no job description; cannot analyze."
        )
    if not company or not company.strip():
        raise ValueError(
            f"Application {application_id!r} has a NULL or empty company; cannot analyze."
        )
    if not job_title or not job_title.strip():
        raise ValueError(
            f"Application {application_id!r} has a NULL or empty job_title; cannot analyze."
        )

    # --- Step 2: Load prompt (for prompt_hash computation) ---
    _, prompt_path, prompt_hash = load_prompt(JD_ANALYZER_PROMPT)

    # --- Step 3: Invoke LLM ---
    logger.info(
        "Invoking JD analyzer for application_id=%s prompt=%s",
        application_id,
        prompt_path,
    )
    result = invoke(
        JD_ANALYZER_PROMPT,
        {
            "jd_text": description,
            "company": company,
            "job_title": job_title,
        },
        claude_cli=claude_cli,
        json_schema=ApplicationAnalysis.model_json_schema(),
        conn=conn,
        no_cache=no_cache,
    )

    # --- Step 4: Inject application_id and validate ---
    result["application_id"] = application_id
    analysis = ApplicationAnalysis.model_validate(result)

    # --- Step 5: Compute analysis_version ---
    analysis_version = hashlib.sha256(
        f"{prompt_hash}:{MODEL_IDENTIFIER}".encode("utf-8")
    ).hexdigest()

    # --- Step 6: Check for existing analysis (idempotency guard) ---
    existing = conn.execute(
        "SELECT 1 FROM application_analysis WHERE application_id = ?",
        (application_id,),
    ).fetchone()
    if existing is not None:
        raise ValueError(
            f"Analysis already exists for application {application_id!r}. "
            f"Delete the existing record before re-analyzing."
        )

    # --- Step 7: Write to DB ---
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    conn.execute(
        """
        INSERT INTO application_analysis (
            application_id, role_archetype, seniority_level, status,
            rubric, must_haves, nice_to_haves, keywords,
            company_context, role_summary, analysis_version,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(analysis.application_id),
            analysis.role_archetype.value,
            analysis.seniority_level.value,
            analysis.status.value,
            json.dumps(analysis.rubric.model_dump()),
            json.dumps(analysis.must_haves),
            json.dumps(analysis.nice_to_haves),
            json.dumps(analysis.keywords),
            analysis.company_context,
            analysis.role_summary,
            analysis_version,
            now,
            now,
        ),
    )
    conn.commit()

    logger.info(
        "JD analysis complete: application_id=%s analysis_version=%s status=draft",
        application_id,
        analysis_version,
    )

    # --- Step 8: Return the stored record ---
    return {
        "application_id": str(analysis.application_id),
        "role_archetype": analysis.role_archetype.value,
        "seniority_level": analysis.seniority_level.value,
        "status": analysis.status.value,
        "rubric": analysis.rubric.model_dump(),
        "must_haves": analysis.must_haves,
        "nice_to_haves": analysis.nice_to_haves,
        "keywords": analysis.keywords,
        "company_context": analysis.company_context,
        "role_summary": analysis.role_summary,
        "analysis_version": analysis_version,
        "created_at": now,
        "updated_at": now,
    }


def run_async_worker(
    task_id: str,
    application_id: str,
    db_path: str,
    *,
    claude_cli: str | None = None,
) -> None:
    """Background worker for async JD analysis.

    Opens its own DB connection, runs migrations, performs the analysis,
    and updates the background_tasks row with the outcome.  Designed to
    be invoked in a subprocess via ``python -m pipeline.analyzer``.

    Args:
        task_id: UUID of the background_tasks row to update.
        application_id: UUID of the application to analyze.
        db_path: Absolute path to the SQLite database file.
        claude_cli: Optional path to the claude CLI binary (for testing).
    """
    from .db.migrator import get_connection, run_migrations
    from server.tasks import update_task_status

    run_migrations(db_path)
    conn = get_connection(db_path)
    try:
        update_task_status(conn, task_id, "running")

        result = analyze_jd(conn, application_id, claude_cli=claude_cli)

        update_task_status(conn, task_id, "completed", result={
            "application_id": result["application_id"],
            "role_summary": result.get("role_summary", ""),
            "analysis_version": result.get("analysis_version", ""),
        })
    except Exception as e:
        logger.exception("Async analysis failed for task_id=%s", task_id)
        try:
            update_task_status(conn, task_id, "failed", result={"error": str(e)})
        except Exception:
            logger.exception("Failed to update task status to failed for task_id=%s", task_id)
    finally:
        conn.close()


if __name__ == "__main__":
    import argparse as _argparse
    import sys as _sys

    _parser = _argparse.ArgumentParser(
        description="Background worker for async JD analysis.",
    )
    _parser.add_argument("--task-id", required=True)
    _parser.add_argument("--application-id", required=True)
    _parser.add_argument("--db", required=True)
    _parser.add_argument("--claude-cli", default=None)
    _args = _parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    run_async_worker(
        _args.task_id,
        _args.application_id,
        _args.db,
        claude_cli=_args.claude_cli,
    )
