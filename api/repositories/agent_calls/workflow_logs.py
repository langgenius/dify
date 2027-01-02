"""Resolve the published log shared by Agent Call discovery, details and downloads."""

from contextlib import suppress
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import ColumnElement, String, and_, cast, func, or_, select
from sqlalchemy.orm import Session

from enums.creator import CreatorUserRole
from graphon.enums import BuiltinNodeTypes
from models.agent_call import AgentCallParentRun
from models.enums import ConversationFromSource, InvokeFrom, WorkflowRunTriggeredFrom
from models.model import AppMode, Conversation, Message
from models.workflow import (
    Workflow,
    WorkflowAppLog,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.app.console_repository import find_console_app
from repositories.conversation_access import end_user_turn_owner_matches
from services.agent_calls.contracts import PrincipalKind


def workflow_attempt_ids(execution_id: str, graph_execution_id: str | None) -> set[str]:
    """Resolve the durable record and any UUID used by its graph runtime attempt."""
    attempt_ids = {execution_id}
    if graph_execution_id is not None:
        with suppress(ValueError):
            attempt_ids.add(str(UUID(graph_execution_id)))
    return attempt_ids


@dataclass(frozen=True, slots=True)
class ChatflowActor:
    """The original actor of the published turn, independent of the Console reader."""

    role: CreatorUserRole
    id: str
    principal_kind: PrincipalKind


@dataclass(frozen=True, slots=True)
class LoggedWorkflowRun:
    """A retained Workflow log or one published Chatflow message in a live conversation."""

    tenant_id: str
    app_id: str
    run_id: str
    workflow_id: str
    chatflow_actor: ChatflowActor | None

    def node_filters(self) -> tuple[ColumnElement[bool], ...]:
        node = WorkflowNodeExecutionModel
        filters = (
            node.tenant_id == self.tenant_id,
            node.app_id == self.app_id,
            node.workflow_run_id == self.run_id,
            node.workflow_id == self.workflow_id,
        )
        if self.chatflow_actor is None:
            return filters
        return (
            *filters,
            node.node_type == BuiltinNodeTypes.AGENT,
            node.triggered_from == WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            node.created_by_role == self.chatflow_actor.role,
            node.created_by == self.chatflow_actor.id,
        )

    def turn_filters(self) -> tuple[ColumnElement[bool], ...]:
        """Workflow Parents use the run and node attempt, never an Agent App message owner."""
        if self.chatflow_actor is None:
            return ()
        return (
            AgentCallParentRun.principal_kind == self.chatflow_actor.principal_kind,
            AgentCallParentRun.principal_id == self.chatflow_actor.id,
            AgentCallParentRun.conversation_id.is_(None),
            AgentCallParentRun.source_message_id.is_(None),
        )

    def delivery_filters(self) -> tuple[ColumnElement[bool], ...]:
        """A file URL has no node ID. Rebind its Parent to a retained Agent node in the same query."""
        if self.chatflow_actor is None:
            return ()
        node = WorkflowNodeExecutionModel
        attempt = AgentCallParentRun.parent_node_execution_id
        # Graph attempts may be UUID hex, while the recorded Parent uses a native UUID.
        matching_node = select(1).where(
            *self.node_filters(),
            or_(
                node.id == attempt,
                func.lower(func.replace(node.node_execution_id, "-", ""))
                == func.replace(cast(attempt, String), "-", ""),
            ),
        )
        return (*self.turn_filters(), matching_node.exists())


def _chatflow_sender(app_id: str) -> ColumnElement[bool]:
    """Match the original sender. A Web guest's conversation may since have transferred to an account."""
    return or_(
        and_(
            Message.from_source == ConversationFromSource.CONSOLE,
            Message.from_account_id == WorkflowRun.created_by,
            Message.from_end_user_id.is_(None),
            Conversation.from_account_id == Message.from_account_id,
            Conversation.from_end_user_id.is_(None),
            # OpenAPI writes the subject ID into from_account_id even for EndUser subjects.
            or_(WorkflowRun.created_by_role == CreatorUserRole.ACCOUNT, Message.invoke_from == InvokeFrom.OPENAPI),
        ),
        and_(
            Message.from_source == ConversationFromSource.API,
            Message.from_end_user_id == WorkflowRun.created_by,
            Message.from_account_id.is_(None),
            WorkflowRun.created_by_role == CreatorUserRole.END_USER,
            end_user_turn_owner_matches(app_id),
        ),
    )


def find_debug_workflow_id(
    session: Session, *, tenant_id: str, app_id: str, run_id: str, account_id: str
) -> str | None:
    """Return the draft for an admitted test initiator, or None for any mismatched owner or source.

    An ended run remains readable. Never infer ownership from an app's most recent run.
    """
    app = find_console_app(session, workspace_id=tenant_id, app_id=app_id)
    if app is None or app.mode not in (AppMode.WORKFLOW, AppMode.ADVANCED_CHAT):
        return None
    expected_type = WorkflowType.CHAT if app.mode == AppMode.ADVANCED_CHAT else WorkflowType.WORKFLOW
    return session.scalar(
        select(WorkflowRun.workflow_id)
        .join(Workflow, Workflow.id == WorkflowRun.workflow_id)
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.tenant_id == tenant_id,
            WorkflowRun.app_id == app_id,
            WorkflowRun.type == expected_type,
            WorkflowRun.version == Workflow.VERSION_DRAFT,
            WorkflowRun.triggered_from == WorkflowRunTriggeredFrom.DEBUGGING,
            WorkflowRun.created_by_role == CreatorUserRole.ACCOUNT,
            WorkflowRun.created_by == account_id,
            Workflow.tenant_id == tenant_id,
            Workflow.app_id == app_id,
            Workflow.type == expected_type,
            Workflow.version == Workflow.VERSION_DRAFT,
        )
    )


def find_logged_run(session: Session, tenant_id: str, app_id: str, run_id: str) -> LoggedWorkflowRun | None:
    """Select the log source by the admitted app's mode. Never fall back to the other source."""
    app = find_console_app(session, workspace_id=tenant_id, app_id=app_id)
    if app is None:
        return None
    run = select(WorkflowRun.workflow_id).where(
        WorkflowRun.id == run_id, WorkflowRun.tenant_id == tenant_id, WorkflowRun.app_id == app_id
    )
    if app.mode == AppMode.WORKFLOW:
        workflow_id = session.scalar(
            run.where(
                select(1)
                .where(
                    WorkflowAppLog.workflow_run_id == WorkflowRun.id,
                    WorkflowAppLog.tenant_id == tenant_id,
                    WorkflowAppLog.app_id == app_id,
                )
                .exists()
            )
        )
        return LoggedWorkflowRun(tenant_id, app_id, run_id, workflow_id, None) if workflow_id else None
    if app.mode != AppMode.ADVANCED_CHAT:
        return None

    # Message.workflow_run_id is the durable turn boundary. A conversation may span
    # many published versions, so never compare with the app's latest workflow ID.
    turns = session.execute(
        run.add_columns(WorkflowRun.created_by_role, WorkflowRun.created_by, Message.invoke_from)
        .select_from(WorkflowRun)
        .outerjoin(Workflow, Workflow.id == WorkflowRun.workflow_id)
        .join(Message, Message.workflow_run_id == WorkflowRun.id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            WorkflowRun.type == WorkflowType.CHAT,
            WorkflowRun.triggered_from == WorkflowRunTriggeredFrom.APP_RUN,
            WorkflowRun.version.not_in(("", Workflow.VERSION_DRAFT)),
            # A retired published version can be removed independently of its execution logs.
            or_(
                Workflow.id.is_(None),
                and_(
                    Workflow.tenant_id == tenant_id,
                    Workflow.app_id == app_id,
                    Workflow.type == WorkflowType.CHAT,
                    Workflow.version == WorkflowRun.version,
                ),
            ),
            Message.app_id == app_id,
            Message.app_mode == AppMode.ADVANCED_CHAT,
            Message.invoke_from != InvokeFrom.DEBUGGER,
            Conversation.app_id == app_id,
            Conversation.mode == AppMode.ADVANCED_CHAT,
            Conversation.is_deleted.is_(False),
            Conversation.invoke_from != InvokeFrom.DEBUGGER,
            Conversation.from_source == Message.from_source,
            _chatflow_sender(app_id),
        )
        .limit(2)
    ).all()
    if len(turns) != 1:
        return None
    (turn,) = turns
    # The graph runs OpenAPI as an EndUser even when the calling subject is an Account.
    kind = PrincipalKind.END_USER if turn.invoke_from == InvokeFrom.OPENAPI else PrincipalKind(turn.created_by_role)
    return LoggedWorkflowRun(
        tenant_id, app_id, run_id, turn.workflow_id, ChatflowActor(turn.created_by_role, turn.created_by, kind)
    )
