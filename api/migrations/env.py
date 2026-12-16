import logging
from collections.abc import Mapping, Sequence
from logging.config import fileConfig

import sqlalchemy as sa
from alembic import context
from flask import current_app
from sqlalchemy.sql import elements, operators

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
fileConfig(config.config_file_name, disable_existing_loggers=False)
logger = logging.getLogger('alembic.env')


def get_engine():
    return current_app.extensions['migrate'].db.engine


def get_engine_url():
    try:
        return get_engine().url.render_as_string(hide_password=False).replace(
            '%', '%%')
    except AttributeError:
        return str(get_engine().url).replace('%', '%%')


# add your model's MetaData object here
# for 'autogenerate' support
# from myapp import mymodel
# target_metadata = mymodel.Base.metadata
config.set_main_option('sqlalchemy.url', get_engine_url())

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.

from models.base import TypeBase


def get_metadata():
    return TypeBase.metadata


_WORKFLOW_APP_LOG_TABLE = "workflow_app_logs"
_WORKFLOW_APP_LOG_CREATED_AT_INDEX = "workflow_app_log_app_created_at_idx"
_WORKFLOW_APP_LOG_COLUMNS = ("tenant_id", "app_id", "created_at")
_DISALLOWED_PG_INDEX_OPTIONS = (
    "postgresql_where",
    "postgresql_using",
    "postgresql_include",
    "postgresql_ops",
    "postgresql_nulls_not_distinct",
)


def _is_plain_column(expr: object, name: str) -> bool:
    """Return True when ``expr`` is an unmodified SQLAlchemy Column named ``name``."""
    return isinstance(expr, sa.Column) and expr.name == name


def _is_desc_column(expr: object, name: str) -> bool:
    """Return True when ``expr`` is ``DESC`` (optionally with ``NULLS FIRST``/``LAST``) on ``name``."""
    modifiers: list[object] = []
    current: object = expr
    while isinstance(current, elements.UnaryExpression) and len(modifiers) < 2:
        modifiers.append(current.modifier)
        current = current.element
    if not _is_plain_column(current, name):
        return False
    return (
        modifiers == [operators.desc_op]
        or set(modifiers) == {operators.desc_op, operators.nulls_last_op}
        or set(modifiers) == {operators.desc_op, operators.nulls_first_op}
    )


def _is_present_option_value(value: object) -> bool:
    """Return True when a dialect option value is set without calling ``bool()`` on SQLAlchemy clauses."""
    if value is None or value is False:
        return False
    if isinstance(value, (str, bytes, Mapping, Sequence)):
        return len(value) > 0
    return True


def _has_disallowed_pg_index_options(index: sa.Index) -> bool:
    """Return True when ``index`` specifies non-default PostgreSQL index options."""
    return any(
        _is_present_option_value(value)
        and not (option == "postgresql_using" and isinstance(value, str) and value.lower() == "btree")
        for option in _DISALLOWED_PG_INDEX_OPTIONS
        for value in (index.dialect_kwargs.get(option),)
    )


def _is_equivalent_workflow_app_log_created_at_index(metadata_index: object, reflected_index: object) -> bool:
    """Treat a pre-existing PostgreSQL ``(tenant_id, app_id, created_at DESC)`` index as matching metadata.

    Preconditions: ``metadata_index`` and ``reflected_index`` are candidate objects passed to
    Alembic's ``include_object`` during index diff comparison (``reflected=False``, ``compare_to`` set).
    Postconditions: Returns True only when both are non-unique B-tree indexes on ``workflow_app_logs``
    with unmodified ``(tenant_id, app_id)`` leading keys, no non-default PostgreSQL options,
    ``created_at`` ASC in ``metadata_index``, and ``created_at`` DESC (including ``NULLS FIRST``/``LAST``)
    in ``reflected_index``.
    """
    if not (isinstance(metadata_index, sa.Index) and isinstance(reflected_index, sa.Index)):
        return False
    if metadata_index.table is None or reflected_index.table is None:
        return False
    if metadata_index.table.name != _WORKFLOW_APP_LOG_TABLE or reflected_index.table.name != _WORKFLOW_APP_LOG_TABLE:
        return False
    if metadata_index.unique or reflected_index.unique:
        return False
    if _has_disallowed_pg_index_options(metadata_index) or _has_disallowed_pg_index_options(reflected_index):
        return False
    meta_exprs = metadata_index.expressions
    refl_exprs = reflected_index.expressions
    if len(meta_exprs) != len(_WORKFLOW_APP_LOG_COLUMNS) or len(refl_exprs) != len(_WORKFLOW_APP_LOG_COLUMNS):
        return False
    return (
        _is_plain_column(meta_exprs[0], _WORKFLOW_APP_LOG_COLUMNS[0])
        and _is_plain_column(meta_exprs[1], _WORKFLOW_APP_LOG_COLUMNS[1])
        and _is_plain_column(meta_exprs[2], _WORKFLOW_APP_LOG_COLUMNS[2])
        and _is_plain_column(refl_exprs[0], _WORKFLOW_APP_LOG_COLUMNS[0])
        and _is_plain_column(refl_exprs[1], _WORKFLOW_APP_LOG_COLUMNS[1])
        and _is_desc_column(refl_exprs[2], _WORKFLOW_APP_LOG_COLUMNS[2])
    )


def include_object(object, name, type_, reflected, compare_to):
    """Filter Alembic autogenerate objects without modifying database state.

    Preconditions: Invoked by Alembic's ``compare_metadata`` / autogenerate with schema objects
    and their reflected/metadata counterparts.
    Postconditions: Returns False only for retired migration artifacts, foreign key constraints,
    and an equivalent reflected ``(tenant_id, app_id, created_at DESC)`` index on
    ``workflow_app_logs`` (sort-direction equivalence only; index health is enforced by the
    online migration's catalog checks, not SQLAlchemy reflection). Returns True otherwise so real
    schema drift remains visible.
    """
    # Keep the retired credit pool as a migration and rollback artifact.
    if type_ == "table" and name == "tenant_credit_pools" and reflected and compare_to is None:
        return False
    # Revision a4c8e2f6b915 reuses healthy hand-created (tenant_id, app_id, created_at DESC)
    # indexes because created_at is NOT NULL and PostgreSQL B-trees scan bidirectionally.
    if (
        type_ == "index"
        and name == _WORKFLOW_APP_LOG_CREATED_AT_INDEX
        and not reflected
        and compare_to is not None
        and _is_equivalent_workflow_app_log_created_at_index(object, compare_to)
    ):
        return False
    return type_ != "foreign_key_constraint"


def run_migrations_offline():
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url, target_metadata=get_metadata(), literal_binds=True
    )
    logger.info("Generating offline migration SQL with url: %s", url)

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """

    # this callback is used to prevent an auto-migration from being generated
    # when there are no changes to the schema
    # reference: http://alembic.zzzcomputing.com/en/latest/cookbook.html
    def process_revision_directives(context, revision, directives):
        if getattr(config.cmd_opts, 'autogenerate', False):
            script = directives[0]
            if script.upgrade_ops.is_empty():
                directives[:] = []
                logger.info('No changes in schema detected.')

    connectable = get_engine()

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=get_metadata(),
            process_revision_directives=process_revision_directives,
            include_object=include_object,
            **current_app.extensions['migrate'].configure_args
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

