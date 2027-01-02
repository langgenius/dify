from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from pydantic import JsonValue

from libs.datetime_utils import naive_utc_now

from .contracts import (
    AdmissionDeniedError,
    AdmissionReceipt,
    AdmissionRequest,
    CallDelivery,
    CallEventPage,
    CallMessage,
    CallStatus,
    CallView,
    DispatchInput,
    DispatchPermit,
    InvalidAgentCallError,
    MessageKind,
    OutputFormat,
    ParentDelivery,
    ParentDeliveryState,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    ResultOffer,
    TargetKind,
    TerminalResult,
)
from .log_privacy import temporary_task_name
from .ports import AgentCallPolicy, AgentCallRepository


class AgentCallService:
    """Application entry point for trusted Agent and Workflow execution adapters."""

    def __init__(
        self,
        repository: AgentCallRepository,
        policy: AgentCallPolicy,
        *,
        clock: Callable[[], datetime] = naive_utc_now,
        on_admitted: Callable[[TargetKind, str], None] | None = None,
    ) -> None:
        """Require a durable repository and a live authorizer for both phase gates."""
        self._repository = repository
        self._policy = policy
        self._clock = clock
        self._on_admitted = on_admitted

    def register_parent(self, registration: ParentRegistration) -> None:
        """Bind a trusted Parent identity and its future deadline to the persisted run."""
        scope = registration.scope
        required_ids = (
            scope.tenant_id,
            scope.app_id,
            scope.root_run_id,
            scope.parent_run_id,
            scope.parent_agent_id,
            scope.principal_id,
        )
        for value in required_ids:
            _validate_id(value)
        if not isinstance(scope.principal_kind, PrincipalKind):
            raise InvalidAgentCallError("invalid_principal_kind")
        if scope.parent_call_id is not None:
            _validate_id(scope.parent_call_id)
        if registration.dispatch_token is not None:
            _validate_id(registration.dispatch_token)
        if registration.source_message_id is not None:
            _validate_id(registration.source_message_id)
            if scope.surface != ParentSurface.AGENT_APP or scope.parent_call_id is not None:
                raise InvalidAgentCallError("invalid_parent_message_owner")
        if registration.app_task_id is not None:
            _validate_id(registration.app_task_id)
            if scope.surface != ParentSurface.AGENT_APP or scope.parent_call_id is not None:
                raise InvalidAgentCallError("invalid_parent_task_owner")
        if not isinstance(scope.surface, ParentSurface):
            raise InvalidAgentCallError("invalid_parent_surface")
        match scope.surface:
            case ParentSurface.AGENT_APP if scope.workflow_run_id is None and scope.parent_node_execution_id is None:
                _validate_id(scope.conversation_id)
            case ParentSurface.WORKFLOW if scope.conversation_id is None:
                if scope.workflow_run_id is not None:
                    _validate_id(scope.workflow_run_id)
                elif scope.root_run_id != scope.parent_node_execution_id:
                    raise InvalidAgentCallError("invalid_parent_surface")
                _validate_id(scope.parent_node_execution_id)
            case _:
                raise InvalidAgentCallError("invalid_parent_surface")
        deadline_at = _as_naive_utc(registration.deadline_at)
        if deadline_at <= self._now():
            raise InvalidAgentCallError("invalid_parent_deadline")
        self._repository.register_parent(
            ParentRegistration(
                scope,
                deadline_at,
                config=registration.config,
                dispatch_token=registration.dispatch_token,
                app_task_id=registration.app_task_id,
                source_message_id=registration.source_message_id,
            )
        )

    def admit(self, scope: ParentScope, request: AdmissionRequest) -> AdmissionReceipt:
        """Normalize new temporary names before replay checks and return one authorized Call receipt."""
        _validate_text(request.idempotency_key)
        _validate_id(request.target.id)
        if not isinstance(request.target.kind, TargetKind):
            raise InvalidAgentCallError("invalid_target_kind")
        if request.output_format is not None and not isinstance(request.output_format, OutputFormat):
            raise InvalidAgentCallError("invalid_output_format")
        if request.previous_call_id is not None:
            _validate_id(request.previous_call_id)
        if request.task_name is not None:
            is_new_temporary = request.target.kind == TargetKind.TEMPORARY and request.previous_call_id is None
            request = replace(request, task_name=temporary_task_name(request.task_name) if is_new_temporary else None)
        now = self._now()
        receipt = self._repository.find_admission(scope, request, now)
        if receipt is not None:
            return self._admitted(request, receipt)
        pinned_snapshot = (
            self._repository.continuation_snapshot(scope, request, now)
            if request.previous_call_id is not None
            else None
        )
        decision = self._policy.check_admission(scope, request, pinned_snapshot)
        allows_deferred_pin = (
            request.target.kind in (TargetKind.DIFY, TargetKind.EXTERNAL) and request.previous_call_id is None
        )
        valid_pin = _valid_text(decision.snapshot_id) or (allows_deferred_pin and decision.snapshot_id is None)
        snapshot_matches = pinned_snapshot is None or decision.snapshot_id == pinned_snapshot
        if not (decision.allowed and valid_pin and snapshot_matches):
            # A concurrent request may have already accepted this operation during the policy read.
            receipt = self._repository.find_admission(scope, request, self._now())
            if receipt is not None:
                return self._admitted(request, receipt)
            raise AdmissionDeniedError(
                decision.reason or ("snapshot_unavailable" if decision.allowed else "policy_denied")
            )
        return self._admitted(request, self._repository.admit(scope, request, decision, self._now()))

    def _admitted(self, request: AdmissionRequest, receipt: AdmissionReceipt) -> AdmissionReceipt:
        """Notify the optional nonthrowing queue publisher only after a durable receipt exists, including replays."""
        if self._on_admitted is not None:
            self._on_admitted(request.target.kind, receipt.call_id)
        return receipt

    def dispatch(self, scope: ParentScope, call_id: str) -> DispatchPermit | None:
        """Resolve a fresh target or reauthorize a continuation pin before one durable submission claim."""
        _validate_id(call_id)
        queued = self._repository.inspect_queued(scope, call_id, self._now())
        if queued is None:
            return None
        decision = self._policy.check_dispatch(scope, queued)
        if decision.allowed and (
            not _valid_text(decision.snapshot_id)
            or (queued.pinned_snapshot_id is not None and decision.snapshot_id != queued.pinned_snapshot_id)
        ):
            decision = PolicyDecision(False, reason="snapshot_unavailable")
        if not decision.allowed and not _valid_text(decision.reason, limit=96):
            decision = PolicyDecision(False, reason="policy_denied")
        return self._repository.claim_dispatch(scope, queued, decision, self._now())

    def get_call(self, scope: ParentScope, call_id: str) -> CallView:
        """Return durable Call facts only to the actual owning Parent."""
        _validate_id(call_id)
        return self._repository.get_call(scope, call_id)

    def get_dispatch(self, scope: ParentScope, call_id: str, dispatch_token: str) -> DispatchInput:
        """Read an active fenced attempt's immutable input for a trusted scheduler/runner only."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        return self._repository.get_dispatch(scope, call_id, dispatch_token, self._now())

    def reject_dispatch(self, scope: ParentScope, call_id: str, dispatch_token: str, reason: str) -> None:
        """Persist a known pre-submission rejection; started or uncertain executions cannot use this shortcut."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_text(reason, limit=96)
        self._repository.reject_dispatch(scope, call_id, dispatch_token, reason, self._now())

    def list_messages(self, scope: ParentScope, call_id: str) -> tuple[CallMessage, ...]:
        """Return the owning Parent's ordered history, including after its run ends."""
        _validate_id(call_id)
        return self._repository.list_messages(scope, call_id)

    def read_events(self, scope: ParentScope, call_id: str, after_sequence: int = 0, limit: int = 100) -> CallEventPage:
        """Read scoped durable history without registering a waiter or advancing consumption."""
        _validate_id(call_id)
        _validate_cursor(after_sequence, limit)
        return self._repository.read_events(scope, call_id, after_sequence, limit)

    def read_supplements(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        after_sequence: int = 0,
        limit: int = 100,
        *,
        question_sequence: int | None = None,
    ) -> CallEventPage:
        """Expose ordered Parent material only to the original active dispatch; terminal history stays retained."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_cursor(after_sequence, limit)
        if question_sequence is not None:
            _validate_question(question_sequence)
        return self._repository.read_supplements(
            scope, call_id, dispatch_token, after_sequence, limit, self._now(), question_sequence=question_sequence
        )

    def seal_child_input(
        self, scope: ParentScope, call_id: str, dispatch_token: str, *, after_sequence: int
    ) -> ParentDeliveryState:
        """Check a native dispatch's last consumed sequence before returning a successful answer.

        A newer accepted supplement requires a review. Only a sealed decision
        permits submission, and no decision consumes or acknowledges a result.
        """
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_cursor(after_sequence, 1)
        return self._repository.seal_child_input(scope, call_id, dispatch_token, after_sequence, self._now())

    def peek_delivery(
        self,
        scope: ParentScope,
        call_id: str,
        after_sequence: int = 0,
        *,
        seen_question_sequences: tuple[int, ...] = (),
    ) -> CallDelivery:
        """Poll one exact Call, selecting an actionable request or reserving/replaying its saved terminal."""
        _validate_id(call_id)
        _validate_cursor(after_sequence, 100)
        for sequence in seen_question_sequences:
            _validate_question(sequence)
        return self._repository.peek_delivery(
            scope, call_id, after_sequence, self._now(), seen_question_sequences=seen_question_sequences
        )

    def parent_delivery(
        self,
        scope: ParentScope,
        *,
        seen_questions: tuple[tuple[str, int], ...] = (),
        seen_results: tuple[tuple[str, str], ...] = (),
        after_question_id: str | None = None,
        after_call_id: str | None = None,
        finalize: bool = False,
        child_after_sequence: int = 0,
    ) -> ParentDelivery:
        """Confirm delivery or check submission, including incoming supplements when this Parent is a child."""
        _validate_cursor(child_after_sequence, 1)
        if child_after_sequence and (not finalize or scope.parent_call_id is None):
            raise InvalidAgentCallError("invalid_delivery_cursor")
        if after_call_id is not None:
            _validate_id(after_call_id)
            if finalize or after_question_id is not None:
                raise InvalidAgentCallError("invalid_delivery_cursor")
        if after_question_id is not None:
            _validate_id(after_question_id)
            if finalize:
                raise InvalidAgentCallError("invalid_delivery_cursor")
        for call_id, sequence in seen_questions:
            _validate_id(call_id)
            _validate_question(sequence)
        for call_id, token in seen_results:
            _validate_id(call_id)
            _validate_id(token)
        return self._repository.parent_delivery(
            scope,
            self._now(),
            seen_questions=seen_questions,
            seen_results=seen_results,
            after_question_id=after_question_id,
            after_call_id=after_call_id,
            finalize=finalize,
            child_after_sequence=child_after_sequence,
        )

    def expire_child_input(
        self, scope: ParentScope, call_id: str, dispatch_token: str, *, question_sequence: int, after_sequence: int
    ) -> tuple[bool, CallEventPage]:
        """Atomically time out a native question or recover the answer that beat the timeout."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_question(question_sequence)
        _validate_cursor(after_sequence, 100)
        return self._repository.expire_child_input(
            scope,
            call_id,
            dispatch_token,
            self._now(),
            question_sequence=question_sequence,
            after_sequence=after_sequence,
        )

    def pending_result_offers(
        self, scope: ParentScope, limit: int = 100, *, after_call_id: str | None = None
    ) -> tuple[ResultOffer, ...]:
        """Reserve/recover saved terminals before a natural model request without acknowledging any result."""
        _validate_cursor(0, limit)
        if after_call_id is not None:
            _validate_id(after_call_id)
        return self._repository.pending_result_offers(scope, limit, self._now(), after_call_id=after_call_id)

    def append_supplement(
        self,
        scope: ParentScope,
        call_id: str,
        message_key: str,
        payload: JsonValue,
        *,
        material_ids: tuple[str, ...] = (),
        question_sequence: int | None = None,
        unavailable: bool = False,
        proactive: bool = False,
    ) -> CallMessage:
        """Append or replay supplement input while the owning Parent and Call can accept it."""
        _validate_id(call_id)
        _validate_text(message_key)
        if question_sequence is not None:
            _validate_question(question_sequence)
        if proactive and (question_sequence is not None or unavailable):
            raise InvalidAgentCallError("invalid_supplement")
        if (
            not unavailable
            and not material_ids
            and (payload is None or (isinstance(payload, str) and not payload.strip()))
        ):
            raise InvalidAgentCallError("empty_supplement")
        if unavailable and material_ids:
            raise InvalidAgentCallError("unexpected_supplement_material")
        if len(material_ids) > 100:
            raise InvalidAgentCallError("invalid_material_reference")
        if material_ids:
            view = self.get_call(scope, call_id)
            if view.target.kind == TargetKind.EXTERNAL:
                raise AdmissionDeniedError("external_material_policy_unavailable")
            decision = self._policy.check_dispatch(
                scope, QueuedCall(call_id, view.target, material_ids, view.snapshot_id)
            )
            if not decision.allowed:
                raise AdmissionDeniedError(decision.reason or "material_scope_unavailable")
        return self._repository.append_supplement(
            scope,
            call_id,
            message_key,
            payload,
            self._now(),
            material_ids=material_ids,
            question_sequence=question_sequence,
            unavailable=unavailable,
            proactive=proactive,
        )

    def append_child_message(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        message_key: str,
        kind: MessageKind,
        payload: JsonValue,
    ) -> CallMessage:
        """Append or replay a child event authenticated by the Call's dispatch token."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_text(message_key)
        if not isinstance(kind, MessageKind) or kind not in (MessageKind.PROGRESS, MessageKind.NEEDS_INPUT):
            raise InvalidAgentCallError("invalid_child_message_kind")
        return self._repository.append_child_message(
            scope, call_id, dispatch_token, message_key, kind, payload, self._now()
        )

    def append_native_progress(
        self, scope: ParentScope, call_id: str, dispatch_token: str, deltas: tuple[tuple[str, str], ...]
    ) -> None:
        """Persist one page of ordered (event ID, text) pairs, retaining IDs until replay checks finish."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        for event_id, _ in deltas:
            _validate_text(event_id, limit=255 - len("native-progress:"))
        if deltas:
            self._repository.append_native_progress(scope, call_id, dispatch_token, deltas, self._now())

    def record_started(self, scope: ParentScope, call_id: str, dispatch_token: str, execution_ref: str) -> None:
        """Bind the trusted dispatch to its downstream execution identity."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_text(execution_ref)
        self._repository.record_started(scope, call_id, dispatch_token, execution_ref, self._now())

    def record_external_started(
        self, scope: ParentScope, call_id: str, dispatch_token: str, invocation_id: str
    ) -> None:
        """Bind the actual owned delegated Invocation to this immutable dispatch."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_id(invocation_id)
        self._repository.record_external_started(scope, call_id, dispatch_token, invocation_id, self._now())

    def record_external_state(self, scope: ParentScope, call_id: str, dispatch_token: str, invocation_id: str) -> None:
        """Preserve the independently verified latest remote state, even for closed Calls."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_id(invocation_id)
        self._repository.record_external_state(scope, call_id, dispatch_token, invocation_id)

    def claim_external_supplement(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        invocation_id: str,
        *,
        action_key: str | None = None,
    ) -> CallMessage | None:
        """Claim an answer to the current active Task before any Send."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_id(invocation_id)
        if action_key is not None:
            _validate_text(action_key)
        return self._repository.claim_external_supplement(
            scope, call_id, dispatch_token, invocation_id, self._now(), action_key=action_key
        )

    def end_external_wait(self, scope: ParentScope, call_id: str, dispatch_token: str, reason: str) -> None:
        """End only this External wait and retain its actual observations independently."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_text(reason, limit=96)
        self._repository.end_external_wait(scope, call_id, dispatch_token, reason, self._now())

    def record_uncertain(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        reason: str,
        *,
        submission_only: bool = False,
    ) -> None:
        """Record uncertainty without issuing a new permit or replacing a concurrently confirmed submission."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_text(reason, limit=96)
        if submission_only:
            self._repository.record_uncertain(scope, call_id, dispatch_token, reason, self._now(), submission_only=True)
        else:
            self._repository.record_uncertain(scope, call_id, dispatch_token, reason, self._now())

    def finish_call(self, scope: ParentScope, call_id: str, dispatch_token: str, terminal: TerminalResult) -> None:
        """Save one authoritative terminal, retaining it even when the Parent has ended."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        _validate_text(terminal.key)
        if not isinstance(terminal.status, CallStatus) or terminal.status not in (
            CallStatus.SUCCEEDED,
            CallStatus.FAILED,
            CallStatus.STOPPED,
        ):
            raise InvalidAgentCallError("invalid_terminal_status")
        if terminal.reason is not None:
            _validate_text(terminal.reason, limit=96)
        if terminal.confirmation_source is not None:
            _validate_text(terminal.confirmation_source, limit=96)
        if terminal.execution_state is not None:
            _validate_text(terminal.execution_state, limit=96)
        self._repository.finish_call(scope, call_id, dispatch_token, terminal, self._now())

    def offer_result(self, scope: ParentScope, call_id: str) -> ResultOffer | None:
        """Reserve an available terminal once for delivery to the active owning Parent."""
        _validate_id(call_id)
        return self._repository.offer_result(scope, call_id, self._now())

    def ack_result(self, scope: ParentScope, call_id: str, delivery_token: str, checkpoint: str) -> None:
        """Acknowledge a matching offer after the Parent has durably saved its checkpoint."""
        _validate_id(call_id)
        _validate_id(delivery_token)
        _validate_text(checkpoint)
        self._repository.ack_result(scope, call_id, delivery_token, checkpoint, self._now())

    def request_stop(self, scope: ParentScope, call_id: str, *, reason: str = "stop_requested") -> tuple[str, ...]:
        """Record stop intent for the owning Parent's authorized Call subtree."""
        _validate_id(call_id)
        _validate_text(reason, limit=96)
        if reason == "stop_requested":
            return self._repository.request_stop(scope, call_id, self._now())
        return self._repository.request_stop(scope, call_id, self._now(), reason=reason)

    def record_cancel_dispatched(self, scope: ParentScope, call_id: str, dispatch_token: str) -> None:
        """Record the transport's acceptance of a matching stop request, before any terminal fact."""
        _validate_id(call_id)
        _validate_id(dispatch_token)
        self._repository.record_cancel_dispatched(scope, call_id, dispatch_token, self._now())

    def close_parent(self, scope: ParentScope) -> None:
        """End the scoped Parent and stop subsequent offers and supplements."""
        self._repository.close_parent(scope, self._now())

    def close_app_task(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
    ) -> None:
        """Close the exact App task after the application stop endpoint authorizes it."""
        for value in (tenant_id, app_id, task_id, principal_id):
            _validate_id(value)
        if not isinstance(principal_kind, PrincipalKind):
            raise InvalidAgentCallError("invalid_principal_kind")
        self._repository.close_app_task(
            tenant_id=tenant_id,
            app_id=app_id,
            task_id=task_id,
            principal_kind=principal_kind,
            principal_id=principal_id,
            now=self._now(),
        )

    def close_workflow_run(self, *, tenant_id: str, app_id: str, workflow_run_id: str) -> None:
        """Close all top-level Agent Parents belonging to an internally verified Workflow run."""
        for value in (tenant_id, app_id, workflow_run_id):
            _validate_id(value)
        self._repository.close_workflow_run(
            tenant_id=tenant_id, app_id=app_id, workflow_run_id=workflow_run_id, now=self._now()
        )

    def _now(self) -> datetime:
        """Read the application clock in the persistence layer's UTC representation."""
        return _as_naive_utc(self._clock())


def _as_naive_utc(value: datetime) -> datetime:
    """Normalize an aware timestamp and interpret a naive timestamp as UTC."""
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _validate_id(value: str | None) -> None:
    """Reject missing and noncanonical UUIDs before querying durable identities."""
    try:
        if value is not None and str(UUID(value)) == value:
            return
    except ValueError:
        pass
    raise InvalidAgentCallError("invalid_uuid")


def _valid_text(value: str | None, *, limit: int = 255) -> bool:
    """Check that a value fits the storage column and has meaningful text."""
    return bool(value and len(value) <= limit and "\x00" not in value and value.strip())


def _validate_text(value: str, *, limit: int = 255) -> None:
    """Reject invalid text before reading or writing durable state."""
    if not _valid_text(value, limit=limit):
        raise InvalidAgentCallError("invalid_text")


def _validate_question(sequence: int) -> None:
    _validate_cursor(sequence, 1)
    if sequence == 0:
        raise InvalidAgentCallError("invalid_question_sequence")


def _validate_cursor(sequence: int, limit: int) -> None:
    if type(sequence) is not int or not 0 <= sequence <= 2_147_483_647:
        raise InvalidAgentCallError("invalid_event_cursor")
    if type(limit) is not int or not 1 <= limit <= 200:
        raise InvalidAgentCallError("invalid_event_limit")
