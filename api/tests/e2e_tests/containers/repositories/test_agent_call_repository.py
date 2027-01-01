"""CI-collected PostgreSQL coverage for durable Calls and competing continuations.

The standalone probe retains its process-restart proof. These tests reuse its
scenarios with thread-owned engines and Sessions so pytest-cov measures both
contenders while PostgreSQL still arbitrates genuine concurrent transactions.
Only the policy port is a fixture; repository methods and database locks are real.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from models.account import Tenant
from models.external_agent import ExternalAgentConnectionRevision, ExternalAgentHead
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.external_agents.runtime_repository import ExternalRuntimeRepository
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
    DispatchPermit,
    MessageKind,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    Target,
    TargetKind,
    TerminalResult,
)
from services.agent_calls.external_contracts import ExternalCallSnapshot, ExternalCallState
from services.agent_calls.scheduling import DispatchLimits
from services.agent_calls.service import AgentCallService
from services.external_agents.runtime_contracts import RuntimeSettings
from tests.e2e_tests.agent_calls import durable_postgres_probe as probe
from tests.helpers.db_containers import skip_on_mysql

pytestmark = skip_on_mysql(
    "PostgreSQL-only coverage: the call_engine fixture asserts the postgresql dialect and the "
    "thread workers rely on PostgreSQL connection options and lock semantics"
)


@pytest.fixture
def call_engine(db_session_with_containers: Session) -> Engine:
    """Use the existing short-lived PostgreSQL and its per-test table cleanup."""
    engine = db_session_with_containers.get_bind()
    assert isinstance(engine, Engine)
    assert engine.dialect.name == "postgresql"
    return engine


def _thread_worker(
    engine: Engine,
    mode: str,
    name: str,
    scope: ParentScope,
    payload: object,
    barrier: threading.Barrier | None = None,
) -> dict[str, object]:
    """Open an independent connection pool and repository Session in this thread."""
    owned = create_engine(
        engine.url,
        pool_size=1,
        max_overflow=0,
        connect_args={"application_name": name, "options": "-c statement_timeout=30000 -c lock_timeout=25000"},
    )
    try:
        return {
            **probe.worker_result(owned, mode, scope, payload, barrier=barrier),
            "thread_id": threading.get_ident(),
        }
    finally:
        owned.dispose()


def _thread_contention(
    engine: Engine,
    scopes: tuple[ParentScope, ParentScope],
    payloads: tuple[object, object],
    name: str,
    *,
    context_id: str | None = None,
    modes: tuple[str, str] = ("admit", "admit"),
) -> dict[str, object]:
    """Release the mutex only after PostgreSQL reports both real lock waiters."""
    barrier = threading.Barrier(2, timeout=20)
    blocker = engine.connect()
    transaction = blocker.begin()
    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            if context_id is None:
                assert scopes[0] == scopes[1]
                blocker.execute(
                    text("SELECT id FROM agent_call_parent_runs WHERE id=:id FOR UPDATE"),
                    {"id": scopes[0].parent_run_id},
                ).one()
            else:
                blocker.execute(
                    text("SELECT id FROM agent_call_contexts WHERE id=:id FOR UPDATE"), {"id": context_id}
                ).one()
            futures = [
                pool.submit(_thread_worker, engine, mode, f"{name}-{index}", scope, payload, barrier)
                for index, (scope, payload, mode) in enumerate(zip(scopes, payloads, modes, strict=True))
            ]
            blocked: list[int] = []
            deadline = time.monotonic() + 20
            while len(blocked) < 2 and time.monotonic() < deadline:
                with engine.connect() as observer:
                    blocked = list(
                        observer.execute(
                            text(
                                "SELECT pid FROM pg_stat_activity WHERE datname=current_database() "
                                "AND application_name IN (:left,:right) AND wait_event_type='Lock'"
                            ),
                            {"left": f"{name}-0", "right": f"{name}-1"},
                        ).scalars()
                    )
                if len(blocked) < 2:
                    time.sleep(0.01)
            assert len(blocked) == 2, "Both independent PostgreSQL transactions must wait on the real mutex"
            transaction.commit()
            observed = [future.result(timeout=20) for future in futures]
            assert len({item["thread_id"] for item in observed}) == 2
            assert len({item["backend_pid"] for item in observed}) == 2
            assert {item["backend_pid"] for item in observed} == set(blocked)
            return {
                "workers": observed,
                "blocked_backend_pids": sorted(blocked),
                "real_lock_contention": True,
                "held_mutex": "context" if context_id is not None else "parent",
            }
        finally:
            if transaction.is_active:
                transaction.rollback()
            blocker.close()


@pytest.mark.parametrize("surface", list(ParentSurface))
def test_persisted_call_transitions_and_real_concurrent_owners(call_engine: Engine, surface: ParentSurface) -> None:
    """Measure all shared admission/delivery scenarios with independent transaction owners."""

    def independent_reader(scope: ParentScope, call_id: str, name: str) -> dict[str, object]:
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(_thread_worker, call_engine, "read", name, scope, call_id).result(timeout=20)

    report = probe.run_surface(
        call_engine,
        surface,
        probe.uid().replace("-", ""),
        contend_fn=_thread_contention,
        cold_reader_fn=independent_reader,
    )

    assert report["surface"] == surface.value
    assert len(report["checks"]) == 23
    for key in ("dedup_race", "continuation_race", "terminal_feed_race"):
        assert report[key]["real_lock_contention"]
        assert len(report[key]["blocked_backend_pids"]) == 2


def test_queued_stop_keeps_exact_feed_replay_without_dispatch(call_engine: Engine) -> None:
    """Stop intent before dispatch persists Not executed and retains committed feed receipts."""
    api = probe.service(call_engine)
    scope = probe.scope_for(ParentSurface.AGENT_APP)
    api.register_parent(ParentRegistration(scope, datetime.now(UTC) + timedelta(minutes=5)))
    request = AdmissionRequest(probe.uid(), Target(TargetKind.DIFY, probe.uid()), None)
    receipt = api.admit(scope, request)
    first = api.append_supplement(scope, receipt.call_id, "Feed", {"value": 1})
    second = api.append_supplement(scope, receipt.call_id, "feed", {"value": 2})
    assert (first.sequence, second.sequence) == (1, 2)

    assert api.request_stop(scope, receipt.call_id) == (receipt.call_id,)
    stopped = api.get_call(scope, receipt.call_id)
    assert stopped.status == CallStatus.NOT_EXECUTED
    assert stopped.execution_ref is None
    assert stopped.stop_requested_at is not None
    assert stopped.stop_confirmed_at is None
    assert api.dispatch(scope, receipt.call_id) is None
    api.close_parent(scope)

    assert api.admit(scope, request) == receipt
    assert api.append_supplement(scope, receipt.call_id, "Feed", {"value": 1}) == first
    assert api.request_stop(scope, receipt.call_id) == ()
    assert api.list_messages(scope, receipt.call_id) == (first, second)
    with call_engine.connect() as connection:
        assert (
            connection.scalar(
                text("SELECT active_call_id FROM agent_call_contexts WHERE id=:context"),
                {"context": receipt.context_id},
            )
            is None
        )
        assert (
            connection.scalar(text("SELECT dispatch_token FROM agent_calls WHERE id=:call"), {"call": receipt.call_id})
            is None
        )


def test_stop_unconfirmed_retains_claim_until_authoritative_reconciliation(call_engine: Engine) -> None:
    """A lost cancel receipt retains the context; a stopped terminal releases it without late wake."""
    api = probe.service(call_engine)
    scope = probe.scope_for(ParentSurface.WORKFLOW)
    api.register_parent(ParentRegistration(scope, datetime.now(UTC) + timedelta(minutes=5)))
    receipt = api.admit(scope, AdmissionRequest(probe.uid(), Target(TargetKind.DIFY, probe.uid()), "input"))
    permit = api.dispatch(scope, receipt.call_id)
    assert permit is not None
    api.record_started(scope, receipt.call_id, permit.dispatch_token, "execution-1")
    api.record_uncertain(scope, receipt.call_id, permit.dispatch_token, "receipt_lost")
    assert api.request_stop(scope, receipt.call_id) == (receipt.call_id,)
    api.record_uncertain(scope, receipt.call_id, permit.dispatch_token, "cancel_receipt_lost")
    uncertain = api.get_call(scope, receipt.call_id)
    assert uncertain.status == CallStatus.STOP_UNCONFIRMED
    assert uncertain.stop_confirmed_at is None
    assert uncertain.terminal_at is None
    with call_engine.connect() as connection:
        assert (
            str(
                connection.scalar(
                    text("SELECT active_call_id FROM agent_call_contexts WHERE id=:context"),
                    {"context": receipt.context_id},
                )
            )
            == receipt.call_id
        )

    api.close_parent(scope)
    terminal = TerminalResult("terminal-stopped", CallStatus.STOPPED, None)
    api.finish_call(scope, receipt.call_id, permit.dispatch_token, terminal)
    api.finish_call(scope, receipt.call_id, permit.dispatch_token, terminal)
    reconciled = api.get_call(scope, receipt.call_id)
    assert reconciled.status == CallStatus.STOPPED
    assert reconciled.stop_confirmed_at is not None
    assert reconciled.terminal_at is not None
    with call_engine.connect() as connection:
        assert (
            connection.scalar(
                text("SELECT active_call_id FROM agent_call_contexts WHERE id=:context"),
                {"context": receipt.context_id},
            )
            is None
        )
    late = api.append_child_message(
        scope, receipt.call_id, permit.dispatch_token, "late-progress", MessageKind.NEEDS_INPUT, {"question": "late"}
    )
    assert api.list_messages(scope, receipt.call_id) == (late,)
    assert api.offer_result(scope, receipt.call_id) is None


@pytest.mark.parametrize("uncertain", [None, CallStatus.OUTCOME_UNKNOWN, CallStatus.STOP_UNCONFIRMED])
# spec: agent-v2-conversation-runtime/release-capacity-on-uncertain-outcomes
def test_workspace_fifo_and_single_permit_with_independent_postgres_workers(
    call_engine: Engine, uncertain: CallStatus | None
) -> None:
    """The shared workspace row orders real transactions across different Parent owners."""
    sessions = sessionmaker(bind=call_engine)
    with sessions.begin() as session:
        tenant = Tenant(name="Agent Call capacity probe")
        session.add(tenant)
        session.flush()
        tenant_id = tenant.id

    def service(engine: Engine) -> AgentCallService:
        return AgentCallService(
            SqlAlchemyAgentCallRepository(
                sessionmaker(bind=engine), dispatch_limits=lambda _: DispatchLimits(1, frozenset(TargetKind))
            ),
            probe.Policy(),
        )

    api = service(call_engine)
    if uncertain is not None:
        # Two independent App workers will compete for the Workflow's newly released slot.
        owner = replace(probe.scope_for(ParentSurface.WORKFLOW), tenant_id=tenant_id)
        api.register_parent(ParentRegistration(owner, datetime.now(UTC) + timedelta(minutes=5)))
        lost = api.admit(owner, AdmissionRequest(probe.uid(), Target(TargetKind.EXTERNAL, probe.uid()), "task"))
        permit = api.dispatch(owner, lost.call_id)
        assert permit is not None
        if uncertain == CallStatus.STOP_UNCONFIRMED:
            api.request_stop(owner, lost.call_id)
        api.record_uncertain(owner, lost.call_id, permit.dispatch_token, "receipt_lost")
        assert api.get_call(owner, lost.call_id).status == uncertain
        assert api.dispatch(owner, lost.call_id) is None

    scopes = [
        replace(probe.scope_for(ParentSurface.AGENT_APP), tenant_id=tenant_id),
        replace(probe.scope_for(ParentSurface.AGENT_APP), tenant_id=tenant_id),
    ]
    receipts = []
    for index, scope in enumerate(scopes):
        api.register_parent(ParentRegistration(scope, datetime.now(UTC) + timedelta(minutes=5)))
        receipts.append(api.admit(scope, AdmissionRequest(str(index), Target(TargetKind.DIFY, probe.uid()), None)))
    worker_names = [f"agent-call-capacity-{tenant_id[:8]}-{index}" for index in range(2)]
    barrier = threading.Barrier(2, timeout=20)

    def compete(index: int) -> DispatchPermit | None:
        owned = create_engine(
            call_engine.url,
            pool_size=1,
            max_overflow=0,
            connect_args={"application_name": worker_names[index], "options": "-c lock_timeout=25000"},
        )
        try:
            barrier.wait()
            return service(owned).dispatch(scopes[index], receipts[index].call_id)
        finally:
            owned.dispose()

    with ThreadPoolExecutor(max_workers=2) as pool, call_engine.connect() as blocker, blocker.begin() as transaction:
        blocker.execute(text("SELECT id FROM tenants WHERE id=:id FOR UPDATE"), {"id": tenant_id}).one()
        futures = [pool.submit(compete, index) for index in (1, 0)]
        blocked = 0
        wait_until = time.monotonic() + 15
        while blocked != 2 and time.monotonic() < wait_until:
            with call_engine.connect() as observer:
                blocked = observer.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
                        "AND application_name IN (:left,:right) AND wait_event_type='Lock'"
                    ),
                    {"left": worker_names[0], "right": worker_names[1]},
                ).scalar_one()
            if blocked != 2:
                time.sleep(0.01)
        assert blocked == 2
        transaction.commit()
        late, first = (future.result(timeout=20) for future in futures)

    assert first is not None
    assert first.call_id == receipts[0].call_id
    assert late is None
    assert api.get_call(scopes[1], receipts[1].call_id).status == CallStatus.QUEUED
    api.finish_call(scopes[0], first.call_id, first.dispatch_token, TerminalResult("done", CallStatus.SUCCEEDED))
    assert api.dispatch(scopes[1], receipts[1].call_id) is not None


@pytest.mark.parametrize("surface", list(ParentSurface))
def test_external_continuation_preserves_invocation_on_postgres(call_engine: Engine, surface: ParentSurface) -> None:
    """Regress the PostgreSQL dispatch edge where a generic execution reference is not a UUID column."""
    scope = probe.scope_for(surface)
    policy = probe.Policy()
    policy.snapshot = probe.uid()
    asset = Target(TargetKind.EXTERNAL, probe.uid())
    sessions = sessionmaker(bind=call_engine)
    with sessions.begin() as session:
        session.add(
            ExternalAgentConnectionRevision(
                id=policy.snapshot,
                tenant_id=scope.tenant_id,
                agent_id=asset.id,
                endpoint="https://peer.example.invalid",
                interface_url="https://peer.example.invalid/a2a",
                auth_type="none",
                credential_ciphertext=None,
                agent_card={},
                capabilities={},
                fingerprint="fixture",
                auth_check="passed_for_read_endpoint",
                created_by=scope.principal_id,
                verified_at=datetime.now(UTC).replace(tzinfo=None),
            )
        )
        session.add(
            ExternalAgentHead(
                agent_id=asset.id, tenant_id=scope.tenant_id, active_connection_revision_id=policy.snapshot
            )
        )
    calls = probe.service(call_engine, policy)
    runtime = ExternalRuntimeRepository(sessions, RuntimeSettings())
    calls.register_parent(ParentRegistration(scope, datetime.now(UTC) + timedelta(minutes=5)))

    first = calls.admit(scope, AdmissionRequest(probe.uid(), asset, "first")).call_id
    first_permit = calls.dispatch(scope, first)
    assert first_permit is not None
    first_attempt = calls.get_dispatch(scope, first, first_permit.dispatch_token)
    started = runtime.begin_agent_call(first_attempt, ({"text": "first"},), now=datetime.now(UTC))
    assert started is not None
    result = runtime.save_agent_call_observation(
        first_attempt,
        started,
        ExternalCallSnapshot(
            first, ExternalCallState.SUCCEEDED, "original-task", "retained-context", execution_state="completed"
        ),
        now=datetime.now(UTC),
    )
    calls.record_external_started(scope, first, first_permit.dispatch_token, result.invocation_id)
    calls.finish_call(scope, first, first_permit.dispatch_token, TerminalResult("complete", CallStatus.SUCCEEDED))

    continuation = calls.admit(scope, AdmissionRequest(probe.uid(), asset, "continue", previous_call_id=first))
    permit = calls.dispatch(scope, continuation.call_id)
    assert permit is not None
    attempt = calls.get_dispatch(scope, continuation.call_id, permit.dispatch_token)
    following = runtime.begin_agent_call(attempt, ({"text": "continue"},), now=datetime.now(UTC))

    assert following is not None
    assert following.invocation.id == continuation.call_id
    assert following.invocation.id != first
    assert following.invocation.carried_context_id == result.context_id
    assert following.observation.task_id is None
    remembered = runtime.read_agent_call(scope, first)
    assert remembered is not None
    assert remembered.observation == result
