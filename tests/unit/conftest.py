"""Unit-level pytest fixtures.

Provides:
- MockProvider: Reusable test double for IntelligenceProvider (Story 1.5)
- feedback_db: DB with applications ready for feedback recording (Story 17.1)
- traction_db: DB with applications and analyses seeded for traction analysis (Story 17.2)
- diff_runs_db: DB with two runs seeded for cross-run diff (Story 17.3)
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

import time

import pytest

from pipeline.db.migrator import run_migrations


# ---------------------------------------------------------------------------
# MockProvider — reusable IntelligenceProvider test double (Story 1.5)
# ---------------------------------------------------------------------------


class MockProvider:
    """Configurable test double that satisfies the IntelligenceProvider protocol.

    Args:
        response: Text returned by invoke(). Defaults to ``"mock_response"``.
        healthy: Value returned by health_check(). Defaults to ``True``.
        latency_ms: Simulated invoke latency in milliseconds. Defaults to ``0.0``.
        fail_on_invoke: If True, invoke() raises LLMInvocationError.
    """

    def __init__(
        self,
        response: str = "mock_response",
        healthy: bool = True,
        latency_ms: float = 0.0,
        fail_on_invoke: bool = False,
    ) -> None:
        self._response = response
        self._healthy = healthy
        self._latency_ms = latency_ms
        self._fail_on_invoke = fail_on_invoke

    @property
    def provider_name(self) -> str:
        return "mock"

    def invoke(self, prompt: str, *, output_schema: dict | None = None) -> str:
        if self._fail_on_invoke:
            from pipeline.llm import LLMInvocationError
            raise LLMInvocationError("MockProvider configured to fail")
        if self._latency_ms > 0:
            time.sleep(self._latency_ms / 1000.0)
        return self._response

    def health_check(self) -> bool:
        return self._healthy


@pytest.fixture()
def mock_provider() -> MockProvider:
    """Return a default MockProvider with healthy=True and response='mock_response'."""
    return MockProvider()

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"

NOW = "2026-02-23T10:00:00+00:00"


def _open_fresh_db(tmp_path_factory, name: str) -> tuple[sqlite3.Connection, str]:
    """Create fully-migrated temp DB; return (conn, db_path_str)."""
    tmp_path = tmp_path_factory.mktemp(name)
    db_path = str(tmp_path / "test.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn, db_path


def _insert_application(
    conn: sqlite3.Connection,
    app_id: str | None = None,
    status: str = "applied",
    company: str = "Acme Corp",
    job_title: str = "Engineer",
) -> str:
    if app_id is None:
        app_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at, company, job_title, description, status)
           VALUES (?, 'manual', 'https://example.com/job', ?, ?, ?, 'JD text', ?)""",
        (app_id, NOW, company, job_title, status),
    )
    return app_id


def _insert_analysis(
    conn: sqlite3.Connection,
    app_id: str,
    role_archetype: str = "engineering",
    seniority_level: str = "senior",
) -> None:
    conn.execute(
        """INSERT INTO application_analysis
           (application_id, role_archetype, seniority_level, status,
            rubric, must_haves, keywords, analysis_version, created_at, updated_at)
           VALUES (?, ?, ?, 'confirmed', ?, ?, ?, ?, ?, ?)""",
        (
            app_id, role_archetype, seniority_level,
            '{"keyword_coverage": 0.5}', '["Python"]', '["python"]',
            "abc123:claude", NOW, NOW,
        ),
    )


def _insert_run(
    conn: sqlite3.Connection,
    run_id: str,
    app_id: str,
    status: str = "success",
) -> None:
    conn.execute(
        """INSERT INTO runs
           (run_id, application_id, started_at, pipeline_version, status)
           VALUES (?, ?, ?, 'test-1.0', ?)""",
        (run_id, app_id, NOW, status),
    )


def _insert_selections(
    conn: sqlite3.Connection,
    run_id: str,
    atoms: list[tuple[str, int, float]],
) -> None:
    for atom_id, rank_pos, rank_score in atoms:
        conn.execute(
            """INSERT INTO run_selections
               (run_id, atom_id, rank_score, rank_position)
               VALUES (?, ?, ?, ?)""",
            (run_id, atom_id, rank_score, rank_pos),
        )


def _insert_run_outputs(
    conn: sqlite3.Connection,
    run_id: str,
    lint_report: dict | None = None,
) -> None:
    lint_json = json.dumps(lint_report) if lint_report is not None else None
    conn.execute(
        "INSERT INTO run_outputs (run_id, lint_report_json) VALUES (?, ?)",
        (run_id, lint_json),
    )


# ---------------------------------------------------------------------------
# Shared Module L Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def feedback_db(tmp_path_factory):
    """Pre-seeded DB for feedback tests.

    Contains 3 applications in 'applied' status, ready for status transitions
    and feedback recording. Yields (conn, db_path, app_ids).
    """
    conn, db_path = _open_fresh_db(tmp_path_factory, "feedback_db")
    app_ids = []
    for i in range(3):
        app_id = _insert_application(conn, status="applied", company=f"Company-{i}")
        app_ids.append(app_id)
    conn.commit()
    yield conn, db_path, app_ids
    conn.close()


@pytest.fixture()
def traction_db(tmp_path_factory):
    """Pre-seeded DB for low-traction analysis tests.

    Contains:
    - 4 rejected engineering/senior applications (low traction)
    - 5 product/mid applications (3 rejected + 2 interviewing, not low traction)
    - 2 data/junior applications (insufficient data)

    Yields (conn, db_path).
    """
    conn, db_path = _open_fresh_db(tmp_path_factory, "traction_db")

    # Low traction group: engineering/senior, all rejected
    for _ in range(4):
        app_id = _insert_application(conn, status="rejected")
        _insert_analysis(conn, app_id, role_archetype="engineering", seniority_level="senior")

    # Not low traction: product/mid, 2 progressed
    for _ in range(3):
        app_id = _insert_application(conn, status="rejected")
        _insert_analysis(conn, app_id, role_archetype="product", seniority_level="mid")
    for _ in range(2):
        app_id = _insert_application(conn, status="interviewing")
        _insert_analysis(conn, app_id, role_archetype="product", seniority_level="mid")

    # Insufficient data: data/junior, only 2 apps
    for _ in range(2):
        app_id = _insert_application(conn, status="rejected")
        _insert_analysis(conn, app_id, role_archetype="data", seniority_level="junior")

    conn.commit()
    yield conn, db_path
    conn.close()


@pytest.fixture()
def diff_runs_db(tmp_path_factory):
    """Pre-seeded DB for cross-run diff tests.

    Contains one application with two successful runs (baseline and current).
    The runs differ in atom selection and lint scores.

    Yields (conn, db_path, app_id, baseline_run_id, current_run_id).
    """
    conn, db_path = _open_fresh_db(tmp_path_factory, "diff_runs_db")

    app_id = _insert_application(conn, status="applied")
    baseline_run_id = "fixture-baseline-run"
    current_run_id = "fixture-current-run"

    _insert_run(conn, baseline_run_id, app_id, status="success")
    _insert_run(conn, current_run_id, app_id, status="success")

    # Baseline selections: a1(rank1), a2(rank2), a3(rank3)
    _insert_selections(conn, baseline_run_id, [
        ("a1", 1, 0.90), ("a2", 2, 0.80), ("a3", 3, 0.70),
    ])
    # Current selections: a1(rank1), a2(rank3), a4(rank2) — a2 reranked, a3 removed, a4 added
    _insert_selections(conn, current_run_id, [
        ("a1", 1, 0.90), ("a4", 2, 0.75), ("a2", 3, 0.65),
    ])

    # Lint reports
    _insert_run_outputs(conn, baseline_run_id, {
        "scores": {
            "keyword_coverage": 0.70,
            "quantification_rate": 0.55,
            "estimated_resume_pages": 2.0,
        },
        "must_have_coverage": ["Python", "Docker"],
        "overall_score": 0.68,
    })
    _insert_run_outputs(conn, current_run_id, {
        "scores": {
            "keyword_coverage": 0.82,
            "quantification_rate": 0.62,
            "estimated_resume_pages": 1.8,
        },
        "must_have_coverage": ["Python", "Docker", "Kubernetes"],
        "overall_score": 0.74,
    })

    conn.commit()
    yield conn, db_path, app_id, baseline_run_id, current_run_id
    conn.close()
