import json
import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import mock
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from flask import Flask, Response, stream_with_context
from opentelemetry import propagate
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.propagators.b3 import B3MultiFormat
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import NonRecordingSpan, SpanContext, SpanKind, use_span
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.test import Client

from core.logging.context import (
    LoggingContext,
    get_logging_context,
    get_request_id,
    get_trace_context,
    set_identity_context,
)
from extensions import ext_request_logging
from extensions.ext_request_logging import _is_content_type_json, _log_request_finished, init_app
from extensions.otel.instrumentation import bind_authenticated_context
from tests.helpers.unit.config_override import apply_config_overrides, config_overrides_context


def test_is_content_type_json() -> None:
    """
    Test the _is_content_type_json function.
    """

    assert _is_content_type_json("application/json") is True
    # content type header with charset option.
    assert _is_content_type_json("application/json; charset=utf-8") is True
    # content type header with charset option, in uppercase.
    assert _is_content_type_json("APPLICATION/JSON; CHARSET=UTF-8") is True
    assert _is_content_type_json("text/html") is False
    assert _is_content_type_json("") is False


_KEY_NEEDLE = "needle"
_VALUE_NEEDLE = _KEY_NEEDLE[::-1]
_RESPONSE_NEEDLE = "response"


def _get_test_app() -> Flask:
    app = Flask(__name__)

    @app.route("/", methods=["GET", "POST"])
    def handler() -> str:
        return _RESPONSE_NEEDLE

    return app


# NOTE(QuantumGhost): Due to the design of Flask, we need to use monkey patch to write tests.


@pytest.fixture
def mock_request_receiver(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    mock_log_request_started = mock.Mock()
    monkeypatch.setattr(ext_request_logging, "_log_request_started", mock_log_request_started)
    return mock_log_request_started


@pytest.fixture
def mock_response_receiver(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    mock_log_request_finished = mock.Mock()
    monkeypatch.setattr(ext_request_logging, "_log_request_finished", mock_log_request_finished)
    return mock_log_request_finished


@pytest.fixture
def enable_request_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, ENABLE_REQUEST_LOGGING=True)


def _captured_records(caplog: pytest.LogCaptureFixture, level: int) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == ext_request_logging.logger.name and record.levelno == level
    ]


def _log_args(record: logging.LogRecord) -> list[str]:
    assert isinstance(record.args, tuple)
    args = [arg for arg in record.args if isinstance(arg, str)]
    assert len(args) == len(record.args)
    return args


class TestRequestLoggingExtension:
    def test_receiver_should_not_be_invoked_if_configuration_is_disabled(
        self,
        monkeypatch: pytest.MonkeyPatch,
        mock_request_receiver: MagicMock,
        mock_response_receiver: MagicMock,
    ) -> None:
        apply_config_overrides(monkeypatch, ENABLE_REQUEST_LOGGING=False)

        app = _get_test_app()
        init_app(app)

        with app.test_client() as client:
            client.get("/")

        mock_request_receiver.assert_not_called()
        mock_response_receiver.assert_not_called()

    @pytest.mark.usefixtures("enable_request_logging")
    def test_receiver_should_be_called_if_enabled(
        self,
        mock_request_receiver: MagicMock,
        mock_response_receiver: MagicMock,
    ) -> None:
        """
        Test the request logging extension with JSON data.
        """

        app = _get_test_app()
        init_app(app)

        with app.test_client() as client:
            client.post("/", json={_KEY_NEEDLE: _VALUE_NEEDLE})

        mock_request_receiver.assert_called_once()
        mock_response_receiver.assert_called_once()


class TestLoggingLevel:
    @pytest.mark.usefixtures("enable_request_logging")
    def test_logging_should_be_skipped_if_level_is_above_debug(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO, logger=ext_request_logging.logger.name)
        app = _get_test_app()
        init_app(app)

        with app.test_client() as client:
            client.post("/", json={_KEY_NEEDLE: _VALUE_NEEDLE})
        assert not _captured_records(caplog, logging.DEBUG)


class TestRequestReceiverLogging:
    @pytest.mark.usefixtures("enable_request_logging", "mock_response_receiver")
    def test_non_json_request(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger=ext_request_logging.logger.name)
        app = _get_test_app()
        init_app(app)

        with app.test_client() as client:
            client.post("/", data="plain text")
        debug_records = _captured_records(caplog, logging.DEBUG)
        assert len(debug_records) == 1
        record = debug_records[0]
        assert "Received Request" in record.msg
        assert record.args == ("POST", "/")
        assert "Request Body" not in record.msg

    @pytest.mark.usefixtures("enable_request_logging", "mock_response_receiver")
    def test_json_request(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger=ext_request_logging.logger.name)
        app = _get_test_app()
        init_app(app)

        with app.test_client() as client:
            client.post("/", json={_KEY_NEEDLE: _VALUE_NEEDLE})
        debug_records = _captured_records(caplog, logging.DEBUG)
        assert len(debug_records) == 1
        record = debug_records[0]
        args = _log_args(record)
        assert "Received Request" in record.msg
        assert "Request Body" in record.msg
        assert args[0] == "POST"
        assert args[1] == "/"
        assert _KEY_NEEDLE in args[2]

    @pytest.mark.usefixtures("enable_request_logging", "mock_response_receiver")
    def test_json_request_with_empty_body(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger=ext_request_logging.logger.name)
        app = _get_test_app()
        init_app(app)

        with app.test_client() as client:
            client.post("/", headers={"Content-Type": "application/json"})

        debug_records = _captured_records(caplog, logging.DEBUG)
        assert len(debug_records) == 1
        record = debug_records[0]
        assert "Received Request" in record.msg
        assert "Request Body" not in record.msg
        assert record.args == ("POST", "/")

    @pytest.mark.usefixtures("enable_request_logging", "mock_response_receiver")
    def test_json_request_with_invalid_json_as_body(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger=ext_request_logging.logger.name)
        app = _get_test_app()
        init_app(app)

        with app.test_client() as client:
            client.post(
                "/",
                headers={"Content-Type": "application/json"},
                data="{",
            )
        assert not _captured_records(caplog, logging.DEBUG)
        error_records = _captured_records(caplog, logging.ERROR)
        assert len(error_records) == 1
        assert error_records[0].message == "Failed to parse JSON request"


class TestResponseReceiverLogging:
    @pytest.mark.usefixtures("enable_request_logging")
    def test_non_json_response(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger=ext_request_logging.logger.name)
        app = _get_test_app()
        response = Response(
            "OK",
            headers={"Content-Type": "text/plain"},
        )
        _log_request_finished(app, response)
        debug_records = _captured_records(caplog, logging.DEBUG)
        assert len(debug_records) == 1
        record = debug_records[0]
        args = _log_args(record)
        assert "Response" in record.msg
        assert "200" in args[0]
        assert args[1] == "text/plain"
        assert "Response Body" not in record.msg

    @pytest.mark.usefixtures("enable_request_logging", "mock_response_receiver")
    def test_json_response(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger=ext_request_logging.logger.name)
        app = _get_test_app()
        response = Response(
            json.dumps({_KEY_NEEDLE: _VALUE_NEEDLE}),
            headers={"Content-Type": "application/json"},
        )
        _log_request_finished(app, response)
        debug_records = _captured_records(caplog, logging.DEBUG)
        assert len(debug_records) == 1
        record = debug_records[0]
        args = _log_args(record)
        assert "Response" in record.msg
        assert "Response Body" in record.msg
        assert "200" in args[0]
        assert args[1] == "application/json"
        assert _KEY_NEEDLE in args[2]

    @pytest.mark.usefixtures("enable_request_logging", "mock_response_receiver")
    def test_json_request_with_invalid_json_as_body(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger=ext_request_logging.logger.name)
        app = _get_test_app()

        response = Response(
            "{",
            headers={"Content-Type": "application/json"},
        )
        _log_request_finished(app, response)
        assert not _captured_records(caplog, logging.DEBUG)
        error_records = _captured_records(caplog, logging.ERROR)
        assert len(error_records) == 1
        assert error_records[0].message == "Failed to parse JSON response"


class TestResponseUnmodified:
    def test_when_request_logging_disabled(self) -> None:
        app = _get_test_app()
        init_app(app)

        with app.test_client() as client:
            response = client.post(
                "/",
                headers={"Content-Type": "application/json"},
                data="{",
            )
        assert response.text == _RESPONSE_NEEDLE
        assert response.status_code == 200

    @pytest.mark.usefixtures("enable_request_logging")
    def test_when_request_logging_enabled(self) -> None:
        app = _get_test_app()
        init_app(app)

        with app.test_client() as client:
            response = client.post(
                "/",
                headers={"Content-Type": "application/json"},
                data="{",
            )
        assert response.text == _RESPONSE_NEEDLE
        assert response.status_code == 200


def test_access_line_omits_unmatched_path_and_untrusted_trace_header(caplog: pytest.LogCaptureFixture) -> None:
    app = _get_test_app()
    with (
        app.test_request_context("/secret-path", method="POST"),
        use_span(NonRecordingSpan(SpanContext(1, 0, False))),
        caplog.at_level(logging.INFO, logger=ext_request_logging.__name__),
    ):
        _log_request_finished(app, Response(status=204, headers={"X-Trace-Id": "untrusted"}))

    (record,) = _captured_records(caplog, logging.INFO)
    assert record.getMessage().strip() == "POST - 204 -"
    assert "http.route" not in vars(record)["attributes"]


@pytest.fixture(scope="module")
def instrumented_api() -> Iterator[tuple[Flask, InMemorySpanExporter]]:
    from app_factory import create_flask_app_with_configs

    app = create_flask_app_with_configs()
    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    instrumentor = FlaskInstrumentor()
    instrumentor.instrument_app(app, tracer_provider=provider)
    with config_overrides_context(ENABLE_REQUEST_LOGGING=True):
        init_app(app)

    @app.post("/items/<item>")
    def item(item: str) -> tuple[str, int]:
        if item == "denied":
            return "denied", 401
        bind_authenticated_context(tenant_id="tenant", user_id="user", user_type="enduser", app_id="app")
        return "private-response", 201

    try:
        yield app, exporter
    finally:
        instrumentor.uninstrument_app(app)
        provider.shutdown()


@pytest.mark.parametrize("incoming", ["gateway_Ab.01-Z", "x", "x" * 128, None, "", "x" * 129, "a b", "a/b", "é"])
@pytest.mark.usefixtures("enable_request_logging")
@config_overrides_context(ENABLE_OTEL=True, REQUEST_ID_TRUSTED_PROXY_CIDRS="127.0.0.1/32")
def test_access_correlation_and_header_validation(
    instrumented_api: tuple[Flask, InMemorySpanExporter], incoming: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    app, exporter = instrumented_api
    exporter.clear()
    headers = {"Authorization": "Bearer private-key"}
    if incoming is not None:
        headers["X-Request-ID"] = incoming
    with caplog.at_level(logging.INFO, logger=ext_request_logging.__name__):
        client = app.test_client()
        client.set_cookie("session", "private-cookie")
        response = client.post(
            "/items/private-item?secret=private-query", headers=headers, json={"body": "private-body"}
        )
    assert response.status_code == 201
    assert get_logging_context() == LoggingContext()
    (span,) = exporter.get_finished_spans()
    assert span.kind == SpanKind.SERVER
    assert span.attributes is not None
    assert span.context is not None
    (record,) = _captured_records(caplog, logging.INFO)
    attributes = vars(record)["attributes"]
    request_id = attributes["request_id"]
    if incoming in ("gateway_Ab.01-Z", "x", "x" * 128):
        assert request_id == incoming
    else:
        assert UUID(request_id).version == 4
    assert span.attributes["dify.request_id"] == request_id
    assert span.attributes["dify.app_id"] == "app"
    assert attributes == {
        "http.request.method": "POST",
        "http.route": "/items/<item>",
        "http.response.status_code": 201,
        "duration_ms": attributes["duration_ms"],
        "request_id": request_id,
        "app_id": "app",
    }
    assert attributes["duration_ms"] >= 0
    assert f"{span.context.trace_id:032x}" in record.getMessage()
    assert "private-" not in record.getMessage() + str(attributes)


@pytest.mark.usefixtures("enable_request_logging")
@config_overrides_context(ENABLE_OTEL=True, REQUEST_ID_TRUSTED_PROXY_CIDRS="127.0.0.1/32")
def test_denied_request_has_only_request_correlation(
    instrumented_api: tuple[Flask, InMemorySpanExporter], caplog: pytest.LogCaptureFixture
) -> None:
    app, exporter = instrumented_api
    exporter.clear()
    with caplog.at_level(logging.INFO, logger=ext_request_logging.__name__):
        response = app.test_client().post("/items/denied", headers={"X-Request-ID": "denied-id"})
    assert response.status_code == 401
    (span,) = exporter.get_finished_spans()
    assert span.attributes is not None
    assert {k: v for k, v in span.attributes.items() if k.startswith("dify.")} == {"dify.request_id": "denied-id"}
    (record,) = _captured_records(caplog, logging.INFO)
    assert vars(record)["attributes"]["http.response.status_code"] == 401
    assert "app_id" not in vars(record)["attributes"]
    assert get_logging_context() == LoggingContext()


def test_parallel_requests_and_cancelled_stream_clear_all_context(monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, ENABLE_REQUEST_LOGGING=False, REQUEST_ID_TRUSTED_PROXY_CIDRS="127.0.0.1/32")
    app = Flask(__name__)
    init_app(app)
    barrier = Barrier(2, timeout=10)

    @app.get("/tenant/<tenant>")
    def simultaneous(tenant: str) -> str:
        set_identity_context(tenant_id=tenant, user_id=f"user-{tenant}", user_type="account", app_id=f"app-{tenant}")
        barrier.wait()
        ctx = get_logging_context()
        return f"{ctx.request_id}/{ctx.identity.tenant_id}/{ctx.identity.user_id}/{ctx.app_id}"

    @app.get("/stream")
    def stream() -> Response:
        set_identity_context(tenant_id="cancelled", app_id="cancelled")
        return Response(stream_with_context(iter(["first", "second"])))

    def fetch(tenant: str) -> str:
        response = app.test_client().get(f"/tenant/{tenant}", headers={"X-Request-ID": f"req-{tenant}"})
        assert get_logging_context() == LoggingContext()
        return response.get_data(as_text=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(fetch, ["a", "b"])) == ["req-a/a/user-a/app-a", "req-b/b/user-b/app-b"]
    response = app.test_client().get("/stream", buffered=False)
    assert next(iter(response.response)) == b"first"
    response.close()
    assert get_logging_context() == LoggingContext()


@pytest.mark.parametrize(
    ("proxy_cidrs", "peer", "forwarded", "trusted"),
    [
        ("", "192.0.2.1", "192.0.2.1", False),
        ("192.0.2.1/32", "198.51.100.1", "192.0.2.1", False),
        ("192.0.2.1/32", "192.0.2.1", "198.51.100.1", True),
        ("192.0.2.1/32,invalid", "192.0.2.1", "198.51.100.1", False),
    ],
)
def test_request_id_uses_transport_peer(proxy_cidrs: str, peer: str, forwarded: str, trusted: bool) -> None:
    app = Flask(__name__)
    client = Client(ProxyFix(app, x_for=1))
    app.add_url_rule("/", view_func=get_request_id)
    init_app(app)
    with config_overrides_context(REQUEST_ID_TRUSTED_PROXY_CIDRS=proxy_cidrs):
        response = client.get(
            "/",
            headers={"X-Request-ID": "gateway-id", "X-Forwarded-For": forwarded},
            environ_overrides={"REMOTE_ADDR": peer},
        )
    request_id = response.get_data(as_text=True)
    if trusted:
        assert request_id == "gateway-id"
    else:
        assert UUID(request_id).version == 4


@pytest.mark.parametrize("format", ["w3c", "b3"])
@pytest.mark.usefixtures("enable_request_logging")
@config_overrides_context(ENABLE_OTEL=True, REQUEST_ID_TRUSTED_PROXY_CIDRS="127.0.0.1/32")
def test_inherited_trace_propagates_without_becoming_log_correlation(
    instrumented_api: tuple[Flask, InMemorySpanExporter], caplog: pytest.LogCaptureFixture, format: str
) -> None:
    app, exporter = instrumented_api
    exporter.clear()
    trace_id = "0123456789abcdef0123456789abcdef"
    span_id = "0123456789abcdef"
    original = propagate.get_global_textmap()
    if format == "w3c":
        propagator = TraceContextTextMapPropagator()
        headers = {"traceparent": f"00-{trace_id}-{span_id}-01"}
    else:
        propagator = B3MultiFormat()
        headers = {"X-B3-TraceID": trace_id, "X-B3-SpanID": span_id, "X-B3-Sampled": "1"}
    propagate.set_global_textmap(propagator)
    try:
        with caplog.at_level(logging.INFO, logger=ext_request_logging.__name__):
            app.test_client().post("/items/test", headers={**headers, "X-Request-ID": "gateway-id"})
        (span,) = exporter.get_finished_spans()
        assert span.context is not None
        assert span.context.trace_id == int(trace_id, 16)
        (record,) = _captured_records(caplog, logging.INFO)
        assert trace_id not in record.getMessage()
        assert vars(record)["attributes"]["request_id"] == "gateway-id"
        assert get_trace_context() == ("", "")

        caplog.clear()
        with caplog.at_level(logging.INFO, logger=ext_request_logging.__name__):
            app.test_client().post("/items/test")
        (_, new_span) = exporter.get_finished_spans()
        assert new_span.context is not None
        (record,) = _captured_records(caplog, logging.INFO)
        assert f"{new_span.context.trace_id:032x}" in record.getMessage()
    finally:
        propagate.set_global_textmap(original)


@pytest.mark.usefixtures("enable_request_logging")
def test_binding_lookup_keeps_only_access_metadata(caplog: pytest.LogCaptureFixture) -> None:
    app = Flask(__name__)
    init_app(app)
    path = "/inner/api/knowledge-fs/tidb-binding"

    @app.post(path)
    def credentials() -> dict[str, str]:
        return {"sealed": "sensitive-binding"}

    caplog.set_level(logging.DEBUG, logger=ext_request_logging.logger.name)
    with app.test_client() as client:
        assert client.post(path, json={"tenant_id": "private-tenant"}).status_code == 200
    assert path in caplog.text
    assert "private-tenant" not in caplog.text
    assert "sensitive-binding" not in caplog.text
