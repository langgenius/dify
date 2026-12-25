"""Standalone service/repository acceptance on a newly migrated disposable PostgreSQL.

This is not a Console or runtime-dispatch acceptance test. The policy port is an
explicit fixture; application orchestration, repository transactions, row locks,
constraints, fences and durable rows are real. DATABASE_URL stays in the process
environment. No table is created by this script and no existing database is reset.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import queue
import time
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import sessionmaker

from services.agent_calls.contracts import (
    AdmissionDeniedError,
    AdmissionRequest,
    CallNotFoundError,
    CallStatus,
    ContextBusyError,
    IdempotencyConflictError,
    InvalidAgentCallError,
    InvalidCallStateError,
    MessageKind,
    ParentCallConfig,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
    TerminalResult,
)
from services.agent_calls.service import AgentCallService


def uid() -> str:
    """Return a new synthetic owner or operation identity."""
    return str(uuid4())


def database_engine(application_name: str) -> Engine:
    """Refuse shared databases and create a fresh process-local PostgreSQL owner."""
    raw = os.environ["DATABASE_URL"]
    url = make_url(raw)
    assert os.environ.get("DIFY_3084_DISPOSABLE") == "1", "Disposable fixture opt-in is required"
    assert url.get_backend_name() == "postgresql", "This probe requires actual PostgreSQL"
    assert (url.database or "").startswith("agent_call_3084_"), "Refusing a shared or historical database"
    assert url.host in {"127.0.0.1", "localhost", "postgres"}
    return create_engine(raw, pool_size=2, max_overflow=0, connect_args={"application_name": application_name})


class Policy:
    """Test-owned authority decisions; no claim of production ACL integration."""

    def __init__(self) -> None:
        self.allowed = True
        self.dispatch_allowed = True
        self.snapshot = "probe-snapshot-v7"
        self.override_pinned = False

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        """Resolve the requested pinned snapshot unless this case intentionally changes it."""
        current = scope.parent_run_id if request.target.kind == TargetKind.TEMPORARY else self.snapshot
        snapshot = self.snapshot if self.override_pinned else pinned_snapshot_id or current
        return PolicyDecision(self.allowed, snapshot_id=snapshot, reason=None if self.allowed else "probe_denied")

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        """Resolve the current release for fresh work and keep the authorized continuation pin."""
        _ = scope
        return PolicyDecision(
            self.dispatch_allowed,
            snapshot_id=queued.pinned_snapshot_id or self.snapshot,
            reason=None if self.dispatch_allowed else "probe_access_revoked",
        )


def service(engine: Engine, policy: Policy | None = None) -> AgentCallService:
    """Bind real repository transactions to an independently owned engine."""
    from repositories.agent_calls import SqlAlchemyAgentCallRepository

    return AgentCallService(
        SqlAlchemyAgentCallRepository(session_factory=sessionmaker(bind=engine)), policy or Policy()
    )


def scope_for(surface: ParentSurface) -> ParentScope:
    """Construct one entirely synthetic, valid Parent execution scope."""
    parent_run, root_run = uid(), uid()
    return ParentScope(
        tenant_id=uid(),
        app_id=uid(),
        root_run_id=parent_run if surface == ParentSurface.AGENT_APP else root_run,
        parent_run_id=parent_run,
        parent_agent_id=uid(),
        principal_kind=PrincipalKind.END_USER if surface == ParentSurface.AGENT_APP else PrincipalKind.ACCOUNT,
        principal_id=uid(),
        surface=surface,
        conversation_id=uid() if surface == ParentSurface.AGENT_APP else None,
        workflow_run_id=root_run if surface == ParentSurface.WORKFLOW else None,
        parent_node_execution_id=uid() if surface == ParentSurface.WORKFLOW else None,
    )


def row_counts(engine: Engine) -> dict[str, int]:
    """Read bounded counts without retaining inputs, outputs or credentials."""
    with engine.connect() as connection:
        return {
            table: connection.scalar(text(f"SELECT count(*) FROM {table}"))
            for table in ["agent_calls", "agent_call_contexts", "agent_call_messages"]
        }


def expect(error_type: type[Exception], action: Any) -> None:
    """Require one specific typed failure; never emit exception messages."""
    try:
        action()
    except error_type:
        return
    raise AssertionError(f"Expected {error_type.__name__}")


def worker_result(engine: Engine, mode: str, scope: ParentScope, payload: Any, *, barrier: Any = None) -> dict:
    """Run the same repository operation in a supplied independent worker engine.

    Both process and CI thread drivers prepare their own engine/session owner.
    A supplied barrier releases only after the backend connection is ready; the
    caller owns engine disposal and any transport of the observed result.
    """
    api = service(engine)
    with engine.connect() as connection:
        backend_pid = connection.scalar(text("SELECT pg_backend_pid()"))
    if barrier is not None:
        barrier.wait(timeout=20)
    if mode == "admit":
        try:
            value = api.admit(scope, payload)
            observed = {"kind": "admitted", "call_id": value.call_id, "context_id": value.context_id}
        except ContextBusyError:
            observed = {"kind": "busy"}
    elif mode == "finish":
        api.finish_call(scope, payload["call_id"], payload["dispatch_token"], payload["terminal"])
        observed = {"kind": "finished", "call_id": payload["call_id"]}
    elif mode == "supplement":
        try:
            value = api.append_supplement(scope, payload["call_id"], "racing-feed", {"material": "racing"})
            observed = {"kind": "fed", "sequence": value.sequence}
        except InvalidCallStateError:
            observed = {"kind": "closed"}
    else:
        value = api.get_call(scope, payload)
        offered = api.offer_result(scope, payload)
        observed = {
            "kind": "read",
            "call_id": value.call_id,
            "status": value.status.value,
            "offered": value.delivery_offered_at is not None,
            "consumed": value.delivery_consumed_at is not None,
            "offer_token": offered.delivery_token if offered else None,
            "output_data": value.output_data,
        }
    return {"os_pid": os.getpid(), "backend_pid": backend_pid, "parent_run_id": scope.parent_run_id, **observed}


def worker(mode: str, name: str, scope: ParentScope, payload: Any, barrier: Any, result: Any) -> None:
    """Create all database state locally in a spawn-created worker process."""
    engine = database_engine(name)
    try:
        result.put(worker_result(engine, mode, scope, payload, barrier=barrier))
    except Exception as error:
        result.put({"os_pid": os.getpid(), "error_type": type(error).__name__})
    finally:
        engine.dispose()


def contend(
    engine: Engine,
    scopes: tuple[ParentScope, ParentScope],
    payloads: tuple[Any, Any],
    name: str,
    *,
    context_id: str | None = None,
    modes: tuple[str, str] = ("admit", "admit"),
) -> dict:
    """Prove two OS processes wait on a real PostgreSQL Parent or Context row.

    A shared Context blocker permits distinct App Parent runs to contend without
    being serialized by the same Parent mutex. Their engines are never shared.
    """
    context = multiprocessing.get_context("spawn")
    barrier, results = context.Barrier(2, timeout=20), context.Queue()
    processes = [
        context.Process(target=worker, args=(mode, f"{name}-{index}", scope, payload, barrier, results))
        for index, (scope, payload, mode) in enumerate(zip(scopes, payloads, modes, strict=True))
    ]
    blocker = engine.connect()
    transaction = blocker.begin()
    blocked = []
    try:
        if context_id is not None:
            blocker.execute(
                text("SELECT id FROM agent_call_contexts WHERE id=:context FOR UPDATE"), {"context": context_id}
            ).one()
        else:
            assert scopes[0] == scopes[1]
            blocker.execute(
                text("SELECT id FROM agent_call_parent_runs WHERE id=:parent FOR UPDATE"),
                {"parent": scopes[0].parent_run_id},
            ).one()
        for process in processes:
            process.start()
        deadline = time.monotonic() + 20
        while len(blocked) < 2 and time.monotonic() < deadline:
            with engine.connect() as observer:
                blocked = list(
                    observer.execute(
                        text(
                            "SELECT pid FROM pg_stat_activity WHERE datname=current_database() "
                            "AND application_name LIKE :prefix AND wait_event_type='Lock'"
                        ),
                        {"prefix": name + "-%"},
                    ).scalars()
                )
            if len(blocked) < 2:
                time.sleep(0.02)
        assert len(blocked) == 2, "Two independent PostgreSQL lock waits were not observed"
        transaction.commit()
        observed = [results.get(timeout=20) for _ in processes]
        for process in processes:
            process.join(timeout=20)
        assert all(not process.is_alive() for process in processes)
        assert len({item["os_pid"] for item in observed}) == 2
        assert len({item["backend_pid"] for item in observed}) == 2
        assert all("error_type" not in item for item in observed), observed
        return {
            "workers": observed,
            "blocked_backend_pids": sorted(blocked),
            "real_lock_contention": True,
            "held_mutex": "context" if context_id is not None else "parent",
        }
    except queue.Empty as error:
        raise TimeoutError("A task-owned contention worker returned no result") from error
    finally:
        if transaction.is_active:
            transaction.rollback()
        blocker.close()
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
        results.close()


def cold_reader(scope: ParentScope, call_id: str, name: str) -> dict:
    """Read persisted state from a fresh process with no inherited repository cache."""
    context = multiprocessing.get_context("spawn")
    results = context.Queue()
    process = context.Process(target=worker, args=("read", name, scope, call_id, None, results))
    try:
        process.start()
        observed = results.get(timeout=20)
        process.join(timeout=20)
        assert not process.is_alive()
        assert "error_type" not in observed, observed
        return observed
    finally:
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
        results.close()


def run_scope_tree(engine: Engine, surface: ParentSurface) -> dict:
    """Prove actual registered Parent ownership and descendant-only cancellation."""
    api = service(engine)
    owner = scope_for(surface)
    deadline = datetime.now(UTC) + timedelta(minutes=10)
    api.register_parent(ParentRegistration(owner, deadline))
    b_agent, b_run, d_agent, d_run = uid(), uid(), uid(), uid()
    b_call = api.admit(owner, AdmissionRequest(uid(), Target(TargetKind.DIFY, b_agent), {"task": "branch B"}))
    d_call = api.admit(owner, AdmissionRequest(uid(), Target(TargetKind.DIFY, d_agent), {"task": "branch D"}))
    b_permit, d_permit = api.dispatch(owner, b_call.call_id), api.dispatch(owner, d_call.call_id)
    assert b_permit is not None
    assert d_permit is not None
    api.record_started(owner, b_call.call_id, b_permit.dispatch_token, b_run)
    api.record_started(owner, d_call.call_id, d_permit.dispatch_token, d_run)
    b_scope = replace(owner, parent_run_id=b_run, parent_agent_id=b_agent, parent_call_id=b_call.call_id)
    d_scope = replace(owner, parent_run_id=d_run, parent_agent_id=d_agent, parent_call_id=d_call.call_id)
    api.register_parent(ParentRegistration(b_scope, deadline))
    expect(
        InvalidAgentCallError, lambda: api.register_parent(ParentRegistration(d_scope, deadline + timedelta(seconds=1)))
    )
    api.register_parent(ParentRegistration(d_scope, deadline))
    c_call = api.admit(b_scope, AdmissionRequest(uid(), Target(TargetKind.DIFY, uid()), {"task": "branch C"}))
    c_permit = api.dispatch(b_scope, c_call.call_id)
    assert c_permit is not None
    api.record_started(b_scope, c_call.call_id, c_permit.dispatch_token, uid())
    unrelated = replace(
        scope_for(surface),
        tenant_id=owner.tenant_id,
        principal_kind=owner.principal_kind,
        principal_id=owner.principal_id,
    )
    api.register_parent(ParentRegistration(unrelated, deadline))
    original_view = api.get_call(b_scope, c_call.call_id)
    original_messages = api.list_messages(b_scope, c_call.call_id)
    before = row_counts(engine)
    for stranger in [unrelated, d_scope]:
        expect(CallNotFoundError, lambda current=stranger: api.get_call(current, c_call.call_id))
        expect(CallNotFoundError, lambda current=stranger: api.list_messages(current, c_call.call_id))
        expect(CallNotFoundError, lambda current=stranger: api.offer_result(current, c_call.call_id))
        expect(
            CallNotFoundError,
            lambda current=stranger: api.append_supplement(
                current, c_call.call_id, "foreign-feed", {"material": "must not write"}
            ),
        )
        expect(CallNotFoundError, lambda current=stranger: api.request_stop(current, c_call.call_id))
    assert api.get_call(b_scope, c_call.call_id) == original_view
    assert api.list_messages(b_scope, c_call.call_id) == original_messages
    assert row_counts(engine) == before
    affected = set(api.request_stop(owner, b_call.call_id))
    assert b_call.call_id in affected
    assert c_call.call_id in affected
    assert d_call.call_id not in affected
    assert api.get_call(owner, b_call.call_id).stop_requested_at is not None
    assert api.get_call(b_scope, c_call.call_id).stop_requested_at is not None
    assert api.get_call(owner, d_call.call_id).stop_requested_at is None
    api.close_parent(owner)
    api.finish_call(
        owner,
        d_call.call_id,
        d_permit.dispatch_token,
        TerminalResult("late-authoritative", CallStatus.SUCCEEDED, {"retained": True}),
    )
    late = api.get_call(owner, d_call.call_id)
    assert late.status == CallStatus.SUCCEEDED
    assert late.output_data == {"retained": True}
    assert late.parent_closed_at is not None
    assert api.offer_result(owner, d_call.call_id) is None
    with engine.connect() as connection:
        deadlines = list(
            connection.execute(
                text("SELECT deadline_at FROM agent_call_parent_runs WHERE id IN (:a,:b,:d)"),
                {"a": owner.parent_run_id, "b": b_run, "d": d_run},
            ).scalars()
        )
    assert len(deadlines) == 3
    assert all(value <= deadline.replace(tzinfo=None) for value in deadlines)
    return {
        "parent_run_id": owner.parent_run_id,
        "branch_b_call_id": b_call.call_id,
        "child_c_call_id": c_call.call_id,
        "independent_d_call_id": d_call.call_id,
        "registered_unrelated_parent": unrelated.parent_run_id,
        "registered_same_root_sibling": d_run,
        "denied_operations_per_stranger": ["get", "messages", "offer", "supplement", "stop"],
        "cancelled_branch_call_ids": sorted(affected),
        "late_terminal_retained_without_offer": True,
        "inherited_deadline_not_extended": True,
    }


def run_surface(
    engine: Engine,
    surface: ParentSurface,
    run_id: str,
    *,
    contend_fn: Callable[..., dict] = contend,
    cold_reader_fn: Callable[[ParentScope, str, str], dict] = cold_reader,
) -> dict:
    """Share unchanged assertions between explicit concurrency drivers.

    CLI acceptance defaults to independent OS processes and true cold readers.
    CI may supply independent thread/engine drivers to measure production-code
    coverage; that driver must describe its own narrower execution boundary.
    """
    scope = scope_for(surface)
    policy = Policy()
    api = service(engine, policy)
    configuration_id = uid()
    config = ParentCallConfig(
        configuration_id,
        frozenset(),
        True,
        temporary_configuration=TemporaryCallConfiguration(
            configuration_id, "snapshot", {"fixture": "durable-lifecycle-only"}
        ),
    )
    api.register_parent(ParentRegistration(scope, datetime.now(UTC) + timedelta(minutes=20), config))
    request = AdmissionRequest(uid(), Target(TargetKind.DIFY, uid()), {"task": "synthetic durable proof"})
    before = row_counts(engine)
    policy.allowed = False
    expect(AdmissionDeniedError, lambda: api.admit(scope, request))
    assert row_counts(engine) == before
    policy.allowed = True
    dedup = contend_fn(engine, (scope, scope), (request, request), f"d3084-{run_id[:8]}-{surface.value}-dedup")
    ids = {item["call_id"] for item in dedup["workers"]}
    assert len(ids) == 1
    call_id = next(iter(ids))
    assert api.admit(scope, request).call_id == call_id
    expect(IdempotencyConflictError, lambda: api.admit(scope, replace(request, input_data={"task": "changed"})))
    assert row_counts(engine)["agent_calls"] == before["agent_calls"] + 1
    for foreign in [
        replace(scope, tenant_id=uid()),
        replace(scope, principal_id=uid()),
        replace(scope, parent_run_id=uid()),
    ]:
        expect(CallNotFoundError, lambda owner=foreign: api.get_call(owner, call_id))

    permit = api.dispatch(scope, call_id)
    assert permit is not None
    assert permit.snapshot_id == policy.snapshot
    assert api.dispatch(scope, call_id) is None
    expect(InvalidCallStateError, lambda: api.record_started(scope, call_id, uid(), "foreign-token"))
    api.record_started(scope, call_id, permit.dispatch_token, "synthetic-execution")
    first = api.append_child_message(
        scope, call_id, permit.dispatch_token, "progress-1", MessageKind.PROGRESS, {"step": 1}
    )
    assert (
        api.append_child_message(scope, call_id, permit.dispatch_token, "progress-1", MessageKind.PROGRESS, {"step": 1})
        == first
    )
    api.append_supplement(scope, call_id, "supplement-1", {"material": "synthetic"})
    expect(
        IdempotencyConflictError, lambda: api.append_supplement(scope, call_id, "supplement-1", {"material": "changed"})
    )
    messages = api.list_messages(scope, call_id)
    assert len(messages) == 2
    assert [item.sequence for item in messages] == sorted({item.sequence for item in messages})
    assert api.get_call(scope, call_id).input_data == request.input_data
    terminal = TerminalResult("terminal-1", CallStatus.SUCCEEDED, {"result": "synthetic success"})
    api.finish_call(scope, call_id, permit.dispatch_token, terminal)
    api.finish_call(scope, call_id, permit.dispatch_token, terminal)
    offered = api.offer_result(scope, call_id)
    assert offered is not None
    assert api.get_call(scope, call_id).delivery_consumed_at is None
    fresh = cold_reader_fn(scope, call_id, f"d3084-{run_id[:8]}-cold-before-ack")
    assert fresh["call_id"] == call_id
    assert fresh["offered"]
    assert fresh["offer_token"] is None
    assert fresh["output_data"] == terminal.output_data
    assert not fresh["consumed"]
    expect(InvalidCallStateError, lambda: api.ack_result(scope, call_id, uid(), "checkpoint-1"))
    api.ack_result(scope, call_id, offered.delivery_token, "checkpoint-1")
    consumed_at = api.get_call(scope, call_id).delivery_consumed_at
    assert consumed_at is not None
    api.ack_result(scope, call_id, offered.delivery_token, "checkpoint-1")
    assert api.get_call(scope, call_id).delivery_consumed_at == consumed_at
    after_ack = cold_reader_fn(scope, call_id, f"d3084-{run_id[:8]}-cold-after-ack")
    assert after_ack["consumed"]
    assert after_ack["status"] == CallStatus.SUCCEEDED.value

    prior = api.get_call(scope, call_id)
    with engine.connect() as connection:
        previous_generation = connection.scalar(
            text("SELECT generation FROM agent_call_contexts WHERE id=:context"), {"context": prior.context_id}
        )
    continuation_a = AdmissionRequest(uid(), request.target, {"task": "continuation a"}, previous_call_id=call_id)
    continuation_b = replace(continuation_a, idempotency_key=uid(), input_data={"task": "continuation b"})
    if surface == ParentSurface.AGENT_APP:
        run_a, run_b = uid(), uid()
        continuation_scopes = (
            replace(scope, parent_run_id=run_a, root_run_id=run_a),
            replace(scope, parent_run_id=run_b, root_run_id=run_b),
        )
        for owner in continuation_scopes:
            api.register_parent(ParentRegistration(owner, datetime.now(UTC) + timedelta(minutes=20)))
    else:
        continuation_scopes = (scope, scope)
    competition = contend_fn(
        engine,
        continuation_scopes,
        (continuation_a, continuation_b),
        f"d3084-{run_id[:8]}-{surface.value}-context",
        context_id=prior.context_id,
    )
    assert sorted(item["kind"] for item in competition["workers"]) == ["admitted", "busy"]
    winner = next(item for item in competition["workers"] if item["kind"] == "admitted")
    winner_scope = next(owner for owner in continuation_scopes if owner.parent_run_id == winner["parent_run_id"])
    continued = api.get_call(winner_scope, winner["call_id"])
    assert continued.context_id == prior.context_id
    assert continued.previous_call_id == call_id
    with engine.connect() as connection:
        active = connection.execute(
            text("SELECT active_call_id,generation FROM agent_call_contexts WHERE id=:context"),
            {"context": continued.context_id},
        ).one()
    assert str(active.active_call_id) == continued.call_id
    assert active.generation == previous_generation + 1
    api.finish_call(scope, call_id, permit.dispatch_token, terminal)
    with engine.connect() as connection:
        assert (
            str(
                connection.scalar(
                    text("SELECT active_call_id FROM agent_call_contexts WHERE id=:context"),
                    {"context": continued.context_id},
                )
            )
            == continued.call_id
        )
    assert api.get_call(scope, call_id).output_data == terminal.output_data

    rejected = api.admit(scope, AdmissionRequest(uid(), Target(TargetKind.DIFY, uid()), {"task": "revoke at dispatch"}))
    policy.dispatch_allowed = False
    assert api.dispatch(scope, rejected.call_id) is None
    denied_view = api.get_call(scope, rejected.call_id)
    assert denied_view.status == CallStatus.NOT_EXECUTED
    assert denied_view.terminal_reason == "probe_access_revoked"
    policy.dispatch_allowed = True
    changed = api.admit(scope, AdmissionRequest(uid(), Target(TargetKind.DIFY, uid()), {"task": "version changed"}))
    policy.snapshot = "probe-snapshot-v8"
    changed_permit = api.dispatch(scope, changed.call_id)
    assert changed_permit is not None
    assert changed_permit.snapshot_id == "probe-snapshot-v8"
    api.record_started(scope, changed.call_id, changed_permit.dispatch_token, "new-version-execution")
    api.finish_call(scope, changed.call_id, changed_permit.dispatch_token, TerminalResult(uid(), CallStatus.SUCCEEDED))

    policy.snapshot = "probe-snapshot-v7"
    racing = api.admit(scope, AdmissionRequest(uid(), Target(TargetKind.DIFY, uid()), {"task": "terminal/feed race"}))
    racing_permit = api.dispatch(scope, racing.call_id)
    assert racing_permit is not None
    api.record_started(scope, racing.call_id, racing_permit.dispatch_token, "racing-execution")
    terminal_feed = contend_fn(
        engine,
        (scope, scope),
        (
            {
                "call_id": racing.call_id,
                "dispatch_token": racing_permit.dispatch_token,
                "terminal": TerminalResult("racing-terminal", CallStatus.SUCCEEDED, {"done": True}),
            },
            {"call_id": racing.call_id},
        ),
        f"d3084-{run_id[:8]}-{surface.value}-terminal-feed",
        modes=("finish", "supplement"),
    )
    kinds = {item["kind"] for item in terminal_feed["workers"]}
    assert "finished" in kinds
    assert ("fed" in kinds) != ("closed" in kinds)
    assert api.get_call(scope, racing.call_id).status == CallStatus.SUCCEEDED
    assert len(api.list_messages(scope, racing.call_id)) == (1 if "fed" in kinds else 0)

    from models.external_agent import ExternalAgentInvocation

    external_policy = Policy()
    external_policy.snapshot = uid()
    external_api = service(engine, external_policy)
    external = external_api.admit(
        scope, AdmissionRequest(uid(), Target(TargetKind.EXTERNAL, uid()), {"task": "external ref"})
    )
    assert external.context_id is not None
    external_permit = external_api.dispatch(scope, external.call_id)
    assert external_permit is not None
    invocation_ref = external.call_id
    with sessionmaker(bind=engine).begin() as session:
        session.add(
            ExternalAgentInvocation(
                id=invocation_ref,
                tenant_id=scope.tenant_id,
                agent_id=external_permit.target.id,
                origin="agent_call",
                request_key=invocation_ref,
                execution_key=invocation_ref,
                initiator_id=scope.principal_id,
                app_id=scope.app_id,
                binding_epoch=external.context_id,
                connection_revision_id=external_permit.snapshot_id,
                remote_state="completed",
                runtime_snapshot={"scope": {"actor_role": scope.principal_kind.value}},
            )
        )
    api.record_external_started(scope, external.call_id, external_permit.dispatch_token, invocation_ref)
    assert api.get_call(scope, external.call_id).execution_ref == invocation_ref
    api.finish_call(
        scope,
        external.call_id,
        external_permit.dispatch_token,
        TerminalResult("external-terminal", CallStatus.SUCCEEDED, {"done": True}),
    )
    temporary = api.admit(
        scope, AdmissionRequest(uid(), Target(TargetKind.TEMPORARY, uid()), {"task": "temporary context"})
    )
    assert temporary.context_id is not None
    assert temporary.context_id != prior.context_id
    temporary_permit = api.dispatch(scope, temporary.call_id)
    assert temporary_permit is not None
    api.record_started(scope, temporary.call_id, temporary_permit.dispatch_token, "temporary-execution")
    api.finish_call(
        scope,
        temporary.call_id,
        temporary_permit.dispatch_token,
        TerminalResult("temporary-terminal", CallStatus.SUCCEEDED, {"done": True}),
    )
    uncertain_request = AdmissionRequest(uid(), Target(TargetKind.DIFY, uid()), {"task": "unknown execution"})
    uncertain = api.admit(scope, uncertain_request)
    uncertain_permit = api.dispatch(scope, uncertain.call_id)
    assert uncertain_permit is not None
    api.record_started(scope, uncertain.call_id, uncertain_permit.dispatch_token, "uncertain-execution")
    api.record_uncertain(scope, uncertain.call_id, uncertain_permit.dispatch_token, "probe_receipt_lost")
    assert api.get_call(scope, uncertain.call_id).status == CallStatus.OUTCOME_UNKNOWN
    assert api.admit(scope, uncertain_request).call_id == uncertain.call_id
    assert api.dispatch(scope, uncertain.call_id) is None
    expect(
        InvalidCallStateError,
        lambda: api.admit(
            scope,
            AdmissionRequest(
                uid(),
                uncertain_request.target,
                {"task": "must not continue uncertain"},
                previous_call_id=uncertain.call_id,
            ),
        ),
    )
    with engine.connect() as connection:
        active_unknown = connection.scalar(
            text("SELECT active_call_id FROM agent_call_contexts WHERE id=:context"), {"context": uncertain.context_id}
        )
    assert str(active_unknown) == uncertain.call_id
    return {
        "surface": surface.value,
        "scope": asdict(scope),
        "initial_call_id": call_id,
        "continued_call_id": continued.call_id,
        "context_id": continued.context_id,
        "dedup_race": dedup,
        "continuation_race": competition,
        "terminal_feed_race": terminal_feed,
        "external_call_id": external.call_id,
        "temporary_call_id": temporary.call_id,
        "uncertain_call_id": uncertain.call_id,
        "owner_tree": run_scope_tree(engine, surface),
        "cold_reader_before_ack": {key: value for key, value in fresh.items() if key != "offer_token"},
        "cold_reader_after_ack": {key: value for key, value in after_ack.items() if key != "offer_token"},
        "checks": [
            "denial_zero_new_rows",
            "concurrent_key_dedup",
            "fingerprint_conflict",
            "owner_scope_fence",
            "single_dispatch_permit",
            "dispatch_token_fence",
            "ordered_idempotent_messages",
            "immutable_input",
            "terminal_replay",
            "offer_distinct_from_ack",
            "restart_before_and_after_ack",
            "competing_continuation_single_winner",
            "old_terminal_cannot_release_new_context_claim",
            "dispatch_revocation_not_executed",
            "dispatch_snapshot_mismatch_not_executed",
            "parallel_finish_feed_has_one_valid_serial_history",
            "external_no_fabricated_context_and_persisted_invocation_ref",
            "temporary_owns_separate_native_context",
            "uncertain_preserves_claim_without_dispatch_or_continuation",
            "registered_unrelated_and_same_root_sibling_cannot_read_feed_or_stop",
            "owned_descendant_cancellation_preserves_independent_branch",
            "closed_parent_retains_late_terminal_without_offer",
            "descendant_deadline_cannot_extend_ancestor_deadline",
        ],
    }


def main() -> None:
    """Run both surfaces after independently applied migrations and save a safe receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-sha", required=True)
    args = parser.parse_args()
    run_id = uid().replace("-", "")
    report: dict[str, Any] = {
        "run_id": run_id,
        "source_sha": args.source_sha,
        "scope": "AgentCallService and actual PostgreSQL repository; fixture policy",
        "surfaces": [],
        "started_at": datetime.now(UTC).isoformat(),
    }
    engine = database_engine(f"d3084-{run_id[:8]}-main")
    try:
        with engine.connect() as connection:
            report["alembic_revision"] = connection.scalar(text("SELECT version_num FROM alembic_version"))
            report["postgres_version"] = connection.scalar(text("SHOW server_version"))
        assert row_counts(engine) == {"agent_calls": 0, "agent_call_contexts": 0, "agent_call_messages": 0}
        for surface in [ParentSurface.AGENT_APP, ParentSurface.WORKFLOW]:
            report["surfaces"].append(run_surface(engine, surface, run_id))
        report["final_counts"] = row_counts(engine)
        report["result"] = "passed"
    except Exception as error:
        report["result"] = "failed"
        report["error_type"] = type(error).__name__
        raise
    finally:
        engine.dispose()
        report["finished_at"] = datetime.now(UTC).isoformat()
        args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
