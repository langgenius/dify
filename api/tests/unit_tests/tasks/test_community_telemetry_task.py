import logging
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta

import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from libs.datetime_utils import naive_utc_now
from models.model import DifySetup
from tasks import community_telemetry_task


@dataclass
class _PoolEventCounts:
    checkouts: int = 0
    checkins: int = 0


@contextmanager
def _track_pool_events(engine: Engine) -> Generator[_PoolEventCounts]:
    counts = _PoolEventCounts()

    def on_checkout(
        _dbapi_connection: DBAPIConnection,
        _connection_record: ConnectionPoolEntry,
        _connection_proxy: PoolProxiedConnection,
    ) -> None:
        counts.checkouts += 1

    def on_checkin(
        _dbapi_connection: DBAPIConnection | None,
        _connection_record: ConnectionPoolEntry,
    ) -> None:
        counts.checkins += 1

    event.listen(engine.pool, "checkout", on_checkout)
    event.listen(engine.pool, "checkin", on_checkin)
    try:
        yield counts
    finally:
        event.remove(engine.pool, "checkout", on_checkout)
        event.remove(engine.pool, "checkin", on_checkin)


def test_send_community_telemetry_heartbeat_reports_with_a_database_session(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    received_sessions: list[Session] = []

    def report_heartbeat(*, session: Session) -> bool:
        received_sessions.append(session)
        assert session.get_bind() is sqlite_engine
        assert session.execute(select(1)).scalar_one() == 1
        return True

    with _track_pool_events(sqlite_engine) as pool_counts:
        community_telemetry_task._send_community_telemetry_heartbeat(
            session_maker=sqlite_session_factory,
            report_heartbeat=report_heartbeat,
        )

    assert len(received_sessions) == 1
    assert isinstance(received_sessions[0], Session)
    assert not received_sessions[0].in_transaction()
    assert pool_counts.checkouts >= 1
    assert pool_counts.checkouts == pool_counts.checkins


def test_send_community_telemetry_heartbeat_swallows_report_errors(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    def failing_report_heartbeat(*, session: Session) -> bool:
        assert session.execute(select(1)).scalar_one() == 1
        raise RuntimeError("telemetry unavailable")

    caplog.set_level(logging.DEBUG, logger=community_telemetry_task.logger.name)

    with _track_pool_events(sqlite_engine) as pool_counts:
        community_telemetry_task._send_community_telemetry_heartbeat(
            session_maker=sqlite_session_factory,
            report_heartbeat=failing_report_heartbeat,
        )

    assert "Failed to process community telemetry heartbeat" in caplog.text
    assert pool_counts.checkouts >= 1
    assert pool_counts.checkouts == pool_counts.checkins


def test_send_community_telemetry_heartbeat_task_uses_configured_session_factory(
    sqlite_session: Session,
) -> None:
    sqlite_session.add(
        DifySetup(
            version="1.0.0",
            last_heartbeat_at=naive_utc_now() + timedelta(days=1),
        )
    )
    sqlite_session.commit()

    community_telemetry_task.send_community_telemetry_heartbeat.run()

    sqlite_session.expire_all()
    setup = sqlite_session.get_one(DifySetup, "1.0.0")
    assert setup.instance_id is not None
    assert str(uuid.UUID(setup.instance_id)) == setup.instance_id
