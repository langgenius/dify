import sys
import uuid
from decimal import Decimal
from functools import wraps
from inspect import unwrap
from typing import Never
from unittest.mock import MagicMock, Mock, patch

import pytest
from flask import Flask, Response
from pydantic import ValidationError
from pytest_mock import MockerFixture
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest, NotFound

import services
from controllers.service_api import bp
from controllers.service_api.app import completion as completion_module
from controllers.service_api.app import workflow as workflow_module
from controllers.service_api.app.completion import (
    ChatApi,
    ChatRequestPayload,
    ChatStopApi,
    CompletionApi,
    CompletionRequestPayload,
    CompletionStopApi,
)
from controllers.service_api.app.error import (
    AgentNotPublishedError,
    AppUnavailableError,
    CompletionRequestError,
    ConversationCompletedError,
    NotChatAppError,
    WorkflowVersionExecutionNotAllowedError,
)
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.app.apps.agent_app.errors import AgentAppNotPublishedError
from core.errors.error import QuotaExceededError
from core.helper.trace_id_helper import get_trace_session_id
from enums import CloudPlan, DeploymentEdition
from graphon.model_runtime.errors.invoke import InvokeError
from graphon.model_runtime.errors.invoke import InvokeRateLimitError as ProviderInvokeRateLimitError
from models.base import TypeBase
from models.enums import ConversationFromSource, EndUserType
from models.model import App, AppMode, Conversation, EndUser, IconType, Message
from services.app_generate_service import AppGenerateService
from services.app_task_service import AppTaskService
from services.billing_service import BillingService
from services.conversation_service import ConversationService
from services.errors.app import IsDraftWorkflowError, WorkflowIdFormatError, WorkflowNotFoundError
from services.errors.conversation import ConversationNotExistsError
from services.errors.llm import InvokeRateLimitError
from tests.helpers import billing_builders as builders
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_app, make_end_user


class TestChatRequestPayloadCases:
    @staticmethod
    def test_chat_request_payload_accepts_blank_conversation_id():
        payload = ChatRequestPayload.model_validate({"inputs": {}, "query": "hello", "conversation_id": ""})

        assert payload.conversation_id is None

    @staticmethod
    def test_chat_request_payload_validates_uuid():
        conversation_id = str(uuid.uuid4())

        payload = ChatRequestPayload.model_validate(
            {"inputs": {}, "query": "hello", "conversation_id": conversation_id}
        )

        assert payload.conversation_id == conversation_id

    @staticmethod
    def test_chat_request_payload_rejects_invalid_uuid():
        with pytest.raises(ValidationError):
            ChatRequestPayload.model_validate({"inputs": {}, "query": "hello", "conversation_id": "invalid"})


"""
Unit tests for Service API Completion controllers.

Tests coverage for:
- CompletionRequestPayload and ChatRequestPayload Pydantic models
- App mode validation logic
- Error mapping from service layer to HTTP errors

Focus on:
- Pydantic model validation (especially UUID normalization)
- Error types and their mappings
"""


def _persist_completion_state(session: Session, mode: AppMode) -> tuple[App, EndUser, Conversation, Message]:
    tenant_id = str(uuid.uuid4())
    app_model = App(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        name="Completion App",
        mode=mode,
        icon_type=IconType.EMOJI,
        icon="chat",
        icon_background="#FFFFFF",
        enable_site=False,
        enable_api=True,
    )
    end_user = EndUser(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        app_id=app_model.id,
        type=EndUserType.SERVICE_API,
        name="API User",
        session_id=f"session-{uuid.uuid4()}",
    )
    conversation = Conversation(
        id=str(uuid.uuid4()),
        app_id=app_model.id,
        mode=mode,
        name="Conversation",
        _inputs={},
        from_source=ConversationFromSource.API,
        from_end_user_id=end_user.id,
    )
    message = Message(
        id=str(uuid.uuid4()),
        app_id=app_model.id,
        conversation_id=conversation.id,
        _inputs={},
        query="Hello",
        message={},
        message_unit_price=Decimal(0),
        answer="Hi",
        answer_unit_price=Decimal(0),
        currency="USD",
        from_source=ConversationFromSource.API,
        from_end_user_id=end_user.id,
        app_mode=mode,
    )
    session.add_all([app_model, end_user, conversation, message])
    session.commit()
    return app_model, end_user, conversation, message


class TestCompletionCases:
    @staticmethod
    @pytest.fixture
    def orm_session(sqlite_engine: Engine):
        models = (App, EndUser, Conversation, Message)
        tables = [model.metadata.tables[model.__tablename__] for model in models]
        TypeBase.metadata.create_all(sqlite_engine, tables=tables)
        with Session(sqlite_engine, expire_on_commit=False) as session:
            yield session

    class TestCompletionRequestPayload:
        """Test suite for CompletionRequestPayload Pydantic model."""

        def test_payload_with_required_fields(self):
            """Test payload with only required inputs field."""
            payload = CompletionRequestPayload(inputs={"name": "test"})
            assert payload.inputs == {"name": "test"}
            assert payload.query == ""
            assert payload.files is None
            assert payload.response_mode is None
            assert payload.retriever_from == "dev"

        def test_payload_with_all_fields(self):
            """Test payload with all fields populated."""
            payload = CompletionRequestPayload(
                inputs={"user_input": "Hello"},
                query="What is AI?",
                files=[{"type": "image", "url": "http://example.com/image.png"}],
                response_mode="streaming",
                retriever_from="api",
            )
            assert payload.inputs == {"user_input": "Hello"}
            assert payload.query == "What is AI?"
            assert payload.files == [{"type": "image", "url": "http://example.com/image.png"}]
            assert payload.response_mode == "streaming"
            assert payload.retriever_from == "api"

        def test_payload_response_mode_blocking(self):
            """Test payload with blocking response mode."""
            payload = CompletionRequestPayload(inputs={}, response_mode="blocking")
            assert payload.response_mode == "blocking"

        def test_payload_empty_inputs(self):
            """Test payload with empty inputs dict."""
            payload = CompletionRequestPayload(inputs={})
            assert payload.inputs == {}

        def test_payload_complex_inputs(self):
            """Test payload with complex nested inputs."""
            complex_inputs = {
                "user": {"name": "Alice", "age": 30},
                "context": ["item1", "item2"],
                "settings": {"theme": "dark", "notifications": True},
            }
            payload = CompletionRequestPayload(inputs=complex_inputs)
            assert payload.inputs == complex_inputs

    class TestChatRequestPayload:
        """Test suite for ChatRequestPayload Pydantic model."""

        def test_payload_with_required_fields(self):
            """Test payload with required fields."""
            payload = ChatRequestPayload(inputs={"key": "value"}, query="Hello")
            assert payload.inputs == {"key": "value"}
            assert payload.query == "Hello"
            assert payload.conversation_id is None
            assert payload.auto_generate_name is True

        def test_payload_normalizes_valid_uuid_conversation_id(self):
            """Test that valid UUID conversation_id is normalized."""
            valid_uuid = str(uuid.uuid4())
            payload = ChatRequestPayload(inputs={}, query="test", conversation_id=valid_uuid)
            assert payload.conversation_id == valid_uuid

        def test_payload_normalizes_empty_string_conversation_id_to_none(self):
            """Test that empty string conversation_id becomes None."""
            payload = ChatRequestPayload(inputs={}, query="test", conversation_id="")
            assert payload.conversation_id is None

        def test_payload_normalizes_whitespace_conversation_id_to_none(self):
            """Test that whitespace-only conversation_id becomes None."""
            payload = ChatRequestPayload(inputs={}, query="test", conversation_id="   ")
            assert payload.conversation_id is None

        def test_payload_rejects_invalid_uuid_conversation_id(self):
            """Test that invalid UUID format raises ValueError."""
            with pytest.raises(
                ValueError, match="1 validation error for ChatRequestPayload\\\nconversation_id"
            ) as exc_info:
                ChatRequestPayload(inputs={}, query="test", conversation_id="not-a-uuid")
            assert "valid UUID" in str(exc_info.value)

        def test_payload_with_workflow_id(self):
            """Test payload with workflow_id for advanced chat."""
            payload = ChatRequestPayload(inputs={}, query="test", workflow_id="workflow_123")
            assert payload.workflow_id == "workflow_123"

        def test_payload_streaming_mode(self):
            """Test payload with streaming response mode."""
            payload = ChatRequestPayload(inputs={}, query="test", response_mode="streaming")
            assert payload.response_mode == "streaming"

        def test_payload_auto_generate_name_false(self):
            """Test payload with auto_generate_name explicitly false."""
            payload = ChatRequestPayload(inputs={}, query="test", auto_generate_name=False)
            assert payload.auto_generate_name is False

        def test_payload_with_files(self):
            """Test payload with file attachments."""
            files = [
                {"type": "image", "transfer_method": "remote_url", "url": "http://example.com/img.png"},
                {"type": "document", "transfer_method": "local_file", "upload_file_id": "file_123"},
            ]
            payload = ChatRequestPayload(inputs={}, query="test", files=files)
            assert payload.files == files
            assert len(payload.files) == 2

    class TestCompletionErrorMappings:
        """Test error type mappings for completion endpoints."""

        def test_conversation_not_exists_error_exists(self):
            """Test ConversationNotExistsError can be raised."""
            error = services.errors.conversation.ConversationNotExistsError()
            assert isinstance(error, services.errors.conversation.ConversationNotExistsError)

        def test_conversation_completed_error_exists(self):
            """Test ConversationCompletedError can be raised."""
            error = services.errors.conversation.ConversationCompletedError()
            assert isinstance(error, services.errors.conversation.ConversationCompletedError)

            api_error = ConversationCompletedError()
            assert api_error is not None

        def test_app_model_config_broken_error_exists(self):
            """Test AppModelConfigBrokenError can be raised."""
            error = services.errors.app_model_config.AppModelConfigBrokenError()
            assert isinstance(error, services.errors.app_model_config.AppModelConfigBrokenError)

            api_error = AppUnavailableError()
            assert api_error is not None

        def test_workflow_not_found_error_exists(self):
            """Test WorkflowNotFoundError can be raised."""
            error = WorkflowNotFoundError("Workflow not found")
            assert isinstance(error, WorkflowNotFoundError)

        def test_is_draft_workflow_error_exists(self):
            """Test IsDraftWorkflowError can be raised."""
            error = IsDraftWorkflowError("Workflow is in draft state")
            assert isinstance(error, IsDraftWorkflowError)

        def test_workflow_id_format_error_exists(self):
            """Test WorkflowIdFormatError can be raised."""
            error = WorkflowIdFormatError("Invalid workflow ID format")
            assert isinstance(error, WorkflowIdFormatError)

        def test_invoke_rate_limit_error_exists(self):
            """Test InvokeRateLimitError can be raised."""
            error = InvokeRateLimitError("Rate limit exceeded")
            assert isinstance(error, InvokeRateLimitError)

    class TestAppModeValidation:
        """Test app mode validation logic patterns."""

        def test_completion_mode_is_valid_for_completion_endpoint(self):
            """Test that COMPLETION mode is valid for completion endpoints."""
            assert AppMode.COMPLETION == AppMode.COMPLETION

        def test_chat_modes_are_distinct_from_completion(self):
            """Test that chat modes are distinct from completion mode."""
            chat_modes = {AppMode.CHAT, AppMode.AGENT_CHAT, AppMode.ADVANCED_CHAT, AppMode.AGENT}
            assert AppMode.COMPLETION not in chat_modes

        def test_workflow_mode_is_distinct_from_chat_modes(self):
            """Test that WORKFLOW mode is not a chat mode."""
            chat_modes = {AppMode.CHAT, AppMode.AGENT_CHAT, AppMode.ADVANCED_CHAT, AppMode.AGENT}
            assert AppMode.WORKFLOW not in chat_modes

        def test_not_chat_app_error_can_be_raised(self):
            """Test NotChatAppError can be raised for non-chat apps."""
            error = NotChatAppError()
            assert error is not None

        def test_all_app_modes_are_defined(self):
            """Test that all expected app modes are defined."""
            expected_modes = [
                "COMPLETION",
                "CHAT",
                "AGENT_CHAT",
                "AGENT",
                "ADVANCED_CHAT",
                "WORKFLOW",
                "CHANNEL",
                "RAG_PIPELINE",
            ]
            for mode_name in expected_modes:
                assert hasattr(AppMode, mode_name), f"AppMode.{mode_name} should exist"

    class TestAppGenerateService:
        """Test AppGenerateService integration patterns."""

        def test_generate_method_exists(self):
            """Test that AppGenerateService.generate method exists."""
            assert hasattr(AppGenerateService, "generate")
            assert callable(AppGenerateService.generate)

        @patch.object(AppGenerateService, "generate")
        def test_generate_returns_response(self, mock_generate, orm_session: Session):
            """Test that generate returns expected response format."""
            expected = {"answer": "Hello!"}
            mock_generate.return_value = expected
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            result = AppGenerateService.generate(
                app_model=app_model,
                user=end_user,
                args={"query": "Hi"},
                invoke_from=Mock(),
                session=orm_session,
                streaming=False,
            )

            assert result == expected

        @patch.object(AppGenerateService, "generate")
        def test_generate_raises_conversation_not_exists(self, mock_generate, orm_session: Session):
            """Test generate raises ConversationNotExistsError."""
            mock_generate.side_effect = services.errors.conversation.ConversationNotExistsError()
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            with pytest.raises(services.errors.conversation.ConversationNotExistsError):
                AppGenerateService.generate(
                    app_model=app_model,
                    user=end_user,
                    args={},
                    invoke_from=Mock(),
                    session=orm_session,
                    streaming=False,
                )

        @patch.object(AppGenerateService, "generate")
        def test_generate_raises_quota_exceeded(self, mock_generate, orm_session: Session):
            """Test generate raises QuotaExceededError."""
            mock_generate.side_effect = QuotaExceededError()
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            with pytest.raises(QuotaExceededError):
                AppGenerateService.generate(
                    app_model=app_model,
                    user=end_user,
                    args={},
                    invoke_from=Mock(),
                    session=orm_session,
                    streaming=False,
                )

        @patch.object(AppGenerateService, "generate")
        def test_generate_raises_invoke_error(self, mock_generate, orm_session: Session):
            """Test generate raises InvokeError."""
            mock_generate.side_effect = InvokeError("Model invocation failed")
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            with pytest.raises(InvokeError):
                AppGenerateService.generate(
                    app_model=app_model,
                    user=end_user,
                    args={},
                    invoke_from=Mock(),
                    session=orm_session,
                    streaming=False,
                )

    class TestCompletionControllerLogic:
        """Test CompletionApi and ChatApi controller logic directly."""

        @pytest.fixture
        def app(self):
            """Create Flask test application."""
            from flask import Flask

            app = Flask(__name__)
            app.config["TESTING"] = True
            return app

        @patch("controllers.service_api.app.completion.service_api_ns")
        @patch("controllers.service_api.app.completion.AppGenerateService")
        def test_completion_api_post_success(
            self, mock_generate_service, mock_service_api_ns, app: Flask, orm_session: Session
        ):
            """Test CompletionApi.post success path."""
            from controllers.service_api.app.completion import CompletionApi

            # Setup mocks
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            payload_dict = {"inputs": {"text": "hello"}, "response_mode": "blocking"}
            mock_service_api_ns.payload = payload_dict
            mock_generate_service.generate.return_value = {"text": "response"}

            with app.test_request_context():
                # Helper for compact_generate_response logic check
                with patch("controllers.service_api.app.completion.helper.compact_generate_response") as mock_compact:
                    mock_compact.return_value = {"text": "compacted"}

                    api = CompletionApi()
                    response = unwrap(api.post)(api, orm_session, app_model, end_user)

                    assert response == {"text": "compacted"}
                    mock_generate_service.generate.assert_called_once()

        @patch("controllers.service_api.app.completion.service_api_ns")
        def test_completion_api_post_wrong_app_mode(self, mock_service_api_ns, app: Flask, orm_session: Session):
            """Test CompletionApi.post with wrong app mode."""
            from controllers.service_api.app.completion import CompletionApi

            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

            with app.test_request_context():
                with pytest.raises(AppUnavailableError):
                    unwrap(CompletionApi().post)(CompletionApi(), orm_session, app_model, end_user)

        @patch("controllers.service_api.app.completion.service_api_ns")
        @patch("controllers.service_api.app.completion.AppGenerateService")
        def test_chat_api_post_success(
            self, mock_generate_service, mock_service_api_ns, app: Flask, orm_session: Session
        ):
            """Test ChatApi.post success path."""
            from controllers.service_api.app.completion import ChatApi

            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

            payload_dict = {"inputs": {}, "query": "hello", "response_mode": "blocking"}
            mock_service_api_ns.payload = payload_dict
            mock_generate_service.generate.return_value = {"text": "response"}

            with app.test_request_context():
                with patch("controllers.service_api.app.completion.helper.compact_generate_response") as mock_compact:
                    mock_compact.return_value = {"text": "compacted"}

                    api = ChatApi()
                    response = unwrap(api.post)(api, orm_session, app_model, end_user)
                    assert response == {"text": "compacted"}

        @patch("controllers.service_api.app.completion.service_api_ns")
        def test_chat_api_post_wrong_app_mode(self, mock_service_api_ns, app: Flask, orm_session: Session):
            """Test ChatApi.post with wrong app mode."""
            from controllers.service_api.app.completion import ChatApi

            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            with app.test_request_context():
                with pytest.raises(NotChatAppError):
                    unwrap(ChatApi().post)(ChatApi(), orm_session, app_model, end_user)

        @patch("controllers.service_api.app.completion.AppTaskService")
        def test_completion_stop_api_success(self, mock_task_service, app: Flask, orm_session: Session):
            """Test CompletionStopApi.post success."""
            from controllers.service_api.app.completion import CompletionStopApi

            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            with app.test_request_context():
                api = CompletionStopApi()
                response = api.post.__wrapped__(api, app_model, end_user, "task_id")

                assert response == ({"result": "success"}, 200)
                mock_task_service.stop_task.assert_called_once()

        @patch("controllers.service_api.app.completion.AppTaskService")
        def test_chat_stop_api_success(self, mock_task_service, app: Flask, orm_session: Session):
            """Test ChatStopApi.post success."""
            from controllers.service_api.app.completion import ChatStopApi

            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

            with app.test_request_context():
                api = ChatStopApi()
                response = api.post.__wrapped__(api, app_model, end_user, "task_id")

                assert response == ({"result": "success"}, 200)
                mock_task_service.stop_task.assert_called_once()

    class TestChatRequestPayloadController:
        def test_normalizes_conversation_id(self) -> None:
            payload = ChatRequestPayload.model_validate(
                {"inputs": {}, "query": "hi", "conversation_id": "  ", "response_mode": "blocking"}
            )
            assert payload.conversation_id is None

            with pytest.raises(ValidationError):
                ChatRequestPayload.model_validate({"inputs": {}, "query": "hi", "conversation_id": "bad-id"})

    class TestCompletionApiController:
        @pytest.mark.parametrize("response_mode", ["blocking", "streaming"])
        @pytest.mark.parametrize(
            ("source_error", "description", "status", "code"),
            [
                (InvokeRateLimitError, "Workspace quota reached", 429, "rate_limit_error"),
                (InvokeRateLimitError, "", 429, "rate_limit_error"),
                (ProviderInvokeRateLimitError, "Provider throttled", 400, "completion_request_error"),
                (InvokeError, "Provider failed", 400, "completion_request_error"),
            ],
            ids=["cloud-quota", "cloud-quota-no-description", "provider-rate-limit", "provider-error"],
        )
        def test_rate_limit_before_generation(
            self,
            app: Flask,
            monkeypatch: pytest.MonkeyPatch,
            orm_session: Session,
            response_mode: str,
            source_error: type[InvokeRateLimitError | InvokeError],
            description: str,
            status: int,
            code: str,
        ) -> None:
            """A refusal before generation must return the source-specific JSON error in either response mode."""
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)
            handler = unwrap(CompletionApi.post)

            @wraps(CompletionApi.post)
            def admitted_post(api: CompletionApi) -> Response:
                return handler(api, session=orm_session, app_model=app_model, end_user=end_user)

            def refuse_generation(*, streaming: bool, **_kwargs: object) -> Never:
                assert streaming == (response_mode == "streaming")
                raise source_error(description)

            monkeypatch.setattr(CompletionApi, "post", admitted_post)
            monkeypatch.setattr(AppGenerateService, "generate", refuse_generation)
            app.register_blueprint(bp)
            response = app.test_client().post(
                "/v1/completion-messages", json={"inputs": {}, "response_mode": response_mode}
            )

            assert response.status_code == status
            assert response.get_json() == {"status": status, "code": code, "message": description or "Rate Limit Error"}

        def test_wrong_mode(self, app: Flask, orm_session: Session) -> None:
            api = CompletionApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

            with app.test_request_context("/completion-messages", method="POST", json={"inputs": {}}):
                with pytest.raises(AppUnavailableError):
                    handler(api, session=orm_session, app_model=app_model, end_user=end_user)

        def test_conversation_not_found(
            self, app: Flask, monkeypatch: pytest.MonkeyPatch, orm_session: Session
        ) -> None:
            monkeypatch.setattr(
                AppGenerateService,
                "generate",
                lambda *_args, **_kwargs: (_ for _ in ()).throw(ConversationNotExistsError()),
            )
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            api = CompletionApi()
            handler = unwrap(api.post)

            with app.test_request_context("/completion-messages", method="POST", json={"inputs": {}}):
                with pytest.raises(NotFound):
                    handler(api, session=orm_session, app_model=app_model, end_user=end_user)

    class TestCompletionStopApiController:
        def test_wrong_mode(self, app: Flask, orm_session: Session) -> None:
            api = CompletionStopApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

            with app.test_request_context("/completion-messages/1/stop", method="POST"):
                with pytest.raises(AppUnavailableError):
                    handler(api, app_model=app_model, end_user=end_user, task_id="t1")

        def test_success(self, app: Flask, monkeypatch: pytest.MonkeyPatch, orm_session: Session) -> None:
            stop_mock = Mock()
            monkeypatch.setattr(AppTaskService, "stop_task", stop_mock)

            api = CompletionStopApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            with app.test_request_context("/completion-messages/1/stop", method="POST"):
                response, status = handler(api, app_model=app_model, end_user=end_user, task_id="t1")

            assert status == 200
            assert response == {"result": "success"}

    class TestChatApiController:
        @pytest.mark.parametrize(
            ("source_error", "http_error", "status_code", "error_code"),
            [
                pytest.param(InvokeRateLimitError, InvokeRateLimitHttpError, 429, "rate_limit_error", id="cloud-quota"),
                pytest.param(
                    ProviderInvokeRateLimitError, CompletionRequestError, 400, "completion_request_error", id="provider"
                ),
            ],
        )
        def test_maps_rate_limits_by_source(
            self,
            app: Flask,
            monkeypatch: pytest.MonkeyPatch,
            orm_session: Session,
            source_error: type[InvokeRateLimitError | ProviderInvokeRateLimitError],
            http_error: type[InvokeRateLimitHttpError | CompletionRequestError],
            status_code: int,
            error_code: str,
        ) -> None:
            generate = Mock(side_effect=source_error("rate limit reached"))
            monkeypatch.setattr(AppGenerateService, "generate", generate)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.ADVANCED_CHAT)

            api = ChatApi()
            handler = unwrap(api.post)

            with app.test_request_context(
                "/chat-messages", method="POST", json={"inputs": {}, "query": "hi", "response_mode": "blocking"}
            ):
                with pytest.raises(http_error) as exc_info:
                    handler(api, session=orm_session, app_model=app_model, end_user=end_user)

            generate.assert_called_once()
            assert exc_info.value.code == status_code
            assert exc_info.value.error_code == error_code
            assert exc_info.value.description == "rate limit reached"

        def test_rejects_sandbox_plan_workflow_version(
            self, app: Flask, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture, orm_session: Session
        ) -> None:
            sys.modules["controllers.service_api.app.completion"]
            apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

            billing_get_info = mocker.patch.object(
                BillingService, "get_info", return_value=builders.subscription_info("sandbox")
            )
            generate = Mock()
            monkeypatch.setattr(AppGenerateService, "generate", generate)

            api = ChatApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.ADVANCED_CHAT)
            workflow_id = str(uuid.uuid4())

            with app.test_request_context(
                "/chat-messages",
                method="POST",
                json={"inputs": {}, "query": "hi", "workflow_id": workflow_id},
            ):
                with pytest.raises(WorkflowVersionExecutionNotAllowedError) as exc_info:
                    handler(api, session=orm_session, app_model=app_model, end_user=end_user)

            billing_get_info.assert_called_once_with(app_model.tenant_id, exclude_vector_space=True)
            generate.assert_not_called()
            assert exc_info.value.code == 403
            assert exc_info.value.error_code == "workflow_version_execution_not_allowed"

        @pytest.mark.parametrize(
            ("deployment_edition", "plan", "workflow_id"),
            [
                (DeploymentEdition.COMMUNITY, CloudPlan.SANDBOX, str(uuid.uuid4())),
                (DeploymentEdition.ENTERPRISE, CloudPlan.SANDBOX, str(uuid.uuid4())),
                (DeploymentEdition.CLOUD, CloudPlan.PROFESSIONAL, str(uuid.uuid4())),
                (DeploymentEdition.CLOUD, CloudPlan.SANDBOX, None),
            ],
            ids=["community-version", "enterprise-version", "cloud-paid-version", "cloud-default-version"],
        )
        def test_allows_default_or_entitled_workflow_version_execution(
            self,
            app: Flask,
            monkeypatch: pytest.MonkeyPatch,
            mocker: MockerFixture,
            orm_session: Session,
            deployment_edition: DeploymentEdition,
            plan: CloudPlan,
            workflow_id: str | None,
        ) -> None:
            completion_module = sys.modules["controllers.service_api.app.completion"]
            apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=deployment_edition)

            billing_get_info = mocker.patch.object(
                BillingService, "get_info", return_value=builders.subscription_info(plan)
            )
            generate = Mock(return_value={"result": "ok"})
            monkeypatch.setattr(AppGenerateService, "generate", generate)
            monkeypatch.setattr(completion_module.helper, "compact_generate_response", lambda response: response)

            api = ChatApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.ADVANCED_CHAT)
            request_json = {"inputs": {}, "query": "hi"}
            if workflow_id:
                request_json["workflow_id"] = workflow_id

            with app.test_request_context("/chat-messages", method="POST", json=request_json):
                response = handler(api, session=orm_session, app_model=app_model, end_user=end_user)

            assert response == {"result": "ok"}
            generate.assert_called_once()
            if deployment_edition == DeploymentEdition.CLOUD and workflow_id:
                billing_get_info.assert_called_once_with(app_model.tenant_id, exclude_vector_space=True)
            else:
                billing_get_info.assert_not_called()

        def test_wrong_mode(self, app: Flask, orm_session: Session) -> None:
            api = ChatApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            with app.test_request_context("/chat-messages", method="POST", json={"inputs": {}, "query": "hi"}):
                with pytest.raises(NotChatAppError):
                    handler(api, session=orm_session, app_model=app_model, end_user=end_user)

        def test_workflow_not_found(self, app: Flask, monkeypatch: pytest.MonkeyPatch, orm_session: Session) -> None:
            monkeypatch.setattr(
                AppGenerateService,
                "generate",
                lambda *_args, **_kwargs: (_ for _ in ()).throw(WorkflowNotFoundError("missing")),
            )

            api = ChatApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

            with app.test_request_context("/chat-messages", method="POST", json={"inputs": {}, "query": "hi"}):
                with pytest.raises(NotFound):
                    handler(api, session=orm_session, app_model=app_model, end_user=end_user)

        def test_draft_workflow(self, app: Flask, monkeypatch: pytest.MonkeyPatch, orm_session: Session) -> None:
            monkeypatch.setattr(
                AppGenerateService,
                "generate",
                lambda *_args, **_kwargs: (_ for _ in ()).throw(IsDraftWorkflowError("draft")),
            )

            api = ChatApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

            with app.test_request_context("/chat-messages", method="POST", json={"inputs": {}, "query": "hi"}):
                with pytest.raises(BadRequest):
                    handler(api, session=orm_session, app_model=app_model, end_user=end_user)

        def test_agent_not_published_error_mapped(
            self, app: Flask, monkeypatch: pytest.MonkeyPatch, orm_session: Session
        ) -> None:
            monkeypatch.setattr(
                AppGenerateService,
                "generate",
                lambda *_args, **_kwargs: (_ for _ in ()).throw(
                    AgentAppNotPublishedError("Agent has not been published")
                ),
            )

            api = ChatApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.AGENT)

            with app.test_request_context("/chat-messages", method="POST", json={"inputs": {}, "query": "hi"}):
                with pytest.raises(AgentNotPublishedError):
                    handler(api, session=orm_session, app_model=app_model, end_user=end_user)

        def test_invalid_conversation_id_fails_fast_as_not_found(
            self, app: Flask, monkeypatch: pytest.MonkeyPatch, orm_session: Session
        ) -> None:
            # A well-formed but nonexistent conversation_id must fail fast as 404, before the
            # streaming generator is created. Previously the lookup only ran inside the generator,
            # so an invalid id surfaced as a hang instead of a clean error.
            get_conversation_mock = Mock(side_effect=ConversationNotExistsError())
            monkeypatch.setattr(ConversationService, "get_conversation", get_conversation_mock)

            generate_mock = Mock(return_value={"text": "unused"})
            monkeypatch.setattr(AppGenerateService, "generate", generate_mock)

            api = ChatApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

            with app.test_request_context(
                "/chat-messages",
                method="POST",
                json={"inputs": {}, "query": "hi", "conversation_id": str(uuid.uuid4())},
            ):
                with pytest.raises(NotFound):
                    handler(api, session=orm_session, app_model=app_model, end_user=end_user)

            # The lookup must run before generation, so the generator is never started.
            generate_mock.assert_not_called()
            assert get_conversation_mock.call_args.kwargs["session"] is orm_session

    class TestChatStopApiController:
        def test_wrong_mode(self, app: Flask, orm_session: Session) -> None:
            api = ChatStopApi()
            handler = unwrap(api.post)
            app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

            with app.test_request_context("/chat-messages/1/stop", method="POST"):
                with pytest.raises(NotChatAppError):
                    handler(api, app_model=app_model, end_user=end_user, task_id="t1")


class _Request:
    def __init__(self, *, headers=None, args=None, json=None, is_json=True):
        self.headers = headers or {}
        self.args = args or {}
        self.json = json
        self.is_json = is_json


def _app(mode: AppMode) -> App:
    return make_app(mode=mode, icon_type=None)


def _end_user() -> EndUser:
    return make_end_user(end_user_id="user-1", end_user_type=EndUserType.SERVICE_API)


def _assert_generate_trace_session_id(mock_generate_service: MagicMock, expected: str) -> None:
    _, kwargs = mock_generate_service.generate.call_args
    assert kwargs["args"]["trace_session_id"] == expected


class TestTraceSessionIdParsingCases:
    @staticmethod
    def test_trace_session_id_header_query_body_priority_matches_service_api_contract():
        req = _Request(
            headers={"X-Trace-Session-Id": "header"},
            args={"trace_session_id": "query"},
            json={"trace_session_id": "body"},
        )

        assert get_trace_session_id(req) == "header"

    @staticmethod
    def test_trace_session_id_invalid_highest_priority_raises_bad_request():
        req = _Request(
            headers={"X-Trace-Session-Id": "   "},
            args={"trace_session_id": "query"},
            json={"trace_session_id": "body"},
        )

        with pytest.raises(BadRequest):
            get_trace_session_id(req)

    @staticmethod
    @patch("controllers.service_api.app.completion.AppGenerateService")
    @patch("controllers.service_api.app.completion.service_api_ns")
    def test_chat_api_rejects_invalid_highest_priority_query_trace_session_id_without_generating(
        mock_service_api_ns: MagicMock,
        mock_generate_service: MagicMock,
        app: Flask,
    ):
        payload = {"inputs": {}, "query": "hello", "trace_session_id": "body-session"}
        mock_service_api_ns.payload = payload

        with app.test_request_context(
            "/chat-messages?trace_session_id=%20%20%20",
            method="POST",
            json=payload,
        ):
            with pytest.raises(BadRequest):
                completion_module.ChatApi().post.__wrapped__(
                    completion_module.ChatApi(),
                    _app(AppMode.CHAT),
                    _end_user(),
                )

        mock_generate_service.generate.assert_not_called()

    @staticmethod
    @patch("controllers.service_api.app.workflow.AppGenerateService")
    @patch("controllers.service_api.app.workflow.service_api_ns")
    def test_workflow_run_api_rejects_invalid_highest_priority_body_trace_session_id_without_generating(
        mock_service_api_ns: MagicMock,
        mock_generate_service: MagicMock,
        app: Flask,
    ):
        payload = {"inputs": {}, "trace_session_id": 123}
        mock_service_api_ns.payload = payload

        with app.test_request_context("/workflows/run", method="POST", json=payload):
            with pytest.raises(BadRequest):
                workflow_module.WorkflowRunApi().post.__wrapped__(
                    workflow_module.WorkflowRunApi(),
                    _app(AppMode.WORKFLOW),
                    _end_user(),
                )

        mock_generate_service.generate.assert_not_called()

    @staticmethod
    @patch("controllers.service_api.app.completion.helper.compact_generate_response", return_value={"answer": "ok"})
    @patch("controllers.service_api.app.completion.AppGenerateService")
    @patch("controllers.service_api.app.completion.service_api_ns")
    def test_completion_api_passes_header_trace_session_id_when_body_value_is_invalid_lower_priority(
        mock_service_api_ns: MagicMock,
        mock_generate_service: MagicMock,
        mock_compact: MagicMock,
        app: Flask,
    ):
        payload = {"inputs": {}, "trace_session_id": 123}
        mock_service_api_ns.payload = payload
        mock_generate_service.generate.return_value = "response"

        with app.test_request_context(
            "/completion-messages",
            method="POST",
            json=payload,
            headers={"X-Trace-Session-Id": " header-session "},
        ):
            response = completion_module.CompletionApi().post.__wrapped__(
                completion_module.CompletionApi(),
                _app(AppMode.COMPLETION),
                _end_user(),
            )

        assert response == {"answer": "ok"}
        _assert_generate_trace_session_id(mock_generate_service, "header-session")

    @staticmethod
    @patch("controllers.service_api.app.completion.helper.compact_generate_response", return_value={"answer": "ok"})
    @patch("controllers.service_api.app.completion.AppGenerateService")
    @patch("controllers.service_api.app.completion.service_api_ns")
    def test_chat_api_passes_query_trace_session_id_when_body_value_is_invalid_lower_priority(
        mock_service_api_ns: MagicMock,
        mock_generate_service: MagicMock,
        mock_compact: MagicMock,
        app: Flask,
    ):
        payload = {"inputs": {}, "query": "hello", "trace_session_id": 123}
        mock_service_api_ns.payload = payload
        mock_generate_service.generate.return_value = "response"

        with app.test_request_context(
            "/chat-messages?trace_session_id=query-session",
            method="POST",
            json=payload,
        ):
            response = completion_module.ChatApi().post.__wrapped__(
                completion_module.ChatApi(),
                _app(AppMode.CHAT),
                _end_user(),
            )

        assert response == {"answer": "ok"}
        _assert_generate_trace_session_id(mock_generate_service, "query-session")

    @staticmethod
    @patch("controllers.service_api.app.workflow.helper.compact_generate_response", return_value={"result": "ok"})
    @patch("controllers.service_api.app.workflow.AppGenerateService")
    @patch("controllers.service_api.app.workflow.service_api_ns")
    def test_workflow_run_api_passes_body_trace_session_id(
        mock_service_api_ns: MagicMock,
        mock_generate_service: MagicMock,
        mock_compact: MagicMock,
        app: Flask,
    ):
        payload = {"inputs": {}, "trace_session_id": " body-session "}
        mock_service_api_ns.payload = payload
        mock_generate_service.generate.return_value = "response"

        with app.test_request_context("/workflows/run", method="POST", json=payload):
            response = workflow_module.WorkflowRunApi().post.__wrapped__(
                workflow_module.WorkflowRunApi(),
                _app(AppMode.WORKFLOW),
                _end_user(),
            )

        assert response == {"result": "ok"}
        _assert_generate_trace_session_id(mock_generate_service, "body-session")
