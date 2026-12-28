from collections.abc import Callable

import pytest

from core.app.apps.base_app_queue_manager import PublishFrom
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.apps.execution_coordinator import AppExecutionState
from core.app.apps.pipeline.pipeline_queue_manager import PipelineQueueManager
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.entities.queue_entities import (
    AppQueueEvent,
    MessageQueueMessage,
    QueueErrorEvent,
    QueueMessageEndEvent,
    QueuePingEvent,
    QueueStopEvent,
    QueueWorkflowFailedEvent,
    QueueWorkflowPartialSuccessEvent,
    QueueWorkflowSucceededEvent,
    WorkflowQueueMessage,
)
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage

TERMINAL_EVENTS: list[AppQueueEvent] = [
    QueueErrorEvent(error=ValueError("bad")),
    QueueMessageEndEvent(
        llm_result=LLMResult(
            model="test-model", message=AssistantPromptMessage(content=""), usage=LLMUsage.empty_usage()
        )
    ),
    QueueWorkflowSucceededEvent(),
    QueueWorkflowFailedEvent(error="failed", exceptions_count=1),
    QueueWorkflowPartialSuccessEvent(exceptions_count=1),
]


@pytest.fixture
def manager() -> PipelineQueueManager:
    return PipelineQueueManager(task_id="t", user_id="u", invoke_from=InvokeFrom.WEB_APP, app_mode="rag")


def _queued(manager: PipelineQueueManager) -> list[WorkflowQueueMessage | MessageQueueMessage | None]:
    """Drain the queue; ``None`` is the marker that ends the listener."""
    return [manager._q.get_nowait() for _ in range(manager._q.qsize())]


def test_publish_sets_stop_listen_and_raises_on_stopped(
    manager: PipelineQueueManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manager, "_is_stopped", lambda: True)
    event = QueueStopEvent(stopped_by=QueueStopEvent.StopBy.USER_MANUAL)

    with pytest.raises(GenerateTaskStoppedError):
        manager._publish(event, PublishFrom.APPLICATION_MANAGER)

    assert _queued(manager) == [WorkflowQueueMessage(task_id="t", app_mode="rag", event=event), None]
    assert manager.execution_state is AppExecutionState.TERMINAL


@pytest.mark.parametrize("event", TERMINAL_EVENTS, ids=lambda event: event.event.value)
def test_publish_stop_events_trigger_stop_listen(manager: PipelineQueueManager, event: AppQueueEvent) -> None:
    """Given each terminal queue event with a complete payload, stop the listener."""
    manager._publish(event, PublishFrom.TASK_PIPELINE)

    assert _queued(manager) == [WorkflowQueueMessage(task_id="t", app_mode="rag", event=event), None]
    assert manager.execution_state is AppExecutionState.TERMINAL


def test_every_terminal_event_of_one_manager_stops_the_listener(manager: PipelineQueueManager) -> None:
    for event in TERMINAL_EVENTS:
        manager._publish(event, PublishFrom.TASK_PIPELINE)

        assert _queued(manager) == [WorkflowQueueMessage(task_id="t", app_mode="rag", event=event), None]


def test_publish_non_stop_event_no_stop_listen(manager: PipelineQueueManager) -> None:
    event = QueuePingEvent()

    manager._publish(event, PublishFrom.TASK_PIPELINE)

    assert _queued(manager) == [WorkflowQueueMessage(task_id="t", app_mode="rag", event=event)]
    assert manager.execution_state is AppExecutionState.RUNNING


def test_listen_timeout_uses_workflow_max_execution_time(config_overrides: Callable[..., None]) -> None:
    # #39602: pipeline runs follow WORKFLOW_MAX_EXECUTION_TIME.
    config_overrides(WORKFLOW_MAX_EXECUTION_TIME=3600, APP_MAX_EXECUTION_TIME=1200)
    manager = PipelineQueueManager(task_id="t", user_id="u", invoke_from=InvokeFrom.WEB_APP, app_mode="rag")

    assert manager._listen_timeout == 3600
    assert manager._execution_coordinator._timeout_seconds == 3600
