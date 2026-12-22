"""Read the scoped, redacted ledger of actual Agent Call exchanges."""

import re
from collections.abc import Iterable
from contextlib import suppress
from datetime import UTC, datetime
from urllib.parse import urlsplit

from pydantic import JsonValue, ValidationError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from core.agent.publish_visibility import workflow_callable_active_snapshot_filter
from core.workflow.file_reference import build_file_reference
from enums import IconType
from libs.helper import build_icon_url
from libs.uuid_utils import normalize_uuid
from models.agent import Agent, AgentConfigSnapshot, AgentIconType, AgentKind, AgentScope, AgentStatus
from models.agent_call import AgentCall, AgentCallFile, AgentCallMessage
from repositories.file.icon_uploads import owned_icon_file_ids
from services.agent_calls.contracts import CallNotFoundError, CallStatus, MessageKind, ParentScope, TargetKind
from services.agent_calls.files import CallFileSlot
from services.agent_calls.log_privacy import (
    log_reason,
    native_log_text,
    partial_log_output,
    replay_native_log_progress,
    sanitize_log_payload,
)
from services.agent_calls.logs import (
    CallLogAuthorization,
    CallLogDetail,
    CallLogFile,
    CallLogMessage,
    CallLogMessageRole,
    CallLogMessageType,
    CallLogPage,
    CallLogStatus,
    CallLogStatusDetails,
    CallLogSummary,
    CallReplyState,
    CallTargetIcon,
    call_input_gap,
    call_status_message,
)

from .repository import _call, _native_log_rows, _parent

_ACTIVE = (CallStatus.QUEUED.value, CallStatus.DISPATCHING.value, CallStatus.RUNNING.value)
_EXTERNAL_ACTIONS = {
    "authorization_required": CallLogMessageType.AUTHORIZATION_REQUIRED,
    "input_required": CallLogMessageType.INPUT_REQUIRED,
    "input_unavailable": CallLogMessageType.INPUT_UNAVAILABLE,
}


def _utc(timestamp: datetime | None) -> datetime | None:
    if timestamp is None:
        return None
    return timestamp.replace(tzinfo=UTC) if timestamp.tzinfo is None else timestamp.astimezone(UTC)


def _content(safe: JsonValue, legacy: JsonValue) -> JsonValue:
    """Reapply redaction when reading prior or newly projected history."""
    return sanitize_log_payload(legacy if safe is None else safe)


def _output(session: Session, call: AgentCall) -> tuple[JsonValue, frozenset[int]]:
    """Keep the recorded result, or show a failed Native Call's visible text up to its terminal cutoff.

    The fallback is independent of the current message page. It cannot turn a
    progress update into a terminal reply or change the result sent to the Parent.
    """
    output = _content(call.log_output, call.output_data)
    if (
        output is not None
        or call.status != CallStatus.FAILED
        or call.target_kind not in (TargetKind.DIFY, TargetKind.TEMPORARY)
        or not call.terminal_message_sequence
    ):
        return output, frozenset()
    progress = _native_log_rows(call, call.terminal_message_sequence)
    with session.execute(progress).tuples() as entries:
        return partial_log_output(entries)


def _safe_path(value: JsonValue) -> str | None:
    """Accept a credential-free, explicitly retained HTTPS route."""
    if not isinstance(value, str) or len(value) > 2048 or "[redacted]" in value.lower() or "\\" in value:
        return None
    try:
        path = urlsplit(value)
        if (
            path.scheme == "https"
            and path.hostname
            and path.username is None
            and path.password is None
            and not path.query
            and not path.fragment
            and not any(ord(character) < 33 for character in value)
        ):
            return value
    except ValueError:
        return None
    return None


def _target_displays(
    session: Session, tenant_id: str, calls: Iterable[AgentCall]
) -> dict[str, tuple[str, CallTargetIcon | None]]:
    """Read published targets of admitted direct calls together, without enumerating candidates."""
    targets = {c.target_id for c in calls if c.target_kind == TargetKind.DIFY and c.status != CallStatus.NOT_EXECUTED}
    if not targets:
        return {}
    rows = (
        session.execute(
            select(Agent.id, Agent.name, Agent.icon_type, Agent.icon, Agent.icon_background)
            .join(
                AgentConfigSnapshot,
                and_(
                    AgentConfigSnapshot.tenant_id == Agent.tenant_id,
                    AgentConfigSnapshot.agent_id == Agent.id,
                    AgentConfigSnapshot.id == Agent.active_config_snapshot_id,
                ),
            )
            .where(
                Agent.tenant_id == tenant_id,
                Agent.id.in_(targets),
                Agent.agent_kind == AgentKind.DIFY_AGENT,
                Agent.scope == AgentScope.ROSTER,
                Agent.status == AgentStatus.ACTIVE,
                Agent.archived_at.is_(None),
                Agent.active_config_has_model.is_(True),
                workflow_callable_active_snapshot_filter(),
            )
        )
        .tuples()
        .all()
    )
    images: dict[str, str] = {}
    for target_id, _, kind, icon, _ in rows:
        if kind == AgentIconType.IMAGE and icon:
            with suppress(ValueError):
                images[target_id] = normalize_uuid(icon)
    allowed = owned_icon_file_ids(session, tenant_id=tenant_id, file_ids=images.values())
    return {
        target_id: (
            str(sanitize_log_payload(name)),
            _target_icon(kind, icon, background, images.get(target_id), allowed),
        )
        for target_id, name, kind, icon, background in rows
    }


def _target_icon(
    kind: AgentIconType | None, icon: str | None, background: str | None, file_id: str | None, allowed: frozenset[str]
) -> CallTargetIcon | None:
    """Return only safe presentation fields for a visible target. Unusable icons fall back to the client default."""
    if not icon:
        return None
    if kind == AgentIconType.EMOJI:
        color = background if background and re.fullmatch(r"#[0-9a-fA-F]{6}", background) else None
        return CallTargetIcon(icon_type=IconType.EMOJI, icon=str(sanitize_log_payload(icon)), icon_background=color)
    if kind == AgentIconType.LINK:
        url = _safe_path(icon)
        return CallTargetIcon(icon_type=IconType.LINK, icon=url) if url else None
    if kind == AgentIconType.IMAGE and file_id and file_id in allowed:
        url = build_icon_url(kind, file_id)
        return CallTargetIcon(icon_type="image", icon_url=url) if url else None
    return None


def _action(payload: JsonValue) -> CallLogAuthorization | None:
    """Expose only the server-normalized BYOA authorization fields."""
    if not isinstance(payload, dict) or payload.get("kind") != "authorization_required":
        return None
    value = payload.get("authorization_url")
    path = _safe_path(value) if payload.get("path_available") is True else None
    question = payload.get("question")
    return CallLogAuthorization(
        reason=question if isinstance(question, str) else None,
        path=path,
        path_available=path is not None,
    )


def _summary(
    row: AgentCall, *, authorization: CallLogAuthorization | None = None, last_sequence: int = 0
) -> CallLogSummary:
    """Render current state from authoritative lifecycle facts and preserve prior state in details."""
    lifecycle = CallStatus(row.status)
    target_kind = TargetKind(row.target_kind)
    status = CallLogStatus(lifecycle.value)
    if target_kind == TargetKind.EXTERNAL and lifecycle == CallStatus.RUNNING:
        if row.stop_requested_at is None:
            match row.last_execution_state:
                case "input-required":
                    status = CallLogStatus.INPUT_REQUIRED
                case "auth-required":
                    status = CallLogStatus.AUTHORIZATION_REQUIRED
        elif row.last_execution_state == "auth-required" and row.stop_requested_reason == "external_auth_required":
            status = CallLogStatus.AUTHORIZATION_REQUIRED
    if row.output_data is not None or row.log_output is not None:
        reply = CallReplyState.RECEIVED
    else:
        reply = (
            CallReplyState.PENDING if row.status in _ACTIVE and row.wait_ended_at is None else CallReplyState.NO_REPLY
        )
    created = _utc(row.created_at)
    assert created is not None
    return CallLogSummary(
        call_id=row.id,
        target_kind=target_kind,
        target_id=row.target_id,
        task_name=row.task_name if target_kind == TargetKind.TEMPORARY else None,
        context_id=row.context_id,
        previous_call_id=row.previous_call_id,
        created_at=created,
        last_sequence=last_sequence,
        status=status,
        reply_state=reply,
        status_details=CallLogStatusDetails(
            lifecycle_status=lifecycle,
            reason=log_reason(row.terminal_reason),
            last_execution_state=log_reason(row.last_execution_state),
            wait_ended_reason=log_reason(row.wait_ended_reason),
            stop_requested_reason=log_reason(row.stop_requested_reason),
            stop_confirmed_source=log_reason(row.stop_confirmed_source),
            deadline_at=_utc(row.deadline_at),
            wait_ended_at=_utc(row.wait_ended_at),
            stop_requested_at=_utc(row.stop_requested_at),
            cancel_dispatched_at=_utc(row.cancel_dispatched_at),
            stop_confirmed_at=_utc(row.stop_confirmed_at),
            terminal_at=_utc(row.terminal_at),
            authorization=authorization,
        ),
    )


def _legacy_sequences(rows: Iterable[AgentCallMessage], kind: TargetKind) -> set[int]:
    """Only old native progress needs a replay. Current rows are safe independently of pagination."""
    return {
        row.sequence
        for row in rows
        if kind != TargetKind.EXTERNAL
        and row.kind == MessageKind.PROGRESS
        and row.message_key.startswith("native-progress:")
        and native_log_text(row.log_payload) is None
    }


def _legacy_deltas(session: Session, call: AgentCall, wanted: set[int]) -> dict[int, str]:
    """Read only the scoped public stream up to this page when a pre-upgrade row needs context."""
    if not wanted:
        return {}
    with session.execute(_native_log_rows(call, max(wanted))).tuples() as rows:
        repaired, _ = replay_native_log_progress(rows, wanted)
        return repaired


def _message(
    row: AgentCallMessage, target_kind: TargetKind, hidden: frozenset[int], repaired: dict[int, str]
) -> CallLogMessage:
    """Map a single actual exchange to its stable role and event type."""
    payload = _content(row.log_payload, row.payload)
    role = CallLogMessageRole.SUBAGENT
    match MessageKind(row.kind):
        case MessageKind.SUPPLEMENT:
            role = CallLogMessageRole.PARENT
            kind = CallLogMessageType.SUPPLEMENT
        case MessageKind.PROGRESS:
            kind = CallLogMessageType.PROGRESS
            if target_kind != TargetKind.EXTERNAL and row.message_key.startswith("native-progress:"):
                text = repaired.get(row.sequence, native_log_text(payload))
                payload = {"text": text or ""}
            if row.sequence in hidden:
                payload = {"text": "[redacted]"}
        case MessageKind.NEEDS_INPUT:
            kind = CallLogMessageType.NEEDS_INPUT
            discriminator = payload.get("kind") if isinstance(payload, dict) else None
            if target_kind == TargetKind.EXTERNAL and isinstance(discriminator, str):
                kind = _EXTERNAL_ACTIONS.get(discriminator, kind)
                if kind == CallLogMessageType.AUTHORIZATION_REQUIRED and isinstance(payload, dict):
                    action = _action(payload)
                    if action is not None:
                        payload = {
                            **payload,
                            "authorization_url": action.path,
                            "path_available": action.path_available,
                        }
    created = _utc(row.created_at)
    assert created is not None
    return CallLogMessage(sequence=row.sequence, role=role, type=kind, payload=payload, created_at=created)


class _StoredFileSlot(CallFileSlot):
    """A declared use still requires a matching delivery on the exact Call."""

    file_id: str


def _file(row: AgentCallFile, slot: CallFileSlot | None = None) -> CallLogFile:
    """Project only safe delivery metadata, with the declared output type when available."""
    return CallLogFile(
        reference=build_file_reference(record_id=row.file_id),
        name=str(sanitize_log_payload(row.name)),
        mime_type=row.mime_type,
        size=row.size,
        source_url=_safe_path(row.source_url),
        variable_name=str(sanitize_log_payload(slot.variable_name)) if slot else None,
        variable_type=slot.variable_type if slot else None,
    )


def _output_files(call: AgentCall, rows: Iterable[AgentCallFile]) -> list[CallLogFile]:
    """Resolve positions only against this Call's deliveries, preserving group and array order.

    A physical file can occur more than once. Unbound files remain accessible even
    when a recorded slot is incomplete or its matching delivery no longer exists.
    """
    delivered = {row.file_id: row for row in rows}
    groups: dict[str, list[_StoredFileSlot]] = {}
    bound: set[str] = set()
    for item in call.output_file_slots or ():
        try:
            slot = _StoredFileSlot.model_validate(item)
        except ValidationError:
            pass
        else:
            if slot.file_id in delivered:
                groups.setdefault(slot.variable_name, []).append(slot)
                bound.add(slot.file_id)
    ordered = [
        _file(delivered[position.file_id], position)
        for group in groups.values()
        for position in sorted(group, key=lambda entry: entry.variable_index)
    ]
    ordered.extend(_file(row) for file_id, row in delivered.items() if file_id not in bound)
    return ordered


def _same_source(first: ParentScope, scope: ParentScope) -> bool:
    """Require every paged attempt to share one exact retained Parent resource."""
    return (
        first.tenant_id == scope.tenant_id
        and first.app_id == scope.app_id
        and first.root_run_id == scope.root_run_id
        and first.parent_agent_id == scope.parent_agent_id
        and first.principal_kind == scope.principal_kind
        and first.principal_id == scope.principal_id
        and first.surface == scope.surface
        and first.conversation_id == scope.conversation_id
        and first.workflow_run_id == scope.workflow_run_id
        and first.parent_node_execution_id == scope.parent_node_execution_id
        and first.parent_call_id == scope.parent_call_id
    )


class SQLAlchemyAgentCallLogs:
    """Read direct events only, under preauthorized Parent scopes and exact cursor ownership."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def list_direct(
        self,
        scopes: tuple[ParentScope, ...],
        *,
        limit: int,
        after_call_id: str | None,
        historical: bool,
    ) -> CallLogPage:
        """Page ordered siblings and attempts without reading their children."""
        first = scopes[0]
        if any(not _same_source(first, scope) for scope in scopes):
            raise CallNotFoundError("call_unavailable")
        with self._sessions() as session:
            parents = tuple(_parent(session, scope, lock=False).id for scope in scopes)
            predicates = (
                AgentCall.tenant_id == first.tenant_id,
                AgentCall.root_run_id == first.root_run_id,
                AgentCall.parent_run_id.in_(parents),
            )
            last_sequence = (
                select(func.max(AgentCallMessage.sequence))
                .where(AgentCallMessage.tenant_id == AgentCall.tenant_id, AgentCallMessage.call_id == AgentCall.id)
                .correlate(AgentCall)
                .scalar_subquery()
                .label("last_sequence")
            )
            statement = select(AgentCall, last_sequence).where(*predicates)
            if historical:
                statement = statement.where(AgentCall.status.not_in(_ACTIVE))
            if after_call_id is not None:
                anchor = session.execute(
                    select(AgentCall.created_at, AgentCall.id).where(*predicates, AgentCall.id == after_call_id)
                ).one_or_none()
                if anchor is None:
                    raise CallNotFoundError("call_unavailable")
                statement = statement.where(
                    or_(
                        AgentCall.created_at > anchor.created_at,
                        and_(AgentCall.created_at == anchor.created_at, AgentCall.id > anchor.id),
                    )
                )
            rows = tuple(session.execute(statement.order_by(AgentCall.created_at, AgentCall.id).limit(limit + 1)))
            return CallLogPage(
                items=[_summary(row, last_sequence=sequence or 0) for row, sequence in rows[:limit]],
                next_call_id=rows[limit - 1][0].id if len(rows) > limit else None,
            )

    def detail(self, scope: ParentScope, call_id: str, *, after_sequence: int, limit: int) -> CallLogDetail:
        """Return one authorized exchange with its display metadata, file locators and authorization history."""
        with self._sessions() as session:
            _, call, _ = _call(session, scope, call_id, lock=False)
            owned = (AgentCallMessage.tenant_id == call.tenant_id, AgentCallMessage.call_id == call.id)
            events = tuple(
                session.scalars(
                    select(AgentCallMessage)
                    .where(*owned, AgentCallMessage.sequence > after_sequence)
                    .order_by(AgentCallMessage.sequence)
                    .limit(limit + 1)
                )
            )
            kind = TargetKind(call.target_kind)
            authorization = None
            if kind == TargetKind.EXTERNAL:
                auth_row = session.scalar(
                    select(AgentCallMessage)
                    .where(
                        *owned,
                        AgentCallMessage.kind == MessageKind.NEEDS_INPUT.value,
                        AgentCallMessage.payload["kind"].as_string() == "authorization_required",
                    )
                    .order_by(AgentCallMessage.sequence.desc())
                    .limit(1)
                )
                if auth_row is not None:
                    authorization = _action(_content(auth_row.log_payload, auth_row.payload))
            last_sequence = session.scalar(select(func.max(AgentCallMessage.sequence)).where(*owned)) or 0
            summary = _summary(call, authorization=authorization, last_sequence=last_sequence)
            target_name, target_icon = _target_displays(session, call.tenant_id, (call,)).get(
                call.target_id, (None, None)
            )
            output, hidden = _output(session, call)
            files = session.scalars(
                select(AgentCallFile)
                .where(AgentCallFile.tenant_id == scope.tenant_id, AgentCallFile.call_id == call.id)
                .order_by(AgentCallFile.created_at, AgentCallFile.id)
            )
            page = events[:limit]
            repaired = _legacy_deltas(session, call, _legacy_sequences(page, kind))
            return CallLogDetail(
                **summary.model_dump(),
                target_name=target_name,
                target_icon=target_icon,
                input_gap=call_input_gap(summary, call.output_data),
                status_message=call_status_message(summary),
                input=_content(call.log_input, call.input_data),
                output=output,
                messages=[_message(event, kind, hidden, repaired) for event in page],
                files=_output_files(call, files),
                has_more=len(events) > limit,
                next_sequence=page[-1].sequence if page else after_sequence,
            )
