"""Tests for pipeline.atom_ops — manual atom capture."""

from __future__ import annotations

import io
import json
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime, timezone

import pytest

from pipeline.atom_ops import add_atom
from pipeline.models.atom_type import AtomType


class TestAddAtomBasic:
    """AC1: add_atom creates a valid atom record."""

    def test_add_atom_basic(self, temp_db):
        atom_id = add_atom(temp_db, "achievement", "Shipped feature X")
        row = temp_db.execute(
            "SELECT atom_id, atom_type, text_canonical, review_status FROM atoms WHERE atom_id = ?",
            (atom_id,),
        ).fetchone()
        assert row is not None
        assert row[0] == atom_id
        assert row[1] == "achievement"
        assert row[2] == "Shipped feature X"
        assert row[3] == "pending"
        # atom_id should be a valid UUID
        uuid.UUID(atom_id)


class TestAddAtomEvidenceRefs:
    """AC2: evidence_refs contain manual_entry source."""

    def test_add_atom_evidence_refs(self, temp_db):
        atom_id = add_atom(temp_db, "project", "Built data pipeline")
        row = temp_db.execute(
            "SELECT evidence_refs FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        refs = json.loads(row[0])
        assert len(refs) == 1
        assert refs[0]["source"] == "manual_entry"
        # Validate added_at is a valid ISO timestamp
        datetime.fromisoformat(refs[0]["added_at"])


class TestAddAtomTypeValidation:
    """AC3: atom_type validated against enum."""

    def test_add_atom_invalid_type(self, temp_db):
        with pytest.raises(ValueError, match="Invalid atom_type"):
            add_atom(temp_db, "bogus", "text")

    def test_add_atom_all_valid_types(self, temp_db):
        for atom_type in AtomType:
            atom_id = add_atom(temp_db, atom_type.value, f"text for {atom_type.value}")
            assert atom_id is not None


class TestAddAtomRoleValidation:
    """AC4/AC5: role_id validated against roles table."""

    def test_add_atom_invalid_role_id(self, temp_db):
        with pytest.raises(ValueError, match="Role not found"):
            add_atom(temp_db, "achievement", "text", role_id="no-such-role")

    def test_add_atom_valid_role_id(self, temp_db):
        role_id = str(uuid.uuid4())
        temp_db.execute(
            "INSERT INTO roles (role_id, company, title) VALUES (?, ?, ?)",
            (role_id, "Acme Corp", "Engineer"),
        )
        temp_db.commit()

        atom_id = add_atom(temp_db, "achievement", "Led migration", role_id=role_id)
        row = temp_db.execute(
            "SELECT role_id FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        assert row[0] == role_id


class TestAddAtomTags:
    """AC6: tags parsed into domain_tags."""

    def test_add_atom_with_tags(self, temp_db):
        atom_id = add_atom(
            temp_db,
            "skill_evidence",
            "text",
            tags="aws,terraform,cloud infrastructure",
        )
        row = temp_db.execute(
            "SELECT domain_tags FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        tags = json.loads(row[0])
        assert "aws" in tags
        assert "terraform" in tags
        assert "cloud infrastructure" in tags


class TestAddAtomTextValidation:
    """AC7: empty text rejected."""

    def test_add_atom_empty_text(self, temp_db):
        with pytest.raises(ValueError, match="cannot be empty"):
            add_atom(temp_db, "achievement", "")

    def test_add_atom_whitespace_only_text(self, temp_db):
        with pytest.raises(ValueError, match="cannot be empty"):
            add_atom(temp_db, "achievement", "   ")


class TestAddAtomTimestamps:
    """Timestamps are valid ISO within recent window."""

    def test_add_atom_timestamps(self, temp_db):
        before = datetime.now(timezone.utc)
        atom_id = add_atom(temp_db, "responsibility", "Managed team of 5")
        after = datetime.now(timezone.utc)

        row = temp_db.execute(
            "SELECT created_at, updated_at FROM atoms WHERE atom_id = ?", (atom_id,)
        ).fetchone()
        created = datetime.fromisoformat(row[0])
        updated = datetime.fromisoformat(row[1])

        assert before <= created <= after
        assert before <= updated <= after


class TestAddAtomCLI:
    """AC8: CLI entry point prints atom ID."""

    def test_cli_add_atom(self, tmp_path):
        from pipeline.db.migrator import run_migrations

        db_path = str(tmp_path / "test_cli.db")
        run_migrations(db_path)

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from pipeline.cli import add_atom_cli; add_atom_cli()",
                "--type",
                "achievement",
                "--text",
                "Led migration to Kubernetes, reducing deploy time by 60%",
                "--db",
                db_path,
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"stderr: {result.stderr}"
        output = result.stdout.strip()
        # Output should contain a valid UUID
        uuid.UUID(output)

        # Verify atom exists in DB
        conn = sqlite3.connect(db_path)
        row = conn.execute(
            "SELECT atom_id FROM atoms WHERE atom_id = ?", (output,)
        ).fetchone()
        conn.close()
        assert row is not None
