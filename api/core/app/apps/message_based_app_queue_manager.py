from typing import override

from core.app.apps.base_app_queue_manager import DEFAULT_QUEUE_MAXSIZE, AppQueueManager, PublishFrom
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.apps.execution_coordinator import AppExecutionState
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.entities.queue_entities import (
    AppQueueEvent,
    MessageQueueMessage,
    QueueAdvancedChatMessageEndEvent,
    QueueErrorEvent,
    QueueMessageEndEvent,
    QueueStopEvent,
    QueueWorkflowFailedEvent,
    QueueWorkflowPartialSuccessEvent,
    QueueWorkflowPausedEvent,
    QueueWorkflowSucceededEvent,
)
from models.model import AppMode


class MessageBasedAppQueueManager(AppQueueManager):
    def __init__(
        self,
        task_id: str,
        user_id: str,
        invoke_from: InvokeFrom,
        conversation_id: str,
        app_mode: str,
        message_id: str,
        *,
        maxsize: int = DEFAULT_QUEUE_MAXSIZE,
    ):
        super().__init__(task_id, user_id, invoke_from, maxsize=maxsize)

        self._conversation_id = str(conversation_id)
        self._app_mode = app_mode
        self._message_id = str(message_id)

    @override
    def _publish(self, event: AppQueueEvent, pub_from: PublishFrom):
        """
        Publish event to queue
        :param event:
        :param pub_from:
        :return:
        """
        message = MessageQueueMessage(
            task_id=self._task_id,
            message_id=self._message_id,
            conversation_id=self._conversation_id,
            app_mode=self._app_mode,
            event=event,
        )

        self._put_queue_message(message)

        if isinstance(event, QueueWorkflowPausedEvent):
            self.stop_listen(execution_state=AppExecutionState.PAUSED)
        elif isinstance(
            event,
            QueueStopEvent
            | QueueErrorEvent
            | QueueMessageEndEvent
            | QueueAdvancedChatMessageEndEvent
            | QueueWorkflowSucceededEvent
            | QueueWorkflowPartialSuccessEvent
            | QueueWorkflowFailedEvent,
        ):
            execution_state = (
                AppExecutionState.PAUSED
                if self.execution_state is AppExecutionState.PAUSED
                else AppExecutionState.TERMINAL
            )
            self.stop_listen(execution_state=execution_state)

        if pub_from == PublishFrom.APPLICATION_MANAGER and self._is_stopped():
            if self._app_mode == AppMode.ADVANCED_CHAT.value:
                return
            raise GenerateTaskStoppedError()
