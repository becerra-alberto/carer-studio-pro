"""E2E tests for Story 5.2 — Enrichment and Scoring API endpoints.

Tests GET /atoms/{id}/enrichment, GET /atoms/{id}/scores,
GET /atoms/enrichment/status, POST /atoms/enrich, POST /atoms/score,
and GET /tasks/{task_id} against a real running FastAPI server subprocess.

Follows the Phase 3 e2e pattern:
1. Starts FastAPI server as a subprocess with an isolated temp SQLite DB.
2. Sets CAREER_TEST_MODE=1 so the registry routes all intelligence stages
   through MockIntelligenceProvider (no real claude -p calls).
3. Seeds each test with fixture data via direct SQLite writes.
4. Sends HTTP requests using httpx.
5. Validates response status codes and JSON bodies against Pydantic models.
6. Tears down the server subprocess after the test suite.

Story 5.2 — AC1 through AC9.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from pipeline.db.migrator import run_migrations
from server.models import (
    AtomScoreResponse,
    BatchTriggerResponse,
    EnrichmentResponse,
    EnrichmentStatusResponse,
    TaskResponse,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Use a port different from Phase 2 (18100), Phase 3 (18101), and Playwright TS (18099).
TEST_PORT = 18102
BASE_URL = f"http://localhost:{TEST_PORT}"

# Project root — tests/e2e/test_enrichment_api.py → ../../
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATIONS_DIR = PROJECT_ROOT / "db" / "migrations"

# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _open_db(db_path: str) -> sqlite3.Connection:
    """Open SQLite connection for test data seeding.

    FK enforcement is intentionally OFF so tests can seed data without
    needing to satisfy all foreign key relationships.
    """
    return sqlite3.connect(db_path)


def _insert_atom(
    db_path: str,
    atom_id: str,
    text_canonical: str,
    atom_type: str = "achievement",
    review_status: str = "accepted",
) -> None:
    """Seed an atom row into the atoms table."""
    now = "2026-02-24T00:00:00+00:00"
    conn = _open_db(db_path)
    conn.execute(
        """INSERT INTO atoms
               (atom_id, role_id, atom_type, text_canonical,
                review_status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (atom_id, None, atom_type, text_canonical, review_status, now, now),
    )
    conn.commit()
    conn.close()


def _insert_enrichment(
    db_path: str,
    atom_id: str,
    *,
    enriched_text: str = "Enriched version of the atom.",
    enrichment_version: str = "enricher:test_v1",
    provider_name: str = "mock",
    model_id: str = "mock",
    review_verdict: str = "passed",
) -> str:
    """Seed an enriched_atoms row and return the enrichment_id."""
    enrichment_id = str(uuid.uuid4())
    now = "2026-02-24T00:00:00+00:00"
    conn = _open_db(db_path)
    conn.execute(
        """INSERT INTO enriched_atoms (
               enrichment_id, atom_id, enriched_text, enrichment_version,
               provider_name, model_id,
               score_technical_depth, score_commercial_relevance,
               score_seniority_signal, score_evidence_quality,
               score_clarity, score_overall,
               gap_labels, transformations_applied, support_flags,
               metric_placeholders, review_verdict, review_reasons,
               reviewer_provider, created_at, updated_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            enrichment_id,
            atom_id,
            enriched_text,
            enrichment_version,
            provider_name,
            model_id,
            3.0,  # score_technical_depth
            3.0,  # score_commercial_relevance
            3.0,  # score_seniority_signal
            3.0,  # score_evidence_quality
            3.0,  # score_clarity
            3.0,  # score_overall
            "[]",  # gap_labels
            "[]",  # transformations_applied
            "[]",  # support_flags
            "[]",  # metric_placeholders
            review_verdict,
            "[]",  # review_reasons
            provider_name,  # reviewer_provider
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()
    return enrichment_id


def _insert_score(
    db_path: str,
    atom_id: str,
    *,
    scorer_version: str = "scorer:test_v1",
    provider_name: str = "mock",
    model_id: str = "mock",
    technical_depth: float = 3.0,
    commercial_relevance: float = 3.0,
    seniority_signal: float = 3.0,
    evidence_quality: float = 3.0,
    clarity: float = 3.0,
    overall: float = 3.0,
) -> str:
    """Seed an atom_scores row and return the score_id."""
    score_id = str(uuid.uuid4())
    now = "2026-02-24T00:00:00+00:00"
    conn = _open_db(db_path)
    conn.execute(
        """INSERT INTO atom_scores (
               score_id, atom_id, scorer_version,
               provider_name, model_id,
               technical_depth, commercial_relevance,
               seniority_signal, evidence_quality,
               clarity, overall,
               gap_labels, rationale, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            score_id,
            atom_id,
            scorer_version,
            provider_name,
            model_id,
            technical_depth,
            commercial_relevance,
            seniority_signal,
            evidence_quality,
            clarity,
            overall,
            "[]",  # gap_labels
            json.dumps({
                "technical_depth": "Adequate technical detail.",
                "commercial_relevance": "Relevant to business context.",
                "seniority_signal": "Shows appropriate level.",
                "evidence_quality": "Good evidence provided.",
                "clarity": "Clear and concise.",
            }),
            now,
        ),
    )
    conn.commit()
    conn.close()
    return score_id


# ---------------------------------------------------------------------------
# Server lifecycle helpers
# ---------------------------------------------------------------------------


def _wait_for_health(url: str, timeout_sec: float = 15.0) -> None:
    """Poll the health URL until it returns 200 or raises on timeout."""
    deadline = time.time() + timeout_sec
    delay = 0.1
    last_exc: Exception | None = None
    while time.time() < deadline:
        try:
            resp = httpx.get(url, timeout=2.0)
            if resp.status_code == 200:
                return
        except Exception as exc:
            last_exc = exc
        time.sleep(delay)
        delay = min(delay * 2, 2.0)
    raise RuntimeError(
        f"Server did not become healthy at {url} within {timeout_sec}s. "
        f"Last error: {last_exc}"
    )


def _poll_task_completion(
    base_url: str,
    task_id: str,
    timeout_sec: float = 30.0,
) -> dict[str, Any]:
    """Poll GET /tasks/{task_id} until completed or failed.

    Returns the final task response dict.
    Raises TimeoutError if the task doesn't finish in time.
    """
    deadline = time.time() + timeout_sec
    delay = 0.2
    body: dict[str, Any] = {}
    while time.time() < deadline:
        resp = httpx.get(f"{base_url}/tasks/{task_id}", timeout=5.0)
        assert resp.status_code == 200, f"Task poll returned {resp.status_code}"
        body = resp.json()
        if body["status"] in ("completed", "failed"):
            return body
        time.sleep(delay)
        delay = min(delay * 1.5, 2.0)
    raise TimeoutError(
        f"Task {task_id} did not complete within {timeout_sec}s. "
        f"Last status: {body.get('status', 'unknown')}"
    )


# ---------------------------------------------------------------------------
# Session-scoped fixture: server subprocess + isolated DB
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def server_state(tmp_path_factory):
    """Spawn the FastAPI server as a subprocess with an isolated temp DB.

    - Applies all DB migrations to a fresh temp SQLite DB.
    - Sets CAREER_TEST_MODE=1 so the provider registry uses MockIntelligenceProvider
      for all intelligence stages (no real claude -p calls).
    - Waits for the health check before yielding.

    Yields (base_url: str, db_path: str).
    Tears down the server process after all tests complete.
    """
    tmp = tmp_path_factory.mktemp("e2e_enrichment")
    db_path = str(tmp / "test_enrichment.db")
    log_path = str(tmp / "server.log")

    # Apply all DB migrations to the temp DB (including 016_expand_task_types).
    run_migrations(db_path, MIGRATIONS_DIR)

    env = {
        **os.environ,
        "CAREER_DB_PATH": db_path,
        "CAREER_SERVER_PORT": str(TEST_PORT),
        "CAREER_LOG_PATH": log_path,
        # Route all intelligence stages through MockIntelligenceProvider.
        # This prevents any real claude -p subprocess calls during tests.
        "CAREER_TEST_MODE": "1",
    }

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "server.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(TEST_PORT),
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        _wait_for_health(f"http://localhost:{TEST_PORT}/status")
        yield BASE_URL, db_path
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


# ---------------------------------------------------------------------------
# AC1: Enriched atom retrieval — GET /atoms/{id}/enrichment returns 200 with data
# ---------------------------------------------------------------------------


def test_get_enrichment_with_data(server_state):
    """AC1: Seed enriched atom, GET enrichment, assert 200 with full enrichment payload."""
    base_url, db_path = server_state

    atom_id = str(uuid.uuid4())
    _insert_atom(db_path, atom_id, "Led migration of monolithic service to microservices architecture.")
    _insert_enrichment(
        db_path,
        atom_id,
        enriched_text="Drove end-to-end microservices migration reducing deployment risk by enabling independent release cycles.",
        review_verdict="passed",
    )

    resp = httpx.get(f"{base_url}/atoms/{atom_id}/enrichment")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["atom_id"] == atom_id
    assert body["text_canonical"] is not None
    assert body["enrichment"] is not None
    assert body["enrichment"]["enriched_text"] != ""
    assert "enrichment_id" in body["enrichment"]
    assert "enrichment_version" in body["enrichment"]
    assert "provider_name" in body["enrichment"]
    # Validate against Pydantic model
    EnrichmentResponse(**body)


# ---------------------------------------------------------------------------
# AC2: Unenriched atom retrieval — GET /atoms/{id}/enrichment returns 200 with enrichment=null
# ---------------------------------------------------------------------------


def test_get_enrichment_without_data(server_state):
    """AC2: Seed raw atom (no enrichment row), GET enrichment, assert 200 with enrichment=null."""
    base_url, db_path = server_state

    atom_id = str(uuid.uuid4())
    # Use review_status='pending' so this atom is not picked up by batch enrichment.
    _insert_atom(
        db_path,
        atom_id,
        "Managed cross-functional team of 8 engineers across 3 time zones.",
        review_status="pending",
    )

    resp = httpx.get(f"{base_url}/atoms/{atom_id}/enrichment")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["atom_id"] == atom_id
    assert body["text_canonical"] is not None
    assert body["review_status"] == "pending"
    assert body["enrichment"] is None
    # Validate against Pydantic model
    EnrichmentResponse(**body)


# ---------------------------------------------------------------------------
# AC3: Nonexistent atom enrichment — GET /atoms/9999/enrichment returns 404
# ---------------------------------------------------------------------------


def test_get_enrichment_nonexistent_atom(server_state):
    """AC3: GET enrichment for missing atom id, assert 404."""
    base_url, _ = server_state

    # Use a UUID that was never inserted.
    missing_id = str(uuid.uuid4())
    resp = httpx.get(f"{base_url}/atoms/{missing_id}/enrichment")
    assert resp.status_code == 404, f"Expected 404, got {resp.status_code}: {resp.text}"


# ---------------------------------------------------------------------------
# AC4: Score vector retrieval — GET /atoms/{id}/scores returns 200 with score vector
# ---------------------------------------------------------------------------


def test_get_scores_with_data(server_state):
    """AC4: Seed scored atom, GET scores, assert 200 with score vector."""
    base_url, db_path = server_state

    atom_id = str(uuid.uuid4())
    _insert_atom(db_path, atom_id, "Designed and implemented real-time data pipeline processing 2M events/day.")
    # Also insert enrichment so this atom is skipped by batch enrichment.
    _insert_enrichment(db_path, atom_id)
    _insert_score(
        db_path,
        atom_id,
        technical_depth=4.0,
        commercial_relevance=3.5,
        seniority_signal=4.0,
        evidence_quality=4.5,
        clarity=3.0,
        overall=3.8,
    )

    resp = httpx.get(f"{base_url}/atoms/{atom_id}/scores")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["atom_id"] == atom_id
    assert "score_id" in body
    assert "scorer_version" in body
    assert "technical_depth" in body
    assert "commercial_relevance" in body
    assert "seniority_signal" in body
    assert "evidence_quality" in body
    assert "clarity" in body
    assert "overall" in body
    assert isinstance(body["gap_labels"], list)
    assert isinstance(body["rationale"], dict)
    # Validate against Pydantic model
    AtomScoreResponse(**body)


# ---------------------------------------------------------------------------
# AC5: Missing score vector — GET /atoms/{id}/scores returns 404
# ---------------------------------------------------------------------------


def test_get_scores_without_data(server_state):
    """AC5: Seed atom without scores row, GET scores, assert 404."""
    base_url, db_path = server_state

    atom_id = str(uuid.uuid4())
    # Use review_status='pending' so this atom is not picked up by batch scoring.
    _insert_atom(
        db_path,
        atom_id,
        "Established engineering culture through pair programming and knowledge sharing.",
        review_status="pending",
    )

    resp = httpx.get(f"{base_url}/atoms/{atom_id}/scores")
    assert resp.status_code == 404, f"Expected 404, got {resp.status_code}: {resp.text}"


# ---------------------------------------------------------------------------
# AC6: Enrichment status summary accuracy — GET /atoms/enrichment/status
# ---------------------------------------------------------------------------


def test_enrichment_status_counts(server_state):
    """AC6: Seed known atom distribution, GET status, assert counts match."""
    base_url, db_path = server_state

    # Read baseline counts before seeding.
    resp = httpx.get(f"{base_url}/atoms/enrichment/status")
    assert resp.status_code == 200
    baseline = resp.json()

    # Seed 2 accepted atoms WITH enrichment rows (one passed, one flagged).
    atom_enriched_passed = str(uuid.uuid4())
    atom_enriched_flagged = str(uuid.uuid4())
    # Seed 1 accepted atom WITHOUT enrichment row (contributes to pending_count).
    atom_pending_enrich = str(uuid.uuid4())

    _insert_atom(db_path, atom_enriched_passed, "Reduced infrastructure costs by 35% via spot instance adoption.")
    _insert_atom(db_path, atom_enriched_flagged, "Led team to allegedly achieve record performance.")
    _insert_atom(db_path, atom_pending_enrich, "Built internal tooling improving developer productivity.")

    _insert_enrichment(db_path, atom_enriched_passed, review_verdict="passed")
    _insert_enrichment(db_path, atom_enriched_flagged, review_verdict="flagged")
    # atom_pending_enrich intentionally has no enrichment row.

    # Re-read counts after seeding.
    resp = httpx.get(f"{base_url}/atoms/enrichment/status")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()

    # enriched_count must have increased by at least 2 (our two enriched atoms).
    assert body["enriched_count"] >= baseline["enriched_count"] + 2, (
        f"enriched_count {body['enriched_count']} < baseline {baseline['enriched_count']} + 2"
    )
    # pending_count must have increased by at least 1 (our pending atom).
    assert body["pending_count"] >= baseline["pending_count"] + 1, (
        f"pending_count {body['pending_count']} < baseline {baseline['pending_count']} + 1"
    )
    # flagged_count must have increased by at least 1 (our flagged atom).
    assert body["flagged_count"] >= baseline["flagged_count"] + 1, (
        f"flagged_count {body['flagged_count']} < baseline {baseline['flagged_count']} + 1"
    )
    # Validate against Pydantic model
    EnrichmentStatusResponse(**body)


# ---------------------------------------------------------------------------
# AC7: Batch enrichment trigger and completion — POST /atoms/enrich
# ---------------------------------------------------------------------------


def test_batch_enrich_creates_task(server_state):
    """AC7: POST /atoms/enrich, assert 202 with task_id, poll until completed.

    The mock provider (CAREER_TEST_MODE=1) handles any LLM calls without
    making real subprocess calls. The task completes with status 'completed'.
    """
    base_url, _ = server_state

    resp = httpx.post(f"{base_url}/atoms/enrich", json={"force": False})
    assert resp.status_code == 202, f"Expected 202, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert "task_id" in body, f"No task_id in response: {body}"
    task_id = body["task_id"]
    BatchTriggerResponse(**body)

    # Poll until task reaches a terminal state.
    task = _poll_task_completion(base_url, task_id, timeout_sec=30)
    assert task["status"] == "completed", (
        f"Expected task completed, got {task['status']}: {task.get('result_json')}"
    )
    TaskResponse(**task)


# ---------------------------------------------------------------------------
# AC8: Batch scoring trigger and completion — POST /atoms/score
# ---------------------------------------------------------------------------


def test_batch_score_creates_task(server_state):
    """AC8: POST /atoms/score, assert 202 with task_id, poll until completed.

    The mock provider (CAREER_TEST_MODE=1) handles any LLM calls without
    making real subprocess calls. The task completes with status 'completed'.
    """
    base_url, _ = server_state

    resp = httpx.post(f"{base_url}/atoms/score", json={})
    assert resp.status_code == 202, f"Expected 202, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert "task_id" in body, f"No task_id in response: {body}"
    task_id = body["task_id"]
    BatchTriggerResponse(**body)

    # Poll until task reaches a terminal state.
    task = _poll_task_completion(base_url, task_id, timeout_sec=30)
    assert task["status"] == "completed", (
        f"Expected task completed, got {task['status']}: {task.get('result_json')}"
    )
    TaskResponse(**task)
