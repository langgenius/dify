import contextlib
import hmac
import inspect
import json
import logging
import time
from asyncio import CancelledError
from collections.abc import Callable, Generator, Mapping
from contextlib import closing, contextmanager
from contextvars import ContextVar, copy_context
from typing import Any, TypeIs, cast, get_args, get_origin
from urllib.parse import unquote

import httpx
from opentelemetry import trace
from opentelemetry.instrumentation.utils import is_instrumentation_enabled
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from pydantic import BaseModel, JsonValue, ValidationError
from yarl import URL

from clients.plugin.errors import PluginNotImplementedError
from configs import dify_config
from core.helper.http_client_pooling import get_pooled_http_client
from core.logging import security_audit
from core.logging.context import (
    LoggingContext,
    get_logging_context,
    is_trace_correlation_suppressed,
    use_logging_context,
    validate_request_id,
)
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

_TRACE_CONTEXT = TraceContextTextMapPropagator()


def _log_daemon_failure(error: Exception) -> None:
    """Preserve the model audit event without putting an exception or URL on the shared transport logger."""
    event = "model.dependency_error" if security_audit._protected.get() else "plugin.dependency_error"
    security_audit.failure(logger, event, error)


def _agent_state(tenant_id: str, invocation_id: str, trace_id: int) -> str:
    """Bind the dispatch ID to its tenant and trace across a daemon that only forwards W3C headers."""
    key = dify_config.PLUGIN_DAEMON_KEY
    if not key or not tenant_id or not trace_id or not validate_request_id(invocation_id):
        return ""
    message = f"dify-agent-v1:{tenant_id}:{invocation_id}:{trace_id:032x}".encode()
    proof = hmac.digest(key.encode(), message, "sha256").hex()
    return f"{invocation_id}.{proof}"


def agent_parent_from_trace(tenant_id: str, parent: trace.SpanContext) -> str:
    """Accept only a dispatch minted for this callback tenant and W3C trace."""
    state = parent.trace_state.get("difyagent", "")
    invocation_id, _, _ = state.rpartition(".")
    expected = _agent_state(tenant_id, invocation_id, parent.trace_id)
    return invocation_id if expected and hmac.compare_digest(state, expected) else ""


@contextmanager
def _plugin_scope(
    name: str, snapshot: LoggingContext, attributes: Mapping[str, str], parent: trace.Span | None
) -> Generator[None]:
    """Record only allowlisted identifiers and outcomes, never exceptions or model content."""
    from extensions.otel.instrumentation import set_correlation_span_attributes, should_start_span

    with contextlib.ExitStack() as stack:
        stack.enter_context(use_logging_context(snapshot))
        if parent is not None:
            stack.enter_context(trace.use_span(parent, record_exception=False, set_status_on_exception=False))
        span = None
        if is_instrumentation_enabled() and should_start_span():
            span = stack.enter_context(
                trace.get_tracer(__name__).start_as_current_span(
                    name, record_exception=False, set_status_on_exception=False
                )
            )
            set_correlation_span_attributes()
            span.set_attributes({f"dify.{key}": value for key, value in attributes.items()})
        started = time.perf_counter()
        structured = dify_config.LOG_OUTPUT_FORMAT == "json"
        if structured:
            logger.info(name, extra={"attributes": {**attributes, "status": "started"}})
        status = "succeeded"
        outcome: dict[str, str | float] = {}
        try:
            yield
        except BaseException as exc:
            status = "cancelled" if isinstance(exc, GeneratorExit | CancelledError) else "failed"
            outcome["error_class"] = type(exc).__name__
            raise
        finally:
            outcome["status"] = status
            outcome["duration_ms"] = round((time.perf_counter() - started) * 1000, 3)
            if span is not None:
                span.set_attributes({f"dify.{key}": value for key, value in outcome.items()})
                span.set_status(trace.StatusCode.OK if status == "succeeded" else trace.StatusCode.ERROR)
            if structured:
                logger.info(name, extra={"attributes": {**attributes, **outcome}})


def observe_plugin_call[T](
    name: str,
    snapshot: LoggingContext,
    attributes: Mapping[str, str],
    invoke: Callable[[], T],
    *,
    parent: trace.Span | None = None,
) -> T | Generator[Any]:
    """Run setup eagerly and isolate the full lifetime of a returned generator from its consumer."""
    context = copy_context()

    def execute() -> Generator[Any]:
        with _plugin_scope(name, snapshot, attributes, parent):
            result = invoke()
            if isinstance(result, Generator):
                with closing(result):
                    yield result
                    yield from result
            else:
                yield result

    execution = execute()
    result = context.run(next, execution)
    if not isinstance(result, Generator):
        context.run(next, execution, None)
        return result

    def forward() -> Generator[Any]:
        try:
            # Prime both generators so close() before the first chunk also releases the span.
            yield None
            while True:
                try:
                    chunk = context.run(next, execution)
                except StopIteration:
                    return
                yield chunk
        except BaseException as exc:
            context.run(execution.throw, exc)
            raise
        finally:
            context.run(execution.close)

    stream = forward()
    next(stream)
    return stream


PLUGIN_DAEMON_MAX_PATH_LENGTH = 4096
PLUGIN_DAEMON_MAX_PATH_DECODE_DEPTH = 8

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


def plugin_daemon_item_identity_hint(item: Any) -> str:
    """Build a log-friendly identity from a plugin-daemon list element."""
    if not isinstance(item, dict):
        return f"non-object {type(item).__name__}"

    parts: list[str] = []
    for key in ("plugin_id", "provider", "plugin_unique_identifier"):
        value = item.get(key)
        if value is not None and value != "":
            parts.append(f"{key}={value}")

    declaration = item.get("declaration")
    if isinstance(declaration, dict):
        identity = declaration.get("identity")
        if isinstance(identity, dict):
            name = identity.get("name")
            if name:
                parts.append(f"identity.name={name}")

    return ", ".join(parts) if parts else "unknown identity"


def keep_declaration_items_with_identity(
    items: JsonValue,
    provider_name: JsonValue,
    *,
    item_kind: str,
    provider_hint: str,
    mutate_item: Callable[[dict[str, JsonValue]], None] | None = None,
) -> list[JsonValue]:
    """Keep inner declaration items that have a dict identity and set identity.provider.

    A missing identity on one tool/datasource/event/strategy is skipped so it cannot
    KeyError the whole management list.
    """
    if not isinstance(items, list):
        return []

    kept_items: list[JsonValue] = []
    for item in items:
        if not isinstance(item, dict):
            logger.warning(
                "Skipping %s without a usable identity in plugin provider (%s)",
                item_kind,
                provider_hint,
            )
            continue
        identity = item.get("identity")
        if not isinstance(identity, dict):
            logger.warning(
                "Skipping %s without a usable identity in plugin provider (%s)",
                item_kind,
                provider_hint,
            )
            continue
        identity["provider"] = provider_name
        try:
            if mutate_item is not None:
                mutate_item(item)
        except Exception as exc:
            logger.warning(
                "Skipping %s that failed transformation in plugin provider (%s): %s",
                item_kind,
                provider_hint,
                exc,
            )
            continue
        kept_items.append(item)
    return kept_items


def _plugin_daemon_structured_list_item_type(type_: Any) -> type[BaseModel] | None:
    if get_origin(type_) is not list:
        return None
    args = get_args(type_)
    if not args:
        return None
    item_type = args[0]
    try:
        if inspect.isclass(item_type) and issubclass(item_type, BaseModel):
            return item_type
    except TypeError:
        return None
    return None


def _plugin_daemon_payload_matches_type[T](value: object, type_: type[T]) -> TypeIs[T]:
    """Narrow a plugin-daemon payload to ``type_`` by checking its runtime origin.

    Preconditions: ``type_`` is a class or a generic alias such as ``list[Model]``
    or ``dict[str, Any]``.
    Postconditions: True only when ``value`` is an instance of
    ``get_origin(type_) or type_``. List item types and dict value types are
    validated separately before this check.
    """
    origin = get_origin(type_)
    runtime_type = origin if origin is not None else type_
    return isinstance(value, runtime_type)


def _filter_valid_plugin_daemon_list_items[T: BaseModel](
    items: list[Any],
    item_type: type[T],
    path: str,
) -> list[T]:
    valid_items: list[T] = []
    for index, item in enumerate(items):
        identity = plugin_daemon_item_identity_hint(item)
        if not isinstance(item, dict):
            logger.warning(
                "Skipping invalid plugin daemon list item at index %s for %s (%s): expected an object",
                index,
                path,
                identity,
            )
            continue
        try:
            valid_items.append(item_type.model_validate(item))
        except Exception as exc:
            logger.warning(
                "Skipping invalid plugin daemon list item at index %s for %s (%s): %s",
                index,
                path,
                identity,
                exc,
            )
    return valid_items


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
        """Send prepared data to the daemon and restore the caller's span even on failure."""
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
            with self._inject_trace_headers(headers):
                response = self._http_client.request(**request_kwargs)
        except httpx.RequestError as caught_error:
            _log_daemon_failure(caught_error)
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

        prepared_data: bytes | dict[str, Any] | str | None = (
            data if isinstance(data, (bytes, str, dict)) or data is None else None
        )
        if isinstance(data, dict):
            prepared_data = json.dumps(data) if prepared_headers.get("Content-Type") == "application/json" else data

        return str(url), prepared_headers, prepared_data, params, files

    def _inject_trace_headers(self, headers: dict[str, str]) -> contextlib.AbstractContextManager[trace.Span | None]:
        """Inject W3C headers and return the context to enter while sending the prepared request.

        HTTPX reinjects its own client span before sending. Give that span the same
        signed state as the explicit headers without changing the dispatch span ID.
        """
        from extensions.otel.runtime import is_instrument_flag_enabled

        if (
            not (dify_config.ENABLE_OTEL or is_instrument_flag_enabled())
            or is_trace_correlation_suppressed()
            or not is_instrumentation_enabled()
            or any(key.lower() == "traceparent" for key in headers)
        ):
            return contextlib.nullcontext()

        # Inject traceparent - works as fallback when OTEL instrumentation doesn't cover this call
        with contextlib.suppress(Exception):
            span = trace.get_current_span().get_span_context()
            if not span.is_valid:
                from core.helper.trace_id_helper import generate_traceparent_header

                traceparent = generate_traceparent_header()
                if traceparent:
                    headers["traceparent"] = traceparent
                return contextlib.nullcontext()

            _TRACE_CONTEXT.inject(headers)
            invocation_id = headers.get("X-Dify-Invocation-Id")
            if not invocation_id:
                return contextlib.nullcontext()
            state = _agent_state(get_logging_context().identity.tenant_id, invocation_id, span.trace_id)
            if state:
                upstream = span.trace_state
                if len(upstream) >= 32 and "difyagent" not in upstream:
                    upstream = trace.TraceState(list(upstream.items())[:31])
                updated = upstream.update("difyagent", state)
                headers["tracestate"] = updated.to_header()
                dispatch = trace.SpanContext(span.trace_id, span.span_id, False, span.trace_flags, updated)
                return trace.use_span(
                    trace.NonRecordingSpan(dispatch), record_exception=False, set_status_on_exception=False
                )
        return contextlib.nullcontext()

    def _stream_request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        data: bytes | dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
    ) -> Generator[str]:
        """Send the daemon request under its dispatch context, then yield lines in the caller's context."""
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
            with contextlib.ExitStack() as stream:
                with self._inject_trace_headers(headers):
                    response = stream.enter_context(self._http_client.stream(**stream_kwargs))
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
            _log_daemon_failure(exc)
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

        List payloads of Pydantic models are validated per item: malformed elements are
        skipped and logged so one invalid plugin declaration cannot fail the whole page.
        Single-object payloads stay strict. HTTP errors and daemon ``code != 0`` are
        unchanged.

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
            _log_daemon_failure(e)
            if e.response.status_code < 500:
                raise PluginDaemonClientSideError(description=str(e)) from e
            else:
                raise PluginDaemonInternalServerError(description=str(e)) from e
        except Exception as e:
            msg = f"Failed to request plugin daemon, url: {path}"
            # _request already reported the underlying transport error.
            if not isinstance(e, PluginDaemonInnerError):
                _log_daemon_failure(e)
            raise ValueError(msg) from e

        return response

    def _parse_plugin_daemon_response[T: BaseModel | dict[str, Any] | list[Any] | bool | str](
        self,
        response: httpx.Response,
        path: str,
        type_: type[T],
        transformer: Callable[[PluginDaemonRawResponse], PluginDaemonRawResponse] | None = None,
    ) -> T:
        """Validate a successful plugin daemon response as ``type_`` and raise the daemon's own errors.

        Preconditions: ``response`` is a successful HTTP response whose JSON body is a
        plugin-daemon envelope, optionally transformed, then normalized for ``type_``.
        Postconditions: structured list payloads return only items that validate as the
        list element model; other payloads are the daemon ``data`` value after envelope
        validation. Nonzero daemon codes and missing ``data`` raise as before. The result
        is narrowed to ``type_`` by a runtime origin check.
        """
        list_item_type: type[BaseModel] | None = None
        try:
            json_response = response.json()
            if transformer is not None:
                parsed_response = PluginDaemonRawResponse.model_validate(json_response)
                transformed_response = transformer(parsed_response)
                json_response = transformed_response.model_dump(mode="json")
            json_response = _normalize_plugin_daemon_response_for_type(json_response, type_)
            list_item_type = _plugin_daemon_structured_list_item_type(type_)
            # https://stackoverflow.com/questions/59634937/variable-foo-class-is-not-valid-as-type-but-why
            if list_item_type is not None:
                # Validate the envelope only; individual list elements are checked below.
                rep = PluginDaemonBasicResponse[list[Any]].model_validate(json_response)
            else:
                rep = PluginDaemonBasicResponse[type_].model_validate(json_response)  # type: ignore
        except Exception as e:
            msg = (
                f"Failed to parse response from plugin daemon to PluginDaemonBasicResponse [{str(type_.__name__)}],"
                f" url: {path}"
            )
            _log_daemon_failure(e)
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

        if list_item_type is not None:
            items = rep.data if isinstance(rep.data, list) else []
            payload: object = _filter_valid_plugin_daemon_list_items(items, list_item_type, path)
        else:
            payload = rep.data
        if _plugin_daemon_payload_matches_type(payload, type_):
            return payload
        raise ValueError(
            f"Failed to parse response from plugin daemon to PluginDaemonBasicResponse [{str(type_.__name__)}],"
            f" url: {path}"
        )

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
