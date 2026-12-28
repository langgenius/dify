"""Unit tests for the API token last_used_at batch update schedule task."""

import logging
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Engine, event, select
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from extensions.ext_redis import RedisClientWrapper
from models.enums import ApiTokenType
from models.model import ApiToken
from schedule.update_api_token_last_used_task import (
    ApiTokenLastUsedUpdateResult,
    batch_update_api_token_last_used,
    update_api_token_last_used,
)
from services.api_token_service import ACTIVE_TOKEN_KEY_PREFIX
from tests.helpers.unit.redis_commands import RedisCommandEmulator


def _seed_api_token(
    session_maker: sessionmaker[Session],
    *,
    token: str,
    token_type: ApiTokenType,
    last_used_at: datetime | None = None,
) -> None:
    with session_maker.begin() as session:
        session.add(
            ApiToken(
                type=token_type,
                token=token,
                last_used_at=last_used_at,
            )
        )


def test_task_import_does_not_bootstrap_flask_application() -> None:
    api_directory = Path(__file__).resolve().parents[3]
    expected_name = "schedule.update_api_token_last_used_task.batch_update_api_token_last_used"
    source = f"""
import sys
sys.path.insert(0, {str(api_directory)!r})
sys.modules['app'] = None
from schedule.update_api_token_last_used_task import batch_update_api_token_last_used
assert batch_update_api_token_last_used.name == {expected_name!r}
assert batch_update_api_token_last_used.queue == 'api_token'
"""
    result = subprocess.run([sys.executable, "-c", source], capture_output=True, text=True, timeout=15, check=False)

    assert result.returncode == 0, result.stdout + result.stderr


def test_update_api_token_last_used_updates_eligible_tokens_and_releases_connections(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    capsys: pytest.CaptureFixture[str],
) -> None:
    older_ts = datetime(2026, 12, 10, 10, 0, 0)
    newer_ts = datetime(2026, 12, 16, 12, 0, 0)
    stale_ts = datetime(2026, 12, 1, 8, 0, 0)

    _seed_api_token(sqlite_session_factory, token="tok-null", token_type=ApiTokenType.APP, last_used_at=None)
    _seed_api_token(sqlite_session_factory, token="tok-older", token_type=ApiTokenType.DATASET, last_used_at=older_ts)
    _seed_api_token(sqlite_session_factory, token="tok-newer", token_type=ApiTokenType.APP, last_used_at=newer_ts)

    redis_wrapper, commands = redis_transport
    emulator = RedisCommandEmulator()
    emulator.values.update(
        {
            f"{ACTIVE_TOKEN_KEY_PREFIX}app:tok-null": newer_ts.isoformat().encode("utf-8"),
            f"{ACTIVE_TOKEN_KEY_PREFIX}dataset:tok-older": newer_ts.isoformat().encode("utf-8"),
            f"{ACTIVE_TOKEN_KEY_PREFIX}app:tok-newer": stale_ts.isoformat().encode("utf-8"),
            f"{ACTIVE_TOKEN_KEY_PREFIX}None:tok-unscoped": newer_ts.isoformat().encode("utf-8"),
            f"{ACTIVE_TOKEN_KEY_PREFIX}app:tok-empty": b"",
            f"{ACTIVE_TOKEN_KEY_PREFIX}app:tok-bad-ts": b"not-an-iso-timestamp",
            f"{ACTIVE_TOKEN_KEY_PREFIX}malformed-without-colon": newer_ts.isoformat().encode("utf-8"),
            "unrelated:key": b"keep-me",
        }
    )

    checked_out = 0
    checked_out_during_redis_ops: list[int] = []

    def _on_checkout(
        _dbapi_connection: DBAPIConnection,
        _connection_record: ConnectionPoolEntry,
        _connection_proxy: PoolProxiedConnection,
    ) -> None:
        nonlocal checked_out
        checked_out += 1

    def _on_checkin(
        _dbapi_connection: DBAPIConnection | None,
        _connection_record: ConnectionPoolEntry,
    ) -> None:
        nonlocal checked_out
        checked_out -= 1

    def _record_checkouts[**P, R](target: Callable[P, R]) -> Callable[P, R]:
        def _execute(*args: P.args, **kwargs: P.kwargs) -> R:
            checked_out_during_redis_ops.append(checked_out)
            return target(*args, **kwargs)

        return _execute

    commands.side_effect = _record_checkouts(emulator)

    event.listen(sqlite_engine, "checkout", _on_checkout)
    event.listen(sqlite_engine, "checkin", _on_checkin)
    try:
        result = update_api_token_last_used(
            session_maker=sqlite_session_factory,
            redis=redis_wrapper,
        )
    finally:
        event.remove(sqlite_engine, "checkout", _on_checkout)
        event.remove(sqlite_engine, "checkin", _on_checkin)

    assert result == ApiTokenLastUsedUpdateResult(scanned=7, updated=2, had_entries=True)
    assert list(emulator.values.keys()) == ["unrelated:key"]
    assert checked_out_during_redis_ops
    assert all(count == 0 for count in checked_out_during_redis_ops)
    assert checked_out == 0
    assert "batch_update_api_token_last_used: done. scanned=7, updated=2" in capsys.readouterr().out

    with sqlite_session_factory() as session:
        tokens = {row.token: row.last_used_at for row in session.scalars(select(ApiToken)).all()}

    assert tokens["tok-null"] == newer_ts
    assert tokens["tok-older"] == newer_ts
    assert tokens["tok-newer"] == newer_ts


def test_update_api_token_last_used_cleans_invalid_keys_without_database_checkout(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    capsys: pytest.CaptureFixture[str],
) -> None:
    checkouts = 0

    def _on_checkout(
        _dbapi_connection: DBAPIConnection,
        _connection_record: ConnectionPoolEntry,
        _connection_proxy: PoolProxiedConnection,
    ) -> None:
        nonlocal checkouts
        checkouts += 1

    redis_wrapper, commands = redis_transport
    emulator = RedisCommandEmulator()
    emulator.values.update(
        {
            f"{ACTIVE_TOKEN_KEY_PREFIX}app:empty": b"",
            f"{ACTIVE_TOKEN_KEY_PREFIX}app:bad-ts": b"invalid",
            f"{ACTIVE_TOKEN_KEY_PREFIX}no-separator": datetime(2026, 12, 16, 12, 0, 0).isoformat().encode("utf-8"),
        }
    )
    commands.side_effect = emulator

    event.listen(sqlite_engine, "checkout", _on_checkout)
    try:
        result = update_api_token_last_used(
            session_maker=sqlite_session_factory,
            redis=redis_wrapper,
        )
    finally:
        event.remove(sqlite_engine, "checkout", _on_checkout)

    assert result == ApiTokenLastUsedUpdateResult(scanned=3, updated=0, had_entries=False)
    assert emulator.values == {}
    assert checkouts == 0
    assert "no active tokens found." in capsys.readouterr().out


def test_update_api_token_last_used_returns_early_when_store_is_empty(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    checkouts = 0

    def _on_checkout(
        _dbapi_connection: DBAPIConnection,
        _connection_record: ConnectionPoolEntry,
        _connection_proxy: PoolProxiedConnection,
    ) -> None:
        nonlocal checkouts
        checkouts += 1

    redis_wrapper, commands = redis_transport
    emulator = RedisCommandEmulator()
    commands.side_effect = emulator

    event.listen(sqlite_engine, "checkout", _on_checkout)
    try:
        result = update_api_token_last_used(
            session_maker=sqlite_session_factory,
            redis=redis_wrapper,
        )
    finally:
        event.remove(sqlite_engine, "checkout", _on_checkout)

    assert result == ApiTokenLastUsedUpdateResult(scanned=0, updated=0, had_entries=False)
    assert emulator.values == {}
    assert checkouts == 0


def test_update_api_token_last_used_logs_database_errors_without_deleting_keys(
    unbound_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    redis_wrapper, commands = redis_transport
    emulator = RedisCommandEmulator()
    active_key = f"{ACTIVE_TOKEN_KEY_PREFIX}app:tok-1"
    emulator.values[active_key] = datetime(2026, 12, 16, 12, 0, 0).isoformat().encode("utf-8")
    commands.side_effect = emulator

    with caplog.at_level(logging.ERROR):
        result = update_api_token_last_used(
            session_maker=unbound_session_factory,
            redis=redis_wrapper,
        )

    assert result == ApiTokenLastUsedUpdateResult(scanned=1, updated=0, had_entries=True)
    assert active_key in emulator.values
    assert "batch_update_api_token_last_used failed" in caplog.text


def test_celery_entrypoint_executes_cleanly(
    sqlite_session_factory: sessionmaker[Session],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert sqlite_session_factory is not None

    batch_update_api_token_last_used()

    output = capsys.readouterr().out
    assert "batch_update_api_token_last_used: start." in output
    assert "batch_update_api_token_last_used: no active tokens found." in output
    assert "batch_update_api_token_last_used: done." not in output
