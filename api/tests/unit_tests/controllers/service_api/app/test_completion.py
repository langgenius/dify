"""
Unit tests for Service API Completion controllers.

Tests coverage for:
- Conversation id normalization in ChatRequestPayload
- App mode validation logic
- Error mapping from service layer to HTTP errors
"""

import sys
import uuid
from collections.abc import Iterator, Mapping
from decimal import Decimal
from functools import wraps
from inspect import unwrap
from typing import Never
from unittest.mock import MagicMock, Mock, create_autospec, patch

import pytest
from flask import Flask, Response
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest, NotFound

from controllers.service_api import bp
from controllers.service_api.app.completion import (
    ChatApi,
    ChatRequestPayload,
    ChatStopApi,
    CompletionApi,
    CompletionStopApi,
)
from controllers.service_api.app.error import (
    AgentNotPublishedError,
    AppUnavailableError,
    CompletionRequestError,
    NotChatAppError,
    WorkflowVersionExecutionNotAllowedError,
)
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.app.apps.agent_app.errors import AgentAppNotPublishedError
from extensions.ext_application_services import ApplicationServices
from graphon.model_runtime.errors.invoke import InvokeError
from graphon.model_runtime.errors.invoke import InvokeRateLimitError as ProviderInvokeRateLimitError
from models.base import TypeBase
from models.enums import ConversationFromSource, EndUserType
from models.model import App, AppMode, Conversation, EndUser, IconType, Message
from services.app_generate_service import AppGenerateService
from services.app_task_service import AppTaskService
from services.conversation_service import ConversationService
from services.errors.app import IsDraftWorkflowError, PinnedWorkflowVersionNotAllowedError, WorkflowNotFoundError
from services.errors.conversation import ConversationNotExistsError
from services.errors.llm import InvokeRateLimitError
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


@pytest.fixture(autouse=True)
def app_generation(monkeypatch: pytest.MonkeyPatch) -> AppGenerateService:
    service = AppGenerateService(knowledge_retrieval=make_knowledge_retriever())
    application_services = create_autospec(ApplicationServices, instance=True, spec_set=True)
    application_services.app_generation = service
    monkeypatch.setattr(
        sys.modules["controllers.service_api.app.completion"],
        "application_services",
        lambda: application_services,
    )
    return service


@pytest.fixture
def orm_session(sqlite_engine: Engine) -> Iterator[Session]:
    models = (App, EndUser, Conversation, Message)
    tables = [model.metadata.tables[model.__tablename__] for model in models]
    TypeBase.metadata.create_all(sqlite_engine, tables=tables)
    with Session(sqlite_engine, expire_on_commit=False) as session:
        yield session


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


_SERVICE_API_APP: Flask | None = None


def _get_service_api_app() -> Flask:
    global _SERVICE_API_APP
    if _SERVICE_API_APP is None:
        app = Flask(__name__)
        app.config["TESTING"] = True
        app.register_blueprint(bp)
        _SERVICE_API_APP = app
    return _SERVICE_API_APP


class TestCompletionControllerLogic:
    """Test CompletionApi and ChatApi controller logic directly."""

    @pytest.fixture
    def app(self) -> Flask:
        """Create Flask test application."""
        from flask import Flask

        app = Flask(__name__)
        app.config["TESTING"] = True
        return app

    @patch("controllers.service_api.app.completion.service_api_ns")
    @patch("services.app_generate_service.AppGenerateService.generate")
    def test_completion_api_post_success(
        self,
        mock_generate_service: MagicMock,
        mock_service_api_ns: MagicMock,
        app: Flask,
        orm_session: Session,
    ) -> None:
        """Test CompletionApi.post success path."""
        from controllers.service_api.app.completion import CompletionApi

        # Setup mocks
        app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

        payload_dict = {"inputs": {"text": "hello"}, "response_mode": "blocking"}
        mock_service_api_ns.payload = payload_dict
        mock_generate_service.return_value = {"text": "response"}

        with app.test_request_context():
            # Helper for compact_generate_response logic check
            with patch("controllers.service_api.app.completion.helper.compact_generate_response") as mock_compact:
                mock_compact.return_value = {"text": "compacted"}

                api = CompletionApi()
                response = unwrap(api.post)(api, orm_session, app_model, end_user)

                assert response == {"text": "compacted"}
                mock_generate_service.assert_called_once()
                assert "external_retrieval" not in mock_generate_service.call_args.kwargs

    @patch("controllers.service_api.app.completion.service_api_ns")
    @patch("services.app_generate_service.AppGenerateService.generate")
    def test_chat_api_post_success(
        self,
        mock_generate_service: MagicMock,
        mock_service_api_ns: MagicMock,
        app: Flask,
        orm_session: Session,
    ) -> None:
        """Test ChatApi.post success path."""
        from controllers.service_api.app.completion import ChatApi

        app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

        payload_dict: dict[str, object] = {
            "inputs": dict[str, object](),
            "query": "hello",
            "response_mode": "blocking",
        }
        mock_service_api_ns.payload = payload_dict
        mock_generate_service.return_value = {"text": "response"}

        with app.test_request_context():
            with patch("controllers.service_api.app.completion.helper.compact_generate_response") as mock_compact:
                mock_compact.return_value = {"text": "compacted"}

                api = ChatApi()
                response = unwrap(api.post)(api, orm_session, app_model, end_user)
                assert response == {"text": "compacted"}
                assert "external_retrieval" not in mock_generate_service.call_args.kwargs

    @patch("controllers.service_api.app.completion.AppTaskService")
    def test_chat_stop_api_success(self, mock_task_service: MagicMock, app: Flask, orm_session: Session) -> None:
        """Test ChatStopApi.post success."""
        from controllers.service_api.app.completion import ChatStopApi

        app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

        with app.test_request_context():
            api = ChatStopApi()
            response = api.post.__wrapped__(api, app_model, end_user, "task_id")

            assert response == ({"result": "success"}, 200)
            mock_task_service.stop_task.assert_called_once()


class TestChatRequestPayloadController:
    def test_parent_selection_distinguishes_omission_null_and_uuid(self) -> None:
        """Clients can select a new root without changing omitted-field semantics."""
        omitted = ChatRequestPayload.model_validate({"inputs": {}, "query": "edited"})
        root = ChatRequestPayload.model_validate({"inputs": {}, "query": "edited", "parent_message_id": None})
        parent_id = uuid.uuid4()
        selected = ChatRequestPayload.model_validate(
            {"inputs": {}, "query": "edited", "parent_message_id": str(parent_id)}
        )
        assert "parent_message_id" not in omitted.model_fields_set
        assert "parent_message_id" in root.model_fields_set
        assert root.parent_message_id is None
        assert selected.parent_message_id == parent_id
        with pytest.raises(ValidationError):
            ChatRequestPayload.model_validate({"inputs": {}, "query": "edited", "parent_message_id": "invalid"})

    def test_normalizes_conversation_id(self) -> None:
        payload = ChatRequestPayload.model_validate(
            {"inputs": {}, "query": "hi", "conversation_id": "  ", "response_mode": "blocking"}
        )
        assert payload.conversation_id is None

        with pytest.raises(ValidationError):
            ChatRequestPayload.model_validate({"inputs": {}, "query": "hi", "conversation_id": "bad-id"})

    def test_payload_with_required_fields(self) -> None:
        """Test payload with required fields."""
        payload = ChatRequestPayload(inputs={"key": "value"}, query="Hello")
        assert payload.inputs == {"key": "value"}
        assert payload.query == "Hello"
        assert payload.conversation_id is None
        assert payload.auto_generate_name is True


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
        monkeypatch: pytest.MonkeyPatch,
        orm_session: Session,
        app_generation: AppGenerateService,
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
        monkeypatch.setattr(app_generation, "generate", refuse_generation)
        response = (
            _get_service_api_app()
            .test_client()
            .post("/v1/completion-messages", json={"inputs": {}, "response_mode": response_mode})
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
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        orm_session: Session,
        app_generation: AppGenerateService,
    ) -> None:
        """Map a missing conversation from the injected generation service to the public 404 contract."""
        monkeypatch.setattr(
            app_generation,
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
        stop_mock.assert_called_once()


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
        app_generation: AppGenerateService,
    ) -> None:
        """Map injected provider/cloud throttles while retaining their distinct HTTP contracts."""
        generate = Mock(side_effect=source_error("rate limit reached"))
        monkeypatch.setattr(app_generation, "generate", generate)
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

    def test_a_version_the_plan_does_not_allow_returns_the_upgrade_error(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        orm_session: Session,
        app_generation: AppGenerateService,
    ) -> None:
        asked: list[object] = []

        def refuse(*, args: Mapping[str, object], **_kwargs: object) -> None:
            asked.append(args["workflow_id"])
            raise PinnedWorkflowVersionNotAllowedError

        monkeypatch.setattr(app_generation, "generate", refuse)
        api = ChatApi()
        app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.ADVANCED_CHAT)
        workflow_id = str(uuid.uuid4())

        with app.test_request_context(
            "/chat-messages", method="POST", json={"inputs": {}, "query": "hi", "workflow_id": workflow_id}
        ):
            with pytest.raises(WorkflowVersionExecutionNotAllowedError) as exc_info:
                unwrap(api.post)(api, session=orm_session, app_model=app_model, end_user=end_user)

        assert asked == [workflow_id]
        assert (exc_info.value.code, exc_info.value.error_code) == (403, "workflow_version_execution_not_allowed")

    def test_wrong_mode(self, app: Flask, orm_session: Session) -> None:
        api = ChatApi()
        handler = unwrap(api.post)
        app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.COMPLETION)

        with app.test_request_context("/chat-messages", method="POST", json={"inputs": {}, "query": "hi"}):
            with pytest.raises(NotChatAppError):
                handler(api, session=orm_session, app_model=app_model, end_user=end_user)

    def test_workflow_not_found(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        orm_session: Session,
        app_generation: AppGenerateService,
    ) -> None:
        """Map a missing workflow from the injected generation service to the public 404 contract."""
        monkeypatch.setattr(
            app_generation,
            "generate",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(WorkflowNotFoundError("missing")),
        )

        api = ChatApi()
        handler = unwrap(api.post)
        app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.CHAT)

        with app.test_request_context("/chat-messages", method="POST", json={"inputs": {}, "query": "hi"}):
            with pytest.raises(NotFound):
                handler(api, session=orm_session, app_model=app_model, end_user=end_user)

    def test_draft_workflow(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        orm_session: Session,
        app_generation: AppGenerateService,
    ) -> None:
        """Map a draft-only workflow from the injected generation service to the public 400 contract."""
        monkeypatch.setattr(
            app_generation,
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
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        orm_session: Session,
        app_generation: AppGenerateService,
    ) -> None:
        """Map an unpublished agent from the injected generation service without starting a response."""
        monkeypatch.setattr(
            app_generation,
            "generate",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(AgentAppNotPublishedError("Agent has not been published")),
        )

        api = ChatApi()
        handler = unwrap(api.post)
        app_model, end_user, _, _ = _persist_completion_state(orm_session, AppMode.AGENT)

        with app.test_request_context("/chat-messages", method="POST", json={"inputs": {}, "query": "hi"}):
            with pytest.raises(AgentNotPublishedError):
                handler(api, session=orm_session, app_model=app_model, end_user=end_user)

    def test_invalid_conversation_id_fails_fast_as_not_found(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        orm_session: Session,
        app_generation: AppGenerateService,
    ) -> None:
        """Fail the pre-generation conversation lookup as 404 and leave generation uncalled."""
        # A well-formed but nonexistent conversation_id must fail fast as 404, before the
        # streaming generator is created. Previously the lookup only ran inside the generator,
        # so an invalid id surfaced as a hang instead of a clean error.
        get_conversation_mock = Mock(side_effect=ConversationNotExistsError())
        monkeypatch.setattr(ConversationService, "get_conversation", get_conversation_mock)

        generate_mock = Mock(return_value={"text": "unused"})
        monkeypatch.setattr(app_generation, "generate", generate_mock)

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
