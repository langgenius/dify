"""Bound database work in log-deletion workers without changing other users of the pool."""

import logging
from collections.abc import Generator
from contextlib import ExitStack, contextmanager, nullcontext
from time import monotonic

from sqlalchemy import Connection, Engine, event, text
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from repositories.file.reference_queries import FileReclamationContext, check_reclamation_deadline

logger = logging.getLogger(__name__)

_STATEMENT_TIMEOUT_MS = 30_000
_LOCK_TIMEOUT_SECONDS = 3

# Keep stricter server limits. The third set_config argument makes both settings transaction-local.
_POSTGRES_TIMEOUTS = text("""
    SELECT set_config(name, cap, true)
    FROM (VALUES ('statement_timeout', :statement_timeout), ('lock_timeout', :lock_timeout)) AS limits(name, cap)
    WHERE current_setting(name) = '0' OR current_setting(name)::interval > cap::interval
""")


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
