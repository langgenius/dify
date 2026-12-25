"""Keep one guest end user row per app, session, and type

Revision ID: a9f07c7f10cf
Revises: 2c85aed4013a
Create Date: 2026-11-13 12:00:00.000000

Concurrent first requests can insert duplicate guest end_users rows for one
(tenant, app, session, type) identity, and later reads then pick one
arbitrarily. The earliest created guest row wins; references to a duplicate
row move to the surviving row before the duplicate is deleted, so workflow
runs, conversations, and other records owned by a duplicate stay reachable
through the surviving user. The partial unique index keeps the guest
identity unique from now on. Account-linked rows keep their separate
end_user_app_account_key uniqueness.
"""

import sqlalchemy as sa
from alembic import op

revision = "a9f07c7f10cf"
down_revision = "2c85aed4013a"
branch_labels = None
depends_on = None

_TABLE = "end_users"
_INDEX = "uq_end_user_tenant_app_session_type"

# Columns that store an end_users.id. The third item names the role column
# that must read 'end_user' for the value to be an end user id, or None when
# the column always holds one. These are plain UUID columns with no foreign
# key, so nothing moves them when a duplicate row is deleted. The list comes
# from auditing every model column that can hold an EndUser.id:
# from_end_user_id and submission_end_user_id columns, plus every
# created_by / used_by column paired with a created_by_role.
_REFERENCES = (
    ("conversations", "from_end_user_id", None),
    ("messages", "from_end_user_id", None),
    ("message_feedbacks", "from_end_user_id", None),
    ("human_input_forms", "submission_end_user_id", None),
    ("workflow_runs", "created_by", "created_by_role"),
    ("workflow_node_executions", "created_by", "created_by_role"),
    ("workflow_app_logs", "created_by", "created_by_role"),
    ("workflow_archive_logs", "created_by", "created_by_role"),
    ("workflow_trigger_logs", "created_by", "created_by_role"),
    ("saved_messages", "created_by", "created_by_role"),
    ("pinned_conversations", "created_by", "created_by_role"),
    ("dataset_queries", "created_by", "created_by_role"),
    ("message_files", "created_by", "created_by_role"),
    ("message_agent_thoughts", "created_by", "created_by_role"),
    ("upload_files", "created_by", "created_by_role"),
    ("upload_files", "used_by", "created_by_role"),
)

# MySQL cannot read the table a DELETE targets except through a derived table.
_DELETE_SUPERSEDED = sa.text(
    """
    DELETE FROM end_users
    WHERE id IN (
        SELECT id FROM (
            SELECT older.id
            FROM end_users older
            JOIN end_users newer
              ON newer.tenant_id = older.tenant_id
             AND newer.app_id = older.app_id
             AND newer.session_id = older.session_id
             AND newer.type = older.type
             AND older.account_id IS NULL
             AND newer.account_id IS NULL
             AND (
                newer.created_at < older.created_at
                OR (newer.created_at = older.created_at AND newer.id < older.id)
             )
        ) superseded
    )
    """
)


def _duplicate_to_canonical(bind: sa.Connection) -> dict[str, str]:
    """Map each duplicate guest row id to the earliest row for its identity."""
    rows = bind.execute(
        sa.text(
            "SELECT id, tenant_id, app_id, session_id, type FROM end_users "
            "WHERE account_id IS NULL ORDER BY created_at, id"
        )
    ).all()
    canonical: dict[tuple[object, ...], str] = {}
    mapping: dict[str, str] = {}
    for row in rows:
        identity = (row.tenant_id, row.app_id, row.session_id, row.type)
        survivor = canonical.setdefault(identity, str(row.id))
        if str(row.id) != survivor:
            mapping[str(row.id)] = survivor
    return mapping


def _reassign_references(bind: sa.Connection, mapping: dict[str, str]) -> None:
    """Point every reference to a duplicate row at the surviving row.

    Tables or columns that do not exist yet at this point in the migration
    history are skipped; they cannot hold references to a duplicate.
    """
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    params = [{"duplicate_id": duplicate, "canonical_id": canonical} for duplicate, canonical in mapping.items()]
    for table, column, role_column in _REFERENCES:
        if table not in tables:
            continue
        columns = {item["name"] for item in inspector.get_columns(table)}
        if column not in columns or (role_column is not None and role_column not in columns):
            continue
        role_filter = f" AND {role_column} = 'end_user'" if role_column is not None else ""
        bind.execute(
            sa.text(f"UPDATE {table} SET {column} = :canonical_id WHERE {column} = :duplicate_id{role_filter}"),
            params,
        )


def _reassign_references_offline() -> None:
    """Emit the reassignment as SQL for offline (--sql) migrations."""
    for table, column, role_column in _REFERENCES:
        role_filter = f" AND {role_column} = 'end_user'" if role_column is not None else ""
        op.execute(
            sa.text(
                f"""
                UPDATE {table}
                SET {column} = (
                    SELECT canonical.id
                    FROM end_users duplicate_row
                    JOIN end_users canonical
                      ON canonical.tenant_id = duplicate_row.tenant_id
                     AND canonical.app_id = duplicate_row.app_id
                     AND canonical.session_id = duplicate_row.session_id
                     AND canonical.type = duplicate_row.type
                     AND canonical.account_id IS NULL
                    WHERE duplicate_row.id = {table}.{column}
                      AND duplicate_row.account_id IS NULL
                    ORDER BY canonical.created_at, canonical.id
                    LIMIT 1
                )
                WHERE {column} IN (SELECT id FROM end_users WHERE account_id IS NULL){role_filter}
                """
            )
        )


def upgrade() -> None:
    if op.get_context().as_sql:
        _reassign_references_offline()
    else:
        bind = op.get_bind()
        mapping = _duplicate_to_canonical(bind)
        if mapping:
            _reassign_references(bind, mapping)
    op.execute(_DELETE_SUPERSEDED)
    op.create_index(
        _INDEX,
        _TABLE,
        ["tenant_id", "app_id", "session_id", "type"],
        unique=True,
        postgresql_where=sa.text("account_id IS NULL"),
        sqlite_where=sa.text("account_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
