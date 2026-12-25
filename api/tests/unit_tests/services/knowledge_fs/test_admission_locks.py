from __future__ import annotations

from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from services.knowledge_fs.admission_locks import (
    configure_postgres_wait_timeouts,
    is_postgres_timeout_error,
    lock_authorization_revision,
    lock_control_space,
)


class _PgError(Exception):
    def __init__(self, pgcode: str | None) -> None:
        super().__init__("database error")
        self.orig = SimpleNamespace(pgcode=pgcode)


class _RecordingSession:
    def __init__(self, dialect_name: str) -> None:
        self._bind = SimpleNamespace(dialect=SimpleNamespace(name=dialect_name))
        self.statements: list[sa.sql.ClauseElement] = []
        self.executions: list[tuple[sa.sql.ClauseElement, object]] = []

    def get_bind(self) -> object:
        return self._bind

    def scalar(self, statement: sa.sql.ClauseElement) -> None:
        self.statements.append(statement)

    def execute(self, statement: sa.sql.ClauseElement, parameters: object = None) -> None:
        self.statements.append(statement)
        self.executions.append((statement, parameters))


def _postgresql_sql(statement: sa.sql.ClauseElement) -> str:
    return str(statement.compile(dialect=postgresql.dialect()))


@pytest.mark.parametrize(
    ("shared", "lock_clause"),
    [(True, "FOR SHARE"), (False, "FOR UPDATE")],
)
def test_admission_locks_compile_expected_postgresql_lock_strength(shared: bool, lock_clause: str) -> None:
    recording = _RecordingSession("postgresql")
    session: Session = recording  # type: ignore[assignment]

    assert lock_control_space(session, tenant_id="tenant-1", control_space_id="space-1", shared=shared) is None
    assert _postgresql_sql(recording.statements[-1]).endswith(lock_clause)

    assert (
        lock_authorization_revision(
            session,
            tenant_id="tenant-1",
            control_space_id="space-1",
            shared=shared,
        )
        is None
    )
    assert _postgresql_sql(recording.statements[-1]).endswith(lock_clause)


def test_postgres_wait_timeouts_are_bounded_by_configured_budget() -> None:
    recording = _RecordingSession("postgresql")
    session: Session = recording  # type: ignore[assignment]

    configure_postgres_wait_timeouts(session, timeout_seconds=10.001)

    assert [params for _, params in recording.executions] == [{"value": "10001ms"}, {"value": "10001ms"}]
    assert [str(statement) for statement, _ in recording.executions] == [
        "SELECT set_config('lock_timeout', :value, true)",
        "SELECT set_config('statement_timeout', :value, true)",
    ]


def test_postgres_wait_timeouts_leave_non_postgresql_sessions_untouched() -> None:
    recording = _RecordingSession("sqlite")
    session: Session = recording  # type: ignore[assignment]

    configure_postgres_wait_timeouts(session, timeout_seconds=10.0)

    assert recording.executions == []


@pytest.mark.parametrize(
    ("pgcode", "expected"),
    [("55P03", True), ("57014", True), ("40001", False), ("40P01", False), (None, False)],
)
def test_postgres_timeout_error_classifies_only_lock_and_statement_timeouts(pgcode: str | None, expected: bool) -> None:
    error = _PgError(pgcode)

    assert is_postgres_timeout_error(error) is expected
