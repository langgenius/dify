"""Temporary configuration pins use private immutable runtime captures and existing continuation fences."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from models.agent_call import AgentCall, AgentCallContext, AgentCallParentRun
from repositories.agent_calls.logs import SQLAlchemyAgentCallLogs
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from services.agent_calls.contracts import (
    AdmissionDeniedError,
    AdmissionRequest,
    CallStatus,
    ContextBusyError,
    IdempotencyConflictError,
    ParentCallConfig,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
    TerminalResult,
)
from services.agent_calls.logs import AgentCallLogs

_NOW = datetime(2026, 12, 4, 12)
_DEADLINE = _NOW + timedelta(hours=1)


def _id() -> str:
    return str(uuid4())


@dataclass(frozen=True)
class _Harness:
    sessions: sessionmaker[Session]
    repository: SqlAlchemyAgentCallRepository
    scope: ParentScope
    config: ParentCallConfig

    def count_calls(self) -> int:
        with self.sessions() as session:
            return session.scalar(select(func.count()).select_from(AgentCall)) or 0


@pytest.fixture(params=list(ParentSurface))
def temporary(request: pytest.FixtureRequest, sqlite_session_factory: sessionmaker[Session]) -> _Harness:
    surface = request.param
    scope = ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=_id(),
        parent_run_id=_id(),
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.END_USER,
        principal_id=_id(),
        surface=surface,
        conversation_id=_id() if surface == ParentSurface.AGENT_APP else None,
        workflow_run_id=_id() if surface == ParentSurface.WORKFLOW else None,
        parent_node_execution_id=_id() if surface == ParentSurface.WORKFLOW else None,
    )
    source = _id()
    config = ParentCallConfig(
        source,
        frozenset(),
        True,
        temporary_configuration=TemporaryCallConfiguration(source, "draft", {"model": "original", "private": "value"}),
    )
    repository = SqlAlchemyAgentCallRepository(sqlite_session_factory, clock=lambda: _NOW)
    repository.register_parent(ParentRegistration(scope, _DEADLINE, config))
    return _Harness(sqlite_session_factory, repository, scope, config)


def test_frozen_capture_replay_and_detached_reads(temporary: _Harness) -> None:
    repository, scope, config = temporary.repository, temporary.scope, temporary.config
    repository.register_parent(ParentRegistration(scope, _DEADLINE, config))
    stored = repository.get_temporary_configuration(scope, scope.parent_run_id)
    assert stored == config.temporary_configuration
    assert stored is not None
    assert "private" not in repr(stored)
    stored.data["model"] = "mutated detached read"
    assert repository.get_temporary_configuration(scope, scope.parent_run_id) == config.temporary_configuration
    changed = replace(
        config,
        temporary_configuration=TemporaryCallConfiguration(config.configuration_id, "draft", {"model": "edited"}),
    )
    with pytest.raises(IdempotencyConflictError, match="parent_registration_changed"):
        repository.register_parent(ParentRegistration(scope, _DEADLINE, changed))
    assert repository.get_temporary_configuration(scope, "legacy-config-id") is None


@pytest.mark.parametrize("task_name", [None, "Quote comparison"])
# spec: agent-v2-conversation-runtime/show-the-original-task-on-temporary-call-logs
def test_new_parent_same_mutable_draft_id_does_not_change_original_temporary_continuation(
    temporary: _Harness, task_name: str | None
) -> None:
    repository, scope = temporary.repository, temporary.scope
    target = Target(TargetKind.TEMPORARY, _id())
    first_request = AdmissionRequest("first", target, {"task": "explicit"}, task_name=task_name)
    first = repository.admit(scope, first_request, PolicyDecision(True, scope.parent_run_id), _NOW)
    queued = repository.inspect_queued(scope, first.call_id, _NOW)
    assert queued is not None
    permit = repository.claim_dispatch(scope, queued, PolicyDecision(True, scope.parent_run_id), _NOW)
    assert permit is not None
    attempt = repository.get_dispatch(scope, first.call_id, permit.dispatch_token, _NOW)
    assert attempt.temporary_configuration == temporary.config.temporary_configuration
    repository.record_started(scope, first.call_id, permit.dispatch_token, _id(), _NOW)
    repository.finish_call(
        scope, first.call_id, permit.dispatch_token, TerminalResult("first", CallStatus.FAILED, "partial"), _NOW
    )
    repository.close_parent(scope, _NOW)
    next_scope = replace(
        scope, parent_run_id=_id(), root_run_id=_id() if scope.surface == ParentSurface.AGENT_APP else scope.root_run_id
    )
    newer = replace(
        temporary.config,
        temporary_configuration=TemporaryCallConfiguration(
            temporary.config.configuration_id, "draft", {"model": "new draft"}
        ),
    )
    repository.register_parent(ParentRegistration(next_scope, _DEADLINE, newer))
    request = AdmissionRequest(
        "continuation", target, "follow up", previous_call_id=first.call_id, task_name="override"
    )
    original_pin = repository.continuation_snapshot(next_scope, request, _NOW)
    assert original_pin == scope.parent_run_id
    following = repository.admit(next_scope, request, PolicyDecision(True, original_pin), _NOW)
    count = temporary.count_calls()
    with pytest.raises(ContextBusyError):
        repository.admit(
            next_scope, replace(request, idempotency_key="competing"), PolicyDecision(True, original_pin), _NOW
        )
    assert temporary.count_calls() == count
    queued = repository.inspect_queued(next_scope, following.call_id, _NOW)
    assert queued is not None
    grant = repository.claim_dispatch(next_scope, queued, PolicyDecision(True, original_pin), _NOW)
    assert grant is not None
    replay = repository.get_dispatch(next_scope, following.call_id, grant.dispatch_token, _NOW)
    assert replay.temporary_configuration == temporary.config.temporary_configuration
    assert replay.context_generation == 2
    assert following.context_id == first.context_id
    with temporary.sessions() as session:
        assert session.get_one(AgentCall, first.call_id).task_name == task_name
        assert session.get_one(AgentCall, following.call_id).task_name == task_name
    assert repository.get_call(scope, first.call_id).output_data == "partial"
    fresh = repository.admit(
        next_scope,
        AdmissionRequest("fresh", Target(TargetKind.TEMPORARY, _id()), None),
        PolicyDecision(True, next_scope.parent_run_id),
        _NOW,
    )
    queued = repository.inspect_queued(next_scope, fresh.call_id, _NOW)
    assert queued is not None
    grant = repository.claim_dispatch(next_scope, queued, PolicyDecision(True, next_scope.parent_run_id), _NOW)
    assert grant is not None
    assert (
        repository.get_dispatch(next_scope, fresh.call_id, grant.dispatch_token, _NOW).temporary_configuration
        == newer.temporary_configuration
    )
    assert AgentCallRuntimeRegistration(temporary.sessions).get_native_work(fresh.call_id) is not None

    logs = AgentCallLogs(SQLAlchemyAgentCallLogs(temporary.sessions))
    original = logs.detail(scope, first.call_id)
    continued = logs.detail(next_scope, following.call_id)
    assert original.task_name == continued.task_name == task_name
    assert original.task_title == continued.task_title == ("explicit" if task_name is None else None)
    assert "task_title" not in logs.detail(next_scope, fresh.call_id).model_dump()
    assert continued.input == "follow up"
    with temporary.sessions.begin() as session:
        # A pinned run outside this conversation or node cannot supply a display label.
        origin = session.get_one(AgentCallParentRun, scope.parent_run_id)
        if scope.surface == ParentSurface.AGENT_APP:
            origin.conversation_id = _id()
        else:
            origin.parent_node_execution_id = _id()
    assert "task_title" not in logs.detail(next_scope, following.call_id).model_dump()


@pytest.mark.parametrize(
    "owner", ["tenant_id", "app_id", "parent_agent_id", "principal_id", "principal_kind", "conversation_or_node"]
)
def test_capture_cannot_cross_a_stable_owner_boundary(temporary: _Harness, owner: str) -> None:
    scope = temporary.scope
    changes = {"parent_run_id": _id()}
    if owner == "principal_kind":
        changes[owner] = PrincipalKind.ACCOUNT
    elif owner == "conversation_or_node":
        changes["conversation_id" if scope.surface == ParentSurface.AGENT_APP else "parent_node_execution_id"] = _id()
    else:
        changes[owner] = _id()
    foreign = replace(scope, **changes)
    temporary.repository.register_parent(ParentRegistration(foreign, _DEADLINE, temporary.config))

    assert temporary.repository.get_temporary_configuration(foreign, scope.parent_run_id) is None


@pytest.mark.parametrize("legacy", [False, True])
def test_missing_trusted_capture_denies_admission_and_old_queued_dispatch(temporary: _Harness, legacy: bool) -> None:
    scope, repository = temporary.scope, temporary.repository
    target = Target(TargetKind.TEMPORARY, _id())
    accepted = repository.admit(
        scope, AdmissionRequest("queued", target, None), PolicyDecision(True, scope.parent_run_id), _NOW
    )
    with temporary.sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, scope.parent_run_id)
        payload = dict(parent.config or {})
        if legacy:
            payload.pop("temporary_configuration")
        else:
            payload["temporary_configuration"] = None
        parent.config = payload
    assert repository.get_temporary_configuration(scope, scope.parent_run_id) is None
    with pytest.raises(AdmissionDeniedError, match="temporary_configuration_unavailable"):
        repository.admit(scope, AdmissionRequest("new", target, None), PolicyDecision(True, scope.parent_run_id), _NOW)
    assert temporary.count_calls() == 1
    queued = repository.inspect_queued(scope, accepted.call_id, _NOW)
    assert queued is not None
    assert repository.claim_dispatch(scope, queued, PolicyDecision(True, scope.parent_run_id), _NOW) is None
    view = repository.get_call(scope, accepted.call_id)
    assert view.status == CallStatus.NOT_EXECUTED
    assert view.terminal_reason == "temporary_configuration_unavailable"
    with temporary.sessions() as session:
        assert session.get_one(AgentCallContext, accepted.context_id).active_call_id is None
    # Legacy registration remains replayable without manufacturing a capture.
    repository.register_parent(
        ParentRegistration(scope, _DEADLINE, replace(temporary.config, temporary_configuration=None))
    )


def test_current_parent_opt_out_cannot_admit_using_an_old_valid_capture(temporary: _Harness) -> None:
    scope, repository = temporary.scope, temporary.repository
    target = Target(TargetKind.TEMPORARY, _id())
    first = repository.admit(
        scope, AdmissionRequest("first", target, None), PolicyDecision(True, scope.parent_run_id), _NOW
    )
    queued = repository.inspect_queued(scope, first.call_id, _NOW)
    assert queued is not None
    grant = repository.claim_dispatch(scope, queued, PolicyDecision(True, scope.parent_run_id), _NOW)
    assert grant is not None
    repository.record_started(scope, first.call_id, grant.dispatch_token, _id(), _NOW)
    repository.finish_call(
        scope, first.call_id, grant.dispatch_token, TerminalResult("done", CallStatus.SUCCEEDED), _NOW
    )
    other = replace(scope, parent_run_id=_id())
    repository.register_parent(ParentRegistration(other, _DEADLINE, replace(temporary.config, allow_temporary=False)))
    request = AdmissionRequest("continued", target, None, previous_call_id=first.call_id)
    assert repository.continuation_snapshot(other, request, _NOW) == scope.parent_run_id

    with pytest.raises(AdmissionDeniedError, match="temporary_configuration_unavailable"):
        repository.admit(other, request, PolicyDecision(True, scope.parent_run_id), _NOW)

    assert temporary.count_calls() == 1


def test_fresh_temporary_cannot_choose_an_older_parent_capture(temporary: _Harness) -> None:
    scope, repository = temporary.scope, temporary.repository
    other = replace(scope, parent_run_id=_id())
    repository.register_parent(ParentRegistration(other, _DEADLINE, temporary.config))
    assert repository.get_temporary_configuration(other, scope.parent_run_id) is not None

    with pytest.raises(AdmissionDeniedError, match="temporary_configuration_unavailable"):
        repository.admit(
            other,
            AdmissionRequest("fresh", Target(TargetKind.TEMPORARY, _id()), None),
            PolicyDecision(True, scope.parent_run_id),
            _NOW,
        )

    assert temporary.count_calls() == 0
