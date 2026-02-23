"""Tests for pipeline.atom_ops — $EDITOR-based atom editing."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from pipeline.atom_ops import edit_atom

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _setup_db() -> sqlite3.Connection:
    """Create an in-memory DB with all migrations applied."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    for sql_file in sorted(MIGRATIONS_DIR.iterdir()):
        if sql_file.suffix == ".sql":
            conn.executescript(sql_file.read_text())
            conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _insert_atom(
    conn: sqlite3.Connection,
    atom_id: str | None = None,
    text_canonical: str = "Led migration of 500 microservices to Kubernetes",
    atom_type: str = "achievement",
    metrics: dict | None = None,
    domain_tags: list[str] | None = None,
    tool_tags: list[str] | None = None,
) -> str:
    """Insert a test atom and return its ID."""
    aid = atom_id or str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    if domain_tags is None:
        domain_tags = ["cloud", "infrastructure"]
    if tool_tags is None:
        tool_tags = ["kubernetes", "docker"]
    conn.execute(
        """INSERT INTO atoms (
            atom_id, atom_type, text_canonical, metrics,
            domain_tags, tool_tags, review_status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'accepted', ?, ?)""",
        (
            aid,
            atom_type,
            text_canonical,
            json.dumps(metrics) if metrics is not None else None,
            json.dumps(domain_tags),
            json.dumps(tool_tags),
            now,
            now,
        ),
    )
    conn.commit()
    return aid


def _insert_embedding(conn: sqlite3.Connection, atom_id: str) -> str:
    """Insert a test atom_embeddings row and return the embedding_id."""
    eid = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """INSERT INTO atom_embeddings (
            embedding_id, atom_id, embedding, text_canonical_hash,
            model_version, generated_at
        ) VALUES (?, ?, ?, ?, ?, ?)""",
        (eid, atom_id, b"\x00" * 16, "hash123", "all-MiniLM-L6-v2", now),
    )
    conn.commit()
    return eid


def _make_editor_side_effect(changes: dict | None = None, *, noop: bool = False):
    """Create a side_effect function for mocking subprocess.run.

    Args:
        changes: Dict of field changes to apply to the temp file JSON.
        noop: If True, the editor exits without modifying the file.
    """
    def side_effect(cmd, **kwargs):
        tmp_path = cmd[1]
        if noop:
            # Reset mtime to before-value by reading without writing
            return subprocess.CompletedProcess(cmd, 0)

        with open(tmp_path, encoding="utf-8") as f:
            data = json.load(f)

        if changes:
            data.update(changes)

        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")

        return subprocess.CompletedProcess(cmd, 0)

    return side_effect


def _make_noop_editor_side_effect():
    """Create a side_effect that reads but doesn't write, preserving mtime."""
    def side_effect(cmd, **kwargs):
        tmp_path = cmd[1]
        # Record mtime before
        mtime_before = os.path.getmtime(tmp_path)
        # Read without writing
        with open(tmp_path, encoding="utf-8") as f:
            _ = f.read()
        # Reset mtime to original
        os.utime(tmp_path, (mtime_before, mtime_before))
        return subprocess.CompletedProcess(cmd, 0)

    return side_effect


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestEditAtomLoadsFields:
    """AC1: edit_atom loads correct fields into the temp file."""

    def test_edit_atom_loads_fields(self, tmp_path):
        conn = _setup_db()
        atom_id = _insert_atom(
            conn,
            text_canonical="Built ML pipeline",
            atom_type="project",
            metrics={"revenue": "$2M"},
            domain_tags=["ml", "data"],
            tool_tags=["python", "spark"],
        )

        captured_data = {}

        def capture_side_effect(cmd, **kwargs):
            tmp_file = cmd[1]
            with open(tmp_file, encoding="utf-8") as f:
                captured_data["content"] = json.load(f)
            # Don't modify — triggers noop via unchanged mtime
            mtime = os.path.getmtime(tmp_file)
            os.utime(tmp_file, (mtime, mtime))
            return subprocess.CompletedProcess(cmd, 0)

        with patch("pipeline.atom_ops.subprocess.run", side_effect=capture_side_effect):
            edit_atom(conn, atom_id)

        assert "content" in captured_data
        content = captured_data["content"]
        assert set(content.keys()) == {"text_canonical", "atom_type", "metrics", "domain_tags", "tool_tags"}
        assert content["text_canonical"] == "Built ML pipeline"
        assert content["atom_type"] == "project"
        assert content["metrics"] == {"revenue": "$2M"}
        assert content["domain_tags"] == ["ml", "data"]
        assert content["tool_tags"] == ["python", "spark"]

        conn.close()


class TestEditAtomUpdatesDB:
    """AC2: Successful edit updates DB."""

    def test_edit_atom_updates_db(self):
        conn = _setup_db()
        atom_id = _insert_atom(conn, text_canonical="Old text")

        # Get original updated_at
        original_updated_at = conn.execute(
            "SELECT updated_at FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()[0]

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"text_canonical": "New text"}),
        ):
            edit_atom(conn, atom_id)

        row = conn.execute(
            "SELECT text_canonical, updated_at FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()
        assert row[0] == "New text"
        assert row[1] != original_updated_at  # updated_at refreshed

        conn.close()


class TestEditAtomTypeChange:
    """AC3: Valid atom type change succeeds."""

    def test_edit_atom_type_change(self):
        conn = _setup_db()
        atom_id = _insert_atom(conn, atom_type="achievement")

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"atom_type": "leadership"}),
        ):
            edit_atom(conn, atom_id)

        row = conn.execute(
            "SELECT atom_type FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert row[0] == "leadership"

        conn.close()


class TestEditAtomInvalidType:
    """AC4: Invalid atom type is rejected."""

    def test_edit_atom_invalid_type(self, capsys):
        conn = _setup_db()
        atom_id = _insert_atom(conn, atom_type="achievement")

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"atom_type": "bogus"}),
        ):
            edit_atom(conn, atom_id)

        # DB unchanged
        row = conn.execute(
            "SELECT atom_type FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert row[0] == "achievement"

        captured = capsys.readouterr()
        assert "Invalid atom_type" in captured.out
        assert "bogus" in captured.out

        conn.close()


class TestEditAtomEmptyText:
    """AC5: Empty text_canonical is rejected."""

    def test_edit_atom_empty_text(self, capsys):
        conn = _setup_db()
        atom_id = _insert_atom(conn, text_canonical="Original text")

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"text_canonical": ""}),
        ):
            edit_atom(conn, atom_id)

        # DB unchanged
        row = conn.execute(
            "SELECT text_canonical FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert row[0] == "Original text"

        captured = capsys.readouterr()
        assert "text_canonical" in captured.out

        conn.close()


class TestEditAtomNoChange:
    """AC6: Unchanged file is no-op."""

    def test_edit_atom_no_change(self):
        conn = _setup_db()
        atom_id = _insert_atom(conn, text_canonical="Unchanged text")

        original_updated_at = conn.execute(
            "SELECT updated_at FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()[0]

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_noop_editor_side_effect(),
        ):
            edit_atom(conn, atom_id)

        row = conn.execute(
            "SELECT text_canonical, updated_at FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()
        assert row[0] == "Unchanged text"
        assert row[1] == original_updated_at  # updated_at NOT refreshed

        conn.close()


class TestEditAtomStalesEmbedding:
    """AC7: Text change deletes embedding."""

    def test_edit_atom_stales_embedding(self):
        conn = _setup_db()
        atom_id = _insert_atom(conn, text_canonical="Old text")
        _insert_embedding(conn, atom_id)

        # Verify embedding exists
        count = conn.execute(
            "SELECT COUNT(*) FROM atom_embeddings WHERE atom_id = ?", (atom_id,)
        ).fetchone()[0]
        assert count == 1

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"text_canonical": "New text"}),
        ):
            edit_atom(conn, atom_id)

        # Embedding should be deleted
        count = conn.execute(
            "SELECT COUNT(*) FROM atom_embeddings WHERE atom_id = ?", (atom_id,)
        ).fetchone()[0]
        assert count == 0

        conn.close()


class TestEditAtomPreservesEmbedding:
    """AC8: Non-text change preserves embedding."""

    def test_edit_atom_preserves_embedding(self):
        conn = _setup_db()
        atom_id = _insert_atom(conn, text_canonical="Same text")
        _insert_embedding(conn, atom_id)

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"domain_tags": ["ml", "data"]}),
        ):
            edit_atom(conn, atom_id)

        # Embedding should still exist
        count = conn.execute(
            "SELECT COUNT(*) FROM atom_embeddings WHERE atom_id = ?", (atom_id,)
        ).fetchone()[0]
        assert count == 1

        conn.close()


class TestEditAtomNotFound:
    """AC9: Atom not found raises ValueError."""

    def test_edit_atom_not_found(self):
        conn = _setup_db()
        with pytest.raises(ValueError, match="Atom not found: nonexistent-uuid"):
            edit_atom(conn, "nonexistent-uuid")
        conn.close()


class TestEditAtomMetricsValidation:
    """Metrics validation: string rejected, dict accepted."""

    def test_edit_atom_metrics_string_rejected(self, capsys):
        conn = _setup_db()
        atom_id = _insert_atom(conn, metrics=None)

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"metrics": "not a dict"}),
        ):
            edit_atom(conn, atom_id)

        # DB unchanged — metrics should still be None
        row = conn.execute(
            "SELECT metrics FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert row[0] is None

        captured = capsys.readouterr()
        assert "metrics" in captured.out

        conn.close()

    def test_edit_atom_metrics_dict_accepted(self):
        conn = _setup_db()
        atom_id = _insert_atom(conn, metrics=None)

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"metrics": {"revenue": "$1M"}}),
        ):
            edit_atom(conn, atom_id)

        row = conn.execute(
            "SELECT metrics FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert json.loads(row[0]) == {"revenue": "$1M"}

        conn.close()


class TestEditAtomTagsValidation:
    """Tags validation: string rejected, list of strings accepted."""

    def test_edit_atom_domain_tags_string_rejected(self, capsys):
        conn = _setup_db()
        atom_id = _insert_atom(conn, domain_tags=["original"])

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"domain_tags": "not an array"}),
        ):
            edit_atom(conn, atom_id)

        # DB unchanged
        row = conn.execute(
            "SELECT domain_tags FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert json.loads(row[0]) == ["original"]

        captured = capsys.readouterr()
        assert "domain_tags" in captured.out

        conn.close()

    def test_edit_atom_domain_tags_list_accepted(self):
        conn = _setup_db()
        atom_id = _insert_atom(conn, domain_tags=["original"])

        with patch(
            "pipeline.atom_ops.subprocess.run",
            side_effect=_make_editor_side_effect({"domain_tags": ["ml", "data"]}),
        ):
            edit_atom(conn, atom_id)

        row = conn.execute(
            "SELECT domain_tags FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert json.loads(row[0]) == ["ml", "data"]

        conn.close()


class TestCliEditAtomNotFound:
    """CLI: edit-atom with nonexistent atom exits 1."""

    def test_cli_edit_atom_not_found(self, tmp_path):
        db_path = tmp_path / "test.db"

        # Create DB with migrations
        from pipeline.db.migrator import run_migrations
        run_migrations(str(db_path))

        import sys

        result = subprocess.run(
            [
                sys.executable, "-c",
                "from pipeline.cli import edit_atom_cli; "
                f"edit_atom_cli(['--atom-id', 'nonexistent', '--db', '{db_path}'])",
            ],
            capture_output=True,
            text=True,
            cwd=str(Path(__file__).resolve().parent.parent.parent),
        )
        assert result.returncode == 1
        assert "Atom not found" in result.stderr
