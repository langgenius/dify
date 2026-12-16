"""Reconcile Agent deployments already stamped past the PAT and OAuth changes.

Revision ID: e61ac91216ab
Revises: d3151c1216

Some deploy/agent databases ran an earlier 6b1d2f4e8a90 and skipped
b7e4c9a21f58. Only online upgrades can distinguish them from fresh installs.
Keep each step retryable across implicit MySQL DDL commits (DIFY-DATA-10).
"""

import sqlalchemy as sa
from alembic import op

import models.types

revision = "e61ac91216ab"
down_revision = "d3151c1216"
branch_labels = None
depends_on = None

_TABLES = (
    ("knowledge_agent_clients", "oauth_clients"),
    ("knowledge_agent_grants", "oauth_grants"),
    ("knowledge_agent_refresh_tokens", "oauth_refresh_tokens"),
)


def _repair_grants(*, needs_backfill: bool, widen_scope: bool) -> None:
    """After table renames, bind legacy grants to their sole resource and allow longer scopes."""
    if needs_backfill:
        grants = sa.table("oauth_grants", sa.column("resource", sa.String(255)))
        op.execute(grants.update().where(grants.c.resource.is_(None)).values(resource="/mcp/knowledge"))

    with op.batch_alter_table("oauth_grants") as batch:
        if needs_backfill:
            batch.alter_column("resource", existing_type=sa.String(255), nullable=False)
        if widen_scope:
            batch.alter_column("scope", existing_type=sa.String(64), type_=sa.String(255), existing_nullable=False)


def _rename_index(names: set[str], table: str, old: str, new: str, columns: list[str]) -> None:
    """Rename a known legacy index in place, keeping MySQL foreign keys indexed throughout."""
    bind = op.get_bind()
    if old not in names:
        return

    if bind.dialect.name == "postgresql":
        op.execute(f"ALTER INDEX {old} RENAME TO {new}")
    elif bind.dialect.name == "mysql":
        op.execute(f"ALTER TABLE {table} RENAME INDEX {old} TO {new}")
    else:
        op.create_index(new, table, columns)
        op.drop_index(old, table_name=table)


def upgrade() -> None:
    """Repair either deployment lineage online, rejecting ambiguous grant ownership before DDL."""
    if op.get_context().as_sql:
        # Offline scripts follow the current chain, which already creates the target schema.
        return

    _reconcile(sa.inspect(op.get_bind()))


def _reconcile(inspector: sa.Inspector) -> None:
    """Read the starting schema before issuing any DDL so a retry can resume midway."""
    tables = set(inspector.get_table_names())
    sources: dict[str, str] = {}
    for old, new in _TABLES:
        if (old in tables) == (new in tables):
            raise RuntimeError(f"Expected exactly one of {old} and {new} before OAuth migration")
        sources[new] = old if old in tables else new

    tokens = {c["name"] for c in inspector.get_columns("oauth_access_tokens")}
    if ("knowledge_agent_grant_id" in tokens) == ("grant_id" in tokens):
        raise RuntimeError("Expected exactly one grant reference column on oauth_access_tokens")

    columns = {c["name"]: c for c in inspector.get_columns(sources["oauth_grants"])}
    resource = columns.get("resource")
    scope = columns["scope"]["type"]
    indexes = {
        idx["name"]
        for table in (sources["oauth_grants"], sources["oauth_refresh_tokens"], "oauth_access_tokens")
        for idx in inspector.get_indexes(table)
        if idx["name"] is not None
    }
    agent_columns = {c["name"] for c in inspector.get_columns("agents")}
    if "difyctl_pat_id" not in agent_columns:
        op.add_column("agents", sa.Column("difyctl_pat_id", models.types.StringUUID(), nullable=True))
    if "difyctl_pat_encrypted" not in agent_columns:
        op.add_column("agents", sa.Column("difyctl_pat_encrypted", models.types.LongText(), nullable=True))

    for target, source in sources.items():
        if source != target:
            op.rename_table(source, target)
    if "knowledge_agent_grant_id" in tokens:
        op.alter_column(
            "oauth_access_tokens",
            "knowledge_agent_grant_id",
            new_column_name="grant_id",
            existing_type=models.types.StringUUID(),
            existing_nullable=True,
        )

    if resource is None:
        op.add_column("oauth_grants", sa.Column("resource", sa.String(255), nullable=True))
    _repair_grants(
        needs_backfill=resource is None or resource["nullable"],
        widen_scope=isinstance(scope, sa.String) and scope.length == 64,
    )
    _rename_index(
        indexes,
        "oauth_grants",
        "knowledge_agent_grant_account_idx",
        "oauth_grant_account_idx",
        ["account_id", "tenant_id"],
    )
    _rename_index(indexes, "oauth_grants", "knowledge_agent_grant_tenant_idx", "oauth_grant_tenant_idx", ["tenant_id"])
    _rename_index(
        indexes,
        "oauth_refresh_tokens",
        "knowledge_agent_refresh_token_grant_idx",
        "oauth_refresh_token_grant_idx",
        ["grant_id"],
    )
    _rename_index(
        indexes, "oauth_access_tokens", "idx_oauth_knowledge_agent_grant", "idx_oauth_access_tokens_grant", ["grant_id"]
    )


def downgrade() -> None:
    """Keep the schema owned by 6b1d2f4e8a90 and b7e4c9a21f58 in the merged parent chain."""
