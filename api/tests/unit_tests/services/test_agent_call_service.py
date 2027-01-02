"""Policy and clock boundaries before durable Agent Call claims."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from unittest.mock import Mock, create_autospec
from uuid import UUID

import pytest

from services.agent_calls.contracts import (
    AdmissionDeniedError,
    AdmissionReceipt,
    AdmissionRequest,
    DispatchPermit,
    ParentNotActiveError,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
)
from services.agent_calls.ports import AgentCallPolicy, AgentCallRepository
from services.agent_calls.service import AgentCallService


def _id(value: int) -> str:
    return str(UUID(int=value))


@dataclass
class _Clock:
    now: datetime

    def __call__(self) -> datetime:
        return self.now


@dataclass
class _Boundary:
    service: AgentCallService
    repository: Mock
    policy: Mock
    clock: _Clock
    scope: ParentScope
    request: AdmissionRequest
    receipt: AdmissionReceipt
    queued: QueuedCall
    permit: DispatchPermit


@pytest.fixture
def boundary() -> _Boundary:
    repository = create_autospec(AgentCallRepository, instance=True, spec_set=True)
    policy = create_autospec(AgentCallPolicy, instance=True, spec_set=True)
    clock = _Clock(datetime(2026, 12, 3, 8))
    scope = ParentScope(
        tenant_id=_id(1),
        app_id=_id(2),
        root_run_id=_id(3),
        parent_run_id=_id(3),
        parent_agent_id=_id(4),
        principal_kind=PrincipalKind.ACCOUNT,
        principal_id=_id(5),
        surface=ParentSurface.AGENT_APP,
        conversation_id=_id(6),
    )
    target = Target(TargetKind.DIFY, _id(7))
    request = AdmissionRequest("admission-1", target, {"question": "input"})
    receipt = AdmissionReceipt(_id(8), _id(9))
    queued = QueuedCall(receipt.call_id, target, (), "snapshot-v1")
    permit = DispatchPermit(receipt.call_id, _id(10), target, "snapshot-v1", receipt.context_id)
    repository.find_admission.return_value = None
    repository.admit.return_value = receipt
    repository.continuation_snapshot.return_value = "snapshot-v1"
    repository.inspect_queued.return_value = queued
    repository.claim_dispatch.return_value = permit
    policy.check_admission.return_value = PolicyDecision(True, "snapshot-v1")
    policy.check_dispatch.return_value = PolicyDecision(True, "snapshot-v1")
    return _Boundary(
        AgentCallService(repository, policy, clock=clock),
        repository,
        policy,
        clock,
        scope,
        request,
        receipt,
        queued,
        permit,
    )


def test_admission_replay_returns_original_receipt_without_policy_or_new_claim(boundary: _Boundary) -> None:
    boundary.repository.find_admission.return_value = boundary.receipt

    assert boundary.service.admit(boundary.scope, boundary.request) == boundary.receipt

    boundary.policy.check_admission.assert_not_called()
    boundary.repository.continuation_snapshot.assert_not_called()
    boundary.repository.admit.assert_not_called()


@pytest.mark.parametrize("receipt_path", ["new", "replay", "concurrent_replay"])
def test_admitted_notification_runs_after_every_durable_receipt(boundary: _Boundary, receipt_path: str) -> None:
    notified: list[tuple[TargetKind, str]] = []

    def on_admitted(kind: TargetKind, call_id: str) -> None:
        assert boundary.repository.find_admission.called
        if receipt_path == "new":
            boundary.repository.admit.assert_called_once()
        notified.append((kind, call_id))

    service = AgentCallService(boundary.repository, boundary.policy, clock=boundary.clock, on_admitted=on_admitted)
    if receipt_path == "replay":
        boundary.repository.find_admission.return_value = boundary.receipt
    elif receipt_path == "concurrent_replay":
        boundary.repository.find_admission.side_effect = [None, boundary.receipt]
        boundary.policy.check_admission.return_value = PolicyDecision(False, reason="candidate_removed")

    assert service.admit(boundary.scope, boundary.request) == boundary.receipt
    assert notified == [(boundary.request.target.kind, boundary.receipt.call_id)]


def test_rejected_admission_never_publishes_a_queue_notification(boundary: _Boundary) -> None:
    def on_admitted(kind: TargetKind, call_id: str) -> None:
        pytest.fail(f"Rejected {kind} Call {call_id} was published")

    service = AgentCallService(boundary.repository, boundary.policy, clock=boundary.clock, on_admitted=on_admitted)
    boundary.repository.admit.side_effect = ParentNotActiveError("deadline_elapsed_before_commit")

    with pytest.raises(ParentNotActiveError):
        service.admit(boundary.scope, boundary.request)


def test_admission_denied_by_policy_never_reaches_durable_claim(boundary: _Boundary) -> None:
    boundary.policy.check_admission.return_value = PolicyDecision(False, reason="material_revoked")

    with pytest.raises(AdmissionDeniedError) as error:
        boundary.service.admit(boundary.scope, boundary.request)

    assert error.value.reason == "material_revoked"
    boundary.repository.admit.assert_not_called()


def test_concurrent_original_admission_is_replayed_after_policy_denial(boundary: _Boundary) -> None:
    boundary.repository.find_admission.side_effect = [None, boundary.receipt]
    boundary.policy.check_admission.return_value = PolicyDecision(False, reason="candidate_removed")

    assert boundary.service.admit(boundary.scope, boundary.request) == boundary.receipt

    boundary.repository.admit.assert_not_called()


@pytest.mark.parametrize("snapshot", ["", " ", "x" * 256])
def test_allowed_admission_without_usable_snapshot_does_not_create_call(
    boundary: _Boundary, snapshot: str | None
) -> None:
    boundary.policy.check_admission.return_value = PolicyDecision(True, snapshot)

    with pytest.raises(AdmissionDeniedError) as error:
        boundary.service.admit(boundary.scope, boundary.request)

    assert error.value.reason == "snapshot_unavailable"
    boundary.repository.admit.assert_not_called()


def test_fresh_native_can_preflight_without_binding_a_snapshot(boundary: _Boundary) -> None:
    boundary.policy.check_admission.return_value = PolicyDecision(True)

    assert boundary.service.admit(boundary.scope, boundary.request) == boundary.receipt

    boundary.repository.admit.assert_called_once_with(
        boundary.scope, boundary.request, PolicyDecision(True), boundary.clock.now
    )


def test_temporary_call_still_requires_a_parent_configuration_pin(boundary: _Boundary) -> None:
    boundary.policy.check_admission.return_value = PolicyDecision(True)
    request = replace(boundary.request, target=Target(TargetKind.TEMPORARY, _id(7)))

    with pytest.raises(AdmissionDeniedError, match="snapshot_unavailable"):
        boundary.service.admit(boundary.scope, request)

    boundary.repository.admit.assert_not_called()


def test_continuation_policy_cannot_replace_the_pinned_child_snapshot(boundary: _Boundary) -> None:
    request = replace(boundary.request, previous_call_id=_id(11))
    boundary.policy.check_admission.return_value = PolicyDecision(True, "snapshot-v2")

    with pytest.raises(AdmissionDeniedError) as error:
        boundary.service.admit(boundary.scope, request)

    assert error.value.reason == "snapshot_unavailable"
    boundary.policy.check_admission.assert_called_once_with(boundary.scope, request, "snapshot-v1")
    boundary.repository.admit.assert_not_called()


def test_continuation_reauthorizes_and_retains_the_pinned_snapshot(boundary: _Boundary) -> None:
    request = replace(boundary.request, previous_call_id=_id(11))

    assert boundary.service.admit(boundary.scope, request) == boundary.receipt

    boundary.policy.check_admission.assert_called_once_with(boundary.scope, request, "snapshot-v1")
    decision = boundary.repository.admit.call_args.args[2]
    assert decision.snapshot_id == "snapshot-v1"


def test_dispatch_policy_cannot_substitute_a_new_target_snapshot(boundary: _Boundary) -> None:
    boundary.policy.check_dispatch.return_value = PolicyDecision(True, "snapshot-v2")
    boundary.repository.claim_dispatch.return_value = None

    assert boundary.service.dispatch(boundary.scope, boundary.receipt.call_id) is None

    decision = boundary.repository.claim_dispatch.call_args.args[2]
    assert decision == PolicyDecision(False, reason="snapshot_unavailable")


def test_dispatch_reauthorizes_the_pinned_snapshot_before_claim(boundary: _Boundary) -> None:
    assert boundary.service.dispatch(boundary.scope, boundary.receipt.call_id) == boundary.permit

    boundary.policy.check_dispatch.assert_called_once_with(boundary.scope, boundary.queued)
    decision = boundary.repository.claim_dispatch.call_args.args[2]
    assert decision == PolicyDecision(True, "snapshot-v1")


def test_policy_read_crossing_deadline_passes_fresh_time_to_admission_claim(boundary: _Boundary) -> None:
    deadline = boundary.clock.now + timedelta(seconds=1)

    def check_policy(*_: object) -> PolicyDecision:
        boundary.clock.now = deadline + timedelta(microseconds=1)
        return PolicyDecision(True, "snapshot-v1")

    def reject_elapsed_claim(
        _scope: ParentScope, _request: AdmissionRequest, _decision: PolicyDecision, now: datetime
    ) -> AdmissionReceipt:
        if now >= deadline:
            raise ParentNotActiveError
        return boundary.receipt

    boundary.policy.check_admission.side_effect = check_policy
    boundary.repository.admit.side_effect = reject_elapsed_claim

    with pytest.raises(ParentNotActiveError):
        boundary.service.admit(boundary.scope, boundary.request)

    assert boundary.repository.admit.call_args.args[3] == boundary.clock.now


def test_policy_read_crossing_deadline_passes_fresh_time_to_dispatch_claim(boundary: _Boundary) -> None:
    deadline = boundary.clock.now + timedelta(seconds=1)

    def check_policy(*_: object) -> PolicyDecision:
        boundary.clock.now = deadline + timedelta(microseconds=1)
        return PolicyDecision(True, "snapshot-v1")

    def reject_elapsed_claim(
        _scope: ParentScope, _queued: QueuedCall, _decision: PolicyDecision, now: datetime
    ) -> DispatchPermit:
        if now >= deadline:
            raise ParentNotActiveError
        return boundary.permit

    boundary.policy.check_dispatch.side_effect = check_policy
    boundary.repository.claim_dispatch.side_effect = reject_elapsed_claim

    with pytest.raises(ParentNotActiveError):
        boundary.service.dispatch(boundary.scope, boundary.receipt.call_id)

    assert boundary.repository.claim_dispatch.call_args.args[3] == boundary.clock.now


def test_admission_policy_failure_leaves_no_durable_claim(boundary: _Boundary) -> None:
    boundary.policy.check_admission.side_effect = RuntimeError("policy unavailable")

    with pytest.raises(RuntimeError, match="policy unavailable"):
        boundary.service.admit(boundary.scope, boundary.request)

    boundary.repository.admit.assert_not_called()


def test_dispatch_policy_failure_leaves_no_dispatch_claim(boundary: _Boundary) -> None:
    boundary.policy.check_dispatch.side_effect = RuntimeError("policy unavailable")

    with pytest.raises(RuntimeError, match="policy unavailable"):
        boundary.service.dispatch(boundary.scope, boundary.receipt.call_id)

    boundary.repository.claim_dispatch.assert_not_called()
