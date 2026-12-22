"""Persistent matching delivery, cursor channels and output contracts using real transactions."""

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa
from pydantic import JsonValue
from sqlalchemy.orm import Session, sessionmaker

from models.agent_call import AgentCall, AgentCallContext, AgentCallMessage, AgentCallParentRun
from models.base import TypeBase
from models.external_agent import ExternalAgentInvocation
from models.workflow import WorkflowRun
from repositories.agent_calls import SqlAlchemyAgentCallRepository
from services.agent_calls.contracts import (
    AdmissionReceipt,
    AdmissionRequest,
    CallDelivery,
    CallNotFoundError,
    CallStatus,
    DeliveryKind,
    DispatchPermit,
    IdempotencyConflictError,
    InvalidAgentCallError,
    InvalidCallStateError,
    MessageKind,
    OutputFormat,
    ParentDeliveryState,
    ParentNotActiveError,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
    TerminalResult,
)
from services.agent_calls.service import AgentCallService

_NOW = datetime(2026, 12, 4)
_TABLES = (AgentCallParentRun, AgentCallContext, AgentCall, AgentCallMessage)


def _id() -> str:
    return str(uuid4())


@dataclass
class _Clock:
    now: datetime = _NOW

    def __call__(self) -> datetime:
        return self.now


@dataclass
class _Policy:
    snapshot: str = field(default_factory=_id)

    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        _ = scope, request
        return PolicyDecision(True, pinned_snapshot_id or self.snapshot)

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        _ = scope
        return PolicyDecision(True, queued.pinned_snapshot_id or self.snapshot)


@dataclass(frozen=True)
class _Running:
    request: AdmissionRequest
    receipt: AdmissionReceipt
    permit: DispatchPermit


@dataclass(frozen=True)
class _Delivery:
    sessions: sessionmaker[Session]
    repository: SqlAlchemyAgentCallRepository
    service: AgentCallService
    clock: _Clock
    scope: ParentScope
    deadline: datetime

    def running(self, kind: TargetKind = TargetKind.DIFY, output_format: OutputFormat | None = None) -> _Running:
        request = AdmissionRequest(_id(), Target(kind, _id()), {"input": "Original"}, output_format=output_format)
        receipt = self.service.admit(self.scope, request)
        permit = self.service.dispatch(self.scope, receipt.call_id)
        assert permit is not None
        if kind == TargetKind.EXTERNAL:
            with self.sessions.begin() as session:
                session.add(
                    ExternalAgentInvocation(
                        id=receipt.call_id,
                        tenant_id=self.scope.tenant_id,
                        agent_id=request.target.id,
                        initiator_id=self.scope.principal_id,
                        app_id=self.scope.app_id,
                        origin="agent_call",
                        request_key=receipt.call_id,
                        execution_key=receipt.call_id,
                        binding_epoch=receipt.context_id,
                        connection_revision_id=permit.snapshot_id,
                        remote_state="working",
                        runtime_snapshot={"scope": {"actor_role": self.scope.principal_kind.value}},
                    )
                )
            self.service.record_external_started(self.scope, receipt.call_id, permit.dispatch_token, receipt.call_id)
        else:
            self.service.record_started(self.scope, receipt.call_id, permit.dispatch_token, _id())
        return _Running(request, receipt, permit)

    def question(self, running: _Running, key: str = "question") -> None:
        self.service.append_child_message(
            self.scope,
            running.receipt.call_id,
            running.permit.dispatch_token,
            key,
            MessageKind.NEEDS_INPUT,
            {"question": "Which date?", "artifacts": [{"name": "partial result"}]},
        )


@pytest.fixture(params=list(ParentSurface))
def delivery(request: pytest.FixtureRequest) -> Iterator[_Delivery]:
    surface = ParentSurface(request.param)
    engine = sa.create_engine("sqlite://")
    TypeBase.metadata.create_all(
        engine,
        tables=[
            TypeBase.metadata.tables[model.__tablename__] for model in (*_TABLES, ExternalAgentInvocation, WorkflowRun)
        ],
    )
    sessions = sessionmaker(engine, expire_on_commit=False)
    clock, run = _Clock(), _id()
    repository = SqlAlchemyAgentCallRepository(sessions, clock=clock)
    service = AgentCallService(repository, _Policy(), clock=clock)
    scope = ParentScope(
        tenant_id=_id(),
        app_id=_id(),
        root_run_id=run if surface == ParentSurface.AGENT_APP else _id(),
        parent_run_id=run,
        parent_agent_id=_id(),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=_id(),
        surface=surface,
        conversation_id=_id() if surface == ParentSurface.AGENT_APP else None,
        workflow_run_id=_id() if surface == ParentSurface.WORKFLOW else None,
        parent_node_execution_id=_id() if surface == ParentSurface.WORKFLOW else None,
    )
    deadline = _NOW + timedelta(minutes=10)
    service.register_parent(ParentRegistration(scope, deadline))
    try:
        yield _Delivery(sessions, repository, service, clock, scope, deadline)
    finally:
        engine.dispose()


@pytest.mark.parametrize("kind", [TargetKind.DIFY, TargetKind.EXTERNAL])
def test_wait_matches_only_actionable_requests_from_the_selected_call(delivery: _Delivery, kind: TargetKind) -> None:
    a, b = delivery.running(kind), delivery.running(kind)
    delivery.question(b)
    delivery.service.append_child_message(
        delivery.scope,
        a.receipt.call_id,
        a.permit.dispatch_token,
        "progress",
        MessageKind.PROGRESS,
        {"question": "Progress is not an actionable request"},
    )
    assert delivery.service.peek_delivery(delivery.scope, a.receipt.call_id).kind == DeliveryKind.PENDING
    delivery.service.finish_call(
        delivery.scope,
        b.receipt.call_id,
        b.permit.dispatch_token,
        TerminalResult("b-done", CallStatus.SUCCEEDED, "B output"),
    )
    assert delivery.service.peek_delivery(delivery.scope, a.receipt.call_id).kind == DeliveryKind.PENDING
    delivery.question(a)
    action = delivery.service.peek_delivery(delivery.scope, a.receipt.call_id)
    assert action.kind == DeliveryKind.ACTIONABLE
    assert action.offer is None
    assert action.message is not None
    assert action.message.payload == {"question": "Which date?", "artifacts": [{"name": "partial result"}]}
    assert action.message.sequence == action.sequence
    assert (
        delivery.service.peek_delivery(delivery.scope, a.receipt.call_id, action.sequence).kind == DeliveryKind.PENDING
    )
    assert delivery.service.get_call(delivery.scope, a.receipt.call_id).status == CallStatus.RUNNING


@pytest.mark.parametrize("kind", [TargetKind.DIFY, TargetKind.EXTERNAL])
# spec: agent-v2-conversation-runtime/return-an-already-delivered-question-without-waiting
def test_new_question_and_independent_terminal_take_precedence_over_seen_question(
    delivery: _Delivery, kind: TargetKind
) -> None:
    scope, calls = delivery.scope, delivery.service
    child = delivery.running(kind)
    cid, token = child.receipt.call_id, child.permit.dispatch_token
    delivery.question(child)
    calls.parent_delivery(scope, seen_questions=((cid, 1),))

    def wait() -> CallDelivery:
        return calls.peek_delivery(scope, cid, after_sequence=1, seen_question_sequences=(1,))

    seen = wait()
    assert seen.kind == DeliveryKind.ALREADY_IN_CONTEXT
    assert seen.message is None
    assert seen.offer is None
    assert not seen.consumed
    assert calls.peek_delivery(scope, cid, 1, seen_question_sequences=(2,)).kind == DeliveryKind.PENDING
    delivery.question(child, "new")
    update = wait()
    assert update.kind == DeliveryKind.ACTIONABLE
    assert update.sequence == 2
    calls.finish_call(scope, cid, token, TerminalResult("done", CallStatus.SUCCEEDED, "ready"))
    terminal = wait()
    assert terminal.kind == DeliveryKind.TERMINAL
    assert terminal.offer is not None
    assert wait().offer == terminal.offer
    calls.ack_result(scope, cid, terminal.offer.delivery_token, "checkpoint")
    assert wait().consumed


@pytest.mark.parametrize("boundary", ["unavailable", "stop", "expire", "closed"])
# spec: agent-v2-conversation-runtime/return-an-already-delivered-question-without-waiting
def test_seen_question_wait_rechecks_the_child_before_returning_a_hint(delivery: _Delivery, boundary: str) -> None:
    scope, calls = delivery.scope, delivery.service
    child = delivery.running()
    cid, token = child.receipt.call_id, child.permit.dispatch_token
    delivery.question(child)
    calls.parent_delivery(scope, seen_questions=((cid, 1),))
    if boundary == "unavailable":
        calls.append_supplement(scope, cid, "decline", "Unavailable", question_sequence=1, unavailable=True)
    elif boundary == "stop":
        calls.request_stop(scope, cid)
    elif boundary == "expire":
        expired, _ = calls.expire_child_input(scope, cid, token, question_sequence=1, after_sequence=0)
        assert expired
    else:
        calls.close_parent(scope)
    result = calls.peek_delivery(scope, cid, after_sequence=1, seen_question_sequences=(1,))
    assert result.kind == (DeliveryKind.CLOSED if boundary == "closed" else DeliveryKind.PENDING)


@pytest.mark.parametrize("kind", [TargetKind.DIFY, TargetKind.EXTERNAL])
def test_terminal_wins_over_buffered_action_and_is_independently_reserved(
    delivery: _Delivery, kind: TargetKind
) -> None:
    running = delivery.running(kind)
    delivery.question(running)
    terminal = TerminalResult("done", CallStatus.SUCCEEDED, {"result": "kept"})
    delivery.service.finish_call(delivery.scope, running.receipt.call_id, running.permit.dispatch_token, terminal)
    observed = delivery.service.peek_delivery(delivery.scope, running.receipt.call_id)
    assert observed.kind == DeliveryKind.TERMINAL
    assert observed.message is None
    assert observed.offer is not None
    assert observed.offer.result == terminal
    assert not observed.consumed
    assert delivery.service.pending_result_offers(delivery.scope) == (observed.offer,)
    assert delivery.service.peek_delivery(delivery.scope, running.receipt.call_id, 1000).offer == observed.offer
    assert [
        message.kind for message in delivery.service.read_events(delivery.scope, running.receipt.call_id).items
    ] == [MessageKind.NEEDS_INPUT]


def test_parent_close_or_deadline_suppresses_undelivered_actions_and_terminals(delivery: _Delivery) -> None:
    running = delivery.running()
    delivery.question(running)
    delivery.clock.now = delivery.deadline
    assert delivery.service.peek_delivery(delivery.scope, running.receipt.call_id).kind == DeliveryKind.CLOSED
    delivery.service.close_parent(delivery.scope)
    delivery.service.finish_call(
        delivery.scope,
        running.receipt.call_id,
        running.permit.dispatch_token,
        TerminalResult("late", CallStatus.SUCCEEDED, "Retained history"),
    )
    assert delivery.service.peek_delivery(delivery.scope, running.receipt.call_id).kind == DeliveryKind.CLOSED
    assert delivery.service.pending_result_offers(delivery.scope) == ()
    view = delivery.service.get_call(delivery.scope, running.receipt.call_id)
    assert view.output_data == "Retained history"
    assert view.delivery_offered_at is None
    assert delivery.service.read_events(delivery.scope, running.receipt.call_id).items


def test_invalid_or_no_longer_feedable_questions_stay_history_only(delivery: _Delivery) -> None:
    running = delivery.running()
    delivery.service.append_child_message(
        delivery.scope,
        running.receipt.call_id,
        running.permit.dispatch_token,
        "bad-question",
        MessageKind.NEEDS_INPUT,
        {"question": " "},
    )
    assert delivery.service.peek_delivery(delivery.scope, running.receipt.call_id).kind == DeliveryKind.PENDING
    delivery.question(running)
    delivery.service.request_stop(delivery.scope, running.receipt.call_id)
    assert delivery.service.peek_delivery(delivery.scope, running.receipt.call_id).kind == DeliveryKind.PENDING
    assert len(delivery.service.read_events(delivery.scope, running.receipt.call_id).items) == 2


def test_cursor_history_and_child_material_delivery_preserve_original_input_and_order(delivery: _Delivery) -> None:
    running = delivery.running()
    delivery.service.append_child_message(
        delivery.scope,
        running.receipt.call_id,
        running.permit.dispatch_token,
        "progress",
        MessageKind.PROGRESS,
        "progress",
    )
    first = delivery.service.append_supplement(delivery.scope, running.receipt.call_id, "one", {"material": 1})
    second = delivery.service.append_supplement(delivery.scope, running.receipt.call_id, "two", {"material": 2})
    page = delivery.service.read_events(delivery.scope, running.receipt.call_id, limit=1)
    assert page.has_more
    assert page.next_sequence == 1
    assert len(page.items) == 1
    assert page.items[0].kind == MessageKind.PROGRESS
    feed = delivery.service.read_supplements(
        delivery.scope, running.receipt.call_id, running.permit.dispatch_token, limit=1
    )
    assert feed.items == (first,)
    assert feed.has_more
    next_page = delivery.service.read_supplements(
        delivery.scope, running.receipt.call_id, running.permit.dispatch_token, feed.next_sequence
    )
    assert next_page.items == (second,)
    assert not next_page.has_more
    assert delivery.service.get_call(delivery.scope, running.receipt.call_id).input_data == running.request.input_data
    with pytest.raises(InvalidCallStateError, match="dispatch_claim_lost"):
        delivery.service.read_supplements(delivery.scope, running.receipt.call_id, _id())
    delivery.service.finish_call(
        delivery.scope,
        running.receipt.call_id,
        running.permit.dispatch_token,
        TerminalResult("done", CallStatus.SUCCEEDED),
    )
    closed = delivery.service.read_supplements(delivery.scope, running.receipt.call_id, running.permit.dispatch_token)
    assert closed.closed
    assert closed.items == ()
    assert len(delivery.service.read_events(delivery.scope, running.receipt.call_id).items) == 3


def test_wait_and_auto_reuse_unacknowledged_token_without_claiming_consumption(delivery: _Delivery) -> None:
    running = delivery.running()
    delivery.service.finish_call(
        delivery.scope,
        running.receipt.call_id,
        running.permit.dispatch_token,
        TerminalResult("done", CallStatus.SUCCEEDED, "output"),
    )
    first = delivery.service.offer_result(delivery.scope, running.receipt.call_id)
    assert first is not None
    assert delivery.service.offer_result(delivery.scope, running.receipt.call_id) is None
    assert delivery.service.peek_delivery(delivery.scope, running.receipt.call_id).offer == first
    assert delivery.service.pending_result_offers(delivery.scope) == (first,)
    restarted = AgentCallService(
        SqlAlchemyAgentCallRepository(delivery.sessions, clock=delivery.clock), _Policy(), clock=delivery.clock
    )
    assert restarted.peek_delivery(delivery.scope, running.receipt.call_id).offer == first
    assert restarted.get_call(delivery.scope, running.receipt.call_id).delivery_consumed_at is None
    delivery.service.ack_result(delivery.scope, running.receipt.call_id, first.delivery_token, "durable-checkpoint")
    consumed = delivery.service.peek_delivery(delivery.scope, running.receipt.call_id)
    assert consumed.kind == DeliveryKind.TERMINAL
    assert consumed.consumed
    assert consumed.offer is None
    assert delivery.service.pending_result_offers(delivery.scope) == ()
    delivery.service.close_parent(delivery.scope)
    delivery.service.ack_result(delivery.scope, running.receipt.call_id, first.delivery_token, "durable-checkpoint")
    with pytest.raises(IdempotencyConflictError):
        delivery.service.ack_result(delivery.scope, running.receipt.call_id, first.delivery_token, "another-checkpoint")


def test_other_parent_and_same_root_branch_cannot_poll_or_reserve(delivery: _Delivery) -> None:
    running = delivery.running()
    delivery.service.finish_call(
        delivery.scope,
        running.receipt.call_id,
        running.permit.dispatch_token,
        TerminalResult("done", CallStatus.SUCCEEDED, "private output"),
    )
    sibling = replace(delivery.scope, parent_run_id=_id())
    delivery.service.register_parent(ParentRegistration(sibling, delivery.deadline))
    for owner in (sibling, replace(delivery.scope, tenant_id=_id())):
        with pytest.raises(CallNotFoundError):
            delivery.service.peek_delivery(owner, running.receipt.call_id)
        with pytest.raises(CallNotFoundError):
            delivery.service.read_events(owner, running.receipt.call_id)
        with pytest.raises(CallNotFoundError):
            delivery.service.read_supplements(owner, running.receipt.call_id, running.permit.dispatch_token)
    assert delivery.service.pending_result_offers(sibling) == ()
    assert delivery.service.get_call(delivery.scope, running.receipt.call_id).delivery_offered_at is None


@pytest.mark.parametrize(
    ("format", "value", "valid"),
    [
        (OutputFormat.TEXT, "", True),
        (OutputFormat.TEXT, {}, False),
        (OutputFormat.JSON_OBJECT, {"artifacts": [{"name": "kept"}]}, True),
        (OutputFormat.JSON_OBJECT, "{}", False),
        (OutputFormat.JSON_ARRAY, [], True),
        (OutputFormat.JSON_ARRAY, "[]", False),
        (OutputFormat.NUMBER, 1.5, True),
        (OutputFormat.NUMBER, True, False),
        (OutputFormat.BOOLEAN, False, True),
        (OutputFormat.BOOLEAN, 0, False),
    ],
)
def test_output_contract_checks_representation_and_retains_raw_terminal_replay(
    delivery: _Delivery, format: OutputFormat, value: JsonValue, valid: bool
) -> None:
    running = delivery.running(output_format=format)
    delivery.service.append_child_message(
        delivery.scope,
        running.receipt.call_id,
        running.permit.dispatch_token,
        "artifact",
        MessageKind.PROGRESS,
        {"artifact": "kept history"},
    )
    terminal = TerminalResult("provider-terminal", CallStatus.SUCCEEDED, value)
    delivery.service.finish_call(delivery.scope, running.receipt.call_id, running.permit.dispatch_token, terminal)
    delivery.service.finish_call(delivery.scope, running.receipt.call_id, running.permit.dispatch_token, terminal)
    view = delivery.service.get_call(delivery.scope, running.receipt.call_id)
    assert view.output_format == format
    assert view.status == (CallStatus.SUCCEEDED if valid else CallStatus.FAILED)
    assert view.terminal_reason == (None if valid else "output_format_invalid")
    assert view.output_data == value
    assert len(delivery.service.read_events(delivery.scope, running.receipt.call_id).items) == 1
    with pytest.raises(IdempotencyConflictError):
        delivery.service.admit(delivery.scope, replace(running.request, output_format=None))


def test_terminal_partial_history_is_bounded_and_late_progress_does_not_change_the_offer(delivery: _Delivery) -> None:
    service, scope = delivery.service, delivery.scope
    failed, succeeded = delivery.running(), delivery.running()
    failed_id, token = failed.receipt.call_id, failed.permit.dispatch_token
    for index in range(24):
        service.append_child_message(scope, failed_id, token, f"progress-{index}", MessageKind.PROGRESS, {"n": index})
    delivery.question(failed)
    service.append_supplement(scope, failed_id, "supplement", "private parent input")
    terminal = TerminalResult("failed", CallStatus.FAILED, reason="failed_with_partial_output")
    service.finish_call(scope, failed_id, token, terminal)
    service.finish_call(
        scope,
        succeeded.receipt.call_id,
        succeeded.permit.dispatch_token,
        TerminalResult("success", CallStatus.SUCCEEDED, "other branch"),
    )
    read = service.peek_delivery(scope, failed_id)
    assert read.offer is not None
    assert [message.payload for message in read.offer.partial_events] == [{"n": index} for index in range(4, 24)]
    service.append_child_message(scope, failed_id, token, "arrived-after-failure", MessageKind.PROGRESS, "late")
    replay = service.peek_delivery(scope, failed_id)
    assert replay.offer == read.offer
    offered = {offer.call_id: offer for offer in service.pending_result_offers(scope)}
    assert offered[failed_id] == read.offer
    assert offered[succeeded.receipt.call_id].partial_events == ()
    assert service.list_messages(scope, failed_id)[-1].payload == "late"


@pytest.mark.parametrize("kind", [TargetKind.DIFY, TargetKind.EXTERNAL])
# spec: agent-v2-conversation-runtime/deliver-a-question-on-the-next-model-request
def test_pending_questions_share_wait_identity_and_leave_the_terminal_independent(
    delivery: _Delivery, kind: TargetKind
) -> None:
    scope, calls = delivery.scope, delivery.service
    x = delivery.running(kind)
    cid = x.receipt.call_id
    delivery.question(x)
    first = calls.parent_delivery(scope)
    assert first.has_calls
    assert first.state == ParentDeliveryState.READY
    assert first.questions == (calls.peek_delivery(scope, cid),)
    assert first.questions[0].kind == DeliveryKind.ACTIONABLE
    assert calls.parent_delivery(scope) == first
    assert calls.parent_delivery(scope, finalize=True).state == ParentDeliveryState.REVIEW
    # A different tool can supply material before the Parent's model has seen this question.
    material = calls.append_supplement(scope, cid, "material", "Stock on hand", proactive=True)
    assert material.question_sequence is None
    assert calls.parent_delivery(scope) == first
    seen = ((cid, 1),)
    assert not calls.parent_delivery(scope, seen_questions=seen).questions
    assert calls.peek_delivery(scope, cid).kind == DeliveryKind.PENDING
    restarted = AgentCallService(
        SqlAlchemyAgentCallRepository(delivery.sessions, clock=delivery.clock), _Policy(), clock=delivery.clock
    )
    assert not restarted.parent_delivery(scope).questions
    answer = calls.append_supplement(scope, cid, "answer", "B-120", question_sequence=1)
    assert answer.question_sequence == 1
    assert calls.append_supplement(scope, cid, "answer", "B-120", question_sequence=1) == answer
    with pytest.raises(InvalidCallStateError, match="question_unavailable"):
        calls.append_supplement(scope, cid, "other-answer", "A-100", question_sequence=1)
    delivery.question(x, "followup")
    assert calls.parent_delivery(scope, seen_questions=seen).questions[0].sequence == 4
    assert calls.parent_delivery(scope, finalize=True, seen_questions=seen).state == ParentDeliveryState.REVIEW
    calls.finish_call(scope, cid, x.permit.dispatch_token, TerminalResult("done", CallStatus.SUCCEEDED, "Final"))
    terminal = calls.parent_delivery(scope)
    assert not terminal.questions
    assert len(terminal.offers) == 1
    assert calls.parent_delivery(scope, finalize=True).state == ParentDeliveryState.SEALED
    calls.ack_result(scope, cid, terminal.offers[0].delivery_token, "checkpoint")
    assert calls.get_call(scope, cid).delivery_consumed_at is not None
    assert calls.parent_delivery(scope).state == ParentDeliveryState.CLOSED


# spec: agent-v2-conversation-runtime/keep-late-questions-in-history
def test_seal_and_question_are_ordered_by_parent_ownership(delivery: _Delivery) -> None:
    scope, calls = delivery.scope, delivery.service
    child = delivery.running()
    other = delivery.running()
    delivery.question(child)
    seen = ((child.receipt.call_id, 1),)
    with pytest.raises(CallNotFoundError):
        calls.parent_delivery(scope, finalize=True, seen_questions=(*seen, (other.receipt.call_id, 1)))
    assert calls.parent_delivery(scope, finalize=True).state == ParentDeliveryState.REVIEW
    assert calls.parent_delivery(scope, finalize=True, seen_questions=seen).state == ParentDeliveryState.SEALED
    # Simulate loss of the initial seal response and a racing second child request before checkpoint.
    delivery.question(other)
    assert calls.parent_delivery(scope, finalize=True, seen_questions=seen).state == ParentDeliveryState.SEALED
    assert calls.parent_delivery(scope).state == ParentDeliveryState.CLOSED
    assert calls.peek_delivery(scope, other.receipt.call_id).kind == DeliveryKind.CLOSED
    assert calls.read_events(scope, other.receipt.call_id).items[0].kind == MessageKind.NEEDS_INPUT
    with pytest.raises(ParentNotActiveError):
        calls.append_supplement(scope, other.receipt.call_id, "late", "B-120")
    with pytest.raises(ParentNotActiveError):
        delivery.running()
    calls.close_parent(scope)
    assert calls.get_call(scope, other.receipt.call_id).stop_requested_at is not None


# spec: agent-v2-conversation-runtime/review-unseen-questions-before-submitting
def test_gap_during_final_request_requires_a_review_without_stale_answer(delivery: _Delivery) -> None:
    scope, calls = delivery.scope, delivery.service
    child = delivery.running()
    cid, token = child.receipt.call_id, child.permit.dispatch_token
    delivery.question(child)
    expired, page = calls.expire_child_input(scope, cid, token, question_sequence=1, after_sequence=0)
    assert expired
    assert not page.items
    assert calls.peek_delivery(scope, cid).kind == DeliveryKind.PENDING
    pending = calls.parent_delivery(scope)
    assert pending.questions[0].message is not None
    payload = pending.questions[0].message.payload
    assert isinstance(payload, dict)
    assert payload["reply_available"] is False
    assert calls.parent_delivery(scope, finalize=True).state == ParentDeliveryState.SETTLING
    calls.finish_call(scope, cid, token, TerminalResult("missing", CallStatus.SUCCEEDED, "Missing batch"))
    assert calls.parent_delivery(scope, finalize=True).state == ParentDeliveryState.REVIEW
    gap = calls.parent_delivery(scope)
    assert not gap.questions
    assert gap.offers[0].result.output_data == "Missing batch"
    # Losing the pending response must leave the gap recoverable with its original receipt.
    assert calls.parent_delivery(scope, finalize=True).state == ParentDeliveryState.REVIEW
    assert calls.parent_delivery(scope, finalize=True, seen_results=((cid, _id()),)).state == ParentDeliveryState.REVIEW
    assert calls.parent_delivery(scope).offers == gap.offers
    receipt = ((cid, gap.offers[0].delivery_token),)
    assert calls.parent_delivery(scope, finalize=True, seen_results=receipt).state == ParentDeliveryState.SEALED
    assert calls.get_call(scope, cid).delivery_consumed_at is None


@pytest.mark.parametrize("unavailable", [True, False])
def test_child_with_no_answer_gets_one_bounded_settlement_window(delivery: _Delivery, unavailable: bool) -> None:
    scope, calls = delivery.scope, delivery.service
    child = delivery.running()
    cid, token = child.receipt.call_id, child.permit.dispatch_token
    delivery.question(child)
    with pytest.raises(InvalidAgentCallError, match="empty_supplement"):
        calls.append_supplement(scope, cid, "empty", "   ", question_sequence=1)
    if unavailable:
        calls.append_supplement(scope, cid, "refusal", "Only the user knows", question_sequence=1, unavailable=True)
    else:
        calls.expire_child_input(scope, cid, token, question_sequence=1, after_sequence=0)
    seen = ((cid, 1),)
    assert calls.parent_delivery(scope, seen_questions=seen, finalize=True).state == ParentDeliveryState.SETTLING
    delivery.clock.now += timedelta(seconds=3)
    if unavailable:
        calls.append_supplement(scope, cid, "refusal", "Only the user knows", question_sequence=1, unavailable=True)
    else:
        calls.expire_child_input(scope, cid, token, question_sequence=1, after_sequence=0)
    assert calls.parent_delivery(scope, seen_questions=seen, finalize=True).state == ParentDeliveryState.SETTLING
    delivery.clock.now += timedelta(seconds=3)
    assert calls.parent_delivery(scope, seen_questions=seen, finalize=True).state == ParentDeliveryState.SEALED


def test_unseen_questions_paginate_and_foreign_receipts_never_confirm_them(delivery: _Delivery) -> None:
    scope, calls = delivery.scope, delivery.service
    child = delivery.running()
    for i in range(102):
        delivery.question(child, f"question-{i}")
    head = calls.parent_delivery(scope)
    assert len(head.questions) == 100
    assert head.next_question_id
    assert [event.sequence for event in head.questions] == list(range(1, 101))
    tail = calls.parent_delivery(scope, after_question_id=head.next_question_id)
    assert [event.sequence for event in tail.questions] == [101, 102]
    assert tail.next_question_id is None
    other = replace(scope, parent_run_id=_id(), root_run_id=_id())
    calls.register_parent(ParentRegistration(other, delivery.deadline))
    with pytest.raises(CallNotFoundError):
        calls.parent_delivery(other, after_question_id=head.next_question_id)
    with pytest.raises(CallNotFoundError):
        calls.parent_delivery(other, seen_questions=((child.receipt.call_id, 1),))
    assert calls.parent_delivery(scope).questions == head.questions
    with pytest.raises(InvalidCallStateError, match="question_sequence_required"):
        calls.append_supplement(scope, child.receipt.call_id, "reply", "ambiguous")
    calls.append_supplement(scope, child.receipt.call_id, "reply", "targeted", question_sequence=101)
    assert [
        event.sequence for event in calls.parent_delivery(scope, after_question_id=head.next_question_id).questions
    ] == [102]


# spec: agent-v2-conversation-runtime/review-supplements-before-finishing-a-child
def test_nested_parent_seals_both_directions_or_neither(delivery: _Delivery) -> None:
    """Two incoming updates to a nested run can win before its joint submission decision."""
    calls, outer = delivery.service, delivery.scope
    first = delivery.running()
    cid = first.receipt.call_id
    run_id = calls.get_call(outer, cid).execution_ref
    assert run_id
    assert first.receipt.context_id
    nested = ParentScope(
        outer.tenant_id,
        _id(),
        outer.root_run_id,
        run_id,
        first.request.target.id,
        outer.principal_kind,
        outer.principal_id,
        ParentSurface.AGENT_APP,
        conversation_id=first.receipt.context_id,
        parent_call_id=cid,
    )
    calls.register_parent(ParentRegistration(nested, delivery.deadline))
    calls.append_supplement(outer, cid, "one", "multiply by 2")
    assert calls.parent_delivery(nested, finalize=True).state == ParentDeliveryState.REVIEW
    assert calls.parent_delivery(nested).state == ParentDeliveryState.READY
    calls.append_supplement(outer, cid, "two", "add 5")
    assert calls.parent_delivery(nested, finalize=True, child_after_sequence=1).state == ParentDeliveryState.REVIEW
    assert not calls.read_events(outer, cid).closed
    assert calls.parent_delivery(nested, finalize=True, child_after_sequence=2).state == ParentDeliveryState.SEALED
    assert calls.parent_delivery(nested).state == ParentDeliveryState.CLOSED
    with pytest.raises(InvalidCallStateError, match="call_no_longer_active"):
        calls.append_supplement(outer, cid, "three", "late")
    # A normal input seal has no unanswered question to hold up its own Parent.
    assert calls.parent_delivery(outer, finalize=True).state == ParentDeliveryState.SEALED
