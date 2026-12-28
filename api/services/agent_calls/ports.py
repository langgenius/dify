from datetime import datetime
from typing import Protocol

from pydantic import JsonValue

from .contracts import (
    AdmissionReceipt,
    AdmissionRequest,
    CallDelivery,
    CallEventPage,
    CallMessage,
    CallView,
    DispatchInput,
    DispatchPermit,
    MessageKind,
    ParentCallConfig,
    ParentDelivery,
    ParentDeliveryState,
    ParentRegistration,
    ParentScope,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    ResultOffer,
    Target,
    TemporaryCallConfiguration,
    TerminalResult,
)


class AgentCallPolicy(Protocol):
    """Read the current runtime policy for this Parent and target on every check.

    Admission and dispatch both verify the saved candidate or temporary creation grant,
    caller and target authorization, material access, and applicable runtime guards.
    Fresh Native and External admission preflights current availability without
    binding a runtime version. Dispatch resolves and authorizes the then-current
    published snapshot or connection. Continuations reauthorize their original
    immutable pin at both gates; Temporary Calls retain the Parent config pin.
    """

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision: ...

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision: ...


class ParentCallConfigReader(Protocol):
    """Read effective delegation configuration from the verified Parent registration."""

    def get_parent_config(self, scope: ParentScope) -> ParentCallConfig | None: ...
    def get_temporary_configuration(
        self, scope: ParentScope, configuration_pin: str
    ) -> TemporaryCallConfiguration | None:
        """Read an original private capture only within the same tenant, actor and stable Parent continuation owner."""
        ...


class ParentExecutionAccess(Protocol):
    """Reauthorize the admitted runtime actor without substituting the App owner."""

    def can_run_parent(self, scope: ParentScope) -> bool: ...


class CallMaterialAccess(Protocol):
    """Validate explicit references without granting, delivering or looking up URLs."""

    def check_materials(
        self,
        scope: ParentScope,
        target: Target,
        material_ids: tuple[str, ...],
        *,
        granted_upload_ids: frozenset[str],
        input_modes: tuple[str, ...] | None,
    ) -> str | None: ...


class AgentCallRepository(Protocol):
    def register_parent(self, registration: ParentRegistration) -> None: ...
    def close_parent(self, scope: ParentScope, now: datetime) -> None: ...
    def close_app_task(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        principal_kind: PrincipalKind,
        principal_id: str,
        now: datetime,
    ) -> None: ...
    def close_workflow_run(self, *, tenant_id: str, app_id: str, workflow_run_id: str, now: datetime) -> None: ...
    def find_admission(
        self, scope: ParentScope, request: AdmissionRequest, now: datetime
    ) -> AdmissionReceipt | None: ...
    def continuation_snapshot(self, scope: ParentScope, request: AdmissionRequest, now: datetime) -> str: ...
    def admit(
        self, scope: ParentScope, request: AdmissionRequest, decision: PolicyDecision, now: datetime
    ) -> AdmissionReceipt:
        """Persist a normalized start or inherit the verified prior temporary Call's name under the context lock."""
        ...

    def inspect_queued(self, scope: ParentScope, call_id: str, now: datetime) -> QueuedCall | None: ...
    def claim_dispatch(
        self, scope: ParentScope, queued: QueuedCall, decision: PolicyDecision, now: datetime
    ) -> DispatchPermit | None: ...
    def get_dispatch(self, scope: ParentScope, call_id: str, dispatch_token: str, now: datetime) -> DispatchInput:
        """Lock the exact Parent/Call/Context and read its fenced attempt; launched history survives Parent close."""
        ...

    def reject_dispatch(
        self, scope: ParentScope, call_id: str, dispatch_token: str, reason: str, now: datetime
    ) -> None:
        """Under the same owner locks, settle only an unsubmitted dispatch or replay its identical rejection."""
        ...

    def get_call(self, scope: ParentScope, call_id: str) -> CallView: ...
    def list_messages(self, scope: ParentScope, call_id: str) -> tuple[CallMessage, ...]: ...
    def read_events(self, scope: ParentScope, call_id: str, after_sequence: int, limit: int) -> CallEventPage: ...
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
    ) -> CallEventPage: ...
    def seal_child_input(
        self, scope: ParentScope, call_id: str, dispatch_token: str, after_sequence: int, now: datetime
    ) -> ParentDeliveryState:
        """Serialize a live native child's accepted supplement cursor with its Parent's writes.

        Return REVIEW without closing if newer mail exists, otherwise seal this
        exact dispatch. Inactive attempts return CLOSED. Replays are idempotent.
        """
        ...

    def peek_delivery(
        self,
        scope: ParentScope,
        call_id: str,
        after_sequence: int,
        now: datetime,
        *,
        seen_question_sequences: tuple[int, ...] = (),
    ) -> CallDelivery: ...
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
        """Seal a nested Parent's input and output in the same decision under outer-to-inner locks."""
        ...

    def expire_child_input(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        now: datetime,
        *,
        question_sequence: int,
        after_sequence: int,
    ) -> tuple[bool, CallEventPage]: ...
    def pending_result_offers(
        self, scope: ParentScope, limit: int, now: datetime, *, after_call_id: str | None = None
    ) -> tuple[ResultOffer, ...]: ...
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
    ) -> CallMessage: ...
    def append_child_message(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        message_key: str,
        kind: MessageKind,
        payload: JsonValue,
        now: datetime,
    ) -> CallMessage: ...
    def append_native_progress(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        deltas: tuple[tuple[str, str], ...],
        now: datetime,
    ) -> None:
        """Commit the unseen suffix of an ordered Native event page under the Call's dispatch lock."""
        ...

    def record_started(
        self, scope: ParentScope, call_id: str, dispatch_token: str, execution_ref: str, now: datetime
    ) -> None: ...
    def record_external_started(
        self, scope: ParentScope, call_id: str, dispatch_token: str, invocation_id: str, now: datetime
    ) -> None: ...
    def record_external_state(
        self, scope: ParentScope, call_id: str, dispatch_token: str, invocation_id: str
    ) -> None: ...
    def claim_external_supplement(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        invocation_id: str,
        now: datetime,
        *,
        action_key: str | None = None,
    ) -> CallMessage | None: ...
    def end_external_wait(
        self, scope: ParentScope, call_id: str, dispatch_token: str, reason: str, now: datetime
    ) -> None: ...
    def record_uncertain(
        self,
        scope: ParentScope,
        call_id: str,
        dispatch_token: str,
        reason: str,
        now: datetime,
        *,
        submission_only: bool = False,
    ) -> None: ...
    def finish_call(
        self, scope: ParentScope, call_id: str, dispatch_token: str, terminal: TerminalResult, now: datetime
    ) -> None: ...
    def offer_result(self, scope: ParentScope, call_id: str, now: datetime) -> ResultOffer | None: ...
    def ack_result(
        self, scope: ParentScope, call_id: str, delivery_token: str, checkpoint: str, now: datetime
    ) -> None: ...
    def request_stop(
        self, scope: ParentScope, call_id: str, now: datetime, *, reason: str = "stop_requested"
    ) -> tuple[str, ...]: ...
    def record_cancel_dispatched(
        self, scope: ParentScope, call_id: str, dispatch_token: str, now: datetime
    ) -> None: ...
