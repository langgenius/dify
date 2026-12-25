"""Freeze Parent authority from real runtime contexts before the registration boundary."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from typing import override
from unittest.mock import Mock, create_autospec
from uuid import UUID, uuid4

import pytest

from adapters.agent_call_parent_runtime import AgentCallParentRuntime
from core.app.apps.agent_app.runtime_request_builder import AgentAppRuntimeBuildContext
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.workflow.nodes.agent_v2.runtime_request_builder import VariablePoolReader, WorkflowAgentRuntimeBuildContext
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from services.agent_calls.contracts import (
    InvalidAgentCallError,
    ParentCallConfig,
    ParentEntryPoint,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PrincipalKind,
    Target,
    TargetKind,
)
from services.agent_calls.service import AgentCallService

_DEADLINE = datetime(2026, 12, 4, 12, tzinfo=UTC)
_NATIVE = Target(TargetKind.DIFY, "11111111-1111-1111-1111-111111111111")
_EXTERNAL = Target(TargetKind.EXTERNAL, "22222222-2222-2222-2222-222222222222")


def _id() -> str:
    return str(uuid4())


def _soul() -> AgentSoulConfig:
    """Use two actual typed candidates and an enabled temporary switch."""
    return AgentSoulConfig.model_validate(
        {
            "prompt": {"system_prompt": "The actual server-selected instructions"},
            "call_agents": [{"agent_id": _NATIVE.id, "kind": "dify"}, {"agent_id": _EXTERNAL.id, "kind": "external"}],
            "allow_temporary_agents": True,
        }
    )


class _UnusedVariables(VariablePoolReader):
    """Registration must not turn mutable workflow variables into configuration or grants."""

    @override
    def get(self, selector: Sequence[str], /) -> None:
        raise AssertionError(f"Registration read mutable variable selector {selector}")

    @override
    def get_by_prefix(self, prefix: str, /) -> Mapping[str, object]:
        raise AssertionError(f"Registration read mutable variable prefix {prefix}")


@dataclass(frozen=True)
class _RegistrationBoundary:
    adapter: AgentCallParentRuntime
    calls: Mock

    def registered(self) -> ParentRegistration:
        """Require exactly one registration and detach the actual argument for assertions."""
        self.calls.register_parent.assert_called_once()
        value = self.calls.register_parent.call_args.args[0]
        assert isinstance(value, ParentRegistration)
        return value


@pytest.fixture
def boundary() -> _RegistrationBoundary:
    calls = create_autospec(AgentCallService, instance=True, spec_set=True)
    return _RegistrationBoundary(AgentCallParentRuntime(calls), calls)


def _app_context(user_from: UserFrom, invoke_from: InvokeFrom) -> AgentAppRuntimeBuildContext:
    """Construct the same frozen context type the Agent App runtime builder consumes."""
    return AgentAppRuntimeBuildContext(
        dify_context=DifyRunContext(
            tenant_id=_id(), app_id=_id(), user_id=_id(), user_from=user_from, invoke_from=invoke_from
        ),
        agent_id=_id(),
        agent_config_snapshot_id=_id(),
        agent_config_version_kind="build_draft",
        agent_soul=_soul(),
        conversation_id=_id(),
        user_query="A material ID in text must not create a grant",
        inputs={"ungranted_upload": _id()},
        idempotency_key=_id(),
        binding_id=_id(),
        backend_binding_ref="unused-runtime-binding",
    )


@pytest.mark.parametrize(
    ("user_from", "invoke_from", "entry"),
    [
        (UserFrom.ACCOUNT, InvokeFrom.DEBUGGER, None),
        (UserFrom.END_USER, InvokeFrom.SERVICE_API, ParentEntryPoint.SERVICE_API),
        (UserFrom.END_USER, InvokeFrom.MCP, ParentEntryPoint.MCP),
        (UserFrom.END_USER, InvokeFrom.OPENAPI, ParentEntryPoint.OPENAPI),
        (UserFrom.END_USER, InvokeFrom.WEB_APP, ParentEntryPoint.WEB_APP),
        (UserFrom.END_USER, InvokeFrom.TRIGGER, ParentEntryPoint.TRIGGER),
        (UserFrom.END_USER, InvokeFrom.EXPLORE, None),
    ],
)
def test_app_registration_preserves_actual_actor_entry_config_and_only_explicit_uploads(
    boundary: _RegistrationBoundary, user_from: UserFrom, invoke_from: InvokeFrom, entry: ParentEntryPoint | None
) -> None:
    context = _app_context(user_from, invoke_from)
    run_id, upload_id = uuid4(), _id()
    grants = frozenset({upload_id})
    scope = boundary.adapter.register_agent_app(
        context, backend_run_id=run_id.hex.upper(), deadline_at=_DEADLINE, granted_upload_ids=grants
    )
    expected = ParentScope(
        tenant_id=context.dify_context.tenant_id,
        app_id=context.dify_context.app_id,
        root_run_id=str(run_id),
        parent_run_id=str(run_id),
        parent_agent_id=context.agent_id,
        principal_kind=PrincipalKind.ACCOUNT if user_from == UserFrom.ACCOUNT else PrincipalKind.END_USER,
        principal_id=context.dify_context.user_id,
        surface=ParentSurface.AGENT_APP,
        conversation_id=context.conversation_id,
    )
    assert scope == expected
    registration = boundary.registered()
    assert registration == ParentRegistration(
        expected,
        _DEADLINE,
        ParentCallConfig(context.agent_config_snapshot_id, frozenset({_NATIVE, _EXTERNAL}), True, grants, entry),
        source_message_id=context.idempotency_key,
    )
    context.agent_soul.call_agents.clear()
    context.agent_soul.allow_temporary_agents = False
    assert registration.config is not None
    assert registration.config.configured_targets == frozenset({_NATIVE, _EXTERNAL})
    assert registration.config.allow_temporary is True
    assert registration.config.granted_upload_ids == grants


def _workflow_context(*, roster: bool, user_from: UserFrom) -> WorkflowAgentRuntimeBuildContext:
    """Use real Agent, binding and snapshot records, including a cross-App roster source."""
    tenant, app, workflow = _id(), _id(), _id()
    agent = Agent(
        tenant_id=tenant,
        name="Actual configured Parent",
        created_by=_id(),
        scope=AgentScope.ROSTER if roster else AgentScope.WORKFLOW_ONLY,
        source=AgentSource.ROSTER if roster else AgentSource.WORKFLOW,
        app_id=_id() if roster else app,
        workflow_id=None if roster else workflow,
        workflow_node_id=None if roster else "agent-node",
    )
    snapshot = AgentConfigSnapshot(tenant_id=tenant, agent_id=agent.id, version=7, config_snapshot=_soul())
    agent.active_config_snapshot_id = _id()
    binding = WorkflowAgentNodeBinding(
        tenant_id=tenant,
        app_id=app,
        workflow_id=workflow,
        workflow_version="draft",
        node_id="agent-node",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT if roster else WorkflowAgentBindingType.INLINE_AGENT,
        agent_id=agent.id,
        current_snapshot_id=_id() if roster else snapshot.id,
        node_job_config=WorkflowNodeJobConfig(workflow_prompt="Keep this task independent of delegation Config"),
    )
    return WorkflowAgentRuntimeBuildContext(
        dify_context=DifyRunContext(
            tenant_id=tenant,
            app_id=app,
            user_id=_id(),
            user_from=user_from,
            invoke_from=InvokeFrom.TRIGGER if user_from == UserFrom.END_USER else InvokeFrom.DEBUGGER,
        ),
        workflow_id=workflow,
        workflow_run_id=_id(),
        node_id="agent-node",
        node_execution_id=_id(),
        variable_pool=_UnusedVariables(),
        binding=binding,
        agent=agent,
        snapshot=snapshot,
        binding_id=_id(),
        backend_binding_ref="unused-runtime-binding",
    )


@pytest.mark.parametrize("roster", [False, True], ids=["inline", "roster"])
@pytest.mark.parametrize("user_from", list(UserFrom))
def test_workflow_registration_uses_resolved_snapshot_and_actual_node_actor_without_reloading_latest(
    boundary: _RegistrationBoundary, roster: bool, user_from: UserFrom
) -> None:
    context = _workflow_context(roster=roster, user_from=user_from)
    run_id, grants = uuid4(), frozenset({_id()})
    scope = boundary.adapter.register_workflow(
        context, backend_run_id=run_id.hex, deadline_at=_DEADLINE, granted_upload_ids=grants
    )
    assert scope == ParentScope(
        tenant_id=context.dify_context.tenant_id,
        app_id=context.dify_context.app_id,
        root_run_id=str(context.workflow_run_id),
        parent_run_id=str(run_id),
        parent_agent_id=context.agent.id,
        principal_kind=PrincipalKind.ACCOUNT if user_from == UserFrom.ACCOUNT else PrincipalKind.END_USER,
        principal_id=context.dify_context.user_id,
        surface=ParentSurface.WORKFLOW,
        workflow_run_id=context.workflow_run_id,
        parent_node_execution_id=context.node_execution_id,
    )
    assert scope.principal_id != context.agent.created_by
    registration = boundary.registered()
    assert registration.scope == scope
    assert registration.deadline_at == _DEADLINE
    assert registration.config == ParentCallConfig(
        context.snapshot.id,
        frozenset({_NATIVE, _EXTERNAL}),
        True,
        grants,
        ParentEntryPoint.TRIGGER if user_from == UserFrom.END_USER else None,
    )
    context.snapshot.config_snapshot = AgentSoulConfig()
    assert registration.config is not None
    assert registration.config.configured_targets == frozenset({_NATIVE, _EXTERNAL})


@pytest.mark.parametrize(
    "field",
    [
        "snapshot_tenant",
        "agent_tenant",
        "snapshot_agent",
        "binding_agent",
        "binding_tenant",
        "binding_app",
        "binding_workflow",
        "binding_node",
    ],
)
def test_workflow_registration_rejects_mismatched_owner_tuple_before_registering(
    boundary: _RegistrationBoundary, field: str
) -> None:
    context = _workflow_context(roster=False, user_from=UserFrom.ACCOUNT)
    foreign_id = _id()
    match field:
        case "snapshot_tenant":
            context.snapshot.tenant_id = foreign_id
        case "agent_tenant":
            context.agent.tenant_id = foreign_id
        case "snapshot_agent":
            context.snapshot.agent_id = foreign_id
        case "binding_agent":
            context.binding.agent_id = foreign_id
        case "binding_tenant":
            context.binding.tenant_id = foreign_id
        case "binding_app":
            context.binding.app_id = foreign_id
        case "binding_workflow":
            context.binding.workflow_id = foreign_id
        case "binding_node":
            context.binding.node_id = foreign_id
    with pytest.raises(InvalidAgentCallError, match="parent_binding_unavailable"):
        boundary.adapter.register_workflow(context, backend_run_id=uuid4().hex, deadline_at=_DEADLINE)
    boundary.calls.register_parent.assert_not_called()


def test_workflow_registration_requires_a_real_workflow_run_identity(boundary: _RegistrationBoundary) -> None:
    # Non-debugger runs without a workflow_run_id must still be rejected.
    end_user_ctx = replace(_workflow_context(roster=False, user_from=UserFrom.END_USER), workflow_run_id=None)
    with pytest.raises(InvalidAgentCallError, match="parent_binding_unavailable"):
        boundary.adapter.register_workflow(end_user_ctx, backend_run_id=uuid4().hex, deadline_at=_DEADLINE)
    boundary.calls.register_parent.assert_not_called()

    # Account single-step debugger runs (workflow_run_id=None, valid node_execution_id) are allowed
    # and anchor root_run_id to node_execution_id (matching AgentCallLogSources._workflow_scopes).
    debug_ctx = replace(_workflow_context(roster=False, user_from=UserFrom.ACCOUNT), workflow_run_id=None)
    scope = boundary.adapter.register_workflow(debug_ctx, backend_run_id=uuid4().hex, deadline_at=_DEADLINE)
    assert scope.workflow_run_id is None
    assert scope.root_run_id == debug_ctx.node_execution_id
    assert scope.parent_node_execution_id == debug_ctx.node_execution_id


@pytest.mark.parametrize("surface", list(ParentSurface))
@pytest.mark.parametrize("run_id", ["", "not-a-native-run-id", "g" * 32])
def test_invalid_native_run_id_never_registers_parent_authority(
    boundary: _RegistrationBoundary, surface: ParentSurface, run_id: str
) -> None:
    attempt = (
        partial(
            boundary.adapter.register_agent_app,
            _app_context(UserFrom.ACCOUNT, InvokeFrom.DEBUGGER),
            backend_run_id=run_id,
            deadline_at=_DEADLINE,
        )
        if surface == ParentSurface.AGENT_APP
        else partial(
            boundary.adapter.register_workflow,
            _workflow_context(roster=False, user_from=UserFrom.ACCOUNT),
            backend_run_id=run_id,
            deadline_at=_DEADLINE,
        )
    )
    with pytest.raises(InvalidAgentCallError, match="invalid_parent_run_id"):
        attempt()
    boundary.calls.register_parent.assert_not_called()


def test_omitted_upload_grants_are_not_inferred_from_context_inputs(boundary: _RegistrationBoundary) -> None:
    context = _app_context(UserFrom.END_USER, InvokeFrom.SERVICE_API)
    scope = boundary.adapter.register_agent_app(context, backend_run_id=str(UUID(int=1)), deadline_at=_DEADLINE)
    assert scope.parent_run_id == str(UUID(int=1))
    registration = boundary.registered()
    assert registration.config is not None
    assert registration.config.granted_upload_ids == frozenset()
