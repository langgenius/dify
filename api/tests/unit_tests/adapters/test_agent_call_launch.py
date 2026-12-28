"""Real Workflow launch registration and release Card projection, without child dispatch."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import override
from uuid import UUID, uuid4

import pytest
from dify_agent.layers.agent_call import AgentCallLayerConfig
from dify_agent.protocol.snapshot import SessionSnapshot
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_launch import AgentCallLaunchGateway
from adapters.agent_call_parent_runtime import AgentCallParentRuntime
from core.app.apps.agent_app.runtime_request_builder import AgentAppRuntimeBuildContext
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.workflow.nodes.agent_v2.runtime_request_builder import VariablePoolReader, WorkflowAgentRuntimeBuildContext
from graphon.enums import WorkflowExecutionStatus
from libs.datetime_utils import naive_utc_now
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_call import AgentCall, AgentCallParentRun
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.enums import CreatorUserRole
from models.external_agent import ExternalAgentConnectionRevision, ExternalAgentHead
from models.workflow import WorkflowRun, WorkflowRunTriggeredFrom, WorkflowType
from repositories.agent_call_targets import SQLAlchemyAgentCallTargetStore
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from services.agent.prompt_mentions import PromptMention, parse_prompt_mentions
from services.agent_call_targets.contracts import RuntimeTargetAccess
from services.agent_call_targets.service import RuntimeTargetResolver
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallNotFoundError,
    CallStatus,
    DispatchPermit,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    QueuedCall,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
    TerminalResult,
)
from services.agent_calls.ports import AgentCallPolicy
from services.agent_calls.service import AgentCallService


def _id() -> str:
    return str(uuid4())


class _NoVariableReads(VariablePoolReader):
    @override
    def get(self, selector: Sequence[str], /) -> None:
        raise AssertionError("Launch must use the resolved snapshot, not mutable variables")

    @override
    def get_by_prefix(self, prefix: str, /) -> Mapping[str, object]:
        raise AssertionError("Launch must not infer upload grants from variables")


@dataclass
class _ScopedBoundary(AgentCallPolicy, RuntimeTargetAccess):
    tenant_id: str
    account_id: str

    @override
    def can_use(self, scope: ParentScope, target: Target) -> bool:
        return scope.tenant_id == self.tenant_id and scope.principal_id == self.account_id

    @override
    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        return PolicyDecision(False, reason="fixture_does_not_dispatch_children")

    @override
    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        return PolicyDecision(False, reason="fixture_does_not_dispatch_children")


@dataclass(frozen=True)
class _LaunchFixture:
    sessions: sessionmaker[Session]
    gateway: AgentCallLaunchGateway
    repository: SqlAlchemyAgentCallRepository
    context: WorkflowAgentRuntimeBuildContext
    soul: AgentSoulConfig
    target_id: str
    target_version: str
    started_at: datetime


@pytest.fixture
def launch(sqlite_session_factory: sessionmaker[Session]) -> _LaunchFixture:
    """Persist actual releases and a Workflow run; only execution eligibility is a scoped test port."""
    sessions = sqlite_session_factory
    tenant_id, app_id, workflow_id, actor = _id(), _id(), _id(), _id()
    started_at = naive_utc_now() - timedelta(seconds=5)
    with sessions.begin() as session:
        target = Agent(
            tenant_id=tenant_id,
            name="Current target label",
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            app_id=_id(),
            active_config_has_model=True,
            description="private-mutable-description",
        )
        session.add(target)
        session.flush()
        release = AgentConfigSnapshot(
            tenant_id=tenant_id,
            agent_id=target.id,
            version=2,
            summary="Published release summary",
            config_snapshot=AgentSoulConfig.model_validate(
                {
                    "prompt": {"system_prompt": "private-system-prompt"},
                    "env": {"variables": [{"name": "API_KEY", "value": "private-env-secret"}]},
                    "config_skills": [
                        {"name": "delivery", "description": "Published delivery skill", "file_id": _id()}
                    ],
                    "app_variables": [
                        {"name": "order", "type": "file", "required": True},
                        {"name": "note", "type": "text-input", "default": "private-default"},
                    ],
                }
            ),
        )
        session.add(release)
        session.flush()
        target.active_config_snapshot_id = release.id
        target.active_config_is_published = False
        session.add_all(
            [
                AgentConfigRevision(
                    tenant_id=tenant_id,
                    agent_id=target.id,
                    current_snapshot_id=release.id,
                    revision=2,
                    operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
                ),
                AgentConfigDraft(
                    tenant_id=tenant_id,
                    agent_id=target.id,
                    draft_type=AgentConfigDraftType.DRAFT,
                    draft_owner_key="",
                    account_id=None,
                    base_snapshot_id=release.id,
                    config_snapshot=AgentSoulConfig.model_validate({"config_note": "private-unpublished"}),
                ),
            ]
        )
        soul = AgentSoulConfig.model_validate(
            {
                "call_agents": [{"agent_id": target.id, "kind": "dify"}, {"agent_id": _id(), "kind": "dify"}],
                "allow_temporary_agents": True,
            }
        )
        parent = Agent(
            tenant_id=tenant_id,
            name="Workflow Parent",
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            app_id=app_id,
            workflow_id=workflow_id,
            workflow_node_id="parent",
            created_by=_id(),
            active_config_snapshot_id=_id(),
        )
        session.add(parent)
        session.flush()
        snapshot = AgentConfigSnapshot(tenant_id=tenant_id, agent_id=parent.id, version=7, config_snapshot=soul)
        session.add(snapshot)
        session.flush()
        binding = WorkflowAgentNodeBinding(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=workflow_id,
            workflow_version="draft",
            node_id="parent",
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id=parent.id,
            current_snapshot_id=snapshot.id,
            node_job_config=WorkflowNodeJobConfig(workflow_prompt="Actual node task"),
        )
        run = WorkflowRun(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=workflow_id,
            type=WorkflowType.WORKFLOW,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version="draft",
            status=WorkflowExecutionStatus.RUNNING,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=actor,
        )
        run.created_at = started_at
        session.add_all([binding, run])
        session.flush()
        context = WorkflowAgentRuntimeBuildContext(
            dify_context=DifyRunContext(
                tenant_id=tenant_id,
                app_id=app_id,
                user_id=actor,
                user_from=UserFrom.ACCOUNT,
                invoke_from=InvokeFrom.DEBUGGER,
            ),
            workflow_id=workflow_id,
            workflow_run_id=run.id,
            node_id="parent",
            node_execution_id=_id(),
            variable_pool=_NoVariableReads(),
            binding=binding,
            agent=parent,
            snapshot=snapshot,
            binding_id=_id(),
            backend_binding_ref="unused-runtime-binding",
        )
        target_id, target_version = target.id, release.id
    repository = SqlAlchemyAgentCallRepository(sessions)
    boundary = _ScopedBoundary(tenant_id, actor)
    calls = AgentCallService(repository, boundary)
    gateway = AgentCallLaunchGateway(
        calls=calls,
        parents=AgentCallParentRuntime(calls),
        configurations=repository,
        registrations=AgentCallRuntimeRegistration(sessions),
        targets=RuntimeTargetResolver(store=SQLAlchemyAgentCallTargetStore(session_factory=sessions), access=boundary),
        secret="private-launch-signing-secret",
        app_timeout=30,
        workflow_timeout=120,
    )
    return _LaunchFixture(sessions, gateway, repository, context, soul, target_id, target_version, started_at)


def test_workflow_launch_uses_actual_attempt_namespace_frozen_config_and_original_run_deadline(
    launch: _LaunchFixture,
) -> None:
    grants = frozenset({_id()})
    first = launch.gateway.workflow(launch.context, soul=launch.soul, granted_upload_ids=grants)
    assert first is not None
    replay = launch.gateway.workflow(launch.context, soul=launch.soul, granted_upload_ids=grants)
    second = launch.gateway.workflow(replace(launch.context, attempt=1), soul=launch.soul, granted_upload_ids=grants)
    assert replay is not None
    assert second is not None
    assert first.scope == replay.scope
    assert second.scope.parent_run_id != first.scope.parent_run_id
    assert second.scope.root_run_id == first.scope.root_run_id == launch.context.workflow_run_id
    config = launch.repository.get_parent_config(first.scope)
    assert config is not None
    assert config.configuration_id == launch.context.snapshot.id != launch.context.agent.active_config_snapshot_id
    assert config.granted_upload_ids == grants
    assert config.allow_temporary is True
    assert first.scope.principal_id == launch.context.dify_context.user_id != launch.context.agent.created_by
    with launch.sessions() as session:
        parent = session.get_one(AgentCallParentRun, first.scope.parent_run_id)
        retried = session.get_one(AgentCallParentRun, second.scope.parent_run_id)
        assert parent.deadline_at == retried.deadline_at == launch.started_at + timedelta(seconds=120)
        assert session.scalar(select(func.count()).select_from(AgentCallParentRun)) == 2
        assert session.scalar(select(func.count()).select_from(AgentCall)) == 0


def test_child_launch_uses_own_published_config_and_settles_only_bound_native_checkpoint(
    launch: _LaunchFixture,
) -> None:
    """Exercise durable dispatch authority and nested ACK/close without claiming native execution."""
    own_soul = AgentSoulConfig.model_validate(
        {"prompt": {"system_prompt": "Child's own published policy"}, "allow_temporary_agents": True}
    )
    with launch.sessions.begin() as session:
        agent = session.get_one(Agent, launch.target_id)
        assert agent.app_id is not None
        child_app_id = agent.app_id
        release = AgentConfigSnapshot(tenant_id=agent.tenant_id, agent_id=agent.id, version=3, config_snapshot=own_soul)
        session.add(release)
        session.flush()
        agent.active_config_snapshot_id = release.id
        published_id = release.id
    root = launch.gateway.workflow(launch.context, soul=launch.soul, granted_upload_ids=frozenset({_id()}))
    assert root is not None

    def dispatch(scope: ParentScope, target: Target) -> DispatchPermit:
        # Trusted policy decisions are explicit; this fixture never submits a backend run.
        now = naive_utc_now()
        pin = scope.parent_run_id if target.kind == TargetKind.TEMPORARY else published_id
        decision = PolicyDecision(True, pin)
        accepted = launch.repository.admit(scope, AdmissionRequest(_id(), target, "task"), decision, now)
        queued = launch.repository.inspect_queued(scope, accepted.call_id, now)
        assert queued is not None
        permit = launch.repository.claim_dispatch(scope, queued, decision, now)
        assert permit is not None
        return permit

    permit = dispatch(root.scope, Target(TargetKind.DIFY, launch.target_id))
    deadline = launch.started_at + timedelta(seconds=120)
    grants = frozenset({_id()})
    child = launch.gateway.child(
        root.scope,
        permit,
        app_id=child_app_id,
        soul=own_soul,
        granted_upload_ids=grants,
        deadline_at=deadline,
        temporary_configuration=TemporaryCallConfiguration(published_id, "snapshot", {}),
    )
    assert child is not None
    assert child.scope.root_run_id == root.scope.root_run_id
    assert child.scope.parent_run_id == child.scope.parent_call_id == permit.call_id
    assert child.scope.principal_id == root.scope.principal_id
    assert child.scope.principal_kind == root.scope.principal_kind
    assert child.scope.parent_agent_id == launch.target_id
    assert child.scope.app_id == child_app_id != root.scope.app_id
    assert child.scope.surface == ParentSurface.AGENT_APP
    assert child.scope.conversation_id == permit.context_id
    own_config = launch.repository.get_parent_config(child.scope)
    assert own_config is not None
    assert own_config.configuration_id == published_id == permit.snapshot_id
    assert own_config.configured_targets == frozenset()
    assert own_config.granted_upload_ids == grants
    assert own_config.allow_temporary
    assert own_config.temporary_configuration is not None
    assert set(own_config.temporary_configuration.data) == {"sealed"}
    layer = AgentCallLayerConfig.model_validate(child.layer.config)
    assert layer.candidates == []
    run_id = uuid4().hex
    assert launch.gateway.open(layer.capability, run_id) == child.scope
    root.calls.record_started(root.scope, permit.call_id, permit.dispatch_token, run_id)
    nested = dispatch(child.scope, Target(TargetKind.TEMPORARY, _id()))
    root.calls.record_started(child.scope, nested.call_id, nested.dispatch_token, uuid4().hex)
    root.calls.finish_call(
        child.scope, nested.call_id, nested.dispatch_token, TerminalResult("child-result", CallStatus.SUCCEEDED, "done")
    )
    offered = root.calls.offer_result(child.scope, nested.call_id)
    assert offered is not None
    checkpoint = SessionSnapshot(
        layers={
            "agent_call": {
                "run_id": run_id,
                "receipts": [{"call_id": nested.call_id, "delivery_token": offered.delivery_token}],
            }
        }
    )
    launch.gateway.settle_child(permit.call_id, uuid4().hex, checkpoint)
    assert root.calls.get_call(child.scope, nested.call_id).delivery_consumed_at is None
    with launch.sessions() as session:
        assert session.get_one(AgentCallParentRun, child.scope.parent_run_id).closed_at is None
    launch.gateway.settle_child(permit.call_id, run_id, checkpoint)
    launch.gateway.settle_child(permit.call_id, run_id, checkpoint)
    assert root.calls.get_call(child.scope, nested.call_id).delivery_consumed_at is not None
    with launch.sessions() as session:
        parent = session.get_one(AgentCallParentRun, child.scope.parent_run_id)
        assert parent.native_run_id == str(UUID(run_id))
        assert parent.deadline_at == deadline
        assert parent.closed_at is not None
        assert session.get_one(AgentCallParentRun, root.scope.parent_run_id).closed_at is None
        completed = session.get_one(AgentCall, nested.call_id)
        assert completed.delivery_checkpoint == f"native-session:{run_id}"
        assert completed.status == CallStatus.SUCCEEDED
        assert completed.output_data == "done"


def _external_target(launch: _LaunchFixture, label: str, *, enabled: bool = True) -> str:
    """Persist an independently named connection with a shared provider Card name."""
    tenant_id = launch.context.dify_context.tenant_id
    target_id, revision = _id(), _id()
    with launch.sessions.begin() as session:
        session.add(
            Agent(
                id=target_id,
                tenant_id=tenant_id,
                scope=AgentScope.ROSTER,
                source=AgentSource.ROSTER,
                agent_kind=AgentKind.EXTERNAL_A2A,
                name=label,
            )
        )
        session.add(
            ExternalAgentHead(
                tenant_id=tenant_id, agent_id=target_id, enabled=enabled, active_connection_revision_id=revision
            )
        )
        session.add(
            ExternalAgentConnectionRevision(
                id=revision,
                tenant_id=tenant_id,
                agent_id=target_id,
                endpoint="https://private-endpoint.invalid",
                interface_url="https://private-interface.invalid",
                auth_type="none",
                credential_ciphertext=None,
                agent_card={"name": "Scoring", "description": "Score a lead" if enabled else "private-disabled"},
                capabilities={},
                fingerprint="a" * 64,
                auth_check="not_required",
                created_by=_id(),
                verified_at=naive_utc_now(),
            )
        )
    return target_id


# spec: agent-v2-conversation-runtime/distinguish-external-targets-by-their-configured-names
def test_app_and_workflow_use_the_same_visible_external_labels_and_mention_selectors(launch: _LaunchFixture) -> None:
    """An unavailable namesake cannot affect the visible set. Resolved mentions stay bound to identity."""
    first = _external_target(launch, "Scoring")
    second = _external_target(launch, "Timing")
    disabled = _external_target(launch, "TIMING", enabled=False)
    refs = [{"kind": "external", "agent_id": agent_id} for agent_id in (first, second, disabled)]
    soul = AgentSoulConfig.model_validate({"call_agents": refs})
    app = AgentAppRuntimeBuildContext(
        dify_context=launch.context.dify_context,
        agent_id=launch.context.agent.id,
        agent_config_snapshot_id=launch.context.snapshot.id,
        agent_soul=soul,
        conversation_id=_id(),
        user_query="delegate",
        idempotency_key=_id(),
        binding_id=_id(),
        backend_binding_ref="app-binding",
    )
    prepared = launch.gateway.agent_app(app, granted_upload_ids=frozenset())
    assert prepared is not None
    assert prepared.names == {first: "Scoring", second: "Timing"}
    candidates = AgentCallLayerConfig.model_validate(prepared.layer.config).candidates
    assert {card.target_id: card.name for card in candidates} == prepared.names
    assert all(card.description == "Score a lead\nProvider name: Scoring" for card in candidates)
    assert "private-" not in json.dumps(prepared.layer.config)
    mention = parse_prompt_mentions(f"[§agent:{second}:Scoring§]")[0]
    hidden = parse_prompt_mentions(f"[§agent:{disabled}:private-disabled§]")[0]
    resolve = prepared.mention_resolver(lambda _: "private-fallback")
    assert resolve(mention) == f"Timing (call_agent selector={second})"
    assert resolve(hidden) == "[Unavailable Call Agent]"

    launch.context.snapshot.config_snapshot = AgentSoulConfig.model_validate({"call_agents": refs[::-1]})
    workflow = launch.gateway.workflow(launch.context, soul=soul, granted_upload_ids=frozenset())
    assert workflow is not None
    assert AgentCallLayerConfig.model_validate(workflow.layer.config).candidates == candidates
    assert workflow.mention_resolver(lambda _: None)(mention) == resolve(mention)

    other_actor = replace(
        app,
        dify_context=app.dify_context.model_copy(update={"user_id": _id()}),
        conversation_id=_id(),
        idempotency_key=_id(),
    )
    forbidden = launch.gateway.agent_app(other_actor, granted_upload_ids=frozenset())
    assert forbidden is not None
    assert forbidden.names == {}
    assert AgentCallLayerConfig.model_validate(forbidden.layer.config).candidates == []
    assert forbidden.mention_resolver(lambda _: "private-fallback")(mention) == "[Unavailable Call Agent]"


# spec: agent-v2-conversation-runtime/distinguish-external-targets-by-their-configured-names
def test_colliding_labels_have_stable_distinct_selector_names(launch: _LaunchFixture) -> None:
    """Treat case-only duplicates as ambiguous, reserving even labels that look like a generated alias."""
    first = _external_target(launch, "Scoring")
    second = _external_target(launch, "SCORING")
    reserved_name = f"Scoring (external {first[-8:]})"
    reserved = _external_target(launch, reserved_name)
    refs = [{"kind": "external", "agent_id": agent_id} for agent_id in (first, second, reserved)]
    soul = AgentSoulConfig.model_validate({"call_agents": refs})
    launch.context.snapshot.config_snapshot = soul
    prepared = launch.gateway.workflow(launch.context, soul=soul, granted_upload_ids=frozenset())
    assert prepared is not None
    names = prepared.names
    assert names[reserved] == reserved_name
    assert len({label.casefold() for label in names.values()}) == 3
    assert names[first].startswith("Scoring (")
    assert names[second].startswith("SCORING (")
    assert {
        card.target_id: card.name for card in AgentCallLayerConfig.model_validate(prepared.layer.config).candidates
    } == names
    resolve = prepared.mention_resolver(lambda _: None)
    for agent_id in (first, second, reserved):
        mention = parse_prompt_mentions(f"[§agent:{agent_id}:old§]")[0]
        assert resolve(mention) == f"{names[agent_id]} (call_agent selector={agent_id})"

    launch.context.snapshot.config_snapshot = AgentSoulConfig.model_validate({"call_agents": refs[::-1]})
    replay = launch.gateway.workflow(replace(launch.context, attempt=1), soul=soul, granted_upload_ids=frozenset())
    assert replay is not None
    assert replay.names == names


def test_launch_projects_only_safe_current_card_metadata_and_resolves_mentions_by_stable_identity(
    launch: _LaunchFixture,
) -> None:
    prepared = launch.gateway.workflow(launch.context, soul=launch.soul, granted_upload_ids=frozenset())
    assert prepared is not None
    layer = AgentCallLayerConfig.model_validate(prepared.layer.config)
    assert prepared.layer.name == "agent_call"
    assert len(layer.candidates) == 1
    card = layer.candidates[0]
    assert card.target_id == launch.target_id
    assert card.target_kind.value == "dify"
    assert card.version_id == launch.target_version
    assert card.name == "Current target label"
    assert card.description == "Published release summary"
    assert card.input_modes == ("text/plain", "application/octet-stream")
    assert card.output_modes == ("text/plain",)
    assert [(item.name, item.type, item.required, item.label) for item in card.inputs] == [
        ("order", "file", True, "order"),
        ("note", "text-input", False, "note"),
    ]
    assert [
        (skill.id, skill.name, skill.description, skill.examples, skill.input_modes, skill.output_modes)
        for skill in card.skills
    ] == [("config:delivery", "delivery", "Published delivery skill", (), (), ())]
    assert "private-" not in json.dumps(card.model_dump(mode="json"))
    assert layer.capability not in repr(prepared)
    fallback_calls: list[str] = []

    def fallback(mention: PromptMention) -> str:
        fallback_calls.append(mention.ref_id)
        return "original non-Agent resolution"

    resolve = prepared.mention_resolver(fallback)
    mention = parse_prompt_mentions(f"[§agent:{launch.target_id.upper()}:Stale label§]")[0]
    assert resolve(mention) == f"Current target label (call_agent selector={launch.target_id})"
    missing = parse_prompt_mentions(f"[§agent:{_id()}:Untrusted fallback name§]")[0]
    assert resolve(missing) == "[Unavailable Call Agent]"
    skill = parse_prompt_mentions("[§skill:delivery:Delivery§]")[0]
    assert resolve(skill) == "original non-Agent resolution"
    assert fallback_calls == ["delivery"]


def test_gateway_closes_only_the_admitted_app_task_and_workflow_owner(
    launch: _LaunchFixture, caplog: pytest.LogCaptureFixture
) -> None:
    app_context = AgentAppRuntimeBuildContext(
        dify_context=launch.context.dify_context,
        agent_id=launch.context.agent.id,
        agent_config_snapshot_id=launch.context.snapshot.id,
        agent_soul=launch.soul,
        conversation_id=_id(),
        user_query="delegate",
        idempotency_key=_id(),
        binding_id=_id(),
        backend_binding_ref="app-binding",
        app_task_id=_id(),
    )
    first = launch.gateway.agent_app(app_context, granted_upload_ids=frozenset())
    second = launch.gateway.agent_app(
        replace(app_context, idempotency_key=_id(), app_task_id=_id()), granted_upload_ids=frozenset()
    )
    workflow = launch.gateway.workflow(launch.context, soul=launch.soul, granted_upload_ids=frozenset())
    assert first is not None
    assert second is not None
    assert workflow is not None
    assert app_context.app_task_id is not None
    assert launch.context.workflow_run_id is not None
    scope = first.scope
    workflow_stop = {
        "tenant_id": scope.tenant_id,
        "app_id": scope.app_id,
        "workflow_run_id": launch.context.workflow_run_id,
    }

    # The server-side fence must reject malformed platform identities without
    # taking down the surrounding stop hook or closing authenticated work.
    invalid = "invalid-uuid"
    launch.gateway.close_app_task(
        tenant_id=scope.tenant_id,
        app_id=scope.app_id,
        task_id=invalid,
        principal_kind=scope.principal_kind,
        principal_id=scope.principal_id,
    )
    launch.gateway.close_workflow_run(tenant_id=scope.tenant_id, app_id=scope.app_id, workflow_run_id=invalid)
    assert "Could not close Agent Calls for App task invalid-uuid" in caplog.text
    assert "Could not close Agent Calls for Workflow invalid-uuid" in caplog.text
    with launch.sessions() as session:
        assert session.get_one(AgentCallParentRun, first.scope.parent_run_id).closed_at is None
        assert session.get_one(AgentCallParentRun, workflow.scope.parent_run_id).closed_at is None

    launch.gateway.close_app_task(
        tenant_id=scope.tenant_id,
        app_id=scope.app_id,
        task_id=app_context.app_task_id,
        principal_kind=scope.principal_kind,
        principal_id=scope.principal_id,
    )
    launch.gateway.close_workflow_run(**workflow_stop)
    with launch.sessions() as session:
        assert session.get_one(AgentCallParentRun, first.scope.parent_run_id).closed_at is not None
        assert session.get_one(AgentCallParentRun, second.scope.parent_run_id).closed_at is None
        assert session.get_one(AgentCallParentRun, workflow.scope.parent_run_id).closed_at is not None


def test_gateway_guards_expired_hitl_deadline_invalid_capabilities_and_settlement_errors(
    launch: _LaunchFixture, caplog: pytest.LogCaptureFixture
) -> None:
    empty_soul = AgentSoulConfig.model_validate({})
    app_context = AgentAppRuntimeBuildContext(
        dify_context=launch.context.dify_context,
        agent_id=launch.context.agent.id,
        agent_config_snapshot_id=launch.context.snapshot.id,
        agent_soul=empty_soul,
        conversation_id=_id(),
        user_query="no delegation",
        idempotency_key=_id(),
        binding_id=_id(),
        backend_binding_ref="app-binding",
        app_task_id=_id(),
    )
    # No configured call_agents / allow_temporary -> returns None
    assert launch.gateway.agent_app(app_context, granted_upload_ids=frozenset()) is None
    assert launch.gateway.workflow(launch.context, soul=empty_soul, granted_upload_ids=frozenset()) is None

    # Empty secret -> agent_app / workflow return None and open rejects
    no_secret_gw = AgentCallLaunchGateway(
        calls=launch.gateway._calls,
        parents=launch.gateway._parents,
        configurations=launch.gateway._configurations,
        registrations=launch.gateway._registrations,
        targets=launch.gateway._targets,
        secret="",
        app_timeout=60.0,
        workflow_timeout=60.0,
    )
    assert no_secret_gw.workflow(launch.context, soul=launch.soul, granted_upload_ids=frozenset()) is None
    with pytest.raises(CallNotFoundError, match="parent_unavailable"):
        no_secret_gw.open(f"{_id()}.00", _id())

    # Invalid capability UUID, forged signature, and malformed run_id all raise parent_unavailable
    with pytest.raises(CallNotFoundError, match="parent_unavailable"):
        launch.gateway.open("not-a-uuid.sig", _id())
    with pytest.raises(CallNotFoundError, match="parent_unavailable"):
        launch.gateway.open(f"{_id()}.forged", _id())
    with pytest.raises(CallNotFoundError, match="parent_unavailable"):
        launch.gateway.open(launch.gateway._sign(_id()), "not-a-run-uuid")

    # HITL-resumed workflow with created_at older than workflow_timeout falls back to fresh window
    assert launch.context.workflow_run_id is not None
    with launch.sessions.begin() as session:
        wf_run = session.get_one(WorkflowRun, launch.context.workflow_run_id)
        wf_run.created_at = naive_utc_now() - timedelta(hours=2)
    resumed = launch.gateway.workflow(
        replace(launch.context, attempt=7), soul=launch.soul, granted_upload_ids=frozenset()
    )
    assert resumed is not None
    assert resumed.thinking() is None
    resumed.bind_tracing(None)

    # Acknowledge + close succeed cleanly and swallow/log internal failures when parent is deleted
    native_run = _id()
    resumed.acknowledge(native_run, SessionSnapshot(layers={}))
    resumed.close()
    with launch.sessions.begin() as session:
        row = session.get_one(AgentCallParentRun, resumed.scope.parent_run_id)
        assert row.closed_at is not None
        session.delete(row)

    # _build_launch raises parent_unavailable if parent config cannot be loaded
    with pytest.raises(CallNotFoundError, match="parent_unavailable"):
        launch.gateway._build_launch(resumed.scope)

    # _acknowledge / _close log warnings instead of raising when backing rows disappear
    bad_snapshot = SessionSnapshot(
        layers={"agent_call": {"run_id": native_run, "receipts": [{"call_id": _id(), "delivery_token": _id()}]}}
    )
    resumed.acknowledge(native_run, bad_snapshot)
    resumed.close()
    assert "Could not acknowledge Agent Call delivery" in caplog.text
    assert "Could not close Agent Call parent" in caplog.text
