import inspect
import json
import logging
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, cast
from urllib.parse import unquote

import httpx
from pydantic import BaseModel, ValidationError
from yarl import URL

from clients.plugin.errors import PluginNotImplementedError
from configs import dify_config
from core.helper.http_client_pooling import get_pooled_http_client
from core.plugin.endpoint.exc import EndpointSetupFailedError
from core.plugin.entities.plugin_daemon import (
    PluginDaemonBasicResponse,
    PluginDaemonError,
    PluginDaemonInnerError,
    PluginDaemonRawResponse,
    PluginListResponse,
)
from core.plugin.impl.exc import (
    PluginDaemonBadRequestError,
    PluginDaemonClientSideError,
    PluginDaemonInternalServerError,
    PluginDaemonNotFoundError,
    PluginDaemonUnauthorizedError,
    PluginInvokeError,
    PluginLLMPollingUnsupportedError,
    PluginNotFoundError,
    PluginPermissionDeniedError,
    PluginRuntimeError,
    PluginUniqueIdentifierError,
)
from core.trigger.errors import (
    EventIgnoreError,
    TriggerInvokeError,
    TriggerPluginInvokeError,
    TriggerProviderCredentialValidationError,
)
from graphon.model_runtime.errors.invoke import (
    InvokeAuthorizationError,
    InvokeBadRequestError,
    InvokeConnectionError,
    InvokeRateLimitError,
    InvokeServerUnavailableError,
)
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError

plugin_daemon_inner_api_baseurl = URL(str(dify_config.PLUGIN_DAEMON_URL))
_plugin_daemon_timeout_config = cast(
    float | httpx.Timeout | None,
    getattr(dify_config, "PLUGIN_DAEMON_TIMEOUT", 600.0),
)
plugin_daemon_request_timeout: httpx.Timeout | None
match _plugin_daemon_timeout_config:
    case None:
        plugin_daemon_request_timeout = None
    case httpx.Timeout():
        plugin_daemon_request_timeout = _plugin_daemon_timeout_config
    case _:
        plugin_daemon_request_timeout = httpx.Timeout(_plugin_daemon_timeout_config)

_plugin_daemon_request_timeout_override: ContextVar[httpx.Timeout | None] = ContextVar(
    "plugin_daemon_request_timeout_override",
    default=None,
)

logger = logging.getLogger(__name__)

PLUGIN_DAEMON_MAX_PATH_LENGTH = 4096
PLUGIN_DAEMON_MAX_PATH_DECODE_DEPTH = 8

# Provider plugins (e.g. Tongyi/DashScope) sometimes forward the SDK's
# ServiceUnavailableError while embedding HTTP 429 in the message instead of
# raising InvokeRateLimitError. Remap those mislabels at the plugin boundary.
_PROVIDER_RATE_LIMIT_MISLABEL_TYPES = frozenset(
    {
        "ServiceUnavailableError",
        InvokeServerUnavailableError.__name__,
    }
)
_PROVIDER_HTTP_429_MARKERS = (
    "status code: 429",
    "status_code: 429",
    "status code 429",
    "http 429",
)


def _plugin_invoke_error_message(error_object: Mapping[str, Any]) -> str | None:
    """Return the plugin invoke detail string when present.

    Preconditions: ``error_object`` is the decoded PluginInvokeError payload.
    Postconditions: returns the ``message`` field only when it is a ``str``.
    """
    message = error_object.get("message")
    return message if isinstance(message, str) else None


def _indicates_provider_http_429(message: str | None) -> bool:
    """Detect provider payloads that report an HTTP 429 rate limit.

    Preconditions: ``message`` is the plugin-provided detail string or ``None``.
    Postconditions: True only when the text reports HTTP 429 / rate limiting;
    unrelated unavailable errors stay False.
    """
    if message is None:
        return False
    normalized = message.casefold()
    if any(marker in normalized for marker in _PROVIDER_HTTP_429_MARKERS):
        return True
    return "429" in normalized and "rate limit" in normalized

_httpx_client: httpx.Client = get_pooled_http_client(
    "plugin_daemon",
    lambda: httpx.Client(limits=httpx.Limits(max_keepalive_connections=50, max_connections=100), trust_env=False),
)


@contextmanager
def use_plugin_daemon_request_timeout(timeout_seconds: float) -> Generator[None]:
    """Temporarily shorten plugin-daemon requests made in the current context."""
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be greater than zero")

    token = _plugin_daemon_request_timeout_override.set(httpx.Timeout(timeout_seconds))
    try:
        yield
    finally:
        _plugin_daemon_request_timeout_override.reset(token)


def _get_plugin_daemon_request_timeout() -> httpx.Timeout | None:
    return _plugin_daemon_request_timeout_override.get() or plugin_daemon_request_timeout


def _normalize_plugin_daemon_response_for_type(json_response: Any, type_: type[object]) -> Any:
    if type_ is not PluginListResponse:
        return json_response

    if isinstance(json_response, list):
        return {
            "code": 0,
            "message": "",
            "data": {"list": json_response, "total": len(json_response)},
        }

    if isinstance(json_response, dict):
        data = json_response.get("data")
        if isinstance(data, list):
            return {
                **json_response,
                "data": {"list": data, "total": len(data)},
            }

    return json_response


class BasePluginClient:
    def __init__(
        self,
        *,
        plugin_unique_identifier: str | None = None,
        httpx_client: httpx.Client | None = None,
    ) -> None:
        """
        :param plugin_unique_identifier: identifier forwarded to the plugin dispatch headers
        :param httpx_client: real ``httpx.Client`` to use for plugin daemon calls. Callers that
            need to observe the wire traffic (tests, custom transports) inject one here instead
            of relying on the module level pooled client.
        """
        if plugin_unique_identifier == "":
            raise ValueError("Plugin unique identifier must not be empty")
        self._plugin_unique_identifier = plugin_unique_identifier
        self._httpx_client_override = httpx_client

    @property
    def _http_client(self) -> httpx.Client:
        """The client used to talk to the plugin daemon: injected one, else the pooled one."""

        return self._httpx_client_override if self._httpx_client_override is not None else _httpx_client

    def _request(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        data: bytes | dict[str, Any] | str | None = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """
        Make a request to the plugin daemon inner API.
        """
        url, headers, prepared_data, params, files = self._prepare_request(path, headers, data, params, files)

        request_kwargs: dict[str, Any] = {
            "method": method,
            "url": url,
            "headers": headers,
            "params": params,
            "files": files,
            "timeout": _get_plugin_daemon_request_timeout(),
        }
        if isinstance(prepared_data, dict):
            request_kwargs["data"] = prepared_data
        elif prepared_data is not None:
            request_kwargs["content"] = prepared_data

        try:
            response = self._http_client.request(**request_kwargs)
        except httpx.RequestError as caught_error:
            logger.exception("Request to Plugin Daemon Service failed")
            raise PluginDaemonInnerError(code=-500, message="Request to Plugin Daemon Service failed") from caught_error

        return response

    def _prepare_request(
        self,
        path: str,
        headers: dict[str, str] | None,
        data: bytes | dict[str, Any] | str | None,
        params: dict[str, Any] | None,
        files: dict[str, Any] | None,
    ) -> tuple[str, dict[str, str], bytes | dict[str, Any] | str | None, dict[str, Any] | None, dict[str, Any] | None]:
        if len(path) > PLUGIN_DAEMON_MAX_PATH_LENGTH:
            raise ValueError(f"Invalid plugin daemon path: path length exceeds {PLUGIN_DAEMON_MAX_PATH_LENGTH}")

        decoded_path = path
        for _ in range(PLUGIN_DAEMON_MAX_PATH_DECODE_DEPTH):
            next_decoded_path = unquote(decoded_path)
            if next_decoded_path == decoded_path:
                break
            decoded_path = next_decoded_path
        else:
            raise ValueError("Invalid plugin daemon path: path is too deeply encoded")

        if any(seg == ".." for seg in decoded_path.split("/")):
            raise ValueError(f"Invalid plugin daemon path: traversal sequence detected in {path!r}")
        url = plugin_daemon_inner_api_baseurl / path
        prepared_headers = dict(headers or {})
        prepared_headers["X-Api-Key"] = dify_config.PLUGIN_DAEMON_KEY
        prepared_headers.setdefault("Accept-Encoding", "gzip, deflate, br")

        from services.plugin.dispatch_identity import prepare_dispatch_identity

        prepare_dispatch_identity(path, prepared_headers, self._plugin_unique_identifier)

        # Inject traceparent header for distributed tracing
        self._inject_trace_headers(prepared_headers)

        prepared_data: bytes | dict[str, Any] | str | None = (
            data if isinstance(data, (bytes, str, dict)) or data is None else None
        )
        if isinstance(data, dict):
            prepared_data = json.dumps(data) if prepared_headers.get("Content-Type") == "application/json" else data

        return str(url), prepared_headers, prepared_data, params, files

    def _inject_trace_headers(self, headers: dict[str, str]) -> None:
        """
        Inject W3C traceparent header for distributed tracing.

        This ensures trace context is propagated to plugin daemon even if
        HTTPXClientInstrumentor doesn't cover module-level httpx functions.
        """
        if not dify_config.ENABLE_OTEL:
            return

        import contextlib

        # Skip if already present (case-insensitive check)
        for key in headers:
            if key.lower() == "traceparent":
                return

        # Inject traceparent - works as fallback when OTEL instrumentation doesn't cover this call
        with contextlib.suppress(Exception):
            from core.helper.trace_id_helper import generate_traceparent_header

            traceparent = generate_traceparent_header()
            if traceparent:
                headers["traceparent"] = traceparent

    def _stream_request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        data: bytes | dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> Generator[str]:
        """
        Make a stream request to the plugin daemon inner API
        """
        url, headers, prepared_data, params, files = self._prepare_request(path, headers, data, params, files)

        stream_kwargs: dict[str, Any] = {
            "method": method,
            "url": url,
            "headers": headers,
            "params": params,
            "files": files,
            "timeout": _get_plugin_daemon_request_timeout(),
        }
        if isinstance(prepared_data, dict):
            stream_kwargs["data"] = prepared_data
        elif prepared_data is not None:
            stream_kwargs["content"] = prepared_data

        try:
            with self._http_client.stream(**stream_kwargs) as response:
                response.raise_for_status()
                # httpx.Response.iter_lines() yields already decoded str; decode nothing here.
                for raw_line in response.iter_lines():
                    if not raw_line:
                        continue
                    line = raw_line.strip()
                    if line.startswith(":"):
                        continue
                    if line.startswith("data:"):
                        line = line[5:].strip()
                    if line:
                        yield line
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            description = f"Plugin daemon returned HTTP {status}"
            if status < 500:
                raise PluginDaemonClientSideError(description=description) from exc
            raise PluginDaemonInternalServerError(description=description) from exc
        except httpx.RequestError as exc:
            logger.exception("Stream request to Plugin Daemon Service failed")
            raise PluginDaemonInnerError(code=-500, message="Request to Plugin Daemon Service failed") from exc

    def _stream_request_with_model[T: BaseModel | dict[str, Any] | list[Any] | bool | str](
        self,
        method: str,
        path: str,
        type_: type[T],
        headers: dict[str, str] | None = None,
        data: bytes | dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> Generator[T]:
        """
        Make a stream request to the plugin daemon inner API and yield the response as a model.
        """
        for line in self._stream_request(method, path, params, headers, data, files):
            yield type_(**json.loads(line))  # type: ignore

    def _request_with_model[T: BaseModel | dict[str, Any] | list[Any] | bool | str](
        self,
        method: str,
        path: str,
        type_: type[T],
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> T:
        """
        Make a request to the plugin daemon inner API and return the response as a model.
        """
        response = self._request(method, path, headers, data, params, files)
        return type_(**response.json())  # type: ignore[return-value]

    def _request_with_plugin_daemon_response[T: BaseModel | dict[str, Any] | list[Any] | bool | str](
        self,
        method: str,
        path: str,
        type_: type[T],
        headers: dict[str, str] | None = None,
        data: bytes | dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        transformer: Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse] | None = None,
    ) -> T:
        """Request and validate a plugin-daemon response.

        Make a request to the plugin daemon inner API and return the response as a model.

        Preconditions: ``type_`` is the expected final payload type; when a transformer
        is supplied, the response body is a JSON object with a plugin-daemon envelope.
        Postconditions: responses with transformers are parsed into
        ``PluginDaemonRawResponse`` once before mutation, then validated as the requested
        final response; extra JSON fields and the existing data-null error behavior are
        preserved. Without a transformer, legacy normalization is unchanged.

        Nonzero codes expect a JSON-encoded daemon error. An invalid error message raises
        ValueError with the original message and code.
        """
        response = self._request_plugin_daemon(method, path, headers, data, params, files)
        return self._parse_plugin_daemon_response(response, path, type_, transformer)

    def _request_plugin_daemon(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        data: bytes | dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Send a request to the plugin daemon inner API and return its successful HTTP response.

        Callers that can recognize an unchanged response body use this to skip
        ``_parse_plugin_daemon_response``. Transport and HTTP status failures are raised here.
        """
        try:
            response = self._request(method, path, headers, data, params, files)
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.exception("Failed to request plugin daemon, status: %s, url: %s", e.response.status_code, path)
            if e.response.status_code < 500:
                raise PluginDaemonClientSideError(description=str(e)) from e
            else:
                raise PluginDaemonInternalServerError(description=str(e)) from e
        except Exception as e:
            msg = f"Failed to request plugin daemon, url: {path}"
            logger.exception("Failed to request plugin daemon, url: %s", path)
            raise ValueError(msg) from e

        return response

    def _parse_plugin_daemon_response[T: BaseModel | dict[str, Any] | list[Any] | bool | str](
        self,
        response: httpx.Response,
        path: str,
        type_: type[T],
        transformer: Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse] | None = None,
    ) -> T:
        """Validate a successful plugin daemon response as ``type_`` and raise the daemon's own errors."""
        try:
            json_response = response.json()
            if transformer is not None:
                parsed_response = PluginDaemonRawResponse.model_validate(json_response)
                transformed_response = transformer(parsed_response)
                json_response = transformed_response.model_dump(mode="json")
            json_response = _normalize_plugin_daemon_response_for_type(json_response, type_)
            # https://stackoverflow.com/questions/59634937/variable-foo-class-is-not-valid-as-type-but-why
            rep = PluginDaemonBasicResponse[type_].model_validate(json_response)  # type: ignore
        except Exception as e:
            msg = (
                f"Failed to parse response from plugin daemon to PluginDaemonBasicResponse [{str(type_.__name__)}],"
                f" url: {path}"
            )
            logger.exception(msg)
            raise ValueError(msg) from e

        if rep.code != 0:
            try:
                error = PluginDaemonError.model_validate_json(rep.message)
            except Exception as e:
                raise ValueError(f"{rep.message}, code: {rep.code}") from e

            self._handle_plugin_daemon_error(error.error_type, error.message)
        if rep.data is None:
            frame = inspect.currentframe()
            raise ValueError(f"got empty data from plugin daemon: {frame.f_lineno if frame else 'unknown'}")

        return rep.data

    def _request_with_plugin_daemon_response_stream[T: BaseModel | dict[str, Any] | list[Any] | bool | str](
        self,
        method: str,
        path: str,
        type_: type[T],
        headers: dict[str, str] | None = None,
        data: bytes | dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> Generator[T]:
        """
        Make a stream request to the plugin daemon inner API and yield the response as a model.

        Code -500 expects a JSON-encoded daemon error. An invalid error message raises
        PluginDaemonInnerError with the original message and code.
        """
        for line in self._stream_request(method, path, params, headers, data, files):
            try:
                rep = PluginDaemonBasicResponse[type_].model_validate_json(line)  # type: ignore
            except ValidationError as exc:
                raise PluginDaemonInternalServerError("Invalid response from plugin daemon") from exc

            if rep.code != 0:
                if rep.code == -500:
                    try:
                        error = PluginDaemonError.model_validate_json(rep.message)
                    except ValidationError as e:
                        raise PluginDaemonInnerError(code=rep.code, message=rep.message) from e

                    # Plugin error text can contain credentials.
                    logger.error("Error in plugin daemon stream response: code=%s", rep.code)
                    try:
                        self._handle_plugin_daemon_error(error.error_type, error.message)
                    except (json.JSONDecodeError, ValidationError) as exc:
                        raise PluginDaemonInternalServerError("Invalid error response from plugin daemon") from exc
                raise PluginDaemonInnerError(code=rep.code, message=rep.message)
            if rep.data is None:
                raise PluginDaemonInternalServerError("got empty data from plugin daemon")
            yield rep.data

    def _handle_plugin_daemon_error(self, error_type: str, message: str):
        """
        handle the error from plugin daemon
        """
        match error_type:
            case PluginDaemonInnerError.__name__:
                raise PluginDaemonInnerError(code=-500, message=message)
            case PluginInvokeError.__name__:
                error_object = json.loads(message)
                invoke_error_type = error_object.get("error_type")
                invoke_message = _plugin_invoke_error_message(error_object)
                # Tongyi and similar plugins may label HTTP 429 as ServiceUnavailableError.
                if (
                    isinstance(invoke_error_type, str)
                    and invoke_error_type in _PROVIDER_RATE_LIMIT_MISLABEL_TYPES
                    and _indicates_provider_http_429(invoke_message)
                ):
                    raise InvokeRateLimitError(description=invoke_message)
                match invoke_error_type:
                    case NotImplementedError.__name__:
                        raise PluginNotImplementedError(description=message)
                    case InvokeRateLimitError.__name__:
                        raise InvokeRateLimitError(description=error_object.get("message"))
                    case InvokeAuthorizationError.__name__:
                        raise InvokeAuthorizationError(description=error_object.get("message"))
                    case InvokeBadRequestError.__name__:
                        raise InvokeBadRequestError(description=error_object.get("message"))
                    case InvokeConnectionError.__name__:
                        raise InvokeConnectionError(description=error_object.get("message"))
                    case InvokeServerUnavailableError.__name__:
                        raise InvokeServerUnavailableError(description=error_object.get("message"))
                    case CredentialsValidateFailedError.__name__:
                        raise CredentialsValidateFailedError(error_object.get("message"))
                    case EndpointSetupFailedError.__name__:
                        raise EndpointSetupFailedError(error_object.get("message"))
                    case TriggerProviderCredentialValidationError.__name__:
                        raise TriggerProviderCredentialValidationError(error_object.get("message"))
                    case TriggerPluginInvokeError.__name__:
                        raise TriggerPluginInvokeError(description=error_object.get("message"))
                    case TriggerInvokeError.__name__:
                        raise TriggerInvokeError(error_object.get("message"))
                    case EventIgnoreError.__name__:
                        raise EventIgnoreError(description=error_object.get("message"))
                    # NOTE: current plugin sdk / plugin daemon does not raise exception with
                    # type `PluginLLMPollingUnsupportedError`.
                    case PluginLLMPollingUnsupportedError.__name__:
                        raise PluginLLMPollingUnsupportedError(description=error_object.get("message"))
                    case PluginRuntimeError.__name__:
                        args = error_object.get("args")
                        lambda_request_id = args.get("request_id") if isinstance(args, Mapping) else None
                        if not isinstance(lambda_request_id, str):
                            lambda_request_id = None
                        runtime_message = error_object.get("message")
                        if not isinstance(runtime_message, str):
                            runtime_message = "Plugin runtime request failed"
                        raise PluginRuntimeError(
                            description=runtime_message,
                            lambda_request_id=lambda_request_id,
                        )
                    case _:
                        raise PluginInvokeError(description=message)
            case PluginDaemonInternalServerError.__name__:
                raise PluginDaemonInternalServerError(description=message)
            case PluginDaemonBadRequestError.__name__:
                raise PluginDaemonBadRequestError(description=message)
            case PluginDaemonNotFoundError.__name__:
                raise PluginDaemonNotFoundError(description=message)
            case PluginUniqueIdentifierError.__name__:
                raise PluginUniqueIdentifierError(description=message)
            case PluginNotFoundError.__name__:
                raise PluginNotFoundError(description=message)
            case PluginDaemonUnauthorizedError.__name__:
                raise PluginDaemonUnauthorizedError(description=message)
            case PluginPermissionDeniedError.__name__:
                raise PluginPermissionDeniedError(description=message)
            case _:
                raise Exception(f"got unknown error from plugin daemon: {error_type}, message: {message}")
