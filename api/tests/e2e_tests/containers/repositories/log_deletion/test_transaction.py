"""Check transaction-local log deletion limits on the real PostgreSQL and MySQL drivers."""

from time import monotonic

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from repositories.file.reference_queries import FileReclamationContext
from repositories.log_deletion.transaction import file_reclamation_transaction, log_deletion_transaction


@pytest.mark.parametrize(
    ("statement_ms", "lock_seconds", "expected"),
    [(0, 60, (30_000, 3)), (750, 1, (750, 1))],
)
def test_worker_limits_preserve_stricter_settings_and_reset_before_pool_reuse(
    db_session_with_containers: Session,
    statement_ms: int,
    lock_seconds: int,
    expected: tuple[int, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise both worker and file budgets. Pool reuse must restore the original limits."""
    engine = sa.create_engine(db_session_with_containers.get_bind().engine.url, pool_size=1, max_overflow=0)
    sessions = sessionmaker(bind=engine)
    try:
        with engine.begin() as connection:
            if engine.dialect.name == "postgresql":
                connection.execute(
                    sa.text(
                        "SELECT set_config('statement_timeout', :stmt, false), set_config('lock_timeout', :lock, false)"
                    ),
                    {"stmt": f"{statement_ms}ms", "lock": f"{lock_seconds}s"},
                )
                settings = sa.text("""
                    SELECT pg_backend_pid(), extract(epoch FROM current_setting('statement_timeout')::interval) * 1000,
                           extract(epoch FROM current_setting('lock_timeout')::interval)
                """)
            else:
                connection.execute(
                    sa.text(
                        "SET SESSION max_execution_time = :stmt, innodb_lock_wait_timeout = :lock, "
                        "lock_wait_timeout = :lock"
                    ),
                    {"stmt": statement_ms, "lock": lock_seconds},
                )
                settings = sa.text(
                    "SELECT connection_id(), @@max_execution_time, @@innodb_lock_wait_timeout, @@lock_wait_timeout"
                )
            original = connection.execute(settings).one()

        for rollback in (False, True):
            with log_deletion_transaction(sessions) as session:
                limited = session.execute(settings).one()
                assert limited[0] == original[0]
                assert limited[1:3] == expected
                if engine.dialect.name == "mysql":
                    assert limited[3] == expected[1]
                if rollback:
                    session.rollback()
            with sessions() as session:
                assert session.execute(settings).one() == original

        if engine.dialect.name == "postgresql":
            deadline = monotonic() + 45
            remaining = 45
            monkeypatch.setattr("repositories.log_deletion.transaction.monotonic", lambda: deadline - remaining)
            context = FileReclamationContext(tenant_id="tenant-1", task_id="task-1", deadline=deadline)
            with file_reclamation_transaction(sessions, context) as session:
                assert session.execute(settings).one()[1:3] == expected
                remaining = 2
                assert session.execute(settings).one()[1:3] == (min(expected[0], 2000), expected[1])
            with sessions() as session:
                assert session.execute(settings).one() == original
    finally:
        engine.dispose()
