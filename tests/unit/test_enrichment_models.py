"""Tests for EnrichedAtom and AtomScore frozen dataclasses (Story 2.1)."""

from __future__ import annotations

import dataclasses
import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.models import AtomScore, EnrichedAtom
from pipeline.models.enrichment import AtomScore as AtomScoreDirect
from pipeline.models.enrichment import EnrichedAtom as EnrichedAtomDirect
from pipeline.db.migrator import run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"
NOW = "2026-02-24T10:00:00+00:00"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _uuid() -> str:
    return str(uuid.uuid4())


def _open_fresh_db(tmp_path: Path) -> sqlite3.Connection:
    db_path = str(tmp_path / "test.db")
    run_migrations(db_path, MIGRATIONS_DIR)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_atom(conn: sqlite3.Connection) -> str:
    """Insert a minimal atom row and return its atom_id."""
    atom_id = _uuid()
    conn.execute(
        """INSERT INTO atoms
           (atom_id, text_canonical, atom_type, review_status, created_at, updated_at)
           VALUES (?, 'Led Kubernetes migration reducing deploy time by 40%',
                   'achievement', 'accepted', ?, ?)""",
        (atom_id, NOW, NOW),
    )
    conn.commit()
    return atom_id


def _enriched_atom_row(atom_id: str, enrichment_id: str | None = None, version: str = "v1") -> tuple:
    enrichment_id = enrichment_id or _uuid()
    return (
        enrichment_id, atom_id, "Improved text", version,
        "claude", "claude-sonnet-4-6",
        0.8, 0.7, 0.9, 0.85, 0.75, 0.82,
        "[]", "[]", "[]", "[]",
        "pending_review", "[]", None,
        NOW, NOW,
    )


def _atom_score_row(atom_id: str, score_id: str | None = None, version: str = "v1") -> tuple:
    score_id = score_id or _uuid()
    return (
        score_id, atom_id, version,
        "claude", "claude-sonnet-4-6",
        0.8, 0.7, 0.9, 0.85, 0.75, 0.82,
        "[]", "{}",
        NOW,
    )


# ---------------------------------------------------------------------------
# Unit Tests — EnrichedAtom dataclass
# ---------------------------------------------------------------------------

class TestEnrichedAtom:
    def test_import_from_module(self):
        assert EnrichedAtom is EnrichedAtomDirect

    def test_fields_present(self):
        names = {f.name for f in dataclasses.fields(EnrichedAtom)}
        expected = {
            "enrichment_id", "atom_id", "enriched_text", "enrichment_version",
            "provider_name", "model_id",
            "score_technical_depth", "score_commercial_relevance",
            "score_seniority_signal", "score_evidence_quality",
            "score_clarity", "score_overall",
            "gap_labels", "transformations_applied", "support_flags",
            "metric_placeholders", "review_verdict", "review_reasons",
            "reviewer_provider", "created_at", "updated_at",
        }
        assert names == expected

    def test_default_review_verdict(self):
        ea = EnrichedAtom(
            enrichment_id=_uuid(),
            atom_id=_uuid(),
            enriched_text="Some text",
            enrichment_version="v1",
            provider_name="claude",
            model_id="claude-sonnet-4-6",
            score_technical_depth=0.5,
            score_commercial_relevance=0.5,
            score_seniority_signal=0.5,
            score_evidence_quality=0.5,
            score_clarity=0.5,
            score_overall=0.5,
            gap_labels=[],
            transformations_applied=[],
            support_flags=[],
            metric_placeholders=[],
        )
        assert ea.review_verdict == "pending_review"
        assert ea.review_reasons == []
        assert ea.reviewer_provider is None

    def test_frozen_raises_on_mutation(self):
        ea = EnrichedAtom(
            enrichment_id=_uuid(),
            atom_id=_uuid(),
            enriched_text="Some text",
            enrichment_version="v1",
            provider_name="claude",
            model_id="claude-sonnet-4-6",
            score_technical_depth=0.5,
            score_commercial_relevance=0.5,
            score_seniority_signal=0.5,
            score_evidence_quality=0.5,
            score_clarity=0.5,
            score_overall=0.5,
            gap_labels=[],
            transformations_applied=[],
            support_flags=[],
            metric_placeholders=[],
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            ea.review_verdict = "passed"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Unit Tests — AtomScore dataclass
# ---------------------------------------------------------------------------

class TestAtomScore:
    def test_import_from_module(self):
        assert AtomScore is AtomScoreDirect

    def test_fields_present(self):
        names = {f.name for f in dataclasses.fields(AtomScore)}
        expected = {
            "score_id", "atom_id", "scorer_version",
            "provider_name", "model_id",
            "technical_depth", "commercial_relevance",
            "seniority_signal", "evidence_quality",
            "clarity", "overall",
            "gap_labels", "rationale", "created_at",
        }
        assert names == expected

    def test_construction(self):
        s = AtomScore(
            score_id=_uuid(),
            atom_id=_uuid(),
            scorer_version="v1",
            provider_name="claude",
            model_id="claude-sonnet-4-6",
            technical_depth=0.8,
            commercial_relevance=0.7,
            seniority_signal=0.9,
            evidence_quality=0.85,
            clarity=0.75,
            overall=0.82,
            gap_labels=["metrics"],
            rationale={"technical_depth": "Good evidence"},
            created_at=NOW,
        )
        assert s.overall == 0.82
        assert s.gap_labels == ["metrics"]

    def test_frozen_raises_on_mutation(self):
        s = AtomScore(
            score_id=_uuid(),
            atom_id=_uuid(),
            scorer_version="v1",
            provider_name="claude",
            model_id="claude-sonnet-4-6",
            technical_depth=0.8,
            commercial_relevance=0.7,
            seniority_signal=0.9,
            evidence_quality=0.85,
            clarity=0.75,
            overall=0.82,
            gap_labels=[],
            rationale={},
            created_at=NOW,
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            s.overall = 0.5  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Integration Tests — migration and DB constraints
# ---------------------------------------------------------------------------

class TestMigration015:
    def test_tables_created(self, tmp_path):
        conn = _open_fresh_db(tmp_path)
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('enriched_atoms', 'atom_scores')"
        )
        tables = {row[0] for row in cursor.fetchall()}
        assert tables == {"enriched_atoms", "atom_scores"}
        conn.close()

    def test_enriched_atoms_columns(self, tmp_path):
        conn = _open_fresh_db(tmp_path)
        cursor = conn.execute("PRAGMA table_info(enriched_atoms)")
        cols = {row[1] for row in cursor.fetchall()}
        expected = {
            "enrichment_id", "atom_id", "enriched_text", "enrichment_version",
            "provider_name", "model_id",
            "score_technical_depth", "score_commercial_relevance",
            "score_seniority_signal", "score_evidence_quality",
            "score_clarity", "score_overall",
            "gap_labels", "transformations_applied", "support_flags",
            "metric_placeholders", "review_verdict", "review_reasons",
            "reviewer_provider", "created_at", "updated_at",
        }
        assert expected.issubset(cols)
        conn.close()

    def test_atom_scores_columns(self, tmp_path):
        conn = _open_fresh_db(tmp_path)
        cursor = conn.execute("PRAGMA table_info(atom_scores)")
        cols = {row[1] for row in cursor.fetchall()}
        expected = {
            "score_id", "atom_id", "scorer_version",
            "provider_name", "model_id",
            "technical_depth", "commercial_relevance",
            "seniority_signal", "evidence_quality",
            "clarity", "overall",
            "gap_labels", "rationale", "created_at",
        }
        assert expected.issubset(cols)
        conn.close()

    def test_enriched_atoms_unique_constraint(self, tmp_path):
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn)
        row = _enriched_atom_row(atom_id, version="v1")
        conn.execute(
            """INSERT INTO enriched_atoms
               (enrichment_id, atom_id, enriched_text, enrichment_version,
                provider_name, model_id,
                score_technical_depth, score_commercial_relevance,
                score_seniority_signal, score_evidence_quality,
                score_clarity, score_overall,
                gap_labels, transformations_applied, support_flags,
                metric_placeholders, review_verdict, review_reasons,
                reviewer_provider, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            row,
        )
        conn.commit()
        # Same atom_id + enrichment_version should be rejected
        duplicate_row = _enriched_atom_row(atom_id, version="v1")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """INSERT INTO enriched_atoms
                   (enrichment_id, atom_id, enriched_text, enrichment_version,
                    provider_name, model_id,
                    score_technical_depth, score_commercial_relevance,
                    score_seniority_signal, score_evidence_quality,
                    score_clarity, score_overall,
                    gap_labels, transformations_applied, support_flags,
                    metric_placeholders, review_verdict, review_reasons,
                    reviewer_provider, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                duplicate_row,
            )
        conn.close()

    def test_atom_scores_unique_constraint(self, tmp_path):
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn)
        row = _atom_score_row(atom_id, version="v1")
        conn.execute(
            """INSERT INTO atom_scores
               (score_id, atom_id, scorer_version,
                provider_name, model_id,
                technical_depth, commercial_relevance,
                seniority_signal, evidence_quality,
                clarity, overall,
                gap_labels, rationale, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            row,
        )
        conn.commit()
        duplicate_row = _atom_score_row(atom_id, version="v1")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """INSERT INTO atom_scores
                   (score_id, atom_id, scorer_version,
                    provider_name, model_id,
                    technical_depth, commercial_relevance,
                    seniority_signal, evidence_quality,
                    clarity, overall,
                    gap_labels, rationale, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                duplicate_row,
            )
        conn.close()

    def test_enriched_atoms_fk_constraint(self, tmp_path):
        conn = _open_fresh_db(tmp_path)
        nonexistent_atom_id = _uuid()
        row = _enriched_atom_row(nonexistent_atom_id)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """INSERT INTO enriched_atoms
                   (enrichment_id, atom_id, enriched_text, enrichment_version,
                    provider_name, model_id,
                    score_technical_depth, score_commercial_relevance,
                    score_seniority_signal, score_evidence_quality,
                    score_clarity, score_overall,
                    gap_labels, transformations_applied, support_flags,
                    metric_placeholders, review_verdict, review_reasons,
                    reviewer_provider, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                row,
            )
        conn.close()

    def test_json_columns_default_to_empty(self, tmp_path):
        """JSON list columns default to '[]' and rationale defaults to '{}'."""
        conn = _open_fresh_db(tmp_path)
        atom_id = _insert_atom(conn)

        enrichment_id = _uuid()
        conn.execute(
            """INSERT INTO enriched_atoms
               (enrichment_id, atom_id, enriched_text, enrichment_version,
                provider_name, model_id, created_at, updated_at)
               VALUES (?, ?, 'text', 'v1', 'claude', 'claude-sonnet-4-6', ?, ?)""",
            (enrichment_id, atom_id, NOW, NOW),
        )
        conn.commit()
        row = conn.execute(
            "SELECT gap_labels, transformations_applied, support_flags, metric_placeholders, review_reasons "
            "FROM enriched_atoms WHERE enrichment_id=?",
            (enrichment_id,),
        ).fetchone()
        assert row == ("[]", "[]", "[]", "[]", "[]")

        score_id = _uuid()
        conn.execute(
            """INSERT INTO atom_scores
               (score_id, atom_id, scorer_version, provider_name, model_id, created_at)
               VALUES (?, ?, 'v1', 'claude', 'claude-sonnet-4-6', ?)""",
            (score_id, atom_id, NOW),
        )
        conn.commit()
        row2 = conn.execute(
            "SELECT gap_labels, rationale FROM atom_scores WHERE score_id=?",
            (score_id,),
        ).fetchone()
        assert row2 == ("[]", "{}")
        conn.close()
