"""Dify API provider for Pydantic AI LLM adapters.

The Pydantic AI provider represents API/plugin transport identity. Business
model provider names such as ``openai`` are request-level model identity and are
passed by ``DifyLLMAdapterModel`` for each invocation instead of being stored on
this provider.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from itertools import count
from typing import NoReturn, Protocol, cast
from uuid import NAMESPACE_URL, uuid5

import httpx
from graphon.model_runtime.entities.llm_entities import LLMResultChunk
from graphon.model_runtime.entities.message_entities import PromptMessage, PromptMessageTool
from pydantic import BaseModel
from typing_extensions import override

from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError, UnexpectedModelBehavior, UserError
from pydantic_ai.providers import Provider
from pydantic_ai.settings import Timeout

from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.plugin_daemon_transport import (
    decode_plugin_daemon_error_payload,
    to_plugin_daemon_jsonable,
    unwrap_plugin_daemon_error,
)


class DifyLLMClient(Protocol):
    """Transport contract consumed by the Pydantic AI model adapter."""

    http_client: httpx.AsyncClient

    def iter_llm_result_chunks(
        self,
        *,
        provider: str,
        model: str,
        prompt_messages: list[PromptMessage],
        model_parameters: dict[str, object],
        tools: list[PromptMessageTool] | None,
        stop: list[str] | None,
        stream: bool,
        timeout: int | float | Timeout | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> AsyncGenerator[LLMResultChunk, None]:
        """Yield chunks while holding an active gateway HTTP stream.

        Callers stopping before exhaustion must await the generator's ``aclose()``.
        """
        ...


class PluginDaemonBasicResponse(BaseModel):
    code: int
    message: str
    data: object | None = None


@dataclass(slots=True)
class DifyApiLLMClient:
    """HTTP client for the API-owned Agent LLM metering gateway."""

    plugin_id: str
    inner_api_url: str
    inner_api_key: str = field(repr=False)
    execution_context: DifyExecutionContextLayerConfig
    agent_run_id: str
    http_client: httpx.AsyncClient = field(repr=False)
    _call_counter: count[int] = field(default_factory=lambda: count(1), init=False, repr=False)

    def __post_init__(self) -> None:
        self.inner_api_url = self.inner_api_url.rstrip("/")

    async def iter_llm_result_chunks(
        self,
        *,
        provider: str,
        model: str,
        prompt_messages: list[PromptMessage],
        model_parameters: dict[str, object],
        tools: list[PromptMessageTool] | None,
        stop: list[str] | None,
        stream: bool,
        timeout: int | float | Timeout | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> AsyncGenerator[LLMResultChunk, None]:
        call_index = next(self._call_counter)
        invocation_id = str(uuid5(NAMESPACE_URL, f"dify-agent:{self.agent_run_id}:llm:{call_index}"))
        context = self.execution_context
        missing = [
            field_name
            for field_name, value in (
                ("user_id", context.user_id),
                ("user_from", context.user_from),
                ("app_id", context.app_id),
            )
            if value is None
        ]
        if missing:
            raise UserError(f"Agent LLM Gateway requires execution context fields: {', '.join(missing)}")

        # Application tracing policy and internal Agent Call credentials belong
        # to the runtime/collector, not the strict metering-gateway caller DTO.
        caller = context.model_dump(
            mode="json",
            exclude={"tracing", "temporary_call", "agent_call_authority"},
        )
        caller.update(
            {
                "invocation_id": invocation_id,
                "agent_run_id": self.agent_run_id,
                "call_index": call_index,
            }
        )
        provider_id = provider if provider.count("/") == 2 else f"{self.plugin_id}/{provider}"
        payload = to_plugin_daemon_jsonable(
            {
                "caller": caller,
                "target": {
                    "provider": provider_id,
                    "model": model,
                    "prompt_messages": prompt_messages,
                    "model_parameters": model_parameters,
                    "tools": tools,
                    "stop": stop,
                    "stream": stream,
                },
            }
        )
        url = f"{self.inner_api_url}/inner/api/agent/llm/invoke"
        headers = {
            **(extra_headers or {}),
            "X-Inner-Api-Key": self.inner_api_key,
            "Content-Type": "application/json",
        }

        try:
            primary_error: BaseException | None = None
            try:
                async with self.http_client.stream(
                    "POST",
                    url,
                    headers=headers,
                    json=payload,
                    timeout=timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT,
                ) as response:
                    try:
                        if response.is_error:
                            body = (await response.aread()).decode("utf-8", errors="replace")
                            _raise_agent_gateway_http_error(
                                model_name=model,
                                status_code=response.status_code,
                                body=body,
                            )

                        async for raw_line in response.aiter_lines():
                            line = raw_line.strip()
                            if not line:
                                continue
                            if line.startswith("data:"):
                                line = line[5:].strip()
                            wrapped = PluginDaemonBasicResponse.model_validate_json(line)
                            if wrapped.code != 0:
                                error = decode_plugin_daemon_error_payload(wrapped.message)
                                if error is not None:
                                    resolved_error = unwrap_plugin_daemon_error(
                                        error_type=error["error_type"],
                                        message=error["message"],
                                    )
                                    _raise_plugin_daemon_error(
                                        model_name=model,
                                        error_type=resolved_error["error_type"],
                                        message=resolved_error["message"],
                                        body=resolved_error,
                                    )
                                raise ModelAPIError(model, wrapped.message)
                            if wrapped.data is None:
                                raise UnexpectedModelBehavior("Agent LLM Gateway returned an empty stream item")
                            yield LLMResultChunk.model_validate(wrapped.data)
                    except BaseException as exc:
                        if not isinstance(exc, GeneratorExit):
                            primary_error = exc
                        raise
            except Exception as close_error:
                # HTTPX closes on context exit; keep read failures and cancellation ahead of cleanup errors.
                if primary_error is None or close_error is primary_error:
                    raise
                primary_error.add_note(f"Closing the Dify LLM stream also failed: {close_error!r}")
                raise primary_error
        except (httpx.InvalidURL, httpx.UnsupportedProtocol) as exc:
            raise UserError(f"Agent LLM Gateway is misconfigured: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise ModelHTTPError(
                504, model, "Agent LLM Gateway timed out", provider_error_type=type(exc).__name__
            ) from exc
        except httpx.RequestError as exc:
            raise ModelHTTPError(503, model, f"Agent LLM Gateway request failed: {exc}") from exc


@dataclass(slots=True, kw_only=True)
class DifyApiLLMProvider(Provider[DifyLLMClient]):
    """Pydantic AI provider backed by Dify API's metered model gateway."""

    plugin_id: str
    inner_api_url: str
    inner_api_key: str = field(repr=False)
    execution_context: DifyExecutionContextLayerConfig
    agent_run_id: str
    http_client: httpx.AsyncClient = field(repr=False)
    _client: DifyLLMClient = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.inner_api_url = self.inner_api_url.rstrip("/")
        self._client = DifyApiLLMClient(
            plugin_id=self.plugin_id,
            inner_api_url=self.inner_api_url,
            inner_api_key=self.inner_api_key,
            execution_context=self.execution_context,
            agent_run_id=self.agent_run_id,
            http_client=self.http_client,
        )

    @override
    def _set_http_client(  # type: ignore[override]  # pyrefly: ignore[bad-override]
        self, http_client: httpx.AsyncClient
    ) -> None:
        self._client.http_client = http_client

    @property
    @override
    def name(self) -> str:
        return f"DifyAPI/{self.plugin_id}"

    @property
    @override
    def base_url(self) -> str:
        return self.inner_api_url

    @property
    @override
    def client(self) -> DifyLLMClient:
        return self._client


def _raise_agent_gateway_http_error(*, model_name: str, status_code: int, body: str) -> NoReturn:
    message = body or f"Agent LLM Gateway returned HTTP {status_code}"
    code = None
    error_type = None
    try:
        payload = cast(object, json.loads(body))
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        typed_payload = cast(dict[str, object], payload)
        if isinstance(error_code := typed_payload.get("code"), str):
            code = error_code
        if isinstance(kind := typed_payload.get("error_type"), str):
            error_type = kind
        candidate = typed_payload.get("message") or typed_payload.get("description")
        if isinstance(candidate, str) and candidate:
            message = candidate
    raise ModelHTTPError(status_code, model_name, message, provider_error_code=code, provider_error_type=error_type)


def _raise_plugin_daemon_error(
    *,
    model_name: str,
    error_type: str,
    message: str,
    status_code: int | None = None,
    body: object | None = None,
) -> NoReturn:
    http_error_body = body or {"error_type": error_type, "message": message}

    match error_type:
        case "PluginDaemonUnauthorizedError" | "InvokeAuthorizationError":
            raise ModelHTTPError(status_code or 401, model_name, http_error_body)
        case "PluginPermissionDeniedError":
            raise ModelHTTPError(status_code or 403, model_name, http_error_body)
        case (
            "PluginDaemonBadRequestError"
            | "InvokeBadRequestError"
            | "CredentialsValidateFailedError"
            | "PluginUniqueIdentifierError"
        ):
            raise ModelHTTPError(status_code or 400, model_name, http_error_body)
        case "EndpointSetupFailedError" | "TriggerProviderCredentialValidationError":
            raise UserError(message)
        case "PluginDaemonNotFoundError" | "PluginNotFoundError":
            raise ModelHTTPError(status_code or 404, model_name, http_error_body)
        case "InvokeRateLimitError":
            raise ModelHTTPError(status_code or 429, model_name, http_error_body)
        case "AgentLLMQuotaExceededError" | "QuotaExceededError":
            raise ModelHTTPError(status_code or 429, model_name, http_error_body)
        case "PluginDaemonInternalServerError" | "PluginDaemonInnerError":
            raise ModelHTTPError(status_code or 500, model_name, http_error_body)
        case "InvokeConnectionError" | "InvokeServerUnavailableError":
            raise ModelHTTPError(status_code or 503, model_name, http_error_body)
        case _:
            raise ModelAPIError(model_name, f"{error_type}: {message}", provider_error_type=error_type)
