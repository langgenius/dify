"""Frozen Parent delegation authority, exact replay and root actor lineage on real SQL."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa
from pydantic import JsonValue
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_parent import parent_call_config_from_soul
from models.agent_call import AgentCall, AgentCallContext, AgentCallMessage, AgentCallParentRun
from models.agent_config_entities import AgentSoulConfig
from models.base import TypeBase
from models.workflow import WorkflowRun
from repositories.agent_calls import SqlAlchemyAgentCallRepository
from repositories.agent_calls.parent_config import StoredParentConfig
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallNotFoundError,
    CallPolicyUnavailableError,
    CallStatus,
    IdempotencyConflictError,
    InvalidAgentCallError,
    ParentCallConfig,
    ParentEntryPoint,
    ParentNotActiveError,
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

_NOW = datetime(2026, 12, 4)
_DEADLINE = _NOW + timedelta(hours=1)
_TABLES = (AgentCallParentRun, AgentCallContext, AgentCall, AgentCallMessage)


def _id() -> str:
    return str(uuid4())


def _scope(surface: ParentSurface) -> ParentScope:
    run, root = _id(), _id()
    return ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=run if surface == ParentSurface.AGENT_APP else root,
        parent_run_id=run,
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.END_USER,
        principal_id=_id(),
        surface=surface,
        conversation_id=_id() if surface == ParentSurface.AGENT_APP else None,
        workflow_run_id=root if surface == ParentSurface.WORKFLOW else None,
        parent_node_execution_id=_id() if surface == ParentSurface.WORKFLOW else None,
    )


def _config() -> ParentCallConfig:
    return ParentCallConfig(
        configuration_id=_id(),
        configured_targets=frozenset({Target(TargetKind.DIFY, _id()), Target(TargetKind.EXTERNAL, _id())}),
        allow_temporary=True,
        granted_upload_ids=frozenset({_id(), _id()}),
    )


def _captured(config: ParentCallConfig) -> ParentCallConfig:
    return replace(
        config,
        temporary_configuration=TemporaryCallConfiguration(config.configuration_id, "snapshot", {"model": "frozen"}),
    )


@dataclass(frozen=True)
class _Store:
    sessions: sessionmaker[Session]
    repository: SqlAlchemyAgentCallRepository

    def child(
        self,
        parent: ParentScope,
        *,
        target: Target,
        app_id: str,
        configuration_id: str | None = None,
        entry_point: ParentEntryPoint | None = None,
    ) -> ParentScope:
        """Drive real Call lifecycle rows; target policy is deliberately separate from lineage tests."""
        decision = PolicyDecision(True, parent.parent_run_id if target.kind == TargetKind.TEMPORARY else _id())
        call = self.repository.admit(parent, AdmissionRequest(_id(), target, None), decision, _NOW)
        queued = self.repository.inspect_queued(parent, call.call_id, _NOW)
        assert queued is not None
        permit = self.repository.claim_dispatch(parent, queued, decision, _NOW)
        assert permit is not None
        run_id = _id()
        self.repository.record_started(parent, call.call_id, permit.dispatch_token, run_id, _NOW)
        scope = replace(
            parent, parent_run_id=run_id, parent_agent_id=target.id, parent_call_id=call.call_id, app_id=app_id
        )
        config = replace(_config(), configuration_id=configuration_id or permit.snapshot_id, entry_point=entry_point)
        self.repository.register_parent(ParentRegistration(scope, _DEADLINE, config))
        return scope


@pytest.fixture
def store() -> Iterator[_Store]:
    engine = sa.create_engine("sqlite://")
    TypeBase.metadata.create_all(
        engine, tables=[TypeBase.metadata.tables[model.__tablename__] for model in (*_TABLES, WorkflowRun)]
    )
    sessions = sessionmaker(engine, expire_on_commit=False)
    try:
        yield _Store(sessions, SqlAlchemyAgentCallRepository(sessions, clock=lambda: _NOW))
    finally:
        engine.dispose()


@pytest.mark.parametrize("surface", list(ParentSurface))
def test_native_launch_alias_freezes_parent_before_backend_start_and_preserves_historical_root(
    store: _Store, surface: ParentSurface
) -> None:
    root = _scope(surface)
    root_config = replace(_config(), entry_point=ParentEntryPoint.SERVICE_API)
    store.repository.register_parent(ParentRegistration(root, _DEADLINE, root_config))
    target = Target(TargetKind.DIFY, _id())
    receipt = store.repository.admit(root, AdmissionRequest(_id(), target, None), PolicyDecision(True), _NOW)
    queued = store.repository.inspect_queued(root, receipt.call_id, _NOW)
    assert queued is not None
    permit = store.repository.claim_dispatch(root, queued, PolicyDecision(True, _id()), _NOW)
    assert permit is not None
    child = replace(
        root,
        app_id=_id(),
        parent_run_id=receipt.call_id,
        parent_agent_id=target.id,
        parent_call_id=receipt.call_id,
        surface=ParentSurface.AGENT_APP,
        conversation_id=receipt.context_id,
        workflow_run_id=None,
        parent_node_execution_id=None,
    )
    config = replace(_config(), configuration_id=permit.snapshot_id)
    registration = ParentRegistration(child, _DEADLINE, config, dispatch_token=permit.dispatch_token)

    store.repository.register_parent(registration)

    assert store.repository.get_parent_config(child) == config
    assert store.repository.get_root_principal_entry(child) == (root.app_id, root_config.entry_point)
    store.repository.record_started(root, receipt.call_id, permit.dispatch_token, _id(), _NOW)
    store.repository.finish_call(
        root, receipt.call_id, permit.dispatch_token, TerminalResult("done", CallStatus.SUCCEEDED), _NOW
    )
    assert store.repository.get_parent_config(child) is None
    assert store.repository.get_root_principal_entry(child) == (root.app_id, root_config.entry_point)


@pytest.mark.parametrize(
    "invalid", ["missing_token", "wrong_token", "snapshot", "conversation", "stopped", "temporary"]
)
def test_native_launch_alias_rejects_forged_or_stopped_claim_without_registering(store: _Store, invalid: str) -> None:
    root = _scope(ParentSurface.AGENT_APP)
    store.repository.register_parent(ParentRegistration(root, _DEADLINE, _captured(_config())))
    kind = TargetKind.TEMPORARY if invalid == "temporary" else TargetKind.DIFY
    target = Target(kind, _id())
    decision = PolicyDecision(True, root.parent_run_id if kind == TargetKind.TEMPORARY else _id())
    receipt = store.repository.admit(root, AdmissionRequest(_id(), target, None), decision, _NOW)
    queued = store.repository.inspect_queued(root, receipt.call_id, _NOW)
    assert queued is not None
    permit = store.repository.claim_dispatch(root, queued, decision, _NOW)
    assert permit is not None
    child = replace(
        root,
        app_id=_id(),
        parent_run_id=receipt.call_id,
        parent_agent_id=target.id,
        parent_call_id=receipt.call_id,
        conversation_id=_id() if invalid == "conversation" else receipt.context_id,
    )
    config = replace(_config(), configuration_id=_id() if invalid == "snapshot" else permit.snapshot_id)
    token = None if invalid == "missing_token" else _id() if invalid == "wrong_token" else permit.dispatch_token
    if invalid == "stopped":
        store.repository.request_stop(root, receipt.call_id, _NOW)
    expected = (
        InvalidAgentCallError
        if invalid == "snapshot"
        else ParentNotActiveError
        if invalid == "stopped"
        else CallNotFoundError
    )

    with pytest.raises(expected):
        store.repository.register_parent(ParentRegistration(child, _DEADLINE, config, dispatch_token=token))

    with store.sessions() as session:
        assert session.get(AgentCallParentRun, child.parent_run_id) is None


@pytest.mark.parametrize("surface", list(ParentSurface))
def test_registered_config_roundtrips_and_replays_without_mutating_authority(
    store: _Store, surface: ParentSurface
) -> None:
    scope, config = _scope(surface), _config()
    registration = ParentRegistration(scope, _DEADLINE, config)
    store.repository.register_parent(registration)
    store.repository.register_parent(registration)
    actual = store.repository.get_parent_config(scope)
    assert actual == config
    assert actual is not config
    assert actual is not None
    assert isinstance(actual.configured_targets, frozenset)
    assert isinstance(actual.granted_upload_ids, frozenset)
    assert store.repository.get_root_principal_app_id(scope) == scope.app_id
    with store.sessions() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(AgentCallParentRun)) == 1
    store.repository.close_parent(scope, _NOW)
    store.repository.register_parent(registration)
    with store.sessions() as session:
        assert session.get_one(AgentCallParentRun, scope.parent_run_id).closed_at == _NOW


@pytest.mark.parametrize(
    "change",
    ["configuration_id", "configured_targets", "allow_temporary", "granted_upload_ids", "entry_point", "unbound"],
)
def test_registration_cannot_rebind_an_existing_run_config(store: _Store, change: str) -> None:
    scope, config = _scope(ParentSurface.AGENT_APP), _config()
    store.repository.register_parent(ParentRegistration(scope, _DEADLINE, config))
    changes: dict[str, ParentCallConfig | None] = {
        "configuration_id": replace(config, configuration_id=_id()),
        "configured_targets": replace(config, configured_targets=frozenset({Target(TargetKind.DIFY, _id())})),
        "allow_temporary": replace(config, allow_temporary=False),
        "granted_upload_ids": replace(config, granted_upload_ids=frozenset({_id()})),
        "entry_point": replace(config, entry_point=ParentEntryPoint.WEB_APP),
        "unbound": None,
    }
    proposed = changes[change]
    with pytest.raises(IdempotencyConflictError, match="parent_registration_changed"):
        store.repository.register_parent(ParentRegistration(scope, _DEADLINE, proposed))
    assert store.repository.get_parent_config(scope) == config


def test_legacy_registration_and_malformed_stored_config_fail_closed(store: _Store) -> None:
    scope = _scope(ParentSurface.AGENT_APP)
    store.repository.register_parent(ParentRegistration(scope, _DEADLINE))
    assert store.repository.get_parent_config(scope) is None
    with pytest.raises(IdempotencyConflictError):
        store.repository.register_parent(ParentRegistration(scope, _DEADLINE, _config()))
    with store.sessions.begin() as session:
        session.get_one(AgentCallParentRun, scope.parent_run_id).config = {"configuration_id": "orphan"}
    assert store.repository.get_parent_config(scope) is None


@pytest.mark.parametrize(
    "damage",
    [
        {"allow_temporary": 1},
        {"configured_targets": [{"kind": "unknown", "id": _id()}]},
        {"granted_upload_ids": ["broken"]},
        {"entry_point": "unknown"},
        {"temporary_configuration": {"configuration_id": "another", "configuration_kind": "snapshot", "data": {}}},
    ],
)
def test_invalid_stored_authority_never_restores_partial_grants(store: _Store, damage: dict[str, JsonValue]) -> None:
    scope, config = _scope(ParentSurface.AGENT_APP), _captured(_config())
    registration = ParentRegistration(scope, _DEADLINE, config)
    store.repository.register_parent(registration)
    with store.sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, scope.parent_run_id)
        assert parent.config is not None
        # Python considers True and 1 equal. Force an actual JSON write for the malformed boolean.
        session.execute(
            sa.update(AgentCallParentRun)
            .where(AgentCallParentRun.id == scope.parent_run_id)
            .values(config={**parent.config, **damage})
        )
    assert store.repository.get_parent_config(scope) is None
    with pytest.raises(IdempotencyConflictError):
        store.repository.register_parent(registration)


def test_runtime_registration_requires_typed_grants_before_persistence(store: _Store) -> None:
    scope, config = _scope(ParentSurface.AGENT_APP), _config()
    # A JSON round trip loses the target enum and nested dataclass. Neither can authorize a new run.
    stored = StoredParentConfig.from_config(_captured(config)).model_dump(mode="json")
    raw_target = Target(**stored["configured_targets"][0])
    raw_capture = stored["temporary_configuration"]
    for invalid in (
        replace(config, configured_targets=frozenset({raw_target})),
        replace(config, temporary_configuration=raw_capture),
    ):
        with pytest.raises(InvalidAgentCallError, match="invalid_parent_config"):
            store.repository.register_parent(ParentRegistration(scope, _DEADLINE, invalid))
    with store.sessions() as session:
        assert session.get(AgentCallParentRun, scope.parent_run_id) is None


def test_legacy_absent_entry_point_replays_as_none_without_inventing_an_origin(store: _Store) -> None:
    scope, config = _scope(ParentSurface.AGENT_APP), _config()
    registration = ParentRegistration(scope, _DEADLINE, config)
    store.repository.register_parent(registration)
    with store.sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, scope.parent_run_id)
        assert parent.config is not None
        parent.config = {key: value for key, value in parent.config.items() if key != "entry_point"}
    store.repository.register_parent(registration)
    assert store.repository.get_parent_config(scope) == config
    assert store.repository.get_root_principal_entry(scope) == (scope.app_id, None)
    with store.sessions() as session:
        payload = session.get_one(AgentCallParentRun, scope.parent_run_id).config
        assert payload is not None
        assert "entry_point" not in payload


def test_root_entry_is_frozen_and_is_not_replaced_by_a_cross_app_child_entry(store: _Store) -> None:
    root = _scope(ParentSurface.AGENT_APP)
    config = replace(_config(), entry_point=ParentEntryPoint.WEB_APP)
    store.repository.register_parent(ParentRegistration(root, _DEADLINE, config))
    child = store.child(
        root, target=Target(TargetKind.DIFY, _id()), app_id=_id(), entry_point=ParentEntryPoint.SERVICE_API
    )
    child_config = store.repository.get_parent_config(child)
    assert child_config is not None
    assert child_config.entry_point == ParentEntryPoint.SERVICE_API
    assert store.repository.get_root_principal_entry(child) == (root.app_id, ParentEntryPoint.WEB_APP)
    assert store.repository.get_root_principal_app_id(child) == root.app_id


@pytest.mark.parametrize(
    "field",
    [
        "tenant_id",
        "app_id",
        "root_run_id",
        "parent_run_id",
        "parent_agent_id",
        "principal_id",
        "principal_kind",
        "surface",
        "conversation_id",
        "workflow_run_id",
        "parent_node_execution_id",
        "parent_call_id",
    ],
)
def test_config_and_root_reads_require_the_complete_actual_parent_owner(store: _Store, field: str) -> None:
    scope = _scope(ParentSurface.WORKFLOW)
    store.repository.register_parent(ParentRegistration(scope, _DEADLINE, _config()))
    variants = {
        "tenant_id": replace(scope, tenant_id=_id()),
        "app_id": replace(scope, app_id=_id()),
        "root_run_id": replace(scope, root_run_id=_id()),
        "parent_run_id": replace(scope, parent_run_id=_id()),
        "parent_agent_id": replace(scope, parent_agent_id=_id()),
        "principal_id": replace(scope, principal_id=_id()),
        "principal_kind": replace(scope, principal_kind=PrincipalKind.ACCOUNT),
        "surface": replace(scope, surface=ParentSurface.AGENT_APP),
        "conversation_id": replace(scope, conversation_id=_id()),
        "workflow_run_id": replace(scope, workflow_run_id=_id()),
        "parent_node_execution_id": replace(scope, parent_node_execution_id=_id()),
        "parent_call_id": replace(scope, parent_call_id=_id()),
    }
    foreign = variants[field]
    with pytest.raises(CallNotFoundError):
        store.repository.get_parent_config(foreign)
    with pytest.raises(CallNotFoundError):
        store.repository.get_root_principal_app_id(foreign)


@pytest.mark.parametrize("surface", list(ParentSurface))
def test_root_actor_app_follows_cross_app_actual_run_chain_and_allows_agent_recursion(
    store: _Store, surface: ParentSurface
) -> None:
    root = _scope(surface)
    store.repository.register_parent(ParentRegistration(root, _DEADLINE, _config()))
    child = store.child(root, target=Target(TargetKind.DIFY, _id()), app_id=_id())
    repeated_agent = store.child(child, target=Target(TargetKind.DIFY, root.parent_agent_id), app_id=_id())
    assert repeated_agent.parent_agent_id == root.parent_agent_id
    assert len({root.parent_run_id, child.parent_run_id, repeated_agent.parent_run_id}) == 3
    assert store.repository.get_root_principal_app_id(child) == root.app_id
    assert store.repository.get_root_principal_app_id(repeated_agent) == root.app_id
    with store.sessions.begin() as session:
        session.get_one(AgentCallParentRun, root.parent_run_id).principal_id = _id()
    assert store.repository.get_root_principal_app_id(repeated_agent) is None


def test_temporary_child_never_receives_delegation_config_but_keeps_lifecycle_and_root_lineage(store: _Store) -> None:
    root = _scope(ParentSurface.AGENT_APP)
    store.repository.register_parent(ParentRegistration(root, _DEADLINE, _captured(_config())))
    temporary = store.child(root, target=Target(TargetKind.TEMPORARY, _id()), app_id=_id())
    assert store.repository.get_parent_config(temporary) is None
    assert store.repository.get_root_principal_app_id(temporary) == root.app_id
    store.repository.close_parent(temporary, _NOW)
    assert store.repository.get_parent_config(temporary) is None


def test_broken_actual_run_edge_cannot_borrow_an_ancestor_principal_app(store: _Store) -> None:
    root = _scope(ParentSurface.AGENT_APP)
    store.repository.register_parent(ParentRegistration(root, _DEADLINE, _config()))
    child = store.child(root, target=Target(TargetKind.DIFY, _id()), app_id=_id())
    with store.sessions.begin() as session:
        session.get_one(AgentCall, child.parent_call_id).execution_ref = _id()
    assert store.repository.get_root_principal_app_id(child) is None
    assert store.repository.get_parent_config(child) is None


def test_native_parent_registration_must_use_the_snapshot_in_its_dispatch_permit(store: _Store) -> None:
    root = _scope(ParentSurface.AGENT_APP)
    store.repository.register_parent(ParentRegistration(root, _DEADLINE, _config()))
    target, child_app = Target(TargetKind.DIFY, _id()), _id()
    with pytest.raises(InvalidAgentCallError, match="parent_snapshot_mismatch"):
        store.child(root, target=target, app_id=child_app, configuration_id=_id())
    with store.sessions() as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(AgentCallParentRun)) == 1
        call = session.scalar(sa.select(AgentCall).where(AgentCall.parent_run_id == root.parent_run_id))
        assert call is not None
        assert call.execution_ref is not None
        legacy = replace(
            root, parent_run_id=call.execution_ref, parent_agent_id=target.id, parent_call_id=call.id, app_id=child_app
        )
    # A prior unbound lifecycle registration remains compatible, but receives no
    # delegation authority and cannot silently bind a different configuration.
    store.repository.register_parent(ParentRegistration(legacy, _DEADLINE))
    assert store.repository.get_parent_config(legacy) is None
    assert store.repository.get_root_principal_app_id(legacy) == root.app_id


def test_retained_native_config_mismatching_owning_snapshot_fails_closed(store: _Store) -> None:
    root = _scope(ParentSurface.WORKFLOW)
    store.repository.register_parent(ParentRegistration(root, _DEADLINE, _config()))
    child = store.child(root, target=Target(TargetKind.DIFY, _id()), app_id=_id())
    assert store.repository.get_parent_config(child) is not None
    with store.sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, child.parent_run_id)
        assert parent.config is not None
        parent.config = {**parent.config, "configuration_id": _id()}
    assert store.repository.get_parent_config(child) is None
    assert store.repository.get_root_principal_app_id(child) == root.app_id


@pytest.mark.parametrize("closure", ["terminal", "stop", "unknown"])
def test_linked_parent_loses_delegation_authority_when_its_owning_call_is_not_active(
    store: _Store, closure: str
) -> None:
    root = _scope(ParentSurface.AGENT_APP)
    store.repository.register_parent(ParentRegistration(root, _DEADLINE, _config()))
    child = store.child(root, target=Target(TargetKind.DIFY, _id()), app_id=_id())
    assert store.repository.get_parent_config(child) is not None
    with store.sessions.begin() as session:
        call = session.get_one(AgentCall, child.parent_call_id)
        if closure == "terminal":
            call.terminal_at = _NOW
            call.status = CallStatus.SUCCEEDED.value
        elif closure == "stop":
            call.stop_requested_at = _NOW
        else:
            call.status = CallStatus.OUTCOME_UNKNOWN.value
    assert store.repository.get_parent_config(child) is None
    assert store.repository.get_root_principal_app_id(child) == root.app_id


def test_soul_adapter_copies_exact_effective_configuration_and_only_explicit_upload_grants() -> None:
    target, upload = _id(), _id()
    soul = AgentSoulConfig.model_validate(
        {
            "call_agents": [{"agent_id": target, "kind": "dify"}],
            "allow_temporary_agents": True,
        }
    )
    config = parent_call_config_from_soul(
        configuration_id="actual-debug-draft",
        soul=soul,
        granted_upload_ids=frozenset({upload}),
        entry_point=ParentEntryPoint.OPENAPI,
    )
    soul.call_agents.clear()
    soul.allow_temporary_agents = False
    assert config.configuration_id == "actual-debug-draft"
    assert config.configured_targets == frozenset({Target(TargetKind.DIFY, target)})
    assert config.allow_temporary
    assert config.entry_point == ParentEntryPoint.OPENAPI
    assert config.granted_upload_ids == frozenset({upload})
    assert (
        parent_call_config_from_soul(configuration_id="another-effective-config", soul=soul).granted_upload_ids
        == frozenset()
    )


def test_config_policy_database_failures_are_explicitly_unavailable() -> None:
    engine = sa.create_engine("sqlite://")
    repository = SqlAlchemyAgentCallRepository(sessionmaker(engine))
    try:
        for read in (repository.get_parent_config, repository.get_root_principal_app_id):
            with pytest.raises(CallPolicyUnavailableError):
                read(_scope(ParentSurface.AGENT_APP))
    finally:
        engine.dispose()
