"""Read only direct Agent exchanges for the already admitted conversation page."""

from collections import defaultdict
from dataclasses import replace

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from models.agent_call import AgentCall, AgentCallMessage, AgentCallParentRun
from models.model import App, AppMode
from repositories.agent_calls.logs import (
    _action,
    _content,
    _legacy_sequences,
    _message,
    _read_action,
    _summary,
    _target_displays,
)
from repositories.agent_calls.runtime_registration import agent_app_call_root_id
from services.agent_calls.contracts import CallStatus, MessageKind, ParentSurface, PrincipalKind, TargetKind
from services.agent_calls.log_privacy import partial_log_output, replay_native_log_progress
from services.agent_calls.logs import (
    AgentStopMetadata,
    CallLogExchange,
    agent_log_outcome,
    call_input_gap,
    call_status_message,
)
from services.entities.message_entities import MessageAccount, MessageActor, MessageRecord, MessageSource

_HISTORY_PAGE_SIZE = 100


def _exchange(call: AgentCall, events: list[AgentCallMessage]) -> CallLogExchange:
    """Render public exchange fields only. Never expose private attempts, traces or download capabilities."""
    kind = TargetKind(call.target_kind)
    authorization = None
    if kind == TargetKind.EXTERNAL:
        for event in events:
            if event.kind == MessageKind.NEEDS_INPUT:
                action = _action(_read_action(_content(event.log_payload, event.payload)))
                if action is not None:
                    authorization = action
    summary = _summary(call, authorization=authorization, last_sequence=events[-1].sequence if events else 0)
    hidden: frozenset[int] = frozenset()
    output = _content(call.log_output, call.output_data)
    if output is None and kind != TargetKind.EXTERNAL and call.status == CallStatus.FAILED:
        output, hidden = partial_log_output(
            (event.sequence, event.log_payload)
            for event in events
            if event.kind == MessageKind.PROGRESS
            and event.message_key.startswith("native-progress:")
            and event.sequence <= (call.terminal_message_sequence or 0)
        )
    page = events[:_HISTORY_PAGE_SIZE]
    legacy = _legacy_sequences(page, kind)
    repaired, _ = replay_native_log_progress(
        ((row.sequence, row.log_payload) for row in page if row.sequence in legacy), legacy
    )
    return CallLogExchange(
        **summary.model_dump(),
        input=_content(call.log_input, call.input_data),
        output=output,
        input_gap=call_input_gap(summary, call.output_data),
        status_message=call_status_message(summary),
        messages=[_message(row, kind, hidden, repaired) for row in page],
        next_sequence=page[-1].sequence if page else 0,
        has_more=len(events) > len(page),
    )


def with_direct_calls[T: MessageRecord](
    session: Session, *, app: App, actor: MessageActor, conversation_id: str, page: tuple[MessageSource[T], ...]
) -> tuple[MessageSource[T], ...]:
    """Enrich one admitted Agent page in the caller's read session.

    Require the actual sender, runtime App, tenant, conversation, deterministic
    message root and its top-level parent. A guessed ID, a nested parent or a
    different principal cannot add a call to this page. No Console log access
    is conferred by ownership of a conversation.
    """
    if app.mode != AppMode.AGENT or not page:
        return page
    if isinstance(actor, MessageAccount):
        principal, actor_id = PrincipalKind.ACCOUNT, actor.account_id
    elif actor.is_web_app:
        principal, actor_id = PrincipalKind.END_USER, actor.end_user_id
    else:
        return page
    roots = {agent_app_call_root_id(app.id, src.record.id): src.record.id for src in page}
    parent = AgentCallParentRun
    calls = session.scalars(
        select(AgentCall)
        .join(parent, and_(parent.id == AgentCall.parent_run_id, parent.tenant_id == AgentCall.tenant_id))
        .where(
            parent.tenant_id == app.tenant_id,
            parent.app_id == app.id,
            parent.conversation_id == conversation_id,
            parent.principal_kind == principal,
            parent.principal_id == actor_id,
            parent.parent_call_id.is_(None),
            parent.surface == ParentSurface.AGENT_APP,
            parent.id.in_(roots),
            parent.root_run_id == parent.id,
            AgentCall.root_run_id == parent.root_run_id,
        )
        .order_by(AgentCall.created_at, AgentCall.id)
    ).all()
    exchanges: dict[str, list[CallLogExchange]] = defaultdict(list)
    if calls:
        messages: dict[str, list[AgentCallMessage]] = defaultdict(list)
        for row in session.scalars(
            select(AgentCallMessage)
            .where(AgentCallMessage.tenant_id == app.tenant_id, AgentCallMessage.call_id.in_([c.id for c in calls]))
            .order_by(AgentCallMessage.call_id, AgentCallMessage.sequence)
        ):
            messages[row.call_id].append(row)
        displays = _target_displays(session, app.tenant_id, calls)
        for call in calls:
            detail = _exchange(call, messages[call.id])
            if call.target_kind == TargetKind.DIFY and call.status != CallStatus.NOT_EXECUTED:
                detail.target_name, detail.target_icon = displays.get(call.target_id, (None, None))
            exchanges[roots[call.parent_run_id]].append(detail)
    result: list[MessageSource[T]] = []
    for src in page:
        record = src.record
        _, error = agent_log_outcome(record.error, AgentStopMetadata.from_storage(record.metadata))
        result.append(replace(src, record=replace(record, agent_calls=tuple(exchanges[record.id]), error=error)))
    return tuple(result)
