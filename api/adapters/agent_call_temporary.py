"""Execute asset-free Temporary Calls in context-owned empty workspaces.

Only API-captured effective settings enter the private preparer. Parent history,
mutable Home contents, workspace files, Conversations and Messages are never
copied or created. Each context retains one fenced binding for continuation.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Protocol
from uuid import UUID

from dify_agent.layers.execution_context import ApplicationTracingContext
from dify_agent.protocol import (
    CreateExecutionBindingRequest,
    CreateExecutionBindingResponse,
    CreateRunRequest,
    DestroyExecutionBindingRequest,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_material_access import material_files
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
from graphon.enums import WorkflowExecutionStatus
from graphon.file import File
from libs.datetime_utils import naive_utc_now
from models.agent import AgentConfigVersionKind, AgentWorkspaceOwnerType
from models.agent_call import AgentCall, AgentCallContext, AgentCallParentRun
from models.model import App, Conversation
from models.workflow import WorkflowRun
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository, validate_binding_generation
from services.agent.workspace_service import AgentWorkspaceService
from services.agent_calls.contracts import (
    AgentCallError,
    DispatchInput,
    ParentNotActiveError,
    ParentSurface,
    QueuedCall,
    TargetKind,
    native_call_idempotency_key,
)
from services.agent_calls.native_execution import (
    NativeChildUnavailableError,
    NativeObservationUnavailableError,
    NativeTerminal,
)
from services.agent_calls.ports import AgentCallPolicy
from services.agent_calls.service import AgentCallService


class TemporaryRunPreparer(Protocol):
    """Build one request from trusted captured settings and this context's state only."""

    def __call__(
        self,
        attempt: DispatchInput,
        *,
        binding_id: str,
        backend_binding_ref: str,
        session_snapshot: SessionSnapshot | None,
        output_directory: str,
        files: tuple[File, ...],
        tracing: ApplicationTracingContext | None = None,
    ) -> CreateRunRequest: ...


@dataclass(frozen=True)
class _TemporaryWorkspace:
    binding_id: str
    backend_binding_ref: str
    history: SessionSnapshot | None
    output_directory: str


def _time(value: datetime) -> datetime:
    return value if value.tzinfo is None else value.astimezone(UTC).replace(tzinfo=None)


def _owner(attempt: DispatchInput) -> WorkspaceOwnerScope:
    """Address only a real durable child context under its original resource App."""
    if attempt.permit.context_id is None:
        raise NativeChildUnavailableError("temporary_context_unavailable")
    return WorkspaceOwnerScope(
        attempt.scope.tenant_id,
        attempt.scope.app_id,
        AgentWorkspaceOwnerType.AGENT_CALL_CONTEXT,
        attempt.permit.context_id,
    )


class TemporaryAgentCallAdapter:
    """Prepare one native submission without creating an Agent asset or asset log.

    The existing worker owns transport uncertainty, stop and terminal outcomes.
    This adapter checks live authority before and after slow preparation and
    persists only the exact context owner's native session before Call finish.
    """

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        client: AgentBackendRunClient,
        allocate: Callable[[CreateExecutionBindingRequest], CreateExecutionBindingResponse],
        destroy: Callable[[DestroyExecutionBindingRequest], None],
        prepare: TemporaryRunPreparer,
        policy: AgentCallPolicy,
        calls: AgentCallService,
        prepare_native_trace: PrepareNativeTrace | None = None,
        record_native_usage: RecordNativeUsage | None = None,
    ) -> None:
        """Receive trusted transports and an API-owned preparer; no model chooses configuration or URLs."""
        self._sessions = session_factory
        self._client = client
        self._allocate = allocate
        self._destroy = destroy
        self._prepare = prepare
        self._policy = policy
        self._calls = calls
        self._prepare_native_trace = prepare_native_trace
        self._record_native_usage = record_native_usage

    def _fresh(self, attempt: DispatchInput) -> DispatchInput:
        """Reject changed worker inputs or inactive ownership before backend submission."""
        try:
            current = self._calls.get_dispatch(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token)
        except ParentNotActiveError as exc:
            raise NativeChildUnavailableError("parent_not_active") from exc
        except AgentCallError as exc:
            raise NativeChildUnavailableError("temporary_dispatch_unavailable") from exc
        if (
            current.permit != attempt.permit
            or current.context_generation != attempt.context_generation
            or current.input_data != attempt.input_data
            or current.material_ids != attempt.material_ids
            or current.previous_call_id != attempt.previous_call_id
            or current.output_format != attempt.output_format
            or current.temporary_configuration != attempt.temporary_configuration
        ):
            raise NativeChildUnavailableError("temporary_dispatch_changed")
        if current.execution_ref is not None:
            raise NativeChildUnavailableError("temporary_already_started")
        if (
            current.stop_requested_at is not None
            or current.parent_closed_at is not None
            or _time(current.deadline_at) <= naive_utc_now()
        ):
            raise NativeChildUnavailableError("parent_not_active")
        return current

    def _authorize(self, attempt: DispatchInput) -> None:
        """Recheck the original actor, creation switch, selected uploads and immutable plan pin."""
        decision = self._policy.check_dispatch(
            attempt.scope,
            QueuedCall(attempt.permit.call_id, attempt.permit.target, attempt.material_ids, attempt.permit.snapshot_id),
        )
        if not decision.allowed:
            raise NativeChildUnavailableError(decision.reason or "temporary_unavailable")
        if decision.snapshot_id != attempt.permit.snapshot_id:
            raise NativeChildUnavailableError("snapshot_unavailable")

    def start(self, attempt: DispatchInput) -> str:
        """Create one request from a live Temporary permit; no unverified state reaches create_run."""
        if attempt.permit.target.kind != TargetKind.TEMPORARY or attempt.permit.context_id is None:
            raise NativeChildUnavailableError("temporary_target_required")
        config = attempt.temporary_configuration
        if config is None:
            raise NativeChildUnavailableError("temporary_configuration_unavailable")
        self._fresh(attempt)
        self._authorize(attempt)
        workspace = self._workspace(attempt)
        with self._sessions() as session:
            files = material_files(session, attempt)
        tracing = prepare_native_call_trace(attempt, self._prepare_native_trace)
        try:
            request = self._prepare(
                attempt,
                binding_id=workspace.binding_id,
                backend_binding_ref=workspace.backend_binding_ref,
                session_snapshot=workspace.history,
                output_directory=workspace.output_directory,
                files=files,
                tracing=tracing,
            )
        except (AgentBackendRequestBuildError, ValueError) as exc:
            raise NativeChildUnavailableError("temporary_request_unavailable") from exc
        if any(layer.name == "agent_call" for layer in request.composition.layers):
            raise NativeChildUnavailableError("temporary_delegation_forbidden")
        channels = [layer for layer in request.composition.layers if layer.name == "agent_call_child"]
        if len(channels) != 1 or channels[0].config != {
            "call_id": attempt.permit.call_id,
            "dispatch_token": attempt.permit.dispatch_token,
        }:
            raise NativeChildUnavailableError("temporary_child_channel_unavailable")
        request = request.model_copy(deep=True)
        request.idempotency_key = native_call_idempotency_key(attempt.permit.target.kind, attempt.permit.call_id)
        request.metadata["agent_call"] = {
            "call_id": attempt.permit.call_id,
            "context_id": attempt.permit.context_id,
            "target_kind": TargetKind.TEMPORARY.value,
            "root_run_id": attempt.scope.root_run_id,
            "parent_run_id": attempt.scope.parent_run_id,
            "snapshot_id": attempt.permit.snapshot_id,
        }
        self._authorize(attempt)
        self._fresh(attempt)
        with self._sessions.begin() as session:
            self._require_source_owner(session, attempt, lock=True)
        self._fresh(attempt)
        return self._client.create_run(request).run_id

    @staticmethod
    def _require_source_owner(session: Session, attempt: DispatchInput, *, lock: bool) -> None:
        """Lock a live real product owner before allocation or submission.

        Conversation deletion locks the same row before retiring workspaces.
        A staging caller retains the lock until its binding is durable. Network
        allocation/submission never holds this row, so owner stop remains timely.
        This gate proves resource ownership, never substitutes for actor policy.
        """
        scope = attempt.scope
        if scope.surface == ParentSurface.AGENT_APP:
            query = select(Conversation.id).where(
                Conversation.id == scope.conversation_id,
                Conversation.app_id == scope.app_id,
                Conversation.is_deleted.is_(False),
                select(App.id).where(App.id == scope.app_id, App.tenant_id == scope.tenant_id).exists(),
            )
        elif scope.workflow_run_id is None:
            query = select(App.id).where(App.id == scope.app_id, App.tenant_id == scope.tenant_id)
        else:
            query = select(WorkflowRun.id).where(
                WorkflowRun.id == scope.workflow_run_id,
                WorkflowRun.tenant_id == scope.tenant_id,
                WorkflowRun.app_id == scope.app_id,
                WorkflowRun.status.in_(
                    (WorkflowExecutionStatus.SCHEDULED, WorkflowExecutionStatus.RUNNING, WorkflowExecutionStatus.PAUSED)
                ),
                WorkflowRun.stop_requested_at.is_(None),
            )
        if lock:
            query = query.with_for_update()
        owner = session.scalar(query)
        if owner is None:
            raise NativeChildUnavailableError("temporary_source_unavailable")

    def _workspace(self, attempt: DispatchInput) -> _TemporaryWorkspace:
        """Reuse the exact context binding or allocate with no session or transaction held.

        A deleted source, lost generation or concurrent new binding must not
        acquire a workspace from an allocation made under older ownership.
        """
        config = attempt.temporary_configuration
        if config is None:
            raise NativeChildUnavailableError("temporary_configuration_unavailable")
        scope = _owner(attempt)
        agent_id = attempt.scope.parent_agent_id
        try:
            kind = AgentConfigVersionKind(config.configuration_kind)
            with self._sessions.begin() as session:
                self._require_source_owner(session, attempt, lock=True)
                store = AgentWorkspaceRepository(session=session)
                binding = store.resolve_active_binding_for_scope(scope=scope, agent_id=agent_id)
                if binding is not None:
                    return self._read_workspace(store, attempt, binding.id)
                plan = AgentWorkspaceService.prepare_binding(
                    store=store,
                    scope=scope,
                    agent_id=agent_id,
                    base_home_snapshot_id=None,
                    agent_config_version_id=config.configuration_id,
                    agent_config_version_kind=kind,
                )

            with allocate_child_binding(plan, self._sessions, self._allocate, self._destroy) as allocation:
                self._authorize(attempt)
                with self._sessions.begin() as session:
                    self._require_source_owner(session, attempt, lock=True)
                    lock_live_dispatch(session, attempt)
                    store = AgentWorkspaceRepository(session=session)
                    if store.resolve_active_binding_for_scope(scope=scope, agent_id=agent_id) is not None:
                        raise NativeChildUnavailableError("temporary_workspace_unavailable")
                    plan.revalidate(store)
                    created = plan.stage(store, allocation)
                    session.flush()
                    return self._read_workspace(store, attempt, created.id)
        except (AgentWorkspaceError, ValueError) as exc:
            raise NativeChildUnavailableError("temporary_workspace_unavailable") from exc

    @staticmethod
    def _read_workspace(
        store: AgentWorkspaceRepository, attempt: DispatchInput, binding_id: str
    ) -> _TemporaryWorkspace:
        """Load a locked participant into a detached snapshot, rejecting foreign or stale owners."""
        config = attempt.temporary_configuration
        if config is None:
            raise NativeChildUnavailableError("temporary_configuration_unavailable")
        binding = store.get_active_binding(
            tenant_id=attempt.scope.tenant_id,
            binding_id=binding_id,
            expected_owner_scope=_owner(attempt),
            for_update=True,
        )
        if binding is None or binding.agent_id != attempt.scope.parent_agent_id:
            raise NativeChildUnavailableError("temporary_workspace_unavailable")
        validate_binding_generation(
            binding,
            base_home_snapshot_id=None,
            agent_config_version_id=config.configuration_id,
            agent_config_version_kind=AgentConfigVersionKind(config.configuration_kind),
        )
        history = SessionSnapshot.model_validate_json(binding.session_snapshot) if binding.session_snapshot else None
        return _TemporaryWorkspace(
            binding.id, binding.backend_binding_ref, history, f"outputs/{attempt.permit.context_id}"
        )

    def _locked_context(
        self, session: Session, attempt: DispatchInput
    ) -> tuple[AgentCallParentRun, AgentCallContext] | None:
        """Lock the original owner chain and accept only the active exact generation."""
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
                AgentCall.parent_run_id == attempt.scope.parent_run_id,
                AgentCall.tenant_id == attempt.scope.tenant_id,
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
            or call.target_kind != TargetKind.TEMPORARY
            or call.dispatch_token != attempt.permit.dispatch_token
            or call.context_id != context.id
            or context.active_call_id != call.id
            or context.generation != attempt.context_generation
            or call.context_generation != context.generation
            or context.snapshot_id != attempt.permit.snapshot_id
            or call.snapshot_id != attempt.permit.snapshot_id
        ):
            return None
        return parent, context

    def record_terminal(self, attempt: DispatchInput, event: NativeTerminal) -> None:
        """Save the matching native session before Call finish, without creating asset logs.

        A first checkpoint is atomic with its event fingerprint. Exact replay is
        harmless; conflicts and stale generations cannot rewrite child history.
        Parent stop/close permits late history while preventing further delivery.
        """
        try:
            current = self._calls.get_dispatch(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token)
            if current.execution_ref is None or UUID(event.run_id) != UUID(current.execution_ref):
                raise NativeObservationUnavailableError()
        except (AgentCallError, ValueError) as exc:
            raise NativeObservationUnavailableError() from exc
        fingerprint = sha256(event.model_dump_json(exclude={"created_at"}).encode()).hexdigest()
        with self._sessions.begin() as session:
            locked = self._locked_context(session, attempt)
            if locked is not None:
                parent, context = locked
                if context.last_checkpoint_call_id == attempt.permit.call_id:
                    if context.native_checkpoint_fingerprint != fingerprint:
                        raise NativeObservationUnavailableError()
                else:
                    store = AgentWorkspaceRepository(session=session)
                    binding = store.resolve_active_binding_for_scope(
                        scope=_owner(attempt), agent_id=attempt.scope.parent_agent_id
                    )
                    if binding is None and parent.closed_at is None:
                        raise NativeObservationUnavailableError()
                    if binding is not None and event.data.session_snapshot is not None:
                        try:
                            store.save_binding_session_snapshot(
                                tenant_id=attempt.scope.tenant_id,
                                binding_id=binding.id,
                                session_snapshot=event.data.session_snapshot.model_dump_json(),
                            )
                        except AgentWorkspaceNotFoundError as exc:
                            if parent.closed_at is None:
                                raise NativeObservationUnavailableError() from exc
                            # Workflow cleanup retired the closed owner's workspace;
                            # preserve the actual Call terminal without reopening it.
                    context.last_checkpoint_call_id = attempt.permit.call_id
                    context.native_checkpoint_fingerprint = fingerprint
        record_native_call_usage(attempt, event, self._record_native_usage)
