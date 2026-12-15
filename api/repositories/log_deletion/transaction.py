"""Bound database work in log-deletion workers without changing other users of the pool."""

import logging
from collections.abc import Generator
from contextlib import ExitStack, contextmanager, nullcontext
from time import monotonic, perf_counter

from sqlalchemy import Connection, Delete, Engine, Insert, Join, Select, Update, event, text
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from models.base import TypeBase
from repositories.file.reference_queries import FileReclamationContext, check_reclamation_deadline
from services.log_deletion.diagnostics import LogDeletionDiagnostics, current_diagnostics

logger = logging.getLogger(__name__)

_STATEMENT_TIMEOUT_MS = 30_000
_LOCK_TIMEOUT_SECONDS = 3

# Keep stricter server limits. The third set_config argument makes both settings transaction-local.
_POSTGRES_TIMEOUTS = text("""
    SELECT set_config(name, cap, true)
    FROM (VALUES ('statement_timeout', :statement_timeout), ('lock_timeout', :lock_timeout)) AS limits(name, cap)
    WHERE current_setting(name) = '0' OR current_setting(name)::interval > cap::interval
""")


def _statement_labels(context: ExecutionContext | None) -> tuple[str, str]:
    """Return operation and primary table from compiled metadata without inspecting raw SQL or values."""
    compiled = context.compiled if context else None
    if compiled is None:
        return "OTHER", "unknown"
    statement = compiled.statement
    if isinstance(statement, Select):
        sources = getattr(compiled.compile_state, "froms", ())
        source = sources[0] if sources else None
        while isinstance(source, Join):
            source = source.left
    elif isinstance(statement, (Insert, Update, Delete)):
        source = statement.table
    else:
        return "OTHER", "unknown"
    table = getattr(source, "name", None)
    return statement.__visit_name__.upper(), table if table in TypeBase.metadata.tables else "unknown"


def _sql_group(session: Session, table: str) -> str:
    """Attribute each statement once. An ownership check belongs to file cleanup regardless of its table."""
    if FileReclamationContext.from_session(session) is not None:
        return "file"
    if table.startswith("workflow_node_"):
        return "node"
    if table.startswith("workflow"):
        return "workflow"
    if table.startswith("conversation"):
        return "conversation"
    if table.startswith("message"):
        return "message"
    return "other"


def _time_statements(session: Session, diagnostics: LogDeletionDiagnostics, cleanup: ExitStack) -> None:
    """Scope cursor listeners to this transaction's Connection, including SQL emitted by the final flush."""
    connection = session.connection()
    pending: tuple[ExecutionContext | None, float] | None = None

    def finish(*_args: object, failed: bool = False) -> None:
        """Count each execution once. Driver failures skip after_cursor_execute and finish at rollback."""
        nonlocal pending
        if pending is not None:
            context, started = pending
            pending = None
            diagnostics.cursor_active = False
            elapsed_ms = (perf_counter() - started) * 1000
            operation, table = _statement_labels(context)
            diagnostics.record_sql(_sql_group(session, table), operation, table, elapsed_ms, failed=failed)

    def start(
        _conn: Connection,
        _cursor: object,
        _statement: str,
        _parameters: object,
        context: ExecutionContext | None,
        _many: bool,
    ) -> None:
        """Start the next driver call, finishing a previous failure if the caller handled it locally."""
        nonlocal pending
        if pending is not None:
            finish(failed=True)
        diagnostics.cursor_active = True
        pending = context, perf_counter()

    event.listen(connection, "before_cursor_execute", start)
    cleanup.callback(event.remove, connection, "before_cursor_execute", start)
    event.listen(connection, "after_cursor_execute", finish)
    cleanup.callback(event.remove, connection, "after_cursor_execute", finish)
    cleanup.callback(finish, failed=True)


def _set_mysql_timeouts(connection: Connection, cleanup: ExitStack) -> None:
    """Cap supported session variables on a pinned connection and restore them before pool return."""
    # MySQL caps read-only SELECT execution, InnoDB row locks and metadata locks separately.
    limits = {
        "max_execution_time": _STATEMENT_TIMEOUT_MS,
        "innodb_lock_wait_timeout": _LOCK_TIMEOUT_SECONDS,
        "lock_wait_timeout": _LOCK_TIMEOUT_SECONDS,
    }
    # Other MySQL-compatible engines may expose only a subset of these settings.
    rows = connection.execute(
        text(
            "SHOW SESSION VARIABLES WHERE Variable_name IN "
            "('max_execution_time', 'innodb_lock_wait_timeout', 'lock_wait_timeout')"
        )
    )
    current = {name: int(value) for name, value in rows}
    changed = {
        name: cap
        for name, cap in limits.items()
        if name in current and (current[name] > cap or (name == "max_execution_time" and current[name] == 0))
    }
    if not changed:
        return

    # Only identifiers from the fixed limits above can enter this statement.
    statement = text("SET SESSION " + ", ".join(f"{name} = :{name}" for name in changed))

    def restore() -> None:
        """Discard a connection if its original settings cannot be restored after commit or rollback."""
        if connection.invalidated:
            return
        try:
            # SET starts a SQLAlchemy transaction. Never leave it open or commit a caller's transaction.
            with nullcontext() if connection.in_transaction() else connection.begin():
                connection.execute(statement, {name: current[name] for name in changed})
        except Exception:
            connection.invalidate()
            # Cleanup must not mask a retryable error or report an already committed batch as failed.
            logger.exception("Discarded a MySQL connection after failing to restore log deletion timeouts")

    cleanup.callback(restore)
    connection.execute(statement, changed)


@contextmanager
def log_deletion_transaction(session_factory: sessionmaker[Session]) -> Generator[Session]:
    """Open a worker transaction, committing on success and rolling back on error or explicit rollback.

    The caller supplies a bound factory. Limits apply to individual statements and lock waits, and
    expire before the connection returns to the pool. Preview and ordinary file cleanup use their own sessions.
    """
    with session_factory() as session, ExitStack() as cleanup:
        bind = session.get_bind()
        dialect = bind.dialect.name
        if dialect == "mysql" and isinstance(bind, Engine):
            # Keep the connection checked out until session-level overrides have been restored.
            session.bind = cleanup.enter_context(bind.connect())
        with session.begin():
            if diagnostics := current_diagnostics.get():
                _time_statements(session, diagnostics, cleanup)
            if dialect == "postgresql":
                session.execute(
                    _POSTGRES_TIMEOUTS,
                    {"statement_timeout": f"{_STATEMENT_TIMEOUT_MS}ms", "lock_timeout": f"{_LOCK_TIMEOUT_SECONDS}s"},
                )
            elif dialect == "mysql":
                _set_mysql_timeouts(session.connection(), cleanup)
            yield session


@contextmanager
def file_reclamation_transaction(
    session_factory: sessionmaker[Session], context: FileReclamationContext
) -> Generator[Session]:
    """Recheck one committed group under its worker's absolute monotonic deadline.

    Use a dedicated session. Abort before starting another query or committing an
    expired check, including time spent flushing deletes. Only a successful outer
    commit can publish storage deletions.
    """
    deadline = context.deadline
    check_reclamation_deadline(deadline)
    with log_deletion_transaction(session_factory) as session:
        context.bind(session)
        connection = session.connection()

        def limit_statement() -> None:
            """Propagate the remaining budget to PostgreSQL without relaxing stricter server settings."""
            remaining_ms = int((deadline - monotonic()) * 1000)
            if remaining_ms <= 0:
                raise TimeoutError("File reclamation exceeded its time budget.")
            if connection.dialect.name == "postgresql" and remaining_ms < _STATEMENT_TIMEOUT_MS:
                # Use the connection directly to avoid re-entering the session event.
                connection.execute(
                    _POSTGRES_TIMEOUTS,
                    {"statement_timeout": f"{remaining_ms}ms", "lock_timeout": f"{_LOCK_TIMEOUT_SECONDS}s"},
                )

        @event.listens_for(session, "do_orm_execute")
        def limit_owner_query(_state: ORMExecuteState) -> None:
            """Apply the shared limit to queries from every owner in this session only."""
            limit_statement()

        yield session
        # ORM flushes bypass do_orm_execute. Check again while rollback is still possible.
        limit_statement()
        session.flush()
        check_reclamation_deadline(deadline)
