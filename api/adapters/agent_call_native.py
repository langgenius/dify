"""Prepare isolated native child runs and fence their durable history before Call completion."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

from dify_agent.protocol import (
    CreateExecutionBindingRequest,
    CreateExecutionBindingResponse,
    DestroyExecutionBindingRequest,
    RunFailedEvent,
    RunLayerSpec,
    RunSucceededEvent,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from pydantic import JsonValue, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_launch import AgentCallLaunch, AgentCallLaunchGateway
from adapters.agent_call_material_access import material_files, material_grants
from adapters.agent_call_native_observability import (
    PrepareNativeTrace,
    RecordNativeUsage,
    prepare_native_call_trace,
    record_native_call_usage,
)
from adapters.agent_call_workspace import allocate_child_binding, lock_live_dispatch
from clients.agent_backend.client import AgentBackendRunClient
from clients.agent_backend.errors import AgentBackendRequestBuildError
from core.agent.workspace import AgentWorkspaceError, AgentWorkspaceNotFoundError, WorkspaceOwnerScope
from core.app.apps.agent_app.runtime_request_builder import (
    AgentAppRuntimeBuildContext,
    AgentAppRuntimeRequestBuilder,
    AgentAppRuntimeRequestBuildError,
)
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from core.app.file_access import FileAccessScope, bind_file_access_scope
from graphon.file import File, FileTransferMethod
from libs.datetime_utils import naive_utc_now
from models.agent import (
    Agent,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentKind,
    AgentScope,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.agent_call import AgentCall, AgentCallContext, AgentCallParentRun
from models.agent_config_entities import AgentSoulConfig
from models.enums import AppStatus, ConversationFromSource, MessageStatus
from models.model import App, AppMode, Conversation, Message
from repositories.agent.agent_runtime_app import create_hidden_backing_app
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository, validate_binding_generation
from repositories.agent_call_targets import SQLAlchemyAgentCallTargetStore
from repositories.agent_calls.repository import _root_parent
from services.agent.workspace_service import AgentWorkspaceService, PreparedBinding
from services.agent_call_targets.contracts import TargetState
from services.agent_calls.contracts import (
    AgentCallError,
    DispatchInput,
    ParentNotActiveError,
    ParentSurface,
    PrincipalKind,
    QueuedCall,
    TargetKind,
    TemporaryCallConfiguration,
    native_call_idempotency_key,
    output_format_instruction,
)
from services.agent_calls.log_privacy import CALL_CONVERSATION_NAME_LIMIT, call_task_title, sanitize_log_payload
from services.agent_calls.native_execution import (
    NativeChildUnavailableError,
    NativeObservationUnavailableError,
    NativeTerminal,
)
from services.agent_calls.native_metadata import NativeCallAssociation, NativeTerminalMetadata
from services.agent_calls.ports import AgentCallPolicy
from services.agent_calls.service import AgentCallService


def _time(value: datetime) -> datetime:
    return value if value.tzinfo is None else value.astimezone(UTC).replace(tzinfo=None)


def _task(value: JsonValue) -> str:
    """Render only the explicit business input; no Parent memory, messages or implicit variables."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)


def _retired_workflow_binding(session: Session, attempt: DispatchInput, conversation: Conversation) -> bool:
    """Only a closed Workflow tree can discard a late snapshot from its own retired child workspace."""
    if attempt.parent_closed_at is None:
        return False
    root = _root_parent(session, attempt.scope)
    if (
        root is None
        or root.surface != ParentSurface.WORKFLOW
        or root.closed_at is None
        or root.workflow_run_id != attempt.scope.root_run_id
        or root.parent_node_execution_id is None
    ):
        return False
    owner = WorkspaceOwnerScope(
        attempt.scope.tenant_id, conversation.app_id, AgentWorkspaceOwnerType.CONVERSATION, conversation.id
    )
    return (
        session.scalar(
            select(AgentWorkspaceBinding.id)
            .join(AgentWorkspace, AgentWorkspace.id == AgentWorkspaceBinding.workspace_id)
            .where(
                AgentWorkspaceBinding.id == conversation.agent_workspace_binding_id,
                AgentWorkspaceBinding.tenant_id == owner.tenant_id,
                AgentWorkspaceBinding.app_id == owner.app_id,
                AgentWorkspaceBinding.agent_id == attempt.permit.target.id,
                AgentWorkspaceBinding.agent_config_version_id == attempt.permit.snapshot_id,
                AgentWorkspaceBinding.agent_config_version_kind == AgentConfigVersionKind.SNAPSHOT,
                AgentWorkspaceBinding.status == AgentWorkingResourceStatus.RETIRED,
                AgentWorkspace.tenant_id == owner.tenant_id,
                AgentWorkspace.app_id == owner.app_id,
                AgentWorkspace.owner_type == owner.owner_type,
                AgentWorkspace.owner_id == owner.owner_id,
                AgentWorkspace.owner_scope_key == owner.owner_scope_key,
                AgentWorkspace.status == AgentWorkingResourceStatus.RETIRED,
            )
            .with_for_update()
        )
        is not None
    )


@dataclass(frozen=True)
class _ChildSession:
    tenant_id: str
    app_id: str
    agent_id: str
    snapshot_id: str
    conversation_id: str
    binding_id: str
    backend_binding_ref: str
    soul: AgentSoulConfig
    history: SessionSnapshot | None
    files: tuple[File, ...]


class NativeAgentCallAdapter:
    """Use an exact native permit with a context-owned workspace and original execution principal.

    The worker owns submission lifecycle and event polling. This adapter never
    retries a backend create, fabricates a native result, borrows the target's
    creator identity, or copies Parent history. Confirmed preparation errors
    precede create_run; backend errors propagate for uncertain-submission handling.
    """

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        client: AgentBackendRunClient,
        allocate: Callable[[CreateExecutionBindingRequest], CreateExecutionBindingResponse],
        destroy: Callable[[DestroyExecutionBindingRequest], None],
        launches: AgentCallLaunchGateway,
        policy: AgentCallPolicy,
        calls: AgentCallService,
        request_builder: AgentAppRuntimeRequestBuilder | None = None,
        prepare_native_trace: PrepareNativeTrace | None = None,
        record_native_usage: RecordNativeUsage | None = None,
    ) -> None:
        """Borrow trusted transports; an injected request builder must have root delegation disabled."""
        self._sessions = session_factory
        self._client = client
        self._allocate = allocate
        self._destroy = destroy
        self._launches = launches
        self._policy = policy
        self._calls = calls
        self._builder = request_builder or AgentAppRuntimeRequestBuilder()
        self._prepare_native_trace = prepare_native_trace
        self._record_native_usage = record_native_usage

    def _fresh(self, attempt: DispatchInput) -> DispatchInput:
        """Reject stopped, changed or already-submitted attempts before any native create."""
        try:
            current = self._calls.get_dispatch(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token)
        except ParentNotActiveError as exc:
            raise NativeChildUnavailableError("parent_not_active") from exc
        except AgentCallError as exc:
            raise NativeChildUnavailableError("native_dispatch_unavailable") from exc
        if (
            current.permit != attempt.permit
            or current.context_generation != attempt.context_generation
            or current.input_data != attempt.input_data
            or current.material_ids != attempt.material_ids
            or current.previous_call_id != attempt.previous_call_id
            or current.output_format != attempt.output_format
        ):
            raise NativeChildUnavailableError("native_dispatch_changed")
        if current.execution_ref is not None:
            raise NativeChildUnavailableError("native_already_started")
        if (
            current.stop_requested_at is not None
            or current.parent_closed_at is not None
            or _time(current.deadline_at) <= naive_utc_now()
        ):
            raise NativeChildUnavailableError("parent_not_active")
        return current

    def _authorize(self, attempt: DispatchInput) -> None:
        decision = self._policy.check_dispatch(
            attempt.scope,
            QueuedCall(attempt.permit.call_id, attempt.permit.target, attempt.material_ids, attempt.permit.snapshot_id),
        )
        if not decision.allowed:
            raise NativeChildUnavailableError(decision.reason or "native_target_unavailable")
        if decision.snapshot_id != attempt.permit.snapshot_id:
            raise NativeChildUnavailableError("snapshot_unavailable")

    def start(self, attempt: DispatchInput) -> str:
        """Create at most one exact request; a final live gate follows slow workspace/model preparation."""
        if attempt.permit.target.kind != TargetKind.DIFY or attempt.permit.context_id is None:
            raise NativeChildUnavailableError("native_target_required")
        self._fresh(attempt)
        self._authorize(attempt)
        self._ensure_runtime_app(attempt)
        child = self._prepare_session(attempt)
        grants = material_grants(child.files, FileTransferMethod.LOCAL_FILE)
        tracing = prepare_native_call_trace(attempt, self._prepare_native_trace)

        def prepare_child_delegation(capture: TemporaryCallConfiguration | None) -> AgentCallLaunch | None:
            try:
                return self._launches.child(
                    attempt.scope,
                    attempt.permit,
                    app_id=child.app_id,
                    soul=child.soul,
                    granted_upload_ids=grants,
                    deadline_at=attempt.deadline_at,
                    temporary_configuration=capture,
                )
            except AgentCallError as exc:
                raise NativeChildUnavailableError("native_delegation_unavailable") from exc

        effective_soul = child.soul
        format_note = output_format_instruction(attempt.output_format)
        if format_note is not None:
            effective_soul = child.soul.model_copy(deep=True)
            base_prompt = (effective_soul.prompt.system_prompt or "").strip()
            effective_soul.prompt.system_prompt = f"{base_prompt}\n\n{format_note}" if base_prompt else format_note

        context = AgentAppRuntimeBuildContext(
            dify_context=DifyRunContext(
                tenant_id=child.tenant_id,
                app_id=child.app_id,
                user_id=attempt.scope.principal_id,
                user_from=UserFrom.ACCOUNT
                if attempt.scope.principal_kind == PrincipalKind.ACCOUNT
                else UserFrom.END_USER,
                invoke_from=InvokeFrom.DEBUGGER
                if attempt.scope.principal_kind == PrincipalKind.ACCOUNT
                else InvokeFrom.SERVICE_API,
                trace_session_id=tracing.session_id if tracing is not None else None,
            ),
            agent_id=child.agent_id,
            agent_config_snapshot_id=child.snapshot_id,
            agent_soul=effective_soul,
            conversation_id=child.conversation_id,
            user_query=_task(attempt.input_data),
            idempotency_key=native_call_idempotency_key(attempt.permit.target.kind, attempt.permit.call_id),
            binding_id=child.binding_id,
            backend_binding_ref=child.backend_binding_ref,
            session_snapshot=child.history,
            files=child.files,
            inputs=attempt.input_data if isinstance(attempt.input_data, dict) else {},
            prepare_child_delegation=prepare_child_delegation,
            child_tracing=tracing,
        )
        file_scope = FileAccessScope(
            tenant_id=child.tenant_id,
            user_id=attempt.scope.principal_id,
            user_from=context.dify_context.user_from,
            invoke_from=context.dify_context.invoke_from,
            granted_upload_file_ids=grants,
            granted_tool_file_ids=material_grants(child.files, FileTransferMethod.TOOL_FILE),
        )
        try:
            with bind_file_access_scope(file_scope):
                prepared = self._builder.build(context)
        except (AgentAppRuntimeRequestBuildError, AgentBackendRequestBuildError, ValueError) as exc:
            raise NativeChildUnavailableError("native_request_unavailable") from exc
        request = prepared.request.model_copy(deep=True)
        request.idempotency_key = context.idempotency_key
        # These dispatch credentials are added only after the normal builder's redacted view exists.
        request.composition.layers.append(
            RunLayerSpec(
                name="agent_call_child",
                config={"call_id": attempt.permit.call_id, "dispatch_token": attempt.permit.dispatch_token},
            )
        )
        request.metadata["agent_call"] = {
            "call_id": attempt.permit.call_id,
            "context_id": child.conversation_id,
            "root_run_id": attempt.scope.root_run_id,
            "parent_run_id": attempt.scope.parent_run_id,
            "snapshot_id": child.snapshot_id,
        }
        self._authorize(attempt)
        self._fresh(attempt)
        return self._client.create_run(request).run_id

    def _ensure_runtime_app(self, attempt: DispatchInput) -> None:
        """Commit a missing Roster runtime App before workspace allocation can block.

        Only an authorized, active tenant-native Roster target with no existing
        App reference may acquire this internal App. Existing references are
        never repaired or replaced; the normal preparation gate validates them.
        The target creator supplies metadata only, never execution authority.
        """
        with self._sessions.begin() as session:
            agent = session.scalar(
                select(Agent)
                .where(
                    Agent.id == attempt.permit.target.id,
                    Agent.tenant_id == attempt.scope.tenant_id,
                    Agent.agent_kind == AgentKind.DIFY_AGENT,
                    Agent.scope == AgentScope.ROSTER,
                    Agent.status == AgentStatus.ACTIVE,
                )
                .with_for_update()
            )
            if agent is None:
                raise NativeChildUnavailableError("snapshot_unavailable")
            if agent.app_id is None and agent.backing_app_id is None:
                facts = SQLAlchemyAgentCallTargetStore.read_targets_in_session(
                    session,
                    tenant_id=attempt.scope.tenant_id,
                    targets=(attempt.permit.target,),
                    pinned_version=attempt.permit.snapshot_id,
                )
                if not facts or facts[0].state != TargetState.AVAILABLE:
                    raise NativeChildUnavailableError("snapshot_unavailable")
                try:
                    app = create_hidden_backing_app(
                        session,
                        tenant_id=agent.tenant_id,
                        account_id=agent.created_by,
                        name=agent.name,
                        description=agent.description,
                        icon_type=agent.icon_type,
                        icon=agent.icon,
                        icon_background=agent.icon_background,
                    )
                except ValueError as exc:
                    raise NativeChildUnavailableError("native_runtime_app_unavailable") from exc
                agent.backing_app_id = app.id
                session.flush()

    def _locked_context(self, session: Session, attempt: DispatchInput) -> AgentCallContext | None:
        """Lock the actual Parent, Call and context in repository order; retain the current generation only."""
        parent = session.scalar(
            select(AgentCallParentRun)
            .where(
                AgentCallParentRun.id == attempt.scope.parent_run_id,
                AgentCallParentRun.tenant_id == attempt.scope.tenant_id,
            )
            .with_for_update()
        )
        call = session.scalar(
            select(AgentCall)
            .where(
                AgentCall.id == attempt.permit.call_id,
                AgentCall.tenant_id == attempt.scope.tenant_id,
                AgentCall.parent_run_id == attempt.scope.parent_run_id,
            )
            .with_for_update()
        )
        context = session.scalar(
            select(AgentCallContext)
            .where(
                AgentCallContext.id == attempt.permit.context_id,
                AgentCallContext.tenant_id == attempt.scope.tenant_id,
            )
            .with_for_update()
        )
        if (
            parent is None
            or call is None
            or context is None
            or call.dispatch_token != attempt.permit.dispatch_token
            or call.context_id != context.id
            or context.active_call_id != call.id
            or context.generation != attempt.context_generation
            or call.context_generation != context.generation
            or context.snapshot_id != attempt.permit.snapshot_id
            or call.snapshot_id != attempt.permit.snapshot_id
        ):
            return None
        return context

    def _prepare_session(self, attempt: DispatchInput) -> _ChildSession:
        """Reuse an exact active participant or allocate outside all database transactions.

        Only a still-live dispatch may attach the new binding. Its Conversation
        and workspace become visible together, never during backend allocation.
        """
        try:
            with self._sessions.begin() as session:
                prepared = self._child_session(session, attempt, allocated=None)
            if isinstance(prepared, _ChildSession):
                return prepared

            with allocate_child_binding(prepared, self._sessions, self._allocate, self._destroy) as allocation:
                self._authorize(attempt)
                with self._sessions.begin() as session:
                    lock_live_dispatch(session, attempt)
                    child = self._child_session(session, attempt, allocated=(prepared, allocation))
                    if isinstance(child, PreparedBinding):
                        raise NativeChildUnavailableError("native_context_unavailable")
                    return child
        except AgentWorkspaceError as exc:
            raise NativeChildUnavailableError("native_workspace_unavailable") from exc

    @staticmethod
    def _child_session(
        session: Session,
        attempt: DispatchInput,
        *,
        allocated: tuple[PreparedBinding, CreateExecutionBindingResponse] | None,
    ) -> _ChildSession | PreparedBinding:
        """Read the current target and either reuse its binding or plan an allocation.

        If allocation has finished, revalidate its exact target and owner under
        the dispatch lock before atomically staging the ledger and Conversation.
        """
        facts = SQLAlchemyAgentCallTargetStore.read_targets_in_session(
            session,
            tenant_id=attempt.scope.tenant_id,
            targets=(attempt.permit.target,),
            pinned_version=attempt.permit.snapshot_id,
        )
        if not facts or facts[0].state != TargetState.AVAILABLE:
            raise NativeChildUnavailableError("snapshot_unavailable")
        agent = session.scalar(
            select(Agent).where(
                Agent.id == attempt.permit.target.id,
                Agent.tenant_id == attempt.scope.tenant_id,
                Agent.agent_kind == AgentKind.DIFY_AGENT,
                Agent.scope == AgentScope.ROSTER,
                Agent.status == AgentStatus.ACTIVE,
            )
        )
        snapshot = session.scalar(
            select(AgentConfigSnapshot).where(
                AgentConfigSnapshot.id == attempt.permit.snapshot_id,
                AgentConfigSnapshot.tenant_id == attempt.scope.tenant_id,
                AgentConfigSnapshot.agent_id == attempt.permit.target.id,
            )
        )
        if agent is None or snapshot is None:
            raise NativeChildUnavailableError("snapshot_unavailable")
        app_id = agent.backing_app_id or agent.app_id
        app = (
            session.scalar(
                select(App).where(
                    App.id == app_id,
                    App.tenant_id == attempt.scope.tenant_id,
                    App.mode == AppMode.AGENT,
                    App.status == AppStatus.NORMAL,
                )
            )
            if app_id is not None
            else None
        )
        if app is None:
            raise NativeChildUnavailableError("native_app_unavailable")
        soul = AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
        if soul.model is None:
            raise NativeChildUnavailableError("agent_model_not_configured")
        conversation_id = attempt.permit.context_id
        assert conversation_id is not None
        conversation = session.get(Conversation, conversation_id, with_for_update=True)
        owner_scope = WorkspaceOwnerScope(
            attempt.scope.tenant_id, app.id, AgentWorkspaceOwnerType.CONVERSATION, conversation_id
        )
        workspaces = AgentWorkspaceRepository(session=session)
        if conversation is None:
            if allocated is None:
                return AgentWorkspaceService.prepare_binding(
                    store=workspaces,
                    scope=owner_scope,
                    agent_id=agent.id,
                    base_home_snapshot_id=snapshot.home_snapshot_id,
                    agent_config_version_id=snapshot.id,
                    agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
                )
            plan, allocation = allocated
            if (
                owner_scope != plan.scope
                or agent.id != plan.agent_id
                or snapshot.id != plan.agent_config_version_id
                or snapshot.home_snapshot_id != plan.base_home_snapshot_id
            ):
                raise NativeChildUnavailableError("native_context_unavailable")
            plan.revalidate(workspaces)
            binding_id = plan.stage(workspaces, allocation).id
            is_account = attempt.scope.principal_kind == PrincipalKind.ACCOUNT
            conversation = Conversation(
                id=conversation_id,
                app_id=app.id,
                mode=AppMode.AGENT,
                name=call_task_title(attempt.input_data)[:CALL_CONVERSATION_NAME_LIMIT],
                from_source=ConversationFromSource.CONSOLE if is_account else ConversationFromSource.API,
                from_account_id=attempt.scope.principal_id if is_account else None,
                from_end_user_id=None if is_account else attempt.scope.principal_id,
                agent_workspace_binding_id=binding_id,
            )
            session.add(conversation)
            session.flush()
        else:
            owner = (
                conversation.from_account_id
                if attempt.scope.principal_kind == PrincipalKind.ACCOUNT
                else conversation.from_end_user_id
            )
            if (
                allocated is not None
                or conversation.app_id != app.id
                or conversation.is_deleted
                or owner != attempt.scope.principal_id
                or conversation.agent_workspace_binding_id is None
            ):
                raise NativeChildUnavailableError("native_context_unavailable")
            binding_id = conversation.agent_workspace_binding_id
        binding = workspaces.get_active_binding(
            tenant_id=attempt.scope.tenant_id,
            binding_id=binding_id,
            expected_owner_scope=owner_scope,
            for_update=True,
        )
        if binding is None or binding.agent_id != agent.id:
            raise NativeChildUnavailableError("native_context_unavailable")
        validate_binding_generation(
            binding,
            base_home_snapshot_id=snapshot.home_snapshot_id,
            agent_config_version_id=snapshot.id,
            agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        )
        files = material_files(session, attempt)
        history = SessionSnapshot.model_validate_json(binding.session_snapshot) if binding.session_snapshot else None
        return _ChildSession(
            attempt.scope.tenant_id,
            app.id,
            agent.id,
            snapshot.id,
            conversation_id,
            binding.id,
            binding.backend_binding_ref,
            soul,
            history,
            files,
        )

    def record_terminal(self, attempt: DispatchInput, event: NativeTerminal) -> None:
        """Persist this owner's session and target Message atomically before the worker finishes the Call.

        A stale generation cannot overwrite a successor's history. A conflicting
        terminal cannot replace the first target log. Child receipts are settled
        only after the fenced snapshot transaction has committed.
        """
        try:
            current = self._calls.get_dispatch(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token)
        except AgentCallError as exc:
            raise NativeObservationUnavailableError() from exc
        if current.execution_ref is None or UUID(event.run_id) != UUID(current.execution_ref):
            raise NativeObservationUnavailableError()
        fingerprint = sha256(event.model_dump_json(exclude={"created_at"}).encode()).hexdigest()
        snapshot = event.data.session_snapshot
        with self._sessions.begin() as session:
            if self._locked_context(session, attempt) is None:
                return
            conversation = session.get(Conversation, attempt.permit.context_id, with_for_update=True)
            if conversation is None or conversation.agent_workspace_binding_id is None:
                raise NativeObservationUnavailableError()
            metadata = NativeTerminalMetadata(
                native_terminal_fingerprint=fingerprint,
                agent_call=NativeCallAssociation(
                    call_id=attempt.permit.call_id,
                    context_id=conversation.id,
                    root_run_id=attempt.scope.root_run_id,
                    parent_run_id=attempt.scope.parent_run_id,
                    snapshot_id=attempt.permit.snapshot_id,
                    native_run_id=event.run_id,
                ),
            )
            existing = session.get(Message, attempt.permit.call_id, with_for_update=True)
            if existing is not None:
                try:
                    recorded = NativeTerminalMetadata.model_validate_json(existing.message_metadata or "{}")
                except ValidationError as exc:
                    raise NativeObservationUnavailableError() from exc
                if (
                    existing.app_id != conversation.app_id
                    or existing.conversation_id != conversation.id
                    or recorded != metadata
                ):
                    raise NativeObservationUnavailableError()
            else:
                if snapshot is not None:
                    try:
                        AgentWorkspaceRepository(session=session).save_binding_session_snapshot(
                            tenant_id=attempt.scope.tenant_id,
                            binding_id=conversation.agent_workspace_binding_id,
                            session_snapshot=snapshot.model_dump_json(),
                        )
                    except AgentWorkspaceNotFoundError as exc:
                        # The active-binding lookup returned no row. Workflow cleanup may already
                        # have retired this exact one-run workspace before the terminal was observed.
                        if not _retired_workflow_binding(session, current, conversation):
                            raise NativeObservationUnavailableError() from exc
                    except AgentWorkspaceError as exc:
                        raise NativeObservationUnavailableError() from exc
                message = Message(
                    id=attempt.permit.call_id,
                    app_id=conversation.app_id,
                    conversation_id=conversation.id,
                    query=_task(sanitize_log_payload(attempt.input_data)),
                    message=[],
                    answer=_task(sanitize_log_payload(event.data.output))
                    if isinstance(event, RunSucceededEvent)
                    else "",
                    from_source=conversation.from_source,
                    from_account_id=conversation.from_account_id,
                    from_end_user_id=conversation.from_end_user_id,
                    agent_based=True,
                    app_mode=AppMode.AGENT,
                    status=MessageStatus.NORMAL if isinstance(event, RunSucceededEvent) else MessageStatus.ERROR,
                    error=None
                    if isinstance(event, RunSucceededEvent)
                    else "native_run_failed"
                    if isinstance(event, RunFailedEvent)
                    else "native_run_stopped",
                    message_metadata=metadata.model_dump_json(),
                )
                session.add(message)
        self._launches.settle_child(attempt.permit.call_id, event.run_id, snapshot)
        record_native_call_usage(attempt, event, self._record_native_usage)
