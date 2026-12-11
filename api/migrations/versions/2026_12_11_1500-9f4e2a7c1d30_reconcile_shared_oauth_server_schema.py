"""reconcile shared OAuth authorization server schema after in-place 6b1d2f4e8a90 edit

Revision ID: 9f4e2a7c1d30
Revises: b7e4c9a21f58
Create Date: 2026-12-11 15:00:00.000000

PR #48071 edited revision ``6b1d2f4e8a90`` in place to rename ``knowledge_agent_clients``,
``knowledge_agent_grants``, ``knowledge_agent_refresh_tokens``, and
``oauth_access_tokens.knowledge_agent_grant_id`` to the shared OAuth authorization server
tables (``oauth_clients``, ``oauth_grants``, ``oauth_refresh_tokens``) and
``oauth_access_tokens.grant_id``. Databases that already applied the original
``6b1d2f4e8a90`` revision skip it during ``flask db upgrade`` and are left missing
``oauth_access_tokens.grant_id`` and the renamed tables.

This forward migration idempotently reconciles legacy pre-#48071 schemas to the target
schema and is a no-op on fresh databases that ran the updated ``6b1d2f4e8a90``.
"""

import sqlalchemy as sa
from alembic import op

import models

revision = "9f4e2a7c1d30"
down_revision = "b7e4c9a21f58"
branch_labels = None
depends_on = None

_LEGACY_KNOWLEDGE_RESOURCE = "/mcp/knowledge"


def _id_kwargs(bind: sa.Connection) -> dict:
    kwargs: dict = {"nullable": False}
    if bind.dialect.name == "postgresql":
        kwargs["server_default"] = sa.text("uuidv7()")
    return kwargs


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "oauth_clients" not in tables:
        op.create_table(
            "oauth_clients",
            sa.Column("id", models.types.StringUUID(), **_id_kwargs(bind)),
            sa.Column("client_id", models.types.LongText(), nullable=False),
            sa.Column("client_id_hash", sa.String(length=64), nullable=False),
            sa.Column("kind", sa.String(length=16), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("redirect_uris", models.types.AdjustedJSON(), nullable=False),
            sa.Column("metadata_fetched_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("id", name="oauth_client_pkey"),
            sa.UniqueConstraint("client_id_hash", name="oauth_client_id_hash_uq"),
            sa.CheckConstraint("kind IN ('cimd', 'dcr')", name="oauth_client_kind_ck"),
        )
        if "knowledge_agent_clients" in tables:
            bind.execute(
                sa.text(
                    "INSERT INTO oauth_clients "
                    "(id, client_id, client_id_hash, kind, name, redirect_uris, "
                    "metadata_fetched_at, last_used_at, created_at) "
                    "SELECT id, client_id, client_id_hash, kind, name, redirect_uris, "
                    "metadata_fetched_at, last_used_at, created_at "
                    "FROM knowledge_agent_clients"
                )
            )
            op.drop_table("knowledge_agent_clients")

    if "oauth_grants" not in tables:
        op.create_table(
            "oauth_grants",
            sa.Column("id", models.types.StringUUID(), **_id_kwargs(bind)),
            sa.Column("tenant_id", models.types.StringUUID(), nullable=False),
            sa.Column("account_id", models.types.StringUUID(), nullable=False),
            sa.Column("resource", sa.String(length=255), nullable=False),
            sa.Column("kind", sa.String(length=16), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("scope", sa.String(length=255), nullable=False),
            sa.Column("client_ref", models.types.StringUUID(), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("token_hint", sa.String(length=8), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("id", name="oauth_grant_pkey"),
            sa.CheckConstraint("kind IN ('oauth', 'personal')", name="oauth_grant_kind_ck"),
            sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="oauth_grant_account_fk", ondelete="CASCADE"),
        )
        op.create_index("oauth_grant_account_idx", "oauth_grants", ["account_id", "tenant_id"])
        op.create_index("oauth_grant_tenant_idx", "oauth_grants", ["tenant_id"])
        if "knowledge_agent_grants" in tables:
            bind.execute(
                sa.text(
                    "INSERT INTO oauth_grants "
                    "(id, tenant_id, account_id, resource, kind, name, scope, client_ref, "
                    "expires_at, revoked_at, last_used_at, token_hint, created_at) "
                    "SELECT id, tenant_id, account_id, :resource, kind, name, scope, client_ref, "
                    "expires_at, revoked_at, last_used_at, token_hint, created_at "
                    "FROM knowledge_agent_grants"
                ),
                {"resource": _LEGACY_KNOWLEDGE_RESOURCE},
            )

    if "oauth_refresh_tokens" not in tables:
        op.create_table(
            "oauth_refresh_tokens",
            sa.Column("id", models.types.StringUUID(), **_id_kwargs(bind)),
            sa.Column("grant_id", models.types.StringUUID(), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("id", name="oauth_refresh_token_pkey"),
            sa.UniqueConstraint("token_hash", name="oauth_refresh_token_hash_uq"),
            sa.ForeignKeyConstraint(
                ["grant_id"],
                ["oauth_grants.id"],
                name="oauth_refresh_token_grant_fk",
                ondelete="CASCADE",
            ),
        )
        op.create_index("oauth_refresh_token_grant_idx", "oauth_refresh_tokens", ["grant_id"])
        if "knowledge_agent_refresh_tokens" in tables:
            bind.execute(
                sa.text(
                    "INSERT INTO oauth_refresh_tokens "
                    "(id, grant_id, token_hash, expires_at, rotated_at, created_at) "
                    "SELECT id, grant_id, token_hash, expires_at, rotated_at, created_at "
                    "FROM knowledge_agent_refresh_tokens"
                )
            )
            op.drop_table("knowledge_agent_refresh_tokens")

    if "knowledge_agent_grant_spaces" in tables:
        legacy_fks = [
            fk
            for fk in inspector.get_foreign_keys("knowledge_agent_grant_spaces")
            if fk.get("referred_table") == "knowledge_agent_grants"
        ]
        if legacy_fks:
            with op.batch_alter_table("knowledge_agent_grant_spaces") as batch_op:
                for fk in legacy_fks:
                    if fk.get("name"):
                        batch_op.drop_constraint(fk["name"], type_="foreignkey")
                batch_op.create_foreign_key(
                    "knowledge_agent_grant_space_grant_fk",
                    "oauth_grants",
                    ["grant_id"],
                    ["id"],
                    ondelete="CASCADE",
                )

    if "knowledge_agent_grants" in tables:
        op.drop_table("knowledge_agent_grants")

    if "oauth_access_tokens" in tables:
        token_columns = {col["name"] for col in inspector.get_columns("oauth_access_tokens")}
        token_indexes = {idx["name"] for idx in inspector.get_indexes("oauth_access_tokens")}

        if "grant_id" not in token_columns:
            with op.batch_alter_table("oauth_access_tokens") as batch_op:
                batch_op.add_column(sa.Column("grant_id", models.types.StringUUID(), nullable=True))
                if "idx_oauth_access_tokens_grant" not in token_indexes:
                    batch_op.create_index("idx_oauth_access_tokens_grant", ["grant_id"])

            if "knowledge_agent_grant_id" in token_columns:
                bind.execute(
                    sa.text(
                        "UPDATE oauth_access_tokens "
                        "SET grant_id = knowledge_agent_grant_id "
                        "WHERE grant_id IS NULL AND knowledge_agent_grant_id IS NOT NULL"
                    )
                )

        if "knowledge_agent_grant_id" in token_columns:
            with op.batch_alter_table("oauth_access_tokens") as batch_op:
                if "idx_oauth_knowledge_agent_grant" in token_indexes:
                    batch_op.drop_index("idx_oauth_knowledge_agent_grant")
                batch_op.drop_column("knowledge_agent_grant_id")


def downgrade():
    # Revision 6b1d2f4e8a90 already targets the shared oauth_* / grant_id schema, so
    # reverting back to legacy knowledge_agent_* names would leave 6b1d2f4e8a90's own
    # downgrade inconsistent. Keep downgrade as a safe no-op.
    pass
