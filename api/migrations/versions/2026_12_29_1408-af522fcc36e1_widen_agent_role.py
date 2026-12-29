"""Widen undersized Agent roles without changing the original migration.

Revision ID: af522fcc36e1
Revises: 2c85aed4013a

The published schema already specifies VARCHAR(255). Some installations have
a nullable VARCHAR(64) instead. Only repair the width, preserving existing NULLs.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine.interfaces import ReflectedColumn

revision = "af522fcc36e1"
down_revision = "2c85aed4013a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Widen a short agents.role; leave unbounded and already sufficient columns alone."""
    if op.get_context().as_sql:
        _emit_guarded_sql(op.get_context().dialect.name)
        return

    columns = sa.inspect(op.get_bind()).get_columns("agents")
    _widen_role(next(column for column in columns if column["name"] == "role"))


def _widen_role(role: ReflectedColumn) -> None:
    """Given the live role definition, change only its width when it is too short."""
    existing = role["type"]
    if not isinstance(existing, sa.VARCHAR) or existing.length is None or existing.length >= 255:
        return

    # MySQL MODIFY restates the full column definition. Keep its attributes,
    # including any explicit character set and collation on the reflected type.
    widened = existing.copy()
    widened.length = 255
    default = role.get("default")
    op.alter_column(
        "agents",
        "role",
        existing_type=existing,
        type_=widened,
        existing_nullable=role["nullable"],
        existing_server_default=sa.text(default) if default is not None else None,
        existing_comment=role.get("comment"),
    )


def _emit_guarded_sql(dialect: str) -> None:
    """Defer the width check to execution when the target cannot be inspected offline."""
    if dialect == "postgresql":
        op.execute("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = (
                        SELECT n.nspname FROM pg_catalog.pg_class c
                        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                        WHERE c.oid = 'agents'::regclass
                    )
                    AND table_name = 'agents' AND column_name = 'role'
                    AND data_type = 'character varying' AND character_maximum_length < 255
                ) THEN
                    ALTER TABLE agents ALTER COLUMN role TYPE VARCHAR(255);
                END IF;
            END $$
        """)
    elif dialect == "mysql":
        op.execute("""
            SET @widen_agent_role = COALESCE((
                SELECT CONCAT(
                    'ALTER TABLE agents MODIFY COLUMN `role` VARCHAR(255) COLLATE ', COLLATION_NAME,
                    IF(IS_NULLABLE = 'YES', ' NULL', ' NOT NULL'),
                    IF(COLUMN_DEFAULT IS NULL, '', CONCAT(' DEFAULT ', QUOTE(COLUMN_DEFAULT))),
                    IF(COLUMN_COMMENT = '', '', CONCAT(' COMMENT ', QUOTE(COLUMN_COMMENT)))
                )
                FROM information_schema.columns
                WHERE table_schema = DATABASE() AND table_name = 'agents' AND column_name = 'role'
                  AND data_type = 'varchar' AND character_maximum_length < 255
            ), 'DO 0')
        """)
        op.execute("PREPARE widen_agent_role FROM @widen_agent_role")
        op.execute("EXECUTE widen_agent_role")
        op.execute("DEALLOCATE PREPARE widen_agent_role")


def downgrade() -> None:
    """Retain 255 characters because the parent permits it and shrinking would lose longer roles."""
