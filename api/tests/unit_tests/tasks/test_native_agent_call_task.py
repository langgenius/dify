"""Verify a worker retries the accepted native runner binding rather than submission."""

from dataclasses import dataclass, field

import pytest
from celery.exceptions import Retry

from services.agent_calls.native_execution import NativeBindingPendingError, NativePoll
from tasks import native_agent_call_task


@dataclass
class _Worker:
    starts: list[str] = field(default_factory=list)
    bindings: list[tuple[str, str]] = field(default_factory=list)

    def start(self, call_id: str) -> None:
        self.starts.append(call_id)
        raise NativeBindingPendingError("accepted-execution")

    def bind_started(self, call_id: str, execution_ref: str) -> NativePoll:
        self.bindings.append((call_id, execution_ref))
        return NativePoll(call_id)


@dataclass(frozen=True)
class _Services:
    native_agent_calls: _Worker


def test_accepted_native_run_id_is_kept_in_task_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    worker = _Worker()
    polls: list[NativePoll] = []
    retry_args: list[tuple[str, str]] = []
    task = native_agent_call_task.start_native_agent_call

    def retry(*, args: tuple[str, str], kwargs: dict, exc: NativeBindingPendingError, countdown: int) -> Retry:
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
