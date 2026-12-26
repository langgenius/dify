"""Add the index that serves the newest-first workflow log list.

Revision ID: a4c8e2f6b915
Revises: 0e655babba65
Create Date: 2026-12-21 17:35:00

The workflow Logs list filters on tenant and app and orders by ``created_at``.
Without ``created_at`` in an index, every page view reads and sorts all log rows
of the app. A B-tree on ``(tenant_id, app_id, created_at)`` is scanned backward
for the newest page and forward for date ranges.

Online upgrades resolve the real owning schema of ``workflow_app_logs`` via
``pg_catalog.to_regclass`` on PostgreSQL (supporting non-``public`` and
multi-segment ``search_path`` deployments) and validate an existing index of
this name, including PostgreSQL validity flags. Because ``created_at`` is
``NOT NULL`` and B-tree indexes scan bidirectionally, healthy hand-created
``(tenant_id, app_id, created_at ASC)`` and
``(tenant_id, app_id, created_at DESC)`` (including ``DESC NULLS LAST``)
indexes are reused without rebuilding. Conflicting definitions (other columns
or order, ``DESC`` on ``tenant_id``/``app_id``, unique, partial, expression,
``INCLUDE`` columns, non-default operator class or collation, invisible/non-btree
MySQL indexes, or a same-name relation on another table) and unhealthy/invalid
builds fail closed.

Operational notes for large ``workflow_app_logs`` tables (tens of millions of rows):
- PostgreSQL ``CREATE INDEX CONCURRENTLY`` commits independently of Alembic's
  revision stamp, can take tens of minutes, and waits for old snapshots held by
  long-running queries or cleanup/archive jobs. Run upgrades over a direct
  primary connection (not PgBouncer transaction pooling) with adequate
  ``statement_timeout`` and job/probe deadlines, or pre-create the index
  concurrently before deploying.
- If an interrupted concurrent build leaves an ``INVALID`` index, confirm no
  build is still running in ``pg_stat_progress_create_index``, run
  ``DROP INDEX CONCURRENTLY <schema>.workflow_app_log_app_created_at_idx``
  outside a transaction, and retry.
- Offline SQL assumes the exact starting schema and emits unconditional,
  unqualified DDL with explicit ``COMMIT``/``BEGIN`` around concurrent
  PostgreSQL DDL. Run it with stop-on-error enabled and outside a single
  transaction (for example, ``psql -X -v ON_ERROR_STOP=1 -f migration.sql``,
  never ``psql -1``) so a failed concurrent build cannot proceed to stamp
  ``alembic_version``. On multi-segment ``search_path`` deployments, prefer
  online migrations or set an unambiguous ``search_path`` whose first schema
  owns ``workflow_app_logs``. Offline ``downgrade()`` unconditionally drops
  ``workflow_app_log_app_created_at_idx``, including hand-created ``DESC``
  indexes.
- Online ``downgrade()`` drops a matching ``ASC`` index (including one
  pre-created with ``ASC``, since the catalog cannot distinguish it from a
  migration-created index), preserves a pre-existing ``DESC`` index because this
  migration never creates ``DESC`` indexes, and fails closed on invalid or
  conflicting indexes.
- Partitioned PostgreSQL ``workflow_app_logs`` parents are not supported
  (PostgreSQL forbids ``CREATE INDEX CONCURRENTLY`` on partitioned tables and
  marks partitioned indexes with ``relkind = 'I'``).
"""

import operator
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection, RowMapping

revision = "a4c8e2f6b915"
down_revision = "0e655babba65"
branch_labels = None
depends_on = None

TABLE = "workflow_app_logs"
INDEX = "workflow_app_log_app_created_at_idx"
COLUMNS = ("tenant_id", "app_id", "created_at")
_TRAILING_POSITION = len(COLUMNS) - 1
_MYSQL_DIALECTS = frozenset({"mysql", "mariadb"})
_ALLOWED_TRAILING_DESC_SORTINGS = frozenset(
    {
        ("desc",),
        ("desc", "nulls_last"),
        ("desc", "nulls_first"),
        ("nulls_last", "desc"),
        ("nulls_first", "desc"),
    }
)


class _IndexState(StrEnum):
    """Observed state of the target index before or after migration DDL."""

    ABSENT = "absent"
    PRESENT_ASC = "present_asc"
    PRESENT_TRAILING_DESC = "present_trailing_desc"


@dataclass(frozen=True, slots=True)
class _ResolvedIndex:
    """Resolved target schema (PostgreSQL) and validated index state."""

    schema: str | None
    state: _IndexState


# Resolve the target table through pg_catalog.to_regclass(:table_name) rather than
# current_schema() so non-public and multi-segment search_path deployments target
# the real owning schema. Look up the schema-wide relation name to reject a
# same-name index on another table or a non-index relation. Leading keys require
# default ascending options (indoption = 0); the NOT NULL trailing created_at key
# accepts ASC (0), DESC NULLS LAST (1), and DESC NULLS FIRST (3).
_PG_INDEX = sa.text("""
    SELECT ns.nspname AS schema_name,
           idx.oid IS NOT NULL AS present,
           COALESCE(ix.indisvalid AND ix.indisready AND ix.indislive, false) AS healthy,
           COALESCE(ix.indoption[CAST(:trailing_position AS integer)] IN (1, 3), false) AS trailing_desc,
           COALESCE(
               ix.indrelid = target.oid
               AND idx.relkind = 'i'
               AND am.amname = 'btree'
               AND NOT ix.indisunique
               AND NOT ix.indisprimary
               AND NOT ix.indisexclusion
               AND ix.indimmediate
               AND NOT COALESCE((pg_catalog.to_jsonb(ix) ->> 'indnullsnotdistinct')::boolean, false)
               AND ix.indnatts = :column_count
               AND ix.indnkeyatts = :column_count
               AND ix.indexprs IS NULL
               AND ix.indpred IS NULL
               AND ARRAY(
                   SELECT attr.attname::text
                   FROM pg_catalog.generate_series(0, ix.indnkeyatts - 1) AS key(position)
                   JOIN pg_catalog.pg_attribute attr
                     ON attr.attrelid = target.oid AND attr.attnum = ix.indkey[key.position]
                   JOIN pg_catalog.pg_opclass opc
                     ON opc.oid = ix.indclass[key.position]
                   WHERE (
                       (key.position < :trailing_position AND ix.indoption[key.position] = 0)
                       OR (key.position = :trailing_position AND ix.indoption[key.position] IN (0, 1, 3))
                   )
                     AND opc.opcdefault
                     AND ix.indcollation[key.position] = attr.attcollation
                   ORDER BY key.position
               ) = CAST(:columns AS text[]),
               false
           ) AS matches
    FROM pg_catalog.pg_class target
    JOIN pg_catalog.pg_namespace ns ON ns.oid = target.relnamespace
    LEFT JOIN pg_catalog.pg_class idx ON idx.relnamespace = ns.oid AND idx.relname = :index_name
    LEFT JOIN pg_catalog.pg_index ix ON ix.indexrelid = idx.oid
    LEFT JOIN pg_catalog.pg_am am ON am.oid = idx.relam
    WHERE target.oid = pg_catalog.to_regclass(:table_name)
""")

_MYSQL_INDEX = sa.text(f"SHOW INDEX FROM {TABLE} WHERE Key_name = :index_name")


def _qualified_index_name(bind: Connection, schema: str | None) -> str:
    """Format the index identifier with dialect-quoted schema when available."""
    if not schema:
        return INDEX
    preparer = bind.dialect.identifier_preparer
    return f"{preparer.quote(schema)}.{preparer.quote(INDEX)}"


def _conflict_error(bind: Connection, schema: str | None) -> RuntimeError:
    """Build a fail-closed conflict error without modifying the existing relation."""
    return RuntimeError(
        f"Index {_qualified_index_name(bind, schema)} conflicts with the required non-unique btree "
        f"index on {TABLE}({', '.join(COLUMNS)}). Inspect its definition and resolve the conflict "
        "manually before retrying."
    )


def _unhealthy_pg_error(bind: Connection, schema: str | None) -> RuntimeError:
    """Build an actionable fail-closed error for an invalid or in-progress PostgreSQL index."""
    qualified = _qualified_index_name(bind, schema)
    return RuntimeError(
        f"Index {qualified} is invalid or still building. Verify no build is running in "
        f"pg_stat_progress_create_index; if the concurrent build was abandoned, run "
        f"DROP INDEX CONCURRENTLY {qualified} outside a transaction, then retry this migration."
    )


def _inspect_postgresql_index(bind: Connection) -> _ResolvedIndex:
    """Inspect the PostgreSQL catalog for ``INDEX`` in the real owning schema of ``TABLE``.

    Preconditions: ``bind`` is an online PostgreSQL connection and ``TABLE`` is visible on ``search_path``.
    Postconditions: Returns ``_ResolvedIndex`` with the resolved owning schema and state; raises
    ``RuntimeError`` if ``TABLE`` does not exist or ``INDEX`` conflicts or is unhealthy. No DDL is executed.
    """
    row = (
        bind.execute(
            _PG_INDEX,
            {
                "table_name": TABLE,
                "index_name": INDEX,
                "column_count": len(COLUMNS),
                "trailing_position": _TRAILING_POSITION,
                "columns": list(COLUMNS),
            },
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise RuntimeError(f"Table {TABLE} does not exist")
    schema = str(row["schema_name"])
    if not row["present"]:
        return _ResolvedIndex(schema=schema, state=_IndexState.ABSENT)
    if not row["matches"]:
        raise _conflict_error(bind, schema)
    if not row["healthy"]:
        raise _unhealthy_pg_error(bind, schema)
    state = _IndexState.PRESENT_TRAILING_DESC if row["trailing_desc"] else _IndexState.PRESENT_ASC
    return _ResolvedIndex(schema=schema, state=state)


def _is_present_option_value(value: object) -> bool:
    """Return True when a dialect option value is set without calling ``bool()`` on SQLAlchemy clauses."""
    if value is None or value is False:
        return False
    if isinstance(value, (str, bytes, Mapping, Sequence)):
        return len(value) > 0
    return True


def _has_disallowed_portable_dialect_options(dialect_options: Mapping[str, object]) -> bool:
    """Return True if ``dialect_options`` contains any non-default option other than B-tree ``*_using``."""
    return any(
        _is_present_option_value(value)
        and not (key.endswith("_using") and isinstance(value, str) and value.lower() == "btree")
        for key, value in dialect_options.items()
    )


def _classify_column_sorting(column_sorting: Mapping[str, Sequence[str]]) -> _IndexState | None:
    """Validate reflected ``column_sorting`` and classify trailing ``created_at`` order.

    Preconditions: ``column_sorting`` maps column names to sequences of sort tokens (e.g. ``("desc",)``).
    Postconditions: Returns ``PRESENT_ASC`` for default ascending order, ``PRESENT_TRAILING_DESC`` for
    an equivalent descending trailing ``created_at`` key, or ``None`` if any leading key or sort token
    is incompatible.
    """
    trailing_desc = False
    for column, raw_flags in column_sorting.items():
        flags = tuple(flag.lower() for flag in raw_flags)
        if not flags or flags == ("asc",):
            pass
        elif column == COLUMNS[-1] and flags in _ALLOWED_TRAILING_DESC_SORTINGS:
            trailing_desc = True
        else:
            return None
    return _IndexState.PRESENT_TRAILING_DESC if trailing_desc else _IndexState.PRESENT_ASC


def _classify_portable_index(index: Mapping[str, object]) -> _IndexState | None:
    """Validate a SQLAlchemy reflected index dict for non-PostgreSQL dialects.

    Preconditions: ``index`` is a single entry returned by ``sa.inspect(bind).get_indexes(TABLE)``.
    Postconditions: Returns ``PRESENT_ASC`` or ``PRESENT_TRAILING_DESC`` when the index is a valid
    non-unique B-tree on ``COLUMNS`` with acceptable options/sorting; otherwise returns ``None``.
    """
    if index.get("column_names") != list(COLUMNS) or bool(index.get("unique")):
        return None
    index_type = index.get("type")
    if index_type is not None and (not isinstance(index_type, str) or index_type.lower() != "btree"):
        return None
    raw_dialect_options = index.get("dialect_options")
    if isinstance(raw_dialect_options, Mapping) and _has_disallowed_portable_dialect_options(raw_dialect_options):
        return None
    raw_column_sorting = index.get("column_sorting")
    if isinstance(raw_column_sorting, Mapping):
        return _classify_column_sorting(raw_column_sorting)
    return _IndexState.PRESENT_ASC


def _classify_mysql_show_index(rows: Sequence[RowMapping | Mapping[str, object]]) -> _IndexState | None:
    """Validate rows from ``SHOW INDEX FROM workflow_app_logs WHERE Key_name = :index_name``.

    Preconditions: ``rows`` is a non-empty sequence of mapping rows from MySQL/MariaDB ``SHOW INDEX``.
    Postconditions: Returns ``PRESENT_ASC`` or ``PRESENT_TRAILING_DESC`` if the index is a visible,
    non-ignored, non-unique B-tree without prefix lengths or expressions on ``COLUMNS`` (allowing
    ``DESC`` only on trailing ``created_at``); otherwise returns ``None``.
    """
    normalized = [{str(key).lower(): value for key, value in row.items()} for row in rows]
    if len(normalized) != len(COLUMNS):
        return None
    seq_pairs: list[tuple[int, dict[str, object]]] = []
    for row in normalized:
        seq = row.get("seq_in_index")
        if not isinstance(seq, int):
            return None
        seq_pairs.append((seq, row))
    ordered_pairs = sorted(seq_pairs, key=operator.itemgetter(0))
    if [seq for seq, _ in ordered_pairs] != list(range(1, len(COLUMNS) + 1)):
        return None
    ordered = [row for _, row in ordered_pairs]
    if [row.get("column_name") for row in ordered] != list(COLUMNS):
        return None
    for row in ordered:
        if row.get("non_unique") != 1:
            return None
        if row.get("sub_part") is not None or row.get("expression") is not None:
            return None
        index_type = row.get("index_type")
        if not isinstance(index_type, str) or index_type.upper() != "BTREE":
            return None
        visible = row.get("visible")
        if visible is not None and (not isinstance(visible, str) or visible.upper() != "YES"):
            return None
        ignored = row.get("ignored")
        if ignored is not None and (not isinstance(ignored, str) or ignored.upper() != "NO"):
            return None
    collations = [str(row.get("collation") or "").upper() for row in ordered]
    if any(collation != "A" for collation in collations[:-1]):
        return None
    if collations[-1] == "A":
        return _IndexState.PRESENT_ASC
    if collations[-1] == "D":
        return _IndexState.PRESENT_TRAILING_DESC
    return None


def _inspect_portable_index(bind: Connection) -> _ResolvedIndex:
    """Inspect ``INDEX`` on non-PostgreSQL dialects (MySQL/MariaDB via ``SHOW INDEX`` and SQLAlchemy reflection).

    Non-production dialects such as SQLite rely on SQLAlchemy's ``Inspector.get_indexes()``.
    Preconditions: ``bind`` is an online non-PostgreSQL connection and ``TABLE`` exists.
    Postconditions: Returns ``_ResolvedIndex(schema=None, state=...)``; raises ``RuntimeError``
    if an existing index with name ``INDEX`` conflicts with the required definition.
    """
    indexes = sa.inspect(bind).get_indexes(TABLE)
    reflected = next((item for item in indexes if item["name"] == INDEX), None)
    mysql_rows: Sequence[RowMapping | Mapping[str, object]] = ()
    if bind.dialect.name in _MYSQL_DIALECTS:
        mysql_rows = bind.execute(_MYSQL_INDEX, {"index_name": INDEX}).mappings().all()

    if reflected is None and not mysql_rows:
        return _ResolvedIndex(schema=None, state=_IndexState.ABSENT)

    states: list[_IndexState] = []
    if reflected is not None:
        portable_state = _classify_portable_index(reflected)
        if portable_state is None:
            raise _conflict_error(bind, None)
        states.append(portable_state)
    if bind.dialect.name in _MYSQL_DIALECTS:
        if not mysql_rows:
            raise _conflict_error(bind, None)
        mysql_state = _classify_mysql_show_index(mysql_rows)
        if mysql_state is None:
            raise _conflict_error(bind, None)
        states.append(mysql_state)

    final_state = (
        _IndexState.PRESENT_TRAILING_DESC if _IndexState.PRESENT_TRAILING_DESC in states else _IndexState.PRESENT_ASC
    )
    return _ResolvedIndex(schema=None, state=final_state)


def _inspect_index(bind: Connection) -> _ResolvedIndex:
    """Resolve and validate ``INDEX`` for the active online dialect.

    Preconditions: ``bind`` is an active online SQLAlchemy connection (not ``as_sql`` mode).
    Postconditions: Returns ``_ResolvedIndex`` without issuing DDL; raises ``RuntimeError`` on
    missing target table, conflicting definitions, or unhealthy PostgreSQL builds.
    """
    if bind.dialect.name == "postgresql":
        return _inspect_postgresql_index(bind)
    return _inspect_portable_index(bind)


def upgrade() -> None:
    """Create ``workflow_app_log_app_created_at_idx`` or reuse a healthy matching index.

    Preconditions: ``workflow_app_logs`` exists (online) or offline SQL targets the parent schema.
    Postconditions: On online runs, ``workflow_app_log_app_created_at_idx`` exists as a healthy
    non-unique B-tree on ``(tenant_id, app_id, created_at)`` (or equivalent trailing ``DESC``)
    without altering table rows; conflicting or invalid indexes raise ``RuntimeError`` before DDL.
    On offline runs, unconditional dialect-appropriate ``CREATE INDEX`` DDL is emitted.
    """
    context = op.get_context()
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    if context.as_sql:
        if is_pg:
            with context.autocommit_block():
                op.create_index(INDEX, TABLE, list(COLUMNS), schema=None, postgresql_concurrently=True)
        else:
            op.create_index(INDEX, TABLE, list(COLUMNS), schema=None)
        return

    resolved = _inspect_index(bind)
    if resolved.state is not _IndexState.ABSENT:
        return
    if is_pg:
        with context.autocommit_block():
            op.create_index(INDEX, TABLE, list(COLUMNS), schema=resolved.schema, postgresql_concurrently=True)
    else:
        op.create_index(INDEX, TABLE, list(COLUMNS), schema=resolved.schema)
    verified = _inspect_index(bind)
    if verified.state is _IndexState.ABSENT:
        raise RuntimeError(f"Index {_qualified_index_name(bind, resolved.schema)} was not created")


def downgrade() -> None:
    """Drop the migration-managed ``ASC`` index while preserving pre-existing ``DESC`` indexes.

    Preconditions: Online runs have an active connection to a database containing ``workflow_app_logs``;
    offline runs target the upgraded schema.
    Postconditions: On online runs, drops a healthy matching ``ASC`` index (idempotent if already absent),
    preserves a pre-existing trailing ``DESC`` index not created by this migration, and raises
    ``RuntimeError`` without issuing DDL if a conflicting or unhealthy index holds the name.
    On offline runs, unconditional dialect-appropriate ``DROP INDEX`` DDL is emitted.
    """
    context = op.get_context()
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    if context.as_sql:
        if is_pg:
            with context.autocommit_block():
                op.drop_index(INDEX, table_name=TABLE, schema=None, postgresql_concurrently=True)
        else:
            op.drop_index(INDEX, table_name=TABLE, schema=None)
        return

    resolved = _inspect_index(bind)
    if resolved.state is not _IndexState.PRESENT_ASC:
        return
    if is_pg:
        with context.autocommit_block():
            op.drop_index(INDEX, table_name=TABLE, schema=resolved.schema, postgresql_concurrently=True)
    else:
        op.drop_index(INDEX, table_name=TABLE, schema=resolved.schema)
