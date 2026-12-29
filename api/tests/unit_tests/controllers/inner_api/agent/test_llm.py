"""Contract tests for the trusted Agent LLM streaming gateway."""

import json
import warnings
from collections.abc import Generator, Iterator
from copy import deepcopy
from dataclasses import dataclass, replace
from http import HTTPStatus
from typing import override
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskClient
from pydantic import JsonValue
from redis import Redis
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from controllers.inner_api import bp as inner_api_bp
from core.entities.provider_configuration import ProviderModelBundle
from core.errors.error import QuotaExceededError
from core.model_manager import ModelInstance
from core.plugin.impl.model import PluginModelClient
from core.plugin.impl.model_runtime import PluginModelRuntime
from core.plugin.plugin_service import PluginService
from enums import DeploymentEdition
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageTool,
    UserPromptMessage,
)
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from models.model import AppMode
from repositories.app_definition_query_repository import AppDefinitionQueryRepository
from services.agent.llm_inner_service import AgentLLMInnerService
from services.agent.llm_runtime_gateway import resolve_agent_media_prompt_messages
from services.entities.agent_llm_inner import (
    AgentLLMInvokeCaller,
    AgentLLMInvokeRequest,
    AgentLLMInvokeTarget,
)
from services.errors.agent_inner import AgentLLMModelNotFoundError
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.model_factories import make_app

_ROUTE = "/inner/api/agent/llm/invoke"
_HEADERS = {"X-Inner-Api-Key": "inner-key"}


def _request() -> AgentLLMInvokeRequest:
    """Build a valid runtime request whose App identity can be persisted by the harness."""
    return AgentLLMInvokeRequest(
        caller=AgentLLMInvokeCaller(
            invocation_id=str(uuid4()),
            agent_run_id=str(uuid4()),
            call_index=1,
            tenant_id=str(uuid4()),
            user_id=str(uuid4()),
            user_from="account",
            app_id=str(uuid4()),
            invoke_from="debugger",
            agent_mode="workflow_run",
            agent_config_version_kind="draft",
            trace_id="trace-1",
        ),
        target=AgentLLMInvokeTarget(
            provider="openai",
            model="gpt-test",
            prompt_messages=[UserPromptMessage(content="hello").model_dump(mode="json")],
            model_parameters={"temperature": 0.2},
            stream=True,
        ),
    )


class _ProviderClient(PluginModelClient):
    """Replace only external plugin-daemon invocation I/O; record the raw request boundary."""

    def __init__(self) -> None:
        super().__init__()
        self.chunks: list[LLMResultChunk] = []
        self.failure: Exception | None = None
        self.messages: list[list[PromptMessage]] = []
        self.identities: list[tuple[str, str | None, str | None]] = []

    @override
    def invoke_llm(
        self,
        tenant_id: str,
        user_id: str | None,
        plugin_id: str,
        provider: str,
        model: str,
        credentials: dict[str, object],
        prompt_messages: list[PromptMessage],
        model_parameters: dict[str, object] | None = None,
        tools: list[PromptMessageTool] | None = None,
        stop: list[str] | None = None,
        stream: bool = True,
        app_id: str | None = None,
        *,
        plugin_unique_identifier: str | None = None,
    ) -> Generator[LLMResultChunk]:
        del credentials, model_parameters, tools, stop, plugin_unique_identifier
        assert stream
        assert provider == "openai"
        assert plugin_id == "langgenius/openai"
        assert model == "gpt-test"
        self.messages.append(prompt_messages)
        self.identities.append((tenant_id, user_id, app_id))
        yield from self.chunks
        if self.failure is not None:
            raise self.failure


class _ModelResolver:
    """Use a real ModelInstance and replace external provider discovery only."""

    def __init__(self, provider: _ProviderClient, pool: QueuePool) -> None:
        self.provider = provider
        self.pool = pool
        self.requests: list[AgentLLMInvokeRequest] = []
        self.failure: Exception | None = None

    def resolve(self, request: AgentLLMInvokeRequest) -> ModelInstance:
        """Assemble a model for the admitted request or relay the injected provider error."""
        assert self.pool.checkedout() == 0, "App admission must release its session before provider resolution"
        self.requests.append(request)
        if self.failure is not None:
            raise self.failure
        config = make_model_config(provider=request.target.provider, model=request.target.model, mode="chat")
        provider_config = config.provider_model_bundle.configuration.model_copy(
            update={"tenant_id": request.caller.tenant_id}
        )
        model_runtime = PluginModelRuntime(
            tenant_id=request.caller.tenant_id,
            user_id=request.caller.user_id,
            client=self.provider,
            plugin_service=PluginService,
        )
        bundle = ProviderModelBundle(
            configuration=provider_config,
            model_type_instance=LargeLanguageModel(
                provider_schema=provider_config.provider, model_runtime=model_runtime
            ),
        )
        return ModelInstance(provider_model_bundle=bundle, model=request.target.model, credentials=config.credentials)


@dataclass(frozen=True)
class _Harness:
    client: FlaskClient
    request: AgentLLMInvokeRequest
    resolver: _ModelResolver
    provider: _ProviderClient


_INNER_LLM_APP: Flask | None = None


def _get_inner_llm_app() -> Flask:
    global _INNER_LLM_APP
    if _INNER_LLM_APP is None:
        app = Flask(__name__)
        app.config.update(TESTING=True, RESTX_ERROR_404_HELP=False)
        app.register_blueprint(inner_api_bp)
        _INNER_LLM_APP = app
    return _INNER_LLM_APP


def _flask_app(
    *, sqlite_session_factory: sessionmaker[Session], redis: RedisClientWrapper, service: AgentLLMInnerService
) -> Flask:
    """Install the real application-service graph with only the test's provider port replaced."""
    app = _get_inner_llm_app()
    app.extensions["application_services"] = replace(
        build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=DeploymentEdition.COMMUNITY,
            initialization_password="",
            redis=redis,
        ),
        agent_llm=service,
    )
    return app


@pytest.fixture
def harness(sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine) -> Iterator[_Harness]:
    """Seed a real App and wire the inner route to detached identity lookup and media preparation."""
    request = _request()
    with sqlite_session_factory.begin() as session:
        session.add(make_app(app_id=request.caller.app_id, tenant_id=request.caller.tenant_id, mode=AppMode.WORKFLOW))
    with (
        Redis() as connection,
        config_overrides_context(
            DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
            PLUGIN_DAEMON_KEY="plugin-daemon-key",
            INNER_API_KEY_FOR_PLUGIN=_HEADERS["X-Inner-Api-Key"],
        ),
    ):
        redis = RedisClientWrapper()
        redis.initialize(connection)
        provider = _ProviderClient()
        assert isinstance(sqlite_engine.pool, QueuePool)
        resolver = _ModelResolver(provider, sqlite_engine.pool)
        service = AgentLLMInnerService(
            get_app_identity=AppDefinitionQueryRepository(session_factory=sqlite_session_factory).get_runtime_identity,
            resolve_model=resolver.resolve,
            resolve_prompt_messages=resolve_agent_media_prompt_messages,
        )
        app = _flask_app(sqlite_session_factory=sqlite_session_factory, redis=redis, service=service)
        yield _Harness(app.test_client(), request, resolver, provider)


@pytest.mark.parametrize("requested_stream", [True, False])
def test_post_streams_plugin_compatible_envelope(harness: _Harness, requested_stream: bool) -> None:
    harness.request.target.stream = requested_stream
    harness.provider.chunks = [
        LLMResultChunk(
            model="gpt-test",
            delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="done", tool_calls=[])),
        )
    ]
    response = harness.client.post(_ROUTE, json=harness.request.model_dump(mode="json"), headers=_HEADERS)
    assert response.status_code == HTTPStatus.OK
    assert response.content_type == "text/event-stream"
    assert response.headers["Cache-Control"] == "no-cache"
    assert response.headers["X-Accel-Buffering"] == "no"
    data_line = response.get_data(as_text=True).strip().removeprefix("data: ")
    envelope = json.loads(data_line)
    assert envelope["code"] == 0
    assert envelope["data"]["delta"]["message"]["content"] == "done"
    assert harness.resolver.requests == [harness.request]
    assert harness.provider.identities == [
        (harness.request.caller.tenant_id, harness.request.caller.user_id, harness.request.caller.app_id)
    ]


@pytest.mark.parametrize("stream_error", [False, True], ids=["completed", "provider-error"])
def test_post_preserves_raw_prompts_without_serializing_them(
    harness: _Harness, stream_error: bool, caplog: pytest.LogCaptureFixture
) -> None:
    prompt_messages: list[dict[str, JsonValue]] = [
        {
            "role": "assistant",
            "content": "prior answer",
            "tool_calls": [],
        },
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": "search", "arguments": '{"query":"Dify"}'},
                }
            ],
            "provider_extension": {"thought_signature": "opaque"},
        },
        {
            "role": "tool",
            "content": "result",
            "name": "search",
            "tool_call_id": "call-1",
        },
        {
            "role": "user",
            "content": [
                {"type": "text", "data": "Inspect this image"},
                {
                    "type": "image",
                    "format": "png",
                    "url": "https://example.com/image.png",
                    "mime_type": "image/png",
                    "detail": "high",
                    "provider_extension": {"quality": "original"},
                },
            ],
        },
    ]
    harness.request.target.prompt_messages = prompt_messages
    original_prompt_messages = deepcopy(prompt_messages)
    usage = LLMUsage.from_metadata({"prompt_tokens": 11, "completion_tokens": 2, "total_price": "0.002"})
    chunks = [
        LLMResultChunk(
            model="gpt-test",
            system_fingerprint="fp-test",
            delta=LLMResultChunkDelta(index=index, message=AssistantPromptMessage(content=content)),
        )
        for index, content in enumerate(["Dify", " ready", ""])
    ]
    chunks[1].delta.message.tool_calls = [
        AssistantPromptMessage.ToolCall(
            id="call-2",
            type="function",
            function=AssistantPromptMessage.ToolCall.ToolCallFunction(name="search", arguments='{"query":"Dify"}'),
        )
    ]
    chunks[-1].delta.usage = usage
    chunks[-1].delta.finish_reason = "tool_calls"
    harness.provider.chunks = chunks[:2] if stream_error else chunks
    harness.provider.failure = ValueError("provider stream failed") if stream_error else None

    with warnings.catch_warnings(record=True) as recorded_warnings:
        warnings.simplefilter("always")
        response = harness.client.post(_ROUTE, json=harness.request.model_dump(mode="json"), headers=_HEADERS)
        envelopes = [
            json.loads(event.removeprefix("data: ")) for event in response.get_data(as_text=True).strip().split("\n\n")
        ]

    assert response.status_code == HTTPStatus.OK
    assert not any("PydanticSerializationUnexpectedValue" in str(warning.message) for warning in recorded_warnings)
    assert harness.resolver.requests[0].target.prompt_messages == original_prompt_messages
    assert harness.provider.messages == [original_prompt_messages]
    assert prompt_messages == original_prompt_messages

    successful_envelopes = envelopes[:-1] if stream_error else envelopes
    expected_chunks = chunks[:2] if stream_error else chunks
    assert len(successful_envelopes) == len(expected_chunks)
    for envelope, chunk in zip(successful_envelopes, expected_chunks, strict=True):
        assert envelope["code"] == 0
        assert envelope["message"] == ""
        assert "prompt_messages" not in envelope["data"]
        assert envelope["data"]["delta"] == chunk.delta.model_dump(mode="json")
        assert envelope["data"]["system_fingerprint"] == "fp-test"
        assert LLMResultChunk.model_validate(envelope["data"]).model == "gpt-test"
        # Graphon must have restored the raw history before the controller serializes.
        assert chunk.prompt_messages == original_prompt_messages
        assert all(isinstance(message, dict) for message in chunk.prompt_messages)

    if stream_error:
        assert envelopes[-1]["code"] == -500
        assert envelopes[-1]["data"] is None
        assert json.loads(envelopes[-1]["message"]) == {
            "error_type": "ValueError",
            "message": "provider stream failed",
        }
        caller = harness.resolver.requests[0].caller
        record = next(
            record for record in caplog.records if "Unexpected Agent LLM invocation failure" in record.message
        )
        for field in (
            f"agent_run_id={caller.agent_run_id}",
            f"invocation_id={caller.invocation_id}",
            f"app_id={caller.app_id}",
            "provider=openai",
            "model=gpt-test",
            f"trace_id={caller.trace_id}",
        ):
            assert field in record.message
        assert record.exc_info
        assert isinstance(record.exc_info[1], ValueError)
    else:
        assert envelopes[-1]["data"]["delta"]["usage"] == usage.model_dump(mode="json")
        assert envelopes[-1]["data"]["delta"]["finish_reason"] == "tool_calls"


def test_post_logs_unexpected_preparation_failure(harness: _Harness, caplog: pytest.LogCaptureFixture) -> None:
    error = RuntimeError("model resolution failed")
    harness.resolver.failure = error

    response = harness.client.post(_ROUTE, json=harness.request.model_dump(mode="json"), headers=_HEADERS)

    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    assert harness.resolver.requests == [harness.request]
    assert harness.provider.messages == []
    caller = harness.request.caller
    record = next(record for record in caplog.records if "Unexpected Agent LLM preparation failure" in record.message)
    for field in (
        f"agent_run_id={caller.agent_run_id}",
        f"invocation_id={caller.invocation_id}",
        f"app_id={caller.app_id}",
        "provider=openai",
        "model=gpt-test",
        f"trace_id={caller.trace_id}",
    ):
        assert field in record.message
    assert record.exc_info
    assert record.exc_info[1] is error


def test_post_rejects_invalid_body_before_model_resolution(harness: _Harness) -> None:
    response = harness.client.post(_ROUTE, json={"caller": {}}, headers=_HEADERS)
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json()["code"] == "invalid_request"
    assert harness.resolver.requests == []
    assert harness.provider.messages == []


def test_post_rejects_unauthenticated_request(harness: _Harness) -> None:
    response = harness.client.post(_ROUTE, json=harness.request.model_dump(mode="json"))
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert harness.resolver.requests == []
    assert harness.provider.messages == []


@pytest.mark.parametrize(
    ("identity", "status", "code", "message"),
    [
        ("missing-app", HTTPStatus.NOT_FOUND, "app_not_found", "App not found."),
        ("foreign-tenant", HTTPStatus.FORBIDDEN, "app_tenant_mismatch", "App does not belong to the caller tenant."),
    ],
)
def test_post_requires_owned_app_before_model_resolution(
    harness: _Harness, identity: str, status: HTTPStatus, code: str, message: str
) -> None:
    if identity == "missing-app":
        harness.request.caller.app_id = str(uuid4())
    else:
        harness.request.caller.tenant_id = str(uuid4())
    response = harness.client.post(_ROUTE, json=harness.request.model_dump(mode="json"), headers=_HEADERS)
    assert response.status_code == status
    assert response.get_json() == {"code": code, "message": message, "status": status}
    assert harness.resolver.requests == []
    assert harness.provider.messages == []


def test_post_rejects_invalid_managed_media_before_streaming(harness: _Harness) -> None:
    """Malformed managed references fail in the real media resolver before invoking the provider."""
    harness.request.target.prompt_messages = [
        {
            "role": "user",
            "content": [{"type": "image", "url": "dify-file://tool_file/invalid-reference", "mime_type": "image/png"}],
        }
    ]
    response = harness.client.post(_ROUTE, json=harness.request.model_dump(mode="json"), headers=_HEADERS)
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json() == {
        "code": "invalid_model_request",
        "message": "Invalid managed media reference",
        "status": HTTPStatus.BAD_REQUEST,
    }
    assert harness.resolver.requests == [harness.request]
    assert harness.provider.messages == []


def test_post_preserves_model_not_found_error(harness: _Harness) -> None:
    """A missing model reported by the model resolution boundary remains an HTTP 404."""
    harness.resolver.failure = AgentLLMModelNotFoundError("Model gpt-test does not exist for provider openai.")
    response = harness.client.post(_ROUTE, json=harness.request.model_dump(mode="json"), headers=_HEADERS)
    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.get_json() == {
        "code": "model_not_found",
        "message": "Model gpt-test does not exist for provider openai.",
        "status": HTTPStatus.NOT_FOUND,
    }
    assert harness.resolver.requests == [harness.request]
    assert harness.provider.messages == []


def test_post_preserves_preflight_quota_failure(harness: _Harness) -> None:
    harness.resolver.failure = QuotaExceededError("Insufficient AI Credits.")
    response = harness.client.post(_ROUTE, json=harness.request.model_dump(mode="json"), headers=_HEADERS)
    assert response.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert response.get_json() == {
        "code": "agent_llm_quota_exceeded",
        "message": "Insufficient AI Credits.",
        "status": HTTPStatus.TOO_MANY_REQUESTS,
    }
    assert harness.resolver.requests == [harness.request]
    assert harness.provider.messages == []


def test_post_preserves_stream_quota_failure(harness: _Harness) -> None:
    harness.provider.failure = QuotaExceededError("Insufficient hosted model quota remaining.")
    response = harness.client.post(_ROUTE, json=harness.request.model_dump(mode="json"), headers=_HEADERS)
    envelope = json.loads(response.get_data(as_text=True).strip().removeprefix("data: "))
    error = json.loads(envelope["message"])
    assert response.status_code == HTTPStatus.OK
    assert envelope["code"] == -429
    assert error == {
        "error_type": "AgentLLMQuotaExceededError",
        "message": "Insufficient hosted model quota remaining.",
    }
