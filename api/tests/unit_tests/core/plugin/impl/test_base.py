import json
from collections.abc import Callable
from urllib.parse import quote

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from pydantic import BaseModel, JsonValue
from pytest_mock import MockerFixture

from core.logging.context import get_logging_context, task_logging_context, workflow_logging_context
from core.logging.structured_formatter import StructuredJSONFormatter
from core.plugin.endpoint.exc import EndpointSetupFailedError
from core.plugin.entities.plugin_daemon import (
    PluginDaemonBasicResponse,
    PluginDaemonInnerError,
    PluginDaemonRawResponse,
    PluginListResponse,
)
from core.plugin.impl.agent import PluginAgentClient
from core.plugin.impl.base import PLUGIN_DAEMON_MAX_PATH_LENGTH, BasePluginClient, _agent_state, agent_parent_from_trace
from core.plugin.impl.exc import (
    PluginDaemonBadRequestError,
    PluginDaemonClientSideError,
    PluginDaemonInternalServerError,
    PluginDaemonUnavailableError,
    PluginLLMPollingUnsupportedError,
    PluginNotFoundError,
    PluginRuntimeError,
)
from core.trigger.errors import (
    EventIgnoreError,
    TriggerInvokeError,
    TriggerPluginInvokeError,
    TriggerProviderCredentialValidationError,
)


def _response[T: BaseModel | dict[str, JsonValue] | list[JsonValue] | bool | str](
    payload: PluginDaemonBasicResponse[T],
) -> httpx.Response:
    """Serve the real daemon envelope through the real response class the client consumes."""

    return httpx.Response(
        200,
        json=payload.model_dump(),
        request=httpx.Request("GET", "http://plugin-daemon/test"),
    )


def _legacy_array_response(payload: list[JsonValue]) -> httpx.Response:
    """Serve a bare JSON array, the shape older daemons returned for plugin lists."""

    return httpx.Response(200, json=payload, request=httpx.Request("GET", "http://plugin-daemon/test"))


def _stream_line_response(line: str) -> httpx.Response:
    """Serve one SSE-style daemon line through the real response the stream client consumes."""

    return httpx.Response(200, content=f"data: {line}\n", request=httpx.Request("GET", "http://plugin-daemon/test"))


class TestBasePluginClientImpl:
    def test_inject_trace_headers(self, mocker: MockerFixture, config_overrides: Callable[..., None]) -> None:
        client = BasePluginClient()
        config_overrides(ENABLE_OTEL=True)
        trace_header = "00-abc-xyz-01"
        mocker.patch("core.helper.trace_id_helper.generate_traceparent_header", return_value=trace_header)

        headers = {}
        client._inject_trace_headers(headers)

        assert headers["traceparent"] == trace_header

        headers_with_existing = {"TraceParent": "exists"}
        client._inject_trace_headers(headers_with_existing)
        assert headers_with_existing["TraceParent"] == "exists"

    def test_stream_request_exposes_status_but_not_internal_url(self) -> None:
        """A daemon HTTP rejection carries only its status in the public error description."""
        transport = httpx.MockTransport(lambda request: httpx.Response(404, request=request))
        with httpx.Client(transport=transport) as daemon:
            with pytest.raises(PluginDaemonClientSideError) as exc_info:
                list(BasePluginClient(httpx_client=daemon)._stream_request("GET", "plugin/private-scope/stream"))

        assert exc_info.value.description == "Plugin daemon returned HTTP 404"
        assert "private-scope" not in str(exc_info.value)

    def test_stream_request_handles_data_lines_and_dict_payload(self) -> None:
        seen: dict[str, bytes] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["content"] = request.content
            return httpx.Response(200, content=b"\n\n: keepalive\ndata: hello\nworld\n")

        client = BasePluginClient(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))

        result = list(client._stream_request("POST", "plugin/tenant/stream", data={"k": "v"}))

        assert result == ["hello", "world"]
        assert seen["content"] == b"k=v"

    @pytest.mark.parametrize(
        "path",
        [
            "plugin/tenant/%252e%252e%252ftarget",
            "plugin/tenant/%2e%2e%252ftarget",
        ],
    )
    def test_prepare_request_rejects_encoded_traversal_with_encoded_separator(self, path: str) -> None:
        client = BasePluginClient()

        with pytest.raises(ValueError, match="traversal sequence detected"):
            client._prepare_request(path, None, None, None, None)

    def test_prepare_request_rejects_path_exceeding_max_length(self) -> None:
        client = BasePluginClient()
        path = "a" * (PLUGIN_DAEMON_MAX_PATH_LENGTH + 1)

        with pytest.raises(ValueError, match="path length exceeds"):
            client._prepare_request(path, None, None, None, None)

    def test_prepare_request_rejects_excessively_encoded_path(self) -> None:
        client = BasePluginClient()
        segment = "..%2Ftarget"
        for _ in range(9):
            segment = quote(segment, safe="")
        path = f"plugin/tenant/{segment}"

        with pytest.raises(ValueError, match="too deeply encoded"):
            client._prepare_request(path, None, None, None, None)

    def test_request_with_plugin_daemon_response_handles_request_exception(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise RuntimeError("boom")

        client = BasePluginClient(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))

        with pytest.raises(ValueError, match="Failed to request plugin daemon"):
            client._request_with_plugin_daemon_response("GET", "plugin/tenant/path", bool)

    @pytest.mark.parametrize(
        ("status", "expected", "error_class"),
        [
            (None, PluginDaemonUnavailableError, "ConnectError"),
            (502, PluginDaemonInternalServerError, "HTTPStatusError"),
            (200, ValueError, "JSONDecodeError"),
        ],
    )
    def test_daemon_failure_logs_only_the_original_error_class_once(
        self, status: int | None, expected: type[Exception], error_class: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            if status is None:
                raise httpx.ConnectError("https://private-host/?token=private-value", request=request)
            return httpx.Response(status, text="private-response")

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            plugin = BasePluginClient(httpx_client=client)
            with pytest.raises(expected):
                plugin._request_with_plugin_daemon_response("GET", "plugin/private-tenant/path", bool)
        (record,) = [record for record in caplog.records if record.name == BasePluginClient.__module__]
        assert record.getMessage() == "plugin.dependency_error"
        assert vars(record)["attributes"]["error_class"] == error_class
        assert record.exc_info is None
        assert "private-" not in StructuredJSONFormatter().format(record)

    def test_request_with_plugin_daemon_response_applies_typed_transformer_and_preserves_unknown_keys(self) -> None:
        payload = {
            "code": 0,
            "message": "",
            "data": {"nested": ["keep", {"future": True}]},
            "future_envelope_key": {"also": "keep"},
        }
        transport = httpx.MockTransport(
            lambda _: httpx.Response(200, json=payload, request=httpx.Request("GET", "http://plugin-daemon/test"))
        )
        client = BasePluginClient(httpx_client=httpx.Client(transport=transport))
        transformed: list[PluginDaemonRawResponse] = []

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            transformed.append(json_response)
            return json_response

        result = client._request_with_plugin_daemon_response(
            "GET", "plugin/tenant/path", dict[str, JsonValue], transformer=transformer
        )

        assert result == payload["data"]
        assert [response.model_dump(mode="json") for response in transformed] == [payload]

    def test_request_with_plugin_daemon_response_applies_transformer_to_bool_data(self) -> None:
        envelope = PluginDaemonBasicResponse[bool](code=0, message="", data=True)
        client = BasePluginClient(
            httpx_client=httpx.Client(transport=httpx.MockTransport(lambda _: _response(envelope)))
        )

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            assert json_response.data is True
            return json_response

        result = client._request_with_plugin_daemon_response("GET", "plugin/tenant/path", bool, transformer=transformer)

        assert result is True

    @pytest.mark.parametrize("include_data", [False, True])
    def test_request_with_plugin_daemon_response_transformer_accepts_missing_or_null_data(
        self, include_data: bool
    ) -> None:
        payload: dict[str, JsonValue] = {"code": 0, "message": ""}
        if include_data:
            payload["data"] = None
        client = BasePluginClient(
            httpx_client=httpx.Client(
                transport=httpx.MockTransport(
                    lambda _: httpx.Response(
                        200,
                        json=payload,
                        request=httpx.Request("GET", "http://plugin-daemon/test"),
                    )
                )
            )
        )

        def transformer(json_response: PluginDaemonRawResponse) -> PluginDaemonRawResponse:
            return json_response

        with pytest.raises(ValueError, match="got empty data from plugin daemon"):
            client._request_with_plugin_daemon_response("GET", "plugin/tenant/path", bool, transformer=transformer)

    def test_request_with_plugin_daemon_response_accepts_legacy_plugin_list_data_array(self) -> None:
        envelope = PluginDaemonBasicResponse[list[JsonValue]](code=0, message="", data=[])
        client = BasePluginClient(
            httpx_client=httpx.Client(transport=httpx.MockTransport(lambda _: _response(envelope)))
        )

        result = client._request_with_plugin_daemon_response("GET", "plugin/tenant/management/list", PluginListResponse)

        assert result.list == []
        assert result.total == 0

    def test_request_with_plugin_daemon_response_accepts_legacy_plugin_list_top_level_array(self) -> None:
        client = BasePluginClient(
            httpx_client=httpx.Client(transport=httpx.MockTransport(lambda _: _legacy_array_response([])))
        )

        result = client._request_with_plugin_daemon_response("GET", "plugin/tenant/management/list", PluginListResponse)

        assert result.list == []
        assert result.total == 0

    def test_request_with_plugin_daemon_response_stream_malformed_json_error(self) -> None:
        client = BasePluginClient(
            httpx_client=httpx.Client(
                transport=httpx.MockTransport(lambda _: _stream_line_response('{"error":"bad-line"}'))
            )
        )

        with pytest.raises(PluginDaemonInternalServerError, match="Invalid response"):
            list(client._request_with_plugin_daemon_response_stream("GET", "plugin/tenant/stream", bool))

    def test_request_with_plugin_daemon_response_stream_plugin_daemon_inner_error(self) -> None:
        client = BasePluginClient(
            httpx_client=httpx.Client(
                transport=httpx.MockTransport(
                    lambda _: _stream_line_response('{"code":-500,"message":"not-json","data":null}')
                )
            )
        )

        with pytest.raises(PluginDaemonInnerError) as exc_info:
            list(client._request_with_plugin_daemon_response_stream("GET", "plugin/tenant/stream", bool))
        assert exc_info.value.message == "not-json"

    def test_request_with_plugin_daemon_response_stream_plugin_daemon_error(self) -> None:
        client = BasePluginClient(
            httpx_client=httpx.Client(
                transport=httpx.MockTransport(
                    lambda _: _stream_line_response('{"code":-1,"message":"err","data":null}')
                )
            )
        )

        with pytest.raises(PluginDaemonInnerError) as exc_info:
            list(client._request_with_plugin_daemon_response_stream("GET", "plugin/tenant/stream", bool))
        assert exc_info.value.code == -1
        assert exc_info.value.message == "err"

    def test_request_with_plugin_daemon_response_stream_empty_data_error(self) -> None:
        client = BasePluginClient(
            httpx_client=httpx.Client(
                transport=httpx.MockTransport(lambda _: _stream_line_response('{"code":0,"message":"","data":null}'))
            )
        )

        with pytest.raises(PluginDaemonInternalServerError, match="got empty data"):
            list(client._request_with_plugin_daemon_response_stream("GET", "plugin/tenant/stream", bool))

    @pytest.mark.parametrize(
        ("error_type", "expected"),
        [
            (EndpointSetupFailedError.__name__, EndpointSetupFailedError),
            (TriggerProviderCredentialValidationError.__name__, TriggerProviderCredentialValidationError),
            (TriggerPluginInvokeError.__name__, TriggerPluginInvokeError),
            (TriggerInvokeError.__name__, TriggerInvokeError),
            (EventIgnoreError.__name__, EventIgnoreError),
        ],
    )
    def test_handle_plugin_daemon_error_trigger_branches(self, error_type: str, expected: type[BaseException]) -> None:
        client = BasePluginClient()
        message = json.dumps({"error_type": error_type, "message": "m"})

        with pytest.raises(expected):
            client._handle_plugin_daemon_error("PluginInvokeError", message)

    def test_handle_plugin_daemon_error_maps_unsupported_polling_to_typed_exception(self) -> None:
        client = BasePluginClient()
        message = json.dumps({"error_type": PluginLLMPollingUnsupportedError.__name__, "message": "m"})

        with pytest.raises(PluginLLMPollingUnsupportedError):
            client._handle_plugin_daemon_error("PluginInvokeError", message)

    def test_handle_plugin_daemon_error_maps_runtime_error_to_typed_exception(self) -> None:
        client = BasePluginClient()
        lambda_request_id = "45664803-3d3c-4d4f-93fe-e3b19e43092b"
        message = json.dumps(
            {
                "error_type": PluginRuntimeError.__name__,
                "message": (
                    "Plugin runtime request failed: Runtime.ExitError: "
                    f"RequestId: {lambda_request_id} Error: Runtime exited with error: exit status 1"
                ),
                "args": {"request_id": lambda_request_id, "status_code": 200},
            }
        )

        with pytest.raises(PluginRuntimeError) as exc_info:
            client._handle_plugin_daemon_error("PluginInvokeError", message)

        assert exc_info.value.description == (
            "Plugin runtime request failed: Runtime.ExitError: Runtime exited with error: exit status 1"
        )
        assert exc_info.value.lambda_request_id == lambda_request_id

    def test_handle_plugin_daemon_error_maps_runtime_not_found_to_unavailable(self) -> None:
        client = BasePluginClient()

        with pytest.raises(PluginDaemonUnavailableError) as exc_info:
            client._handle_plugin_daemon_error(
                "PluginDaemonInternalServerError",
                "no available node, plugin runtime not found",
            )

        assert "plugin runtime not found" in exc_info.value.description

    def test_handle_plugin_daemon_error_keeps_genuine_bad_request(self) -> None:
        client = BasePluginClient()

        with pytest.raises(PluginDaemonBadRequestError):
            client._handle_plugin_daemon_error("PluginDaemonBadRequestError", "Missing required parameter")

    def test_handle_plugin_daemon_error_keeps_plugin_not_installed(self) -> None:
        client = BasePluginClient()

        with pytest.raises(PluginNotFoundError):
            client._handle_plugin_daemon_error("PluginNotFoundError", "plugin not found")

    def test_stream_maps_runtime_not_found_inner_error_to_unavailable(self) -> None:
        payload = json.dumps(
            {
                "code": -500,
                "message": json.dumps(
                    {
                        "error_type": "PluginDaemonInternalServerError",
                        "message": "no available node, plugin runtime not found",
                        "args": None,
                    }
                ),
                "data": None,
            }
        )
        client = BasePluginClient(
            httpx_client=httpx.Client(transport=httpx.MockTransport(lambda _: _stream_line_response(payload)))
        )

        with pytest.raises(PluginDaemonUnavailableError):
            list(client._request_with_plugin_daemon_response_stream("POST", "plugin/tenant/dispatch/llm/invoke", bool))

    def test_stream_unparseable_runtime_not_found_is_unavailable(self) -> None:
        client = BasePluginClient(
            httpx_client=httpx.Client(
                transport=httpx.MockTransport(
                    lambda _: _stream_line_response(
                        '{"code":-500,"message":"no available node, plugin runtime not found","data":null}'
                    )
                )
            )
        )

        with pytest.raises(PluginDaemonUnavailableError):
            list(client._request_with_plugin_daemon_response_stream("POST", "plugin/tenant/dispatch/llm/invoke", bool))

    def test_http_404_runtime_not_found_is_unavailable(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                404,
                json={
                    "code": -500,
                    "message": json.dumps(
                        {
                            "error_type": "PluginDaemonInternalServerError",
                            "message": "no available node, plugin runtime not found",
                            "args": None,
                        }
                    ),
                    "data": None,
                },
                request=request,
            )

        client = BasePluginClient(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))

        with pytest.raises(PluginDaemonUnavailableError):
            client._request_with_plugin_daemon_response("POST", "plugin/tenant/dispatch/llm/invoke", bool)

    def test_stream_http_404_runtime_not_found_is_unavailable(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                404,
                json={
                    "code": -500,
                    "message": json.dumps(
                        {
                            "error_type": "PluginDaemonInternalServerError",
                            "message": "no available node, plugin runtime not found",
                            "args": None,
                        }
                    ),
                    "data": None,
                },
                request=request,
            )

        client = BasePluginClient(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))

        with pytest.raises(PluginDaemonUnavailableError):
            list(client._request_with_plugin_daemon_response_stream("POST", "plugin/tenant/dispatch/llm/invoke", bool))

    def test_stream_http_404_plugin_not_installed_keeps_status_message(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                404,
                json={
                    "code": -404,
                    "message": json.dumps({"error_type": "PluginNotFoundError", "message": "plugin not found"}),
                    "data": None,
                },
                request=request,
            )

        client = BasePluginClient(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))

        with pytest.raises(PluginDaemonClientSideError, match="Plugin daemon returned HTTP 404"):
            list(client._request_with_plugin_daemon_response_stream("POST", "plugin/tenant/dispatch/llm/invoke", bool))

    def test_http_404_plugin_not_installed_stays_not_found(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                404,
                json={
                    "code": -404,
                    "message": json.dumps({"error_type": "PluginNotFoundError", "message": "plugin not found"}),
                    "data": None,
                },
                request=request,
            )

        client = BasePluginClient(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))

        with pytest.raises(PluginNotFoundError):
            client._request_with_plugin_daemon_response("POST", "plugin/tenant/dispatch/llm/invoke", bool)

    def test_http_404_without_daemon_body_stays_client_side(self) -> None:
        client = BasePluginClient(
            httpx_client=httpx.Client(
                transport=httpx.MockTransport(lambda request: httpx.Response(404, text="not found", request=request))
            )
        )

        with pytest.raises(PluginDaemonClientSideError):
            client._request_with_plugin_daemon_response("POST", "plugin/tenant/dispatch/llm/invoke", bool)

    def test_unavailable_error_is_not_wrapped_as_value_error(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("Connection failed")

        client = BasePluginClient(httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))

        with pytest.raises(PluginDaemonUnavailableError, match="Request to Plugin Daemon Service failed"):
            client._request_with_plugin_daemon_response("GET", "plugin/tenant/path", bool)


def test_instrumented_httpx_preserves_vendor_and_nested_dispatch_lineage(
    config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    config_overrides(ENABLE_OTEL=True)
    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", provider.get_tracer)
    parent = trace.NonRecordingSpan(
        trace.SpanContext(123, 456, False, trace.TraceFlags(1), trace.TraceState([("vendor", "one")]))
    )
    sent: dict[str, trace.SpanContext] = {}

    def daemon(request: httpx.Request) -> httpx.Response:
        invocation_id = request.headers["X-Dify-Invocation-Id"]
        sent[invocation_id] = trace.get_current_span(
            TraceContextTextMapPropagator().extract(request.headers)
        ).get_span_context()
        if len(sent) == 1:
            # This HTTPX span carries the outer dispatch's state when the inner dispatch starts.
            assert list(agent.invoke("tenant", "user", "org/plugin/provider", "inner", {})) == []
            assert get_logging_context().invocation_id == invocation_id
        return httpx.Response(200, content=b"")

    with (
        httpx.Client(transport=httpx.MockTransport(daemon)) as client,
        task_logging_context("request"),
        trace.use_span(parent),
    ):
        HTTPXClientInstrumentor.instrument_client(client, tracer_provider=provider)
        agent = PluginAgentClient(httpx_client=client)
        assert list(agent.invoke("tenant", "user", "org/plugin/provider", "outer", {})) == []
        assert trace.get_current_span() is parent
        assert not get_logging_context().invocation_id

    spans = exporter.get_finished_spans()
    provider.shutdown()
    assert len(sent) == 2
    for invocation_id, wire in sent.items():
        assert wire.trace_state["vendor"] == "one"
        assert agent_parent_from_trace("tenant", wire) == invocation_id
        dispatch = next(span for span in spans if (span.attributes or {}).get("dify.invocation_id") == invocation_id)
        transport = next(span for span in spans if span.context and span.context.span_id == wire.span_id)
        assert dispatch.name == "plugin.agent.dispatch"
        assert transport.kind == trace.SpanKind.CLIENT
        assert transport.parent is not None
        assert dispatch.context is not None
        assert transport.parent.trace_id == dispatch.context.trace_id == wire.trace_id
        assert transport.parent.span_id == dispatch.context.span_id
        assert transport.parent.trace_flags == dispatch.context.trace_flags
        assert transport.parent.trace_state == wire.trace_state
    outer, inner = sent
    inner_dispatch = next(span for span in spans if (span.attributes or {}).get("dify.invocation_id") == inner)
    assert inner_dispatch.parent is not None
    assert agent_parent_from_trace("tenant", inner_dispatch.parent) == outer
    assert "difyagent" not in parent.get_span_context().trace_state


@pytest.mark.parametrize("replace_existing", [False, True])
def test_sync_dispatch_reserves_one_slot_in_full_tracestate(
    config_overrides: Callable[..., None], replace_existing: bool
) -> None:
    config_overrides(ENABLE_OTEL=True)
    vendors = [(f"v{index}", "one") for index in range(32)]
    original = trace.TraceState([("difyagent", "previous"), *vendors[:31]] if replace_existing else vendors)
    parent = trace.NonRecordingSpan(trace.SpanContext(123, 456, False, trace.TraceFlags(1), original))
    provider = TracerProvider()
    with (
        httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200))) as client,
        task_logging_context("request"),
        workflow_logging_context(tenant_id="tenant", workflow_run_id="run"),
        trace.use_span(parent),
    ):
        HTTPXClientInstrumentor.instrument_client(client, tracer_provider=provider)
        response = BasePluginClient(httpx_client=client)._request(
            "POST", "plugin/tenant/dispatch/agent_strategy/invoke", headers={"X-Dify-Invocation-Id": "current"}
        )
        assert trace.get_current_span() is parent
    provider.shutdown()
    wire = trace.get_current_span(TraceContextTextMapPropagator().extract(response.request.headers)).get_span_context()
    assert list(wire.trace_state) == ["difyagent", *(key for key, _ in vendors[:31])]
    assert agent_parent_from_trace("tenant", wire) == "current"
    assert _agent_state("", "current", wire.trace_id) == ""
    assert agent_parent_from_trace("", wire) == ""
