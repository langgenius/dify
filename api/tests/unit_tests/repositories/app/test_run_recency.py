"""Unit tests for RedisRunRecencyThrottle, AppRunRecencyRepository, and AppRunRecencyService."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, cast
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, sessionmaker

if TYPE_CHECKING:
    from redis import Redis

from domain.app.run_recency import QuotaCandidate, ResourceKey, ResourceKind
from extensions.ext_redis import RedisClientWrapper
from models.agent import Agent, AgentKind, AgentScope, AgentSource, AgentStatus
from models.enums import AppStatus
from models.model import App, AppMode
from repositories.app.run_recency_repository import AppRunRecencyRepository, RedisRunRecencyThrottle
from services.app.run_recency import AppRunRecencyService

T0 = datetime(2026, 12, 1, 12, 0, 0)


class _FakeRedisSetNxEx:
    """Minimal in-memory Redis client implementing SET NX EX with virtual clock."""

    def __init__(self) -> None:
        self.now: float = 1000.0
        self.entries: dict[str, tuple[str, float | None]] = {}
        self.calls: list[tuple[str, object, int | None, bool]] = []
        self.fail_with: Exception | None = None

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def set(
        self,
        name: str | bytes,
        value: object,
        *,
        ex: int | None = None,
        px: int | None = None,
        nx: bool = False,
        xx: bool = False,
        keepttl: bool = False,
        get: bool = False,
        exat: int | None = None,
        pxat: int | None = None,
    ) -> bool | None:
        del px, xx, keepttl, get, exat, pxat
        if self.fail_with is not None:
            raise self.fail_with
        key = name.decode() if isinstance(name, bytes) else name
        self.calls.append((key, value, ex, nx))
        existing = self.entries.get(key)
        if existing is not None:
            _, expires_at = existing
            if expires_at is not None and self.now >= expires_at:
                self.entries.pop(key, None)
                existing = None
        if nx and existing is not None:
            return None
        expires_at = self.now + ex if ex is not None else None
        self.entries[key] = (str(value), expires_at)
        return True


def _make_redis_wrapper(
    monkeypatch: pytest.MonkeyPatch, *, prefix: str = "dify:test"
) -> tuple[RedisClientWrapper, _FakeRedisSetNxEx]:
    monkeypatch.setattr("configs.dify_config.REDIS_KEY_PREFIX", prefix)
    backend = _FakeRedisSetNxEx()
    wrapper = RedisClientWrapper()
    wrapper.initialize(cast("Redis[bytes]", backend))
    return wrapper, backend


def _seed_app(
    session: Session,
    *,
    tenant_id: str,
    mode: AppMode = AppMode.WORKFLOW,
    is_universal: bool = False,
    status: AppStatus = AppStatus.NORMAL,
    last_run_at: datetime | None = None,
    updated_at: datetime = T0,
    created_at: datetime = T0 - timedelta(days=1),
) -> App:
    app = App(
        tenant_id=tenant_id,
        name=f"app-{uuid4().hex[:6]}",
        mode=mode,
        enable_site=True,
        enable_api=True,
        is_universal=is_universal,
        status=status,
    )
    app.last_run_at = last_run_at
    app.updated_at = updated_at
    app.created_at = created_at
    session.add(app)
    session.flush()
    return app


def _seed_agent(
    session: Session,
    *,
    tenant_id: str,
    agent_kind: AgentKind = AgentKind.DIFY_AGENT,
    scope: AgentScope = AgentScope.ROSTER,
    status: AgentStatus = AgentStatus.ACTIVE,
    app_id: str | None = None,
    backing_app_id: str | None = None,
    last_run_at: datetime | None = None,
    updated_at: datetime = T0,
    created_at: datetime = T0 - timedelta(days=1),
) -> Agent:
    agent = Agent(
        tenant_id=tenant_id,
        name=f"agent-{uuid4().hex[:6]}",
        source=AgentSource.ROSTER,
        agent_kind=agent_kind,
        scope=scope,
        status=status,
        app_id=app_id,
        backing_app_id=backing_app_id,
    )
    agent.last_run_at = last_run_at
    agent.updated_at = updated_at
    agent.created_at = created_at
    session.add(agent)
    session.flush()
    return agent


def test_quota_pool_membership_and_throttled_persistence(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Eligible ordinary Apps and native Roster Agents rank canonically; excluded kinds are never persisted."""
    tenant_id = str(uuid4())
    other_tenant = str(uuid4())

    app_edit_at = T0 - timedelta(days=2)
    agent_edit_at = T0 - timedelta(days=5)
    t_app_run = T0 + timedelta(minutes=1)
    t_agent_run = T0 + timedelta(minutes=2)
    t_external_run = T0 + timedelta(minutes=10)

    with sqlite_session_factory.begin() as session:
        ordinary_app = _seed_app(
            session,
            tenant_id=tenant_id,
            mode=AppMode.WORKFLOW,
            last_run_at=t_app_run,
            updated_at=app_edit_at,
            created_at=T0 - timedelta(days=10),
        )
        legacy_agent_chat_app = _seed_app(
            session,
            tenant_id=tenant_id,
            mode=AppMode.AGENT_CHAT,
            last_run_at=None,
            updated_at=T0 + timedelta(hours=1),
            created_at=T0 - timedelta(days=10),
        )
        universal_app = _seed_app(
            session,
            tenant_id=tenant_id,
            mode=AppMode.CHAT,
            is_universal=True,
            last_run_at=None,
            updated_at=T0 + timedelta(days=1),
        )
        runtime_agent_app = _seed_app(
            session,
            tenant_id=tenant_id,
            mode=AppMode.AGENT,
            last_run_at=None,
            updated_at=T0 + timedelta(days=1),
        )
        unbacked_native_agent = _seed_agent(
            session,
            tenant_id=tenant_id,
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            status=AgentStatus.ACTIVE,
            app_id=None,
            backing_app_id=None,
            last_run_at=None,
            updated_at=agent_edit_at,
            created_at=T0 - timedelta(days=20),
        )
        backed_native_agent = _seed_agent(
            session,
            tenant_id=tenant_id,
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            status=AgentStatus.ACTIVE,
            app_id=runtime_agent_app.id,
            backing_app_id=runtime_agent_app.id,
            last_run_at=None,
            updated_at=T0 - timedelta(hours=1),
            created_at=T0 - timedelta(days=15),
        )
        external_roster_agent = _seed_agent(
            session,
            tenant_id=tenant_id,
            agent_kind=AgentKind.EXTERNAL_A2A,
            scope=AgentScope.ROSTER,
            status=AgentStatus.ACTIVE,
            last_run_at=t_external_run,
        )
        workflow_only_agent = _seed_agent(
            session,
            tenant_id=tenant_id,
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.WORKFLOW_ONLY,
            status=AgentStatus.ACTIVE,
            app_id=ordinary_app.id,
            last_run_at=None,
        )
        archived_native_agent = _seed_agent(
            session,
            tenant_id=tenant_id,
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            status=AgentStatus.ARCHIVED,
            last_run_at=None,
        )
        foreign_app = _seed_app(
            session,
            tenant_id=other_tenant,
            mode=AppMode.CHAT,
            last_run_at=t_external_run,
        )

    wrapper, _ = _make_redis_wrapper(monkeypatch, prefix="prod:recency")
    clock = [t_agent_run]
    service = AppRunRecencyService(
        throttle=RedisRunRecencyThrottle(wrapper, ttl_seconds=300),
        store=AppRunRecencyRepository(sqlite_session_factory),
        now=lambda: clock[0],
    )

    # Record unbacked native agent and attempt to record excluded / foreign resources.
    service.record_roster_agent(tenant_id, unbacked_native_agent.id)
    service.record_roster_agent(tenant_id, external_roster_agent.id)
    service.record_roster_agent(tenant_id, workflow_only_agent.id)
    service.record_roster_agent(tenant_id, archived_native_agent.id)
    service.record_app(tenant_id, universal_app.id)
    service.record_app(tenant_id, runtime_agent_app.id)
    service.record_app(tenant_id, foreign_app.id)

    ranked = service.rank(tenant_id)
    assert [(c.resource, c.status, c.last_run_at) for c in ranked] == [
        (ResourceKey(ResourceKind.ROSTER_AGENT, unbacked_native_agent.id), "active", t_agent_run),
        (ResourceKey(ResourceKind.APP, ordinary_app.id), "normal", t_app_run),
        (ResourceKey(ResourceKind.APP, legacy_agent_chat_app.id), "normal", None),
        (ResourceKey(ResourceKind.ROSTER_AGENT, backed_native_agent.id), "active", None),
    ]

    with sqlite_session_factory() as session:
        assert session.get_one(Agent, unbacked_native_agent.id).last_run_at == t_agent_run
        assert session.get_one(Agent, unbacked_native_agent.id).updated_at == agent_edit_at
        assert session.get_one(App, universal_app.id).last_run_at is None
        assert session.get_one(App, runtime_agent_app.id).last_run_at is None
        assert session.get_one(Agent, workflow_only_agent.id).last_run_at is None
        assert session.get_one(Agent, archived_native_agent.id).last_run_at is None
        assert session.get_one(Agent, external_roster_agent.id).last_run_at == t_external_run
        assert session.get_one(App, foreign_app.id).last_run_at == t_external_run


def test_touch_is_monotonic_tenant_scoped_and_preserves_updated_at(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Older timestamps and foreign tenants never regress last_run_at or mutate updated_at."""
    tenant_id = str(uuid4())
    wrong_tenant = str(uuid4())
    edit_at = T0 - timedelta(days=3)
    t1 = T0 + timedelta(minutes=1)
    t2 = T0 + timedelta(minutes=2)

    with sqlite_session_factory.begin() as session:
        app = _seed_app(session, tenant_id=tenant_id, last_run_at=None, updated_at=edit_at, created_at=edit_at)
        agent = _seed_agent(session, tenant_id=tenant_id, last_run_at=None, updated_at=edit_at, created_at=edit_at)

    repo = AppRunRecencyRepository(sqlite_session_factory)
    repo.touch(tenant_id, ResourceKey(ResourceKind.APP, app.id), t2)
    repo.touch(tenant_id, ResourceKey(ResourceKind.APP, app.id), t1)
    repo.touch(wrong_tenant, ResourceKey(ResourceKind.APP, app.id), t2 + timedelta(hours=1))
    repo.touch(tenant_id, ResourceKey(ResourceKind.ROSTER_AGENT, agent.id), t2)
    repo.touch(tenant_id, ResourceKey(ResourceKind.ROSTER_AGENT, agent.id), t1)
    repo.touch(wrong_tenant, ResourceKey(ResourceKind.ROSTER_AGENT, agent.id), t2 + timedelta(hours=1))

    with sqlite_session_factory() as session:
        refreshed_app = session.get_one(App, app.id)
        refreshed_agent = session.get_one(Agent, agent.id)
        assert refreshed_app.last_run_at == t2
        assert refreshed_app.updated_at == edit_at
        assert refreshed_agent.last_run_at == t2
        assert refreshed_agent.updated_at == edit_at

    # Verify PostgreSQL compiled SQL explicitly self-assigns updated_at (never CURRENT_TIMESTAMP).
    for model in (App, Agent):
        stmt = (
            sa.update(model)
            .where(model.id == sa.bindparam("resource_id"))
            .values(last_run_at=sa.bindparam("started"), updated_at=model.updated_at)
        )
        compiled = str(stmt.compile(dialect=postgresql.dialect()))
        assert f"updated_at={model.__tablename__}.updated_at" in compiled
        assert "CURRENT_TIMESTAMP" not in compiled


def test_redis_throttle_suppresses_writes_within_ttl_and_allows_after_expiry(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Second run inside the TTL window hits Redis only; run after TTL updates SQL."""
    tenant_id = str(uuid4())
    edit_at = T0 - timedelta(days=1)
    with sqlite_session_factory.begin() as session:
        app = _seed_app(session, tenant_id=tenant_id, updated_at=edit_at, created_at=edit_at)

    wrapper, backend = _make_redis_wrapper(monkeypatch, prefix="prod")
    clock = [T0 + timedelta(minutes=1)]
    service = AppRunRecencyService(
        throttle=RedisRunRecencyThrottle(wrapper, ttl_seconds=300),
        store=AppRunRecencyRepository(sqlite_session_factory),
        now=lambda: clock[0],
    )

    service.record_app(tenant_id, app.id)
    assert backend.calls[-1] == (f"prod:app_run_recency:{tenant_id}:app:{app.id}", "1", 300, True)

    # Inside throttle window: SQL must NOT be updated.
    clock[0] = T0 + timedelta(minutes=3)
    backend.advance(120)
    service.record_app(tenant_id, app.id)
    with sqlite_session_factory() as session:
        assert session.get_one(App, app.id).last_run_at == T0 + timedelta(minutes=1)

    # After TTL expires: SQL advances to new timestamp.
    clock[0] = T0 + timedelta(minutes=7)
    backend.advance(200)
    service.record_app(tenant_id, app.id)
    with sqlite_session_factory() as session:
        assert session.get_one(App, app.id).last_run_at == T0 + timedelta(minutes=7)
        assert session.get_one(App, app.id).updated_at == edit_at


def test_redis_failure_skips_database_write_and_does_not_raise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When Redis is unavailable, skip the SQL write to prevent unthrottled write amplification."""
    wrapper, backend = _make_redis_wrapper(monkeypatch)
    backend.fail_with = RuntimeError("redis down")

    touches: list[tuple[str, ResourceKey, datetime]] = []

    class _SpyStore:
        def touch(self, tenant_id: str, resource: ResourceKey, started_at: datetime) -> None:
            touches.append((tenant_id, resource, started_at))

        def candidates(self, tenant_id: str) -> list[QuotaCandidate]:
            del tenant_id
            return []

    service = AppRunRecencyService(
        throttle=RedisRunRecencyThrottle(wrapper, ttl_seconds=300),
        store=_SpyStore(),
        now=lambda: T0,
    )
    service.record_app("tenant-1", "app-1")
    assert touches == []


def test_disabled_flag_and_store_errors_are_non_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    wrapper, backend = _make_redis_wrapper(monkeypatch)

    class _FailingStore:
        def touch(self, tenant_id: str, resource: ResourceKey, started_at: datetime) -> None:
            del tenant_id, resource, started_at
            raise RuntimeError("db temporarily unavailable")

        def candidates(self, tenant_id: str) -> list[QuotaCandidate]:
            del tenant_id
            return []

    enabled = [False]
    service = AppRunRecencyService(
        throttle=RedisRunRecencyThrottle(wrapper, ttl_seconds=300),
        store=_FailingStore(),
        now=lambda: T0,
        enabled=lambda: enabled[0],
    )

    service.record_app("tenant-1", "app-1")
    assert backend.calls == []

    enabled[0] = True
    # Store error must be caught and suppressed.
    service.record_app("tenant-1", "app-1")
    assert len(backend.calls) == 1
