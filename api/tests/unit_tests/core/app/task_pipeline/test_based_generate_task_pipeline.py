from collections.abc import Callable
from datetime import datetime

import pytest
from dify_agent.protocol import RunFailureType
from sqlalchemy.orm import Session

from clients.agent_backend.errors import AgentBackendRunFailedError
from core.app.app_config.entities import (
    EasyUIBasedAppConfig,
    EasyUIBasedAppModelConfigFrom,
    ModelConfigEntity,
    PromptTemplateEntity,
    SensitiveWordAvoidanceEntity,
)
from core.app.apps.chat.generate_response_converter import ChatAppGenerateResponseConverter
from core.app.apps.completion.generate_response_converter import CompletionAppGenerateResponseConverter
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import ChatAppGenerateEntity, InvokeFrom
from core.app.entities.queue_entities import QueueErrorEvent
from core.app.entities.task_entities import (
    ChatbotAppStreamResponse,
    CompletionAppStreamResponse,
    ErrorStreamResponse,
    PingStreamResponse,
)
from core.app.task_pipeline.based_generate_task_pipeline import BasedGenerateTaskPipeline
from core.errors.error import QuotaExceededError
from core.moderation.output_moderation import ModerationRule, OutputModeration
from core.plugin.impl.exc import PluginDaemonUnavailableError
from extensions.ext_code_based_extension import code_based_extension
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError, InvokeError, InvokeRateLimitError
from models.enums import ConversationFromSource, MessageStatus
from models.model import AppMode, Message
from repositories.conversation_access import ConversationAccessDeniedError
from services.moderation_invocation_errors import (
    ModerationRejectedInvocationError,
    ModerationUnavailableInvocationError,
)
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.model_factories import make_app, make_conversation, make_end_user, make_message

_QUOTA_MESSAGE = (
    "Your quota for Dify Hosted Model Provider has been exhausted. "
    "Please go to Settings -> Model Provider to complete your own provider credentials."
)


class _DescribedError(Exception):
    description = "Safe description"


def _pipeline(
    sensitive_word_avoidance: SensitiveWordAvoidanceEntity | None = None,
    *,
    invoke_from: InvokeFrom = InvokeFrom.WEB_APP,
) -> BasedGenerateTaskPipeline[ChatAppGenerateEntity]:
    entity = ChatAppGenerateEntity(
        task_id="task-1",
        app_config=EasyUIBasedAppConfig(
            tenant_id="tenant-1",
            app_id="app-1",
            app_mode=AppMode.CHAT,
            app_model_config_from=EasyUIBasedAppModelConfigFrom.APP_LATEST_CONFIG,
            app_model_config_dict={},
            model=ModelConfigEntity(provider="test-provider", model="test-model"),
            prompt_template=PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE),
            sensitive_word_avoidance=sensitive_word_avoidance,
        ),
        model_conf=make_model_config(provider="test-provider", model="test-model", mode="chat"),
        inputs={},
        files=[],
        user_id="end-user-1",
        stream=True,
        invoke_from=invoke_from,
    )
    queue = MessageBasedAppQueueManager(
        task_id="task-1",
        user_id="end-user-1",
        invoke_from=invoke_from,
        conversation_id="conversation-1",
        app_mode=AppMode.CHAT,
        message_id="message-1",
    )
    return BasedGenerateTaskPipeline(application_generate_entity=entity, queue_manager=queue, stream=True)


def _persist_messages(session: Session, *, owner_id: str = "end-user-1") -> None:
    """Persist the pipeline's message and a neighbor in a conversation owned by ``owner_id``."""
    session.add_all(
        [
            make_app(),
            make_end_user(app_id="app-1"),
            make_conversation(from_source=ConversationFromSource.API, from_end_user_id=owner_id),
            *(
                make_message(
                    message_id=message_id,
                    query="query",
                    message={},
                    answer="",
                    from_source=ConversationFromSource.API,
                    from_end_user_id="end-user-1",
                    created_at=datetime(2024, 1, 1),
                )
                for message_id in ("message-1", "message-2")
            ),
        ]
    )
    session.commit()


def _message_state(session: Session, message_id: str) -> tuple[MessageStatus, str | None]:
    session.expire_all()
    message = session.get(Message, message_id)
    assert message is not None
    return message.status, message.error


class TestHandleError:
    @pytest.mark.parametrize(
        ("error", "code", "status", "message"),
        [
            pytest.param(ValueError("oops"), "invalid_param", 400, "oops", id="value-error"),
            pytest.param(
                PluginDaemonUnavailableError("no available node, plugin runtime not found"),
                "plugin_daemon_unavailable",
                503,
                "no available node, plugin runtime not found",
                id="plugin-daemon-unavailable",
            ),
            pytest.param(InvokeError("bad"), "completion_request_error", 400, "bad", id="invoke-error"),
            pytest.param(InvokeRateLimitError("slow down"), "rate_limit_error", 429, "slow down", id="rate-limit"),
            pytest.param(QuotaExceededError(), "provider_quota_exceeded", 400, _QUOTA_MESSAGE, id="quota"),
            pytest.param(
                AgentBackendRunFailedError(
                    "run-1",
                    {"reason": "knowledge_retrieve_failed"},
                    message="Knowledge retrieval failed",
                    reason="knowledge_retrieve_failed",
                ),
                "completion_request_error",
                400,
                "Knowledge retrieval failed (agent_run_id=run-1)",
                id="agent-knowledge",
            ),
            pytest.param(
                AgentBackendRunFailedError(
                    "run-1", {}, message="run limit reached", error_type=RunFailureType.AGENT_RUN_LIMIT_EXCEEDED
                ),
                "agent_run_limit_exceeded",
                400,
                "run limit reached (agent_run_id=run-1)",
                id="agent-run-limit",
            ),
            pytest.param(
                ModerationRejectedInvocationError("input", "Model input was rejected by moderation."),
                "moderation_rejected",
                400,
                "Model input was rejected by moderation.",
                id="moderation-input",
            ),
            pytest.param(
                ModerationRejectedInvocationError("output", "Model output was rejected by moderation."),
                "moderation_rejected",
                400,
                "Model output was rejected by moderation.",
                id="moderation-output",
            ),
            pytest.param(
                ModerationUnavailableInvocationError(),
                "moderation_unavailable",
                503,
                "This message can’t be processed right now. Please try again later.",
                id="moderation-unavailable",
            ),
        ],
    )
    def test_known_errors_are_persisted_and_keep_their_client_classification(
        self, sqlite_session: Session, error: Exception, code: str, status: int, message: str
    ) -> None:
        pipeline = _pipeline()
        _persist_messages(sqlite_session)

        handled = pipeline.handle_error(
            event=QueueErrorEvent(error=error), session=sqlite_session, message_id="message-1"
        )
        sqlite_session.commit()

        assert handled is error
        assert _message_state(sqlite_session, "message-1") == (MessageStatus.ERROR, message)
        assert _message_state(sqlite_session, "message-2") == (MessageStatus.NORMAL, None)
        response = pipeline.error_to_stream_response(handled)
        assert response == ErrorStreamResponse(task_id="task-1", err=error)
        assert ChatAppGenerateResponseConverter._error_to_stream_response(response.err) == {
            "code": code,
            "status": status,
            "message": message,
        }

    def test_invoke_wrapper_recovers_plugin_daemon_unavailable(self, sqlite_session: Session) -> None:
        pipeline = _pipeline()
        _persist_messages(sqlite_session)
        unavailable = PluginDaemonUnavailableError("Request to Plugin Daemon Service failed")
        wrapped = InvokeError(f"[OpenAI] Error: {unavailable}")
        wrapped.__cause__ = unavailable

        handled = pipeline.handle_error(
            event=QueueErrorEvent(error=wrapped), session=sqlite_session, message_id="message-1"
        )
        sqlite_session.commit()

        assert handled is unavailable
        assert _message_state(sqlite_session, "message-1") == (
            MessageStatus.ERROR,
            "Request to Plugin Daemon Service failed",
        )
        assert ChatAppGenerateResponseConverter._error_to_stream_response(handled) == {
            "code": "plugin_daemon_unavailable",
            "status": 503,
            "message": "Request to Plugin Daemon Service failed",
        }

    @pytest.mark.parametrize(
        ("error", "expected_type", "message"),
        [
            pytest.param(
                InvokeAuthorizationError("key sk-secret is invalid"),
                InvokeAuthorizationError,
                "Incorrect API key provided",
                id="authorization-hides-provider-detail",
            ),
            pytest.param(RuntimeError("boom"), Exception, "boom", id="unknown"),
            pytest.param(_DescribedError("private"), Exception, "Safe description", id="described"),
            pytest.param(
                RuntimeError(), Exception, "Internal Server Error, please contact support.", id="without-message"
            ),
        ],
    )
    def test_other_errors_are_replaced_before_they_are_persisted(
        self, sqlite_session: Session, error: Exception, expected_type: type[Exception], message: str
    ) -> None:
        _persist_messages(sqlite_session)

        handled = _pipeline().handle_error(
            event=QueueErrorEvent(error=error), session=sqlite_session, message_id="message-1"
        )
        sqlite_session.commit()

        assert handled is not error
        assert type(handled) is expected_type
        assert handled.__cause__ is error
        assert _message_state(sqlite_session, "message-1") == (MessageStatus.ERROR, message)

    def test_caller_owns_the_transaction(self, sqlite_session: Session) -> None:
        _persist_messages(sqlite_session)

        _pipeline().handle_error(
            event=QueueErrorEvent(error=ValueError("oops")), session=sqlite_session, message_id="message-1"
        )
        sqlite_session.rollback()

        assert _message_state(sqlite_session, "message-1") == (MessageStatus.NORMAL, None)

    @pytest.mark.parametrize("message_id", ["", "missing"])
    def test_error_is_still_classified_without_a_message(self, sqlite_session: Session, message_id: str) -> None:
        error = ValueError("oops")
        _persist_messages(sqlite_session)

        handled = _pipeline().handle_error(
            event=QueueErrorEvent(error=error), session=sqlite_session, message_id=message_id
        )
        sqlite_session.commit()

        assert handled is error
        assert _message_state(sqlite_session, "message-1") == (MessageStatus.NORMAL, None)
        assert _message_state(sqlite_session, "message-2") == (MessageStatus.NORMAL, None)

    def test_error_is_classified_without_a_session(self) -> None:
        error = ValueError("oops")
        assert _pipeline().handle_error(event=QueueErrorEvent(error=error), message_id="message-1") is error

    def test_web_chat_owner_can_record_an_error(
        self, sqlite_session: Session, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(WEBAPP_ACCOUNT_PASSPORT_ENABLED=True)
        _persist_messages(sqlite_session)

        _pipeline().handle_error(
            event=QueueErrorEvent(error=ValueError("oops")), session=sqlite_session, message_id="message-1"
        )
        sqlite_session.commit()

        assert _message_state(sqlite_session, "message-1") == (MessageStatus.ERROR, "oops")

    def test_web_chat_error_is_rejected_after_the_conversation_changed_owner(
        self, sqlite_session: Session, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(WEBAPP_ACCOUNT_PASSPORT_ENABLED=True)
        _persist_messages(sqlite_session, owner_id="end-user-2")

        with pytest.raises(ConversationAccessDeniedError):
            _pipeline().handle_error(
                event=QueueErrorEvent(error=ValueError("late")), session=sqlite_session, message_id="message-1"
            )
        sqlite_session.commit()

        assert _message_state(sqlite_session, "message-1") == (MessageStatus.NORMAL, None)


@pytest.mark.parametrize("invoke_from", [InvokeFrom.DEBUGGER, InvokeFrom.WEB_APP])
@pytest.mark.parametrize(
    ("error", "code", "status", "message"),
    [
        pytest.param(
            ModerationRejectedInvocationError("input", "Model input was rejected by moderation."),
            "moderation_rejected",
            400,
            "Model input was rejected by moderation.",
            id="input-rejected",
        ),
        pytest.param(
            ModerationRejectedInvocationError("output", "Model output was rejected by moderation."),
            "moderation_rejected",
            400,
            "Model output was rejected by moderation.",
            id="output-rejected",
        ),
        pytest.param(
            ModerationUnavailableInvocationError(),
            "moderation_unavailable",
            503,
            "This message can’t be processed right now. Please try again later.",
            id="unavailable",
        ),
    ],
)
def test_moderation_error_reaches_every_client_format(
    sqlite_session: Session,
    invoke_from: InvokeFrom,
    error: Exception,
    code: str,
    status: int,
    message: str,
) -> None:
    pipeline = _pipeline(invoke_from=invoke_from)
    _persist_messages(sqlite_session)

    handled = pipeline.handle_error(event=QueueErrorEvent(error=error), session=sqlite_session, message_id="message-1")
    sqlite_session.commit()

    assert handled is error
    assert _message_state(sqlite_session, "message-1") == (MessageStatus.ERROR, message)
    stream_response = pipeline.error_to_stream_response(handled)

    for app_mode in (AppMode.CHAT, AppMode.COMPLETION):
        if app_mode == AppMode.CHAT:
            payloads = list(
                ChatAppGenerateResponseConverter.convert(
                    (
                        response
                        for response in [
                            ChatbotAppStreamResponse(
                                conversation_id="conversation-1",
                                message_id="message-1",
                                created_at=1,
                                stream_response=stream_response,
                            )
                        ]
                    ),
                    invoke_from,
                )
            )
        else:
            payloads = list(
                CompletionAppGenerateResponseConverter.convert(
                    (
                        response
                        for response in [
                            CompletionAppStreamResponse(
                                message_id="message-1", created_at=1, stream_response=stream_response
                            )
                        ]
                    ),
                    invoke_from,
                )
            )

        conversation = {"conversation_id": "conversation-1"} if app_mode == AppMode.CHAT else {}
        assert payloads == [
            {
                "event": "error",
                **conversation,
                "message_id": "message-1",
                "created_at": 1,
                "code": code,
                "status": status,
                "message": message,
            }
        ]


def test_ping_stream_response() -> None:
    assert _pipeline().ping_stream_response() == PingStreamResponse(task_id="task-1")


class TestOutputModeration:
    @pytest.fixture(autouse=True)
    def register_moderation_extensions(self) -> None:
        code_based_extension.init()

    @staticmethod
    def _rule(*, blocked_answer: str | None) -> SensitiveWordAvoidanceEntity:
        """Check answers and replace a rejected one; None leaves answers unchecked."""
        return SensitiveWordAvoidanceEntity(
            type="keywords",
            config={
                "keywords": "secret",
                "inputs_config": {"enabled": True},
                "outputs_config": (
                    {"enabled": False}
                    if blocked_answer is None
                    else {"enabled": True, "preset_response": blocked_answer}
                ),
            },
        )

    @pytest.mark.parametrize("configured", [False, True])
    def test_streams_are_not_buffered_without_an_output_check(self, configured: bool) -> None:
        pipeline = _pipeline(self._rule(blocked_answer=None) if configured else None)

        assert pipeline.output_moderation_handler is None
        assert pipeline.handle_output_moderation_when_task_finished("a secret") is None

    def test_enabled_rule_is_bound_to_the_app(self) -> None:
        rule = self._rule(blocked_answer="Blocked.")

        assert _pipeline(rule).output_moderation_handler == OutputModeration(
            tenant_id="tenant-1", app_id="app-1", rule=ModerationRule(type="keywords", config=rule.config)
        )

    @pytest.mark.parametrize(("completion", "expected"), [("a secret", "Blocked."), ("all clear", None)])
    def test_finished_answer_is_checked_once(self, completion: str, expected: str | None) -> None:
        pipeline = _pipeline(self._rule(blocked_answer="Blocked."))

        assert pipeline.handle_output_moderation_when_task_finished(completion) == expected
        assert pipeline.output_moderation_handler is None
        assert pipeline.handle_output_moderation_when_task_finished("a secret") is None
