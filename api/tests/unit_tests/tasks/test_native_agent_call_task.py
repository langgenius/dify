"""Verify a worker retries the accepted native runner binding rather than submission."""

from dataclasses import dataclass, field

import pytest
from celery.exceptions import Retry

from services.agent_calls.contracts import TargetKind
from services.agent_calls.native_execution import NativeBindingPendingError, NativePoll
from tasks import native_agent_call_task


@dataclass
class _Worker:
    starts: list[str] = field(default_factory=list)
    bindings: list[tuple[str, str]] = field(default_factory=list)
    observed: list[NativePoll] = field(default_factory=list)
    replies: list[NativePoll | None] = field(default_factory=list)
    due_call_ids: tuple[str, ...] = ()

    def due_recovery(self) -> tuple[str, ...]:
        return self.due_call_ids

    def start(self, call_id: str) -> None:
        self.starts.append(call_id)
        raise NativeBindingPendingError("accepted-execution")

    def bind_started(self, call_id: str, execution_ref: str) -> NativePoll:
        self.bindings.append((call_id, execution_ref))
        return NativePoll(call_id)

    def observe(self, poll: NativePoll) -> NativePoll | None:
        self.observed.append(poll)
        return self.replies.pop(0) if self.replies else None


@dataclass(frozen=True)
class _Services:
    native_agent_calls: _Worker | None


def test_accepted_native_run_id_is_kept_in_task_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    worker = _Worker()
    polls: list[NativePoll] = []
    retry_args: list[tuple[str, str]] = []
    task = native_agent_call_task.start_native_agent_call

    def retry(
        *, args: tuple[str, str], kwargs: dict[str, object], exc: NativeBindingPendingError, countdown: int
    ) -> Retry:
        assert kwargs == {}
        assert countdown == 1
        assert exc.execution_ref == args[1]
        retry_args.append(args)
        return Retry()

    monkeypatch.setattr(native_agent_call_task, "application_services", lambda: _Services(worker))
    monkeypatch.setattr(native_agent_call_task, "_schedule_poll", polls.append)
    monkeypatch.setattr(task, "retry", retry)
    with pytest.raises(Retry):
        task.run("call")
    assert retry_args == [("call", "accepted-execution")]
    assert polls == []

    task.run(*retry_args[0])
    assert worker.starts == ["call"]
    assert worker.bindings == [("call", "accepted-execution")]
    assert polls == [NativePoll("call")]


type _TaskArgs = tuple[str] | tuple[str, str, bool]


@dataclass
class _Publisher:
    """Capture the concrete publish port; no broker or recursive task execution is substituted for a worker."""

    messages: list[tuple[_TaskArgs, str, int | None]] = field(default_factory=list)

    def __call__(self, *, args: _TaskArgs, queue: str, countdown: int | None = None) -> None:
        self.messages.append((args, queue, countdown))


@pytest.mark.parametrize("kind", list(TargetKind))
def test_admission_publishes_local_agent_calls_to_conversation_queue(
    monkeypatch: pytest.MonkeyPatch, kind: TargetKind
) -> None:
    publisher = _Publisher()
    monkeypatch.setattr(native_agent_call_task.start_native_agent_call, "apply_async", publisher)

    native_agent_call_task.enqueue_native_call(kind, "durable-call")

    assert publisher.messages == (
        [(("durable-call",), "conversation", None)] if kind in (TargetKind.DIFY, TargetKind.TEMPORARY) else []
    )


def test_each_observation_schedules_one_delayed_poll_and_terminal_schedules_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    next_poll = NativePoll("durable-call", "42-1", stop_sent=True)
    worker = _Worker(replies=[next_poll, None])
    publisher = _Publisher()
    monkeypatch.setattr(native_agent_call_task, "application_services", lambda: _Services(worker))
    monkeypatch.setattr(native_agent_call_task.observe_native_agent_call, "apply_async", publisher)

    native_agent_call_task.observe_native_agent_call.run("durable-call", "0-0", False)

    assert worker.observed == [NativePoll("durable-call")]
    assert publisher.messages == [(("durable-call", "42-1", True), "conversation", 1)]
    # The caller relinquishes its worker slot; only a later delivered task performs another read.
    args = publisher.messages[0][0]
    assert len(args) == 3
    native_agent_call_task.observe_native_agent_call.run(*args)
    assert worker.observed == [NativePoll("durable-call"), next_poll]
    assert len(publisher.messages) == 1


def test_disabled_native_backend_neither_starts_nor_schedules_observation(monkeypatch: pytest.MonkeyPatch) -> None:
    publisher = _Publisher()
    monkeypatch.setattr(native_agent_call_task, "application_services", lambda: _Services(None))
    monkeypatch.setattr(native_agent_call_task.observe_native_agent_call, "apply_async", publisher)

    native_agent_call_task.start_native_agent_call.run("durable-call")
    native_agent_call_task.observe_native_agent_call.run("durable-call", "42-1", True)

    assert publisher.messages == []


def test_broker_failure_after_durable_admission_is_logged_without_escaping(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def unavailable(*, args: tuple[str], queue: str) -> None:
        assert args == ("durable-call",)
        assert queue == "conversation"
        raise ConnectionError("isolated broker is unavailable")

    monkeypatch.setattr(native_agent_call_task.start_native_agent_call, "apply_async", unavailable)

    native_agent_call_task.enqueue_native_call(TargetKind.DIFY, "durable-call")

    assert "Could not enqueue admitted Native Agent Call durable-call" in caplog.text


def test_database_recovery_wakes_due_calls_on_the_native_worker_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    publisher = _Publisher()
    worker = _Worker(due_call_ids=("expired-submit", "lost-observer", "queued"))
    monkeypatch.setattr(native_agent_call_task, "application_services", lambda: _Services(worker))
    monkeypatch.setattr(native_agent_call_task.start_native_agent_call, "apply_async", publisher)

    native_agent_call_task.recover_native_agent_calls.run()

    assert publisher.messages == [((call_id,), "conversation", None) for call_id in worker.due_call_ids]
