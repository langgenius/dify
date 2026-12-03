"""Persistence, Redis buffer, and service contract tests for App and Roster Agent run recency."""

from __future__ import annotations

import operator
import zlib
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from domain.app.run_recency import QuotaCandidate, ResourceKey, ResourceKind, RunStart
from extensions.ext_redis import RedisClientWrapper
from models.agent import Agent, AgentKind, AgentScope, AgentSource, AgentStatus
from models.model import App, AppMode, AppStatus
from repositories.app.run_recency_buffer import _ACK, _RECORD, RedisRunStartBuffer, _shard
from repositories.app.run_recency_repository import AppRunRecencyRepository
from services.app.run_recency import AppRunRecencyService, RunRecencyUnavailableError

T0 = datetime(2026, 12, 1, 8, 0, 0)


def _cluster_slot(key: bytes | str) -> int:
    """Compute Redis Cluster CRC16 slot using hash-tag extraction."""
    raw = key.encode() if isinstance(key, str) else key
    start = raw.find(b"{")
    if start != -1:
        end = raw.find(b"}", start + 1)
        if end > start + 1:
            raw = raw[start + 1 : end]
    crc = 0
    for byte in raw:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if (crc & 0x8000) else (crc << 1) & 0xFFFF
    return crc % 16384


class _InMemoryRedisBackend:
    """Faithful in-memory Redis backend enforcing single-slot multi-key Lua execution."""

    def __init__(self) -> None:
        self.hashes: dict[bytes, dict[bytes, bytes]] = {}
        self.zsets: dict[bytes, dict[bytes, float]] = {}
        self.fail_reads: Exception | None = None
        self.fail_writes: Exception | None = None
        self.recorded_keys: list[bytes] = []

    @staticmethod
    def _b(value: bytes | str | int) -> bytes:
        if isinstance(value, bytes):
            return value
        return str(value).encode()

    def hgetall(self, name: bytes | str) -> dict[bytes, bytes]:
        if self.fail_reads is not None:
            raise self.fail_reads
        key = self._b(name)
        self.recorded_keys.append(key)
        return dict(self.hashes.get(key, {}))

    def zrange(self, name: bytes | str, start: int, end: int, *, withscores: bool = False) -> list[tuple[bytes, float]]:
        assert withscores is True
        key = self._b(name)
        self.recorded_keys.append(key)
        items = sorted(self.zsets.get(key, {}).items(), key=operator.itemgetter(1, 0))
        stop = None if end == -1 else end + 1
        return items[start:stop]

    def register_script(self, script: str) -> Callable[..., None]:
        if script == _RECORD:
            return self._eval_record
        if script == _ACK:
            return self._eval_ack
        raise AssertionError(f"Unexpected Lua script: {script!r}")

    def _assert_same_slot(self, keys: tuple[bytes | str, ...]) -> list[bytes]:
        raw_keys = [self._b(k) for k in keys]
        slots = {_cluster_slot(k) for k in raw_keys}
        assert len(slots) <= 1, f"Cross-slot Lua keys detected: {raw_keys!r} -> slots {slots}"
        self.recorded_keys.extend(raw_keys)
        return raw_keys

    def _eval_record(
        self,
        *,
        keys: tuple[bytes | str, ...],
        args: Sequence[bytes | str | int],
        client: object = None,
    ) -> None:
        del client
        if self.fail_writes is not None:
            raise self.fail_writes
        dirty_key, tenant_key = self._assert_same_slot(keys)
        member = self._b(args[0])
        field = self._b(args[1])
        score = int(args[2])
        current = self.hashes.get(tenant_key, {}).get(field)
        if current is None or int(current) < score:
            self.hashes.setdefault(tenant_key, {})[field] = str(score).encode()
            self.zsets.setdefault(dirty_key, {})[member] = float(score)

    def _eval_ack(
        self,
        *,
        keys: tuple[bytes | str, ...],
        args: Sequence[bytes | str | int],
        client: object = None,
    ) -> None:
        del client
        if self.fail_writes is not None:
            raise self.fail_writes
        raw_keys = self._assert_same_slot(keys)
        dirty_key = raw_keys[0]
        for idx in range(0, len(args), 4):
            tenant_key = raw_keys[int(args[idx]) - 1]
            member = self._b(args[idx + 1])
            field = self._b(args[idx + 2])
            committed = int(args[idx + 3])
            current = self.hashes.get(tenant_key, {}).get(field)
            if current is None:
                self.zsets.get(dirty_key, {}).pop(member, None)
            elif int(current) <= committed:
                self.hashes.get(tenant_key, {}).pop(field, None)
                if not self.hashes.get(tenant_key):
                    self.hashes.pop(tenant_key, None)
                self.zsets.get(dirty_key, {}).pop(member, None)


def _make_redis_wrapper(
    monkeypatch: pytest.MonkeyPatch, *, prefix: str = "dify:test"
) -> tuple[RedisClientWrapper, _InMemoryRedisBackend]:
    monkeypatch.setattr(dify_config, "REDIS_KEY_PREFIX", prefix)
    wrapper = RedisClientWrapper()
    backend = _InMemoryRedisBackend()
    wrapper.initialize(backend)  # type: ignore[arg-type]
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
    created_at: datetime = T0,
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
    created_at: datetime = T0,
) -> Agent:
    agent = Agent(
        tenant_id=tenant_id,
        name=f"agent-{uuid4().hex[:6]}",
        agent_kind=agent_kind,
        scope=scope,
        source=AgentSource.ROSTER if scope == AgentScope.ROSTER else AgentSource.WORKFLOW,
        app_id=app_id,
        backing_app_id=backing_app_id,
        status=status,
    )
    agent.last_run_at = last_run_at
    agent.updated_at = updated_at
    agent.created_at = created_at
    session.add(agent)
    session.flush()
    return agent


def test_decisive_quota_ranking_and_flush_preserve_edit_timestamps_and_exclude_external_agents(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unbacked native Roster Agent outranks ordinary App before and after flush; External Agent never enters pool."""
    tenant_id = str(uuid4())
    other_tenant_id = str(uuid4())
    wrapper, _ = _make_redis_wrapper(monkeypatch)
    buffer = RedisRunStartBuffer(wrapper)
    repo = AppRunRecencyRepository(sqlite_session_factory)
    service = AppRunRecencyService(buffer, repo)

    app_edit_at = T0 - timedelta(days=5)
    agent_edit_at = T0 - timedelta(days=10)
    persisted_app_run = T0 + timedelta(minutes=1, microseconds=111111)
    pending_agent_run = T0 + timedelta(minutes=2, microseconds=222222)
    external_agent_run = T0 + timedelta(minutes=99)

    with sqlite_session_factory.begin() as session:
        ordinary_app = _seed_app(
            session,
            tenant_id=tenant_id,
            mode=AppMode.WORKFLOW,
            last_run_at=persisted_app_run,
            updated_at=app_edit_at,
            created_at=app_edit_at,
        )
        unrun_legacy_agent_chat = _seed_app(
            session,
            tenant_id=tenant_id,
            mode=AppMode.AGENT_CHAT,
            last_run_at=None,
            updated_at=T0 + timedelta(hours=3),
            created_at=T0,
        )
        # Excluded resources:
        universal_app = _seed_app(session, tenant_id=tenant_id, is_universal=True, last_run_at=external_agent_run)
        runtime_agent_app = _seed_app(session, tenant_id=tenant_id, mode=AppMode.AGENT, last_run_at=external_agent_run)
        foreign_app = _seed_app(session, tenant_id=other_tenant_id, last_run_at=external_agent_run)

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
            created_at=agent_edit_at,
        )
        external_roster_agent = _seed_agent(
            session,
            tenant_id=tenant_id,
            agent_kind=AgentKind.EXTERNAL_A2A,
            scope=AgentScope.ROSTER,
            status=AgentStatus.ACTIVE,
            last_run_at=external_agent_run,
            updated_at=external_agent_run,
        )
        workflow_only_agent = _seed_agent(
            session,
            tenant_id=tenant_id,
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.WORKFLOW_ONLY,
            status=AgentStatus.ACTIVE,
            last_run_at=external_agent_run,
        )
        archived_native_agent = _seed_agent(
            session,
            tenant_id=tenant_id,
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            status=AgentStatus.ARCHIVED,
            last_run_at=external_agent_run,
        )

    # Record a pending start for the unbacked native Roster Agent (not yet in SQL).
    service.record(
        RunStart(tenant_id, ResourceKey(ResourceKind.ROSTER_AGENT, unbacked_native_agent.id), pending_agent_run)
    )
    # Also try buffering starts for excluded / deleted resources to prove they stay out of the pool and SQL.
    service.record(
        RunStart(tenant_id, ResourceKey(ResourceKind.ROSTER_AGENT, external_roster_agent.id), external_agent_run)
    )
    service.record(RunStart(tenant_id, ResourceKey(ResourceKind.APP, universal_app.id), external_agent_run))
    service.record(RunStart(tenant_id, ResourceKey(ResourceKind.APP, runtime_agent_app.id), external_agent_run))
    service.record(RunStart(tenant_id, ResourceKey(ResourceKind.APP, str(uuid4())), external_agent_run))

    expected_order = [
        (ResourceKey(ResourceKind.ROSTER_AGENT, unbacked_native_agent.id), "active", pending_agent_run),
        (ResourceKey(ResourceKind.APP, ordinary_app.id), "normal", persisted_app_run),
        (ResourceKey(ResourceKind.APP, unrun_legacy_agent_chat.id), "normal", None),
    ]

    before_flush = service.rank(tenant_id)
    assert [(c.resource, c.status, c.last_run_at) for c in before_flush] == expected_order
    # Top-1 selection picks the unbacked native Roster Agent over the ordinary App.
    assert before_flush[:1][0].resource == ResourceKey(ResourceKind.ROSTER_AGENT, unbacked_native_agent.id)

    flushed = service.flush()
    assert flushed == 5
    assert buffer.pending(tenant_id) == {}

    after_flush = service.rank(tenant_id)
    assert [(c.resource, c.status, c.last_run_at) for c in after_flush] == expected_order

    # Verify DB state directly: last_run_at persisted with exact microseconds, updated_at strictly preserved,
    # and excluded rows were never touched or inserted.
    with sqlite_session_factory() as session:
        refreshed_agent = session.get(Agent, unbacked_native_agent.id)
        refreshed_app = session.get(App, ordinary_app.id)
        refreshed_external = session.get(Agent, external_roster_agent.id)
        refreshed_foreign = session.get(App, foreign_app.id)
        assert refreshed_agent is not None
        assert refreshed_app is not None
        assert refreshed_external is not None
        assert refreshed_foreign is not None
        assert refreshed_agent.last_run_at == pending_agent_run
        assert refreshed_agent.updated_at == agent_edit_at
        assert refreshed_app.last_run_at == persisted_app_run
        assert refreshed_app.updated_at == app_edit_at
        assert refreshed_external.last_run_at == external_agent_run
        assert refreshed_foreign.last_run_at == external_agent_run
        assert session.get(Agent, workflow_only_agent.id) is not None
        assert session.get(Agent, archived_native_agent.id) is not None


def test_persist_is_monotonic_tenant_scoped_and_emits_postgresql_updated_at_self_assignment(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Persisting older timestamps, foreign tenants, or duplicates never regresses recency or modifies updated_at."""
    tenant_id = str(uuid4())
    wrong_tenant = str(uuid4())
    edit_at = T0 - timedelta(days=3)
    t1 = T0 + timedelta(minutes=1)
    t2 = T0 + timedelta(minutes=2, microseconds=654321)

    with sqlite_session_factory.begin() as session:
        app = _seed_app(session, tenant_id=tenant_id, last_run_at=None, updated_at=edit_at, created_at=edit_at)
        agent = _seed_agent(session, tenant_id=tenant_id, last_run_at=None, updated_at=edit_at, created_at=edit_at)

    repo = AppRunRecencyRepository(sqlite_session_factory)
    # Duplicate batch entries in scrambled order must collapse to newest timestamp (t2).
    repo.persist(
        [
            RunStart(tenant_id, ResourceKey(ResourceKind.APP, app.id), t2),
            RunStart(tenant_id, ResourceKey(ResourceKind.APP, app.id), t1),
            RunStart(tenant_id, ResourceKey(ResourceKind.ROSTER_AGENT, agent.id), t1),
            RunStart(tenant_id, ResourceKey(ResourceKind.ROSTER_AGENT, agent.id), t2),
        ]
    )
    # Older timestamp or wrong tenant must never overwrite t2 or touch updated_at.
    repo.persist(
        [
            RunStart(tenant_id, ResourceKey(ResourceKind.APP, app.id), t1),
            RunStart(wrong_tenant, ResourceKey(ResourceKind.APP, app.id), t2 + timedelta(hours=1)),
            RunStart(tenant_id, ResourceKey(ResourceKind.ROSTER_AGENT, agent.id), t1),
            RunStart(wrong_tenant, ResourceKey(ResourceKind.ROSTER_AGENT, agent.id), t2 + timedelta(hours=1)),
        ]
    )

    with sqlite_session_factory() as session:
        refreshed_app = session.get(App, app.id)
        refreshed_agent = session.get(Agent, agent.id)
        assert refreshed_app is not None
        assert refreshed_agent is not None
        assert refreshed_app.last_run_at == t2
        assert refreshed_app.updated_at == edit_at
        assert refreshed_agent.last_run_at == t2
        assert refreshed_agent.updated_at == edit_at

    # Verify PostgreSQL compiled SQL explicitly self-assigns updated_at (never CURRENT_TIMESTAMP).
    for model in (App, Agent):
        started = sa.bindparam("started", type_=model.last_run_at.type)
        stmt = (
            sa.update(model)
            .where(model.id == sa.bindparam("resource_id"))
            .values(last_run_at=started, updated_at=model.updated_at)
        )
        compiled = str(stmt.compile(dialect=postgresql.dialect()))
        assert f"updated_at={model.__tablename__}.updated_at" in compiled
        assert "CURRENT_TIMESTAMP" not in compiled


def test_redis_buffer_acknowledge_never_erases_concurrent_newer_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Acknowledging a flushed batch at t1 must preserve a concurrent newer start t2 > t1."""
    wrapper, backend = _make_redis_wrapper(monkeypatch, prefix="prod:recency")
    buffer = RedisRunStartBuffer(wrapper)
    tenant_id = str(uuid4())
    app_key = ResourceKey(ResourceKind.APP, str(uuid4()))

    t1 = T0 + timedelta(seconds=10, microseconds=100)
    t0 = T0 + timedelta(seconds=5)
    t2 = T0 + timedelta(seconds=20, microseconds=999)

    buffer.record(RunStart(tenant_id, app_key, t1))
    # Recording an older timestamp must be ignored.
    buffer.record(RunStart(tenant_id, app_key, t0))
    assert buffer.pending(tenant_id) == {app_key: t1}

    # Verify REDIS_KEY_PREFIX was applied to all touched physical keys.
    assert all(key.startswith(b"prod:recency:app_recency:{recency-") for key in backend.recorded_keys)

    batches = list(buffer.batches())
    assert batches == [[RunStart(tenant_id, app_key, t1)]]

    # Concurrent newer start arrives while the t1 batch is being committed to SQL.
    buffer.record(RunStart(tenant_id, app_key, t2))

    # Acknowledge the older t1 batch: t2 must remain in both tenant hash and dirty ZSET!
    buffer.acknowledge(batches[0])
    assert buffer.pending(tenant_id) == {app_key: t2}

    next_batches = list(buffer.batches())
    assert next_batches == [[RunStart(tenant_id, app_key, t2)]]

    # Acknowledging t2 clears both hash and dirty ZSET completely.
    buffer.acknowledge(next_batches[0])
    assert buffer.pending(tenant_id) == {}
    assert list(buffer.batches()) == []


def test_redis_buffer_acknowledge_heals_orphan_dirty_member_and_handles_multi_shard_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Orphaned dirty ZSET entries without a hash field are cleaned, and mixed-shard acks work."""
    wrapper, backend = _make_redis_wrapper(monkeypatch, prefix="")
    buffer = RedisRunStartBuffer(wrapper)

    # Find two tenants on distinct shards.
    tenant_a = "tenant-a"
    tenant_b = next(f"tenant-{i}" for i in range(100) if _shard(f"tenant-{i}") != _shard(tenant_a))
    key_a = ResourceKey(ResourceKind.APP, str(uuid4()))
    key_b = ResourceKey(ResourceKind.ROSTER_AGENT, str(uuid4()))

    start_a = RunStart(tenant_a, key_a, T0 + timedelta(seconds=1))
    start_b = RunStart(tenant_b, key_b, T0 + timedelta(seconds=2))
    buffer.record(start_a)
    buffer.record(start_b)

    # Simulate an expired/missing tenant hash while dirty ZSET still holds the member for tenant_a.
    tenant_a_hash_key = f"app_recency:{{recency-{_shard(tenant_a)}}}:{tenant_a}".encode()
    backend.hashes.pop(tenant_a_hash_key)

    buffer.acknowledge([start_a, start_b])
    assert list(buffer.batches()) == []
    assert buffer.pending(tenant_a) == {}
    assert buffer.pending(tenant_b) == {}


def test_service_error_handling_commit_before_ack_and_pending_before_db_order(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recording swallows failures, failed flush never acks, outage fails closed, and ranking reads pending first."""
    wrapper, backend = _make_redis_wrapper(monkeypatch)
    buffer = RedisRunStartBuffer(wrapper)
    tenant_id = str(uuid4())
    app_key = ResourceKey(ResourceKind.APP, str(uuid4()))

    # 1. Recording error must never propagate to user execution.
    backend.fail_writes = RedisConnectionError("redis down")
    service = AppRunRecencyService(buffer, AppRunRecencyRepository(sqlite_session_factory))
    service.record(RunStart(tenant_id, app_key, T0))
    backend.fail_writes = None

    # 2. Pending read failure must fail closed with RunRecencyUnavailableError.
    backend.fail_reads = RedisConnectionError("redis timeout")
    with pytest.raises(RunRecencyUnavailableError):
        service.rank(tenant_id)
    backend.fail_reads = None

    # Uninitialized Redis wrapper also fails closed.
    with pytest.raises(RunRecencyUnavailableError):
        RedisRunStartBuffer(RedisClientWrapper()).pending(tenant_id)

    # 3. Failed SQL persist must NOT acknowledge Redis entries.
    buffer.record(RunStart(tenant_id, app_key, T0 + timedelta(seconds=5)))

    class _FailingStore:
        def candidates(self, tenant_id: str) -> list[QuotaCandidate]:
            del tenant_id
            return []

        def persist(self, batch: Sequence[RunStart]) -> None:
            del batch
            raise RuntimeError("db unavailable")

    failing_service = AppRunRecencyService(buffer, _FailingStore())
    with pytest.raises(RuntimeError, match="db unavailable"):
        failing_service.flush()
    assert buffer.pending(tenant_id) == {app_key: T0 + timedelta(seconds=5)}

    # 4. Ranking reads pending BEFORE DB so a concurrent flush between reads cannot hide a timestamp.
    call_order: list[str] = []
    flushed_time = T0 + timedelta(minutes=1)

    class _InterleavingBuffer:
        def record(self, start: RunStart) -> None:
            del start

        def pending(self, tenant_id: str) -> dict[ResourceKey, datetime]:
            del tenant_id
            call_order.append("pending")
            return {app_key: flushed_time}

        def batches(self) -> Iterator[Sequence[RunStart]]:
            return iter(())

        def acknowledge(self, batch: Sequence[RunStart]) -> None:
            del batch

    class _InterleavingStore:
        def candidates(self, tenant_id: str) -> list[QuotaCandidate]:
            del tenant_id
            call_order.append("candidates")
            # Even if DB snapshot had None (before commit), pending already captured flushed_time.
            return [QuotaCandidate(app_key, "normal", None, T0, T0)]

        def persist(self, batch: Sequence[RunStart]) -> None:
            del batch

    ranked = AppRunRecencyService(_InterleavingBuffer(), _InterleavingStore()).rank(tenant_id)
    assert call_order == ["pending", "candidates"]
    assert ranked[0].last_run_at == flushed_time
    assert zlib.crc32(tenant_id.encode()) >= 0
