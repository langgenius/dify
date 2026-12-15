from collections.abc import Generator

import pytest

from graphon.entities.pause_reason import SchedulingPause
from graphon.runtime.execution import GraphExecution
from services.errors.workflow_service import WorkflowDebugReservationExpiredError
from services.workflow import debug_cancellation
from services.workflow.debug_cancellation import DebugExecutionCancellation
from services.workflow.stream_reservation import WorkflowStreamReservation


def test_deadline_aborts_bound_execution_and_late_renewal_cannot_revive_it(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    monkeypatch.setattr(debug_cancellation, "monotonic", lambda: now)
    lease = DebugExecutionCancellation(deadline=110)
    execution = GraphExecution(workflow_id="workflow")
    execution.start()
    lease.bind(execution)
    assert lease.seconds_until_expiry() == 10
    lease.renew_until(120)
    now = 115
    assert lease.seconds_until_expiry() == 5
    assert not lease.is_cancelled()
    now = 121
    lease.renew_until(200)
    with pytest.raises(WorkflowDebugReservationExpiredError):
        lease.raise_if_cancelled()
    assert execution.aborted
    assert lease.seconds_until_expiry() is None


def test_worker_bound_after_cancel_is_aborted_before_it_runs() -> None:
    lease = DebugExecutionCancellation(deadline=float("inf"))
    lease.cancel()
    execution = GraphExecution(workflow_id="workflow")
    with pytest.raises(WorkflowDebugReservationExpiredError):
        lease.bind(execution)
    assert execution.aborted


@pytest.mark.parametrize("settled", ["paused", "completed", "finished"])
def test_settled_worker_keeps_its_result_when_lease_expires(settled: str, monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    monkeypatch.setattr(debug_cancellation, "monotonic", lambda: now)
    lease = DebugExecutionCancellation(deadline=110)
    execution = GraphExecution(workflow_id="workflow")
    execution.start()
    lease.bind(execution)
    if settled == "paused":
        execution.pause(SchedulingPause(message="pause"))
    elif settled == "completed":
        execution.complete()
    else:
        lease.finish()
    now = 111.0
    assert not lease.is_cancelled()
    assert not execution.aborted
    assert lease.seconds_until_expiry() is None


def test_stream_close_before_first_read_releases_unclaimed_reservation() -> None:
    calls: list[str] = []
    reservation = WorkflowStreamReservation(lambda: calls.append("cancel"))

    def stream() -> Generator[str]:
        calls.append("read")
        yield "event"

    response = reservation.wrap(stream())
    response.close()
    reservation.close()
    assert calls == ["cancel"]
    with pytest.raises(RuntimeError, match="closed"):
        reservation.enqueue(lambda: calls.append("start"))


def test_disconnecting_after_dispatch_closes_transport_without_cancelling_worker() -> None:
    calls: list[str] = []
    reservation = WorkflowStreamReservation(lambda: calls.append("cancel"))

    def start() -> None:
        calls.append("start")

    def stream() -> Generator[str]:
        try:
            reservation.enqueue(start)
            reservation.enqueue(start)
            yield "accepted"
        finally:
            calls.append("close")

    response = reservation.wrap(stream())
    assert next(response) == "accepted"
    response.close()
    assert calls == ["start", "close"]


def test_dispatch_failure_keeps_reservation_owned_by_stream() -> None:
    calls: list[str] = []
    reservation = WorkflowStreamReservation(lambda: calls.append("cancel"))

    def fail_dispatch() -> None:
        raise RuntimeError("broker unavailable")

    def stream() -> Generator[str]:
        reservation.enqueue(fail_dispatch)
        yield "accepted"

    response = reservation.wrap(stream())
    with pytest.raises(RuntimeError, match="broker unavailable"):
        next(response)
    assert calls == ["cancel"]
