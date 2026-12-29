import queue
import threading
from collections.abc import Iterator
from unittest.mock import Mock, patch

import pytest

from core.app.apps.base_app_queue_manager import DEFAULT_QUEUE_MAXSIZE, PublishFrom
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.apps.execution_coordinator import AppExecutionState
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.apps.pipeline.pipeline_queue_manager import PipelineQueueManager
from core.app.apps.workflow.app_queue_manager import WorkflowAppQueueManager
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.entities.queue_entities import (
    AppQueueEvent,
    QueueAdvancedChatMessageEndEvent,
    QueueErrorEvent,
    QueueMessageEndEvent,
    QueuePingEvent,
    QueueTextChunkEvent,
    QueueWorkflowFailedEvent,
    QueueWorkflowPartialSuccessEvent,
    QueueWorkflowPausedEvent,
    QueueWorkflowStartedEvent,
    QueueWorkflowSucceededEvent,
)


@pytest.fixture
def chatflow_manager() -> Iterator[MessageBasedAppQueueManager]:
    manager = MessageBasedAppQueueManager(
        task_id="t1",
        user_id="u1",
        invoke_from=InvokeFrom.DEBUGGER,
        conversation_id="c1",
        app_mode="advanced-chat",
        message_id="m1",
    )
    try:
        yield manager
    finally:
        watchdog = manager._execution_coordinator._watchdog
        if watchdog is not None:
            watchdog.cancel()
            watchdog.join(timeout=1)


class TestMessageBasedAppQueueManager:
    @pytest.mark.parametrize(
        "event",
        [
            QueueWorkflowSucceededEvent(outputs={"answer": "done"}),
            QueueWorkflowPartialSuccessEvent(exceptions_count=1),
            QueueWorkflowFailedEvent(error="node failed", exceptions_count=1),
        ],
        ids=["succeeded", "partial-success", "failed"],
    )
    def test_workflow_terminal_event_cancels_watchdog_and_finishes_listener(
        self, chatflow_manager: MessageBasedAppQueueManager, event: AppQueueEvent
    ) -> None:
        manager = chatflow_manager
        manager.publish(QueueWorkflowStartedEvent(), PublishFrom.APPLICATION_MANAGER)
        listener = manager.listen()
        assert isinstance(next(listener).event, QueueWorkflowStartedEvent)
        watchdog = manager._execution_coordinator._watchdog
        assert isinstance(watchdog, threading.Timer)
        assert watchdog.is_alive()
        assert not watchdog.finished.is_set()

        manager.publish(event, PublishFrom.APPLICATION_MANAGER)

        assert manager.execution_state is AppExecutionState.TERMINAL
        assert manager._execution_coordinator._watchdog is None
        assert watchdog.finished.is_set()
        watchdog.join(timeout=1)
        assert not watchdog.is_alive()
        assert [message.event for message in listener] == [event]
        assert manager._q.empty()

    def test_workflow_start_and_response_detach_keep_execution_running(
        self, chatflow_manager: MessageBasedAppQueueManager
    ) -> None:
        manager = chatflow_manager
        manager.publish(QueueWorkflowStartedEvent(), PublishFrom.APPLICATION_MANAGER)
        listener = manager.listen()

        assert isinstance(next(listener).event, QueueWorkflowStartedEvent)
        assert manager.execution_state is AppExecutionState.RUNNING
        watchdog = manager._execution_coordinator._watchdog
        assert isinstance(watchdog, threading.Timer)
        assert watchdog.is_alive()
        assert not watchdog.finished.is_set()

        listener.close()

        assert manager.execution_state is AppExecutionState.RUNNING
        assert manager._execution_coordinator._watchdog is watchdog
        assert watchdog.is_alive()
        assert not watchdog.finished.is_set()

    def test_publish_raises_when_stopped(self) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            manager = MessageBasedAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                conversation_id="c1",
                app_mode="chat",
                message_id="m1",
            )

        manager._is_stopped = Mock(return_value=True)

        with pytest.raises(GenerateTaskStoppedError):
            manager._publish(QueueErrorEvent(error=ValueError("boom")), PublishFrom.APPLICATION_MANAGER)

    def test_publish_enqueues_message_end(self, monkeypatch: pytest.MonkeyPatch) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            manager = MessageBasedAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                conversation_id="c1",
                app_mode="chat",
                message_id="m1",
            )

        manager._is_stopped = Mock(return_value=False)
        stop_listen = Mock()
        monkeypatch.setattr(manager, "stop_listen", stop_listen)

        manager._publish(QueueMessageEndEvent(), PublishFrom.TASK_PIPELINE)

        assert manager._q.qsize() == 1

    def test_pause_state_is_preserved_when_advanced_chat_message_ends(
        self, chatflow_manager: MessageBasedAppQueueManager
    ) -> None:
        manager = chatflow_manager
        with (
            patch("core.app.apps.execution_coordinator.redis_client") as execution_redis,
            patch("core.app.apps.execution_coordinator.send_abort_command") as send_abort_command,
        ):
            manager.publish(QueueWorkflowStartedEvent(), PublishFrom.APPLICATION_MANAGER)
            listener = manager.listen()
            assert isinstance(next(listener).event, QueueWorkflowStartedEvent)
            watchdog = manager._execution_coordinator._watchdog
            assert isinstance(watchdog, threading.Timer)
            assert watchdog.is_alive()
            assert not watchdog.finished.is_set()

            manager.publish(
                QueueWorkflowPausedEvent(reasons=[], outputs={}, paused_nodes=["human-input"]),
                PublishFrom.APPLICATION_MANAGER,
            )
            manager.publish(QueueAdvancedChatMessageEndEvent(), PublishFrom.TASK_PIPELINE)
            messages = list(listener)

            assert isinstance(messages[0].event, QueueWorkflowPausedEvent)
            assert manager.execution_state is AppExecutionState.PAUSED
            assert manager._execution_coordinator._watchdog is None
            assert watchdog.finished.is_set()
            watchdog.join(timeout=1)
            assert not watchdog.is_alive()
            execution_redis.setex.assert_not_called()
            send_abort_command.assert_not_called()

    def test_queue_uses_bounded_default_maxsize(self) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            manager = MessageBasedAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                conversation_id="c1",
                app_mode="chat",
                message_id="m1",
            )
        assert manager._q.maxsize == DEFAULT_QUEUE_MAXSIZE
        assert manager._q.maxsize > 0

    @pytest.mark.parametrize("kind", ["message", "workflow", "pipeline"])
    def test_detached_listener_drains_and_drops_subsequent_events(self, kind: str) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            mock_redis.get.return_value = None
            if kind == "message":
                manager = MessageBasedAppQueueManager(
                    task_id="t1",
                    user_id="u1",
                    invoke_from=InvokeFrom.SERVICE_API,
                    conversation_id="c1",
                    app_mode="advanced-chat",
                    message_id="m1",
                )
            elif kind == "workflow":
                manager = WorkflowAppQueueManager(
                    task_id="t1",
                    user_id="u1",
                    invoke_from=InvokeFrom.SERVICE_API,
                    app_mode="workflow",
                )
            else:
                manager = PipelineQueueManager(
                    task_id="t1",
                    user_id="u1",
                    invoke_from=InvokeFrom.SERVICE_API,
                    app_mode="rag-pipeline",
                )

            try:
                manager.publish(QueueTextChunkEvent(text="first"), PublishFrom.APPLICATION_MANAGER)
                manager.publish(QueueTextChunkEvent(text="unread-queued"), PublishFrom.APPLICATION_MANAGER)
                listener = manager.listen()
                first = next(listener)
                assert isinstance(first.event, QueueTextChunkEvent)
                assert first.event.text == "first"

                # Client disconnects mid-stream: buffered unread event is drained immediately.
                listener.close()
                assert manager._q.qsize() == 0

                # Subsequent publishes drop without growing _q, yet terminal state still cancels the watchdog.
                for i in range(25):
                    manager.publish(QueueTextChunkEvent(text=f"after-close-{i}"), PublishFrom.APPLICATION_MANAGER)
                manager.publish(QueueWorkflowSucceededEvent(outputs={"ok": True}), PublishFrom.APPLICATION_MANAGER)

                assert manager._q.qsize() == 0
                assert manager.execution_state is AppExecutionState.TERMINAL
                assert manager._execution_coordinator._watchdog is None
            finally:
                watchdog = manager._execution_coordinator._watchdog
                if watchdog is not None:
                    watchdog.cancel()
                    watchdog.join(timeout=1)

    def test_slow_reader_backpressure_and_disconnect_unblocks_producer(self) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            mock_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                app_mode="workflow",
                maxsize=2,
            )

            third_enqueued = threading.Event()
            producer_done = threading.Event()

            def produce() -> None:
                manager.publish(QueueTextChunkEvent(text="m1"), PublishFrom.APPLICATION_MANAGER)
                manager.publish(QueueTextChunkEvent(text="m2"), PublishFrom.APPLICATION_MANAGER)
                manager.publish(QueueTextChunkEvent(text="m3"), PublishFrom.APPLICATION_MANAGER)
                third_enqueued.set()
                manager.publish(QueueTextChunkEvent(text="m4"), PublishFrom.APPLICATION_MANAGER)
                producer_done.set()

            try:
                listener = manager.listen()
                t = threading.Thread(target=produce)
                t.start()

                # Wait briefly; producer fills maxsize=2 and blocks on m3 until listener consumes.
                assert not third_enqueued.wait(timeout=0.15)
                assert manager._q.qsize() == 2

                assert next(listener).event == QueueTextChunkEvent(text="m1")
                assert third_enqueued.wait(timeout=2.0)

                # Closing the listener while producer is blocked on m4 unblocks it and drains _q.
                listener.close()
                assert producer_done.wait(timeout=2.0)
                t.join(timeout=2.0)
                assert manager._q.qsize() == 0
            finally:
                watchdog = manager._execution_coordinator._watchdog
                if watchdog is not None:
                    watchdog.cancel()
                    watchdog.join(timeout=1)

    def test_consumer_thread_ping_and_stop_on_full_queue_do_not_deadlock(self) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            mock_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                app_mode="workflow",
                maxsize=2,
            )
            try:
                manager._listener_thread_id = threading.get_ident()
                manager.publish(QueueTextChunkEvent(text="m1"), PublishFrom.APPLICATION_MANAGER)
                manager.publish(QueueTextChunkEvent(text="m2"), PublishFrom.APPLICATION_MANAGER)
                assert manager._q.full()

                # QueuePingEvent on full queue from listener thread drops cleanly without blocking.
                manager.publish(QueuePingEvent(), PublishFrom.TASK_PIPELINE)
                assert manager._q.qsize() == 2

                # stop_listen on full queue from listener thread sets _stop_when_empty and exits after draining.
                manager.stop_listen(execution_state=AppExecutionState.TERMINAL)
                assert manager._stop_when_empty.is_set()
                manager._listener_thread_id = None

                drained = list(manager.listen())
                assert [m.event for m in drained] == [QueueTextChunkEvent(text="m1"), QueueTextChunkEvent(text="m2")]
            finally:
                watchdog = manager._execution_coordinator._watchdog
                if watchdog is not None:
                    watchdog.cancel()
                    watchdog.join(timeout=1)

    @pytest.mark.parametrize("bad_maxsize", [0, -1])
    def test_non_positive_maxsize_raises_value_error(self, bad_maxsize: int) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            with pytest.raises(ValueError, match="maxsize must be positive"):
                WorkflowAppQueueManager(
                    task_id="t1",
                    user_id="u1",
                    invoke_from=InvokeFrom.SERVICE_API,
                    app_mode="workflow",
                    maxsize=bad_maxsize,
                )

    def test_consumer_thread_non_ping_event_on_full_queue_evicts_oldest(self) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            mock_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                app_mode="workflow",
                maxsize=2,
            )
            try:
                manager._listener_thread_id = threading.get_ident()
                manager.publish(QueueTextChunkEvent(text="m1"), PublishFrom.APPLICATION_MANAGER)
                manager.publish(QueueTextChunkEvent(text="m2"), PublishFrom.APPLICATION_MANAGER)
                assert manager._q.full()

                # Non-ping control event on the listener thread evicts the oldest queued item instead of blocking.
                manager.publish(QueueTextChunkEvent(text="m3-control"), PublishFrom.TASK_PIPELINE)
                assert manager._q.qsize() == 2
                manager.stop_listen(execution_state=AppExecutionState.TERMINAL)
                manager._listener_thread_id = None

                drained = list(manager.listen())
                assert [m.event for m in drained] == [
                    QueueTextChunkEvent(text="m2"),
                    QueueTextChunkEvent(text="m3-control"),
                ]
            finally:
                watchdog = manager._execution_coordinator._watchdog
                if watchdog is not None:
                    watchdog.cancel()
                    watchdog.join(timeout=1)

    def test_producer_thread_stop_listen_on_full_queue_waits_for_consumer_then_terminates(self) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            mock_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                app_mode="workflow",
                maxsize=1,
            )
            stop_done = threading.Event()

            def stop_from_producer() -> None:
                manager.stop_listen(execution_state=AppExecutionState.TERMINAL)
                stop_done.set()

            try:
                manager.publish(QueueTextChunkEvent(text="m1"), PublishFrom.APPLICATION_MANAGER)
                assert manager._q.full()
                listener = manager.listen()

                t = threading.Thread(target=stop_from_producer)
                t.start()
                # Producer's _put_sentinel retries while queue is full until listener consumes m1.
                assert not stop_done.wait(timeout=0.15)

                messages = list(listener)
                assert stop_done.wait(timeout=2.0)
                t.join(timeout=2.0)
                assert [m.event for m in messages] == [QueueTextChunkEvent(text="m1")]
                assert manager._q.empty()
            finally:
                watchdog = manager._execution_coordinator._watchdog
                if watchdog is not None:
                    watchdog.cancel()
                    watchdog.join(timeout=1)

    def test_producer_thread_stop_listen_on_full_queue_unblocks_and_drains_when_listener_closes(self) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            mock_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                app_mode="workflow",
                maxsize=1,
            )
            stop_done = threading.Event()

            def stop_from_producer() -> None:
                manager.stop_listen(execution_state=AppExecutionState.TERMINAL)
                stop_done.set()

            try:
                manager.publish(QueueTextChunkEvent(text="m1"), PublishFrom.APPLICATION_MANAGER)
                assert manager._q.full()
                listener = manager.listen()
                # Prime listener without draining: fill again after consuming one item.
                assert next(listener).event == QueueTextChunkEvent(text="m1")
                manager.publish(QueueTextChunkEvent(text="m2"), PublishFrom.APPLICATION_MANAGER)
                assert manager._q.full()

                t = threading.Thread(target=stop_from_producer)
                t.start()
                assert not stop_done.wait(timeout=0.15)

                listener.close()
                assert stop_done.wait(timeout=2.0)
                t.join(timeout=2.0)
                assert manager._q.empty()
            finally:
                watchdog = manager._execution_coordinator._watchdog
                if watchdog is not None:
                    watchdog.cancel()
                    watchdog.join(timeout=1)

    def test_put_queue_message_drains_if_listener_closes_after_enqueue(self) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            mock_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                app_mode="workflow",
                maxsize=2,
            )
            real_put = manager._q.put

            def put_then_close(item, *args, **kwargs) -> None:
                real_put(item, *args, **kwargs)
                manager._listener_closed.set()

            try:
                with patch.object(manager._q, "put", side_effect=put_then_close):
                    manager.publish(QueueTextChunkEvent(text="raced"), PublishFrom.APPLICATION_MANAGER)
                assert manager._q.empty()
            finally:
                watchdog = manager._execution_coordinator._watchdog
                if watchdog is not None:
                    watchdog.cancel()
                    watchdog.join(timeout=1)

    @pytest.mark.parametrize("action", ["message", "sentinel"])
    def test_put_message_and_sentinel_exit_retry_loop_when_listener_closes_on_full_timeout(self, action: str) -> None:
        with patch("core.app.apps.base_app_queue_manager.redis_client") as mock_redis:
            mock_redis.setex.return_value = True
            mock_redis.get.return_value = None
            manager = WorkflowAppQueueManager(
                task_id="t1",
                user_id="u1",
                invoke_from=InvokeFrom.SERVICE_API,
                app_mode="workflow",
                maxsize=1,
            )
            try:
                manager.publish(QueueTextChunkEvent(text="fill"), PublishFrom.APPLICATION_MANAGER)
                assert manager._q.full()

                def full_then_close(*_args: object, **_kwargs: object) -> None:
                    manager._listener_closed.set()
                    raise queue.Full

                with patch.object(manager._q, "put", side_effect=full_then_close):
                    if action == "message":
                        manager.publish(QueueTextChunkEvent(text="blocked"), PublishFrom.APPLICATION_MANAGER)
                    else:
                        manager.stop_listen(execution_state=AppExecutionState.TERMINAL)
                assert manager._q.empty()
            finally:
                watchdog = manager._execution_coordinator._watchdog
                if watchdog is not None:
                    watchdog.cancel()
                    watchdog.join(timeout=1)
