"""E2E tests for Phase 3 server endpoints.

Tests POST /embeddings/build, GET /embeddings/status, GET /tasks/{task_id},
POST /regressions/run, GET /regressions/runs, GET /regressions/runs/{id},
and GET /regressions/diff against a real running FastAPI server subprocess.

Follows the Phase 2 e2e pattern:
1. Starts FastAPI server as a subprocess with an isolated temp SQLite DB.
2. Seeds each test with fixture data via direct SQLite writes.
3. Sends HTTP requests using httpx.
4. Validates response status codes and JSON bodies against Pydantic models.
5. Tears down the server subprocess after the test suite.

No real LLM calls (CLAUDE_CLI_PATH → deterministic shim) and no real
sentence-transformers/torch calls (mock packages injected via PYTHONPATH).

Story 12.3 — AC1 through AC9.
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
    BuildEmbeddingsResponse,
    EmbeddingsStatusResponse,
    RegressionDiffResponse,
    RegressionReportResponse,
    RegressionRunListResponse,
    TaskResponse,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Use a port different from Phase 2 e2e (18100) and Playwright TS tests (18099).
TEST_PORT = 18101
BASE_URL = f"http://localhost:{TEST_PORT}"

# Project root — tests/e2e/test_phase3_endpoints.py → ../../
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MIGRATIONS_DIR = PROJECT_ROOT / "db" / "migrations"

# ---------------------------------------------------------------------------
# Deterministic JD analyzer shim script (same contract as Phase 2).
# Written to a temp file and set as CLAUDE_CLI_PATH in the server subprocess.
# ---------------------------------------------------------------------------
_JD_SHIM_CONTENT = '''\
#!/usr/bin/env python3
"""E2E test shim: returns deterministic JD analyzer JSON for all prompts."""
import json
import sys

print(json.dumps({
    "role_archetype": "engineering",
    "seniority_level": "senior",
    "rubric": {
        "keyword_coverage": 0.40,
        "domain_fit": 0.30,
        "impact": 0.20,
        "leadership": 0.10,
    },
    "must_haves": [
        "Python programming experience",
        "distributed systems design",
    ],
    "nice_to_haves": ["Go experience", "Kubernetes"],
    "keywords": ["Python", "microservices", "API design", "distributed systems"],
    "company_context": "Fintech startup building payment infrastructure at scale.",
    "role_summary": (
        "Senior engineering role focused on building scalable payment "
        "APIs and microservices."
    ),
}))
'''

# ---------------------------------------------------------------------------
# Mock sentence_transformers package.
# Returns deterministic 384-dim float32 embeddings based on text hash.
# Prevents loading the real model (~100 MB) during e2e tests.
# ---------------------------------------------------------------------------
_MOCK_SENTENCE_TRANSFORMERS = '''\
import hashlib
import numpy as np


class SentenceTransformer:
    """Mock SentenceTransformer that returns deterministic vectors."""

    def __init__(self, model_name, device="cpu"):
        self._model_name = model_name

    def encode(self, text, convert_to_numpy=True):
        seed = int(hashlib.md5(text.encode()).hexdigest()[:8], 16)
        rng = np.random.RandomState(seed)
        return rng.randn(384).astype(np.float32)
'''

# ---------------------------------------------------------------------------
# Mock torch package (only torch.no_grad context manager is needed).
# ---------------------------------------------------------------------------
_MOCK_TORCH = '''\
class _NoGrad:
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass


def no_grad():
    return _NoGrad()
'''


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
    role_id: str | None = None,
) -> None:
    """Seed an atom row with the given review_status and text_canonical."""
    now = "2026-02-23T00:00:00Z"
    conn = _open_db(db_path)
    conn.execute(
        """INSERT INTO atoms
               (atom_id, role_id, atom_type, text_canonical,
                review_status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (atom_id, role_id, atom_type, text_canonical, review_status, now, now),
    )
    conn.commit()
    conn.close()


def _insert_regression_run(
    db_path: str,
    regression_run_id: str,
    overall_status: str = "pass",
    mode: str = "mock",
    fixture_names: list[str] | None = None,
    prompt_versions: dict[str, str] | None = None,
    started_at: str = "2026-02-23T10:00:00Z",
    ended_at: str | None = "2026-02-23T10:01:00Z",
    report_json: str | None = None,
) -> None:
    """Seed a regression_runs row directly."""
    conn = _open_db(db_path)
    conn.execute(
        """INSERT INTO regression_runs
               (regression_run_id, started_at, ended_at, prompt_versions,
                fixture_names, overall_status, report_json, mode)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            regression_run_id,
            started_at,
            ended_at,
            json.dumps(prompt_versions or {}),
            json.dumps(fixture_names or []),
            overall_status,
            report_json,
            mode,
        ),
    )
    conn.commit()
    conn.close()


def _insert_fixture_result(
    db_path: str,
    regression_run_id: str,
    fixture_name: str,
    analysis_status: str = "pass",
    selection_status: str = "pass",
    lint_status: str = "pass",
    overall_status: str = "pass",
    analysis_diffs: dict | None = None,
    selection_diffs: dict | None = None,
    lint_scores: dict | None = None,
    lint_threshold_results: dict | None = None,
) -> None:
    """Seed a regression_fixture_results row directly."""
    conn = _open_db(db_path)
    conn.execute(
        """INSERT INTO regression_fixture_results
               (regression_run_id, fixture_name, analysis_status,
                selection_status, lint_status, overall_status,
                analysis_diffs, selection_diffs,
                lint_scores, lint_threshold_results)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            regression_run_id,
            fixture_name,
            analysis_status,
            selection_status,
            lint_status,
            overall_status,
            json.dumps(analysis_diffs or {}),
            json.dumps(selection_diffs or {}),
            json.dumps(lint_scores or {}),
            json.dumps(lint_threshold_results or {}),
        ),
    )
    conn.commit()
    conn.close()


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

    - Applies all DB migrations (001-010) to a fresh temp SQLite DB.
    - Sets CLAUDE_CLI_PATH to the deterministic JD analyzer shim.
    - Injects mock sentence_transformers and torch packages via PYTHONPATH
      so no real embedding model or PyTorch is loaded.
    - Waits for the health check before yielding.

    Yields (base_url: str, db_path: str).
    Tears down the server process after all tests complete.
    """
    tmp = tmp_path_factory.mktemp("e2e_phase3")
    db_path = str(tmp / "test_phase3.db")
    log_path = str(tmp / "server.log")

    # Write the JD analyzer shim and make it executable.
    shim_path = tmp / "jd_analyzer_shim.py"
    shim_path.write_text(_JD_SHIM_CONTENT, encoding="utf-8")
    shim_path.chmod(0o755)

    # Write mock packages so the server subprocess doesn't load the
    # real sentence-transformers model or torch during embedding builds.
    mock_dir = tmp / "mock_packages"
    mock_dir.mkdir()

    st_dir = mock_dir / "sentence_transformers"
    st_dir.mkdir()
    (st_dir / "__init__.py").write_text(
        _MOCK_SENTENCE_TRANSFORMERS, encoding="utf-8"
    )

    torch_dir = mock_dir / "torch"
    torch_dir.mkdir()
    (torch_dir / "__init__.py").write_text(_MOCK_TORCH, encoding="utf-8")

    # Apply all DB migrations to the temp DB.
    run_migrations(db_path, MIGRATIONS_DIR)

    env = {
        **os.environ,
        "CAREER_DB_PATH": db_path,
        "CAREER_SERVER_PORT": str(TEST_PORT),
        "CAREER_LOG_PATH": log_path,
        "CLAUDE_CLI_PATH": str(shim_path),
        # Prepend mock packages dir so the subprocess imports our mocks
        # before the real site-packages versions.
        "PYTHONPATH": f"{mock_dir}:{os.environ.get('PYTHONPATH', '')}",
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
# AC1: Pre-flight — Server starts with Phase 3 migrations
# ---------------------------------------------------------------------------


def test_server_starts_with_phase3_migrations(server_state):
    """AC1: Server starts with all migrations (001-010), /status returns 200."""
    base_url, _ = server_state

    resp = httpx.get(f"{base_url}/status")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"

    body = resp.json()
    assert body["db_connected"] is True
    # Migrations 001 through 010 = at least 10 applied
    assert body["migrations_applied"] >= 10


# ---------------------------------------------------------------------------
# AC2: POST /embeddings/build triggers and completes
# ---------------------------------------------------------------------------


def test_embeddings_build_e2e(server_state):
    """AC2: Seed 5 accepted atoms, POST /embeddings/build, poll until done."""
    base_url, db_path = server_state

    # Seed 5 accepted atoms with text_canonical values.
    atom_ids = []
    for i in range(5):
        atom_id = str(uuid.uuid4())
        atom_ids.append(atom_id)
        _insert_atom(
            db_path,
            atom_id=atom_id,
            text_canonical=(
                f"Built a distributed caching layer reducing p99 latency "
                f"by {10 + i * 5} percent across 3 microservices"
            ),
            atom_type="achievement",
        )

    # Trigger embedding build
    resp = httpx.post(f"{base_url}/embeddings/build")
    assert resp.status_code == 202, f"Expected 202, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert "task_id" in body
    assert body["status"] == "pending"
    BuildEmbeddingsResponse(**body)

    # Poll until completed (30s timeout)
    task = _poll_task_completion(base_url, body["task_id"], timeout_sec=30)
    assert task["status"] == "completed", (
        f"Expected task completed, got {task['status']}: {task.get('result_json')}"
    )
    TaskResponse(**task)

    # Verify result_json has the right counts
    result = task["result_json"]
    assert result is not None
    assert result["new"] == 5
    assert result["total_atoms"] == 5


# ---------------------------------------------------------------------------
# AC3: GET /embeddings/status returns correct counts
# ---------------------------------------------------------------------------


def test_embeddings_status_e2e(server_state):
    """AC3: After build, /embeddings/status shows correct current/stale/missing."""
    base_url, _ = server_state

    resp = httpx.get(f"{base_url}/embeddings/status")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["total_atoms"] >= 5
    assert body["current"] >= 5
    assert body["stale"] == 0
    assert body["missing"] == 0
    EmbeddingsStatusResponse(**body)


# ---------------------------------------------------------------------------
# AC4: POST /regressions/run triggers and completes
# ---------------------------------------------------------------------------


def test_regression_run_e2e(server_state):
    """AC4: POST /regressions/run with live=false, poll task until done."""
    base_url, _ = server_state

    resp = httpx.post(
        f"{base_url}/regressions/run",
        json={"live": False},
    )
    assert resp.status_code == 202, f"Expected 202, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert "task_id" in body
    assert body["status"] == "pending"

    # Poll until completed (60s timeout — regression runs process multiple fixtures)
    task = _poll_task_completion(base_url, body["task_id"], timeout_sec=60)
    assert task["status"] == "completed", (
        f"Expected task completed, got {task['status']}: {task.get('result_json')}"
    )
    TaskResponse(**task)


# ---------------------------------------------------------------------------
# AC5: GET /regressions/runs lists completed runs
# ---------------------------------------------------------------------------


def test_regression_runs_list_e2e(server_state):
    """AC5: After regression run, GET /regressions/runs returns non-empty list."""
    base_url, _ = server_state

    resp = httpx.get(f"{base_url}/regressions/runs")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert len(body["runs"]) > 0
    RegressionRunListResponse(**body)


# ---------------------------------------------------------------------------
# AC6: GET /regressions/runs/{id} returns report with fixture results
# ---------------------------------------------------------------------------


def test_regression_report_e2e(server_state):
    """AC6: Seeded regression run → GET returns full report with fixture results."""
    base_url, db_path = server_state

    run_id = f"reg-{uuid.uuid4().hex[:12]}"
    fixture_name = "test_fixture_report"

    _insert_regression_run(
        db_path,
        regression_run_id=run_id,
        overall_status="pass",
        mode="mock",
        fixture_names=[fixture_name],
        prompt_versions={"jd_analyzer_v1.md": "abc123def456"},
    )
    _insert_fixture_result(
        db_path,
        regression_run_id=run_id,
        fixture_name=fixture_name,
        overall_status="pass",
        lint_scores={
            "keyword_coverage": 0.85,
            "quantification_rate": 0.60,
        },
        lint_threshold_results={
            "keyword_coverage": {
                "actual": 0.85,
                "threshold": 0.60,
                "pass": True,
            },
        },
        selection_diffs={
            "expected": ["atom-1", "atom-2"],
            "actual": ["atom-1", "atom-2"],
        },
    )

    resp = httpx.get(f"{base_url}/regressions/runs/{run_id}")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["regression_run_id"] == run_id
    assert body["overall_status"] == "pass"
    assert body["mode"] == "mock"
    assert len(body["fixture_results"]) == 1
    assert body["fixture_results"][0]["fixture_name"] == fixture_name
    assert body["fixture_results"][0]["overall_status"] == "pass"
    RegressionReportResponse(**body)


# ---------------------------------------------------------------------------
# AC7: GET /regressions/diff returns structured diff
# ---------------------------------------------------------------------------


def test_regression_diff_e2e(server_state):
    """AC7: Two seeded runs → GET /regressions/diff returns structured comparison."""
    base_url, db_path = server_state

    baseline_id = f"reg-{uuid.uuid4().hex[:12]}"
    current_id = f"reg-{uuid.uuid4().hex[:12]}"
    fixture_name = "test_fixture_diff"

    # Baseline run: overall pass
    _insert_regression_run(
        db_path,
        regression_run_id=baseline_id,
        overall_status="pass",
        fixture_names=[fixture_name],
        prompt_versions={"jd_analyzer_v1.md": "hash_v1"},
    )
    _insert_fixture_result(
        db_path,
        regression_run_id=baseline_id,
        fixture_name=fixture_name,
        overall_status="pass",
        lint_scores={"keyword_coverage": 0.70},
        selection_diffs={
            "expected": ["atom-a1"],
            "actual": ["atom-a1"],
        },
    )

    # Current run: overall warn (regression)
    _insert_regression_run(
        db_path,
        regression_run_id=current_id,
        overall_status="warn",
        fixture_names=[fixture_name],
        prompt_versions={"jd_analyzer_v1.md": "hash_v2"},
        started_at="2026-02-23T11:00:00Z",
        ended_at="2026-02-23T11:01:00Z",
    )
    _insert_fixture_result(
        db_path,
        regression_run_id=current_id,
        fixture_name=fixture_name,
        overall_status="warn",
        lint_scores={"keyword_coverage": 0.55},
        selection_diffs={
            "expected": ["atom-a1"],
            "actual": ["atom-a1", "atom-a2"],
        },
    )

    resp = httpx.get(
        f"{base_url}/regressions/diff",
        params={"baseline": baseline_id, "current": current_id},
    )
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text}"

    body = resp.json()
    assert body["baseline_id"] == baseline_id
    assert body["current_id"] == current_id
    assert isinstance(body["changed_prompts"], dict)
    assert isinstance(body["fixtures"], list)
    assert isinstance(body["summary"], dict)
    RegressionDiffResponse(**body)


# ---------------------------------------------------------------------------
# AC8: Error cases return 4xx
# ---------------------------------------------------------------------------


def test_task_404_e2e(server_state):
    """AC8: Nonexistent task_id and regression_run_id → 404."""
    base_url, _ = server_state

    # GET /tasks/nonexistent-uuid → 404
    resp = httpx.get(f"{base_url}/tasks/{uuid.uuid4()}")
    assert resp.status_code == 404, f"Expected 404, got {resp.status_code}: {resp.text}"

    # GET /regressions/runs/nonexistent → 404
    resp = httpx.get(f"{base_url}/regressions/runs/{uuid.uuid4()}")
    assert resp.status_code == 404, f"Expected 404, got {resp.status_code}: {resp.text}"
