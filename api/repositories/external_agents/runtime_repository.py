"""SQL adapters for durable external execution and context reservation.

Every operation owns a bounded session. Asset-head locks linearize dispatch
against disable/update; tenant locks serialize query-capacity admission. CAS and
unique intent keys protect repeated workers. No network I/O occurs in a session.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import overload
from uuid import uuid4

from pydantic import TypeAdapter
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin
from models.agent import Agent, AgentKind, AgentStatus, WorkflowAgentNodeBinding
from models.agent_call import AgentCall, AgentCallParentRun
from models.enums import AppStatus
from models.external_agent import (
    ExternalAgentCommand,
    ExternalAgentConnectionRevision,
    ExternalAgentContextSlot,
    ExternalAgentFileLease,
    ExternalAgentHead,
    ExternalAgentInvocation,
    ExternalWorkflowBudget,
)
from models.external_agent_trace import ExternalAgentDataTombstone
from models.model import App, Conversation, EndUser
from models.workflow import Workflow, WorkflowNodeExecutionModel, WorkflowPause, WorkflowRun
from repositories.agent_calls.repository import _root_parent, _scope_filters
from repositories.app.tracing_config_repository import trace_settings_from_column
from repositories.external_agents.observability_repository import ExternalObservabilityRepository
from services.agent_calls.contracts import CallStatus, DispatchInput, ParentScope, TargetKind
from services.agent_calls.external_contracts import ExternalCallSnapshot, ExternalCallState
from services.external_agents.agent_call_trace import CALL_TRACE_CONTENT_KEY
from services.external_agents.context_service import context_key
from services.external_agents.contracts import ExternalOrigin
from services.external_agents.invocation_agg import ExternalInvocationAgg, remote_state
from services.external_agents.io_contracts import ExternalActorRole, JsonObject, JsonValue
from services.external_agents.observability import ExternalObservabilityError
from services.external_agents.protocol import (
    PROFILE_VERSION,
    TRACEABILITY_URI,
    ConnectionSpec,
    NoAuth,
    SealedBearerAuth,
)
from services.external_agents.runtime_contracts import (
    OVERVIEW_TEST_FILE_RESULTS,
    CancelState,
    CommandDraft,
    CommandKind,
    ContextBusyError,
    ContextKey,
    ContextSlot,
    ExecutionIdentity,
    Invocation,
    InvocationDraft,
    LeasedCommand,
    LocalState,
    RuntimeConflictError,
    RuntimeError,
    RuntimeScope,
    RuntimeSettings,
    SubmissionState,
    WaitPolicy,
    WorkflowExecutionFence,
)
from services.external_agents.traceability import ReportedCallUsage

logger = logging.getLogger(__name__)

_INVOCATION = TypeAdapter(Invocation)
_CALL_OBSERVATION = TypeAdapter(ExternalCallSnapshot)
_CALL_FINAL = frozenset((ExternalCallState.SUCCEEDED, ExternalCallState.FAILED, ExternalCallState.CANCELLED))
CALL_FILES_PENDING = "external_file_handoff_pending"
_RUNTIME_SCOPE = TypeAdapter(RuntimeScope)
_TERMINAL = frozenset({"completed", "canceled", "failed", "rejected"})
_USER_STOP_ERRORS = frozenset(
    {
        "User requested stop",
        "Aborted: User requested stop",
        "Stopped by user.",
    }
)


def _db_time(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo is not None else value


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _key(value: object) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def context_slot_key(key: ContextKey) -> str:
    """Hash a complete value scope; no credential or page-selected reference enters it."""
    return _key(asdict(key))


def _snapshot(value: Invocation) -> dict:
    if value.terminal_receipt is not None:
        raise RuntimeError("unsafe_runtime_snapshot", "Wire receipts must not be persisted in runtime state.")
    for part in value.parts:
        text = (
            set(part).issubset({"text", "mediaType"})
            and isinstance(part.get("text"), str)
            and part.get("mediaType", "text/plain") == "text/plain"
        )
        marker = part.get("fileRef")
        reference = (
            set(part) == {"fileRef"}
            and isinstance(marker, dict)
            and set(marker).issubset({"file_id", "kind"})
            and isinstance(marker.get("file_id"), str)
            and bool(marker.get("file_id"))
            and marker.get("kind", "upload") in {"upload", "tool", "datasource"}
        )
        if not text and not reference:
            raise RuntimeError("unsafe_runtime_snapshot", "Only text and authorized FileRef markers may be persisted.")
    return _INVOCATION.dump_python(value, mode="json")


@dataclass(frozen=True, slots=True)
class AgentCallInvocation:
    """A Call-owned durable Invocation and its safe observable snapshot."""

    invocation: Invocation
    observation: ExternalCallSnapshot


def _call_runtime_scope(scope: ParentScope) -> RuntimeScope:
    return RuntimeScope(
        tenant_id=scope.tenant_id,
        app_id=scope.app_id,
        initiator_id=scope.principal_id,
        actor_role=ExternalActorRole(scope.principal_kind.value),
        origin=ExternalOrigin.AGENT_CALL,
    )


class ExternalRuntimeRepository:
    """Implements InvocationStore, ContextStore and RuntimeConnectionReader."""

    def __init__(self, sessions: sessionmaker[Session], settings: RuntimeSettings) -> None:
        self._sessions = sessions
        self._settings = settings

    @staticmethod
    def _owner(session: Session, scope: RuntimeScope) -> None:
        """Reconstruct caller membership after every asynchronous/payload boundary."""
        if (
            session.scalar(
                select(ExternalAgentDataTombstone.id)
                .where(
                    ExternalAgentDataTombstone.tenant_id == scope.tenant_id,
                    or_(
                        (ExternalAgentDataTombstone.owner_kind == "tenant")
                        & (ExternalAgentDataTombstone.owner_id == scope.tenant_id),
                        (ExternalAgentDataTombstone.owner_kind == "app")
                        & (ExternalAgentDataTombstone.owner_id == scope.app_id),
                    ),
                )
                .limit(1)
            )
            is not None
        ):
            raise RuntimeError("parent_deleted", "The external execution parent has been deleted.")
        if scope.app_id is None and scope.origin != "overview_test":
            raise RuntimeError("permission_denied", "Only Overview tests may omit the owning App.")
        if scope.app_id is not None:
            app = session.scalar(select(App.id).where(App.id == scope.app_id, App.tenant_id == scope.tenant_id))
            if app is None:
                raise RuntimeError("permission_denied", "The owning App is unavailable.")
        if scope.actor_role == "account":
            membership = session.execute(
                select(TenantAccountJoin.role)
                .join(Account, Account.id == TenantAccountJoin.account_id)
                .where(
                    TenantAccountJoin.tenant_id == scope.tenant_id,
                    TenantAccountJoin.account_id == scope.initiator_id,
                    Account.status == AccountStatus.ACTIVE,
                )
            ).scalar_one_or_none()
            if membership is None or (
                scope.origin != "production" and str(membership) not in {"owner", "admin", "editor"}
            ):
                raise RuntimeError("permission_denied", "The initiator has no execution access to this workspace.")
        else:
            user = session.scalar(
                select(EndUser.id).where(
                    EndUser.id == scope.initiator_id,
                    EndUser.tenant_id == scope.tenant_id,
                    EndUser.app_id == scope.app_id,
                )
            )
            if user is None or scope.origin != "production":
                raise RuntimeError("permission_denied", "The end-user execution owner is invalid.")

    @staticmethod
    def _require_dispatch_targets(session: Session, scope: RuntimeScope, agent_id: str) -> None:
        """Admit a new send only for live targets. Reconciliation of an existing send remains independent."""
        if (
            scope.app_id is not None
            and session.scalar(
                select(App.id).where(
                    App.id == scope.app_id, App.tenant_id == scope.tenant_id, App.status == AppStatus.NORMAL
                )
            )
            is None
        ):
            raise RuntimeError("execution_unavailable", "The owning App is unavailable.")
        if (
            session.scalar(
                select(Agent.id).where(
                    Agent.tenant_id == scope.tenant_id,
                    Agent.id == agent_id,
                    Agent.agent_kind == AgentKind.EXTERNAL_A2A,
                    Agent.status != AgentStatus.ARCHIVED,
                )
            )
            is None
        ):
            raise RuntimeError("agent_not_found", "The external Agent is unavailable.")

    @staticmethod
    def _identity(
        session: Session, scope: RuntimeScope, identity: ExecutionIdentity, *, dispatch: bool
    ) -> WorkflowNodeExecutionModel | None:
        if (
            session.scalar(
                select(ExternalAgentDataTombstone.id)
                .where(
                    ExternalAgentDataTombstone.tenant_id == scope.tenant_id,
                    or_(
                        (ExternalAgentDataTombstone.owner_kind == "workflow_run")
                        & (ExternalAgentDataTombstone.owner_id == identity.workflow_run_id),
                        (ExternalAgentDataTombstone.owner_kind == "conversation")
                        & (ExternalAgentDataTombstone.owner_id == identity.conversation_id),
                    ),
                )
                .limit(1)
            )
            is not None
        ):
            raise RuntimeError("parent_deleted", "The external execution parent has been deleted.")
        if identity.workflow_run_id is not None:
            run = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.id == identity.workflow_run_id,
                    WorkflowRun.tenant_id == scope.tenant_id,
                    WorkflowRun.app_id == scope.app_id,
                    WorkflowRun.created_by == scope.initiator_id,
                    WorkflowRun.created_by_role == scope.actor_role,
                )
            )
            if run is None or (dispatch and (run.stop_requested_at is not None or str(run.status) == "stopped")):
                raise RuntimeError("execution_unavailable", "The owning workflow execution is unavailable.")
        execution = None
        if scope.app_id is not None:
            execution = session.scalar(
                select(WorkflowNodeExecutionModel).where(
                    or_(
                        WorkflowNodeExecutionModel.node_execution_id == identity.execution_id,
                        WorkflowNodeExecutionModel.id == identity.execution_id,
                    ),
                    WorkflowNodeExecutionModel.tenant_id == scope.tenant_id,
                    WorkflowNodeExecutionModel.app_id == scope.app_id,
                    WorkflowNodeExecutionModel.workflow_run_id == identity.workflow_run_id,
                    WorkflowNodeExecutionModel.node_id == identity.node_id,
                )
            )
            if execution is not None and (
                execution.created_by != scope.initiator_id or str(execution.created_by_role) != scope.actor_role
            ):
                raise RuntimeError("permission_denied", "The node execution belongs to another caller.")
            if dispatch and execution is None:
                raise RuntimeError("execution_not_persisted", "The owned node execution has not been persisted.")
        if identity.conversation_id is not None:
            conversation = session.scalar(
                select(Conversation).where(
                    Conversation.id == identity.conversation_id,
                    Conversation.app_id == scope.app_id,
                    Conversation.is_deleted.is_(False),
                )
            )
            owner = (
                None
                if conversation is None
                else (conversation.from_account_id if scope.actor_role == "account" else conversation.from_end_user_id)
            )
            if owner != scope.initiator_id:
                raise RuntimeError("permission_denied", "The conversation belongs to another execution owner.")
        return execution

    def _row(self, session: Session, scope: RuntimeScope, invocation_id: str, *, lock: bool = False):
        self._owner(session, scope)
        statement = select(ExternalAgentInvocation).where(
            ExternalAgentInvocation.id == invocation_id,
            ExternalAgentInvocation.tenant_id == scope.tenant_id,
            ExternalAgentInvocation.app_id == scope.app_id,
            ExternalAgentInvocation.initiator_id == scope.initiator_id,
            ExternalAgentInvocation.origin == scope.origin,
        )
        row = session.scalar(statement.with_for_update() if lock else statement)
        if row is None:
            raise RuntimeError("invocation_not_found", "The external Invocation is unavailable.")
        value = self._record(row)
        if value.scope != scope:
            raise RuntimeError("permission_denied", "The external Invocation owner does not match.")
        caller = self._identity(session, scope, value.identity, dispatch=False)
        if caller is not None and value.caller_execution_id is not None and caller.id != value.caller_execution_id:
            raise RuntimeError("caller_execution_changed", "The external caller record has changed.")
        return row

    @staticmethod
    def _record(row: ExternalAgentInvocation) -> Invocation:
        value = _INVOCATION.validate_python(row.runtime_snapshot)
        if row.deleted_at is not None:
            return replace(
                value,
                deleted=True,
                outputs=None,
                parts=(),
                job={},
                version=row.version,
                caller_execution_id=row.node_execution_id,
            )
        return replace(
            value, deleted=row.deleted_at is not None, version=row.version, caller_execution_id=row.node_execution_id
        )

    @staticmethod
    def _write(row: ExternalAgentInvocation, value: Invocation) -> None:
        """Project one validated invocation into its already scoped mutable row.

        The caller owns a short write transaction and concurrency fence. The
        snapshot and explicit timestamp columns remain equivalent; this helper
        performs no I/O or commit and preserves unknown timestamps as absent.
        """
        row.runtime_snapshot = _snapshot(value)
        row.job_config = dict(value.job)
        row.node_execution_id = value.caller_execution_id
        row.asset_snapshot = value.asset_snapshot
        row.connection_revision_id = value.connection_revision_id
        row.submission_state = value.submission_state.value
        row.local_state = value.local_state.value
        row.cancel_state = value.cancel_state.value
        row.remote_task_id = value.remote_task_id
        row.remote_context_id = value.remote_context_id
        row.remote_state = value.remote_state
        row.started_at = _db_time(value.started_at) if value.dispatched_at is not None else None
        row.dispatched_at = _db_time(value.dispatched_at) if value.dispatched_at is not None else None
        row.ended_at = _db_time(value.ended_at) if value.ended_at is not None else None
        row.local_wait_ended_at = _db_time(value.local_wait_ended_at) if value.local_wait_ended_at is not None else None
        row.wait_deadline = _db_time(value.wait_deadline) if value.wait_deadline is not None else None
        row.logical_deadline = _db_time(value.logical_deadline) if value.logical_deadline is not None else None
        row.cancellation_deadline = (
            _db_time(value.cancellation_deadline) if value.cancellation_deadline is not None else None
        )
        row.tracking_deadline = _db_time(value.tracking_deadline) if value.tracking_deadline is not None else None
        row.outputs = value.outputs
        row.error_code = value.error_code
        row.error_message = value.error_message
        row.tracing_enabled = value.tracing_enabled
        row.background_queries = value.background_queries
        row.version = value.version
        if (
            value.scope.origin == "overview_test"
            and row.test_expires_at is None
            and value.local_wait_ended_at is not None
        ):
            row.test_expires_at = _db_time(value.local_wait_ended_at + timedelta(hours=24))

    @staticmethod
    def _test_gate(
        session: Session,
        scope: RuntimeScope,
        agent_id: str,
        job: dict,
        generation: int | None,
        *,
        check_generation: bool = True,
    ) -> ExternalAgentHead:
        head = session.scalar(
            select(ExternalAgentHead)
            .where(
                ExternalAgentHead.tenant_id == scope.tenant_id,
                ExternalAgentHead.agent_id == agent_id,
            )
            .with_for_update()
        )
        if (
            head is None
            or head.deleted_at is not None
            or (check_generation and generation != head.test_display_generation)
        ):
            raise RuntimeError("stale_test_generation", "The test display configuration has changed.")
        page = job.get("page_session_id")
        if not isinstance(page, str) or not page:
            raise RuntimeError("test_page_required", "An admitted test page is required.")
        page_key = sha256(f"{scope.initiator_id}:{page}".encode()).hexdigest()
        if (
            session.scalar(
                select(ExternalAgentDataTombstone.id).where(
                    ExternalAgentDataTombstone.tenant_id == scope.tenant_id,
                    ExternalAgentDataTombstone.owner_kind == "test_page",
                    ExternalAgentDataTombstone.owner_id == page_key,
                )
            )
            is not None
        ):
            raise RuntimeError("test_page_expired", "The test page has left.")
        return head

    @staticmethod
    def _display_snapshot(session: Session, scope: RuntimeScope, agent_id: str, head: ExternalAgentHead) -> dict:
        """Freeze local display fields only; no Card, endpoint, credential or arbitrary metadata."""
        agent = session.scalar(select(Agent).where(Agent.id == agent_id, Agent.tenant_id == scope.tenant_id))
        if agent is None:
            raise RuntimeError("agent_not_found", "The external Agent is unavailable.")
        return {
            "id": agent.id,
            "name": agent.name,
            "description": agent.description,
            "role": agent.role,
            "icon_type": agent.icon_type,
            "icon": agent.icon,
            "icon_background": agent.icon_background,
            "metadata_revision": head.metadata_revision,
        }

    def _bind_test_inputs(
        self,
        session: Session,
        scope: RuntimeScope,
        draft: InvocationDraft,
        value: Invocation,
        now: datetime,
        admitted: Invocation | None = None,
    ) -> Invocation:
        head = self._test_gate(
            session, scope, value.agent_id, value.job, value.test_generation, check_generation=admitted is None
        )
        if head.active_connection_revision_id is None:
            raise RuntimeError("connection_unavailable", "The test has no saved connection.")
        # Overview's explicit Run freezes the saved configuration. Later edits
        # reset display generation, while this already admitted test continues.
        value = replace(
            value,
            connection_revision_id=(
                admitted.connection_revision_id if admitted is not None else head.active_connection_revision_id
            ),
            tracing_enabled=admitted.tracing_enabled if admitted is not None else head.tracing_enabled,
            asset_snapshot=admitted.asset_snapshot
            if admitted is not None
            else self._display_snapshot(session, scope, value.agent_id, head),
        )
        refs = [part["fileRef"] for part in value.parts if "fileRef" in part]
        lease_ids = value.job.get("input_lease_ids", [])
        if not isinstance(lease_ids, list) or len(lease_ids) != len(refs):
            raise RuntimeError("file_lease_required", "Every test input file requires its own admitted lease.")
        bound: list[JsonValue] = []
        for marker, lease_id in zip(refs, lease_ids, strict=True):
            if not isinstance(marker, dict) or marker.get("kind", "upload") != "upload":
                raise RuntimeError("file_lease_required", "Overview inputs must use admitted temporary uploads.")
            lease = session.scalar(
                select(ExternalAgentFileLease)
                .where(
                    ExternalAgentFileLease.id == lease_id,
                    ExternalAgentFileLease.tenant_id == scope.tenant_id,
                    ExternalAgentFileLease.owner_id == scope.initiator_id,
                    ExternalAgentFileLease.agent_id == value.agent_id,
                    ExternalAgentFileLease.page_session_id == value.job["page_session_id"],
                    ExternalAgentFileLease.purpose == "input",
                    ExternalAgentFileLease.write_state == "committed",
                    ExternalAgentFileLease.file_id == marker.get("file_id"),
                    ExternalAgentFileLease.released_at.is_(None),
                    ExternalAgentFileLease.expires_at > _db_time(now),
                )
                .with_for_update()
            )
            if lease is None:
                raise RuntimeError("file_lease_expired", "The test input lease is absent or expired.")
            expiry = lease.created_at + timedelta(hours=24)
            if expiry <= _db_time(now):
                raise RuntimeError("file_lease_expired", "The test input upload has expired.")
            if lease.invocation_id is None or lease.invocation_id == value.id:
                lease.invocation_id = value.id
                lease.expires_at = expiry
                bound.append(lease.id)
            else:
                child = ExternalAgentFileLease(
                    id=str(uuid4()),
                    tenant_id=scope.tenant_id,
                    file_id=lease.file_id,
                    owner_id=scope.initiator_id,
                    purpose="input",
                    expires_at=min(lease.expires_at, expiry),
                    invocation_id=value.id,
                    agent_id=value.agent_id,
                    page_session_id=lease.page_session_id,
                    temporary_copy=lease.temporary_copy,
                    created_at=lease.created_at,
                    storage_key=lease.storage_key,
                    content_hash=lease.content_hash,
                    size=lease.size,
                    media_type=lease.media_type,
                    file_value=dict(lease.file_value) if lease.file_value is not None else None,
                    write_state="committed",
                )
                session.add(child)
                bound.append(child.id)
        return replace(value, job={**value.job, "input_lease_ids": bound})

    @staticmethod
    def _commands(session: Session, value: Invocation, commands: tuple[CommandDraft, ...]) -> None:
        for command in commands:
            existing = session.scalar(
                select(ExternalAgentCommand.id).where(
                    ExternalAgentCommand.tenant_id == value.scope.tenant_id,
                    ExternalAgentCommand.command_key == command.dedupe_key,
                )
            )
            if existing is None:
                if command.kind == CommandKind.POLL:
                    # One next query follows the last completed I/O. A cancel
                    # observation supersedes an older queued poll rather than
                    # creating a second self-renewing polling chain.
                    session.execute(
                        update(ExternalAgentCommand)
                        .where(
                            ExternalAgentCommand.tenant_id == value.scope.tenant_id,
                            ExternalAgentCommand.invocation_id == value.id,
                            ExternalAgentCommand.kind == CommandKind.POLL,
                            ExternalAgentCommand.state == "ready",
                        )
                        .values(state="superseded")
                    )
                session.add(
                    ExternalAgentCommand(
                        id=str(uuid4()),
                        tenant_id=value.scope.tenant_id,
                        invocation_id=value.id,
                        command_key=command.dedupe_key,
                        kind=command.kind.value,
                        next_run_at=_db_time(command.not_before),
                        background=command.background,
                    )
                )

    def _budget(self, session: Session, scope: RuntimeScope, identity: ExecutionIdentity, now: datetime) -> datetime:
        if identity.workflow_run_id is None:
            return now + timedelta(seconds=self._settings.logical_budget_seconds)
        if scope.app_id is None:
            raise RuntimeError("permission_denied", "Workflow budgets require an owning App.")
        self._identity(session, scope, identity, dispatch=False)
        budget = session.scalar(
            select(ExternalWorkflowBudget)
            .where(
                ExternalWorkflowBudget.workflow_run_id == identity.workflow_run_id,
                ExternalWorkflowBudget.tenant_id == scope.tenant_id,
                ExternalWorkflowBudget.app_id == scope.app_id,
            )
            .with_for_update()
        )
        if budget is not None:
            if budget.human_pause_started_at is not None:
                budget.deadline += max(_db_time(now) - budget.human_pause_started_at, timedelta())
                budget.human_pause_started_at = None
                budget.version += 1
            return _utc(budget.deadline)
        run = session.get(WorkflowRun, identity.workflow_run_id)
        assert run is not None
        latest_pause = session.scalar(
            select(WorkflowPause)
            .where(
                WorkflowPause.workflow_run_id == run.id,
                WorkflowPause.resumed_at.is_not(None),
            )
            .order_by(WorkflowPause.resumed_at.desc())
            .limit(1)
        )
        segment_start = (
            latest_pause.resumed_at
            if latest_pause is not None and latest_pause.resumed_at is not None
            else run.created_at
        )
        segment = max((_db_time(now) - segment_start).total_seconds(), 0)
        consumed = (
            float(run.elapsed_time or 0) + segment
            if latest_pause is not None
            else max(float(run.elapsed_time or 0), segment)
        )
        deadline = now + timedelta(seconds=max(self._settings.logical_budget_seconds - consumed, 0))
        session.add(
            ExternalWorkflowBudget(
                workflow_run_id=run.id, tenant_id=scope.tenant_id, app_id=scope.app_id, deadline=_db_time(deadline)
            )
        )
        return deadline

    def create(self, scope: RuntimeScope, draft: InvocationDraft, *, now: datetime) -> Invocation:
        try:
            with self._sessions() as session, session.begin():
                return self._create_in_session(session, scope, draft, now=now)
        except IntegrityError as error:
            raise RuntimeConflictError() from error

    def _create_in_session(
        self,
        session: Session,
        scope: RuntimeScope,
        draft: InvocationDraft,
        *,
        now: datetime,
        admitted: Invocation | None = None,
    ) -> Invocation:
        """Create or replay an owned Invocation without reinterpreting its saved job.

        Existing Overview jobs can predate the default file result option. A
        replay still compares the caller's declarations and reuses the saved job.
        """
        self._owner(session, scope)
        caller = self._identity(session, scope, draft.identity, dispatch=False)
        request_key = _key((scope.app_id, draft.identity.execution_id, draft.identity.frame_id, draft.sequence))
        existing = session.scalar(
            select(ExternalAgentInvocation).where(
                ExternalAgentInvocation.tenant_id == scope.tenant_id,
                ExternalAgentInvocation.request_key == request_key,
            )
        )
        if existing is not None:
            current = self._record(self._row(session, scope, existing.id))
            ignored_job_keys = {"input_lease_ids"}
            if scope.origin == "overview_test" and OVERVIEW_TEST_FILE_RESULTS not in current.job:
                ignored_job_keys.add(OVERVIEW_TEST_FILE_RESULTS)
            if (
                current.agent_id,
                current.identity,
                current.parts,
                current.policy,
                current.declared_outputs,
                {key: val for key, val in current.job.items() if key not in ignored_job_keys},
            ) != (
                draft.agent_id,
                draft.identity,
                draft.parts,
                draft.policy,
                draft.declared_outputs,
                {key: val for key, val in draft.job.items() if key not in ignored_job_keys},
            ):
                raise RuntimeConflictError()
            return current
        self._require_dispatch_targets(session, scope, draft.agent_id)
        deadline = self._budget(session, scope, draft.identity, now)
        if draft.logical_deadline is not None:
            deadline = min(deadline, draft.logical_deadline)
        value = Invocation(
            id=draft.invocation_id,
            scope=scope,
            agent_id=draft.agent_id,
            identity=draft.identity,
            message_id=draft.message_id,
            parts=draft.parts,
            policy=draft.policy,
            declared_outputs=draft.declared_outputs,
            started_at=now,
            logical_deadline=deadline,
            caller_execution_id=caller.id if caller is not None else None,
            sequence=draft.sequence,
            retry_of=draft.retry_of,
            test_generation=draft.test_generation,
            job=draft.job,
            asset_snapshot=admitted.asset_snapshot if admitted is not None else {},
        )
        if scope.origin == "overview_test":
            value = self._bind_test_inputs(session, scope, draft, value, now, admitted)
        row = ExternalAgentInvocation(
            id=value.id,
            tenant_id=scope.tenant_id,
            agent_id=value.agent_id,
            request_key=request_key,
            execution_key=_key((draft.identity.execution_id, draft.identity.frame_id)),
            origin=scope.origin,
            initiator_id=scope.initiator_id,
            app_id=scope.app_id,
            workflow_run_id=draft.identity.workflow_run_id,
            node_execution_id=value.caller_execution_id,
            node_id=draft.identity.node_id,
            frame_id=draft.identity.frame_id,
            binding_epoch=draft.identity.binding_epoch,
            sequence=draft.sequence,
            retry_of=draft.retry_of,
            message_id=draft.message_id,
            test_generation=draft.test_generation,
            job_config=draft.job,
        )
        self._write(row, value)
        session.add(row)
        self._commands(
            session,
            value,
            (
                CommandDraft(kind=CommandKind.DISPATCH, not_before=now, dedupe_key=f"{value.id}:dispatch"),
                CommandDraft(kind=CommandKind.DEADLINE, not_before=deadline, dedupe_key=f"{value.id}:logical-deadline"),
            ),
        )
        return value

    @overload
    def get(self, scope: RuntimeScope, invocation_id: str) -> Invocation: ...

    @overload
    def get(self, scope: ContextKey) -> ContextSlot | None: ...

    def get(self, scope: RuntimeScope | ContextKey, invocation_id: str | None = None):
        with self._sessions() as session:
            if isinstance(scope, ContextKey):
                row = session.scalar(
                    select(ExternalAgentContextSlot).where(
                        ExternalAgentContextSlot.key == context_slot_key(scope),
                        ExternalAgentContextSlot.tenant_id == scope.tenant_id,
                        ExternalAgentContextSlot.app_id == scope.app_id,
                        ExternalAgentContextSlot.conversation_id == scope.conversation_id,
                        ExternalAgentContextSlot.deleted_at.is_(None),
                    )
                )
                return None if row is None else self._slot(row)
            if invocation_id is None:
                raise RuntimeError("invocation_not_found", "An Invocation ID is required.")
            return self._record(self._row(session, scope, invocation_id))

    def for_execution(self, scope: RuntimeScope, identity: ExecutionIdentity) -> Invocation | None:
        with self._sessions() as session:
            self._owner(session, scope)
            self._identity(session, scope, identity, dispatch=False)
            row = session.scalar(
                select(ExternalAgentInvocation)
                .where(
                    ExternalAgentInvocation.tenant_id == scope.tenant_id,
                    ExternalAgentInvocation.app_id == scope.app_id,
                    ExternalAgentInvocation.initiator_id == scope.initiator_id,
                    ExternalAgentInvocation.origin == scope.origin,
                    ExternalAgentInvocation.execution_key == _key((identity.execution_id, identity.frame_id)),
                    ExternalAgentInvocation.frame_id == identity.frame_id,
                )
                .order_by(ExternalAgentInvocation.sequence.desc())
                .limit(1)
            )
            if row is None:
                return None
            value = self._record(row)
            return value if value.identity.execution_id == identity.execution_id else None

    def list_workflow_run_invocations(
        self, *, tenant_id: str, app_id: str, workflow_run_id: str
    ) -> tuple[Invocation, ...]:
        """Read non-deleted invocations for one workflow run so stop can schedule cancellation immediately."""
        with self._sessions() as session:
            rows = session.scalars(
                select(ExternalAgentInvocation)
                .where(
                    ExternalAgentInvocation.tenant_id == tenant_id,
                    ExternalAgentInvocation.app_id == app_id,
                    ExternalAgentInvocation.workflow_run_id == workflow_run_id,
                    ExternalAgentInvocation.origin != ExternalOrigin.AGENT_CALL,
                    ExternalAgentInvocation.deleted_at.is_(None),
                    or_(
                        ExternalAgentInvocation.local_state.in_((LocalState.WAITING, LocalState.RETRY_PENDING)),
                        ExternalAgentInvocation.remote_task_id.is_not(None),
                    ),
                )
                .order_by(ExternalAgentInvocation.created_at, ExternalAgentInvocation.sequence)
            ).all()
            return tuple(self._record(row) for row in rows)

    def acquire_dispatch(self, scope: RuntimeScope, invocation_id: str, *, now: datetime) -> Invocation | None:
        try:
            with self._sessions() as session, session.begin():
                row = self._row(session, scope, invocation_id, lock=True)
                previous = self._record(row)
                if previous.submission_state != SubmissionState.PREPARED:
                    return None
                self._require_dispatch_targets(session, scope, previous.agent_id)
                caller = self._identity(session, scope, previous.identity, dispatch=True)
                if scope.origin == "overview_test":
                    self._test_gate(
                        session,
                        scope,
                        previous.agent_id,
                        previous.job,
                        previous.test_generation,
                        check_generation=False,
                    )
                head = session.scalar(
                    select(ExternalAgentHead)
                    .where(
                        ExternalAgentHead.tenant_id == scope.tenant_id,
                        ExternalAgentHead.agent_id == row.agent_id,
                    )
                    .with_for_update()
                )
                if head is None or head.deleted_at is not None:
                    raise RuntimeError("agent_not_found", "The external Agent has been deleted.")
                if not head.enabled and scope.origin != "overview_test":
                    raise RuntimeError("agent_disabled", "The external Agent is disabled.")
                revision_id = (
                    previous.connection_revision_id
                    if scope.origin == "overview_test"
                    else head.active_connection_revision_id
                )
                if revision_id is None:
                    raise RuntimeError("connection_unavailable", "The external Agent has no saved connection.")
                if now >= previous.logical_deadline:
                    raise RuntimeError("logical_deadline_exceeded", "Workflow execution budget was exhausted.")
                value = replace(
                    previous,
                    version=previous.version + 1,
                    connection_revision_id=revision_id,
                    submission_state=SubmissionState.SEND_STARTED,
                    caller_execution_id=caller.id if caller is not None else None,
                    started_at=now,
                    tracing_enabled=previous.tracing_enabled
                    if scope.origin == "overview_test"
                    else head.tracing_enabled,
                    wait_deadline=(
                        now + timedelta(seconds=previous.policy.wait_seconds)
                        if previous.policy.wait_seconds is not None
                        else None
                    ),
                )
                key = context_key(value)
                if key is not None:
                    slot = self._reserve(session, key, value.id)
                    value = replace(value, carried_context_id=slot.server_context_id)
                    row.context_slot_key = slot.key
                value = replace(
                    value,
                    asset_snapshot=previous.asset_snapshot
                    or self._display_snapshot(session, scope, row.agent_id, head),
                )
                self._write(row, value)
                due = min(value.wait_deadline or value.logical_deadline, value.logical_deadline)
                self._commands(
                    session,
                    value,
                    (CommandDraft(kind=CommandKind.DEADLINE, not_before=due, dedupe_key=f"{value.id}:wait-deadline"),),
                )
                return value
        except IntegrityError as error:
            raise ContextBusyError() from error

    def begin_send(self, scope: RuntimeScope, invocation: Invocation, *, now: datetime) -> Invocation | None:
        with self._sessions() as session, session.begin():
            row = self._row(session, scope, invocation.id, lock=True)
            value = self._record(row)
            if (
                value.version != invocation.version
                or value.submission_state != SubmissionState.SEND_STARTED
                or value.dispatched_at is not None
                or value.local_state != LocalState.WAITING
                or value.deleted
            ):
                return None
            self._identity(session, scope, value.identity, dispatch=True)
            if value.identity.workflow_run_id is not None:
                run = session.scalar(
                    select(WorkflowRun)
                    .where(
                        WorkflowRun.id == value.identity.workflow_run_id,
                        WorkflowRun.tenant_id == scope.tenant_id,
                        WorkflowRun.app_id == scope.app_id,
                    )
                    .with_for_update()
                )
                if run is None or run.stop_requested_at is not None or str(run.status) not in {"running", "paused"}:
                    raise RuntimeError("execution_unavailable", "The owning execution has stopped.")
            if now >= min(value.logical_deadline, value.wait_deadline or value.logical_deadline):
                raise RuntimeError("deadline_exceeded", "The external I/O budget was exhausted before sending.")
            self._require_dispatch_targets(session, scope, value.agent_id)
            updated = replace(value, version=value.version + 1, started_at=now, dispatched_at=now)
            self._write(row, updated)
            return updated

    def execution_fence(self, scope: RuntimeScope, identity: ExecutionIdentity) -> WorkflowExecutionFence:
        """Read the owner-scoped workflow fence. Only an explicit Stop authorizes remote cancellation."""
        if identity.workflow_run_id is None:
            return WorkflowExecutionFence.ACTIVE
        with self._sessions() as session:
            self._owner(session, scope)
            run = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.id == identity.workflow_run_id,
                    WorkflowRun.tenant_id == scope.tenant_id,
                    WorkflowRun.app_id == scope.app_id,
                    WorkflowRun.created_by == scope.initiator_id,
                    WorkflowRun.created_by_role == scope.actor_role,
                )
            )
            if run is None:
                return WorkflowExecutionFence.INACTIVE
            if run.status in (WorkflowExecutionStatus.RUNNING, WorkflowExecutionStatus.PAUSED):
                return (
                    WorkflowExecutionFence.USER_STOPPED
                    if run.stop_requested_at is not None
                    else WorkflowExecutionFence.ACTIVE
                )
            if run.status == WorkflowExecutionStatus.STOPPED and run.error in _USER_STOP_ERRORS:
                return WorkflowExecutionFence.USER_STOPPED
            return WorkflowExecutionFence.INACTIVE

    def save(
        self,
        scope: RuntimeScope,
        previous: Invocation,
        updated: Invocation,
        *,
        commands: tuple[CommandDraft, ...] = (),
    ) -> bool:
        if (
            updated.id != previous.id
            or updated.scope != scope
            or previous.scope != scope
            or updated.identity != previous.identity
            or updated.agent_id != previous.agent_id
            or updated.message_id != previous.message_id
            or updated.parts != previous.parts
            or updated.connection_revision_id != previous.connection_revision_id
            or updated.caller_execution_id != previous.caller_execution_id
        ):
            raise RuntimeError("permission_denied", "Invocation identity cannot change.")
        if updated.version != previous.version + 1:
            raise RuntimeConflictError()
        if previous.local_state not in {LocalState.WAITING, LocalState.RETRY_PENDING} and (
            updated.local_state != previous.local_state or updated.outputs != previous.outputs
        ):
            raise RuntimeConflictError()
        with self._sessions() as session, session.begin():
            row = self._row(session, scope, previous.id, lock=True)
            if row.version != previous.version:
                return False
            if row.deleted_at is not None and updated.outputs != previous.outputs:
                return False
            if updated.local_state == LocalState.SUCCEEDED and updated.identity.workflow_run_id is not None:
                run = session.scalar(
                    select(WorkflowRun)
                    .where(
                        WorkflowRun.id == updated.identity.workflow_run_id,
                        WorkflowRun.tenant_id == scope.tenant_id,
                        WorkflowRun.app_id == scope.app_id,
                    )
                    .with_for_update()
                )
                if run is None or run.stop_requested_at is not None or str(run.status) not in {"running", "paused"}:
                    return False
            self._write(row, updated)
            self._commands(session, updated, commands)
            if updated.queries_blocked:
                session.execute(
                    update(ExternalAgentCommand)
                    .where(
                        ExternalAgentCommand.tenant_id == scope.tenant_id,
                        ExternalAgentCommand.invocation_id == updated.id,
                        ExternalAgentCommand.kind.in_((CommandKind.POLL, CommandKind.CANCEL)),
                        ExternalAgentCommand.state == "ready",
                    )
                    .values(state="superseded")
                )
            if row.context_slot_key is not None:
                slot = session.scalar(
                    select(ExternalAgentContextSlot)
                    .where(
                        ExternalAgentContextSlot.key == row.context_slot_key,
                        ExternalAgentContextSlot.tenant_id == scope.tenant_id,
                        ExternalAgentContextSlot.reserved_invocation_id == row.id,
                    )
                    .with_for_update()
                )
                if slot is not None:
                    self._settle_slot(
                        slot,
                        updated.remote_context_id,
                        terminal=(
                            remote_state(updated.remote_state) in _TERMINAL
                            or updated.submission_state == SubmissionState.REJECTED
                        ),
                        unresolved=(updated.local_state != LocalState.WAITING),
                    )
            return True

    def create_retry(
        self, scope: RuntimeScope, previous: Invocation, draft: InvocationDraft, *, now: datetime
    ) -> Invocation:
        try:
            with self._sessions() as session, session.begin():
                current_row = self._row(session, scope, previous.id, lock=True)
                current = self._record(current_row)
                request_key = _key((scope.app_id, draft.identity.execution_id, draft.identity.frame_id, draft.sequence))
                existing = session.scalar(
                    select(ExternalAgentInvocation).where(
                        ExternalAgentInvocation.tenant_id == scope.tenant_id,
                        ExternalAgentInvocation.request_key == request_key,
                    )
                )
                if existing is not None:
                    return self._record(self._row(session, scope, existing.id))
                if (
                    current.cancel_state != CancelState.CONFIRMED
                    or current.local_state != LocalState.RETRY_PENDING
                    or current.sequence >= current.policy.additional_retries
                    or draft.sequence != current.sequence + 1
                    or draft.retry_of != current.id
                    or now >= current.logical_deadline
                ):
                    raise RuntimeConflictError()
                result = self._create_in_session(session, scope, draft, now=now, admitted=current)
                self._write(current_row, replace(current, local_state=LocalState.ENDED, version=current.version + 1))
                return result
        except IntegrityError as error:
            raise RuntimeConflictError() from error

    @staticmethod
    def _slot(row: ExternalAgentContextSlot) -> ContextSlot:
        return ContextSlot(
            key=ContextKey(
                tenant_id=row.tenant_id,
                app_id=row.app_id,
                conversation_id=row.conversation_id,
                node_id=row.node_id,
                binding_epoch=row.binding_epoch,
                agent_id=row.agent_id,
                connection_revision_id=row.connection_revision_id,
                frame_scope=row.frame_scope,
            ),
            context_id=row.server_context_id,
            reservation_invocation_id=row.reserved_invocation_id,
            unresolved=row.unresolved,
            version=row.version,
        )

    @staticmethod
    def _reserve(session: Session, key: ContextKey, invocation_id: str) -> ExternalAgentContextSlot:
        slot_id = context_slot_key(key)
        if (
            session.scalar(
                select(ExternalAgentDataTombstone.id)
                .where(
                    ExternalAgentDataTombstone.tenant_id == key.tenant_id,
                    ExternalAgentDataTombstone.owner_kind == "context_slot",
                    ExternalAgentDataTombstone.owner_id == slot_id,
                )
                .limit(1)
            )
            is not None
        ):
            raise RuntimeError("parent_deleted", "The remote context slot has been deleted.")
        slot = session.scalar(
            select(ExternalAgentContextSlot)
            .where(
                ExternalAgentContextSlot.key == slot_id,
                ExternalAgentContextSlot.tenant_id == key.tenant_id,
                ExternalAgentContextSlot.app_id == key.app_id,
            )
            .with_for_update()
        )
        if slot is None:
            slot = ExternalAgentContextSlot(
                key=slot_id,
                tenant_id=key.tenant_id,
                app_id=key.app_id,
                conversation_id=key.conversation_id,
                node_id=key.node_id,
                agent_id=key.agent_id,
                connection_revision_id=key.connection_revision_id,
                binding_epoch=key.binding_epoch,
                frame_scope=key.frame_scope,
                reserved_invocation_id=invocation_id,
            )
            session.add(slot)
        elif (
            slot.deleted_at is not None
            or (slot.reserved_invocation_id is not None and slot.reserved_invocation_id != invocation_id)
            or (slot.unresolved and slot.reserved_invocation_id != invocation_id)
        ):
            raise ContextBusyError()
        else:
            slot.reserved_invocation_id = invocation_id
            slot.version += 1
        return slot

    def reserve(self, key: ContextKey, invocation_id: str) -> ContextSlot:
        try:
            with self._sessions() as session, session.begin():
                row = session.scalar(
                    select(ExternalAgentInvocation).where(
                        ExternalAgentInvocation.id == invocation_id,
                        ExternalAgentInvocation.tenant_id == key.tenant_id,
                        ExternalAgentInvocation.app_id == key.app_id,
                    )
                )
                if row is None:
                    raise RuntimeError("invocation_not_found", "The owned Invocation is unavailable.")
                value = self._record(row)
                self._owner(session, value.scope)
                self._identity(session, value.scope, value.identity, dispatch=False)
                if context_key(value) != key:
                    raise RuntimeError("permission_denied", "The context scope does not match its Invocation.")
                return self._slot(self._reserve(session, key, invocation_id))
        except IntegrityError as error:
            raise ContextBusyError() from error

    @staticmethod
    def _settle_slot(
        slot: ExternalAgentContextSlot, context_id: str | None, *, terminal: bool, unresolved: bool
    ) -> None:
        if context_id is not None:
            if slot.server_context_id is not None and context_id != slot.server_context_id:
                raise RuntimeError("response_correlation_error", "The response changed its external context.")
            slot.server_context_id = context_id
        if terminal:
            slot.reserved_invocation_id = None
            slot.unresolved = False
        else:
            slot.unresolved = unresolved
        slot.version += 1

    def settle(
        self, key: ContextKey, invocation_id: str, *, context_id: str | None, remote_terminal: bool, unresolved: bool
    ) -> bool:
        with self._sessions() as session, session.begin():
            row = session.scalar(
                select(ExternalAgentContextSlot)
                .where(
                    ExternalAgentContextSlot.key == context_slot_key(key),
                    ExternalAgentContextSlot.tenant_id == key.tenant_id,
                    ExternalAgentContextSlot.app_id == key.app_id,
                    ExternalAgentContextSlot.reserved_invocation_id == invocation_id,
                    ExternalAgentContextSlot.deleted_at.is_(None),
                )
                .with_for_update()
            )
            if row is None:
                return False
            self._settle_slot(row, context_id, terminal=remote_terminal, unresolved=unresolved)
            return True

    def read(self, scope: RuntimeScope, agent_id: str, revision_id: str) -> ConnectionSpec:
        """Read exactly the admitted revision, including its verified Card profile.

        Ownership is rechecked before materializing connection values. Later
        connection edits cannot change in-flight streaming selection, routing
        or credentials; a missing capability conservatively selects plain Send.
        """
        with self._sessions() as session:
            self._owner(session, scope)
            row = session.scalar(
                select(ExternalAgentConnectionRevision).where(
                    ExternalAgentConnectionRevision.id == revision_id,
                    ExternalAgentConnectionRevision.tenant_id == scope.tenant_id,
                    ExternalAgentConnectionRevision.agent_id == agent_id,
                )
            )
            if row is None or row.secret_cleared_at is not None:
                raise RuntimeError("credential_unavailable", "The pinned external connection is unavailable.")
            return self._connection(row)

    @staticmethod
    def _connection(row: ExternalAgentConnectionRevision) -> ConnectionSpec:
        """Project an already scoped revision without decrypting secrets in persistence."""
        auth = (
            NoAuth()
            if row.auth_type == "none"
            else SealedBearerAuth(tenant_id=row.tenant_id, ciphertext=row.credential_ciphertext or "")
        )
        card_capabilities = row.agent_card.get("capabilities")
        return ConnectionSpec(
            endpoint=row.endpoint,
            authentication=auth,
            interface_url=row.interface_url,
            remote_tenant=row.capabilities.get("remote_tenant"),
            enabled_extensions=tuple(row.capabilities.get("required_extensions", ())),
            supports_streaming=isinstance(card_capabilities, dict) and card_capabilities.get("streaming") is True,
        )

    @staticmethod
    def _agent_call_owner(session: Session, scope: ParentScope, call_id: str, *, lock: bool) -> AgentCall:
        """Reconstruct the complete actual Parent/Call scope before touching delegated BYOA rows."""
        parent_query = select(AgentCallParentRun).where(*_scope_filters(scope))
        parent = session.scalar(parent_query.with_for_update() if lock else parent_query)
        if parent is None:
            raise RuntimeError("call_unavailable", "The external Call owner is unavailable.")
        call_query = select(AgentCall).where(
            AgentCall.id == call_id,
            AgentCall.tenant_id == scope.tenant_id,
            AgentCall.root_run_id == scope.root_run_id,
            AgentCall.parent_run_id == parent.id,
            AgentCall.target_kind == TargetKind.EXTERNAL.value,
        )
        call = session.scalar(call_query.with_for_update() if lock else call_query)
        if call is None:
            raise RuntimeError("call_unavailable", "The external Call is unavailable.")
        return call

    @staticmethod
    def _agent_call_row(
        session: Session, scope: ParentScope, call: AgentCall, *, lock: bool
    ) -> ExternalAgentInvocation | None:
        statement = select(ExternalAgentInvocation).where(
            ExternalAgentInvocation.id == call.id,
            ExternalAgentInvocation.tenant_id == scope.tenant_id,
            ExternalAgentInvocation.app_id == scope.app_id,
            ExternalAgentInvocation.initiator_id == scope.principal_id,
            ExternalAgentInvocation.agent_id == call.target_id,
            ExternalAgentInvocation.origin == ExternalOrigin.AGENT_CALL,
            ExternalAgentInvocation.connection_revision_id == call.snapshot_id,
            ExternalAgentInvocation.binding_epoch == call.context_id,
            ExternalAgentInvocation.deleted_at.is_(None),
        )
        return session.scalar(statement.with_for_update() if lock else statement)

    def _agent_call_record(self, row: ExternalAgentInvocation) -> AgentCallInvocation:
        invocation = self._record(row)
        parsed = (
            _CALL_OBSERVATION.validate_python(row.response_payload)
            if row.response_payload is not None
            else ExternalCallSnapshot(row.id, ExternalCallState.UNKNOWN, reason="external_submission_unknown")
        )
        if parsed.invocation_id != row.id:
            raise RuntimeError("call_unavailable", "The external observation owner has changed.")
        return AgentCallInvocation(invocation, parsed)

    @staticmethod
    def _agent_call_revision(session: Session, call: AgentCall) -> ExternalAgentConnectionRevision:
        row = session.scalar(
            select(ExternalAgentConnectionRevision).where(
                ExternalAgentConnectionRevision.id == call.snapshot_id,
                ExternalAgentConnectionRevision.tenant_id == call.tenant_id,
                ExternalAgentConnectionRevision.agent_id == call.target_id,
                ExternalAgentConnectionRevision.profile == PROFILE_VERSION,
            )
        )
        if (
            row is None
            or row.secret_cleared_at is not None
            or (row.auth_type == "bearer" and not row.credential_ciphertext)
        ):
            raise RuntimeError("credential_unavailable", "The pinned external connection is unavailable.")
        return row

    @staticmethod
    def _agent_call_trace_policy(session: Session, scope: ParentScope) -> tuple[bool, bool]:
        """Read frozen Parent consent through the actual rooted Call ancestry."""
        parent = session.scalar(select(AgentCallParentRun).where(*_scope_filters(scope)))
        if parent is None:
            return False, False
        root = parent if parent.parent_call_id is None else _root_parent(session, scope)
        if root is None:
            return False, False
        owners = (parent,) if root.id == parent.id else (parent, root)
        frozen = tuple(owner for owner in owners if owner.trace_capture_agent is not None)
        if frozen:
            collect = all(owner.trace_capture_agent is True for owner in frozen)
            return collect, collect and all(owner.trace_capture_content is True for owner in frozen)

        # Older Parents have no launch snapshot. Keep their previous BYOA Internal
        # Trace behavior while using the verified root App as the policy source.
        tracing = trace_settings_from_column(
            session.scalar(select(App.tracing).where(App.id == root.app_id, App.tenant_id == root.tenant_id))
        )
        collect = tracing.enabled and tracing.capture_agent
        return collect, collect and tracing.capture_content

    def begin_agent_call(
        self, attempt: DispatchInput, parts: tuple[JsonObject, ...], *, now: datetime
    ) -> AgentCallInvocation | None:
        """Commit the unique Invocation and its Send fence before any A2A business POST."""
        scope, permit = attempt.scope, attempt.permit
        with self._sessions.begin() as session:
            call = self._agent_call_owner(session, scope, permit.call_id, lock=True)
            existing = self._agent_call_row(session, scope, call, lock=True)
            if existing is not None:
                return None
            if (
                call.dispatch_token != permit.dispatch_token
                or call.status != CallStatus.DISPATCHING.value
                or call.stop_requested_at is not None
                or call.execution_ref is not None
                or call.terminal_at is not None
                or call.target_id != permit.target.id
                or call.snapshot_id != permit.snapshot_id
                or call.context_id is None
                or call.context_id != permit.context_id
                or now >= _utc(attempt.deadline_at)
            ):
                raise RuntimeError("call_unavailable", "The external Call cannot be dispatched.")
            head = session.scalar(
                select(ExternalAgentHead)
                .where(
                    ExternalAgentHead.tenant_id == call.tenant_id,
                    ExternalAgentHead.agent_id == call.target_id,
                    ExternalAgentHead.enabled.is_(True),
                    ExternalAgentHead.deleted_at.is_(None),
                )
                .with_for_update()
            )
            if head is None or head.active_connection_revision_id != call.snapshot_id:
                raise RuntimeError("external_revision_changed", "The external connection has changed.")
            self._agent_call_revision(session, call)
            carried_context = self._agent_call_continuation(session, scope, call)
            collect_trace, capture_content = self._agent_call_trace_policy(session, scope)
            value = Invocation(
                id=call.id,
                scope=_call_runtime_scope(scope),
                agent_id=call.target_id,
                identity=ExecutionIdentity(
                    execution_id=scope.parent_run_id,
                    node_id=scope.parent_node_execution_id or scope.parent_agent_id,
                    frame_id=call.context_id,
                    binding_epoch=call.context_id,
                    workflow_run_id=scope.workflow_run_id,
                    conversation_id=scope.conversation_id,
                ),
                message_id=str(uuid4()),
                parts=parts,
                policy=WaitPolicy(wait_seconds=None, additional_retries=0),
                declared_outputs=(),
                started_at=now,
                dispatched_at=now,
                logical_deadline=_utc(attempt.deadline_at),
                tracking_deadline=_utc(attempt.deadline_at) + timedelta(seconds=self._settings.tracking_seconds),
                connection_revision_id=permit.snapshot_id,
                carried_context_id=carried_context,
                submission_state=SubmissionState.SEND_STARTED,
                tracing_enabled=collect_trace,
                job={CALL_TRACE_CONTENT_KEY: capture_content},
                version=1,
            )
            row = ExternalAgentInvocation(
                id=call.id,
                tenant_id=scope.tenant_id,
                app_id=scope.app_id,
                initiator_id=scope.principal_id,
                agent_id=call.target_id,
                origin=ExternalOrigin.AGENT_CALL,
                request_key=_key(("agent_call", call.id)),
                execution_key=_key((value.identity.execution_id, value.identity.frame_id)),
                workflow_run_id=value.identity.workflow_run_id,
                node_id=value.identity.node_id,
                frame_id=value.identity.frame_id,
                binding_epoch=value.identity.binding_epoch,
                message_id=value.message_id,
            )
            self._write(row, value)
            session.add(row)
            session.flush()
            return self._agent_call_record(row)

    def _agent_call_continuation(self, session: Session, scope: ParentScope, call: AgentCall) -> str | None:
        """Carry a verified, ended Task's server context into a new Call on the same branch and revision."""
        if call.previous_call_id is None:
            return None
        previous_call = session.scalar(
            select(AgentCall).where(
                AgentCall.id == call.previous_call_id,
                AgentCall.tenant_id == call.tenant_id,
                AgentCall.target_kind == TargetKind.EXTERNAL.value,
                AgentCall.target_id == call.target_id,
                AgentCall.context_id == call.context_id,
                AgentCall.snapshot_id == call.snapshot_id,
                # The verified Invocation ID equals the Call ID, but the generic execution
                # reference is text (and PostgreSQL does not compare it to a UUID column).
                AgentCall.execution_ref == call.previous_call_id,
                AgentCall.terminal_at.is_not(None),
            )
        )
        previous = self._agent_call_row(session, scope, previous_call, lock=True) if previous_call is not None else None
        if (
            previous is None
            or previous.remote_state not in _TERMINAL
            or not previous.remote_task_id
            or not previous.remote_context_id
        ):
            raise RuntimeError("external_context_unavailable", "The previous external Task has no matching terminal.")
        return previous.remote_context_id

    def read_agent_call(self, scope: ParentScope, call_id: str) -> AgentCallInvocation | None:
        """Read the exact persisted Invocation; never submit or obtain credentials here."""
        with self._sessions() as session:
            call = self._agent_call_owner(session, scope, call_id, lock=False)
            row = self._agent_call_row(session, scope, call, lock=False)
            return self._agent_call_record(row) if row is not None else None

    def read_agent_call_connection(self, attempt: DispatchInput) -> ConnectionSpec:
        """Resolve the Invocation's pinned revision without rewriting old credentials after a connection edit."""
        with self._sessions() as session:
            scope, permit = attempt.scope, attempt.permit
            call = self._agent_call_owner(session, scope, permit.call_id, lock=False)
            row = self._agent_call_row(session, scope, call, lock=False)
            if (
                row is None
                or call.dispatch_token != permit.dispatch_token
                or row.agent_id != permit.target.id
                or row.connection_revision_id != permit.snapshot_id
            ):
                raise RuntimeError("call_unavailable", "The external Call is not bound to this connection.")
            revision = self._agent_call_revision(session, call)
            connection = self._connection(revision)
            if row.tracing_enabled and TRACEABILITY_URI not in connection.enabled_extensions:
                connection = replace(connection, enabled_extensions=(*connection.enabled_extensions, TRACEABILITY_URI))
            return connection

    def reserve_agent_call_supplement(self, attempt: DispatchInput, sequence: int) -> AgentCallInvocation | None:
        """Reserve one explicitly persisted supplement sequence without granting another Send permit."""
        scope, permit = attempt.scope, attempt.permit
        with self._sessions.begin() as session:
            call = self._agent_call_owner(session, scope, permit.call_id, lock=True)
            row = self._agent_call_row(session, scope, call, lock=True)
            if row is None or call.dispatch_token != permit.dispatch_token or call.stop_requested_at is not None:
                return None
            current = self._agent_call_record(row)
            sequence_already_used = current.invocation.job.get("agent_call_supplement_sequence", 0)
            if (
                sequence <= 0
                or type(sequence_already_used) is not int
                or sequence <= sequence_already_used
                or current.observation.state != ExternalCallState.INPUT_REQUIRED
                or not current.observation.can_supplement
            ):
                return None
            updated = replace(
                current.invocation,
                job={**current.invocation.job, "agent_call_supplement_sequence": sequence},
                version=current.invocation.version + 1,
            )
            self._write(row, updated)
            return AgentCallInvocation(updated, current.observation)

    def save_agent_call_observation(
        self,
        attempt: DispatchInput,
        previous: AgentCallInvocation,
        observation: ExternalCallSnapshot,
        *,
        now: datetime,
        reported_usage: tuple[ReportedCallUsage, int] | None = None,
    ) -> ExternalCallSnapshot:
        """Persist a fenced observation and any final reported usage before returning the receipt."""
        scope, permit = attempt.scope, attempt.permit
        with self._sessions.begin() as session:
            call = self._agent_call_owner(session, scope, permit.call_id, lock=True)
            binding_new_task = previous.observation.task_id is None and observation.task_id is not None
            if binding_new_task:
                # The shared verified revision serializes two Calls claiming the same remote Task.
                slot = session.scalar(
                    select(ExternalAgentConnectionRevision.id)
                    .where(
                        ExternalAgentConnectionRevision.id == permit.snapshot_id,
                        ExternalAgentConnectionRevision.tenant_id == scope.tenant_id,
                        ExternalAgentConnectionRevision.agent_id == permit.target.id,
                    )
                    .with_for_update()
                )
                if slot is None:
                    raise RuntimeError("external_revision_changed", "The external connection is unavailable.")
            row = self._agent_call_row(session, scope, call, lock=True)
            if row is None or call.dispatch_token != permit.dispatch_token or observation.invocation_id != call.id:
                raise RuntimeError("call_unavailable", "The external Call observation is no longer owned.")
            current = self._agent_call_record(row)
            if current.invocation.version != previous.invocation.version or current.observation.state in _CALL_FINAL:
                return current.observation
            if (
                row.remote_task_id
                and observation.task_id != row.remote_task_id
                or row.remote_context_id
                and observation.context_id != row.remote_context_id
            ):
                raise RuntimeError("task_correlation_failed", "The observation belongs to another external Task.")
            if binding_new_task and self._task_already_owned(session, row, observation.task_id):
                reported_usage = None
                observation = replace(
                    current.observation, state=ExternalCallState.UNKNOWN, reason="task_correlation_failed"
                )
            changed_action = (observation.execution_state, observation.action, observation.can_supplement) != (
                current.observation.execution_state,
                current.observation.action,
                current.observation.can_supplement,
            )
            observation = replace(observation, version=current.observation.version + int(changed_action))
            terminal = observation.state in _CALL_FINAL
            local_state = {
                ExternalCallState.SUCCEEDED: LocalState.SUCCEEDED,
                ExternalCallState.FAILED: LocalState.FAILED,
                ExternalCallState.CANCELLED: LocalState.STOPPED,
            }.get(observation.state, LocalState.WAITING)
            if (
                current.invocation.submission_state == SubmissionState.ACCEPTED
                or observation.task_id is not None
                or observation.execution_state == "completed"
            ):
                submission = SubmissionState.ACCEPTED
            elif observation.state == ExternalCallState.FAILED:
                submission = SubmissionState.REJECTED
            else:
                submission = SubmissionState.UNKNOWN
            value = replace(
                current.invocation,
                version=current.invocation.version + 1,
                submission_state=submission,
                remote_task_id=observation.task_id,
                remote_context_id=observation.context_id,
                remote_state=observation.execution_state or current.invocation.remote_state,
                local_state=local_state,
                cancel_state=CancelState.CONFIRMED
                if observation.state == ExternalCallState.CANCELLED
                else current.invocation.cancel_state,
                outputs={"result": observation.output} if observation.output is not None else None,
                error_code=observation.reason,
                ended_at=now if terminal else current.invocation.ended_at,
                local_wait_ended_at=now if terminal else current.invocation.local_wait_ended_at,
            )
            row.response_payload = _CALL_OBSERVATION.dump_python(observation, mode="json")
            self._write(row, value)
            if reported_usage is not None:
                usage, revision = reported_usage
                try:
                    with session.begin_nested():
                        ExternalObservabilityRepository.record_agent_call_receipt_usage(
                            session, invocation=row, usage=usage, revision=revision, now=now
                        )
                except (ExternalObservabilityError, SQLAlchemyError):
                    logger.warning("External Call reported usage was not recorded: call_id=%s", call.id)
            return observation

    def complete_agent_call_file_delivery(
        self,
        attempt: DispatchInput,
        receipt: ExternalCallSnapshot,
        *,
        original_reason: str | None,
        delivery_error: str | None,
    ) -> ExternalCallSnapshot:
        """Resolve the exact pending file delivery without changing the peer's terminal facts."""
        scope, permit = attempt.scope, attempt.permit
        with self._sessions.begin() as session:
            call = self._agent_call_owner(session, scope, permit.call_id, lock=True)
            row = self._agent_call_row(session, scope, call, lock=True)
            if (
                row is None
                or call.dispatch_token != permit.dispatch_token
                or row.connection_revision_id != permit.snapshot_id
                or row.remote_state != "completed"
            ):
                raise RuntimeError("call_unavailable", "The external file observation is no longer owned.")
            current = self._agent_call_record(row)
            if current.observation != receipt or current.observation.reason != CALL_FILES_PENDING:
                return current.observation
            state = receipt.state
            if delivery_error is not None and state == ExternalCallState.SUCCEEDED:
                state = ExternalCallState.FAILED
            resolved = replace(receipt, state=state, reason=delivery_error or original_reason)
            updated = replace(
                current.invocation,
                version=current.invocation.version + 1,
                error_code=resolved.reason,
                local_state=LocalState.FAILED if state == ExternalCallState.FAILED else current.invocation.local_state,
            )
            row.response_payload = _CALL_OBSERVATION.dump_python(resolved, mode="json")
            self._write(row, updated)
            return resolved

    @staticmethod
    def _task_already_owned(session: Session, owner: ExternalAgentInvocation, task_id: str | None) -> bool:
        """Reject a Task already mapped to another Invocation in the pinned verified revision."""
        if task_id is None:
            return False
        existing = session.scalar(
            select(ExternalAgentInvocation.id)
            .where(
                ExternalAgentInvocation.tenant_id == owner.tenant_id,
                ExternalAgentInvocation.agent_id == owner.agent_id,
                ExternalAgentInvocation.connection_revision_id == owner.connection_revision_id,
                ExternalAgentInvocation.remote_task_id == task_id,
                ExternalAgentInvocation.id != owner.id,
            )
            .limit(1)
            .with_for_update()
        )
        return existing is not None

    def lease_command(
        self, scope: RuntimeScope, command_id: str, *, now: datetime, lease_seconds: int
    ) -> LeasedCommand | None:
        """Fence a due, owned command or defer publication when a query must wait.

        Query admission failures update publication time without acquiring or
        modifying an execution lease.
        """
        with self._sessions() as session, session.begin():
            self._owner(session, scope)
            session.scalar(select(Tenant.id).where(Tenant.id == scope.tenant_id).with_for_update())
            row = session.scalar(
                select(ExternalAgentCommand)
                .where(
                    ExternalAgentCommand.id == command_id,
                    ExternalAgentCommand.tenant_id == scope.tenant_id,
                    ExternalAgentCommand.next_run_at <= _db_time(now),
                    or_(
                        ExternalAgentCommand.state == "ready",
                        (
                            (ExternalAgentCommand.state == "leased")
                            & (ExternalAgentCommand.lease_until <= _db_time(now))
                        ),
                    ),
                )
                .with_for_update()
            )
            if row is None:
                return None
            invocation = self._record(self._row(session, scope, row.invocation_id))
            if (
                row.kind in {CommandKind.DISPATCH, CommandKind.POLL, CommandKind.CANCEL}
                and invocation.connection_revision_id
            ):
                # Secret GC takes the same revision lock before deciding that
                # no legitimate I/O lease remains. If GC won, the pinned reader
                # fails closed; a worker never gets an already-reclaimed secret.
                session.scalar(
                    select(ExternalAgentConnectionRevision.id)
                    .where(
                        ExternalAgentConnectionRevision.id == invocation.connection_revision_id,
                        ExternalAgentConnectionRevision.tenant_id == scope.tenant_id,
                        ExternalAgentConnectionRevision.agent_id == invocation.agent_id,
                    )
                    .with_for_update()
                )
            if row.kind in {CommandKind.POLL, CommandKind.CANCEL}:
                defer_seconds = max(1, min(self._settings.query_defer_seconds, lease_seconds))
                publish_after = _db_time(now + timedelta(seconds=defer_seconds))
                if (
                    row.background
                    and session.scalar(
                        select(ExternalAgentCommand.id)
                        .where(
                            ExternalAgentCommand.tenant_id == scope.tenant_id,
                            ExternalAgentCommand.kind.in_((CommandKind.POLL, CommandKind.CANCEL)),
                            ExternalAgentCommand.background.is_(False),
                            ExternalAgentCommand.state == "ready",
                            ExternalAgentCommand.next_run_at <= _db_time(now),
                        )
                        .limit(1)
                    )
                    is not None
                ):
                    row.publish_after = publish_after
                    return None
                endpoint = session.scalar(
                    select(ExternalAgentConnectionRevision.interface_url).where(
                        ExternalAgentConnectionRevision.id == invocation.connection_revision_id,
                        ExternalAgentConnectionRevision.tenant_id == scope.tenant_id,
                    )
                )
                endpoint_key = _key(endpoint)
                leased = select(ExternalAgentCommand).where(
                    ExternalAgentCommand.tenant_id == scope.tenant_id,
                    ExternalAgentCommand.kind.in_((CommandKind.POLL, CommandKind.CANCEL)),
                    ExternalAgentCommand.state == "leased",
                    ExternalAgentCommand.lease_until > _db_time(now),
                    ExternalAgentCommand.id != row.id,
                )
                active = list(session.scalars(leased.with_for_update()))
                if (
                    any(item.invocation_id == invocation.id for item in active)
                    or len(active) >= self._settings.workspace_query_concurrency
                    or sum(item.endpoint_key == endpoint_key for item in active)
                    >= self._settings.endpoint_query_concurrency
                ):
                    row.publish_after = publish_after
                    return None
                row.endpoint_key = endpoint_key
            row.state = "leased"
            row.fence += 1
            row.attempts += 1
            row.lease_token = str(uuid4())
            lease_expires_at = now + timedelta(seconds=lease_seconds)
            row.lease_until = _db_time(lease_expires_at)
            return LeasedCommand(
                id=row.id,
                invocation_id=row.invocation_id,
                scope=scope,
                kind=CommandKind(row.kind),
                fence=row.fence,
                lease_expires_at=lease_expires_at,
                background=row.background,
            )

    def complete_command(self, command: LeasedCommand) -> None:
        with self._sessions() as session, session.begin():
            session.execute(
                update(ExternalAgentCommand)
                .where(
                    ExternalAgentCommand.id == command.id,
                    ExternalAgentCommand.tenant_id == command.scope.tenant_id,
                    ExternalAgentCommand.invocation_id == command.invocation_id,
                    ExternalAgentCommand.fence == command.fence,
                    ExternalAgentCommand.state == "leased",
                )
                .values(state="done", lease_until=None)
            )

    def due_commands(self, *, now: datetime, limit: int = 100) -> tuple[tuple[RuntimeScope, str], ...]:
        """Return DB-owned scopes for the scheduler, never payload-provided identities."""
        with self._sessions() as session:
            rows = session.execute(
                select(ExternalAgentCommand, ExternalAgentInvocation.runtime_snapshot["scope"])
                .join(ExternalAgentInvocation, ExternalAgentInvocation.id == ExternalAgentCommand.invocation_id)
                .where(
                    ExternalAgentCommand.next_run_at <= _db_time(now),
                    ExternalAgentInvocation.deleted_at.is_(None),
                    or_(
                        ExternalAgentCommand.state == "ready",
                        (
                            (ExternalAgentCommand.state == "leased")
                            & (ExternalAgentCommand.lease_until <= _db_time(now))
                        ),
                    ),
                )
                .order_by(ExternalAgentCommand.background, ExternalAgentCommand.next_run_at)
                .limit(limit)
            ).all()
            return tuple((_RUNTIME_SCOPE.validate_python(scope), command.id) for command, scope in rows)

    def claim_publishable_commands(self, *, now: datetime, limit: int = 100) -> tuple[tuple[RuntimeScope, str], ...]:
        """Fence broker publication separately from actual execution/query leases.

        Publishing can fail after this transaction. The fixed publication lease
        makes the same durable command discoverable again without broker floods;
        a worker still acquires its own I/O fence at execution time.
        """
        with self._sessions() as session, session.begin():
            rows = session.execute(
                select(ExternalAgentCommand, ExternalAgentInvocation.runtime_snapshot["scope"])
                .join(
                    ExternalAgentInvocation,
                    ExternalAgentInvocation.id == ExternalAgentCommand.invocation_id,
                )
                .where(
                    ExternalAgentCommand.next_run_at <= _db_time(now),
                    ExternalAgentInvocation.deleted_at.is_(None),
                    or_(
                        ExternalAgentCommand.publish_after.is_(None),
                        ExternalAgentCommand.publish_after <= _db_time(now),
                    ),
                    or_(
                        ExternalAgentCommand.state == "ready",
                        (ExternalAgentCommand.state == "leased") & (ExternalAgentCommand.lease_until <= _db_time(now)),
                    ),
                )
                .order_by(ExternalAgentCommand.background, ExternalAgentCommand.next_run_at)
                .limit(limit)
                .with_for_update(of=ExternalAgentCommand, skip_locked=True)
            ).all()
            for command, _scope in rows:
                command.publish_after = _db_time(now + timedelta(seconds=self._settings.command_lease_seconds))
            return tuple((_RUNTIME_SCOPE.validate_python(scope), command.id) for command, scope in rows)

    def close_unavailable_executions(self, *, now: datetime, limit: int = 100) -> int:
        """System-only local closure; revoked actors never gain an I/O capability.

        Preconditions: scheduler selects persisted owner identities, not an HTTP
        caller payload. Postconditions: hard-expired/revoked waiting executions
        become locally terminal with fixed TTL, stale commands are fenced and
        unresolved context stays reserved. This path never sends, polls, cancels,
        materializes files, exports content or resumes an unauthorized graph.
        """
        actor_role = ExternalAgentInvocation.runtime_snapshot["scope"]["actor_role"].as_string()
        account_valid = (
            select(Account.id)
            .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
            .where(
                Account.id == ExternalAgentInvocation.initiator_id,
                Account.status == AccountStatus.ACTIVE,
                TenantAccountJoin.tenant_id == ExternalAgentInvocation.tenant_id,
                or_(
                    ExternalAgentInvocation.origin == "production",
                    TenantAccountJoin.role.in_(("owner", "admin", "editor")),
                ),
            )
            .exists()
        )
        user_valid = (
            select(EndUser.id)
            .where(
                EndUser.id == ExternalAgentInvocation.initiator_id,
                EndUser.tenant_id == ExternalAgentInvocation.tenant_id,
                EndUser.app_id == ExternalAgentInvocation.app_id,
            )
            .exists()
        )
        app_valid = (
            select(App.id)
            .where(App.id == ExternalAgentInvocation.app_id, App.tenant_id == ExternalAgentInvocation.tenant_id)
            .exists()
        )
        unavailable = or_(
            (actor_role == "account") & ~account_valid,
            (actor_role == "end_user") & ~user_valid,
            ExternalAgentInvocation.app_id.is_not(None) & ~app_valid,
        )
        with self._sessions() as session, session.begin():
            rows = session.scalars(
                select(ExternalAgentInvocation)
                .where(
                    ExternalAgentInvocation.origin != ExternalOrigin.AGENT_CALL,
                    ExternalAgentInvocation.deleted_at.is_(None),
                    ExternalAgentInvocation.local_state.in_((LocalState.WAITING, LocalState.RETRY_PENDING)),
                    or_(ExternalAgentInvocation.logical_deadline <= _db_time(now), unavailable),
                )
                .order_by(ExternalAgentInvocation.logical_deadline)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            closed = 0
            for row in rows:
                value = self._record(row)
                valid_owner = True
                try:
                    self._owner(session, value.scope)
                    self._identity(session, value.scope, value.identity, dispatch=False)
                except RuntimeError:
                    valid_owner = False
                expired = now >= value.logical_deadline
                if expired or not valid_owner:
                    transition = (
                        ExternalInvocationAgg(value, self._settings).expire(now)
                        if expired
                        else ExternalInvocationAgg(value, self._settings).stop(now)
                    )
                    updated = transition.invocation
                    no_post = value.dispatched_at is None and value.remote_task_id is None
                    if no_post and value.submission_state in {SubmissionState.PREPARED, SubmissionState.SEND_STARTED}:
                        updated = replace(updated, submission_state=SubmissionState.REJECTED)
                        if value.submission_state == SubmissionState.SEND_STARTED:
                            updated = replace(
                                updated,
                                error_code="preparation_interrupted",
                                error_message="External preparation ended before a business request was sent.",
                            )
                    if not valid_owner:
                        updated = replace(
                            updated,
                            error_code="preparation_interrupted"
                            if no_post and value.submission_state == SubmissionState.SEND_STARTED
                            else "execution_access_revoked",
                            error_message="External preparation ended before a business request was sent."
                            if no_post and value.submission_state == SubmissionState.SEND_STARTED
                            else "Execution access is no longer available.",
                            queries_blocked=True,
                            submission_state=(
                                SubmissionState.REJECTED
                                if no_post
                                and value.submission_state in {SubmissionState.PREPARED, SubmissionState.SEND_STARTED}
                                else SubmissionState.UNKNOWN
                                if value.submission_state == SubmissionState.SEND_STARTED
                                else value.submission_state
                            ),
                        )
                    elif value.submission_state == SubmissionState.SEND_STARTED and not no_post:
                        updated = replace(updated, submission_state=SubmissionState.UNKNOWN)
                    self._write(row, updated)
                    session.execute(
                        update(ExternalAgentCommand)
                        .where(
                            ExternalAgentCommand.invocation_id == row.id,
                            ExternalAgentCommand.tenant_id == row.tenant_id,
                            ExternalAgentCommand.state.in_(("ready", "leased")),
                        )
                        .values(state="closed", fence=ExternalAgentCommand.fence + 1, lease_until=None)
                    )
                    if valid_owner:
                        self._commands(session, updated, transition.commands)
                    if row.context_slot_key:
                        slot = session.scalar(
                            select(ExternalAgentContextSlot)
                            .where(
                                ExternalAgentContextSlot.key == row.context_slot_key,
                                ExternalAgentContextSlot.tenant_id == row.tenant_id,
                                ExternalAgentContextSlot.reserved_invocation_id == row.id,
                            )
                            .with_for_update()
                        )
                        if slot is not None:
                            self._settle_slot(slot, None, terminal=no_post, unresolved=not no_post)
                    if value.identity.workflow_run_id is not None:
                        run = session.scalar(
                            select(WorkflowRun)
                            .where(
                                WorkflowRun.id == value.identity.workflow_run_id,
                                WorkflowRun.tenant_id == row.tenant_id,
                                WorkflowRun.app_id == row.app_id,
                                WorkflowRun.created_by == row.initiator_id,
                            )
                            .with_for_update()
                        )
                        if run is not None and str(run.status) in {"running", "paused"}:
                            run.stop_requested_at = _db_time(now)
                            run.status, run.error, run.finished_at = (
                                WorkflowExecutionStatus.FAILED,
                                updated.error_message,
                                _db_time(now),
                            )
                    caller = (
                        None
                        if row.node_execution_id is None
                        else session.scalar(
                            select(WorkflowNodeExecutionModel)
                            .where(
                                WorkflowNodeExecutionModel.id == row.node_execution_id,
                                WorkflowNodeExecutionModel.tenant_id == row.tenant_id,
                                WorkflowNodeExecutionModel.app_id == row.app_id,
                                WorkflowNodeExecutionModel.created_by == row.initiator_id,
                            )
                            .with_for_update()
                        )
                    )
                    if caller is not None and str(caller.status) in {"running", "paused", "retry"}:
                        caller.status, caller.error, caller.finished_at = (
                            WorkflowNodeExecutionStatus.FAILED,
                            updated.error_message,
                            _db_time(now),
                        )
                    closed += 1
            return closed

    def reconcile(self, scope: RuntimeScope, *, now: datetime, limit: int = 100) -> int:
        """Recover at most one bounded batch of orphaned Send markers.

        Active dispatch leases are excluded before the limit and rechecked
        under each invocation lock. Remaining orphans are picked up by the
        next durable scan; no business request is replayed.
        """
        if limit <= 0:
            raise ValueError("Reconciliation batch must be positive.")
        with self._sessions() as session, session.begin():
            self._owner(session, scope)
            active_lease = (
                select(ExternalAgentCommand.id)
                .where(
                    ExternalAgentCommand.tenant_id == ExternalAgentInvocation.tenant_id,
                    ExternalAgentCommand.invocation_id == ExternalAgentInvocation.id,
                    ExternalAgentCommand.kind == CommandKind.DISPATCH,
                    ExternalAgentCommand.state == "leased",
                    ExternalAgentCommand.lease_until > _db_time(now),
                )
                .exists()
            )
            rows = session.scalars(
                select(ExternalAgentInvocation)
                .where(
                    ExternalAgentInvocation.tenant_id == scope.tenant_id,
                    ExternalAgentInvocation.app_id == scope.app_id,
                    ExternalAgentInvocation.initiator_id == scope.initiator_id,
                    ExternalAgentInvocation.origin == scope.origin,
                    ExternalAgentInvocation.submission_state == SubmissionState.SEND_STARTED,
                    ExternalAgentInvocation.deleted_at.is_(None),
                    ~active_lease,
                )
                .order_by(ExternalAgentInvocation.created_at, ExternalAgentInvocation.id)
                .limit(limit)
                .with_for_update()
            ).all()
            recovered = 0
            for row in rows:
                lease = session.scalar(
                    select(ExternalAgentCommand.id)
                    .where(
                        ExternalAgentCommand.invocation_id == row.id,
                        ExternalAgentCommand.tenant_id == scope.tenant_id,
                        ExternalAgentCommand.kind == CommandKind.DISPATCH,
                        ExternalAgentCommand.state == "leased",
                        ExternalAgentCommand.lease_until > _db_time(now),
                    )
                    .limit(1)
                )
                if lease is None:
                    old = self._record(row)
                    no_post = old.dispatched_at is None and old.remote_task_id is None
                    changed = replace(
                        old,
                        version=old.version + 1,
                        submission_state=SubmissionState.REJECTED if no_post else SubmissionState.UNKNOWN,
                        local_state=(
                            LocalState.FAILED
                            if old.local_state in {LocalState.WAITING, LocalState.RETRY_PENDING}
                            else old.local_state
                        ),
                        error_code="preparation_interrupted" if no_post else old.error_code or "submission_unknown",
                        error_message="External preparation was interrupted before a business request was sent."
                        if no_post
                        else old.error_message
                        or ("Dispatch acceptance could not be confirmed; the business request was not replayed."),
                        ended_at=old.ended_at or now,
                        local_wait_ended_at=old.local_wait_ended_at or now,
                        tracking_deadline=old.tracking_deadline
                        or now + timedelta(seconds=self._settings.tracking_seconds),
                    )
                    self._write(row, changed)
                    self._commands(
                        session,
                        changed,
                        (CommandDraft(kind=CommandKind.WAKE, not_before=now, dedupe_key=f"{row.id}:unknown-wake"),),
                    )
                    if row.context_slot_key:
                        slot = session.get(ExternalAgentContextSlot, row.context_slot_key)
                        if slot is not None and slot.reserved_invocation_id == row.id:
                            self._settle_slot(slot, None, terminal=no_post, unresolved=not no_post)
                    recovered += 1
            return recovered

    def recovery_scopes(self, *, now: datetime, limit: int = 100) -> tuple[RuntimeScope, ...]:
        """Read DB-owned scopes with orphaned SEND_STARTED work; do not mutate in a query."""
        with self._sessions() as session:
            active_lease = (
                select(ExternalAgentCommand.id)
                .where(
                    ExternalAgentCommand.tenant_id == ExternalAgentInvocation.tenant_id,
                    ExternalAgentCommand.invocation_id == ExternalAgentInvocation.id,
                    ExternalAgentCommand.kind == CommandKind.DISPATCH,
                    ExternalAgentCommand.state == "leased",
                    ExternalAgentCommand.lease_until > _db_time(now),
                )
                .exists()
            )
            rows = session.scalars(
                select(ExternalAgentInvocation.runtime_snapshot["scope"])
                .where(
                    ExternalAgentInvocation.submission_state == SubmissionState.SEND_STARTED,
                    ExternalAgentInvocation.deleted_at.is_(None),
                    ExternalAgentInvocation.origin != ExternalOrigin.AGENT_CALL,
                    ~active_lease,
                )
                .order_by(ExternalAgentInvocation.created_at)
                .limit(limit)
            ).all()
            return tuple(dict.fromkeys(_RUNTIME_SCOPE.validate_python(scope) for scope in rows))

    def load_workflow_binding(self, scope: RuntimeScope, *, workflow_id: str, node_id: str):
        from services.external_agents.workflow_runtime import ExternalNodeJob, ExternalWorkflowBinding

        with self._sessions() as session:
            self._owner(session, scope)
            workflow = session.scalar(
                select(Workflow).where(
                    Workflow.id == workflow_id, Workflow.tenant_id == scope.tenant_id, Workflow.app_id == scope.app_id
                )
            )
            if workflow is None:
                raise RuntimeError("binding_unavailable", "The owning workflow is unavailable.")
            binding = session.scalar(
                select(WorkflowAgentNodeBinding).where(
                    WorkflowAgentNodeBinding.workflow_id == workflow_id,
                    WorkflowAgentNodeBinding.tenant_id == scope.tenant_id,
                    WorkflowAgentNodeBinding.app_id == scope.app_id,
                    WorkflowAgentNodeBinding.node_id == node_id,
                    WorkflowAgentNodeBinding.workflow_version == workflow.version,
                )
            )
            agent = (
                None
                if binding is None
                else session.scalar(
                    select(Agent).where(
                        Agent.id == binding.agent_id,
                        Agent.tenant_id == scope.tenant_id,
                        Agent.agent_kind == AgentKind.EXTERNAL_A2A,
                    )
                )
            )
            if binding is None or not binding.external_job_config or agent is None:
                raise RuntimeError("binding_unavailable", "Select an external agent before running.")
            return ExternalWorkflowBinding(
                agent_id=binding.agent_id,
                binding_epoch=binding.binding_epoch,
                job=ExternalNodeJob.model_validate(binding.external_job_config),
                original_reference=binding.original_reference,
            )

    def budget_deadline(self, scope: RuntimeScope, identity: ExecutionIdentity, *, now: datetime) -> datetime:
        """Restore the same run budget, excluding only an explicit Human-only pause."""
        with self._sessions() as session, session.begin():
            self._owner(session, scope)
            return self._budget(session, scope, identity, now)

    def pause_budget(
        self, scope: RuntimeScope, identity: ExecutionIdentity, *, human_only: bool, now: datetime
    ) -> None:
        """Persist stopped-clock marker only for a Human-only checkpoint."""
        if identity.workflow_run_id is None:
            return
        with self._sessions() as session, session.begin():
            self._owner(session, scope)
            row = session.scalar(
                select(ExternalWorkflowBudget)
                .where(
                    ExternalWorkflowBudget.workflow_run_id == identity.workflow_run_id,
                    ExternalWorkflowBudget.tenant_id == scope.tenant_id,
                    ExternalWorkflowBudget.app_id == scope.app_id,
                )
                .with_for_update()
            )
            if row is not None and human_only and row.human_pause_started_at is None:
                row.human_pause_started_at = _db_time(now)
                row.version += 1
