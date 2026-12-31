import logging
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from clients.agent_backend.errors import AgentBackendError
from configs import dify_config
from core.app.apps.base_app_queue_manager import AppQueueManager
from core.app.entities.app_invoke_entities import (
    AppGenerateEntity,
    ChatAppGenerateEntity,
    InvokeFrom,
)
from core.app.entities.queue_entities import (
    QueueErrorEvent,
)
from core.app.entities.task_entities import (
    ErrorStreamResponse,
    PingStreamResponse,
)
from core.errors.error import QuotaExceededError
from core.moderation.factory import get_app_moderation
from core.moderation.output_moderation import ModerationRule, OutputModeration
from extensions.application_services.moderation_policy import platform_owns_openai_moderation
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError, InvokeError
from models.enums import MessageStatus
from models.model import AppMode, Message
from repositories.conversation_access import require_web_message_owner

logger = logging.getLogger(__name__)


def create_output_moderation(
    application_generate_entity: AppGenerateEntity,
    moderation: Any | None = None,
) -> OutputModeration | None:
    """Bind an enabled app output check unless the platform owns the rule's OpenAI checks."""
    app_config = application_generate_entity.app_config
    rule = app_config.sensitive_word_avoidance
    if rule is None:
        return None
    outputs_config = rule.config.get("outputs_config")
    if isinstance(outputs_config, dict) and outputs_config.get("enabled") is False:
        return None

    resolved_moderation = moderation if moderation is not None else get_app_moderation()
    platform_owned = rule.type == "openai_moderation" and platform_owns_openai_moderation(application_generate_entity)
    if resolved_moderation is not None:
        output_evaluator = resolved_moderation.output_evaluator(app_config, platform_owned=platform_owned)
        if output_evaluator is None:
            return None
    elif platform_owned:
        return None
    else:
        output_evaluator = None
    return OutputModeration(
        tenant_id=app_config.tenant_id,
        app_id=app_config.app_id,
        rule=ModerationRule(type=rule.type, config=rule.config),
        output_evaluator=output_evaluator,
    )


class BasedGenerateTaskPipeline[AppGenerateEntityT: AppGenerateEntity]:
    """
    BasedGenerateTaskPipeline is a class that generate stream output and state management for Application.

    The type parameter preserves the concrete application generate entity for
    subclasses after the shared initializer stores it on ``_application_generate_entity``.
    """

    _application_generate_entity: AppGenerateEntityT

    def __init__(
        self,
        application_generate_entity: AppGenerateEntityT,
        queue_manager: AppQueueManager,
        stream: bool,
    ):
        self._application_generate_entity = application_generate_entity
        self._moderation = get_app_moderation()
        self.queue_manager = queue_manager
        self.start_at = time.perf_counter()
        self.output_moderation_handler = self._init_output_moderation()
        self.stream = stream

    def handle_error(self, *, event: QueueErrorEvent, session: Session | None = None, message_id: str = ""):
        """Classify an error, keep known types, chain wrapped causes, and optionally stage authorized message mutation.

        The caller owns commit or rollback. A migrated Chatbot message rejects its
        old actor before mutation, rather than overwriting Account error state.
        """
        logger.debug("error: %s", event.error)
        e = event.error
        err: Exception

        match e:
            case InvokeAuthorizationError():
                err = InvokeAuthorizationError("Incorrect API key provided")
                err.__cause__ = e
            case InvokeError() | ValueError() | AgentBackendError():
                err = e
            case _:
                description = getattr(e, "description", None)
                err = Exception(description if description is not None else str(e))
                err.__cause__ = e

        if not message_id or not session:
            return err

        entity = self._application_generate_entity
        if self._requires_web_chat_ownership_check():
            require_web_message_owner(
                session,
                tenant_id=entity.app_config.tenant_id,
                app_id=entity.app_config.app_id,
                end_user_id=entity.user_id,
                message_id=message_id,
            )
        stmt = select(Message).where(Message.id == message_id)
        message = session.scalar(stmt)
        if not message:
            return err

        err_desc = self._error_to_desc(err)
        message.status = MessageStatus.ERROR
        message.error = err_desc
        return err

    def _requires_web_chat_ownership_check(self) -> bool:
        """Select ordinary Web Chatbot fencing without duplicating caller identity.

        Read only the original execution metadata and deployment gate. Agent
        subclasses and other invocation sources retain their existing behavior.
        """
        entity = self._application_generate_entity
        return (
            isinstance(entity, ChatAppGenerateEntity)
            and entity.app_config.app_mode == AppMode.CHAT
            and entity.invoke_from == InvokeFrom.WEB_APP
            and dify_config.WEBAPP_ACCOUNT_PASSPORT_ENABLED
        )

    def _error_to_desc(self, e: Exception) -> str:
        """
        Error to desc.
        :param e: exception
        :return:
        """
        if isinstance(e, QuotaExceededError):
            return (
                "Your quota for Dify Hosted Model Provider has been exhausted. "
                "Please go to Settings -> Model Provider to complete your own provider credentials."
            )

        message = getattr(e, "description", str(e))
        if not message:
            message = "Internal Server Error, please contact support."

        return message

    def error_to_stream_response(self, e: Exception):
        """
        Error to stream response.
        :param e: exception
        :return:
        """
        return ErrorStreamResponse(task_id=self._application_generate_entity.task_id, err=e)

    def ping_stream_response(self) -> PingStreamResponse:
        """
        Ping stream response.
        :return:
        """
        return PingStreamResponse(task_id=self._application_generate_entity.task_id)

    def _init_output_moderation(self) -> OutputModeration | None:
        """Bind an enabled app output check unless the platform owns the rule's OpenAI checks."""
        return create_output_moderation(self._application_generate_entity, self._moderation)

    def moderation_replacement(self, error: Exception) -> tuple[str, str] | None:
        """Render platform verdicts using a matching app preset or chat default; never hide backend failures."""
        moderation = self._moderation
        replacement = (
            moderation.replacement(self._application_generate_entity.app_config, error)
            if moderation is not None
            else None
        )
        if replacement is not None and self.output_moderation_handler is not None:
            self.output_moderation_handler = None
        return replacement

    def handle_output_moderation_when_task_finished(self, completion: str) -> str | None:
        """
        Handle output moderation when task finished.
        :param completion: completion
        :return:
        """
        # response moderation
        if self.output_moderation_handler:
            completion, flagged = self.output_moderation_handler.moderation_completion(completion=completion)

            self.output_moderation_handler = None
            if flagged:
                return completion

        return None
