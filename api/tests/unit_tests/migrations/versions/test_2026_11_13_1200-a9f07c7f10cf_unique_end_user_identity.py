from __future__ import annotations

import importlib.util
from io import StringIO
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError

_PATH = (
    Path(__file__).resolve().parents[4] / "migrations/versions/2026_11_13_1200-a9f07c7f10cf_unique_end_user_identity.py"
)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("unique_end_user_identity", _PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_upgrade_keeps_earliest_duplicate_and_enforces_uniqueness() -> None:
    """The dedupe keeps the earliest guest row per identity, then the index holds (#46267).

    Precondition: the table holds duplicate guest rows for one identity and
    account-linked rows sharing that session identity.
    Postcondition: exactly the earliest guest row survives per identity, the
    account-linked rows survive, the partial unique index rejects a second
    guest row for the same identity while allowing another account row, and
    after downgrade the index is gone so guest duplicates insert again.
    """
    engine = sa.create_engine("sqlite:///:memory:")
    migration = _migration()
    with engine.begin() as connection:
        connection.execute(
            sa.text(
                "CREATE TABLE end_users ("
                "id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, app_id TEXT NOT NULL, "
                "session_id TEXT NOT NULL, type TEXT NOT NULL, created_at TEXT NOT NULL, account_id TEXT)"
            )
        )
        connection.execute(
            sa.text(
                "INSERT INTO end_users VALUES "
                "('account-old', 'tenant-1', 'app-1', 'session-1', 'service-api', '2025-12-31 00:00:00', 'account-1'), "
                "('account-new', 'tenant-1', 'app-1', 'session-1', 'service-api', '2026-01-03 00:00:00', 'account-2'), "
                "('old', 'tenant-1', 'app-1', 'session-1', 'service-api', '2026-01-01 00:00:00', NULL), "
                "('new', 'tenant-1', 'app-1', 'session-1', 'service-api', '2026-01-02 00:00:00', NULL), "
                "('tie-a', 'tenant-1', 'app-1', 'session-1', 'browser', '2026-01-01 00:00:00', NULL), "
                "('tie-b', 'tenant-1', 'app-1', 'session-1', 'browser', '2026-01-01 00:00:00', NULL), "
                "('other-app', 'tenant-1', 'app-2', 'session-1', 'service-api', '2026-01-01 00:00:00', NULL)"
            )
        )
        with patch.object(migration, "op", Operations(MigrationContext.configure(connection))):
            migration.upgrade()
            remaining = connection.execute(sa.text("SELECT id FROM end_users ORDER BY id")).scalars().all()
            assert remaining == ["account-new", "account-old", "old", "other-app", "tie-a"]
            with pytest.raises(IntegrityError):
                connection.execute(
                    sa.text(
                        "INSERT INTO end_users VALUES "
                        "('again', 'tenant-1', 'app-1', 'session-1', 'service-api', '2026-01-03 00:00:00', NULL)"
                    )
                )
            connection.execute(
                sa.text(
                    "INSERT INTO end_users VALUES "
                    "('account-again', 'tenant-1', 'app-1', 'session-1', 'service-api', "
                    "'2026-01-03 00:00:00', 'account-3')"
                )
            )
            migration.downgrade()
            connection.execute(
                sa.text(
                    "INSERT INTO end_users VALUES "
                    "('again', 'tenant-1', 'app-1', 'session-1', 'service-api', '2026-01-03 00:00:00', NULL)"
                )
            )
    engine.dispose()


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_migration_renders_for_supported_databases(dialect: str) -> None:
    """The migration must render valid SQL for Postgres and MySQL (#46267)."""
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    migration = _migration()
    with patch.object(migration, "op", Operations(context)):
        migration.upgrade()
        migration.downgrade()
    sql = output.getvalue()
    assert "UPDATE conversations" in sql
    assert "UPDATE workflow_runs" in sql
    assert sql.index("UPDATE conversations") < sql.index("DELETE FROM end_users")
    assert "DELETE FROM end_users" in sql
    assert "CREATE UNIQUE INDEX uq_end_user_tenant_app_session_type" in sql
    if dialect == "postgresql":
        assert "WHERE account_id IS NULL" in sql
    assert "DROP INDEX uq_end_user_tenant_app_session_type" in sql


def test_upgrade_moves_references_from_duplicates_to_the_surviving_row() -> None:
    """Records owned by a duplicate stay reachable through the survivor (#46267).

    Precondition: duplicate guest rows exist, and a workflow run, a
    conversation, a message, feedback, a human input submission, and an
    upload file reference the newer duplicate. One workflow run references
    the duplicate id with the account role, so it is not an end user
    reference.
    Postcondition: every end user reference points at the earliest row, the
    account-role row is untouched, and only the earliest guest row remains.
    """
    engine = sa.create_engine("sqlite:///:memory:")
    migration = _migration()
    with engine.begin() as connection:
        for statement in (
            (
                "CREATE TABLE end_users ("
                "id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, app_id TEXT NOT NULL, "
                "session_id TEXT NOT NULL, type TEXT NOT NULL, created_at TEXT NOT NULL, account_id TEXT)"
            ),
            "CREATE TABLE conversations (id TEXT PRIMARY KEY, from_end_user_id TEXT)",
            "CREATE TABLE messages (id TEXT PRIMARY KEY, from_end_user_id TEXT)",
            "CREATE TABLE message_feedbacks (id TEXT PRIMARY KEY, from_end_user_id TEXT)",
            "CREATE TABLE human_input_forms (id TEXT PRIMARY KEY, submission_end_user_id TEXT)",
            "CREATE TABLE workflow_runs (id TEXT PRIMARY KEY, created_by TEXT, created_by_role TEXT)",
            "CREATE TABLE upload_files (id TEXT PRIMARY KEY, created_by TEXT, used_by TEXT, created_by_role TEXT)",
            (
                "INSERT INTO end_users VALUES "
                "('old', 'tenant-1', 'app-1', 'session-1', 'service-api', '2026-01-01 00:00:00', NULL), "
                "('new', 'tenant-1', 'app-1', 'session-1', 'service-api', '2026-01-02 00:00:00', NULL)"
            ),
            "INSERT INTO conversations VALUES ('conversation-1', 'new'), ('conversation-2', 'old')",
            "INSERT INTO messages VALUES ('message-1', 'new')",
            "INSERT INTO message_feedbacks VALUES ('feedback-1', 'new')",
            "INSERT INTO human_input_forms VALUES ('form-1', 'new')",
            (
                "INSERT INTO workflow_runs VALUES "
                "('run-1', 'new', 'end_user'), ('run-2', 'new', 'account'), ('run-3', 'old', 'end_user')"
            ),
            "INSERT INTO upload_files VALUES ('file-1', 'new', 'new', 'end_user')",
        ):
            connection.execute(sa.text(statement))
        with patch.object(migration, "op", Operations(MigrationContext.configure(connection))):
            migration.upgrade()
        assert connection.execute(sa.text("SELECT id FROM end_users")).scalars().all() == ["old"]
        assert connection.execute(
            sa.text("SELECT from_end_user_id FROM conversations ORDER BY id")
        ).scalars().all() == ["old", "old"]
        assert connection.execute(sa.text("SELECT from_end_user_id FROM messages")).scalar_one() == "old"
        assert connection.execute(sa.text("SELECT from_end_user_id FROM message_feedbacks")).scalar_one() == "old"
        assert connection.execute(sa.text("SELECT submission_end_user_id FROM human_input_forms")).scalar_one() == "old"
        assert connection.execute(sa.text("SELECT created_by FROM workflow_runs ORDER BY id")).scalars().all() == [
            "old",
            "new",
            "old",
        ]
        assert connection.execute(sa.text("SELECT created_by, used_by FROM upload_files")).one() == ("old", "old")
    engine.dispose()
