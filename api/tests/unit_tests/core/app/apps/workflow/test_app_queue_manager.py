from __future__ import annotations

from collections.abc import Callable
from unittest.mock import patch

from core.app.apps.base_app_queue_manager import PublishFrom
from core.app.apps.execution_coordinator import AppExecutionState
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.entities.queue_entities import (
    QueuePingEvent,
    QueueStopEvent,
    QueueWorkflowPausedEvent,
)
from tests.helpers.app_queue_manager import WorkflowAppQueueManager


class TestWorkflowAppQueueManager:
    def test_listener_close_does_not_abort_unfinished_execution(self) -> None:
        with (
            patch("core.app.apps.base_app_queue_manager.redis_client") as queue_redis,
            patch("core.app.apps.execution_coordinator.redis_client") as execution_redis,
        ):
            queue_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="task",
                user_id="user",
                invoke_from=InvokeFrom.DEBUGGER,
                app_mode="workflow",
            )
            manager.publish(QueuePingEvent(), PublishFrom.TASK_PIPELINE)
            listener = manager.listen()

            assert isinstance(next(listener).event, QueuePingEvent)
            listener.close()

            assert manager.execution_state is AppExecutionState.RUNNING
            execution_redis.setex.assert_not_called()
            manager._execution_coordinator.mark_terminal()

    def test_execution_timeout_sets_flag_before_stop_event(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(APP_MAX_EXECUTION_TIME=0)
        with (
            patch("core.app.apps.base_app_queue_manager.redis_client") as queue_redis,
            patch("core.app.apps.execution_coordinator.redis_client") as execution_redis,
        ):
            queue_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="task",
                user_id="user",
                invoke_from=InvokeFrom.DEBUGGER,
                app_mode="workflow",
            )
            manager.publish(QueuePingEvent(), PublishFrom.TASK_PIPELINE)

            messages = list(manager.listen())

            assert any(isinstance(message.event, QueueStopEvent) for message in messages)
            execution_redis.setex.assert_called_once_with("generate_task_stopped:task", 600, 1)

    def test_pause_completes_listener_without_aborting_resumable_execution(self) -> None:
        with (
            patch("core.app.apps.base_app_queue_manager.redis_client") as queue_redis,
            patch("core.app.apps.execution_coordinator.redis_client") as execution_redis,
        ):
            queue_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="task",
                user_id="user",
                invoke_from=InvokeFrom.DEBUGGER,
                app_mode="workflow",
            )
            manager.publish(
                QueueWorkflowPausedEvent(reasons=[], outputs={}, paused_nodes=["human-input"]),
                PublishFrom.APPLICATION_MANAGER,
            )

            messages = list(manager.listen())

            assert len(messages) == 1
            assert isinstance(messages[0].event, QueueWorkflowPausedEvent)
            assert manager.execution_state is AppExecutionState.PAUSED
            execution_redis.setex.assert_not_called()

    def test_workflow_pause_does_not_abort_execution(self) -> None:
        with (
            patch("core.app.apps.base_app_queue_manager.redis_client") as queue_redis,
            patch("core.app.apps.execution_coordinator.redis_client") as execution_redis,
        ):
            queue_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="task",
                user_id="user",
                invoke_from=InvokeFrom.DEBUGGER,
                app_mode="workflow",
            )
            manager.publish(QueueWorkflowPausedEvent(), PublishFrom.APPLICATION_MANAGER)
            listener = manager.listen()

            assert isinstance(next(listener).event, QueueWorkflowPausedEvent)
            listener.close()

            assert manager.execution_state is AppExecutionState.PAUSED
            execution_redis.setex.assert_not_called()
