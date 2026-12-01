from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from inspect import unwrap
from unittest.mock import create_autospec
from uuid import uuid4

import pytest
from flask import Flask
from flask.typing import ResponseReturnValue
from flask_restx import Resource
from sqlalchemy.orm import Session
from werkzeug.exceptions import HTTPException, InternalServerError, NotFound

from clients.agent_backend import AgentBackendError
from controllers.console.app import completion as completion_module
from controllers.console.app import error as console_errors
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.app.app_config.easy_ui_based_app.model_config import manager as model_config_manager_module
from core.app.apps.agent_app.errors import AgentAppGeneratorError
from core.app.apps.agent_app.runtime_request_builder import AgentAppRuntimeRequestBuildError
from core.entities.model_entities import ModelStatus, ModelWithProviderEntity, SimpleModelProviderEntity
from core.entities.provider_configuration import ProviderConfigurations
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from core.plugin.impl.model_runtime_factory import PluginModelAssembly
from enums import DeploymentEdition
from extensions.application_services.agent import AgentAppServices
from extensions.ext_application_services import ApplicationServices
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import FetchFrom, ModelPropertyKey, ModelType
from graphon.model_runtime.entities.provider_entities import ProviderEntity
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError, InvokeBadRequestError
from libs.external_api import ExternalApi
from machinery.context import RequestContext
from models.model import AppMode, AppModelConfig
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.console_runtime import (
    AgentConsoleConversationMissingError,
    AgentConsolePreviewDisabledError,
    AgentConsoleRuntime,
)
from services.agent.errors import AgentNotFoundError
from services.agent.workspace_service import AgentWorkspaceError
from services.app_generate_service import AppGenerateService
from services.errors.app_model_config import AppModelConfigBrokenError
from services.errors.conversation import ConversationCompletedError, ConversationNotExistsError
from services.errors.llm import InvokeRateLimitError
from tests.helpers.unit.model_factories import make_account, make_app
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever

_TENANT_ID = "tenant-1"
_PROVIDER_ID = "langgenius/openai/openai"
_MODEL_ID = "gpt-4o-mini"


class _ConsoleChatEndpoint(StrEnum):
    CHAT_MESSAGE = "chat_message"
    AGENT_CHAT_MESSAGE = "agent_chat_message"
    AGENT_BUILD_FINALIZE = "agent_build_finalize"


def _invoke_console_chat_endpoint_with_error(
    *,
    endpoint: _ConsoleChatEndpoint,
    error: Exception,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> object:
    """Invoke a public Console chat or finalization Resource.post against a failing engine boundary."""

    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    services = create_autospec(ApplicationServices, instance=True)
    app_generation = create_autospec(AppGenerateService, instance=True)
    app_generation.generate = fail
    agent_apps = create_autospec(AgentAppServices, instance=True)
    runtime = create_autospec(AgentConsoleRuntime, instance=True)
    runtime.generate_chat = fail
    runtime.finalize_build_chat = fail
    agent_apps.runtime = runtime
    services.app_generation = app_generation
    services.agent_apps = agent_apps
    monkeypatch.setitem(app.extensions, "application_services", services)

    context = RequestContext(
        request_id="console-chat-error",
        trace_id=None,
        account_id="account-1",
        active_workspace_id=_TENANT_ID,
    )
    empty_inputs: dict[str, object] = {}
    chat_payload: dict[str, object] = {"query": "hello", "inputs": empty_inputs, "response_mode": "streaming"}

    if endpoint is _ConsoleChatEndpoint.AGENT_BUILD_FINALIZE:
        finalize_resource = completion_module.AgentBuildChatFinalizeApi()
        with app.test_request_context():
            return unwrap(finalize_resource.post)(finalize_resource, context, uuid4())

    if endpoint is _ConsoleChatEndpoint.AGENT_CHAT_MESSAGE:
        agent_chat_resource = completion_module.AgentChatMessageApi()
        with app.test_request_context(json=chat_payload):
            return unwrap(agent_chat_resource.post)(agent_chat_resource, context, uuid4())

    chat_resource = completion_module.ChatMessageApi()
    with Session() as session, app.test_request_context(json=chat_payload):
        return unwrap(chat_resource.post)(
            chat_resource,
            session,
            _TENANT_ID,
            make_account(),
            make_app(mode=AppMode.CHAT),
        )


@pytest.mark.parametrize("endpoint", list(_ConsoleChatEndpoint))
@pytest.mark.parametrize(
    ("error", "expected_type", "description"),
    [
        (
            AgentConsoleConversationMissingError(),
            completion_module.AgentChatConversationNotFoundError,
            "Conversation Not Exists.",
        ),
        (AgentConsolePreviewDisabledError(), console_errors.AgentPreviewUnavailableError, None),
        (AgentAppNotFoundError(), AgentNotFoundError, "Agent not found."),
        (AgentNotFoundError(), AgentNotFoundError, "Agent not found."),
        (ConversationNotExistsError(), NotFound, "Conversation Not Exists."),
        (ConversationCompletedError(), console_errors.ConversationCompletedError, None),
        (AppModelConfigBrokenError(), console_errors.AppUnavailableError, None),
        (
            ProviderTokenNotInitError("missing credentials"),
            console_errors.ProviderNotInitializeError,
            "missing credentials",
        ),
        (QuotaExceededError(), console_errors.ProviderQuotaExceededError, None),
        (ModelCurrentlyNotSupportError(), console_errors.ProviderModelCurrentlyNotSupportError, None),
        (InvokeRateLimitError("too many requests"), InvokeRateLimitHttpError, "too many requests"),
        (
            InvokeAuthorizationError("secret provider detail"),
            console_errors.CompletionRequestError,
            "Incorrect API key provided",
        ),
        (InvokeBadRequestError("invalid model"), console_errors.CompletionRequestError, "invalid model"),
        (AgentBackendError("backend failed"), console_errors.CompletionRequestError, "backend failed"),
        (AgentBackendError(""), console_errors.CompletionRequestError, None),
        (
            console_errors.CompletionRequestError("existing error"),
            console_errors.CompletionRequestError,
            "existing error",
        ),
        (AgentAppGeneratorError("missing draft"), AgentAppGeneratorError, None),
        (
            AgentAppRuntimeRequestBuildError("invalid_runtime", "invalid runtime"),
            AgentAppRuntimeRequestBuildError,
            None,
        ),
        (ValueError("invalid args"), ValueError, None),
        (RuntimeError("unexpected"), InternalServerError, None),
    ],
)
def test_chat_and_finalization_share_console_error_mapping(
    endpoint: _ConsoleChatEndpoint,
    error: Exception,
    expected_type: type[Exception],
    description: str | None,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Public Console chat and finalization endpoints preserve Console errors and empty-error fallbacks."""
    with pytest.raises(expected_type) as caught:
        _invoke_console_chat_endpoint_with_error(endpoint=endpoint, error=error, app=app, monkeypatch=monkeypatch)
    if type(error) is expected_type:
        assert caught.value is error
    else:
        assert caught.value.__cause__ is error
    if isinstance(error, AgentBackendError) and not str(error):
        description = (
            "Build chat finalization failed."
            if endpoint is _ConsoleChatEndpoint.AGENT_BUILD_FINALIZE
            else "Agent request failed."
        )
    if description is not None:
        assert isinstance(caught.value, HTTPException)
        assert caught.value.description == description


@pytest.mark.parametrize("endpoint", list(_ConsoleChatEndpoint))
@pytest.mark.parametrize(
    ("error", "expected_finalization_description"),
    [
        (AgentWorkspaceError("binding unavailable"), "binding unavailable"),
        (AgentWorkspaceError(""), "Build chat finalization failed."),
    ],
)
def test_workspace_error_maps_to_completion_request_error_only_for_finalization(
    endpoint: _ConsoleChatEndpoint,
    error: AgentWorkspaceError,
    expected_finalization_description: str,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finalize maps synchronous workspace errors to 400; chat routes leave them as 500."""
    finalization = endpoint is _ConsoleChatEndpoint.AGENT_BUILD_FINALIZE
    expected_type: type[HTTPException] = console_errors.CompletionRequestError if finalization else InternalServerError
    with pytest.raises(expected_type) as caught:
        _invoke_console_chat_endpoint_with_error(endpoint=endpoint, error=error, app=app, monkeypatch=monkeypatch)
    assert caught.value.__cause__ is error
    if finalization:
        assert caught.value.description == expected_finalization_description


def _install_model_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace plugin-daemon I/O while retaining the production model validation objects."""
    provider = ProviderEntity(
        provider=_PROVIDER_ID,
        label=I18nObject(en_US="OpenAI"),
        supported_model_types=[ModelType.LLM],
        configurate_methods=[],
    )
    model = ModelWithProviderEntity(
        model=_MODEL_ID,
        label=I18nObject(en_US="GPT-4o mini"),
        model_type=ModelType.LLM,
        fetch_from=FetchFrom.PREDEFINED_MODEL,
        model_properties={ModelPropertyKey.MODE: "chat"},
        status=ModelStatus.ACTIVE,
        provider=SimpleModelProviderEntity(provider),
    )
    assembly = PluginModelAssembly(tenant_id=_TENANT_ID)
    configurations = ProviderConfigurations(tenant_id=_TENANT_ID)

    def get_providers() -> list[ProviderEntity]:
        return [provider]

    def get_configurations(tenant_id: str) -> ProviderConfigurations:
        assert tenant_id == _TENANT_ID
        return configurations

    def get_models(
        self: ProviderConfigurations, *, provider: str, model_type: ModelType
    ) -> list[ModelWithProviderEntity]:
        assert self is configurations
        assert provider == _PROVIDER_ID
        assert model_type == ModelType.LLM
        return [model]

    def create_assembly(*, tenant_id: str) -> PluginModelAssembly:
        assert tenant_id == _TENANT_ID
        return assembly

    monkeypatch.setattr(assembly.model_provider_factory, "get_providers", get_providers)
    monkeypatch.setattr(assembly.provider_manager, "get_configurations", get_configurations)
    monkeypatch.setattr(ProviderConfigurations, "get_models", get_models)
    monkeypatch.setattr(model_config_manager_module, "create_plugin_model_assembly", create_assembly)


def test_chat_message_rejects_empty_agent_tool_as_invalid_param(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    """The debugger HTTP path rejects malformed tools before generation starts."""
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        APP_DEFAULT_ACTIVE_REQUESTS=0,
        APP_MAX_ACTIVE_REQUESTS=0,
    )
    _install_model_discovery(monkeypatch)

    account = make_account(account_id=str(uuid4()))
    app_id = str(uuid4())
    stored_config = AppModelConfig(app_id=app_id, created_by=account.id, updated_by=account.id)
    app_model = make_app(
        app_id=app_id,
        tenant_id=_TENANT_ID,
        mode=AppMode.AGENT_CHAT,
        app_model_config_id=stored_config.id,
        max_active_requests=0,
        created_by=account.id,
    )
    sqlite_session.add_all([stored_config, app_model])
    sqlite_session.commit()

    class ChatMessageHttpResource(Resource):
        def post(self) -> ResponseReturnValue:
            # Admission is supplied by this harness; parsing, generation validation,
            # and HTTP error translation remain the real production path.
            return unwrap(completion_module.ChatMessageApi.post)(
                completion_module.ChatMessageApi(), sqlite_session, _TENANT_ID, account, app_model
            )

    http_app = Flask(__name__)
    http_app.config.update(TESTING=True)
    services = create_autospec(ApplicationServices, instance=True)
    services.app_generation = AppGenerateService(knowledge_retrieval=make_knowledge_retriever())
    http_app.extensions["application_services"] = services
    ExternalApi(http_app).add_resource(ChatMessageHttpResource, "/chat-messages")

    response = http_app.test_client().post(
        "/chat-messages",
        json={
            "inputs": {},
            "query": "hello",
            "response_mode": "streaming",
            "model_config": {
                "model": {
                    "provider": _PROVIDER_ID,
                    "name": _MODEL_ID,
                    "completion_params": {},
                },
                "agent_mode": {
                    "enabled": True,
                    "strategy": "router",
                    "tools": [{}],
                },
            },
        },
    )

    assert response.status_code == 400
    assert response.get_json() == {
        "code": "invalid_param",
        "message": "Each item in agent_mode.tools must be a non-empty object",
        "status": 400,
    }


class _PreviewGatePassedError(Exception):
    pass


def _post_agent_chat_message(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, draft_type: str
) -> tuple[int, dict[str, object] | None, bool]:
    account = make_account(account_id=str(uuid4()))
    app_model = make_app(app_id=str(uuid4()), tenant_id=_TENANT_ID, mode=AppMode.AGENT, created_by=account.id)
    sqlite_session.add(app_model)
    sqlite_session.commit()
    reached_conversation = False

    def resolve_conversation(**_: object) -> str:
        nonlocal reached_conversation
        reached_conversation = True
        raise _PreviewGatePassedError

    monkeypatch.setattr(completion_module, "_resolve_current_user_agent_debug_conversation_id", resolve_conversation)

    class ChatMessageHttpResource(Resource):
        def post(self) -> ResponseReturnValue:
            try:
                return unwrap(completion_module.ChatMessageApi.post)(
                    completion_module.ChatMessageApi(), sqlite_session, _TENANT_ID, account, app_model
                )
            except _PreviewGatePassedError:
                return {"result": "gate passed"}, 200

    http_app = Flask(__name__)
    http_app.config.update(TESTING=True)
    ExternalApi(http_app).add_resource(ChatMessageHttpResource, "/chat-messages")

    response = http_app.test_client().post(
        "/chat-messages",
        json={"inputs": {}, "query": "hello", "response_mode": "streaming", "draft_type": draft_type},
    )
    return response.status_code, response.get_json(), reached_conversation


def test_agent_preview_chat_is_rejected_when_preview_is_unavailable(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)

    status, body, reached_conversation = _post_agent_chat_message(sqlite_session, monkeypatch, "draft")

    assert status == 403
    assert body is not None
    assert body["code"] == "agent_preview_unavailable"
    assert not reached_conversation


@pytest.mark.parametrize(
    ("edition", "draft_type"),
    [
        (DeploymentEdition.COMMUNITY, "debug_build"),
        (DeploymentEdition.CLOUD, "draft"),
        (DeploymentEdition.ENTERPRISE, "draft"),
    ],
)
def test_agent_chat_passes_preview_gate(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    edition: DeploymentEdition,
    draft_type: str,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)

    status, _, reached_conversation = _post_agent_chat_message(sqlite_session, monkeypatch, draft_type)

    assert status == 200
    assert reached_conversation
