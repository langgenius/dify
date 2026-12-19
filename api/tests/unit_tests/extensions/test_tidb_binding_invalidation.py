"""Committed TiDB changes fence stale binding fills and flush subscribers."""

from collections.abc import Callable
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from redis import RedisError
from sqlalchemy.orm import Session

from extensions import tidb_binding_invalidation as invalidation
from extensions.ext_redis import RedisClientWrapper
from models.dataset import TidbAuthBinding
from models.enums import TidbAuthBindingStatus

A = "018f0d60-7a49-7cc2-9c1b-5b36f18f0001"
B = "018f0d60-7a49-7cc2-9c1b-5b36f18f0002"
CHANNEL = "prod:knowledge_fs:tidb_binding:invalidate:v1"


def bound(tenant: str | None = A) -> TidbAuthBinding:
    return TidbAuthBinding(
        tenant_id=tenant,
        cluster_id=uuid4().hex,
        cluster_name="cluster",
        active=True,
        account="user",
        password="initial-secret",
        status=TidbAuthBindingStatus.ACTIVE,
        qdrant_endpoint="https://gateway.test",
    )


@pytest.fixture
def sent(
    config_overrides: Callable[..., None],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
    monkeypatch: pytest.MonkeyPatch,
) -> MagicMock:
    config_overrides(
        KNOWLEDGE_TIDB_BINDING_KEY=None,
        VECTOR_STORE="tidb_on_qdrant",
        REDIS_KEY_PREFIX=" prod ",
    )
    redis, commands = redis_transport
    monkeypatch.setattr(invalidation, "redis_client", redis)
    invalidation.install()
    invalidation.install()
    return commands


def assert_invalidated(commands: MagicMock, *tenants: str) -> None:
    assert len(commands.call_args_list) == len(tenants) * 2
    seen = set()
    for marker, published in zip(commands.call_args_list[::2], commands.call_args_list[1::2], strict=True):
        command, channel, tenant = published.args
        assert (command, channel) == ("PUBLISH", CHANNEL)
        seen.add(tenant)
        assert marker.args[:2] == ("SET", f"prod:knowledge_fs:tidb_binding:v1:{tenant}")
        value = marker.args[2]
        assert value.startswith("!")
        assert len(value) == 33
        assert marker.args[3:] == ("EX", 600)
    assert seen == set(tenants)
    commands.reset_mock()


def test_each_commit_flushes_affected_tenants_only(sqlite_session: Session, sent: MagicMock) -> None:
    session = sqlite_session
    binding = bound()
    session.add(binding)
    session.flush()
    sent.assert_not_called()
    session.commit()
    assert_invalidated(sent, A)
    binding.password = "rotated-secret"
    session.flush()
    binding.account = "rotated-user"
    session.commit()
    assert_invalidated(sent, A)
    session.expire(binding)
    binding.tenant_id = B
    session.commit()
    assert_invalidated(sent, A, B)
    binding.active = False
    session.commit()
    assert_invalidated(sent, B)
    session.delete(binding)
    session.commit()
    assert_invalidated(sent, B)


def test_rollbacks_savepoints_and_reuse(sqlite_session: Session, sent: MagicMock) -> None:
    session = sqlite_session
    session.add(bound(A))
    session.flush()
    session.rollback()
    session.commit()
    sent.assert_not_called()

    with session.begin():
        with session.begin_nested():
            session.add(bound(A))
        with session.begin_nested() as savepoint:
            session.add(bound(B))
            session.flush()
            savepoint.rollback()
        sent.assert_not_called()
    assert_invalidated(sent, A)
    with session.begin_nested():
        session.add(bound(B))
    session.rollback()
    session.commit()
    sent.assert_not_called()


def test_unassigned_cluster_or_unconfigured_integration_does_nothing(
    sqlite_session: Session, sent: MagicMock, config_overrides: Callable[..., None]
) -> None:
    sqlite_session.add(bound(None))
    sqlite_session.commit()
    config_overrides(VECTOR_STORE="qdrant")
    sqlite_session.add(bound(A))
    sqlite_session.commit()
    sent.assert_not_called()


def test_failed_cache_invalidation_cannot_undo_an_authoritative_commit(
    sqlite_session: Session, sent: MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    sent.side_effect = RedisError("connection-secret")
    binding = bound(A)
    sqlite_session.add(binding)
    sqlite_session.commit()
    sqlite_session.expire(binding)
    assert binding.tenant_id == A
    assert "connection-secret" not in caplog.text
    assert A not in caplog.text
    assert "invalidation" in caplog.text
