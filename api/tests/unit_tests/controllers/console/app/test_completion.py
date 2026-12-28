from __future__ import annotations

from collections.abc import Callable, Mapping
from enum import StrEnum
from http import HTTPStatus
from inspect import unwrap
from unittest.mock import create_autospec
from uuid import uuid4

import pytest
from dify_agent.protocol import RunFailureType
from flask import Flask
from flask.typing import ResponseReturnValue
from flask_restx import Resource
from sqlalchemy.orm import Session
from werkzeug.exceptions import BadRequest, HTTPException, InternalServerError, NotFound

from clients.agent_backend import (
    AgentBackendError,
    AgentBackendHTTPError,
    AgentBackendRunFailedError,
    AgentBackendStreamError,
    AgentBackendTransportError,
    AgentBackendValidationError,
)
from controllers.console.app import completion as completion_module
from controllers.console.app import error as console_errors
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.agent.workspace import AgentWorkspaceError
from core.app.app_config.easy_ui_based_app.model_config import manager as model_config_manager_module
from core.app.apps.agent_app.errors import AgentAppGeneratorError
from core.app.apps.agent_app.runtime_request_builder import AgentAppRuntimeRequestBuildError
from core.entities.model_entities import ModelStatus, ModelWithProviderEntity, SimpleModelProviderEntity
from core.entities.provider_configuration import ProviderConfigurations
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from core.logging.context import clear_request_context, get_request_id, get_trace_id, init_request_context
from core.plugin.impl.model_runtime_factory import PluginModelAssembly
from enums import DeploymentEdition
from extensions.application_services.agent import AgentAppServices
from extensions.ext_application_services import ApplicationServices
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import FetchFrom, ModelPropertyKey, ModelType
from graphon.model_runtime.entities.provider_entities import ProviderEntity
from graphon.model_runtime.errors.invoke import (
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeError,
)
from graphon.model_runtime.errors.invoke import (
    InvokeRateLimitError as ModelInvokeRateLimitError,
)
from libs.exception import RelayedHTTPError
from libs.external_api import ExternalApi
from machinery.context import RequestContext
from models.model import AppMode, AppModelConfig
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.console_runtime import (
    AgentConsoleBlockingUnsupportedError,
    AgentConsoleConversationMissingError,
    AgentConsolePreviewDisabledError,
    AgentConsoleRuntime,
)
from services.agent.errors import AgentNotFoundError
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
    resolved_conversation_id: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> object:
    """Invoke a public Console chat or finalization Resource.post against a failing engine boundary."""

    def fail(*_args: object, **kwargs: object) -> None:
        on_resolved = kwargs.get("on_conversation_resolved")
        if callable(on_resolved) and resolved_conversation_id is not None:
            on_resolved(resolved_conversation_id)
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
        with app.test_request_context(headers=headers):
            return unwrap(finalize_resource.post)(finalize_resource, context, uuid4())

    if endpoint is _ConsoleChatEndpoint.AGENT_CHAT_MESSAGE:
        agent_chat_resource = completion_module.AgentChatMessageApi()
        with app.test_request_context(json=chat_payload, headers=headers):
            return unwrap(agent_chat_resource.post)(agent_chat_resource, context, uuid4())

    chat_resource = completion_module.ChatMessageApi()
    with Session() as session, app.test_request_context(json=chat_payload, headers=headers):
        return unwrap(chat_resource.post)(
            chat_resource,
            session,
            make_account(),
            make_app(mode=AppMode.CHAT),
        )


@pytest.mark.parametrize(
    ("error", "expected_type", "description"),
    [
        (
            AgentConsoleConversationMissingError(),
            completion_module.AgentChatConversationNotFoundError,
            "Conversation Not Exists.",
        ),
        (AgentConsolePreviewDisabledError(), console_errors.AgentPreviewUnavailableError, None),
        (
            AgentConsoleBlockingUnsupportedError(),
            BadRequest,
            "Agent App only supports streaming response mode.",
        ),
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
        (InvokeError("invoke failed"), console_errors.CompletionRequestError, "invoke failed"),
        (AgentBackendError("backend failed"), console_errors.CompletionRequestError, "backend failed"),
        (
            AgentBackendRunFailedError("run-1", {}, message="run failed", reason="unknown"),
            console_errors.CompletionRequestError,
            "run failed (agent_run_id=run-1)",
        ),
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
def test_chat_generation_errors_translates_console_errors(
    error: Exception,
    expected_type: type[Exception],
    description: str | None,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Translate shared synchronous chat and finalization errors to Console HTTP exceptions."""
    with pytest.raises(expected_type) as caught:
        _invoke_console_chat_endpoint_with_error(
            endpoint=_ConsoleChatEndpoint.AGENT_CHAT_MESSAGE,
            error=error,
            app=app,
            monkeypatch=monkeypatch,
        )
    if type(error) is expected_type:
        assert caught.value is error
    else:
        assert caught.value.__cause__ is error
    if description is not None:
        assert isinstance(caught.value, HTTPException)
        assert caught.value.description == description


@pytest.mark.parametrize(
    ("endpoint", "error", "expected_type", "expected_description"),
    [
        pytest.param(
            _ConsoleChatEndpoint.CHAT_MESSAGE,
            AgentBackendError(""),
            console_errors.CompletionRequestError,
            "Agent request failed.",
            id="chat-empty-backend-error",
        ),
        pytest.param(
            _ConsoleChatEndpoint.AGENT_CHAT_MESSAGE,
            AgentBackendError(""),
            console_errors.CompletionRequestError,
            "Agent request failed.",
            id="agent-chat-empty-backend-error",
        ),
        pytest.param(
            _ConsoleChatEndpoint.AGENT_BUILD_FINALIZE,
            AgentBackendError(""),
            console_errors.CompletionRequestError,
            "Build chat finalization failed.",
            id="finalize-empty-backend-error",
        ),
        pytest.param(
            _ConsoleChatEndpoint.CHAT_MESSAGE,
            AgentWorkspaceError("binding unavailable"),
            InternalServerError,
            None,
            id="chat-workspace-error-stays-500",
        ),
        pytest.param(
            _ConsoleChatEndpoint.AGENT_CHAT_MESSAGE,
            AgentWorkspaceError("binding unavailable"),
            InternalServerError,
            None,
            id="agent-chat-workspace-error-stays-500",
        ),
        pytest.param(
            _ConsoleChatEndpoint.AGENT_BUILD_FINALIZE,
            AgentWorkspaceError("binding unavailable"),
            console_errors.CompletionRequestError,
            "binding unavailable",
            id="finalize-workspace-error-maps-400",
        ),
        pytest.param(
            _ConsoleChatEndpoint.AGENT_BUILD_FINALIZE,
            AgentWorkspaceError(""),
            console_errors.CompletionRequestError,
            "Build chat finalization failed.",
            id="finalize-empty-workspace-error-fallback",
        ),
    ],
)
def test_console_chat_endpoints_apply_endpoint_specific_error_contracts(
    endpoint: _ConsoleChatEndpoint,
    error: Exception,
    expected_type: type[HTTPException],
    expected_description: str | None,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify endpoint-specific empty backend fallbacks and workspace error translation across routes."""
    with pytest.raises(expected_type) as caught:
        _invoke_console_chat_endpoint_with_error(endpoint=endpoint, error=error, app=app, monkeypatch=monkeypatch)
    assert caught.value.__cause__ is error
    if expected_description is not None:
        assert caught.value.description == expected_description


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_code", "expected_message"),
    [
        pytest.param(
            ModelInvokeRateLimitError("Provider rate limit exceeded"),
            429,
            "rate_limit_error",
            "Provider rate limit exceeded",
            id="model-rate-limit-custom-description",
        ),
        pytest.param(
            ModelInvokeRateLimitError(),
            429,
            "rate_limit_error",
            "Rate Limit Error",
            id="model-rate-limit-default-description",
        ),
        pytest.param(
            AgentBackendHTTPError(
                "Agent backend HTTP 503: Upstream overloaded",
                status_code=503,
                detail={"code": "backend_unavailable", "message": "Upstream overloaded"},
            ),
            503,
            "backend_unavailable",
            "Agent backend HTTP 503: Upstream overloaded",
            id="http-503-envelope",
        ),
        pytest.param(
            AgentBackendHTTPError("Agent backend HTTP 429: Too many runs", status_code=429, detail="Too many runs"),
            429,
            "agent_backend_error",
            "Agent backend HTTP 429: Too many runs",
            id="http-429-string-detail",
        ),
        pytest.param(
            AgentBackendHTTPError("Agent backend HTTP 200", status_code=200, detail=[]),
            502,
            "agent_backend_error",
            "Agent backend HTTP 200",
            id="http-2xx-downgraded-to-502",
        ),
        pytest.param(
            AgentBackendHTTPError("", status_code=503, detail={"code": "backend_unavailable"}),
            503,
            "backend_unavailable",
            "Build chat finalization failed.",
            id="http-empty-message-fallback",
        ),
        pytest.param(
            AgentBackendStreamError("SSE stream ended before a terminal event"),
            502,
            "agent_backend_error",
            "SSE stream ended before a terminal event",
            id="stream-error",
        ),
        pytest.param(
            AgentBackendTransportError("connection reset"),
            502,
            "agent_backend_error",
            "connection reset",
            id="transport-error",
        ),
        pytest.param(
            AgentBackendValidationError("Agent backend request or response validation failed", detail=[]),
            502,
            "agent_backend_error",
            "Agent backend request or response validation failed",
            id="validation-error",
        ),
        pytest.param(
            AgentBackendRunFailedError(
                "run-1",
                {},
                message="Run limit exceeded",
                error_type=RunFailureType.AGENT_RUN_LIMIT_EXCEEDED,
            ),
            400,
            RunFailureType.AGENT_RUN_LIMIT_EXCEEDED.value,
            "Run limit exceeded (agent_run_id=run-1)",
            id="run-limit-exceeded",
        ),
    ],
)
def test_chat_generation_errors_relays_downstream_backend_failures_with_correlation_ids(
    error: Exception,
    expected_status: int,
    expected_code: str,
    expected_message: str,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Relay model rate limits and Agent backend failures with status, code, and correlation details."""
    init_request_context()
    try:
        expected_details = {
            "conversation_id": "build-conv-1",
            "trace_id": "ext-trace-1",
            "request_id": get_request_id(),
        }
        with pytest.raises(RelayedHTTPError) as caught:
            _invoke_console_chat_endpoint_with_error(
                endpoint=_ConsoleChatEndpoint.AGENT_BUILD_FINALIZE,
                error=error,
                app=app,
                monkeypatch=monkeypatch,
                resolved_conversation_id="build-conv-1",
                headers={"X-Trace-Id": "ext-trace-1"},
            )
        assert caught.value.__cause__ is error
        assert caught.value.code == expected_status
        assert caught.value.error_code == expected_code
        assert caught.value.data == {
            "code": expected_code,
            "status": expected_status,
            "message": expected_message,
            "details": expected_details,
        }
    finally:
        clear_request_context()


def test_chat_generation_errors_relay_details_follow_available_correlation_context(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fall back to internal trace_id when header is absent, and omit details when no IDs exist."""
    error = AgentBackendStreamError("")
    init_request_context()
    try:
        expected_internal_trace = get_trace_id()
        expected_request_id = get_request_id()
        with pytest.raises(RelayedHTTPError) as caught:
            _invoke_console_chat_endpoint_with_error(
                endpoint=_ConsoleChatEndpoint.AGENT_CHAT_MESSAGE,
                error=error,
                app=app,
                monkeypatch=monkeypatch,
            )
        assert caught.value.data == {
            "code": "agent_backend_error",
            "status": 502,
            "message": "Agent request failed.",
            "details": {
                "trace_id": expected_internal_trace,
                "request_id": expected_request_id,
            },
        }
    finally:
        clear_request_context()

    with pytest.raises(RelayedHTTPError) as no_details_caught:
        _invoke_console_chat_endpoint_with_error(
            endpoint=_ConsoleChatEndpoint.AGENT_BUILD_FINALIZE,
            error=AgentBackendTransportError("upstream unavailable"),
            app=app,
            monkeypatch=monkeypatch,
        )
    assert no_details_caught.value.data == {
        "code": "agent_backend_error",
        "status": 502,
        "message": "upstream unavailable",
    }


def test_agent_build_chat_finalize_rejects_malformed_json_as_bad_request(
    app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Malformed JSON bodies fail request parsing with 400 BadRequest before entering error translation."""
    services = create_autospec(ApplicationServices, instance=True)
    agent_apps = create_autospec(AgentAppServices, instance=True)
    runtime = create_autospec(AgentConsoleRuntime, instance=True)
    runtime.finalize_build_chat.side_effect = AssertionError("must not invoke runtime on malformed JSON")
    agent_apps.runtime = runtime
    services.agent_apps = agent_apps
    monkeypatch.setitem(app.extensions, "application_services", services)

    context = RequestContext(
        request_id="finalize-bad-json",
        trace_id=None,
        account_id="account-1",
        active_workspace_id=_TENANT_ID,
    )
    resource = completion_module.AgentBuildChatFinalizeApi()
    with (
        app.test_request_context(data="{invalid", content_type="application/json"),
        pytest.raises(BadRequest),
    ):
        unwrap(resource.post)(resource, context, uuid4())
    runtime.finalize_build_chat.assert_not_called()


def test_agent_build_chat_finalize_reports_missing_runtime_app(
    app: Flask, monkeypatch: pytest.MonkeyPatch, account_application_services: ApplicationServices
) -> None:
    """Map the runtime's failure to resolve an Agent App in the admitted workspace to a 404."""
    context = RequestContext(
        request_id="finalize", trace_id=None, account_id=str(uuid4()), active_workspace_id=str(uuid4())
    )
    monkeypatch.setitem(app.extensions, "application_services", account_application_services)
    resource = completion_module.AgentBuildChatFinalizeApi()
    with app.test_request_context(), pytest.raises(AgentNotFoundError) as caught:
        unwrap(resource.post)(resource, context, uuid4())
    assert caught.value.code == HTTPStatus.NOT_FOUND
    assert isinstance(caught.value.__cause__, AgentAppNotFoundError)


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
                completion_module.ChatMessageApi(), sqlite_session, account, app_model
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
