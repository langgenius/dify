"""Verify idempotent reconciliation of pre-#48071 and post-#48071 OAuth schemas."""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection

import models

_VERSIONS_DIR = Path(__file__).resolve().parents[4] / "migrations" / "versions"


def _load_migration(filename: str):
    path = _VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_RECONCILE_REV = _load_migration("2026_12_11_1500-9f4e2a7c1d30_reconcile_shared_oauth_server_schema.py")
_POST_48071_REV = _load_migration("2026_11_10_1200-6b1d2f4e8a90_add_knowledge_agent_access.py")


@pytest.fixture
def sqlite_connection() -> Iterator[Connection]:
    engine = sa.create_engine("sqlite://")
    try:
        with engine.connect() as bind:
            bind.exec_driver_sql("PRAGMA foreign_keys=ON")
            yield bind
    finally:
        engine.dispose()


def _create_base_tables(bind: Connection) -> None:
    meta = sa.MetaData()
    sa.Table(
        "accounts",
        meta,
        sa.Column("id", models.types.StringUUID(), primary_key=True),
    )
    sa.Table(
        "oauth_access_tokens",
        meta,
        sa.Column("id", models.types.StringUUID(), primary_key=True),
        sa.Column("subject_email", sa.String(length=255), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=False),
        sa.Column("device_label", sa.String(length=255), nullable=False),
        sa.Column("prefix", sa.String(length=8), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    sa.Table(
        "knowledge_fs_external_access_policies",
        meta,
        sa.Column("id", models.types.StringUUID(), primary_key=True),
    )
    meta.create_all(bind)


def _apply_legacy_pre_48071_schema(bind: Connection) -> None:
    """Create the original 6b1d2f4e8a90 schema as deployed before PR #48071."""
    with Operations.context(MigrationContext.configure(bind)):
        from alembic import op

        op.create_table(
            "knowledge_agent_clients",
            sa.Column("id", models.types.StringUUID(), nullable=False),
            sa.Column("client_id", models.types.LongText(), nullable=False),
            sa.Column("client_id_hash", sa.String(length=64), nullable=False),
            sa.Column("kind", sa.String(length=16), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("redirect_uris", models.types.AdjustedJSON(), nullable=False),
            sa.Column("metadata_fetched_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("id", name="knowledge_agent_client_pkey"),
            sa.UniqueConstraint("client_id_hash", name="knowledge_agent_client_id_hash_uq"),
            sa.CheckConstraint("kind IN ('cimd', 'dcr')", name="knowledge_agent_client_kind_ck"),
        )
        op.create_table(
            "knowledge_agent_grants",
            sa.Column("id", models.types.StringUUID(), nullable=False),
            sa.Column("tenant_id", models.types.StringUUID(), nullable=False),
            sa.Column("account_id", models.types.StringUUID(), nullable=False),
            sa.Column("kind", sa.String(length=16), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("scope", sa.String(length=64), nullable=False),
            sa.Column("client_ref", models.types.StringUUID(), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("token_hint", sa.String(length=8), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("id", name="knowledge_agent_grant_pkey"),
            sa.CheckConstraint("kind IN ('oauth', 'personal')", name="knowledge_agent_grant_kind_ck"),
            sa.ForeignKeyConstraint(
                ["account_id"], ["accounts.id"], name="knowledge_agent_grant_account_fk", ondelete="CASCADE"
            ),
        )
        op.create_index("knowledge_agent_grant_account_idx", "knowledge_agent_grants", ["account_id", "tenant_id"])
        op.create_index("knowledge_agent_grant_tenant_idx", "knowledge_agent_grants", ["tenant_id"])
        op.create_table(
            "knowledge_agent_grant_spaces",
            sa.Column("grant_id", models.types.StringUUID(), nullable=False),
            sa.Column("control_space_id", models.types.StringUUID(), nullable=False),
            sa.Column("tenant_id", models.types.StringUUID(), nullable=False),
            sa.PrimaryKeyConstraint("grant_id", "control_space_id", name="knowledge_agent_grant_space_pkey"),
            sa.ForeignKeyConstraint(
                ["grant_id"],
                ["knowledge_agent_grants.id"],
                name="knowledge_agent_grant_space_grant_fk",
                ondelete="CASCADE",
            ),
        )
        op.create_table(
            "knowledge_agent_refresh_tokens",
            sa.Column("id", models.types.StringUUID(), nullable=False),
            sa.Column("grant_id", models.types.StringUUID(), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("id", name="knowledge_agent_refresh_token_pkey"),
            sa.UniqueConstraint("token_hash", name="knowledge_agent_refresh_token_hash_uq"),
            sa.ForeignKeyConstraint(
                ["grant_id"],
                ["knowledge_agent_grants.id"],
                name="knowledge_agent_refresh_token_grant_fk",
                ondelete="CASCADE",
            ),
        )
        op.create_index("knowledge_agent_refresh_token_grant_idx", "knowledge_agent_refresh_tokens", ["grant_id"])
        with op.batch_alter_table("oauth_access_tokens") as batch_op:
            batch_op.add_column(sa.Column("knowledge_agent_grant_id", models.types.StringUUID(), nullable=True))
            batch_op.create_index("idx_oauth_knowledge_agent_grant", ["knowledge_agent_grant_id"])


def test_reconciles_legacy_pre_48071_schema_preserving_rows(sqlite_connection: Connection) -> None:
    bind = sqlite_connection
    _create_base_tables(bind)
    _apply_legacy_pre_48071_schema(bind)

    account_id = str(uuid4())
    tenant_id = str(uuid4())
    client_id = str(uuid4())
    grant_id = str(uuid4())
    space_id = str(uuid4())
    refresh_id = str(uuid4())
    token_id = str(uuid4())
    now = datetime(2026, 12, 1, tzinfo=UTC)

    bind.execute(sa.text("INSERT INTO accounts (id) VALUES (:id)"), {"id": account_id})
    bind.execute(
        sa.text(
            "INSERT INTO knowledge_agent_clients "
            "(id, client_id, client_id_hash, kind, name, redirect_uris, created_at) "
            "VALUES (:id, 'https://client.example', 'hash1', 'cimd', 'Test Client', '[]', :now)"
        ),
        {"id": client_id, "now": now},
    )
    bind.execute(
        sa.text(
            "INSERT INTO knowledge_agent_grants "
            "(id, tenant_id, account_id, kind, name, scope, client_ref, created_at) "
            "VALUES (:id, :tenant_id, :account_id, 'oauth', 'Grant 1', 'knowledge:read', :client_ref, :now)"
        ),
        {"id": grant_id, "tenant_id": tenant_id, "account_id": account_id, "client_ref": client_id, "now": now},
    )
    bind.execute(
        sa.text(
            "INSERT INTO knowledge_agent_grant_spaces (grant_id, control_space_id, tenant_id) "
            "VALUES (:grant_id, :space_id, :tenant_id)"
        ),
        {"grant_id": grant_id, "space_id": space_id, "tenant_id": tenant_id},
    )
    bind.execute(
        sa.text(
            "INSERT INTO knowledge_agent_refresh_tokens (id, grant_id, token_hash, expires_at, created_at) "
            "VALUES (:id, :grant_id, 'rhash1', :now, :now)"
        ),
        {"id": refresh_id, "grant_id": grant_id, "now": now},
    )
    bind.execute(
        sa.text(
            "INSERT INTO oauth_access_tokens "
            "(id, subject_email, client_id, device_label, prefix, expires_at, knowledge_agent_grant_id) "
            "VALUES (:id, 'u@example.com', 'difyctl', 'cli', 'dfok_', :now, :grant_id)"
        ),
        {"id": token_id, "now": now, "grant_id": grant_id},
    )

    with Operations.context(MigrationContext.configure(bind)):
        _RECONCILE_REV.upgrade()

    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    assert {"oauth_clients", "oauth_grants", "oauth_refresh_tokens"} <= tables
    assert not ({"knowledge_agent_clients", "knowledge_agent_grants", "knowledge_agent_refresh_tokens"} & tables)

    token_cols = {c["name"] for c in inspector.get_columns("oauth_access_tokens")}
    assert "grant_id" in token_cols
    assert "knowledge_agent_grant_id" not in token_cols
    token_idxs = {idx["name"] for idx in inspector.get_indexes("oauth_access_tokens")}
    assert "idx_oauth_access_tokens_grant" in token_idxs
    assert "idx_oauth_knowledge_agent_grant" not in token_idxs

    space_fks = inspector.get_foreign_keys("knowledge_agent_grant_spaces")
    assert any(fk["referred_table"] == "oauth_grants" for fk in space_fks)

    assert bind.execute(sa.text("SELECT id, name FROM oauth_clients")).all() == [(client_id, "Test Client")]
    assert bind.execute(sa.text("SELECT id, resource, scope FROM oauth_grants")).all() == [
        (grant_id, "/mcp/knowledge", "knowledge:read")
    ]
    assert bind.execute(sa.text("SELECT id, grant_id FROM oauth_refresh_tokens")).all() == [(refresh_id, grant_id)]
    assert bind.execute(sa.text("SELECT id, grant_id FROM oauth_access_tokens")).all() == [(token_id, grant_id)]


def test_reconcile_is_noop_on_fresh_post_48071_schema(sqlite_connection: Connection) -> None:
    bind = sqlite_connection
    _create_base_tables(bind)
    with Operations.context(MigrationContext.configure(bind)):
        _POST_48071_REV.upgrade()
        _RECONCILE_REV.upgrade()
        _RECONCILE_REV.downgrade()

    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    assert {"oauth_clients", "oauth_grants", "oauth_refresh_tokens"} <= tables
    token_cols = {c["name"] for c in inspector.get_columns("oauth_access_tokens")}
    assert "grant_id" in token_cols


def test_single_alembic_head() -> None:
    scripts = ScriptDirectory(str(_VERSIONS_DIR.parent))
    assert scripts.get_heads() == [_RECONCILE_REV.revision]
