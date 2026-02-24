"""Tests for Story 2.5 — score-atoms and enrich-atoms CLI commands.

Covers:
  - score_atoms_cli: flag parsing, batch execution, single-atom, provider override
  - enrich_atoms_cli: flag parsing, batch execution, dry-run, force, review mode, provider override
  - pyproject.toml: CLI command entries exist

Patch strategy: batch functions are imported lazily inside CLI functions.
Patch at source module, not at pipeline.cli.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Patch targets for lazy imports inside CLI functions
_SCORE_BATCH_PATCH = "pipeline.atom_scorer.score_atoms_batch"
_SCORE_ATOM_PATCH = "pipeline.atom_scorer.score_atom"
_ENRICH_BATCH_PATCH = "pipeline.enricher.enrich_atoms_batch"
_ENRICH_ATOM_PATCH = "pipeline.enricher.enrich_atom"
_REGISTRY_PATCH = "pipeline.intelligence.registry.get_registry"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_atom_score(atom_id: str = "test-atom", overall: float = 3.5) -> MagicMock:
    """Build a mock AtomScore."""
    from pipeline.models.enrichment import AtomScore

    return AtomScore(
        score_id=str(uuid.uuid4()),
        atom_id=atom_id,
        scorer_version="abc123",
        provider_name="claude_subprocess",
        model_id="haiku",
        technical_depth=3.0,
        commercial_relevance=4.0,
        seniority_signal=3.5,
        evidence_quality=3.5,
        clarity=4.0,
        overall=overall,
        gap_labels=["no_metrics", "passive_voice"],
        rationale={"technical_depth": "ok"},
        created_at="2026-01-01T00:00:00Z",
    )


def _make_enriched_atom(
    atom_id: str = "test-atom",
    verdict: str = "passed",
) -> MagicMock:
    """Build a mock EnrichedAtom."""
    from pipeline.models.enrichment import EnrichedAtom

    return EnrichedAtom(
        enrichment_id=str(uuid.uuid4()),
        atom_id=atom_id,
        enriched_text="Led the team to deliver 30% improvement.",
        enrichment_version="enricher:deadbeef01234567",
        provider_name="claude_subprocess",
        model_id="haiku",
        score_technical_depth=3.0,
        score_commercial_relevance=4.0,
        score_seniority_signal=3.5,
        score_evidence_quality=3.5,
        score_clarity=4.0,
        score_overall=3.5,
        gap_labels=["no_metrics"],
        transformations_applied=["quantification"],
        support_flags=["metric_claimed"],
        metric_placeholders=[],
        review_verdict=verdict,
        review_reasons=[] if verdict == "passed" else ["invented_metric"],
        reviewer_provider="claude_subprocess",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )


def _make_provider(
    *,
    healthy: bool = True,
    provider_name: str = "claude_subprocess",
    model: str = "haiku",
) -> MagicMock:
    """Build a mock IntelligenceProvider."""
    provider = MagicMock()
    provider.provider_name = provider_name
    provider.health_check.return_value = healthy
    provider.invoke.return_value = "OK"
    return provider


def _make_registry(provider: MagicMock) -> MagicMock:
    """Build a mock ProviderRegistry that returns provider for any stage."""
    registry = MagicMock()
    registry.get_provider.return_value = provider
    registry._stage_config.return_value = ("claude_subprocess", "haiku")
    registry._get_or_create.return_value = provider
    return registry


def _setup_db(tmp_path: Path) -> sqlite3.Connection:
    """Create a temp DB with atoms table and a few accepted atoms."""
    db_path = tmp_path / "test.db"
    from pipeline.db.migrator import get_connection, run_migrations

    run_migrations(str(db_path))
    conn = get_connection(str(db_path))

    for i in range(3):
        atom_id = f"atom-{i}"
        conn.execute(
            """INSERT INTO atoms
               (atom_id, text_canonical, atom_type, review_status, created_at, updated_at)
               VALUES (?, ?, ?, 'accepted', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
            (atom_id, f"Managed project {i} with budget.", "achievement"),
        )
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# AC1: score-atoms --help
# ---------------------------------------------------------------------------


class TestScoreAtomsCli:
    """Tests for score_atoms_cli()."""

    def test_help_exits_0(self):
        """AC1: --help exits with code 0."""
        from pipeline.cli import score_atoms_cli

        with pytest.raises(SystemExit) as exc_info:
            score_atoms_cli(["--help"])
        assert exc_info.value.code == 0

    def test_help_contains_required_flags(self, capsys):
        """AC1: --help output mentions --atom-id, --provider, --model."""
        from pipeline.cli import score_atoms_cli

        with pytest.raises(SystemExit):
            score_atoms_cli(["--help"])
        captured = capsys.readouterr()
        assert "--atom-id" in captured.out
        assert "--provider" in captured.out
        assert "--model" in captured.out

    def test_batch_calls_score_atoms_batch(self, tmp_path, capsys):
        """AC2: Batch mode calls score_atoms_batch and prints summary to stdout."""
        from pipeline.cli import score_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)
        scores = [_make_atom_score(f"atom-{i}", overall=3.0 + i * 0.1) for i in range(3)]

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_SCORE_BATCH_PATCH, return_value=scores) as mock_batch:
            score_atoms_cli(["--db", str(tmp_path / "test.db")])

        mock_batch.assert_called_once()
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["total_scored"] == 3
        assert "avg_overall" in data
        assert "top_gap_labels" in data

    def test_batch_progress_to_stderr(self, tmp_path, capsys):
        """AC10: Batch mode progress appears on stderr, not stdout."""
        from pipeline.cli import score_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)
        scores = [_make_atom_score("atom-0")]

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_SCORE_BATCH_PATCH, return_value=scores):
            score_atoms_cli(["--db", str(tmp_path / "test.db")])

        captured = capsys.readouterr()
        # stdout should be valid JSON, stderr should have progress info
        json.loads(captured.out)
        assert len(captured.err) > 0

    def test_single_atom_calls_score_atom(self, tmp_path, capsys):
        """AC3: --atom-id mode calls score_atom for the specified atom only."""
        from pipeline.cli import score_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)
        db_path = tmp_path / "single.db"

        # Set up a real DB with one atom
        _setup_db(tmp_path)
        db_path = tmp_path / "test.db"  # _setup_db creates test.db inside tmp_path

        score = _make_atom_score("atom-0", overall=4.2)
        # score_atom returns "" for atom_id — CLI must fix this
        from pipeline.models.enrichment import AtomScore
        partial_score = AtomScore(
            score_id=score.score_id,
            atom_id="",  # as returned by score_atom
            scorer_version=score.scorer_version,
            provider_name=score.provider_name,
            model_id=score.model_id,
            technical_depth=score.technical_depth,
            commercial_relevance=score.commercial_relevance,
            seniority_signal=score.seniority_signal,
            evidence_quality=score.evidence_quality,
            clarity=score.clarity,
            overall=score.overall,
            gap_labels=score.gap_labels,
            rationale=score.rationale,
            created_at=score.created_at,
        )

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_SCORE_ATOM_PATCH, return_value=partial_score) as mock_score_atom:
            score_atoms_cli(["--db", str(db_path), "--atom-id", "atom-0"])

        mock_score_atom.assert_called_once()
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["atom_id"] == "atom-0"
        assert "overall" in data

    def test_single_atom_missing_id_exits(self, tmp_path, capsys):
        """--atom-id with a non-existent ID exits with code 1."""
        from pipeline.cli import score_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)
        db_path = tmp_path / "empty.db"

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             pytest.raises(SystemExit) as exc_info:
            score_atoms_cli(["--db", str(db_path), "--atom-id", "nonexistent-id"])

        assert exc_info.value.code == 1

    def test_provider_override_uses_specified_provider(self, tmp_path, capsys):
        """AC9: --provider foo creates provider named 'foo' instead of registry default."""
        from pipeline.cli import score_atoms_cli

        override_provider = _make_provider(provider_name="my_provider")
        mock_registry = MagicMock()
        mock_registry._get_or_create.return_value = override_provider

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_SCORE_BATCH_PATCH, return_value=[]):
            score_atoms_cli(["--db", str(tmp_path / "test.db"), "--provider", "my_provider"])

        mock_registry._get_or_create.assert_called_once_with("my_provider", "haiku")

    def test_model_override_uses_specified_model(self, tmp_path, capsys):
        """--model bar uses the registry's provider type but overrides the model."""
        from pipeline.cli import score_atoms_cli

        mock_provider = _make_provider()
        mock_registry = MagicMock()
        mock_registry._stage_config.return_value = ("claude_subprocess", "haiku")
        mock_registry._get_or_create.return_value = mock_provider

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_SCORE_BATCH_PATCH, return_value=[]):
            score_atoms_cli(["--db", str(tmp_path / "test.db"), "--model", "sonnet"])

        mock_registry._get_or_create.assert_called_once_with("claude_subprocess", "sonnet")

    def test_callable_and_importable(self):
        """score_atoms_cli is importable and callable."""
        from pipeline.cli import score_atoms_cli

        assert callable(score_atoms_cli)


# ---------------------------------------------------------------------------
# enrich-atoms CLI tests
# ---------------------------------------------------------------------------


class TestEnrichAtomsCli:
    """Tests for enrich_atoms_cli()."""

    def test_help_exits_0(self):
        """AC4: --help exits with code 0."""
        from pipeline.cli import enrich_atoms_cli

        with pytest.raises(SystemExit) as exc_info:
            enrich_atoms_cli(["--help"])
        assert exc_info.value.code == 0

    def test_help_contains_required_flags(self, capsys):
        """AC4: --help output mentions all required flags."""
        from pipeline.cli import enrich_atoms_cli

        with pytest.raises(SystemExit):
            enrich_atoms_cli(["--help"])
        captured = capsys.readouterr()
        for flag in ("--atom-id", "--force", "--dry-run", "--provider", "--model", "--review"):
            assert flag in captured.out, f"Flag {flag} not found in --help output"

    def test_batch_calls_enrich_atoms_batch(self, tmp_path, capsys):
        """AC5: Batch mode calls enrich_atoms_batch and prints summary to stdout."""
        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)
        enriched = [
            _make_enriched_atom("atom-0", "passed"),
            _make_enriched_atom("atom-1", "passed"),
            _make_enriched_atom("atom-2", "flagged"),
        ]

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_ENRICH_BATCH_PATCH, return_value=enriched) as mock_batch:
            enrich_atoms_cli(["--db", str(tmp_path / "test.db")])

        mock_batch.assert_called_once()
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["total_enriched"] == 3
        assert data["passed_count"] == 2
        assert data["flagged_count"] == 1
        assert "atom-2" in data["flagged_atom_ids"]

    def test_batch_progress_to_stderr(self, tmp_path, capsys):
        """AC10: Batch mode progress appears on stderr, summary JSON on stdout."""
        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_ENRICH_BATCH_PATCH, return_value=[]):
            enrich_atoms_cli(["--db", str(tmp_path / "test.db")])

        captured = capsys.readouterr()
        json.loads(captured.out)  # stdout must be valid JSON
        assert len(captured.err) > 0  # stderr must have progress

    def test_dry_run_passes_flag_to_batch(self, tmp_path, capsys):
        """AC6: --dry-run passes dry_run=True to enrich_atoms_batch."""
        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_ENRICH_BATCH_PATCH, return_value=[]) as mock_batch:
            enrich_atoms_cli(["--db", str(tmp_path / "test.db"), "--dry-run"])

        call_kwargs = mock_batch.call_args.kwargs
        assert call_kwargs.get("dry_run") is True

    def test_dry_run_result_has_dry_run_true(self, tmp_path, capsys):
        """AC6: dry-run output includes dry_run=true."""
        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_ENRICH_BATCH_PATCH, return_value=[]):
            enrich_atoms_cli(["--db", str(tmp_path / "test.db"), "--dry-run"])

        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["dry_run"] is True

    def test_force_passes_flag_to_batch(self, tmp_path, capsys):
        """AC7: --force passes force=True to enrich_atoms_batch."""
        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_ENRICH_BATCH_PATCH, return_value=[]) as mock_batch:
            enrich_atoms_cli(["--db", str(tmp_path / "test.db"), "--force"])

        call_kwargs = mock_batch.call_args.kwargs
        assert call_kwargs.get("force") is True

    def test_provider_override_uses_specified_provider(self, tmp_path, capsys):
        """AC9: --provider foo creates provider named 'foo' instead of registry default."""
        from pipeline.cli import enrich_atoms_cli

        override_provider = _make_provider(provider_name="my_provider")
        mock_registry = MagicMock()
        mock_registry._get_or_create.return_value = override_provider

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_ENRICH_BATCH_PATCH, return_value=[]):
            enrich_atoms_cli(["--db", str(tmp_path / "test.db"), "--provider", "my_provider"])

        mock_registry._get_or_create.assert_called_once_with("my_provider", "haiku")

    def test_model_override_uses_specified_model(self, tmp_path, capsys):
        """--model bar overrides the model while using the stage's provider type."""
        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = MagicMock()
        mock_registry._stage_config.return_value = ("claude_subprocess", "haiku")
        mock_registry._get_or_create.return_value = mock_provider

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch(_ENRICH_BATCH_PATCH, return_value=[]):
            enrich_atoms_cli(["--db", str(tmp_path / "test.db"), "--model", "sonnet"])

        mock_registry._get_or_create.assert_called_once_with("claude_subprocess", "sonnet")

    def test_callable_and_importable(self):
        """enrich_atoms_cli is importable and callable."""
        from pipeline.cli import enrich_atoms_cli

        assert callable(enrich_atoms_cli)


# ---------------------------------------------------------------------------
# AC8: Interactive review mode
# ---------------------------------------------------------------------------


class TestEnrichAtomsReviewMode:
    """Tests for enrich_atoms_cli --review (interactive review mode)."""

    def _setup_flagged_db(self, tmp_path: Path) -> Path:
        """Create a DB with 2 flagged enrichments."""
        db_path = tmp_path / "review.db"
        from pipeline.db.migrator import get_connection, run_migrations

        run_migrations(str(db_path))
        conn = get_connection(str(db_path))

        for i in range(2):
            atom_id = f"atom-{i}"
            conn.execute(
                """INSERT INTO atoms
                   (atom_id, text_canonical, atom_type, review_status,
                    created_at, updated_at)
                   VALUES (?, ?, 'achievement', 'accepted',
                           '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
                (atom_id, f"Raw text for atom {i}."),
            )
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
                   VALUES (?, ?, ?, 'enricher:v1',
                           'claude_subprocess', 'haiku',
                           3.0, 3.0, 3.0, 3.0, 3.0, 3.0,
                           '[]', '[]', '[]', '[]',
                           'flagged', '["invented_metric"]',
                           'claude_subprocess',
                           '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
                (str(uuid.uuid4()), atom_id, f"Enriched text for atom {i}."),
            )
        conn.commit()
        conn.close()
        return db_path

    def test_accept_updates_verdict(self, tmp_path):
        """AC8: Accepting a flagged enrichment sets review_verdict='accepted'."""
        db_path = self._setup_flagged_db(tmp_path)
        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)

        # Provide 'a' (accept) for each prompt, then 'a' again
        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch("builtins.input", side_effect=["a", "a"]):
            enrich_atoms_cli(["--db", str(db_path), "--review"])

        from pipeline.db.migrator import get_connection

        conn = get_connection(str(db_path))
        verdicts = [
            row[0]
            for row in conn.execute(
                "SELECT review_verdict FROM enriched_atoms"
            ).fetchall()
        ]
        conn.close()
        assert all(v == "accepted" for v in verdicts)

    def test_revert_updates_verdict(self, tmp_path):
        """AC8: Reverting a flagged enrichment sets review_verdict='reverted'."""
        db_path = self._setup_flagged_db(tmp_path)
        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch("builtins.input", side_effect=["r", "r"]):
            enrich_atoms_cli(["--db", str(db_path), "--review"])

        from pipeline.db.migrator import get_connection

        conn = get_connection(str(db_path))
        verdicts = [
            row[0]
            for row in conn.execute(
                "SELECT review_verdict FROM enriched_atoms"
            ).fetchall()
        ]
        conn.close()
        assert all(v == "reverted" for v in verdicts)

    def test_skip_leaves_verdict_unchanged(self, tmp_path):
        """AC8: Skipping a flagged enrichment leaves review_verdict='flagged'."""
        db_path = self._setup_flagged_db(tmp_path)
        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=mock_registry), \
             patch("builtins.input", side_effect=["s", "s"]):
            enrich_atoms_cli(["--db", str(db_path), "--review"])

        from pipeline.db.migrator import get_connection

        conn = get_connection(str(db_path))
        verdicts = [
            row[0]
            for row in conn.execute(
                "SELECT review_verdict FROM enriched_atoms"
            ).fetchall()
        ]
        conn.close()
        assert all(v == "flagged" for v in verdicts)

    def test_no_flagged_enrichments_message(self, tmp_path, capsys):
        """AC8: When no flagged enrichments exist, a message is printed."""
        db_path = tmp_path / "empty.db"
        from pipeline.db.migrator import get_connection, run_migrations

        run_migrations(str(db_path))

        from pipeline.cli import enrich_atoms_cli

        mock_provider = _make_provider()
        mock_registry = _make_registry(mock_provider)

        with patch(_REGISTRY_PATCH, return_value=mock_registry):
            enrich_atoms_cli(["--db", str(db_path), "--review"])

        captured = capsys.readouterr()
        assert "No flagged" in captured.err or "no flagged" in captured.err.lower()


# ---------------------------------------------------------------------------
# pyproject.toml registration
# ---------------------------------------------------------------------------


def test_pyproject_scripts_score_atoms():
    """AC1: score-atoms is registered in pyproject.toml [project.scripts]."""
    import tomllib

    pyproject_path = Path(__file__).parent.parent.parent / "pyproject.toml"
    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    scripts = data["project"]["scripts"]
    assert "score-atoms" in scripts, "score-atoms not found in [project.scripts]"
    assert "score_atoms_cli" in scripts["score-atoms"]


def test_pyproject_scripts_enrich_atoms():
    """AC4: enrich-atoms is registered in pyproject.toml [project.scripts]."""
    import tomllib

    pyproject_path = Path(__file__).parent.parent.parent / "pyproject.toml"
    with open(pyproject_path, "rb") as f:
        data = tomllib.load(f)

    scripts = data["project"]["scripts"]
    assert "enrich-atoms" in scripts, "enrich-atoms not found in [project.scripts]"
    assert "enrich_atoms_cli" in scripts["enrich-atoms"]
