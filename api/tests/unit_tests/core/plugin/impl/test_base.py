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
from pytest_mock import MockerFixture

from core.logging.context import get_logging_context, task_logging_context, workflow_logging_context
from core.logging.structured_formatter import StructuredJSONFormatter
from core.plugin.endpoint.exc import EndpointSetupFailedError
from core.plugin.entities.plugin_daemon import PluginDaemonInnerError, PluginListResponse
from core.plugin.impl import base
from core.plugin.impl.agent import PluginAgentClient
from core.plugin.impl.base import PLUGIN_DAEMON_MAX_PATH_LENGTH, BasePluginClient, _agent_state, agent_parent_from_trace
from core.plugin.impl.exc import (
    PluginDaemonClientSideError,
    PluginDaemonInternalServerError,
    PluginLLMPollingUnsupportedError,
    PluginRuntimeError,
)
from core.trigger.errors import (
    EventIgnoreError,
    TriggerInvokeError,
    TriggerPluginInvokeError,
    TriggerProviderCredentialValidationError,
)


class _ResponseStub:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _StreamContext:
    def __init__(self, lines):
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def iter_lines(self):
        return self._lines

    def raise_for_status(self) -> None:
        return None


class TestBasePluginClientImpl:
    def test_inject_trace_headers(self, mocker: MockerFixture, config_overrides: Callable[..., None]):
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

    def test_stream_request_exposes_status_but_not_internal_url(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A daemon HTTP rejection carries only its status in the public error description."""
        transport = httpx.MockTransport(lambda request: httpx.Response(404, request=request))
        with httpx.Client(transport=transport) as daemon:
            monkeypatch.setattr(base, "_httpx_client", daemon)
            with pytest.raises(PluginDaemonClientSideError) as exc_info:
                list(BasePluginClient()._stream_request("GET", "plugin/private-scope/stream"))

        assert exc_info.value.description == "Plugin daemon returned HTTP 404"
        assert "private-scope" not in str(exc_info.value)

    def test_stream_request_handles_data_lines_and_dict_payload(self, mocker: MockerFixture):
        client = BasePluginClient()
        stream_mock = mocker.patch(
            "httpx.Client.stream",
            return_value=_StreamContext([b"", b"data: hello", "world"]),
        )

        result = list(client._stream_request("POST", "plugin/tenant/stream", data={"k": "v"}))

        assert result == ["hello", "world"]
        assert stream_mock.call_args.kwargs["data"] == {"k": "v"}

    @pytest.mark.parametrize(
        "path",
        [
            "plugin/tenant/%252e%252e%252ftarget",
            "plugin/tenant/%2e%2e%252ftarget",
        ],
    )
    def test_prepare_request_rejects_encoded_traversal_with_encoded_separator(self, path: str):
        client = BasePluginClient()

        with pytest.raises(ValueError, match="traversal sequence detected"):
            client._prepare_request(path, None, None, None, None)

    def test_prepare_request_rejects_path_exceeding_max_length(self):
        client = BasePluginClient()
        path = "a" * (PLUGIN_DAEMON_MAX_PATH_LENGTH + 1)

        with pytest.raises(ValueError, match="path length exceeds"):
            client._prepare_request(path, None, None, None, None)

    def test_prepare_request_rejects_excessively_encoded_path(self):
        client = BasePluginClient()
        segment = "..%2Ftarget"
        for _ in range(9):
            segment = quote(segment, safe="")
        path = f"plugin/tenant/{segment}"

        with pytest.raises(ValueError, match="too deeply encoded"):
            client._prepare_request(path, None, None, None, None)

    def test_request_with_plugin_daemon_response_handles_request_exception(self, mocker: MockerFixture):
        client = BasePluginClient()
        mocker.patch.object(client, "_request", side_effect=RuntimeError("boom"))

        with pytest.raises(ValueError, match="Failed to request plugin daemon"):
            client._request_with_plugin_daemon_response("GET", "plugin/tenant/path", bool)

    @pytest.mark.parametrize(
        ("status", "expected", "error_class"),
        [
            (None, ValueError, "ConnectError"),
            (502, PluginDaemonInternalServerError, "HTTPStatusError"),
            (200, ValueError, "JSONDecodeError"),
        ],
    )
    def test_daemon_failure_logs_only_the_original_error_class_once(
        self,
        status: int | None,
        expected: type[Exception],
        error_class: str,
        caplog: pytest.LogCaptureFixture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            if status is None:
                raise httpx.ConnectError("https://private-host/?token=private-value", request=request)
            return httpx.Response(status, text="private-response")

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            monkeypatch.setattr(base, "_httpx_client", client)
            plugin = BasePluginClient()
            with pytest.raises(expected):
                plugin._request_with_plugin_daemon_response("GET", "plugin/private-tenant/path", bool)
        (record,) = [record for record in caplog.records if record.name == BasePluginClient.__module__]
        assert record.getMessage() == "plugin.dependency_error"
        assert vars(record)["attributes"]["error_class"] == error_class
        assert record.exc_info is None
        assert "private-" not in StructuredJSONFormatter().format(record)

    def test_request_with_plugin_daemon_response_applies_transformer(self, mocker: MockerFixture):
        client = BasePluginClient()
        mocker.patch.object(client, "_request", return_value=_ResponseStub({"code": 0, "message": "", "data": True}))

        transformed = {}

        def transformer(payload):
            transformed.update(payload)
            return payload

        result = client._request_with_plugin_daemon_response("GET", "plugin/tenant/path", bool, transformer=transformer)

        assert result is True
        assert transformed == {"code": 0, "message": "", "data": True}

    def test_request_with_plugin_daemon_response_accepts_legacy_plugin_list_data_array(self, mocker: MockerFixture):
        client = BasePluginClient()
        mocker.patch.object(client, "_request", return_value=_ResponseStub({"code": 0, "message": "", "data": []}))

        result = client._request_with_plugin_daemon_response("GET", "plugin/tenant/management/list", PluginListResponse)

        assert result.list == []
        assert result.total == 0

    def test_request_with_plugin_daemon_response_accepts_legacy_plugin_list_top_level_array(
        self, mocker: MockerFixture
    ):
        client = BasePluginClient()
        mocker.patch.object(client, "_request", return_value=_ResponseStub([]))

        result = client._request_with_plugin_daemon_response("GET", "plugin/tenant/management/list", PluginListResponse)

        assert result.list == []
        assert result.total == 0

    def test_request_with_plugin_daemon_response_stream_malformed_json_error(self, mocker: MockerFixture):
        client = BasePluginClient()
        mocker.patch.object(client, "_stream_request", return_value=iter(['{"error":"bad-line"}']))

        with pytest.raises(PluginDaemonInternalServerError, match="Invalid response"):
            list(client._request_with_plugin_daemon_response_stream("GET", "p", bool))

    def test_request_with_plugin_daemon_response_stream_plugin_daemon_inner_error(self, mocker: MockerFixture):
        client = BasePluginClient()
        mocker.patch.object(
            client, "_stream_request", return_value=iter(['{"code":-500,"message":"not-json","data":null}'])
        )

        with pytest.raises(PluginDaemonInnerError) as exc_info:
            list(client._request_with_plugin_daemon_response_stream("GET", "p", bool))
        assert exc_info.value.message == "not-json"

    def test_request_with_plugin_daemon_response_stream_plugin_daemon_error(self, mocker: MockerFixture):
        client = BasePluginClient()
        mocker.patch.object(client, "_stream_request", return_value=iter(['{"code":-1,"message":"err","data":null}']))

        with pytest.raises(PluginDaemonInnerError) as exc_info:
            list(client._request_with_plugin_daemon_response_stream("GET", "p", bool))
        assert exc_info.value.code == -1
        assert exc_info.value.message == "err"

    def test_request_with_plugin_daemon_response_stream_empty_data_error(self, mocker: MockerFixture):
        client = BasePluginClient()
        mocker.patch.object(client, "_stream_request", return_value=iter(['{"code":0,"message":"","data":null}']))

        with pytest.raises(PluginDaemonInternalServerError, match="got empty data"):
            list(client._request_with_plugin_daemon_response_stream("GET", "p", bool))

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
    def test_handle_plugin_daemon_error_trigger_branches(self, error_type, expected):
        client = BasePluginClient()
        message = json.dumps({"error_type": error_type, "message": "m"})

        with pytest.raises(expected):
            client._handle_plugin_daemon_error("PluginInvokeError", message)

    def test_handle_plugin_daemon_error_maps_unsupported_polling_to_typed_exception(self):
        client = BasePluginClient()
        message = json.dumps({"error_type": PluginLLMPollingUnsupportedError.__name__, "message": "m"})

        with pytest.raises(PluginLLMPollingUnsupportedError):
            client._handle_plugin_daemon_error("PluginInvokeError", message)

    def test_handle_plugin_daemon_error_maps_runtime_error_to_typed_exception(self):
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
        monkeypatch.setattr(base, "_httpx_client", client)
        agent = PluginAgentClient()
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
    config_overrides: Callable[..., None], replace_existing: bool, monkeypatch: pytest.MonkeyPatch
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
        monkeypatch.setattr(base, "_httpx_client", client)
        response = BasePluginClient()._request(
            "POST", "plugin/tenant/dispatch/agent_strategy/invoke", headers={"X-Dify-Invocation-Id": "current"}
        )
        assert trace.get_current_span() is parent
    provider.shutdown()
    wire = trace.get_current_span(TraceContextTextMapPropagator().extract(response.request.headers)).get_span_context()
    assert list(wire.trace_state) == ["difyagent", *(key for key, _ in vendors[:31])]
    assert agent_parent_from_trace("tenant", wire) == "current"
    assert _agent_state("", "current", wire.trace_id) == ""
    assert agent_parent_from_trace("", wire) == ""
