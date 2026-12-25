"""Resolve a log's durable source before reading its Agent Call exchange."""

import json
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import ColumnElement, Select, String, cast, func, or_, select
from sqlalchemy.orm import Session, aliased, sessionmaker

from enums.creator import CreatorUserRole
from graphon.enums import BuiltinNodeTypes
from libs.datetime_utils import ensure_aware_utc
from models.agent import Agent, AgentKind, AgentStatus, WorkflowAgentNodeBinding
from models.agent_call import AgentCall, AgentCallContext, AgentCallExecutionUsage, AgentCallParentRun
from models.enums import WorkflowRunTriggeredFrom
from models.model import Conversation, Message
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
)
from repositories.agent.agent_runtime_app import find_existing_agent_runtime_app
from repositories.agent_calls.tracing import native_usage_view
from services.agent_calls.contracts import (
    CallNotFoundError,
    CallStatus,
    ParentScope,
    ParentSurface,
    PrincipalKind,
    TargetKind,
)
from services.agent_calls.logs import PreviewCallStatus, PreviewCallStatusPage
from services.agent_calls.trace_facts import AgentCallUsageView

from .repository import _scope_from_row
from .runtime_registration import agent_app_call_root_id
from .workflow_logs import find_debug_workflow_id, find_logged_run, workflow_attempt_ids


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
class CallLogOwner:
    scope: ParentScope
    message_id: str | None


@dataclass(frozen=True, slots=True)
class WorkflowCallNode:
    """The retained address and display label for an Agent node with Calls."""

    node_execution_id: str
    node_id: str
    title: str


def _workflow_call_parents(
    tenant_id: str, app_id: str, root_run_id: str, workflow_run_id: str | None
) -> Select[tuple[AgentCallParentRun]]:
    """Select only direct Workflow Parents in one tenant, app, and root run."""
    return select(AgentCallParentRun).where(
        AgentCallParentRun.tenant_id == tenant_id,
        AgentCallParentRun.app_id == app_id,
        AgentCallParentRun.root_run_id == root_run_id,
        AgentCallParentRun.workflow_run_id == workflow_run_id,
        AgentCallParentRun.parent_call_id.is_(None),
        AgentCallParentRun.surface == ParentSurface.WORKFLOW,
    )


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
            target = find_existing_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            if target is None:
                raise CallNotFoundError("call_log_unavailable")
            _, app = target
            if not session.scalar(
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
        """Bind the persisted node and its attempts to one published Workflow run or Chatflow turn."""
        with self._sessions() as session:
            run = find_logged_run(session, tenant_id, app_id, workflow_run_id)
            if run is None:
                raise CallNotFoundError("call_log_unavailable")
            row = session.execute(
                select(WorkflowNodeExecutionModel.id, WorkflowNodeExecutionModel.node_execution_id).where(
                    WorkflowNodeExecutionModel.id == execution_id, *run.node_filters()
                )
            ).one_or_none()
            if row is None:
                raise CallNotFoundError("call_log_unavailable")
            return self._workflow_scopes(
                session, tenant_id, app_id, workflow_run_id, row.id, row.node_execution_id, *run.turn_filters()
            )

    def workflow_call_nodes(self, *, tenant_id: str, app_id: str, workflow_run_id: str) -> tuple[WorkflowCallNode, ...]:
        """List Agent node addresses with direct Calls for one admitted Workflow log.

        Return detached addresses in execution order, including an empty list for a
        real logged run without Calls. A run outside the scoped Logs is unavailable.
        """
        with self._sessions() as session:
            run = find_logged_run(session, tenant_id, app_id, workflow_run_id)
            if run is None:
                raise CallNotFoundError("call_log_unavailable")
            recorded_parents = set(
                session.scalars(
                    _workflow_call_parents(tenant_id, app_id, workflow_run_id, workflow_run_id)
                    .with_only_columns(AgentCallParentRun.parent_node_execution_id)
                    .where(
                        *run.turn_filters(),
                        AgentCallParentRun.parent_node_execution_id.is_not(None),
                        select(1)
                        .where(
                            AgentCall.parent_run_id == AgentCallParentRun.id,
                            AgentCall.tenant_id == tenant_id,
                            AgentCall.root_run_id == workflow_run_id,
                        )
                        .exists(),
                    )
                    .distinct()
                )
            )
            if not recorded_parents:
                return ()
            nodes = session.execute(
                select(
                    WorkflowNodeExecutionModel.id,
                    WorkflowNodeExecutionModel.node_execution_id,
                    WorkflowNodeExecutionModel.node_id,
                    WorkflowNodeExecutionModel.title,
                )
                .where(*run.node_filters(), WorkflowNodeExecutionModel.node_type == BuiltinNodeTypes.AGENT)
                .order_by(WorkflowNodeExecutionModel.index, WorkflowNodeExecutionModel.id)
            ).all()
            return tuple(
                WorkflowCallNode(node.id, node.node_id, node.title)
                for node in nodes
                if not recorded_parents.isdisjoint(workflow_attempt_ids(node.id, node.node_execution_id))
            )

    def preview_statuses(
        self, *, tenant_id: str, app_id: str, run_id: str, account_id: str, limit: int, after_call_id: str | None
    ) -> PreviewCallStatusPage:
        """Read direct child state for one authorized draft execution, including late stop confirmations.

        The Console admits test access and bounds the page size. A missing or mismatched
        run or cursor is indistinguishable from an unknown resource. No writes, remote
        lookups or private payloads are needed, even after the parent has closed.
        """
        with self._sessions() as session:
            workflow_id = find_debug_workflow_id(
                session, tenant_id=tenant_id, app_id=app_id, run_id=run_id, account_id=account_id
            )
            if workflow_id is None:
                raise CallNotFoundError("preview_unavailable")

            node = WorkflowNodeExecutionModel
            parent = AgentCallParentRun
            # A graph attempt can be recorded as UUID hex. Single-node tests and
            # attempts in other runs must not contribute even if node IDs coincide.
            attempt = parent.parent_node_execution_id
            stmt = (
                _workflow_call_parents(tenant_id, app_id, run_id, run_id)
                .select_from(parent)
                .join(AgentCall, AgentCall.parent_run_id == parent.id)
                .join(
                    node,
                    or_(
                        node.id == attempt,
                        func.lower(func.replace(node.node_execution_id, "-", ""))
                        == func.replace(cast(attempt, String), "-", ""),
                    ),
                )
                .where(
                    parent.principal_kind == PrincipalKind.ACCOUNT,
                    parent.principal_id == account_id,
                    parent.conversation_id.is_(None),
                    parent.source_message_id.is_(None),
                    node.tenant_id == tenant_id,
                    node.app_id == app_id,
                    node.workflow_id == workflow_id,
                    node.workflow_run_id == run_id,
                    node.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                    node.node_type == BuiltinNodeTypes.AGENT,
                    node.created_by_role == CreatorUserRole.ACCOUNT,
                    node.created_by == account_id,
                    AgentCall.tenant_id == tenant_id,
                    AgentCall.root_run_id == run_id,
                )
                .with_only_columns(
                    AgentCall.id,
                    node.node_id,
                    node.id,
                    node.node_execution_id,
                    AgentCall.status,
                    AgentCall.stop_requested_at,
                    AgentCall.stop_confirmed_at,
                    AgentCall.terminal_at,
                )
            )
            if after_call_id is not None:
                if session.scalar(stmt.with_only_columns(AgentCall.id).where(AgentCall.id == after_call_id)) is None:
                    raise CallNotFoundError("preview_unavailable")
                stmt = stmt.where(AgentCall.id > after_call_id)
            rows = session.execute(stmt.order_by(AgentCall.id).limit(limit + 1)).all()
            items = [
                PreviewCallStatus(
                    call_id=call_id,
                    node_id=node_id,
                    node_execution_id=execution_id,
                    graph_node_execution_id=graph_id,
                    status=CallStatus.STOP_UNCONFIRMED
                    if status == CallStatus.STOPPED and confirmed is None
                    else CallStatus(status),
                    stop_requested_at=ensure_aware_utc(requested),
                    stop_confirmed_at=ensure_aware_utc(confirmed),
                    terminal_at=ensure_aware_utc(terminal),
                )
                for call_id, node_id, execution_id, graph_id, status, requested, confirmed, terminal in rows[:limit]
            ]
            return PreviewCallStatusPage(
                workflow_run_id=run_id, items=items, next_call_id=items[-1].call_id if len(rows) > limit else None
            )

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
        *turn_filters: ColumnElement[bool],
    ) -> tuple[ParentScope, ...]:
        """All registered attempts of one node share the log owner's identity."""
        attempt_ids = workflow_attempt_ids(execution_id, graph_execution_id)
        return tuple(
            _scope_from_row(parent)
            for parent in session.scalars(
                _workflow_call_parents(tenant_id, app_id, workflow_run_id or execution_id, workflow_run_id)
                .where(AgentCallParentRun.parent_node_execution_id.in_(attempt_ids), *turn_filters)
                .order_by(AgentCallParentRun.id)
            )
        )

    def native_target(self, *, tenant_id: str, agent_id: str, call_id: str) -> NativeLogTarget:
        """Only a recorded native asset execution is reachable from its target logs."""
        with self._sessions() as session:
            target = find_existing_agent_runtime_app(session, tenant_id=tenant_id, agent_id=agent_id)
            if target is None:
                raise CallNotFoundError("call_log_unavailable")
            _, app = target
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

    def caller_owner(
        self, *, tenant_id: str, target: NativeLogTarget, visible_ids: frozenset[str] | None
    ) -> CallLogOwner | None:
        """Resolve the immediate caller of a verified target, never the conversation's latest parent.

        Use the incoming terminal's own parent run, constrained by its original
        context and the reader's current directory. Missing or inconsistent
        owner data yields no navigation. The caller must authorize the source
        log separately before returning any of these identifiers.
        """
        if visible_ids is not None and not visible_ids:
            return None
        parent = AgentCallParentRun
        context = AgentCallContext
        statement = (
            select(parent)
            .join(AgentCall, AgentCall.parent_run_id == parent.id)
            .join(context, context.id == AgentCall.context_id)
            .join(Agent, Agent.id == parent.parent_agent_id)
            .where(
                AgentCall.id == target.message_id,
                AgentCall.tenant_id == tenant_id,
                AgentCall.context_id == target.conversation_id,
                AgentCall.target_kind == TargetKind.DIFY,
                AgentCall.target_id == target.agent_id,
                AgentCall.terminal_at.is_not(None),
                parent.tenant_id == tenant_id,
                parent.root_run_id == AgentCall.root_run_id,
                context.tenant_id == tenant_id,
                context.target_kind == TargetKind.DIFY,
                context.target_id == target.agent_id,
                context.parent_agent_id == parent.parent_agent_id,
                context.app_id == parent.app_id,
                context.surface == parent.surface,
                context.principal_kind == parent.principal_kind,
                context.principal_id == parent.principal_id,
                context.conversation_id.is_not_distinct_from(parent.conversation_id),
                context.workflow_run_id.is_not_distinct_from(parent.workflow_run_id),
                context.parent_node_execution_id.is_not_distinct_from(parent.parent_node_execution_id),
                Agent.tenant_id == tenant_id,
                Agent.agent_kind == AgentKind.DIFY_AGENT,
                Agent.status == AgentStatus.ACTIVE,
                Agent.archived_at.is_(None),
            )
        )
        if visible_ids is not None:
            statement = statement.where(Agent.id.in_(visible_ids))
        with self._sessions() as session:
            owner = session.scalar(statement)
            return CallLogOwner(_scope_from_row(owner), owner.source_message_id) if owner else None

    def caller_node(self, scope: ParentScope) -> WorkflowCallNode | None:
        """Return a unique logged Agent execution matching this authorized caller and its binding.

        A draft, ambiguous graph attempt or missing historical binding has no
        link. Check the recorded Workflow version and any Chatflow turn owner.
        """
        if not scope.workflow_run_id or not scope.parent_node_execution_id:
            return None
        with self._sessions() as session:
            run = find_logged_run(session, scope.tenant_id, scope.app_id, scope.workflow_run_id)
            if run is None:
                return None
            node = WorkflowNodeExecutionModel
            binding = WorkflowAgentNodeBinding
            rows = session.execute(
                select(node.id, node.node_execution_id, node.node_id, node.title)
                .join(binding, binding.node_id == node.node_id)
                .join(WorkflowRun, WorkflowRun.id == node.workflow_run_id)
                .where(
                    *run.node_filters(),
                    WorkflowRun.tenant_id == scope.tenant_id,
                    WorkflowRun.app_id == scope.app_id,
                    WorkflowRun.workflow_id == run.workflow_id,
                    WorkflowRun.triggered_from != WorkflowRunTriggeredFrom.DEBUGGING,
                    WorkflowRun.version == binding.workflow_version,
                    or_(
                        node.id == scope.parent_node_execution_id,
                        func.lower(func.replace(node.node_execution_id, "-", ""))
                        == scope.parent_node_execution_id.replace("-", "").lower(),
                    ),
                    node.node_type == BuiltinNodeTypes.AGENT,
                    node.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
                    binding.tenant_id == scope.tenant_id,
                    binding.app_id == scope.app_id,
                    binding.workflow_id == run.workflow_id,
                    binding.workflow_version != Workflow.VERSION_DRAFT,
                    binding.agent_id == scope.parent_agent_id,
                )
                .limit(2)
            )
            matches = [
                row
                for row in rows
                if scope.parent_node_execution_id in workflow_attempt_ids(row.id, row.node_execution_id)
            ]
            if len(matches) != 1:
                return None
            row = matches[0]
            if scope not in self._workflow_scopes(
                session,
                scope.tenant_id,
                scope.app_id,
                scope.workflow_run_id,
                row.id,
                row.node_execution_id,
                *run.turn_filters(),
            ):
                return None
            return WorkflowCallNode(row.id, row.node_id, row.title)

    def previous_owner(self, scope: ParentScope, call_id: str) -> CallLogOwner | None:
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
                return CallLogOwner(_scope_from_row(parent), parent.source_message_id)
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
