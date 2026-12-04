"""Real Workflow launch registration and release Card projection, without child dispatch."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import override
from uuid import uuid4

import pytest
from dify_agent.layers.agent_call import AgentCallLayerConfig
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_launch import AgentCallLaunchGateway
from adapters.agent_call_parent_runtime import AgentCallParentRuntime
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
    AgentScope,
    AgentSource,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_call import AgentCall, AgentCallParentRun
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.enums import CreatorUserRole
from models.workflow import WorkflowRun, WorkflowRunTriggeredFrom, WorkflowType
from repositories.agent_call_targets import SQLAlchemyAgentCallTargetStore
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from services.agent.prompt_mentions import PromptMention, parse_prompt_mentions
from services.agent_call_targets.contracts import RuntimeTargetAccess
from services.agent_call_targets.service import RuntimeTargetResolver
from services.agent_calls.contracts import AdmissionRequest, ParentScope, PolicyDecision, QueuedCall, Target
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
