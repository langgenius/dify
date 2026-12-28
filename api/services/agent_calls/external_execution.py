"""Dispatch one authorized BYOA Invocation and observe it in bounded worker turns."""

import json
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from typing import Protocol

from libs.datetime_utils import naive_utc_now

from .contracts import AgentCallError, CallStatus, DispatchInput, MessageKind, TerminalResult
from .external_contracts import (
    ExternalAction,
    ExternalActionMessage,
    ExternalAuthorizationRequired,
    ExternalCallSnapshot,
    ExternalCallState,
    ExternalCallTransport,
    ExternalCallUnavailableError,
    ExternalInputRequired,
    ExternalInputUnavailable,
)
from .scheduling import TERMINAL_GRACE, CallWork, NativeCallScheduling
from .service import AgentCallService

_OBSERVABLE = (CallStatus.RUNNING, CallStatus.OUTCOME_UNKNOWN, CallStatus.STOP_UNCONFIRMED)
_TERMINALS = {
    ExternalCallState.SUCCEEDED: CallStatus.SUCCEEDED,
    ExternalCallState.FAILED: CallStatus.FAILED,
    ExternalCallState.CANCELLED: CallStatus.STOPPED,
}


def _action_message(action: ExternalAction, *, authorization: bool, unavailable: bool) -> ExternalActionMessage:
    """Tag a sanitized provider action for the ledger. Input actions never convey an authorization path."""
    if authorization:
        return ExternalAuthorizationRequired.model_validate({"kind": "authorization_required", **action})
    if unavailable:
        return ExternalInputUnavailable(kind="input_unavailable", question=action["question"])
    return ExternalInputRequired(kind="input_required", question=action["question"])


class ExternalWorkReader(Protocol):
    def get_external_work(self, call_id: str) -> CallWork | None: ...


class ExternalAgentCallWorker:
    """Use the durable Call permit for the first send and the pinned Invocation thereafter."""

    def __init__(
        self,
        *,
        calls: AgentCallService,
        work: ExternalWorkReader,
        transport: ExternalCallTransport,
        scheduling: NativeCallScheduling,
        clock: Callable[[], datetime] = naive_utc_now,
        trace_start: Callable[[DispatchInput], object] | None = None,
        trace_terminal: Callable[[DispatchInput, ExternalCallSnapshot], None] | None = None,
    ) -> None:
        self._calls = calls
        self._work = work
        self._transport = transport
        self._scheduling = scheduling
        self._clock = clock
        self._trace_start = trace_start
        self._trace_terminal = trace_terminal

    def due_recovery(self) -> tuple[str, ...]:
        """Find work without relying on a previous Celery delivery."""
        return self._scheduling.due(self._clock())

    def run_once(self, call_id: str) -> bool:
        """Run one applicable turn and report whether the caller should schedule a follow-up."""
        work = self._work.get_external_work(call_id)
        if work is None:
            return False
        if work.status == CallStatus.QUEUED:
            return self._submit(call_id, work)
        if work.execution_ref is None:
            return self._recover_submission(call_id, work)
        if work.status in _OBSERVABLE:
            return self._observe(call_id, work)
        return False

    def _submit(self, call_id: str, work: CallWork) -> bool:
        """Claim exactly one permit. Any uncertain network attempt stays on the original Call."""
        permit = self._calls.dispatch(work.scope, call_id)
        if permit is None:
            return False
        try:
            attempt = self._calls.get_dispatch(work.scope, call_id, permit.dispatch_token)
        except AgentCallError:
            self._calls.reject_dispatch(work.scope, call_id, permit.dispatch_token, "parent_not_active")
            return False
        if self._trace_start is not None:
            self._trace_start(attempt)
        try:
            snapshot = self._transport.submit(attempt)
        except ExternalCallUnavailableError as exc:
            self._calls.reject_dispatch(work.scope, call_id, permit.dispatch_token, str(exc))
            return False
        except Exception:
            self._calls.record_uncertain(
                work.scope, call_id, permit.dispatch_token, "external_submission_unknown", submission_only=True
            )
            return False
        return self._bind_and_apply(call_id, work, permit.dispatch_token, snapshot)

    def _recover_submission(self, call_id: str, work: CallWork) -> bool:
        """Recover existing persisted facts. Failure to find them never submits again."""
        token = work.dispatch_token
        now = self._clock()
        if token is None or not self._scheduling.reserve_submission_lookup(call_id, now):
            return False
        deadline_due = work.deadline_at is not None and now >= work.deadline_at
        if deadline_due and work.stop_requested_at is None:
            self._calls.request_stop(work.scope, call_id, reason="deadline_exceeded")
        snapshot = self._transport.recover(work.scope, call_id)
        if snapshot is not None:
            return self._bind_and_apply(call_id, work, token, snapshot)
        if work.status == CallStatus.DISPATCHING or deadline_due:
            self._calls.record_uncertain(
                work.scope, call_id, token, "external_submission_unknown", submission_only=True
            )
        return False

    def _bind_and_apply(self, call_id: str, work: CallWork, token: str, snapshot: ExternalCallSnapshot) -> bool:
        """Bind only the exact owned Invocation and project the observed receipt."""
        self._calls.record_external_started(work.scope, call_id, token, snapshot.invocation_id)
        attempt = self._calls.get_dispatch(work.scope, call_id, token)
        return self._apply(attempt, snapshot) and snapshot.task_id is not None

    def _observe(self, call_id: str, work: CallWork) -> bool:
        """Observe a single known Invocation through a durable reservation."""
        token = work.dispatch_token
        lease = self._scheduling.claim_observation(call_id, self._clock()) if token is not None else None
        if token is None or lease is None:
            return False
        advance = False
        try:
            attempt = self._calls.get_dispatch(work.scope, call_id, token)
            snapshot = self._transport.recover(work.scope, call_id)
            if snapshot is not None:
                advance = self._process_active(attempt, snapshot, cancel_sent=lease.stop_sent)
            else:
                self._uncertain(attempt, "external_invocation_unavailable")
        finally:
            self._scheduling.finish_observation(lease, self._clock(), cursor=lease.cursor, retry_immediately=advance)
        return advance

    def _process_active(self, attempt: DispatchInput, snapshot: ExternalCallSnapshot, *, cancel_sent: bool) -> bool:
        """Apply saved terminal facts or do one bounded I/O operation on the original Task."""
        if not self._apply(attempt, snapshot):
            return False
        scope, permit = attempt.scope, attempt.permit
        now = self._clock()
        if now >= attempt.deadline_at and attempt.stop_requested_at is None:
            self._calls.request_stop(scope, permit.call_id, reason="deadline_exceeded")
        attempt = self._calls.get_dispatch(scope, permit.call_id, permit.dispatch_token)
        if snapshot.task_id is None:
            if attempt.stop_requested_at is not None:
                self._uncertain(attempt, "external_stop_task_unknown")
            return False
        if attempt.stop_requested_at is not None and not cancel_sent:
            receipt = self._transport.cancel(attempt)
            terminal_refusal = receipt.reason in {
                "cancellation_unsupported",
                "cancellation_rejected",
                "task_not_cancelable",
                "unsupported_operation",
            }
            if receipt.accepted or terminal_refusal:
                self._calls.record_cancel_dispatched(scope, permit.call_id, permit.dispatch_token)
            if receipt.observation is not None and not self._apply(attempt, receipt.observation):
                return False
            if receipt.reason is not None or now >= attempt.stop_requested_at + TERMINAL_GRACE:
                self._uncertain(attempt, receipt.reason or "external_stop_unconfirmed")
                if terminal_refusal:
                    return False
            # Even a declined command must leave the exact Task observable.
        if attempt.stop_requested_at is None and snapshot.state == ExternalCallState.INPUT_REQUIRED:
            supplement = self._calls.claim_external_supplement(
                scope,
                permit.call_id,
                permit.dispatch_token,
                snapshot.invocation_id,
                action_key=f"external-action:{snapshot.version}",
            )
            if supplement is not None:
                updated = self._transport.supplement(attempt, supplement.sequence, supplement.payload)
                return self._apply(attempt, updated)
        updated = self._transport.query(attempt)
        active = self._apply(attempt, updated)
        if active and attempt.stop_requested_at is not None and now >= attempt.stop_requested_at + TERMINAL_GRACE:
            self._uncertain(attempt, "external_stop_unconfirmed")
            return False
        return active

    def _apply(self, attempt: DispatchInput, snapshot: ExternalCallSnapshot) -> bool:
        """Project safe provider facts, keeping actionable delivery and actual terminals independent."""
        scope, permit = attempt.scope, attempt.permit
        self._calls.record_external_state(scope, permit.call_id, permit.dispatch_token, snapshot.invocation_id)
        terminal = _TERMINALS.get(snapshot.state)
        if terminal is not None:
            if self._trace_terminal is not None:
                self._trace_terminal(attempt, snapshot)
            self._calls.finish_call(
                scope,
                permit.call_id,
                permit.dispatch_token,
                TerminalResult(
                    key=f"external:{snapshot.version}:{snapshot.state}",
                    status=terminal,
                    output_data=snapshot.output,
                    reason=snapshot.reason,
                    confirmation_source="a2a_task_state" if terminal == CallStatus.STOPPED else None,
                    execution_state=snapshot.execution_state or snapshot.state.value,
                ),
            )
            return False
        unavailable = snapshot.state == ExternalCallState.INPUT_REQUIRED and not snapshot.can_supplement
        authorization = snapshot.state == ExternalCallState.AUTH_REQUIRED
        if snapshot.output is not None:
            # Progress can advance while a provider reports the same state.
            # Stable content keys suppress replay without hiding later output.
            serialized = json.dumps(snapshot.output, sort_keys=True, ensure_ascii=False, allow_nan=False)
            digest = sha256(serialized.encode()).hexdigest()
            self._calls.append_child_message(
                scope,
                permit.call_id,
                permit.dispatch_token,
                f"external-progress:{digest}",
                MessageKind.PROGRESS,
                snapshot.output,
            )
        if snapshot.action is not None and snapshot.state in (
            ExternalCallState.INPUT_REQUIRED,
            ExternalCallState.AUTH_REQUIRED,
        ):
            action = _action_message(snapshot.action, authorization=authorization, unavailable=unavailable)
            self._calls.append_child_message(
                scope,
                permit.call_id,
                permit.dispatch_token,
                f"external-action:{snapshot.version}",
                MessageKind.NEEDS_INPUT,
                action.model_dump(mode="json", exclude_unset=True),
            )
        if authorization or unavailable:
            reason = "external_auth_required" if authorization else "external_input_unsupported"
            self._calls.end_external_wait(scope, permit.call_id, permit.dispatch_token, reason)
            self._calls.request_stop(scope, permit.call_id, reason=reason)
        if snapshot.state == ExternalCallState.UNKNOWN:
            self._uncertain(attempt, snapshot.reason or "external_outcome_unknown")
        return True

    def _uncertain(self, attempt: DispatchInput, reason: str) -> None:
        self._calls.record_uncertain(attempt.scope, attempt.permit.call_id, attempt.permit.dispatch_token, reason)
