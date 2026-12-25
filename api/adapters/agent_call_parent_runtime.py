"""Map server-resolved Agent App and Workflow runtime builds to durable Parent authority."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, TypedDict
from uuid import UUID

from adapters.agent_call_parent import parent_call_config_from_soul
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from models.agent_config_entities import AgentSoulConfig
from services.agent_calls.contracts import (
    InvalidAgentCallError,
    ParentEntryPoint,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PrincipalKind,
    TemporaryCallConfiguration,
)
from services.agent_calls.service import AgentCallService

if TYPE_CHECKING:
    from core.app.apps.agent_app.runtime_request_builder import AgentAppRuntimeBuildContext
    from core.workflow.nodes.agent_v2.runtime_request_builder import WorkflowAgentRuntimeBuildContext

_END_USER_ENTRIES = {
    InvokeFrom.SERVICE_API: ParentEntryPoint.SERVICE_API,
    InvokeFrom.MCP: ParentEntryPoint.MCP,
    InvokeFrom.OPENAPI: ParentEntryPoint.OPENAPI,
    InvokeFrom.WEB_APP: ParentEntryPoint.WEB_APP,
    InvokeFrom.TRIGGER: ParentEntryPoint.TRIGGER,
}


class AgentCallParentRuntime:
    """Register only from the API's admitted runtime, before enabling delegation for that run."""

    def __init__(self, calls: AgentCallService) -> None:
        """Use the production Call service for both entry surfaces."""
        self._calls = calls

    def register_agent_app(
        self,
        context: AgentAppRuntimeBuildContext,
        *,
        backend_run_id: str,
        deadline_at: datetime,
        granted_upload_ids: frozenset[str] = frozenset(),
        temporary_configuration: TemporaryCallConfiguration | None = None,
    ) -> ParentScope:
        """Freeze the admitted conversation's actual Soul, not the App's latest draft.

        Only uploads authorized for this execution by its input path belong in
        the grant set. Neither caller input nor native run metadata constructs
        the actor or configuration authority.
        """
        run_id = _runtime_id(backend_run_id)
        scope = ParentScope(
            **_identity(context.dify_context),
            root_run_id=run_id,
            parent_run_id=run_id,
            parent_agent_id=context.agent_id,
            surface=ParentSurface.AGENT_APP,
            conversation_id=context.conversation_id,
        )
        config = parent_call_config_from_soul(
            configuration_id=context.agent_config_snapshot_id,
            soul=context.agent_soul,
            granted_upload_ids=granted_upload_ids,
            temporary_configuration=temporary_configuration,
            entry_point=_END_USER_ENTRIES.get(context.dify_context.invoke_from),
        )
        try:
            source_message_id = str(UUID(context.idempotency_key))
        except ValueError:
            source_message_id = None
        self._calls.register_parent(
            ParentRegistration(
                scope,
                deadline_at,
                config=config,
                app_task_id=context.app_task_id,
                source_message_id=source_message_id,
            )
        )
        return scope

    def register_workflow(
        self,
        context: WorkflowAgentRuntimeBuildContext,
        *,
        backend_run_id: str,
        deadline_at: datetime,
        granted_upload_ids: frozenset[str] = frozenset(),
        temporary_configuration: TemporaryCallConfiguration | None = None,
    ) -> ParentScope:
        """Freeze the owned node's actual snapshot and scope it to that node execution."""
        workflow_run_id = context.workflow_run_id
        snapshot = context.snapshot
        runtime = context.dify_context
        single_step_debug = (
            workflow_run_id is None
            and bool(context.node_execution_id)
            and runtime.user_from == UserFrom.ACCOUNT
            and runtime.invoke_from == InvokeFrom.DEBUGGER
        )
        if (
            (workflow_run_id is None and not single_step_debug)
            or snapshot.tenant_id != runtime.tenant_id
            or context.agent.tenant_id != runtime.tenant_id
            or snapshot.agent_id != context.agent.id
            or context.binding.agent_id != context.agent.id
            or context.binding.tenant_id != runtime.tenant_id
            or context.binding.app_id != runtime.app_id
            or context.binding.workflow_id != context.workflow_id
            or context.binding.node_id != context.node_id
        ):
            raise InvalidAgentCallError("parent_binding_unavailable")
        scope = ParentScope(
            **_identity(runtime),
            root_run_id=workflow_run_id or context.node_execution_id,
            parent_run_id=_runtime_id(backend_run_id),
            parent_agent_id=context.agent.id,
            surface=ParentSurface.WORKFLOW,
            workflow_run_id=workflow_run_id,
            parent_node_execution_id=context.node_execution_id,
        )
        config = parent_call_config_from_soul(
            configuration_id=snapshot.id,
            soul=AgentSoulConfig.model_validate(snapshot.config_snapshot_dict),
            granted_upload_ids=granted_upload_ids,
            temporary_configuration=temporary_configuration,
            entry_point=_END_USER_ENTRIES.get(runtime.invoke_from),
        )
        self._calls.register_parent(ParentRegistration(scope, deadline_at, config=config))
        return scope


def _runtime_id(value: str) -> str:
    """Normalize native backend hex IDs to the UUID form used by Call ownership."""
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise InvalidAgentCallError("invalid_parent_run_id") from exc


class _RuntimeIdentity(TypedDict):
    tenant_id: str
    app_id: str
    principal_kind: PrincipalKind
    principal_id: str


def _identity(context: DifyRunContext) -> _RuntimeIdentity:
    """Use the server-admitted execution actor on both surfaces."""
    return {
        "tenant_id": context.tenant_id,
        "app_id": context.app_id,
        "principal_kind": PrincipalKind.ACCOUNT if context.user_from == UserFrom.ACCOUNT else PrincipalKind.END_USER,
        "principal_id": context.user_id,
    }
