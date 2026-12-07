"""Resolve a log's durable source before reading its Agent Call exchange."""

import json
from contextlib import suppress
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased, sessionmaker

from models.agent_call import AgentCall, AgentCallExecutionUsage, AgentCallParentRun
from models.model import Conversation, Message
from models.workflow import (
    Workflow,
    WorkflowAppLog,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
)
from repositories.agent.agent_runtime_app import find_existing_agent_runtime_app
from repositories.agent_calls.tracing import native_usage_view
from services.agent_calls.contracts import CallNotFoundError, CallStatus, ParentScope, ParentSurface, TargetKind
from services.agent_calls.trace_facts import AgentCallUsageView

from .repository import _scope_from_row
from .runtime_registration import agent_app_call_root_id


@dataclass(frozen=True, slots=True)
class NativeLogTarget:
    agent_id: str
    conversation_id: str
    message_id: str
    execution_id: str
    status: CallStatus
    scope: ParentScope | None
    usage: AgentCallUsageView | None = None


@dataclass(frozen=True, slots=True)
class PreviousLogOwner:
    scope: ParentScope
    message_id: str | None


class AgentCallLogSources:
    """Anchor a Console resource to the accepted App message or Workflow node execution."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def app_message(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        conversation_id: str,
        message_id: str,
    ) -> tuple[ParentScope, ...]:
        """A real, undeleted Agent App message can have an empty Call history."""
        with self._sessions() as session:
            app = find_existing_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            if app is None or not session.scalar(
                select(Message.id)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(
                    Message.id == message_id,
                    Message.app_id == app.id,
                    Conversation.id == conversation_id,
                    Conversation.app_id == app.id,
                    Conversation.is_deleted.is_(False),
                )
            ):
                raise CallNotFoundError("call_log_unavailable")
            app_message_root = agent_app_call_root_id(app.id, message_id)
            parent = session.scalar(
                select(AgentCallParentRun).where(
                    AgentCallParentRun.id == app_message_root,
                    AgentCallParentRun.root_run_id == app_message_root,
                    AgentCallParentRun.tenant_id == tenant_id,
                    AgentCallParentRun.surface == ParentSurface.AGENT_APP,
                    AgentCallParentRun.app_id == app.id,
                    AgentCallParentRun.parent_agent_id == agent_id,
                    AgentCallParentRun.conversation_id == conversation_id,
                    AgentCallParentRun.parent_call_id.is_(None),
                )
            )
            return (_scope_from_row(parent),) if parent is not None else ()

    def workflow_node(
        self, *, tenant_id: str, app_id: str, workflow_run_id: str, execution_id: str
    ) -> tuple[ParentScope, ...]:
        """Resolve one node under an existing published Workflow log in the requested App."""
        with self._sessions() as session:
            row = session.execute(
                select(WorkflowNodeExecutionModel.id, WorkflowNodeExecutionModel.node_execution_id)
                .join(WorkflowRun, WorkflowRun.id == WorkflowNodeExecutionModel.workflow_run_id)
                .join(WorkflowAppLog, WorkflowAppLog.workflow_run_id == WorkflowRun.id)
                .where(
                    WorkflowNodeExecutionModel.id == execution_id,
                    WorkflowNodeExecutionModel.tenant_id == tenant_id,
                    WorkflowNodeExecutionModel.app_id == app_id,
                    WorkflowRun.id == workflow_run_id,
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                    WorkflowRun.workflow_id == WorkflowNodeExecutionModel.workflow_id,
                    WorkflowAppLog.tenant_id == tenant_id,
                    WorkflowAppLog.app_id == app_id,
                )
                .limit(1)
            ).one_or_none()
            if row is None:
                raise CallNotFoundError("call_log_unavailable")
            return self._workflow_scopes(session, tenant_id, app_id, workflow_run_id, row.id, row.node_execution_id)

    def draft_node(self, *, tenant_id: str, app_id: str, node_id: str, execution_id: str) -> tuple[ParentScope, ...]:
        """Resolve the exact execution in the current draft and its actual owning Workflow run."""
        with self._sessions() as session:
            row = session.execute(
                select(
                    WorkflowNodeExecutionModel.id,
                    WorkflowNodeExecutionModel.workflow_run_id,
                    WorkflowNodeExecutionModel.node_execution_id,
                )
                .join(Workflow, Workflow.id == WorkflowNodeExecutionModel.workflow_id)
                .where(
                    WorkflowNodeExecutionModel.id == execution_id,
                    WorkflowNodeExecutionModel.tenant_id == tenant_id,
                    WorkflowNodeExecutionModel.app_id == app_id,
                    WorkflowNodeExecutionModel.node_id == node_id,
                    WorkflowNodeExecutionModel.triggered_from.in_(
                        (
                            WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
                            WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                        )
                    ),
                    Workflow.tenant_id == tenant_id,
                    Workflow.app_id == app_id,
                    Workflow.version == Workflow.VERSION_DRAFT,
                )
            ).one_or_none()
            if row is None:
                raise CallNotFoundError("call_log_unavailable")
            return self._workflow_scopes(session, tenant_id, app_id, row.workflow_run_id, row.id, row.node_execution_id)

    @staticmethod
    def _workflow_scopes(
        session: Session,
        tenant_id: str,
        app_id: str,
        workflow_run_id: str | None,
        execution_id: str,
        graph_execution_id: str | None,
    ) -> tuple[ParentScope, ...]:
        """All registered attempts of one node share the log owner's identity."""
        attempt_ids = {execution_id}
        if graph_execution_id is not None:
            with suppress(ValueError):
                attempt_ids.add(str(UUID(graph_execution_id)))
        return tuple(
            _scope_from_row(parent)
            for parent in session.scalars(
                select(AgentCallParentRun)
                .where(
                    AgentCallParentRun.tenant_id == tenant_id,
                    AgentCallParentRun.app_id == app_id,
                    AgentCallParentRun.root_run_id == (workflow_run_id or execution_id),
                    AgentCallParentRun.workflow_run_id == workflow_run_id,
                    AgentCallParentRun.parent_node_execution_id.in_(attempt_ids),
                    AgentCallParentRun.parent_call_id.is_(None),
                    AgentCallParentRun.surface == ParentSurface.WORKFLOW,
                )
                .order_by(AgentCallParentRun.id)
            )
        )

    def native_target(self, *, tenant_id: str, agent_id: str, call_id: str) -> NativeLogTarget:
        """Only a recorded native asset execution is reachable from its target logs."""
        with self._sessions() as session:
            app = find_existing_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            if app is None:
                raise CallNotFoundError("call_log_unavailable")
            row = session.execute(
                select(AgentCall, Message.message_metadata)
                .join(Message, Message.id == AgentCall.id)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(
                    AgentCall.id == call_id,
                    AgentCall.tenant_id == tenant_id,
                    AgentCall.target_kind == TargetKind.DIFY,
                    AgentCall.target_id == agent_id,
                    AgentCall.context_id == Conversation.id,
                    Message.app_id == app.id,
                    Conversation.app_id == app.id,
                    Conversation.is_deleted.is_(False),
                )
            ).one_or_none()
            if row is None or not (execution_id := _verified_native_execution(*row)):
                raise CallNotFoundError("call_log_unavailable")
            call = row[0]
            parent = session.scalar(
                select(AgentCallParentRun).where(
                    AgentCallParentRun.id == call.id,
                    AgentCallParentRun.parent_call_id == call.id,
                    AgentCallParentRun.tenant_id == tenant_id,
                    AgentCallParentRun.app_id == app.id,
                    AgentCallParentRun.root_run_id == call.root_run_id,
                    AgentCallParentRun.parent_agent_id == agent_id,
                    AgentCallParentRun.surface == ParentSurface.AGENT_APP,
                    AgentCallParentRun.conversation_id == call.context_id,
                    AgentCallParentRun.native_run_id == execution_id,
                )
            )
            assert call.context_id is not None
            fact = session.get(AgentCallExecutionUsage, (tenant_id, execution_id))
            return NativeLogTarget(
                agent_id,
                call.context_id,
                call.id,
                execution_id,
                CallStatus(call.status),
                _scope_from_row(parent) if parent is not None else None,
                native_usage_view(fact, TargetKind.DIFY) if fact is not None and fact.call_id == call.id else None,
            )

    def call_owner(self, scopes: tuple[ParentScope, ...], call_id: str) -> ParentScope:
        """A detail ID must be a direct Call in one of the already admitted attempts."""
        if scopes:
            choices = {scope.parent_run_id: scope for scope in scopes}
            with self._sessions() as session:
                parent_id = session.scalar(
                    select(AgentCall.parent_run_id).where(
                        AgentCall.id == call_id,
                        AgentCall.tenant_id == scopes[0].tenant_id,
                        AgentCall.root_run_id == scopes[0].root_run_id,
                        AgentCall.parent_run_id.in_(choices),
                    )
                )
                if parent_id is not None:
                    return choices[parent_id]
        raise CallNotFoundError("call_log_unavailable")

    def previous_owner(self, scope: ParentScope, call_id: str) -> PreviousLogOwner | None:
        """Resolve only the exact predecessor of this admitted Call in the same context."""
        earlier = aliased(AgentCall)
        with self._sessions() as session:
            parent = session.scalar(
                select(AgentCallParentRun)
                .join(earlier, earlier.parent_run_id == AgentCallParentRun.id)
                .join(AgentCall, AgentCall.previous_call_id == earlier.id)
                .where(
                    AgentCall.id == call_id,
                    AgentCall.tenant_id == scope.tenant_id,
                    AgentCall.root_run_id == scope.root_run_id,
                    AgentCall.parent_run_id == scope.parent_run_id,
                    earlier.tenant_id == scope.tenant_id,
                    earlier.context_id == AgentCall.context_id,
                    earlier.target_id == AgentCall.target_id,
                    earlier.target_kind == AgentCall.target_kind,
                    AgentCallParentRun.tenant_id == scope.tenant_id,
                    AgentCallParentRun.root_run_id == earlier.root_run_id,
                    AgentCallParentRun.principal_kind == scope.principal_kind,
                    AgentCallParentRun.principal_id == scope.principal_id,
                )
            )
            if parent is not None:
                return PreviousLogOwner(_scope_from_row(parent), parent.source_message_id)
            return None


def _verified_native_execution(call: AgentCall, metadata: str | None) -> str | None:
    """Match the terminal writer's exact native attempt metadata, including legacy UUID spelling."""
    if call.execution_ref is None or metadata is None:
        return None
    try:
        document = json.loads(metadata)
        association = document.get("agent_call") if isinstance(document, dict) else None
        if not isinstance(association, dict):
            return None
        if any(
            association.get(field) != expected
            for field, expected in (
                ("call_id", call.id),
                ("context_id", call.context_id),
                ("root_run_id", call.root_run_id),
                ("parent_run_id", call.parent_run_id),
                ("snapshot_id", call.snapshot_id),
            )
        ):
            return None
        logged_run = association.get("native_run_id")
        if isinstance(logged_run, str) and (execution_id := UUID(logged_run)) == UUID(call.execution_ref):
            return str(execution_id)
    except ValueError:
        return None
    return None
