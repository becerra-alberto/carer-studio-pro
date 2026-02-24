"""Tests for migrations 011, 012, and 013.

Migration 011 (story 13.1) — Verifies expanded CHECK constraint, data preservation
during table swap, application_status_history table creation, foreign keys, and
index recreation.

Migration 012 (story 13.2) — Verifies retirement columns added, CHECK constraint
enforced, run_selections atom_id index created, and existing atoms unchanged.

Migration 013 (story 13.3) — Verifies table creation, CHECK constraints, index
existence, data preservation during background_tasks swap, and cache key uniqueness.
"""

import sqlite3
import uuid
from pathlib import Path

import pytest

from pipeline.db.migrator import get_connection, run_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "db" / "migrations"

NOW = "2026-02-23T10:00:00+00:00"




def _uuid() -> str:
    return str(uuid.uuid4())


# ---- Fixtures ----


@pytest.fixture
def tmp_db(tmp_path) -> str:
    """Path to a temporary database file."""
    return str(tmp_path / "test.db")


@pytest.fixture
def migrated_db(tmp_db) -> str:
    """Fully-migrated database (all migrations applied)."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    return tmp_db


@pytest.fixture
def migrated_conn(migrated_db) -> sqlite3.Connection:
    """Connection to a fully-migrated database with foreign keys enabled."""
    conn = get_connection(migrated_db)
    conn.execute("PRAGMA foreign_keys = ON")
    yield conn
    conn.close()


def _apply_migrations_up_to(db_path: str, stop_before: str) -> None:
    """Apply migrations in order, stopping before the named file."""
    conn = get_connection(db_path)
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS _migrations (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                filename  TEXT NOT NULL UNIQUE,
                applied_at TEXT NOT NULL
            )"""
        )
        conn.commit()

        files = sorted(
            f for f in MIGRATIONS_DIR.iterdir()
            if f.suffix == ".sql" and f.name < stop_before
        )
        for migration_file in files:
            sql = migration_file.read_text(encoding="utf-8")
            conn.executescript(sql)
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute(
                "INSERT INTO _migrations (filename, applied_at) VALUES (?, ?)",
                (migration_file.name, "2026-01-01T00:00:00Z"),
            )
            conn.commit()
    finally:
        conn.close()


def _apply_single_migration(db_path: str, filename: str) -> None:
    """Apply a single named migration file."""
    migration_file = MIGRATIONS_DIR / filename
    sql = migration_file.read_text(encoding="utf-8")
    conn = get_connection(db_path)
    try:
        conn.executescript(sql)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO _migrations (filename, applied_at) VALUES (?, ?)",
            (migration_file.name, "2026-01-01T00:00:00Z"),
        )
        conn.commit()
    finally:
        conn.close()


def _insert_application(conn: sqlite3.Connection, status: str, **kwargs) -> str:
    """Insert an application row and return its ID."""
    app_id = kwargs.get("application_id", _uuid())
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at, company,
            job_title, location, description, status, notes,
            linkedin_job_id, work_arrangement, employment_type, seniority_level)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            app_id,
            kwargs.get("source", "linkedin"),
            kwargs.get("source_url", "https://linkedin.com/jobs/view/123"),
            kwargs.get("captured_at", "2026-01-15T10:00:00Z"),
            kwargs.get("company", "Acme Corp"),
            kwargs.get("job_title", "Senior Engineer"),
            kwargs.get("location", "Remote"),
            kwargs.get("description", "Job description text"),
            status,
            kwargs.get("notes", ""),
            kwargs.get("linkedin_job_id", None),
            kwargs.get("work_arrangement", None),
            kwargs.get("employment_type", None),
            kwargs.get("seniority_level", None),
        ),
    )
    conn.commit()
    return app_id


# ---- Migration 011 Tests ----


def test_migration_011_creates_expanded_applications_table(migrated_conn):
    """Apply migrations 001-011 on a fresh temp DB. Assert status column
    exists. Insert with status='interviewing' succeeds. Insert with
    status='invalid' raises IntegrityError."""
    conn = migrated_conn

    # Verify status column exists via PRAGMA table_info
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(applications)").fetchall()
    }
    assert "status" in columns

    # Insert with 'interviewing' succeeds
    app_id = _insert_application(conn, "interviewing")
    row = conn.execute(
        "SELECT status FROM applications WHERE application_id = ?", (app_id,)
    ).fetchone()
    assert row[0] == "interviewing"

    # Insert with invalid status fails
    with pytest.raises(sqlite3.IntegrityError):
        _insert_application(conn, "invalid")


def test_migration_011_preserves_existing_data(tmp_db):
    """Apply migrations 001-010. Insert 5 applications with different statuses.
    Apply migration 011. Assert all 5 rows preserved with identical values."""
    _apply_migrations_up_to(tmp_db, "011_expand_application_status.sql")

    conn = get_connection(tmp_db)
    statuses = ["captured", "drafted", "applied", "rejected", "offer"]
    app_ids = []
    for status in statuses:
        app_id = _insert_application(conn, status, company=f"Company-{status}")
        app_ids.append(app_id)
    conn.close()

    # Apply migration 011
    _apply_single_migration(tmp_db, "011_expand_application_status.sql")

    conn = get_connection(tmp_db)
    for app_id, status in zip(app_ids, statuses):
        row = conn.execute(
            "SELECT status, company FROM applications WHERE application_id = ?",
            (app_id,),
        ).fetchone()
        assert row is not None, f"Application {app_id} missing after migration"
        assert row[0] == status
        assert row[1] == f"Company-{status}"

    # Total count unchanged
    count = conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0]
    assert count == 5
    conn.close()


def test_migration_011_creates_status_history_table(migrated_conn):
    """Assert application_status_history table exists with correct columns."""
    conn = migrated_conn

    # Table exists
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='application_status_history'"
        ).fetchall()
    }
    assert "application_status_history" in tables

    # Verify columns
    columns = {
        row[1]
        for row in conn.execute(
            "PRAGMA table_info(application_status_history)"
        ).fetchall()
    }
    expected = {
        "history_id",
        "application_id",
        "old_status",
        "new_status",
        "changed_at",
        "changed_by",
        "note",
    }
    assert expected == columns


def test_migration_011_recreates_indexes(migrated_conn):
    """Assert idx_applications_status, idx_status_history_app_id, and
    idx_status_history_changed_at all exist after migration 011."""
    conn = migrated_conn

    indexes = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
        ).fetchall()
    }
    assert "idx_applications_status" in indexes
    assert "idx_status_history_app_id" in indexes
    assert "idx_status_history_changed_at" in indexes


def test_migration_011_history_foreign_key(migrated_conn):
    """Insert a history row referencing a non-existent application_id.
    Assert IntegrityError when foreign keys are ON."""
    conn = migrated_conn

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO application_status_history
               (application_id, old_status, new_status, changed_at, changed_by)
               VALUES (?, ?, ?, ?, ?)""",
            (_uuid(), "captured", "applied", "2026-02-23T10:00:00Z", "user"),
        )


def test_migration_011_foreign_keys_restored(tmp_db):
    """Assert PRAGMA foreign_keys returns 1 after migration 011 completes."""
    run_migrations(tmp_db, MIGRATIONS_DIR)
    conn = get_connection(tmp_db)
    fk_status = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    assert fk_status == 1
    conn.close()


def test_migration_011_preserves_post_003_columns(tmp_db):
    """Insert applications with non-null linkedin_job_id, work_arrangement,
    employment_type, seniority_level. Apply migration 011. Assert all four
    columns retain their values and column names are job_title/description."""
    _apply_migrations_up_to(tmp_db, "011_expand_application_status.sql")

    conn = get_connection(tmp_db)
    app1_id = _insert_application(
        conn,
        "captured",
        linkedin_job_id="LI-12345",
        work_arrangement="Remote",
        employment_type="Full-time",
        seniority_level="Mid-Senior level",
    )
    app2_id = _insert_application(
        conn,
        "applied",
        linkedin_job_id="LI-67890",
        work_arrangement="Hybrid",
        employment_type="Contract",
        seniority_level="Director",
    )
    conn.close()

    # Apply migration 011
    _apply_single_migration(tmp_db, "011_expand_application_status.sql")

    conn = get_connection(tmp_db)

    # Verify column names are job_title and description (not role_title/jd_text)
    col_names = [
        row[1] for row in conn.execute("PRAGMA table_info(applications)").fetchall()
    ]
    assert "job_title" in col_names
    assert "description" in col_names
    assert "role_title" not in col_names
    assert "jd_text" not in col_names

    # Verify values preserved for app1
    row1 = conn.execute(
        """SELECT linkedin_job_id, work_arrangement, employment_type, seniority_level
           FROM applications WHERE application_id = ?""",
        (app1_id,),
    ).fetchone()
    assert row1 == ("LI-12345", "Remote", "Full-time", "Mid-Senior level")

    # Verify values preserved for app2
    row2 = conn.execute(
        """SELECT linkedin_job_id, work_arrangement, employment_type, seniority_level
           FROM applications WHERE application_id = ?""",
        (app2_id,),
    ).fetchone()
    assert row2 == ("LI-67890", "Hybrid", "Contract", "Director")

    conn.close()


def test_migration_011_recreates_linkedin_job_id_index(migrated_conn):
    """Assert idx_applications_linkedin_job_id index exists after migration 011."""
    conn = migrated_conn

    result = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' "
        "AND name='idx_applications_linkedin_job_id'"
    ).fetchone()
    assert result is not None


def test_migration_011_status_history_accepts_records(migrated_conn):
    """Insert a status history record for an existing application.
    Assert it is retrievable by application_id (AC5)."""
    conn = migrated_conn

    # Create an application first
    app_id = _insert_application(conn, "applied")

    # Insert history record
    conn.execute(
        """INSERT INTO application_status_history
           (application_id, old_status, new_status, changed_at, changed_by)
           VALUES (?, ?, ?, ?, ?)""",
        (app_id, "applied", "interviewing", "2026-02-23T10:00:00Z", "user"),
    )
    conn.commit()

    # Retrieve by application_id
    row = conn.execute(
        """SELECT old_status, new_status, changed_at, changed_by
           FROM application_status_history WHERE application_id = ?""",
        (app_id,),
    ).fetchone()
    assert row == ("applied", "interviewing", "2026-02-23T10:00:00Z", "user")


# ---- test_migration_012_adds_retirement_columns (AC1) ----


def test_migration_012_adds_retirement_columns(migrated_conn):
    """Apply migrations through 012. Assert retirement_status and
    retirement_reason columns exist on atoms table. New atoms default
    to NULL for both columns."""
    conn = migrated_conn

    columns = {
        row[1]: {"type": row[2], "notnull": row[3], "dflt_value": row[4], "pk": row[5]}
        for row in conn.execute("PRAGMA table_info(atoms)").fetchall()
    }

    assert "retirement_status" in columns
    assert "retirement_reason" in columns
    assert columns["retirement_status"]["type"] == "TEXT"
    assert columns["retirement_reason"]["type"] == "TEXT"
    # Both are nullable (notnull == 0)
    assert columns["retirement_status"]["notnull"] == 0
    assert columns["retirement_reason"]["notnull"] == 0

    # Insert an atom and verify defaults are NULL
    atom_id = _uuid()
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'achievement', 'Test claim', 'accepted', ?, ?)""",
        (atom_id, NOW, NOW),
    )
    conn.commit()

    row = conn.execute(
        "SELECT retirement_status, retirement_reason FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] is None
    assert row[1] is None


# ---- test_migration_012_retirement_check_constraint (AC2) ----


def test_migration_012_retirement_check_constraint(migrated_conn):
    """Valid retirement_status values succeed; invalid values raise IntegrityError."""
    conn = migrated_conn

    # Insert atom
    atom_id = _uuid()
    conn.execute(
        """INSERT INTO atoms
           (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
           VALUES (?, 'achievement', 'Test claim', 'accepted', ?, ?)""",
        (atom_id, NOW, NOW),
    )
    conn.commit()

    # Setting to 'retired' succeeds
    conn.execute(
        "UPDATE atoms SET retirement_status = 'retired' WHERE atom_id = ?",
        (atom_id,),
    )
    conn.commit()
    row = conn.execute(
        "SELECT retirement_status FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] == "retired"

    # Setting to NULL succeeds (re-activate)
    conn.execute(
        "UPDATE atoms SET retirement_status = NULL WHERE atom_id = ?",
        (atom_id,),
    )
    conn.commit()
    row = conn.execute(
        "SELECT retirement_status FROM atoms WHERE atom_id = ?",
        (atom_id,),
    ).fetchone()
    assert row[0] is None

    # Setting to 'invalid' fails
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "UPDATE atoms SET retirement_status = 'invalid' WHERE atom_id = ?",
            (atom_id,),
        )


# ---- test_migration_012_creates_run_selections_atom_index (AC3) ----


def test_migration_012_creates_run_selections_atom_index(migrated_conn):
    """Assert idx_run_selections_atom_id index exists after migration 012."""
    conn = migrated_conn

    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_run_selections_atom_id'"
    ).fetchone()
    assert row is not None
    assert row[0] == "idx_run_selections_atom_id"


# ---- test_migration_012_existing_atoms_unchanged ----


def test_migration_012_existing_atoms_unchanged(tmp_path):
    """Insert atoms before migration 012, apply 012, verify all have NULL retirement columns."""
    db_path = str(tmp_path / "pre_012.db")

    # Apply migrations up to 010 (all that exist before 012)
    # We use a temp dir with only pre-012 migrations
    pre_012_dir = tmp_path / "pre_012_migrations"
    pre_012_dir.mkdir()

    for f in sorted(MIGRATIONS_DIR.iterdir()):
        if f.suffix == ".sql" and f.name < "012_":
            import shutil
            shutil.copy2(f, pre_012_dir / f.name)

    run_migrations(db_path, pre_012_dir)

    # Insert 3 atoms
    conn = get_connection(db_path)
    atom_ids = []
    for i in range(3):
        aid = _uuid()
        conn.execute(
            """INSERT INTO atoms
               (atom_id, atom_type, text_canonical, review_status, created_at, updated_at)
               VALUES (?, 'achievement', ?, 'accepted', ?, ?)""",
            (aid, f"Existing claim {i}", NOW, NOW),
        )
        atom_ids.append(aid)
    conn.commit()
    conn.close()

    # Now apply all migrations (including 012)
    run_migrations(db_path, MIGRATIONS_DIR)

    conn = get_connection(db_path)
    for aid in atom_ids:
        row = conn.execute(
            "SELECT retirement_status, retirement_reason FROM atoms WHERE atom_id = ?",
            (aid,),
        ).fetchone()
        assert row[0] is None, f"atom {aid} retirement_status should be NULL"
        assert row[1] is None, f"atom {aid} retirement_reason should be NULL"
    conn.close()


# ---- Cache table tests ----


def test_migration_013_creates_cache_table(migrated_db):
    """Assert cache table exists with correct columns after migration 013."""
    conn = get_connection(migrated_db)

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='cache'"
        ).fetchall()
    }
    assert "cache" in tables

    columns = {
        row[1]: {"type": row[2], "notnull": row[3], "pk": row[5]}
        for row in conn.execute("PRAGMA table_info(cache)").fetchall()
    }
    assert set(columns.keys()) == {"cache_key", "output_json", "prompt_file", "created_at"}
    assert columns["cache_key"]["pk"] == 1
    assert columns["output_json"]["notnull"] == 1
    assert columns["prompt_file"]["notnull"] == 1
    assert columns["created_at"]["notnull"] == 1

    conn.close()


def test_migration_013_cache_insert_and_retrieve(migrated_conn):
    """Insert a cache row and retrieve it by cache_key."""
    conn = migrated_conn

    conn.execute(
        "INSERT INTO cache (cache_key, output_json, prompt_file, created_at) VALUES (?, ?, ?, ?)",
        ("abc123", '{"result": true}', "analyzer_v2.md", "2026-02-23T10:00:00Z"),
    )
    conn.commit()

    row = conn.execute(
        "SELECT output_json FROM cache WHERE cache_key = ?", ("abc123",)
    ).fetchone()
    assert row is not None
    assert row[0] == '{"result": true}'


def test_migration_013_cache_key_uniqueness(migrated_conn):
    """Duplicate cache_key raises IntegrityError."""
    conn = migrated_conn

    conn.execute(
        "INSERT INTO cache (cache_key, output_json, prompt_file, created_at) VALUES (?, ?, ?, ?)",
        ("abc123", '{"result": true}', "analyzer_v2.md", "2026-02-23T10:00:00Z"),
    )
    conn.commit()

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO cache (cache_key, output_json, prompt_file, created_at) VALUES (?, ?, ?, ?)",
            ("abc123", '{"result": false}', "analyzer_v2.md", "2026-02-23T11:00:00Z"),
        )


# ---- Application feedback table tests ----


def test_migration_013_creates_feedback_table(migrated_db):
    """Assert application_feedback table exists with correct columns and index."""
    conn = get_connection(migrated_db)

    columns = {
        row[1]: {"type": row[2], "notnull": row[3], "pk": row[5]}
        for row in conn.execute("PRAGMA table_info(application_feedback)").fetchall()
    }
    assert set(columns.keys()) == {
        "feedback_id", "application_id", "feedback_text", "feedback_source", "recorded_at"
    }
    assert columns["feedback_id"]["pk"] == 1
    assert columns["application_id"]["notnull"] == 1
    assert columns["feedback_text"]["notnull"] == 1
    assert columns["feedback_source"]["notnull"] == 1
    assert columns["recorded_at"]["notnull"] == 1

    # Check index exists
    indexes = {
        row[1]
        for row in conn.execute("PRAGMA index_list(application_feedback)").fetchall()
    }
    assert any("feedback" in idx for idx in indexes), f"No feedback index found in: {indexes}"

    conn.close()


def test_migration_013_feedback_source_check(migrated_conn):
    """Valid feedback_source succeeds; invalid one raises IntegrityError."""
    conn = migrated_conn

    # Insert a parent application first
    conn.execute(
        """INSERT INTO applications
           (application_id, source, source_url, captured_at)
           VALUES (?, ?, ?, ?)""",
        ("app-1", "manual", "https://example.com/job/1", "2026-02-23T10:00:00Z"),
    )
    conn.commit()

    # Valid source: recruiter
    conn.execute(
        """INSERT INTO application_feedback
           (feedback_id, application_id, feedback_text, feedback_source, recorded_at)
           VALUES (?, ?, ?, ?, ?)""",
        (_uuid(), "app-1", "Great interview", "recruiter", "2026-02-23T10:00:00Z"),
    )
    conn.commit()

    # Invalid source
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO application_feedback
               (feedback_id, application_id, feedback_text, feedback_source, recorded_at)
               VALUES (?, ?, ?, ?, ?)""",
            (_uuid(), "app-1", "Bad source", "invalid_source", "2026-02-23T10:00:00Z"),
        )


# ---- Background tasks expansion tests ----


def test_migration_013_expands_background_tasks(migrated_conn):
    """analyze_jd and existing task types all succeed; invalid type fails."""
    conn = migrated_conn

    # New type: analyze_jd
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
        (_uuid(), "analyze_jd", "pending"),
    )
    conn.commit()

    # Existing type: build_embeddings
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
        (_uuid(), "build_embeddings", "pending"),
    )
    conn.commit()

    # Existing type: run_regressions
    conn.execute(
        "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
        (_uuid(), "run_regressions", "pending"),
    )
    conn.commit()

    # Invalid type
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO background_tasks (task_id, task_type, status) VALUES (?, ?, ?)",
            (_uuid(), "invalid_type", "pending"),
        )


def test_migration_013_preserves_existing_background_tasks(tmp_db):
    """Pre-existing background_tasks rows survive the CREATE-INSERT-DROP-RENAME."""
    # Apply migrations up to but not including 013
    # We apply all and the runner handles ordering; we need to insert data
    # between migration 009 (creates background_tasks) and 013 (recreates it).
    # Strategy: apply all migrations, then verify the table works.
    # But to truly test preservation, we need to apply up to 012, insert, then apply 013.

    # Apply all migrations (runner applies in filename order)
    # First, get list of migration files before 013
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    pre_013 = [f for f in migration_files if f.name < "013"]
    post_013 = [f for f in migration_files if f.name >= "013"]

    # Apply pre-013 migrations
    run_migrations(tmp_db, MIGRATIONS_DIR)
    # Since run_migrations applies ALL, we need a different approach:
    # We'll use a temp dir with only pre-013 migrations first.

    import shutil
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir_path = Path(tmpdir)

        # Copy only pre-013 migrations
        for f in pre_013:
            shutil.copy2(f, tmpdir_path / f.name)

        # Fresh DB with pre-013 migrations
        fresh_db = str(Path(tmp_db).parent / "preserve_test.db")
        run_migrations(fresh_db, tmpdir_path)

        conn = get_connection(fresh_db)
        conn.execute("PRAGMA foreign_keys = ON")

        # Insert 2 rows into background_tasks
        task1_id = _uuid()
        task2_id = _uuid()
        conn.execute(
            "INSERT INTO background_tasks (task_id, task_type, status, result_json) VALUES (?, ?, ?, ?)",
            (task1_id, "build_embeddings", "completed", '{"count": 42}'),
        )
        conn.execute(
            "INSERT INTO background_tasks (task_id, task_type, status, params_json) VALUES (?, ?, ?, ?)",
            (task2_id, "run_regressions", "running", '{"mode": "full"}'),
        )
        conn.commit()
        conn.close()

        # Now copy 013 migration and apply
        for f in post_013:
            shutil.copy2(f, tmpdir_path / f.name)

        run_migrations(fresh_db, tmpdir_path)

        conn = get_connection(fresh_db)
        conn.execute("PRAGMA foreign_keys = ON")

        # Verify both rows survived
        rows = conn.execute(
            "SELECT task_id, task_type, status, result_json, params_json FROM background_tasks ORDER BY task_type"
        ).fetchall()

        row_dict = {r[0]: r for r in rows}
        assert task1_id in row_dict
        assert task2_id in row_dict

        r1 = row_dict[task1_id]
        assert r1[1] == "build_embeddings"
        assert r1[2] == "completed"
        assert r1[3] == '{"count": 42}'

        r2 = row_dict[task2_id]
        assert r2[1] == "run_regressions"
        assert r2[2] == "running"
        assert r2[4] == '{"mode": "full"}'

        conn.close()
