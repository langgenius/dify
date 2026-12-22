"""Tenant- and Parent-scoped transactions for durable Agent Calls.

Writes first lock the actual Parent run. Under that exclusive owner mutex,
existing Call rows use current reads before locking their shared child context;
this avoids stale MySQL repeatable-read discovery without introducing competing
writers for the same Call. The mutex also serializes admission and message sequencing. A
context's active Call and monotonically increasing generation fence continuation
writers across Parent runs. No lease expiration automatically transfers a claim.
Policy decisions are trusted application-port inputs; this adapter does not
replace the current target/material authorization policy or execute dispatches.
"""

import json
from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID

from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy import Select, and_, func, or_, select, tuple_, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, aliased, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from graphon.enums import WorkflowExecutionStatus
from libs.datetime_utils import naive_utc_now
from libs.uuid_utils import uuidv7
from models.agent_call import AgentCall, AgentCallContext, AgentCallMessage, AgentCallParentRun
from models.external_agent import ExternalAgentInvocation
from models.workflow import WorkflowRun
from repositories.agent_calls.scheduling import acquire_dispatch_capacity, lock_workspace_dispatch, root_can_admit
from services.agent_calls.contracts import (
    AdmissionDeniedError,
    AdmissionReceipt,
    AdmissionRequest,
    CallDelivery,
    CallEventPage,
    CallMessage,
    CallNotFoundError,
    CallPolicyUnavailableError,
    CallStatus,
    CallView,
    ContextBusyError,
    DeliveryKind,
    DispatchInput,
    DispatchPermit,
    IdempotencyConflictError,
    InvalidAgentCallError,
    InvalidCallStateError,
    MessageKind,
    OutputFormat,
    ParentCallConfig,
    ParentDelivery,
    ParentDeliveryState,
    ParentEntryPoint,
    ParentNotActiveError,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    ResultOffer,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
    TerminalResult,
)
from services.agent_calls.external_contracts import ExternalCallState
from services.agent_calls.log_privacy import (
    native_log_progress,
    native_log_text,
    replay_native_log_progress,
    sanitize_log_payload,
)
from services.agent_calls.scheduling import DispatchLimits
from services.external_agents.runtime_contracts import SubmissionState

_KNOWN_TERMINAL = frozenset({CallStatus.SUCCEEDED, CallStatus.FAILED, CallStatus.STOPPED, CallStatus.NOT_EXECUTED})
_ACTIVE = frozenset({CallStatus.QUEUED, CallStatus.DISPATCHING, CallStatus.RUNNING})
_TEMPORARY_DATA = TypeAdapter(dict[str, JsonValue])
_PARTIAL_EVENT_LIMIT = 20
_GAP_SETTLE_WINDOW = timedelta(seconds=5)
_EXTERNAL_TERMINAL = frozenset({"completed", "failed", "canceled", "rejected"})
_EXTERNAL_REMOTE_STATES = _EXTERNAL_TERMINAL | {"submitted", "working", "input-required", "auth-required"}
_EXTERNAL_BLOCKED_ACTIONS = ("authorization_required", "input_unavailable")
_EXTERNAL_WAIT_STOPS = frozenset({"external_auth_required", "external_input_unsupported", "deadline_exceeded"})
_EXTERNAL_LIVE_OBSERVATIONS = frozenset(
    {ExternalCallState.WORKING.value, ExternalCallState.INPUT_REQUIRED.value, ExternalCallState.AUTH_REQUIRED.value}
)
_EXTERNAL_TASK_TERMINALS = frozenset(
    {ExternalCallState.SUCCEEDED.value, ExternalCallState.FAILED.value, ExternalCallState.CANCELLED.value}
)


def _temporary_payload(value: TemporaryCallConfiguration | None, configuration_id: str) -> dict[str, JsonValue] | None:
    """Validate/detach the private capture envelope; runtime-specific interpretation belongs to its trusted adapter."""
    if value is None:
        return None
    if (
        not isinstance(value, TemporaryCallConfiguration)
        or value.configuration_id != configuration_id
        or not isinstance(value.configuration_kind, str)
        or not value.configuration_kind.strip()
        or len(value.configuration_kind) > 32
    ):
        raise InvalidAgentCallError("invalid_parent_config")
    try:
        data = _TEMPORARY_DATA.validate_python(value.data, strict=True)
    except ValidationError:
        raise InvalidAgentCallError("invalid_parent_config") from None
    _fingerprint(data)
    return {
        "configuration_id": value.configuration_id,
        "configuration_kind": value.configuration_kind,
        "data": deepcopy(data),
    }


def _parent_config_payload(config: ParentCallConfig | None) -> dict[str, JsonValue] | None:
    """Copy a trusted frozen config into deterministic JSON before entering the registration transaction."""
    if config is None:
        return None
    if (
        not isinstance(config, ParentCallConfig)
        or not isinstance(config.configuration_id, str)
        or not config.configuration_id.strip()
        or len(config.configuration_id) > 255
        or type(config.allow_temporary) is not bool
        or not isinstance(config.configured_targets, frozenset)
        or not isinstance(config.granted_upload_ids, frozenset)
        or (config.entry_point is not None and not isinstance(config.entry_point, ParentEntryPoint))
    ):
        raise InvalidAgentCallError("invalid_parent_config")
    targets: list[JsonValue] = []
    try:
        ordered = sorted(config.configured_targets, key=lambda target: (target.kind.value, target.id))
        for target in ordered:
            if not isinstance(target.kind, TargetKind):
                raise InvalidAgentCallError("invalid_parent_config")
            targets.append({"kind": target.kind.value, "id": str(UUID(target.id))})
        uploads: list[JsonValue] = []
        uploads.extend(sorted({str(UUID(identifier)) for identifier in config.granted_upload_ids}))
    except (AttributeError, TypeError, ValueError) as exc:
        raise InvalidAgentCallError("invalid_parent_config") from exc
    return {
        "configuration_id": config.configuration_id,
        "configured_targets": targets,
        "allow_temporary": config.allow_temporary,
        "granted_upload_ids": uploads,
        "entry_point": config.entry_point.value if config.entry_point is not None else None,
        "temporary_configuration": _temporary_payload(config.temporary_configuration, config.configuration_id),
    }


def _read_parent_config(value: object) -> ParentCallConfig | None:
    """Fail closed for absent or malformed retained authority without interpreting it as a fresh grant."""
    if not isinstance(value, dict):
        return None
    identifier, targets, temporary = (
        value.get("configuration_id"),
        value.get("configured_targets"),
        value.get("allow_temporary"),
    )
    uploads = value.get("granted_upload_ids", [])
    entry_point = value.get("entry_point")
    captured = value.get("temporary_configuration")
    if (
        not isinstance(identifier, str)
        or not isinstance(targets, list)
        or type(temporary) is not bool
        or not isinstance(uploads, list)
    ):
        return None
    configured: set[Target] = set()
    grants: set[str] = set()
    try:
        for target in targets:
            if (
                not isinstance(target, dict)
                or not isinstance(target.get("kind"), str)
                or not isinstance(target.get("id"), str)
            ):
                return None
            configured.add(Target(TargetKind(target["kind"]), str(UUID(target["id"]))))
        for upload in uploads:
            if not isinstance(upload, str):
                return None
            grants.add(str(UUID(upload)))
        if entry_point is not None and not isinstance(entry_point, str):
            return None
        inherited = None
        if captured is not None:
            if (
                not isinstance(captured, dict)
                or not isinstance(captured.get("configuration_id"), str)
                or not isinstance(captured.get("configuration_kind"), str)
                or not isinstance(captured.get("data"), dict)
            ):
                return None
            inherited = TemporaryCallConfiguration(
                captured["configuration_id"], captured["configuration_kind"], captured["data"]
            )
        config = ParentCallConfig(
            identifier,
            frozenset(configured),
            temporary,
            frozenset(grants),
            ParentEntryPoint(entry_point) if entry_point is not None else None,
            inherited,
        )
        _parent_config_payload(config)
        return config
    except (InvalidAgentCallError, ValueError, TypeError):
        return None


def _same_parent_config(value: object, proposed: dict[str, JsonValue] | None) -> bool:
    """Compare immutable authority semantically, preserving absent optional-field compatibility."""
    if value is None:
        return proposed is None
    decoded = _read_parent_config(value)
    return decoded is not None and _parent_config_payload(decoded) == proposed


def _owning_call(session: Session, parent: AgentCallParentRun) -> AgentCall | None:
    """Verify actual-run or deterministic native-launch edges, retaining historical lineage after completion."""
    config = _read_parent_config(parent.config)
    alias = (
        parent.id == parent.parent_call_id
        and parent.surface == ParentSurface.AGENT_APP
        and parent.workflow_run_id is None
        and parent.parent_node_execution_id is None
        and config is not None
    )
    identity: ColumnElement[bool] = AgentCall.execution_ref == parent.id
    if alias and config is not None:
        identity = or_(
            identity,
            and_(
                AgentCall.id == parent.id,
                AgentCall.target_kind == TargetKind.DIFY.value,
                AgentCall.context_id == parent.conversation_id,
                AgentCall.snapshot_id == config.configuration_id,
                AgentCall.dispatch_token.is_not(None),
            ),
        )
    return session.scalar(
        select(AgentCall).where(
            AgentCall.id == parent.parent_call_id,
            AgentCall.tenant_id == parent.tenant_id,
            AgentCall.root_run_id == parent.root_run_id,
            identity,
            AgentCall.target_id == parent.parent_agent_id,
            AgentCall.target_kind.in_((TargetKind.DIFY.value, TargetKind.TEMPORARY.value)),
        )
    )


def _active_parent_config(session: Session, parent: AgentCallParentRun) -> ParentCallConfig | None:
    """Read frozen authority for a live linked native Parent; Temporary children cannot delegate."""
    config = _read_parent_config(parent.config)
    if parent.parent_call_id is not None:
        owning = _owning_call(session, parent)
        if (
            owning is None
            or owning.target_kind == TargetKind.TEMPORARY
            or owning.terminal_at is not None
            or owning.stop_requested_at is not None
            or owning.status not in _ACTIVE
            or config is None
            or config.configuration_id != owning.snapshot_id
        ):
            return None
    return config


def _temporary_configuration(
    session: Session, scope: ParentScope, configuration_pin: str
) -> TemporaryCallConfiguration | None:
    """Resolve the original capture through a complete stable continuation owner, never by a global config ID.

    App continuation may have a different actual/root run in the same
    conversation. Workflow continuation must retain the same run and node
    execution. Historical source Parents may have ended; the current Parent's
    separate live opt-in is checked before admission/dispatch.
    """
    try:
        if str(UUID(configuration_pin)) != configuration_pin:
            return None
    except (ValueError, TypeError):
        return None
    parent = session.scalar(
        select(AgentCallParentRun).where(
            AgentCallParentRun.id == configuration_pin,
            AgentCallParentRun.tenant_id == scope.tenant_id,
            AgentCallParentRun.app_id == scope.app_id,
            AgentCallParentRun.parent_agent_id == scope.parent_agent_id,
            AgentCallParentRun.principal_kind == scope.principal_kind.value,
            AgentCallParentRun.principal_id == scope.principal_id,
            AgentCallParentRun.surface == scope.surface.value,
            AgentCallParentRun.conversation_id == scope.conversation_id,
            AgentCallParentRun.workflow_run_id == scope.workflow_run_id,
            AgentCallParentRun.parent_node_execution_id == scope.parent_node_execution_id,
        )
    )
    if parent is None:
        return None
    if parent.parent_call_id is not None:
        owning = _owning_call(session, parent)
        if owning is None or owning.target_kind == TargetKind.TEMPORARY:
            return None
    config = _read_parent_config(parent.config)
    return config.temporary_configuration if config is not None and config.allow_temporary else None


def _root_parent(session: Session, scope: ParentScope) -> AgentCallParentRun | None:
    """Find the root through exact stored run edges; repeated Agent IDs are legitimate recursion."""
    parent = _parent(session, scope, lock=False)
    visited: set[str] = set()
    while parent.id not in visited:
        visited.add(parent.id)
        if parent.parent_call_id is None:
            return parent
        owning = _owning_call(session, parent)
        if owning is None:
            return None
        ancestor = session.scalar(
            select(AgentCallParentRun).where(
                AgentCallParentRun.id == owning.parent_run_id,
                AgentCallParentRun.tenant_id == scope.tenant_id,
                AgentCallParentRun.root_run_id == scope.root_run_id,
                AgentCallParentRun.principal_kind == scope.principal_kind.value,
                AgentCallParentRun.principal_id == scope.principal_id,
            )
        )
        if ancestor is None:
            return None
        parent = ancestor
    return None


def _time(value: datetime) -> datetime:
    """Store/return UTC-naive times, accepting already-normalized application values."""
    return value if value.tzinfo is None else value.astimezone(UTC).replace(tzinfo=None)


def _digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def _fingerprint(value: object) -> str:
    """Reject non-JSON input before writing rather than persisting unstable digests."""
    try:
        canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise InvalidAgentCallError("invalid_json_payload") from exc
    return _digest(canonical)


def _request_fingerprint(request: AdmissionRequest) -> str:
    payload: dict[str, object] = {
        "target_kind": request.target.kind.value,
        "target_id": request.target.id,
        "input": request.input_data,
        "materials": request.material_ids,
        "previous_call_id": request.previous_call_id,
    }
    if request.output_format is not None:
        payload["output_format"] = request.output_format.value
    if request.task_name is not None:
        payload["task_name"] = request.task_name
    return _fingerprint(payload)


def _scope_filters(scope: ParentScope) -> tuple[ColumnElement[bool], ...]:
    return (
        AgentCallParentRun.id == scope.parent_run_id,
        AgentCallParentRun.tenant_id == scope.tenant_id,
        AgentCallParentRun.app_id == scope.app_id,
        AgentCallParentRun.root_run_id == scope.root_run_id,
        AgentCallParentRun.parent_agent_id == scope.parent_agent_id,
        AgentCallParentRun.principal_kind == scope.principal_kind.value,
        AgentCallParentRun.principal_id == scope.principal_id,
        AgentCallParentRun.surface == scope.surface.value,
        AgentCallParentRun.conversation_id == scope.conversation_id,
        AgentCallParentRun.workflow_run_id == scope.workflow_run_id,
        AgentCallParentRun.parent_node_execution_id == scope.parent_node_execution_id,
        AgentCallParentRun.parent_call_id == scope.parent_call_id,
    )


def _context_filters(scope: ParentScope) -> tuple[ColumnElement[bool], ...]:
    return (
        AgentCallContext.tenant_id == scope.tenant_id,
        AgentCallContext.app_id == scope.app_id,
        AgentCallContext.parent_agent_id == scope.parent_agent_id,
        AgentCallContext.principal_kind == scope.principal_kind.value,
        AgentCallContext.principal_id == scope.principal_id,
        AgentCallContext.surface == scope.surface.value,
        AgentCallContext.conversation_id == scope.conversation_id,
        AgentCallContext.workflow_run_id == scope.workflow_run_id,
        AgentCallContext.parent_node_execution_id == scope.parent_node_execution_id,
    )


def _parent(session: Session, scope: ParentScope, *, lock: bool) -> AgentCallParentRun:
    statement = select(AgentCallParentRun).where(*_scope_filters(scope))
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    parent = session.scalar(statement)
    if parent is None:
        raise CallNotFoundError("parent_unavailable")
    return parent


def _originating_workflow(session: Session, scope: ParentScope) -> tuple[str, str] | None:
    """Resolve the actual Workflow root for a top-level node or its cross-App native descendants."""
    if scope.parent_call_id is None:
        if scope.surface == ParentSurface.WORKFLOW and scope.workflow_run_id is not None:
            return scope.app_id, scope.workflow_run_id
        return None
    origin = _caller_of_nested_run(session, scope)
    if origin is None:
        return None
    root = _root_parent(session, _scope_from_row(origin))
    if root is not None and root.surface == ParentSurface.WORKFLOW.value and root.workflow_run_id is not None:
        return root.app_id, root.workflow_run_id
    return None


def _caller_of_nested_run(session: Session, scope: ParentScope) -> AgentCallParentRun | None:
    """Resolve the immediate calling run for a nested scope without locking unrelated owners."""
    return session.scalar(
        select(AgentCallParentRun)
        .join(
            AgentCall,
            and_(
                AgentCall.parent_run_id == AgentCallParentRun.id,
                AgentCall.tenant_id == AgentCallParentRun.tenant_id,
                AgentCall.root_run_id == AgentCallParentRun.root_run_id,
            ),
        )
        .where(
            AgentCall.id == scope.parent_call_id,
            AgentCall.target_id == scope.parent_agent_id,
            AgentCall.target_kind.in_((TargetKind.DIFY.value, TargetKind.TEMPORARY.value)),
            AgentCallParentRun.tenant_id == scope.tenant_id,
            AgentCallParentRun.root_run_id == scope.root_run_id,
            AgentCallParentRun.principal_kind == scope.principal_kind.value,
            AgentCallParentRun.principal_id == scope.principal_id,
        )
    )


def _workflow_root_is_active(session: Session, scope: ParentScope, *, lock: bool) -> bool:
    """Check the authorized root marker before locking any Parent for admission or dispatch.

    A registered legacy Parent can predate the product's run record. Its own
    durable deadline and close marker remain authoritative when the run is absent.
    An actual run that is stopped or closed to Agent Calls cannot admit new work.
    """
    owner = _originating_workflow(session, scope)
    if owner is None:
        return True
    app_id, workflow_run_id = owner
    statement = select(WorkflowRun.status, WorkflowRun.stop_requested_at, WorkflowRun.agent_calls_closed_at).where(
        WorkflowRun.id == workflow_run_id,
        WorkflowRun.tenant_id == scope.tenant_id,
        WorkflowRun.app_id == app_id,
    )
    if lock:
        statement = statement.with_for_update()
    row = session.execute(statement).one_or_none()
    return row is None or (
        row.stop_requested_at is None
        and row.agent_calls_closed_at is None
        and row.status
        in (WorkflowExecutionStatus.SCHEDULED, WorkflowExecutionStatus.RUNNING, WorkflowExecutionStatus.PAUSED)
    )


def _require_active(parent: AgentCallParentRun, now: datetime, *, checkpoint: bool = False) -> None:
    if (
        parent.closed_at is not None
        or _time(now) >= parent.deadline_at
        or (parent.output_sealed_at is not None and not checkpoint)
    ):
        raise ParentNotActiveError("parent_not_active")


def _receipt(call: AgentCall, request: AdmissionRequest) -> AdmissionReceipt:
    if call.request_fingerprint != _request_fingerprint(request):
        raise IdempotencyConflictError("admission_changed")
    return AdmissionReceipt(call.id, call.context_id)


def _find_admission(session: Session, scope: ParentScope, request: AdmissionRequest) -> AgentCall | None:
    return session.scalar(
        select(AgentCall).where(
            AgentCall.tenant_id == scope.tenant_id,
            AgentCall.parent_run_id == scope.parent_run_id,
            AgentCall.root_run_id == scope.root_run_id,
            AgentCall.idempotency_digest == _digest(request.idempotency_key),
        )
    )


def _call(
    session: Session, scope: ParentScope, call_id: str, *, lock: bool
) -> tuple[AgentCallParentRun, AgentCall, AgentCallContext | None]:
    """Authorize/lock the actual Parent, then current-read its Call before the shared context."""
    parent = _parent(session, scope, lock=lock)
    statement = select(AgentCall).where(
        AgentCall.id == call_id,
        AgentCall.tenant_id == scope.tenant_id,
        AgentCall.parent_run_id == scope.parent_run_id,
        AgentCall.root_run_id == scope.root_run_id,
    )
    call = session.scalar(statement.with_for_update().execution_options(populate_existing=True) if lock else statement)
    if call is None:
        raise CallNotFoundError("call_unavailable")
    # Historic External records can predate the local branch ledger. They
    # remain queryable and terminal-safe but cannot carry remote context.
    if call.target_kind == TargetKind.EXTERNAL and call.context_id is None:
        return parent, call, None
    context_query = select(AgentCallContext).where(
        AgentCallContext.id == call.context_id,
        AgentCallContext.target_kind == call.target_kind,
        AgentCallContext.target_id == call.target_id,
        *_context_filters(scope),
    )
    if lock:
        context_query = context_query.with_for_update().execution_options(populate_existing=True)
    context = session.scalar(context_query)
    if context is None:
        raise CallNotFoundError("context_unavailable")
    return parent, call, context


def _new_context(
    session: Session,
    scope: ParentScope,
    *,
    call_id: str,
    kind: str,
    target_id: str,
    snapshot_id: str | None,
) -> AgentCallContext:
    """Allocate a new opaque branch epoch. Fresh External Calls never borrow remote context."""
    context = AgentCallContext(
        id=str(uuidv7()),
        tenant_id=scope.tenant_id,
        app_id=scope.app_id,
        parent_agent_id=scope.parent_agent_id,
        principal_kind=scope.principal_kind.value,
        principal_id=scope.principal_id,
        surface=scope.surface.value,
        conversation_id=scope.conversation_id,
        workflow_run_id=scope.workflow_run_id,
        parent_node_execution_id=scope.parent_node_execution_id,
        target_kind=kind,
        target_id=target_id,
        snapshot_id=snapshot_id,
        active_call_id=call_id,
        generation=1,
    )
    session.add(context)
    return context


def _matching_external_invocation(
    session: Session, scope: ParentScope, call: AgentCall, invocation_id: str
) -> ExternalAgentInvocation | None:
    """Read only the separate BYOA row proved by this exact Call's trusted origin and epoch.

    The deterministic PK is not sufficient by itself. Do not lock BYOA rows
    while holding Call locks: the BYOA dispatch owner may lock in reverse.
    """
    if (
        call.target_kind != TargetKind.EXTERNAL
        or call.context_id is None
        or call.snapshot_id is None
        or invocation_id != call.id
    ):
        return None
    return session.scalar(
        select(ExternalAgentInvocation).where(
            ExternalAgentInvocation.id == invocation_id,
            ExternalAgentInvocation.origin == "agent_call",
            ExternalAgentInvocation.tenant_id == scope.tenant_id,
            ExternalAgentInvocation.app_id == scope.app_id,
            ExternalAgentInvocation.initiator_id == scope.principal_id,
            ExternalAgentInvocation.agent_id == call.target_id,
            ExternalAgentInvocation.binding_epoch == call.context_id,
            ExternalAgentInvocation.connection_revision_id == call.snapshot_id,
            ExternalAgentInvocation.runtime_snapshot["scope"]["actor_role"].as_string() == scope.principal_kind.value,
            ExternalAgentInvocation.deleted_at.is_(None),
        )
    )


def _observe_external_state(call: AgentCall, invocation: ExternalAgentInvocation) -> None:
    """Keep the last accepted remote fact; unknown observations cannot replace it."""
    state = invocation.remote_state
    observation = invocation.response_payload or {}
    if state in _EXTERNAL_REMOTE_STATES and call.last_execution_state not in _EXTERNAL_TERMINAL:
        call.last_execution_state = state
        if (
            call.terminal_at is None
            and call.status == CallStatus.OUTCOME_UNKNOWN
            and call.stop_requested_at is None
            and state not in _EXTERNAL_TERMINAL
            and observation.get("state") in _EXTERNAL_LIVE_OBSERVATIONS
        ):
            call.status = CallStatus.RUNNING.value


def _bound_external_invocation(
    session: Session, scope: ParentScope, call: AgentCall, invocation_id: str
) -> ExternalAgentInvocation:
    if call.execution_ref != invocation_id:
        raise CallNotFoundError("external_invocation_unavailable")
    invocation = _matching_external_invocation(session, scope, call, invocation_id)
    if invocation is None:
        raise CallNotFoundError("external_invocation_unavailable")
    return invocation


def _external_continuation(
    session: Session, scope: ParentScope, previous: AgentCall, context: AgentCallContext
) -> None:
    """Permit explicit reuse only from the latest authoritative terminal Task in this epoch."""
    if context.active_call_id is not None:
        raise ContextBusyError("context_busy")
    if previous.context_generation != context.generation:
        raise AdmissionDeniedError("external_context_stale")
    invocation = (
        _matching_external_invocation(session, scope, previous, previous.execution_ref)
        if previous.execution_ref is not None
        else None
    )
    observation = invocation.response_payload if invocation is not None else None
    if (
        invocation is None
        or observation is None
        or observation.get("state") not in _EXTERNAL_TASK_TERMINALS
        or invocation.submission_state != SubmissionState.ACCEPTED.value
        or invocation.remote_state not in _EXTERNAL_TERMINAL
        or not invocation.remote_task_id
        or not invocation.remote_context_id
        or observation.get("task_id") != invocation.remote_task_id
        or observation.get("context_id") != invocation.remote_context_id
    ):
        raise AdmissionDeniedError("external_context_unavailable")


def _require_claim(call: AgentCall, context: AgentCallContext | None) -> None:
    if context is None:
        if call.target_kind != TargetKind.EXTERNAL or call.context_id is not None:
            raise InvalidCallStateError("context_claim_lost")
        return
    if context.active_call_id != call.id or context.generation != call.context_generation:
        raise InvalidCallStateError("context_claim_lost")


def _require_dispatch(call: AgentCall, dispatch_token: str) -> None:
    if call.dispatch_token is None or call.dispatch_token != dispatch_token:
        raise InvalidCallStateError("dispatch_claim_lost")


def _release_context(session: Session, call: AgentCall, context: AgentCallContext | None) -> None:
    """Release only this exact active generation; stale callbacks cannot release a successor."""
    _require_claim(call, context)
    if context is None:
        return
    result = session.connection().execute(
        update(AgentCallContext)
        .where(
            AgentCallContext.id == context.id,
            AgentCallContext.tenant_id == call.tenant_id,
            AgentCallContext.active_call_id == call.id,
            AgentCallContext.generation == call.context_generation,
        )
        .values(active_call_id=None)
    )
    if result.rowcount != 1:
        raise InvalidCallStateError("context_claim_lost")


def _not_executed(
    session: Session, call: AgentCall, context: AgentCallContext | None, reason: str, now: datetime
) -> None:
    terminal = TerminalResult("not-executed", CallStatus.NOT_EXECUTED, reason=reason)
    call.status = terminal.status.value
    call.terminal_key = terminal.key
    call.terminal_fingerprint = _fingerprint(
        {"key": terminal.key, "status": terminal.status.value, "output": None, "reason": reason}
    )
    call.terminal_reason = reason
    call.terminal_at = _time(now)
    _release_context(session, call, context)


def _effective_call_deadline(parent: AgentCallParentRun, call: AgentCall) -> datetime:
    """Use the earlier execution deadline, preserving the root bound on legacy rows."""
    return min(parent.deadline_at, call.deadline_at) if call.deadline_at is not None else parent.deadline_at


def _end_wait(call: AgentCall, reason: str, now: datetime) -> None:
    """Keep the first local end of waiting independently from actual execution completion."""
    if call.wait_ended_at is None:
        call.wait_ended_at = _time(now)
        call.wait_ended_reason = reason


def _view(parent: AgentCallParentRun, call: AgentCall) -> CallView:
    return CallView(
        call.id,
        call.context_id,
        call.previous_call_id,
        Target(TargetKind(call.target_kind), call.target_id),
        call.snapshot_id,
        CallStatus(call.status),
        deepcopy(call.input_data),
        deepcopy(call.output_data),
        call.execution_ref,
        call.stop_requested_at,
        call.stop_confirmed_at,
        call.terminal_at,
        call.terminal_reason,
        call.delivery_offered_at,
        call.delivery_consumed_at,
        parent.closed_at,
        OutputFormat(call.output_format) if call.output_format is not None else None,
        deadline_at=_effective_call_deadline(parent, call),
        wait_ended_at=call.wait_ended_at,
        wait_ended_reason=call.wait_ended_reason,
        stop_requested_reason=call.stop_requested_reason,
        stop_confirmed_source=call.stop_confirmed_source,
        last_execution_state=call.last_execution_state,
        cancel_dispatched_at=call.cancel_dispatched_at,
    )


def _queued(call: AgentCall) -> QueuedCall:
    """Defer a fresh Native pin until dispatch, including preflight pins stored by older writers.

    Only an unsubmitted first Call may replace that legacy value. A continuation
    always carries its original Context pin; dispatched records are never queued
    again by the lifecycle implementation.
    """
    fresh_unpinned = call.target_kind in (TargetKind.DIFY, TargetKind.EXTERNAL) and call.previous_call_id is None
    return QueuedCall(
        call.id,
        Target(TargetKind(call.target_kind), call.target_id),
        tuple(call.material_ids),
        None if fresh_unpinned else call.snapshot_id,
    )


def _message(row: AgentCallMessage) -> CallMessage:
    return CallMessage(
        row.sequence,
        row.message_key,
        MessageKind(row.kind),
        deepcopy(row.payload),
        row.created_at,
        tuple(row.material_ids or ()),
        question_sequence=row.question_sequence,
        unavailable=row.unavailable,
        question_seen=row.question_seen_at is not None,
    )


def _parent_is_active(parent: AgentCallParentRun, now: datetime) -> bool:
    return parent.closed_at is None and parent.output_sealed_at is None and _time(now) < parent.deadline_at


def _is_feedable(call: AgentCall, context: AgentCallContext | None) -> bool:
    return (
        (
            call.status in _ACTIVE
            or (
                call.target_kind != TargetKind.EXTERNAL
                and call.status == CallStatus.OUTCOME_UNKNOWN
                and call.execution_ref is not None
            )
        )
        and call.terminal_at is None
        and call.stop_requested_at is None
        and (call.target_kind != TargetKind.EXTERNAL or call.wait_ended_reason not in _EXTERNAL_WAIT_STOPS)
        and (
            (context is None and call.target_kind == TargetKind.EXTERNAL and call.context_id is None)
            or (
                context is not None
                and context.active_call_id == call.id
                and context.generation == call.context_generation
            )
        )
    )


def _seal_child_input(
    session: Session,
    parent: AgentCallParentRun,
    call: AgentCall,
    context: AgentCallContext | None,
    after_sequence: int,
    now: datetime,
) -> ParentDeliveryState:
    """Decide a native submission under the same owner locks as append_supplement.

    A current read includes a writer that just released these locks, even under
    repeatable read. An ordinary seal sets only the time: a question sequence
    remains reserved for submission with missing input. A lost response can
    safely be retried before the dispatch ends.
    """
    if (
        call.target_kind == TargetKind.EXTERNAL
        or not call.execution_ref
        or not _parent_is_active(parent, now)
        or now >= _effective_call_deadline(parent, call)
        or not _is_feedable(call, context)
        or call.input_closed_sequence is not None
    ):
        return ParentDeliveryState.CLOSED
    last = (
        session.scalar(
            select(AgentCallMessage.sequence)
            .where(
                AgentCallMessage.tenant_id == parent.tenant_id,
                AgentCallMessage.call_id == call.id,
                AgentCallMessage.kind == MessageKind.SUPPLEMENT,
            )
            .order_by(AgentCallMessage.sequence.desc())
            .limit(1)
            .with_for_update()
        )
        or 0
    )
    if after_sequence > last:
        raise InvalidAgentCallError("invalid_event_cursor")
    if after_sequence < last:
        return ParentDeliveryState.REVIEW
    call.input_closed_at = call.input_closed_at or now
    return ParentDeliveryState.SEALED


def _event_page(
    session: Session,
    call: AgentCall,
    after_sequence: int,
    limit: int,
    *,
    closed: bool,
    supplements_only: bool = False,
) -> CallEventPage:
    """Read one exact Call's append-only cursor page; no delivery acknowledgement is implied."""
    statement = select(AgentCallMessage).where(
        AgentCallMessage.tenant_id == call.tenant_id,
        AgentCallMessage.call_id == call.id,
        AgentCallMessage.sequence > after_sequence,
    )
    if supplements_only:
        statement = statement.where(AgentCallMessage.kind == MessageKind.SUPPLEMENT.value)
    rows = tuple(session.scalars(statement.order_by(AgentCallMessage.sequence).limit(limit + 1)))
    items = tuple(_message(row) for row in rows[:limit])
    return CallEventPage(call.id, items, items[-1].sequence if items else after_sequence, len(rows) > limit, closed)


def _external_blocker(session: Session, call: AgentCall, after_sequence: int) -> AgentCallMessage | None:
    """A known authorization or unsupported-input event may outlive rapid cancellation."""
    if call.target_kind != TargetKind.EXTERNAL:
        return None
    return session.scalar(
        select(AgentCallMessage)
        .where(
            AgentCallMessage.tenant_id == call.tenant_id,
            AgentCallMessage.call_id == call.id,
            AgentCallMessage.sequence > after_sequence,
            AgentCallMessage.question_seen_at.is_(None),
            AgentCallMessage.kind == MessageKind.NEEDS_INPUT.value,
            AgentCallMessage.payload["kind"].as_string().in_(_EXTERNAL_BLOCKED_ACTIONS),
        )
        .order_by(AgentCallMessage.sequence)
        .limit(1)
    )


def _answered_question() -> ColumnElement[bool]:
    """Match an actual reply, never a progress event or a user-provided payload field."""
    reply = aliased(AgentCallMessage)
    return (
        select(1)
        .where(
            reply.tenant_id == AgentCallMessage.tenant_id,
            reply.call_id == AgentCallMessage.call_id,
            reply.kind == MessageKind.SUPPLEMENT,
            reply.question_sequence == AgentCallMessage.sequence,
        )
        .correlate(AgentCallMessage)
        .exists()
    )


def _unanswered_questions(call: AgentCall) -> Select[tuple[int]]:
    """Waiting and answering use the same durable question-to-reply association."""
    return select(AgentCallMessage.sequence).where(
        AgentCallMessage.tenant_id == call.tenant_id,
        AgentCallMessage.call_id == call.id,
        AgentCallMessage.kind == MessageKind.NEEDS_INPUT,
        ~_answered_question(),
    )


def _reply_target(session: Session, call: AgentCall, sequence: int | None, unavailable: bool) -> int | None:
    """Old clients answer the single outstanding question. Unsolicited material remains valid."""
    if unavailable and call.target_kind == TargetKind.EXTERNAL:
        raise InvalidAgentCallError("external_input_requires_task_reply")
    statement = _unanswered_questions(call)
    if sequence is not None:
        statement = statement.where(AgentCallMessage.sequence == sequence)
    choices = session.scalars(statement.order_by(AgentCallMessage.sequence.desc()).limit(2)).all()
    if not choices and (sequence is not None or unavailable):
        raise InvalidCallStateError("question_unavailable")
    if len(choices) > 1 and call.target_kind != TargetKind.EXTERNAL:
        raise InvalidCallStateError("question_sequence_required")
    return choices[0] if choices else None


def _confirm_questions(session: Session, scope: ParentScope, seen: tuple[tuple[str, int], ...], now: datetime) -> None:
    """Only a trusted request from this Parent can confirm its own exact question IDs."""
    if not seen:
        return
    keys = sorted(set(seen))
    for i in range(0, len(keys), 400):
        chunk = keys[i : i + 400]
        rows = session.scalars(
            select(AgentCallMessage)
            .join(AgentCall, AgentCall.id == AgentCallMessage.call_id)
            .where(
                AgentCall.tenant_id == scope.tenant_id,
                AgentCall.root_run_id == scope.root_run_id,
                AgentCall.parent_run_id == scope.parent_run_id,
                AgentCallMessage.tenant_id == scope.tenant_id,
                AgentCallMessage.kind == MessageKind.NEEDS_INPUT,
                tuple_(AgentCallMessage.call_id, AgentCallMessage.sequence).in_(chunk),
            )
            .with_for_update()
        ).all()
        if len(rows) != len(chunk):
            raise CallNotFoundError("question_unavailable")
        for row in rows:
            row.question_seen_at = row.question_seen_at or _time(now)
    session.flush()


def _question_page(
    session: Session, scope: ParentScope, now: datetime, *, cursor: str | None, limit: int
) -> tuple[tuple[CallDelivery, ...], str | None]:
    """Page unseen questions in Call/sequence order under the locked Parent.

    An expired question belongs to the gap result. An external authorization or
    unsupported-input notice can outlive its Task and must still be delivered.
    """
    owned = (
        AgentCall.tenant_id == scope.tenant_id,
        AgentCall.root_run_id == scope.root_run_id,
        AgentCall.parent_run_id == scope.parent_run_id,
        AgentCallMessage.tenant_id == scope.tenant_id,
        AgentCallMessage.kind == MessageKind.NEEDS_INPUT,
    )
    progress = aliased(AgentCallMessage)
    partial = (
        select(progress.payload)
        .where(
            progress.tenant_id == scope.tenant_id,
            progress.call_id == AgentCallMessage.call_id,
            progress.sequence < AgentCallMessage.sequence,
            progress.kind == MessageKind.PROGRESS,
            progress.message_key.startswith("external-progress:"),
            AgentCall.target_kind == TargetKind.EXTERNAL,
        )
        .correlate(AgentCallMessage, AgentCall)
        .order_by(progress.sequence.desc())
        .limit(1)
        .scalar_subquery()
    )
    base = (
        select(AgentCallMessage, AgentCall.input_closed_sequence, partial)
        .join(AgentCall, AgentCall.id == AgentCallMessage.call_id)
        .where(*owned)
    )
    if cursor is not None:
        anchor = session.execute(
            base.with_only_columns(AgentCallMessage.call_id, AgentCallMessage.sequence)
            .where(AgentCallMessage.id == cursor)
            .with_for_update()
        ).one_or_none()
        if anchor is None:
            raise CallNotFoundError("delivery_cursor_unavailable")
        base = base.where(
            or_(
                AgentCallMessage.call_id > anchor.call_id,
                and_(AgentCallMessage.call_id == anchor.call_id, AgentCallMessage.sequence > anchor.sequence),
            )
        )
    # Avoid depending on JSON operators for untrusted question text. Invalid
    # historical payloads must not block a later valid question or finalization.
    active_context = (
        select(1)
        .where(
            AgentCallContext.id == AgentCall.context_id,
            *_context_filters(scope),
            AgentCallContext.target_kind == AgentCall.target_kind,
            AgentCallContext.target_id == AgentCall.target_id,
            AgentCallContext.active_call_id == AgentCall.id,
            AgentCallContext.generation == AgentCall.context_generation,
        )
        .correlate(AgentCall)
        .exists()
    )
    live = and_(
        AgentCall.terminal_at.is_(None),
        AgentCall.stop_requested_at.is_(None),
        or_(AgentCall.input_closed_sequence.is_(None), AgentCall.input_closed_sequence == AgentCallMessage.sequence),
        or_(AgentCall.deadline_at.is_(None), AgentCall.deadline_at > _time(now)),
        or_(
            AgentCall.status.in_(_ACTIVE),
            and_(
                AgentCall.status == CallStatus.OUTCOME_UNKNOWN,
                AgentCall.target_kind != TargetKind.EXTERNAL,
                AgentCall.execution_ref.is_not(None),
            ),
        ),
        or_(active_context, and_(AgentCall.target_kind == TargetKind.EXTERNAL, AgentCall.context_id.is_(None))),
        or_(
            AgentCall.target_kind != TargetKind.EXTERNAL,
            AgentCall.wait_ended_reason.is_(None),
            AgentCall.wait_ended_reason.not_in(_EXTERNAL_WAIT_STOPS),
        ),
    )
    blocker = and_(
        AgentCall.target_kind == TargetKind.EXTERNAL,
        AgentCallMessage.payload["kind"].as_string().in_(_EXTERNAL_BLOCKED_ACTIONS),
    )
    query = (
        base.where(AgentCallMessage.question_seen_at.is_(None), ~_answered_question(), or_(live, blocker))
        .order_by(AgentCallMessage.call_id, AgentCallMessage.sequence)
        .with_for_update()
    )
    result: list[CallDelivery] = []
    last_id = None
    for row, closed_sequence, progress_payload in session.execute(query.execution_options(yield_per=limit + 1)):
        payload = row.payload
        if not isinstance(payload, dict):
            continue
        question = payload.get("question")
        if not isinstance(question, str) or not question.strip():
            continue
        if len(result) == limit:
            return tuple(result), last_id
        message = _message(row)
        if progress_payload is not None:
            message = replace(message, payload={**payload, "partial_output": deepcopy(progress_payload)})
        if closed_sequence is not None:
            message = replace(message, payload={**payload, "kind": "input_expired", "reply_available": False})
        result.append(CallDelivery(DeliveryKind.ACTIONABLE, row.call_id, row.sequence, message=message))
        last_id = row.id
    return tuple(result), None


def _actionable_message(session: Session, call: AgentCall, message: CallMessage) -> CallMessage:
    """Include the safe output observed with an external question without changing its replay identity."""
    if call.target_kind != TargetKind.EXTERNAL or not isinstance(message.payload, dict):
        return message
    progress = session.scalar(
        select(AgentCallMessage)
        .where(
            AgentCallMessage.tenant_id == call.tenant_id,
            AgentCallMessage.call_id == call.id,
            AgentCallMessage.sequence < message.sequence,
            AgentCallMessage.kind == MessageKind.PROGRESS.value,
            AgentCallMessage.message_key.startswith("external-progress:"),
        )
        .order_by(AgentCallMessage.sequence.desc())
        .limit(1)
    )
    if progress is None:
        return message
    return replace(message, payload={**message.payload, "partial_output": deepcopy(progress.payload)})


def _terminal_offer(call: AgentCall, now: datetime, *, replay: bool) -> ResultOffer | None:
    """Reserve once and optionally replay the identical unacknowledged result identity."""
    if call.terminal_at is None or call.delivery_consumed_at is not None:
        return None
    if call.terminal_key is None or call.status not in _KNOWN_TERMINAL:
        raise InvalidCallStateError("terminal_identity_missing")
    token = call.delivery_token
    if token is not None and not replay:
        return None
    if token is None:
        token = str(uuidv7())
        call.delivery_token = token
        call.delivery_offered_at = _time(now)
    return ResultOffer(
        call.id,
        token,
        TerminalResult(
            call.terminal_key,
            CallStatus(call.status),
            deepcopy(call.output_data),
            call.terminal_reason,
            confirmation_source=call.stop_confirmed_source,
        ),
    )


def _attach_partial_events(
    session: Session, tenant_id: str, offers: tuple[ResultOffer, ...]
) -> tuple[ResultOffer, ...]:
    """Attach a bounded, ordered progress tail to scoped failure/stopped results in one query."""
    eligible = tuple(
        offer.call_id for offer in offers if offer.result.status in (CallStatus.FAILED, CallStatus.STOPPED)
    )
    if not eligible:
        return offers
    recency = func.row_number().over(partition_by=AgentCallMessage.call_id, order_by=AgentCallMessage.sequence.desc())
    ranks = (
        select(AgentCallMessage.id, recency.label("recency"))
        .join(
            AgentCall,
            and_(AgentCall.id == AgentCallMessage.call_id, AgentCall.tenant_id == AgentCallMessage.tenant_id),
        )
        .where(
            AgentCallMessage.tenant_id == tenant_id,
            AgentCallMessage.call_id.in_(eligible),
            AgentCallMessage.kind == MessageKind.PROGRESS.value,
            or_(
                AgentCallMessage.sequence <= AgentCall.terminal_message_sequence,
                and_(
                    AgentCall.terminal_message_sequence.is_(None),
                    AgentCallMessage.created_at < AgentCall.terminal_at,
                ),
            ),
        )
        .subquery()
    )
    messages: dict[str, list[CallMessage]] = {}
    for row in session.scalars(
        select(AgentCallMessage)
        .join(ranks, ranks.c.id == AgentCallMessage.id)
        .where(AgentCallMessage.tenant_id == tenant_id, ranks.c.recency <= _PARTIAL_EVENT_LIMIT)
        .order_by(AgentCallMessage.call_id, AgentCallMessage.sequence)
    ):
        messages.setdefault(row.call_id, []).append(_message(row))
    return tuple(replace(offer, partial_events=tuple(messages.get(offer.call_id, ()))) for offer in offers)


def _matches_output_format(value: JsonValue, expected: str | None) -> bool:
    """Validate declared representation only; preserve business meaning and original exchanged content."""
    match expected:
        case None:
            return True
        case OutputFormat.TEXT:
            return isinstance(value, str)
        case OutputFormat.JSON_OBJECT:
            return isinstance(value, dict)
        case OutputFormat.JSON_ARRAY:
            return isinstance(value, list)
        case OutputFormat.NUMBER:
            return isinstance(value, int | float) and not isinstance(value, bool)
        case OutputFormat.BOOLEAN:
            return isinstance(value, bool)
        case _:
            return False


def _native_event_position(event_id: str) -> tuple[int, int] | None:
    """Order Redis stream IDs and in-memory sequence numbers. Other event IDs only support exact matching."""
    first, separator, second = event_id.partition("-")
    if first.isdecimal() and (not separator or second.isdecimal()):
        return int(first), int(second or 0)
    return None


def _message_fingerprint(kind: MessageKind, payload: JsonValue, material_ids: tuple[str, ...]) -> str:
    return _fingerprint(
        {"kind": kind.value, "payload": payload, **({"material_ids": list(material_ids)} if material_ids else {})}
    )


def _message_replay(
    session: Session,
    call: AgentCall,
    message_key: str,
    kind: MessageKind,
    payload: JsonValue,
    *,
    material_ids: tuple[str, ...] = (),
    question_sequence: int | None = None,
    unavailable: bool = False,
) -> CallMessage | None:
    previous = session.scalar(
        select(AgentCallMessage).where(
            AgentCallMessage.tenant_id == call.tenant_id,
            AgentCallMessage.call_id == call.id,
            AgentCallMessage.message_key_digest == _digest(message_key),
        )
    )
    if previous is not None:
        fingerprint = _message_fingerprint(kind, payload, material_ids)
        if (
            previous.message_key != message_key
            or previous.fingerprint != fingerprint
            or previous.unavailable != unavailable
            or (question_sequence is not None and previous.question_sequence != question_sequence)
        ):
            raise IdempotencyConflictError("message_changed")
        return _message(previous)
    return None


def _native_log_rows(call: AgentCall, through: int) -> Select[tuple[int, JsonValue]]:
    """Read only this admitted Call's native public projections through a sequence cutoff."""
    return (
        select(AgentCallMessage.sequence, AgentCallMessage.log_payload)
        .where(
            AgentCallMessage.tenant_id == call.tenant_id,
            AgentCallMessage.call_id == call.id,
            AgentCallMessage.kind == MessageKind.PROGRESS,
            AgentCallMessage.message_key.startswith("native-progress:"),
            AgentCallMessage.sequence <= through,
        )
        .order_by(AgentCallMessage.sequence)
        .execution_options(yield_per=32)
    )


def _append_message(
    session: Session,
    call: AgentCall,
    message_key: str,
    kind: MessageKind,
    payload: JsonValue,
    now: datetime,
    *,
    material_ids: tuple[str, ...] = (),
    question_sequence: int | None = None,
    unavailable: bool = False,
    native_log: dict[str, JsonValue] | None = None,
) -> CallMessage:
    """Append once under the owning Parent/Call locks; keys are opaque even on MySQL."""
    digest = _digest(message_key)
    fingerprint = _message_fingerprint(kind, payload, material_ids)
    replay = _message_replay(
        session,
        call,
        message_key,
        kind,
        payload,
        material_ids=material_ids,
        question_sequence=question_sequence,
        unavailable=unavailable,
    )
    if replay is not None:
        return replay
    last_sequence = session.scalar(
        select(func.max(AgentCallMessage.sequence)).where(
            AgentCallMessage.tenant_id == call.tenant_id, AgentCallMessage.call_id == call.id
        )
    )
    row = AgentCallMessage(
        id=str(uuidv7()),
        tenant_id=call.tenant_id,
        call_id=call.id,
        sequence=(last_sequence or 0) + 1,
        message_key=message_key,
        message_key_digest=digest,
        fingerprint=fingerprint,
        kind=kind.value,
        payload=deepcopy(payload),
        log_payload=native_log if native_log is not None else sanitize_log_payload(payload),
        material_ids=list(material_ids) if material_ids else None,
        question_sequence=question_sequence,
        unavailable=unavailable,
        created_at=_time(now),
    )
    session.add(row)
    session.flush()
    return _message(row)


def _scope_from_row(parent: AgentCallParentRun) -> ParentScope:
    """Reconstruct descendant authority only from the locked, validated stored tree."""
    return ParentScope(
        tenant_id=parent.tenant_id,
        app_id=parent.app_id,
        root_run_id=parent.root_run_id,
        parent_run_id=parent.id,
        parent_agent_id=parent.parent_agent_id,
        principal_kind=PrincipalKind(parent.principal_kind),
        principal_id=parent.principal_id,
        surface=ParentSurface(parent.surface),
        conversation_id=parent.conversation_id,
        workflow_run_id=parent.workflow_run_id,
        parent_node_execution_id=parent.parent_node_execution_id,
        parent_call_id=parent.parent_call_id,
    )


class SqlAlchemyAgentCallRepository:
    """Implement the Call application port with one bounded transaction per operation."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        clock: Callable[[], datetime] = naive_utc_now,
        dispatch_limits: Callable[[str], DispatchLimits] | None = None,
        call_timeout: timedelta = timedelta(minutes=15),
        submission_lease: timedelta = timedelta(minutes=2),
        retry_interval: timedelta = timedelta(seconds=5),
    ) -> None:
        """Use workspace scheduling when the composition root supplies an effective quota policy."""
        self._sessions = session_factory
        self._clock = clock
        self._dispatch_limits = dispatch_limits
        self._call_timeout = call_timeout
        self._submission_lease = submission_lease
        self._retry_interval = retry_interval

    def _now(self, sampled: datetime) -> datetime:
        """Recheck real time after lock waits; deterministic adapters may inject the same clock."""
        return max(_time(sampled), _time(self._clock()))

    def register_parent(self, registration: ParentRegistration) -> None:
        """Register admitted raw authority once; replay never reopens or extends a Parent.

        The trusted application supplies the validated identity and deadline.
        A primary-key/savepoint fence resolves simultaneous first registration;
        a reused run ID with different authority remains inaccessible.
        """
        scope = registration.scope
        deadline = _time(registration.deadline_at)
        config = _parent_config_payload(registration.config)
        with self._sessions.begin() as session:
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            existing = session.scalar(select(AgentCallParentRun).where(*_scope_filters(scope)))
            if existing is not None:
                existing = _parent(session, scope, lock=True)
                self._replay_registration(existing, registration, deadline, config)
                return
            if not workflow_active:
                raise ParentNotActiveError("parent_not_active")
            self._check_parent_link(session, registration)
            try:
                with session.begin_nested():
                    session.add(
                        AgentCallParentRun(
                            id=scope.parent_run_id,
                            tenant_id=scope.tenant_id,
                            app_id=scope.app_id,
                            root_run_id=scope.root_run_id,
                            parent_agent_id=scope.parent_agent_id,
                            principal_kind=scope.principal_kind.value,
                            principal_id=scope.principal_id,
                            surface=scope.surface.value,
                            conversation_id=scope.conversation_id,
                            workflow_run_id=scope.workflow_run_id,
                            parent_node_execution_id=scope.parent_node_execution_id,
                            parent_call_id=scope.parent_call_id,
                            deadline_at=deadline,
                            config=config,
                            app_task_id=registration.app_task_id,
                            source_message_id=registration.source_message_id,
                        )
                    )
                    session.flush()
            except IntegrityError:
                existing = _parent(session, scope, lock=True)
                self._replay_registration(existing, registration, deadline, config)

    @staticmethod
    def _replay_registration(
        existing: AgentCallParentRun,
        registration: ParentRegistration,
        deadline: datetime,
        config: dict[str, JsonValue] | None,
    ) -> None:
        """Only the same admitted runtime may bind an absent legacy App task reference."""
        task_id = registration.app_task_id
        message_id = registration.source_message_id
        if (
            existing.deadline_at != deadline
            or not _same_parent_config(existing.config, config)
            or (task_id is not None and existing.app_task_id not in (None, task_id))
            or (message_id is not None and existing.source_message_id not in (None, message_id))
        ):
            raise IdempotencyConflictError("parent_registration_changed")
        if existing.app_task_id is None and task_id is not None:
            existing.app_task_id = task_id

    def get_parent_config(self, scope: ParentScope) -> ParentCallConfig | None:
        """Read the exact registered Parent's frozen authority; legacy and Temporary children cannot delegate."""
        try:
            with self._sessions() as session:
                parent = _parent(session, scope, lock=False)
                return _active_parent_config(session, parent)
        except (SQLAlchemyError, ValueError) as exc:
            raise CallPolicyUnavailableError("parent_config_unavailable") from exc

    def get_temporary_configuration(
        self, scope: ParentScope, configuration_pin: str
    ) -> TemporaryCallConfiguration | None:
        """Read a detached original capture after exact current Parent authority and stable source ownership checks."""
        try:
            with self._sessions() as session:
                _parent(session, scope, lock=False)
                return _temporary_configuration(session, scope, configuration_pin)
        except (SQLAlchemyError, ValueError) as exc:
            raise CallPolicyUnavailableError("temporary_configuration_unavailable") from exc

    def get_root_principal_app_id(self, scope: ParentScope) -> str | None:
        """Follow stored actual-run edges to the root actor App, preserving cross-App recursion.

        Every edge retains tenant, logical root and principal identity. The
        logical Workflow root need not be a backend Parent ID. Agent IDs may
        repeat; only repeated actual Parent run IDs identify a corrupt cycle.
        """
        entry = self.get_root_principal_entry(scope)
        return entry[0] if entry is not None else None

    def get_root_principal_entry(self, scope: ParentScope) -> tuple[str, ParentEntryPoint | None] | None:
        """Return the root App and frozen invocation entry, never a mutable EndUser.type classification."""
        try:
            with self._sessions() as session:
                root = _root_parent(session, scope)
                if root is None:
                    return None
                config = _read_parent_config(root.config)
                return root.app_id, config.entry_point if config is not None else None
        except (SQLAlchemyError, ValueError) as exc:
            raise CallPolicyUnavailableError("parent_lineage_unavailable") from exc

    def _check_parent_link(self, session: Session, registration: ParentRegistration) -> None:
        """Bind a new child Parent only to its exact live execution, under ancestor-first locks.

        Registration and subtree stop lock the same immediate ancestor Parent
        before its context/Call. A child cannot escape a concurrent ancestor stop,
        change the principal/root, claim an unrelated execution or extend the
        inherited deadline. Cross-App native targets remain possible.
        """
        scope = registration.scope
        if scope.parent_call_id is not None:
            call = session.scalar(
                select(AgentCall).where(
                    AgentCall.id == scope.parent_call_id,
                    AgentCall.tenant_id == scope.tenant_id,
                    AgentCall.root_run_id == scope.root_run_id,
                )
            )
            if call is None:
                raise CallNotFoundError("parent_call_unavailable")
            ancestor = session.scalar(
                select(AgentCallParentRun)
                .where(
                    AgentCallParentRun.id == call.parent_run_id,
                    AgentCallParentRun.tenant_id == scope.tenant_id,
                    AgentCallParentRun.root_run_id == scope.root_run_id,
                    AgentCallParentRun.principal_kind == scope.principal_kind.value,
                    AgentCallParentRun.principal_id == scope.principal_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if ancestor is None:
                raise CallNotFoundError("parent_call_unavailable")
            context = session.scalar(
                select(AgentCallContext)
                .where(AgentCallContext.id == call.context_id, AgentCallContext.tenant_id == scope.tenant_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            call = session.scalar(
                select(AgentCall)
                .where(
                    AgentCall.id == scope.parent_call_id,
                    AgentCall.tenant_id == scope.tenant_id,
                    AgentCall.root_run_id == scope.root_run_id,
                    AgentCall.parent_run_id == ancestor.id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            _require_active(ancestor, self._now(self._clock()))
            native_alias = (
                call is not None
                and call.target_kind == TargetKind.DIFY
                and scope.parent_run_id == call.id
                and scope.surface == ParentSurface.AGENT_APP
                and scope.conversation_id == call.context_id
                and scope.workflow_run_id is None
                and scope.parent_node_execution_id is None
                and registration.config is not None
                and registration.dispatch_token is not None
                and registration.dispatch_token == call.dispatch_token
            )
            if (
                call is None
                or context is None
                or call.target_kind not in (TargetKind.DIFY, TargetKind.TEMPORARY)
                or call.target_id != scope.parent_agent_id
                or (call.execution_ref != scope.parent_run_id and not native_alias)
            ):
                raise CallNotFoundError("parent_call_unavailable")
            _require_claim(call, context)
            if (
                call.target_kind == TargetKind.DIFY
                and registration.config is not None
                and registration.config.configuration_id != call.snapshot_id
            ):
                raise InvalidAgentCallError("parent_snapshot_mismatch")
            if (
                call.terminal_at is not None
                or call.stop_requested_at is not None
                or CallStatus(call.status) not in _ACTIVE
            ):
                raise ParentNotActiveError("parent_call_not_active")
            if _time(registration.deadline_at) > ancestor.deadline_at:
                raise InvalidAgentCallError("parent_deadline_extended")

    def find_admission(self, scope: ParentScope, request: AdmissionRequest, now: datetime) -> AdmissionReceipt | None:
        """Read an exact scoped replay before policy; unseen work requires an active Parent."""
        with self._sessions() as session:
            parent = _parent(session, scope, lock=False)
            existing = _find_admission(session, scope, request)
            if existing is not None:
                return _receipt(existing, request)
            _require_active(parent, self._now(now))
            return None

    @staticmethod
    def _previous_context(
        session: Session, scope: ParentScope, request: AdmissionRequest, *, lock: bool
    ) -> tuple[AgentCallContext, AgentCall]:
        """Return the authorized context and its verified predecessor for a continuation."""
        previous = session.scalar(
            select(AgentCall).where(AgentCall.id == request.previous_call_id, AgentCall.tenant_id == scope.tenant_id)
        )
        if previous is None:
            raise CallNotFoundError("previous_call_unavailable")
        query = select(AgentCallContext).where(
            AgentCallContext.id == previous.context_id,
            AgentCallContext.target_kind == request.target.kind.value,
            AgentCallContext.target_id == request.target.id,
            *_context_filters(scope),
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        context = session.scalar(query)
        if (
            context is None
            or previous.target_kind != request.target.kind.value
            or previous.target_id != request.target.id
        ):
            raise CallNotFoundError("previous_call_unavailable")
        if previous.terminal_at is None:
            raise InvalidCallStateError("previous_call_not_finished")
        if request.target.kind == TargetKind.EXTERNAL:
            _external_continuation(session, scope, previous, context)
        if (
            previous.execution_ref is None
            or previous.snapshot_id is None
            or context.snapshot_id != previous.snapshot_id
        ):
            raise AdmissionDeniedError("snapshot_unavailable")
        return context, previous

    def continuation_snapshot(self, scope: ParentScope, request: AdmissionRequest, now: datetime) -> str:
        """Return an owned viable previous snapshot without claiming or creating any Call."""
        if request.previous_call_id is None:
            raise InvalidAgentCallError("previous_call_required")
        with self._sessions() as session:
            _require_active(_parent(session, scope, lock=False), self._now(now))
            context, _ = self._previous_context(session, scope, request, lock=False)
            if context.snapshot_id is None:
                raise AdmissionDeniedError("snapshot_unavailable")
            return context.snapshot_id

    def admit(
        self, scope: ParentScope, request: AdmissionRequest, decision: PolicyDecision, now: datetime
    ) -> AdmissionReceipt:
        """Atomically accept one keyed Call and claim its child context or accept nothing.

        The service supplies a current allowed preflight decision. Fresh Native
        Calls bind their snapshot only at dispatch; Temporary and continuation
        Calls require an exact pin. New External Calls may defer their connection
        pin. Parent lifecycle, replay, ownership and context are rechecked under
        locks. Busy or rejected admission creates no Call or message.
        """
        with self._sessions.begin() as session:
            scheduling = self._dispatch_limits is not None
            workspace_active = not scheduling or lock_workspace_dispatch(session, scope.tenant_id)
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            parent = _parent(session, scope, lock=True)
            existing = _find_admission(session, scope, request)
            if existing is not None:
                return _receipt(existing, request)
            now = self._now(now)
            if not workspace_active:
                raise AdmissionDeniedError("workspace_unavailable")
            if not workflow_active:
                raise ParentNotActiveError("parent_not_active")
            _require_active(parent, now)
            if scheduling and not root_can_admit(session, parent):
                raise AdmissionDeniedError("root_call_limit_reached")
            fresh_unpinned = (
                request.target.kind in (TargetKind.DIFY, TargetKind.EXTERNAL) and request.previous_call_id is None
            )
            if not decision.allowed or (not decision.snapshot_id and not fresh_unpinned):
                raise AdmissionDeniedError(decision.reason or "snapshot_unavailable")
            snapshot_id = None if fresh_unpinned else decision.snapshot_id
            if request.target.kind == TargetKind.TEMPORARY:
                current = _active_parent_config(session, parent)
                if (
                    current is None
                    or not current.allow_temporary
                    or snapshot_id is None
                    or (request.previous_call_id is None and snapshot_id != scope.parent_run_id)
                    or _temporary_configuration(session, scope, snapshot_id) is None
                ):
                    raise AdmissionDeniedError("temporary_configuration_unavailable")
            call_id = str(uuidv7())
            context: AgentCallContext | None = None
            claim_generation: int | None = None
            if request.previous_call_id is None:
                task_name = request.task_name
                context = _new_context(
                    session,
                    scope,
                    call_id=call_id,
                    kind=request.target.kind.value,
                    target_id=request.target.id,
                    snapshot_id=snapshot_id,
                )
                claim_generation = 1
            else:
                context, previous = self._previous_context(session, scope, request, lock=True)
                task_name = previous.task_name
                now = self._now(now)
                _require_active(parent, now)
                if decision.snapshot_id != context.snapshot_id:
                    raise AdmissionDeniedError("snapshot_unavailable")
                if context.active_call_id is not None:
                    raise ContextBusyError("context_busy")
                generation = context.generation
                changed = session.connection().execute(
                    update(AgentCallContext)
                    .where(
                        AgentCallContext.id == context.id,
                        AgentCallContext.tenant_id == scope.tenant_id,
                        AgentCallContext.active_call_id.is_(None),
                        AgentCallContext.generation == generation,
                    )
                    .values(active_call_id=call_id, generation=generation + 1)
                )
                if changed.rowcount != 1:
                    raise ContextBusyError("context_busy")
                claim_generation = generation + 1
            session.add(
                AgentCall(
                    id=call_id,
                    tenant_id=scope.tenant_id,
                    parent_run_id=scope.parent_run_id,
                    root_run_id=scope.root_run_id,
                    context_id=context.id if context is not None else None,
                    context_generation=claim_generation,
                    previous_call_id=request.previous_call_id,
                    task_name=task_name if request.target.kind == TargetKind.TEMPORARY else None,
                    target_kind=request.target.kind.value,
                    target_id=request.target.id,
                    snapshot_id=snapshot_id,
                    idempotency_digest=_digest(request.idempotency_key),
                    request_fingerprint=_request_fingerprint(request),
                    input_data=deepcopy(request.input_data),
                    log_input=sanitize_log_payload(request.input_data),
                    material_ids=list(request.material_ids),
                    status=CallStatus.QUEUED.value,
                    output_format=request.output_format.value if request.output_format is not None else None,
                    created_at=_time(now),
                    deadline_at=min(_time(now) + self._call_timeout, parent.deadline_at) if scheduling else None,
                )
            )
            session.flush()
            return AdmissionReceipt(call_id, context.id if context is not None else None)

    def get_call(self, scope: ParentScope, call_id: str) -> CallView:
        """Return a detached Call only to its exact actual Parent authority, including after close."""
        with self._sessions() as session:
            parent, call, _ = _call(session, scope, call_id, lock=False)
            return _view(parent, call)

    def inspect_queued(self, scope: ParentScope, call_id: str, now: datetime) -> QueuedCall | None:
        """Read policy inputs, settling expired/closed queued work before any policy I/O."""
        with self._sessions.begin() as session:
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            parent, call, context = _call(session, scope, call_id, lock=True)
            if call.status != CallStatus.QUEUED:
                return None
            now = self._now(now)
            if not workflow_active or not _parent_is_active(parent, now) or call.stop_requested_at is not None:
                _not_executed(session, call, context, "parent_not_active", now)
                return None
            if call.deadline_at is not None and now >= call.deadline_at:
                _end_wait(call, "deadline_exceeded", now)
                _not_executed(session, call, context, "deadline_exceeded", now)
                return None
            return _queued(call)

    def claim_dispatch(
        self, scope: ParentScope, queued: QueuedCall, decision: PolicyDecision, now: datetime
    ) -> DispatchPermit | None:
        """Issue one fenced dispatch permit, or persist Not executed before any transport.

        Policy inputs must still equal the accepted Call. A fresh Native Call
        atomically pins both Call and Context to the dispatch-selected snapshot;
        a continuation cannot change its original pin. Parent close, deadline,
        stop or revocation prevents a permit. No repeated/uncertain dispatch can
        return to queued admission.
        """
        limits = self._dispatch_limits(scope.tenant_id) if self._dispatch_limits is not None else None
        with self._sessions.begin() as session:
            workspace_active = limits is None or lock_workspace_dispatch(session, scope.tenant_id)
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            parent, call, context = _call(session, scope, queued.call_id, lock=True)
            if call.status != CallStatus.QUEUED:
                return None
            now = self._now(now)
            _require_claim(call, context)
            expected = _queued(call)
            if queued != expected:
                raise InvalidCallStateError("queued_call_changed")
            reason = (
                "parent_not_active"
                if not workflow_active or not _parent_is_active(parent, now)
                else "workspace_unavailable"
                if not workspace_active
                else "deadline_exceeded"
                if call.deadline_at is not None and _time(now) >= call.deadline_at
                else "stop_requested"
                if call.stop_requested_at is not None
                else decision.reason or "policy_denied"
                if not decision.allowed
                else "snapshot_unavailable"
                if decision.snapshot_id is None
                or (expected.pinned_snapshot_id is not None and decision.snapshot_id != expected.pinned_snapshot_id)
                or (
                    expected.pinned_snapshot_id is None
                    and queued.target.kind not in (TargetKind.DIFY, TargetKind.EXTERNAL)
                )
                or (context is not None and context.snapshot_id != call.snapshot_id)
                else None
            )
            if reason is None and call.target_kind == TargetKind.TEMPORARY:
                current = _active_parent_config(session, parent)
                if (
                    current is None
                    or not current.allow_temporary
                    or _temporary_configuration(session, scope, decision.snapshot_id or "") is None
                ):
                    reason = "temporary_configuration_unavailable"
            if reason is not None:
                _not_executed(session, call, context, reason, now)
                return None
            if limits is not None and (
                queued.target.kind not in limits.runnable_kinds
                or not acquire_dispatch_capacity(
                    session,
                    parent,
                    call,
                    limits,
                    _time(now),
                    submission_lease=self._submission_lease,
                    retry_interval=self._retry_interval,
                )
            ):
                return None
            assert decision.snapshot_id is not None
            call.snapshot_id = decision.snapshot_id
            if context is None and call.target_kind == TargetKind.EXTERNAL:
                # A legacy queued row may only gain a fresh branch at its
                # first permit, never by interpreting a previous execution.
                context = _new_context(
                    session,
                    scope,
                    call_id=call.id,
                    kind=call.target_kind,
                    target_id=call.target_id,
                    snapshot_id=decision.snapshot_id,
                )
                call.context_id = context.id
                call.context_generation = 1
            if context is not None:
                context.snapshot_id = decision.snapshot_id
            token = str(uuidv7())
            call.dispatch_token = token
            call.status = CallStatus.DISPATCHING.value
            return DispatchPermit(call.id, token, queued.target, decision.snapshot_id, call.context_id)

    def get_dispatch(self, scope: ParentScope, call_id: str, dispatch_token: str, now: datetime) -> DispatchInput:
        """Read exact-attempt data under the owning Parent/Call/Context fences, without resubmitting.

        An unsubmitted attempt requires an active Parent and claim. A submitted
        attempt remains readable after stop/deadline/close or terminal so its
        observer can cancel and record late facts. Completed old attempts do not
        need the successor's Context claim. No read allocates a permit or lease.
        """
        with self._sessions.begin() as session:
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            parent, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.snapshot_id is None:
                raise InvalidCallStateError("dispatch_not_active")
            if call.terminal_at is None:
                _require_claim(call, context)
                if context is not None and context.snapshot_id != call.snapshot_id:
                    raise InvalidCallStateError("dispatch_not_active")
            if call.execution_ref is None:
                now = self._now(now)
                _require_active(parent, now)
                if not workflow_active or now >= _effective_call_deadline(parent, call):
                    raise ParentNotActiveError("parent_not_active")
                if call.dispatch_lease_until is not None and now >= call.dispatch_lease_until:
                    raise InvalidCallStateError("dispatch_lease_expired")
                if (
                    call.status != CallStatus.DISPATCHING
                    or call.stop_requested_at is not None
                    or call.terminal_at is not None
                ):
                    raise InvalidCallStateError("dispatch_not_active")
            inherited = None
            if call.target_kind == TargetKind.TEMPORARY:
                inherited = _temporary_configuration(session, scope, call.snapshot_id)
                if inherited is None:
                    raise InvalidCallStateError("temporary_configuration_unavailable")
            return DispatchInput(
                scope=scope,
                permit=DispatchPermit(
                    call.id,
                    dispatch_token,
                    Target(TargetKind(call.target_kind), call.target_id),
                    call.snapshot_id,
                    call.context_id,
                ),
                input_data=deepcopy(call.input_data),
                material_ids=tuple(call.material_ids),
                output_format=OutputFormat(call.output_format) if call.output_format is not None else None,
                previous_call_id=call.previous_call_id,
                context_generation=call.context_generation,
                deadline_at=_effective_call_deadline(parent, call),
                execution_ref=call.execution_ref,
                stop_requested_at=call.stop_requested_at,
                parent_closed_at=parent.closed_at,
                temporary_configuration=inherited,
                cancel_dispatched_at=call.cancel_dispatched_at,
            )

    def reject_dispatch(
        self, scope: ParentScope, call_id: str, dispatch_token: str, reason: str, now: datetime
    ) -> None:
        """Settle a known pre-submission rejection once; a started/uncertain attempt cannot become Not executed.

        The original token and generation fence the write. Exact rejection replay
        is harmless after release, while a changed reason or any execution
        reference leaves persisted history unchanged and raises an error.
        """
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.status == CallStatus.NOT_EXECUTED and call.terminal_reason == reason:
                return
            if call.status != CallStatus.DISPATCHING or call.execution_ref is not None or call.terminal_at is not None:
                raise InvalidCallStateError("dispatch_already_started")
            _not_executed(session, call, context, reason, self._now(now))

    def list_messages(self, scope: ParentScope, call_id: str) -> tuple[CallMessage, ...]:
        """Return ordered detached exchanges only after exact actual-Parent authorization."""
        with self._sessions() as session:
            _, call, _ = _call(session, scope, call_id, lock=False)
            rows = session.scalars(
                select(AgentCallMessage)
                .where(AgentCallMessage.tenant_id == scope.tenant_id, AgentCallMessage.call_id == call.id)
                .order_by(AgentCallMessage.sequence)
            )
            return tuple(_message(row) for row in rows)

    def read_events(self, scope: ParentScope, call_id: str, after_sequence: int, limit: int) -> CallEventPage:
        """Return scoped history after a persistent cursor, including late events after Parent closure."""
        with self._sessions() as session:
            parent, call, context = _call(session, scope, call_id, lock=False)
            now = self._now(self._clock())
            closed = (
                not _workflow_root_is_active(session, scope, lock=False)
                or not _parent_is_active(parent, now)
                or call.input_closed_at is not None
                or now >= _effective_call_deadline(parent, call)
                or not _is_feedable(call, context)
            )
            return _event_page(session, call, after_sequence, limit, closed=closed)

    def read_supplements(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        after_sequence: int,
        limit: int,
        now: datetime,
        *,
        question_sequence: int | None = None,
    ) -> CallEventPage:
        """Give material to the original live dispatch only; a winning terminal retains history without delivery."""
        with self._sessions.begin() as session:
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            parent, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            now = self._now(now)
            if (
                not workflow_active
                or not _parent_is_active(parent, now)
                or (question_sequence is not None and call.input_closed_sequence not in (None, question_sequence))
                or now >= _effective_call_deadline(parent, call)
                or not _is_feedable(call, context)
            ):
                return CallEventPage(call.id, (), after_sequence, False, True)
            return _event_page(session, call, after_sequence, limit, closed=False, supplements_only=True)

    def seal_child_input(
        self, scope: ParentScope, call_id: str, dispatch_token: str, after_sequence: int, now: datetime
    ) -> ParentDeliveryState:
        """Seal a dispatched child's input if no supplement won the race. Never close a different attempt."""
        with self._sessions.begin() as session:
            if not _workflow_root_is_active(session, scope, lock=True):
                return ParentDeliveryState.CLOSED
            parent, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            return _seal_child_input(session, parent, call, context, after_sequence, self._now(now))

    def expire_child_input(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        now: datetime,
        *,
        question_sequence: int,
        after_sequence: int,
    ) -> tuple[bool, CallEventPage]:
        """Resolve the last-read race without releasing the context before the child's terminal."""
        with self._sessions.begin() as session:
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            parent, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.target_kind == TargetKind.EXTERNAL:
                raise InvalidAgentCallError("native_execution_unavailable")
            now = self._now(now)
            if (
                not workflow_active
                or not _parent_is_active(parent, now)
                or now >= _effective_call_deadline(parent, call)
                or not _is_feedable(call, context)
            ):
                return False, CallEventPage(call.id, (), after_sequence, False, True)
            answered = session.scalar(
                select(_answered_question())
                .select_from(AgentCallMessage)
                .where(
                    AgentCallMessage.tenant_id == scope.tenant_id,
                    AgentCallMessage.call_id == call_id,
                    AgentCallMessage.sequence == question_sequence,
                    AgentCallMessage.kind == MessageKind.NEEDS_INPUT,
                )
            )
            if answered is None or call.input_closed_sequence not in (None, question_sequence):
                raise InvalidCallStateError("question_unavailable")
            if not answered:
                call.input_closed_sequence = question_sequence
                call.input_closed_at = call.input_closed_at or now
                return True, CallEventPage(call.id, (), after_sequence, False)
            return False, _event_page(session, call, after_sequence, 100, closed=False, supplements_only=True)

    def peek_delivery(
        self,
        scope: ParentScope,
        call_id: str,
        after_sequence: int,
        now: datetime,
        *,
        seen_question_sequences: tuple[int, ...] = (),
    ) -> CallDelivery:
        """Poll exactly one Call under its Parent mutex; closure/terminal suppresses stale action events."""
        with self._sessions.begin() as session:
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            parent, call, context = _call(session, scope, call_id, lock=True)
            now = self._now(now)
            if not workflow_active or not _parent_is_active(parent, now):
                return CallDelivery(DeliveryKind.CLOSED, call.id, after_sequence)
            blocker = _external_blocker(session, call, after_sequence)
            if blocker is not None:
                return CallDelivery(
                    DeliveryKind.ACTIONABLE,
                    call.id,
                    blocker.sequence,
                    message=_actionable_message(session, call, _message(blocker)),
                )
            if call.terminal_at is not None:
                offer = _terminal_offer(call, now, replay=True)
                if offer is not None:
                    (offer,) = _attach_partial_events(session, scope.tenant_id, (offer,))
                return CallDelivery(
                    DeliveryKind.TERMINAL,
                    call.id,
                    after_sequence,
                    offer=offer,
                    consumed=call.delivery_consumed_at is not None,
                )
            if call.deadline_at is not None and now >= call.deadline_at:
                _end_wait(call, "deadline_exceeded", now)
            recovered_external = (
                call.target_kind == TargetKind.EXTERNAL
                and call.status == CallStatus.RUNNING
                and call.stop_requested_at is None
                and call.wait_ended_reason not in _EXTERNAL_WAIT_STOPS
            )
            if call.wait_ended_at is not None and not recovered_external:
                return CallDelivery(
                    DeliveryKind.ENDED,
                    call.id,
                    after_sequence,
                    reason=call.wait_ended_reason,
                    status=CallStatus(call.status),
                )
            if call.input_closed_sequence is not None or not _is_feedable(call, context):
                return CallDelivery(DeliveryKind.PENDING, call.id, after_sequence)
            page = _event_page(session, call, after_sequence, 100, closed=False)
            answered = (
                set(
                    session.scalars(
                        select(AgentCallMessage.question_sequence).where(
                            AgentCallMessage.tenant_id == scope.tenant_id,
                            AgentCallMessage.call_id == call.id,
                            AgentCallMessage.kind == MessageKind.SUPPLEMENT,
                            AgentCallMessage.question_sequence > after_sequence,
                            AgentCallMessage.question_sequence <= page.next_sequence,
                        )
                    )
                )
                if any(m.kind == MessageKind.NEEDS_INPUT for m in page.items)
                else set()
            )
            for message in page.items:
                payload = message.payload
                if message.kind == MessageKind.NEEDS_INPUT and not message.question_seen and isinstance(payload, dict):
                    question = payload.get("question")
                    if isinstance(question, str) and question.strip() and message.sequence not in answered:
                        return CallDelivery(
                            DeliveryKind.ACTIONABLE,
                            call.id,
                            message.sequence,
                            message=_actionable_message(session, call, message),
                        )
            if seen_question_sequences and not page.has_more and call.input_closed_at is None:
                # A successful model request may predate its next durable receipt.
                # This hint never acknowledges a question or replays its content.
                pending = session.scalar(
                    _unanswered_questions(call)
                    .where(
                        AgentCallMessage.sequence.in_(seen_question_sequences),
                        AgentCallMessage.sequence <= after_sequence,
                    )
                    .limit(1)
                )
                if pending is not None:
                    return CallDelivery(DeliveryKind.ALREADY_IN_CONTEXT, call.id, pending)
            return CallDelivery(DeliveryKind.PENDING, call.id, page.next_sequence)

    def parent_delivery(
        self,
        scope: ParentScope,
        now: datetime,
        *,
        seen_questions: tuple[tuple[str, int], ...],
        seen_results: tuple[tuple[str, str], ...],
        after_question_id: str | None,
        after_call_id: str | None,
        finalize: bool,
        child_after_sequence: int,
    ) -> ParentDelivery:
        """Serialize final submission with child questions and a nested Parent's incoming supplements.

        Lock the outer Call first. No input or output closes while either side
        needs another model turn. Checkpoint ACK and closure still follow output.
        """
        with self._sessions.begin() as session:
            if not _workflow_root_is_active(session, scope, lock=True):
                return ParentDelivery(ParentDeliveryState.CLOSED)
            incoming = None
            if finalize and scope.parent_call_id is not None:
                caller = _caller_of_nested_run(session, scope)
                if caller is None:
                    return ParentDelivery(ParentDeliveryState.CLOSED)
                incoming = _call(session, _scope_from_row(caller), scope.parent_call_id, lock=True)
            parent = _parent(session, scope, lock=True)
            now = self._now(now)
            if parent.output_sealed_at is not None and finalize:
                return ParentDelivery(ParentDeliveryState.SEALED)
            if not _parent_is_active(parent, now):
                return ParentDelivery(ParentDeliveryState.CLOSED)
            _confirm_questions(session, scope, seen_questions, now)
            questions, next_id = (
                ((), None)
                if after_call_id is not None
                else _question_page(session, scope, now, cursor=after_question_id, limit=1 if finalize else 100)
            )
            owned = select(AgentCall.id).where(
                AgentCall.tenant_id == scope.tenant_id,
                AgentCall.parent_run_id == scope.parent_run_id,
                AgentCall.root_run_id == scope.root_run_id,
            )
            if finalize:
                # A native child has committed to a gap. Allow its terminal to arrive
                # before Parent close would stop it. Each poll releases the Parent lock.
                settling = owned.where(
                    AgentCall.input_closed_sequence.is_not(None),
                    AgentCall.input_closed_at > now - _GAP_SETTLE_WINDOW,
                    AgentCall.terminal_at.is_(None),
                    AgentCall.stop_requested_at.is_(None),
                    or_(AgentCall.deadline_at.is_(None), AgentCall.deadline_at > now),
                )
                if session.scalar(settling.limit(1).with_for_update()) is not None:
                    return ParentDelivery(ParentDeliveryState.SETTLING)
                # An offer can be lost in transit. Only a receipt from an actual model
                # request (or a persisted checkpoint) proves the Parent saw the gap.
                gaps = owned.add_columns(AgentCall.delivery_token).where(
                    AgentCall.input_closed_sequence.is_not(None),
                    AgentCall.terminal_at.is_not(None),
                    AgentCall.delivery_consumed_at.is_(None),
                )
                receipts = set(seen_results)
                if questions or any(
                    token is None or (call_id, token) not in receipts
                    for call_id, token in session.execute(gaps.with_for_update())
                ):
                    return ParentDelivery(ParentDeliveryState.REVIEW)
                if incoming is not None:
                    decision = _seal_child_input(session, *incoming, child_after_sequence, now)
                    if decision != ParentDeliveryState.SEALED:
                        return ParentDelivery(decision)
                parent.output_sealed_at = _time(now)
                return ParentDelivery(ParentDeliveryState.SEALED)
            offers = (
                ()
                if after_question_id is not None
                else self._pending_offers(session, scope, 100, now, after_call_id=after_call_id)
            )
            active = session.scalar(owned.where(AgentCall.terminal_at.is_(None)).limit(1).with_for_update())
            return ParentDelivery(ParentDeliveryState.READY, questions, next_id, active is not None, offers)

    def pending_result_offers(
        self, scope: ParentScope, limit: int, now: datetime, *, after_call_id: str | None = None
    ) -> tuple[ResultOffer, ...]:
        """Reserve or recover this Parent's unacknowledged terminal set before a natural model request."""
        with self._sessions.begin() as session:
            parent = _parent(session, scope, lock=True)
            now = self._now(now)
            if not _parent_is_active(parent, now):
                return ()
            return self._pending_offers(session, scope, limit, now, after_call_id=after_call_id)

    @staticmethod
    def _pending_offers(
        session: Session, scope: ParentScope, limit: int, now: datetime, *, after_call_id: str | None
    ) -> tuple[ResultOffer, ...]:
        owner = (
            AgentCall.tenant_id == scope.tenant_id,
            AgentCall.parent_run_id == scope.parent_run_id,
            AgentCall.root_run_id == scope.root_run_id,
        )
        statement = select(AgentCall).where(
            *owner, AgentCall.terminal_at.is_not(None), AgentCall.delivery_consumed_at.is_(None)
        )
        if after_call_id is not None:
            anchor = session.scalar(select(AgentCall.terminal_at).where(*owner, AgentCall.id == after_call_id))
            if anchor is None:
                raise CallNotFoundError("delivery_cursor_unavailable")
            statement = statement.where(
                or_(
                    AgentCall.terminal_at > anchor,
                    and_(AgentCall.terminal_at == anchor, AgentCall.id > after_call_id),
                )
            )
        calls = tuple(
            session.scalars(
                statement.order_by(AgentCall.terminal_at, AgentCall.id)
                .limit(limit)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        offers = tuple(offer for call in calls if (offer := _terminal_offer(call, now, replay=True)) is not None)
        return _attach_partial_events(session, scope.tenant_id, offers)

    def append_supplement(
        self,
        scope: ParentScope,
        call_id: str,
        message_key: str,
        payload: JsonValue,
        now: datetime,
        *,
        material_ids: tuple[str, ...] = (),
        question_sequence: int | None = None,
        unavailable: bool = False,
        proactive: bool = False,
    ) -> CallMessage:
        """Append to the original active Call without changing immutable Input or claiming a new Call.

        Parent closure, deadline and terminal facts win atomically before the
        append. A racing finish cannot leave accepted input on a successor Call.
        """
        with self._sessions.begin() as session:
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            parent, call, context = _call(session, scope, call_id, lock=True)
            replay = _message_replay(
                session,
                call,
                message_key,
                MessageKind.SUPPLEMENT,
                payload,
                material_ids=material_ids,
                question_sequence=question_sequence,
                unavailable=unavailable,
            )
            if replay is not None:
                if proactive and replay.question_sequence is not None:
                    raise IdempotencyConflictError("message_changed")
                return replay
            if not workflow_active:
                raise ParentNotActiveError("parent_not_active")
            now = self._now(now)
            _require_active(parent, now)
            if (
                now >= _effective_call_deadline(parent, call)
                or not _is_feedable(call, context)
                or call.input_closed_at is not None
            ):
                raise InvalidCallStateError("call_no_longer_active")
            _require_claim(call, context)
            target = None if proactive else _reply_target(session, call, question_sequence, unavailable)
            if unavailable:
                call.input_closed_sequence = target
                call.input_closed_at = now
            return _append_message(
                session,
                call,
                message_key,
                MessageKind.SUPPLEMENT,
                payload,
                now,
                material_ids=material_ids,
                question_sequence=target,
                unavailable=unavailable,
            )

    def append_child_message(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        message_key: str,
        kind: MessageKind,
        payload: JsonValue,
        now: datetime,
    ) -> CallMessage:
        """Record fenced progress/input requests, preserving late history without waking a closed Parent."""
        if kind not in (MessageKind.PROGRESS, MessageKind.NEEDS_INPUT):
            raise InvalidAgentCallError("invalid_child_message_kind")
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.terminal_at is None:
                _require_claim(call, context)
            return _append_message(session, call, message_key, kind, payload, now)

    def append_native_progress(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        deltas: tuple[tuple[str, str], ...],
        now: datetime,
    ) -> None:
        """Append at most one coalesced message for a nonempty page of one Native run.

        A retry may start at the old cursor after a message committed. Use the
        previous end ID to trim the page, retaining the normal fingerprint check
        for an exact replay ending at the same ID.
        """
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.target_kind not in (TargetKind.DIFY, TargetKind.TEMPORARY) or call.execution_ref is None:
                raise InvalidCallStateError("native_execution_unavailable")
            if call.terminal_at is None:
                _require_claim(call, context)
            prefix = "native-progress:"
            end_id = deltas[-1][0]
            key = prefix + end_id
            previous = session.execute(
                select(AgentCallMessage.message_key, AgentCallMessage.log_payload, AgentCallMessage.sequence)
                .where(
                    AgentCallMessage.tenant_id == call.tenant_id,
                    AgentCallMessage.call_id == call.id,
                    AgentCallMessage.kind == MessageKind.PROGRESS,
                    AgentCallMessage.message_key.startswith(prefix),
                    AgentCallMessage.message_key != key,
                )
                .order_by(AgentCallMessage.sequence.desc())
                .limit(1)
            ).one_or_none()
            if previous is not None:
                anchor = previous.message_key.removeprefix(prefix)
                start = next((index + 1 for index, (event_id, _) in enumerate(deltas) if event_id == anchor), 0)
                if not start:
                    # A slower observer may finish a shorter page after its lease expired.
                    prior, end = _native_event_position(anchor), _native_event_position(end_id)
                    if prior is not None and end is not None and end < prior:
                        return
                deltas = deltas[start:]
            text = "".join(fragment for _, fragment in deltas)
            cursor = previous.log_payload if previous is not None else None
            if previous is not None and native_log_text(cursor) is None:
                # Only an in-flight Call crossing an upgrade lacks the rolling cursor.
                with session.execute(_native_log_rows(call, previous.sequence)).tuples() as rows:
                    _, cursor = replay_native_log_progress(rows, set())
            _append_message(
                session,
                call,
                key,
                MessageKind.PROGRESS,
                {"text": text},
                now,
                native_log=native_log_progress(cursor, text),
            )

    def record_started(
        self, scope: ParentScope, call_id: str, dispatch_token: str, execution_ref: str, now: datetime
    ) -> None:
        """Bind the actual run/Invocation once; a late matching start never reactivates terminal work."""
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.target_kind == TargetKind.EXTERNAL and call.context_id is not None:
                raise InvalidCallStateError("external_invocation_binding_required")
            if call.execution_ref is not None and call.execution_ref != execution_ref:
                raise IdempotencyConflictError("execution_changed")
            if call.status == CallStatus.NOT_EXECUTED:
                raise InvalidCallStateError("dispatch_not_active")
            if call.terminal_at is None:
                _require_claim(call, context)
                if call.execution_ref is None:
                    call.next_poll_at = None
                call.last_execution_state = CallStatus.RUNNING.value
            call.execution_ref = execution_ref
            if call.status == CallStatus.DISPATCHING or (
                call.status == CallStatus.OUTCOME_UNKNOWN and call.stop_requested_at is None
            ):
                call.status = CallStatus.RUNNING.value

    def record_external_started(
        self, scope: ParentScope, call_id: str, dispatch_token: str, invocation_id: str, now: datetime
    ) -> None:
        """Bind the actual delegated Invocation once, including late association after uncertain submission."""
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.execution_ref is not None and call.execution_ref != invocation_id:
                raise IdempotencyConflictError("execution_changed")
            if call.status == CallStatus.NOT_EXECUTED:
                raise InvalidCallStateError("dispatch_not_active")
            invocation = _matching_external_invocation(session, scope, call, invocation_id)
            if invocation is None:
                raise CallNotFoundError("external_invocation_unavailable")
            if call.terminal_at is None:
                _require_claim(call, context)
                if call.execution_ref is None:
                    call.next_poll_at = None
            call.execution_ref = invocation_id
            _observe_external_state(call, invocation)
            if call.status == CallStatus.DISPATCHING:
                call.status = CallStatus.RUNNING.value

    def record_external_state(self, scope: ParentScope, call_id: str, dispatch_token: str, invocation_id: str) -> None:
        """Mirror only the current sanitized remote fact on an already bound Invocation.

        Facts may arrive after the Parent or Call ends. This operation never
        republishes results, changes outer terminal output or moves a Context.
        """
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.terminal_at is None:
                _require_claim(call, context)
            invocation = _bound_external_invocation(session, scope, call, invocation_id)
            _observe_external_state(call, invocation)

    def claim_external_supplement(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        invocation_id: str,
        now: datetime,
        *,
        action_key: str | None = None,
    ) -> CallMessage | None:
        """Consume the next answer to the matching active Task before any unsafely replayable network operation."""
        with self._sessions.begin() as session:
            workflow_active = _workflow_root_is_active(session, scope, lock=True)
            parent, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            sampled = self._now(now)
            if (
                not workflow_active
                or not _parent_is_active(parent, sampled)
                or sampled >= _effective_call_deadline(parent, call)
                or not _is_feedable(call, context)
            ):
                return None
            invocation = _bound_external_invocation(session, scope, call, invocation_id)
            observation = invocation.response_payload or {}
            if (
                invocation.submission_state != SubmissionState.ACCEPTED.value
                or observation.get("state") != ExternalCallState.INPUT_REQUIRED.value
                or observation.get("can_supplement") is not True
                or invocation.remote_state != "input-required"
                or not invocation.remote_task_id
                or not invocation.remote_context_id
                or observation.get("task_id") != invocation.remote_task_id
                or observation.get("context_id") != invocation.remote_context_id
            ):
                return None
            owned = (AgentCallMessage.tenant_id == call.tenant_id, AgentCallMessage.call_id == call.id)
            question = session.scalar(
                select(AgentCallMessage)
                .where(*owned, AgentCallMessage.kind == MessageKind.NEEDS_INPUT.value)
                .order_by(AgentCallMessage.sequence.desc())
                .limit(1)
            )
            if (
                question is None
                or not isinstance(question.payload, dict)
                or question.payload.get("kind") in _EXTERNAL_BLOCKED_ACTIONS
                or (action_key is not None and action_key != question.message_key)
            ):
                return None
            cutoff = max(question.sequence, call.external_supplement_sequence or 0)
            answer = session.scalar(
                select(AgentCallMessage)
                .where(
                    *owned,
                    AgentCallMessage.kind == MessageKind.SUPPLEMENT.value,
                    AgentCallMessage.sequence > cutoff,
                    or_(
                        AgentCallMessage.question_sequence.is_(None),
                        AgentCallMessage.question_sequence == question.sequence,
                    ),
                )
                .order_by(AgentCallMessage.sequence)
                .limit(1)
            )
            if answer is None:
                return None
            call.external_supplement_sequence = answer.sequence
            return _message(answer)

    def end_external_wait(
        self, scope: ParentScope, call_id: str, dispatch_token: str, reason: str, now: datetime
    ) -> None:
        """Persist why local waiting ended while retaining independent remote cancellation and completion facts."""
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.target_kind != TargetKind.EXTERNAL or call.execution_ref is None:
                raise InvalidCallStateError("external_invocation_unavailable")
            _bound_external_invocation(session, scope, call, call.execution_ref)
            if call.terminal_at is None:
                _require_claim(call, context)
                _end_wait(call, reason, self._now(now))

    def record_uncertain(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        reason: str,
        now: datetime,
        *,
        submission_only: bool = False,
    ) -> None:
        """Keep the original dispatch fenced and only record a lookup miss before its reference is known."""
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.terminal_at is None and (not submission_only or call.execution_ref is None):
                _require_claim(call, context)
                call.status = (
                    CallStatus.STOP_UNCONFIRMED.value
                    if call.stop_requested_at is not None
                    else CallStatus.OUTCOME_UNKNOWN.value
                )
                call.terminal_reason = reason
                _end_wait(call, reason, self._now(now))

    def record_cancel_dispatched(self, scope: ParentScope, call_id: str, dispatch_token: str, now: datetime) -> None:
        """Persist the transport's own stop receipt on the exact dispatched Call.

        Acceptance of a stop command is independent of authoritative terminal
        evidence. A late receipt remains attributable after a successor claims
        the context and must not reopen or reclassify the old Call.
        """
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.execution_ref is None or call.stop_requested_at is None:
                raise InvalidCallStateError("stop_dispatch_not_active")
            if call.terminal_at is None:
                _require_claim(call, context)
            if call.cancel_dispatched_at is None:
                call.cancel_dispatched_at = self._now(now)

    def finish_call(
        self, scope: ParentScope, call_id: str, dispatch_token: str, terminal: TerminalResult, now: datetime
    ) -> None:
        """Record the first authoritative terminal and release only its exact context generation.

        Exact replay is harmless even after a successor claims the context.
        Conflicting terminals fail without rewriting output/history or releasing
        another owner. A closed Parent still retains the late terminal fact.
        """
        fingerprint = _fingerprint(
            {
                "key": terminal.key,
                "status": terminal.status.value,
                "output": terminal.output_data,
                "reason": terminal.reason,
            }
        )
        with self._sessions.begin() as session:
            _, call, context = _call(session, scope, call_id, lock=True)
            _require_dispatch(call, dispatch_token)
            if call.terminal_at is not None:
                if call.terminal_key == terminal.key and call.terminal_fingerprint == fingerprint:
                    return
                raise IdempotencyConflictError("terminal_changed")
            if terminal.status not in (CallStatus.SUCCEEDED, CallStatus.FAILED, CallStatus.STOPPED):
                raise InvalidAgentCallError("invalid_terminal_status")
            _require_claim(call, context)
            format_invalid = terminal.status == CallStatus.SUCCEEDED and not _matches_output_format(
                terminal.output_data, call.output_format
            )
            call.status = CallStatus.FAILED.value if format_invalid else terminal.status.value
            call.terminal_key = terminal.key
            call.terminal_fingerprint = fingerprint
            call.terminal_reason = "output_format_invalid" if format_invalid else terminal.reason
            call.output_data = deepcopy(terminal.output_data)
            call.log_output = sanitize_log_payload(terminal.output_data)
            call.terminal_at = _time(now)
            if call.target_kind == TargetKind.EXTERNAL and call.context_id is not None:
                if call.execution_ref is not None:
                    invocation = _bound_external_invocation(session, scope, call, call.execution_ref)
                    _observe_external_state(call, invocation)
            else:
                call.last_execution_state = terminal.execution_state or terminal.status.value
            if call.status in (CallStatus.FAILED, CallStatus.STOPPED):
                # Pin the partial-result cutoff before late callbacks can append
                # to retained history. Replays of the same offer cannot expand.
                call.terminal_message_sequence = (
                    session.scalar(
                        select(AgentCallMessage.sequence)
                        .where(AgentCallMessage.call_id == call.id, AgentCallMessage.tenant_id == call.tenant_id)
                        .order_by(AgentCallMessage.sequence.desc())
                        .limit(1)
                        .with_for_update()
                    )
                    or 0
                )
            if terminal.status == CallStatus.STOPPED:
                call.stop_confirmed_at = _time(now)
                call.stop_confirmed_source = terminal.confirmation_source or "runner_terminal"
            _release_context(session, call, context)

    def offer_result(self, scope: ParentScope, call_id: str, now: datetime) -> ResultOffer | None:
        """Offer a saved terminal at most once; selection does not acknowledge checkpoint consumption."""
        with self._sessions.begin() as session:
            parent, call, _ = _call(session, scope, call_id, lock=True)
            now = self._now(now)
            if not _parent_is_active(parent, now):
                return None
            offer = _terminal_offer(call, now, replay=False)
            if offer is None:
                return None
            (offer,) = _attach_partial_events(session, scope.tenant_id, (offer,))
            return offer

    def ack_result(self, scope: ParentScope, call_id: str, delivery_token: str, checkpoint: str, now: datetime) -> None:
        """Acknowledge only the original offer after a trusted Parent checkpoint has persisted.

        Identical acknowledgement safely replays, including after Parent close.
        A changed checkpoint, foreign token or new uncheckpointed model request
        cannot mark the retained result consumed.
        """
        with self._sessions.begin() as session:
            parent, call, _ = _call(session, scope, call_id, lock=True)
            if call.delivery_token is None or call.delivery_token != delivery_token:
                raise InvalidCallStateError("delivery_claim_lost")
            if call.delivery_consumed_at is not None:
                if call.delivery_checkpoint != checkpoint:
                    raise IdempotencyConflictError("checkpoint_changed")
                return
            now = self._now(now)
            _require_active(parent, now, checkpoint=True)
            if call.terminal_at is None or call.delivery_offered_at is None:
                raise InvalidCallStateError("result_not_offered")
            call.delivery_checkpoint = checkpoint
            call.delivery_consumed_at = now

    def _stop_tree(
        self, session: Session, scope: ParentScope, calls: tuple[AgentCall, ...], now: datetime, *, reason: str
    ) -> tuple[str, ...]:
        """Fence a validated subtree, closing each descendant Parent before inspecting its Calls.

        Each child registration/admission must first lock its own ancestor
        Parent. Closing that row before reading the next level prevents a new
        grandchild from escaping after this stop commits. Independent branches
        are never selected merely because they share the root run/principal.
        """
        frontier = calls
        visited: set[str] = set()
        affected: list[str] = []
        while frontier:
            next_calls: list[AgentCall] = []
            frontier_ids: list[str] = []
            for candidate in frontier:
                if candidate.id not in visited:
                    visited.add(candidate.id)
                    frontier_ids.append(candidate.id)
                    parent = session.scalar(
                        select(AgentCallParentRun)
                        .where(
                            AgentCallParentRun.id == candidate.parent_run_id,
                            AgentCallParentRun.tenant_id == scope.tenant_id,
                            AgentCallParentRun.root_run_id == scope.root_run_id,
                            AgentCallParentRun.principal_kind == scope.principal_kind.value,
                            AgentCallParentRun.principal_id == scope.principal_id,
                        )
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                    if parent is None:
                        raise CallNotFoundError("descendant_unavailable")
                    _, call, context = _call(session, _scope_from_row(parent), candidate.id, lock=True)
                    if call.terminal_at is None:
                        if call.stop_requested_at is None:
                            call.stop_requested_at = now
                            call.stop_requested_reason = reason
                        if reason == "deadline_exceeded":
                            _end_wait(call, reason, now)
                        if call.status == CallStatus.QUEUED:
                            _not_executed(session, call, context, "stop_requested", now)
                        affected.append(call.id)
            if frontier_ids:
                descendants = session.scalars(
                    select(AgentCallParentRun)
                    .where(
                        AgentCallParentRun.tenant_id == scope.tenant_id,
                        AgentCallParentRun.root_run_id == scope.root_run_id,
                        AgentCallParentRun.principal_kind == scope.principal_kind.value,
                        AgentCallParentRun.principal_id == scope.principal_id,
                        AgentCallParentRun.parent_call_id.in_(frontier_ids),
                    )
                    .order_by(AgentCallParentRun.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                ).all()
                for parent in descendants:
                    parent.closed_at = parent.closed_at or now
                    next_calls.extend(
                        session.scalars(
                            select(AgentCall)
                            .where(
                                AgentCall.tenant_id == scope.tenant_id,
                                AgentCall.root_run_id == scope.root_run_id,
                                AgentCall.parent_run_id == parent.id,
                            )
                            .order_by(AgentCall.id)
                            .with_for_update()
                            .execution_options(populate_existing=True)
                        )
                    )
            frontier = tuple(next_calls)
        return tuple(affected)

    def request_stop(
        self, scope: ParentScope, call_id: str, now: datetime, *, reason: str = "stop_requested"
    ) -> tuple[str, ...]:
        """Request stop for one owned Call and descendants without touching independent branches.

        The operation persists intent only. Queued work becomes Not executed;
        admitted executions keep their dispatch/context fences until actual
        terminal evidence. Returned IDs are the nonterminal stop range, not
        acknowledgements that an external/native execution has stopped.
        """
        with self._sessions.begin() as session:
            _, call, _ = _call(session, scope, call_id, lock=True)
            return self._stop_tree(session, scope, (call,), self._now(now), reason=reason)

    def _close_parent_row(self, session: Session, parent: AgentCallParentRun, now: datetime, *, reason: str) -> None:
        """Close a locked Parent and all descendants within the same durable transaction."""
        parent.closed_at = parent.closed_at or now
        calls = tuple(
            session.scalars(
                select(AgentCall)
                .where(
                    AgentCall.tenant_id == parent.tenant_id,
                    AgentCall.root_run_id == parent.root_run_id,
                    AgentCall.parent_run_id == parent.id,
                )
                .order_by(AgentCall.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        self._stop_tree(session, _scope_from_row(parent), calls, now, reason=reason)

    def close_parent(self, scope: ParentScope, now: datetime) -> None:
        """Close exact Parent admission and offers. Keep its actual and late terminal facts."""
        with self._sessions.begin() as session:
            parent = _parent(session, scope, lock=True)
            self._close_parent_row(session, parent, self._now(now), reason="parent_closed")

    def close_app_task(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
        now: datetime,
    ) -> None:
        """Close only the submitting actor's actual top-level Agent App task.

        The caller must already have admitted the ordinary stop operation. A
        matching task ID alone never grants access across apps, principals or
        nested Parents.
        """
        with self._sessions.begin() as session:
            parents = session.scalars(
                select(AgentCallParentRun)
                .where(
                    AgentCallParentRun.tenant_id == tenant_id,
                    AgentCallParentRun.app_id == app_id,
                    AgentCallParentRun.app_task_id == task_id,
                    AgentCallParentRun.principal_kind == principal_kind.value,
                    AgentCallParentRun.principal_id == principal_id,
                    AgentCallParentRun.surface == ParentSurface.AGENT_APP.value,
                    AgentCallParentRun.root_run_id == AgentCallParentRun.id,
                    AgentCallParentRun.parent_call_id.is_(None),
                )
                .order_by(AgentCallParentRun.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
            bound = self._now(now)
            for parent in parents:
                self._close_parent_row(session, parent, bound, reason="app_stopped")

    def close_workflow_run(self, *, tenant_id: str, app_id: str, workflow_run_id: str, now: datetime) -> None:
        """Close every top-level Agent Parent in one verified Workflow, then follow only its own edges.

        The actual Workflow row orders this transition against registration.
        Only trusted Workflow engine events or an admitted Workflow stop call
        this operation. A Parent capability cannot supply or widen this scope.
        """
        with self._sessions.begin() as session:
            owner = session.scalar(
                select(WorkflowRun)
                .where(
                    WorkflowRun.id == workflow_run_id,
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if owner is None:
                return
            bound = self._now(now)
            if owner.agent_calls_closed_at is None:
                owner.agent_calls_closed_at = bound
            parents = session.scalars(
                select(AgentCallParentRun)
                .where(
                    AgentCallParentRun.tenant_id == tenant_id,
                    AgentCallParentRun.app_id == app_id,
                    AgentCallParentRun.root_run_id == workflow_run_id,
                    AgentCallParentRun.workflow_run_id == workflow_run_id,
                    AgentCallParentRun.surface == ParentSurface.WORKFLOW.value,
                    AgentCallParentRun.parent_call_id.is_(None),
                )
                .order_by(AgentCallParentRun.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
            for parent in parents:
                self._close_parent_row(session, parent, bound, reason="workflow_ended")
