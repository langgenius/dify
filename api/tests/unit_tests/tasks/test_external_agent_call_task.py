"""Verify External Call wakeups and recovery use the general worker and carry only a Call ID."""

from dataclasses import dataclass, field

import pytest

from configs import dify_config
from tasks import external_agent_call_task as task


@dataclass
class _Worker:
    run_ids: list[str] = field(default_factory=list)

    def run_once(self, call_id: str) -> bool:
        self.run_ids.append(call_id)
        return len(self.run_ids) == 1

    def due_recovery(self) -> tuple[str, ...]:
        return ("expired-send", "lost-observer")


@dataclass(frozen=True)
class _Services:
    external_agent_calls: _Worker | None


def test_tasks_wake_due_ids_on_the_conversation_queue_and_delay_observation(monkeypatch: pytest.MonkeyPatch) -> None:
    worker = _Worker()
    publishes: list[tuple[tuple[str], str, int]] = []

    def publish(*, args: tuple[str], queue: str, countdown: int) -> None:
        publishes.append((args, queue, countdown))

    monkeypatch.setattr(task, "application_services", lambda: _Services(worker))
    monkeypatch.setattr(task.execute_external_agent_call, "apply_async", publish)

    queue = "conversation"
    task.recover_external_agent_calls.run()
    assert publishes == [(("expired-send",), queue, 0), (("lost-observer",), queue, 0)]
    task.execute_external_agent_call.run("lost-observer")
    assert worker.run_ids == ["lost-observer"]
    assert publishes[-1] == (("lost-observer",), queue, dify_config.AGENT_CALL_RECOVERY_INTERVAL_SECONDS)

    task.execute_external_agent_call.run(*publishes[-1][0])
    assert worker.run_ids == ["lost-observer", "lost-observer"]
    assert len(publishes) == 3

    monkeypatch.setattr(task, "application_services", lambda: _Services(None))
    task.recover_external_agent_calls.run()
    task.execute_external_agent_call.run("lost-observer")
    assert worker.run_ids == ["lost-observer", "lost-observer"]
    assert len(publishes) == 3


def test_broker_unavailability_does_not_break_durable_recovery(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    attempts: list[tuple[tuple[str], str, int]] = []

    def unavailable(*, args: tuple[str], queue: str, countdown: int) -> None:
        attempts.append((args, queue, countdown))
        raise ConnectionError("isolated broker unavailable")

    monkeypatch.setattr(task.execute_external_agent_call, "apply_async", unavailable)
    task.enqueue_external_call("queued-call")
    assert attempts == [(("queued-call",), "conversation", 0)]
    assert "Could not wake durable External Agent Call queued-call" in caplog.text
