import hmac
import json
import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import mock
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from flask import Flask, Response, request, request_finished, stream_with_context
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

from controllers.openapi._audit import emit_personal_request
from core.logging.context import (
    LoggingContext,
    get_logging_context,
    get_request_id,
    get_trace_context,
    get_trace_id,
    is_trace_correlation_suppressed,
    set_identity_context,
)
from extensions import ext_celery, ext_request_logging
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
        assert args == ["POST", "/"]
        assert _KEY_NEEDLE not in record.message
        assert _VALUE_NEEDLE not in record.message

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
        assert _captured_records(caplog, logging.DEBUG)[0].args == ("POST", "/")
        assert not _captured_records(caplog, logging.ERROR)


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
        assert args[1] == "other"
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
        assert args == ["200", "application/json"]
        assert _KEY_NEEDLE not in record.message
        assert _VALUE_NEEDLE not in record.message

    @pytest.mark.usefixtures("enable_request_logging", "mock_response_receiver")
    def test_json_request_with_invalid_json_as_body(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger=ext_request_logging.logger.name)
        app = _get_test_app()

        response = Response(
            "{",
            headers={"Content-Type": "application/json"},
        )
        _log_request_finished(app, response)
        assert _captured_records(caplog, logging.DEBUG)[0].args == ("200", "application/json")
        assert not _captured_records(caplog, logging.ERROR)


@pytest.mark.usefixtures("enable_request_logging")
@pytest.mark.parametrize("level", [logging.INFO, logging.DEBUG])
def test_access_logging_never_reads_or_logs_payloads(level: int, caplog: pytest.LogCaptureFixture) -> None:
    app = Flask(__name__)
    init_app(app)

    @app.post("/models/<model>")
    def dispatch(model: str) -> Response:
        assert model == "private-path"
        assert request.get_json()["prompt"] == "private-input"
        return Response(iter(['{"answer":"private-output"}']), content_type="application/json; token=private-header")

    with caplog.at_level(level, logger=ext_request_logging.logger.name):
        response = app.test_client().post(
            "/models/private-path?token=private-query",
            headers={"Authorization": "Bearer private-auth"},
            json={"prompt": "private-input", "api_key": "private-key", "attachment": "private-data"},
            buffered=False,
        )
    assert response.is_streamed
    assert response.get_json() == {"answer": "private-output"}
    assert "/models/<model>" in caplog.text
    assert "private-" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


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


@pytest.fixture(scope="module")
def request_id_client() -> Client:
    app = Flask(__name__)

    @app.get("/")
    def resolved_id() -> str:
        assert "X-Dify-Request-ID-Proof" not in request.headers
        return get_request_id()

    init_app(app)
    return Client(ProxyFix(app, x_for=1))


@pytest.mark.parametrize(
    ("proxy_cidrs", "peer", "forwarded", "trusted"),
    [
        ("", "192.0.2.1", "192.0.2.1", False),
        ("192.0.2.1/32", "198.51.100.1", "192.0.2.1", False),
        ("192.0.2.1/32", "192.0.2.1", "198.51.100.1", True),
        ("192.0.2.1/32,invalid", "192.0.2.1", "198.51.100.1", False),
    ],
)
def test_request_id_uses_transport_peer(
    request_id_client: Client, proxy_cidrs: str, peer: str, forwarded: str, trusted: bool
) -> None:
    with config_overrides_context(REQUEST_ID_TRUSTED_PROXY_CIDRS=proxy_cidrs, REQUEST_ID_TRUSTED_PROXY_SECRET=""):
        response = request_id_client.get(
            "/",
            headers={"X-Request-ID": "gateway-id", "X-Forwarded-For": forwarded},
            environ_overrides={"REMOTE_ADDR": peer},
        )
    assert response.status_code == 200
    request_id = response.get_data(as_text=True)
    if trusted:
        assert request_id == "gateway-id"
    else:
        assert UUID(request_id).version == 4


_SECRET = "test-shared-secret"
_GATEWAY_ID = "11111111-2222-4333-8444-555555555555"
_PROOF = "v1=af2b4bff434f544b44b714a67128bed474e7fc2f94a439226b1b608271e0cdb4"
_PEER_CIDR = "192.0.2.1/32"


@pytest.mark.parametrize(
    ("secret", "cidrs", "incoming", "proof", "trusted"),
    [
        pytest.param(_SECRET, "", _GATEWAY_ID, _PROOF, True, id="gateway-v1-vector"),
        (" \t" + _SECRET + " ", " ", _GATEWAY_ID, _PROOF, True),
        (_SECRET, "", _GATEWAY_ID, None, False),
        ("wrong-key", "", _GATEWAY_ID, _PROOF, False),
        pytest.param("\udcff", "", _GATEWAY_ID, _PROOF, False, id="invalid-utf8-key"),
        (_SECRET, "", "tampered", _PROOF, False),
        (_SECRET, "", _GATEWAY_ID + " ", _PROOF, False),
        (_SECRET, "", None, _PROOF, False),
        (_SECRET, "", _GATEWAY_ID, "v2=" + _PROOF[3:], False),
        (_SECRET, "", _GATEWAY_ID, "v1=" + _PROOF[3:].upper(), False),
        (_SECRET, "", _GATEWAY_ID, _PROOF[:-1], False),
        (_SECRET, "", _GATEWAY_ID, _PROOF + " ", False),
        (_SECRET, "", _GATEWAY_ID, " " + _PROOF, False),
        (_SECRET, "", _GATEWAY_ID, "v1=" + "é" * 64, False),
        (_SECRET, "", _GATEWAY_ID, _PROOF + "," + _PROOF, False),
        (_SECRET, _PEER_CIDR, _GATEWAY_ID, _PROOF, True),
        (_SECRET, _PEER_CIDR, _GATEWAY_ID, None, False),
        (_SECRET, _PEER_CIDR, _GATEWAY_ID, "v1=" + "0" * 64, False),
        (_SECRET, "198.51.100.1/32", _GATEWAY_ID, _PROOF, False),
        (_SECRET, _PEER_CIDR + ",invalid", _GATEWAY_ID, _PROOF, False),
        (" \t", _PEER_CIDR, _GATEWAY_ID, "malformed", True),
        ("", "", _GATEWAY_ID, _PROOF, False),
    ],
)
def test_request_id_proxy_proof(
    request_id_client: Client, secret: str, cidrs: str, incoming: str | None, proof: str | None, trusted: bool
) -> None:
    headers = {"X-Forwarded-For": "198.51.100.1"}
    if incoming is not None:
        headers["X-Request-ID"] = incoming
    if proof is not None:
        headers["X-Dify-Request-ID-Proof"] = proof
    with config_overrides_context(REQUEST_ID_TRUSTED_PROXY_SECRET=secret, REQUEST_ID_TRUSTED_PROXY_CIDRS=cidrs):
        response = request_id_client.get("/", headers=headers, environ_overrides={"REMOTE_ADDR": "192.0.2.1"})
    assert response.status_code == 200
    resolved = response.get_data(as_text=True)
    if trusted:
        assert resolved == incoming
    else:
        assert resolved != incoming
        assert UUID(resolved).version == 4
    assert get_logging_context() == LoggingContext()


@pytest.mark.parametrize("incoming", ["gateway_Ab.01-Z", "unsafe/id", "x" * 129, " leading", "trailing "])
def test_valid_proof_does_not_bypass_id_validation(request_id_client: Client, incoming: str) -> None:
    secret = "密钥"
    digest = hmac.new(secret.encode(), f"dify-request-id-v1:{incoming}".encode(), "sha256").hexdigest()
    with config_overrides_context(REQUEST_ID_TRUSTED_PROXY_SECRET=secret, REQUEST_ID_TRUSTED_PROXY_CIDRS=""):
        response = request_id_client.get(
            "/", headers={"X-Request-ID": incoming, "X-Dify-Request-ID-Proof": f"v1={digest}"}
        )
    assert response.status_code == 200
    resolved = response.get_data(as_text=True)
    if incoming == "gateway_Ab.01-Z":
        assert resolved == incoming
    else:
        assert UUID(resolved).version == 4


@pytest.mark.parametrize("proof", [_PROOF, _PROOF + "-malformed", "v1=" + "0" * 64])
@config_overrides_context(
    ENABLE_OTEL=True,
    ENABLE_REQUEST_LOGGING=True,
    REQUEST_ID_TRUSTED_PROXY_SECRET=_SECRET,
    REQUEST_ID_TRUSTED_PROXY_CIDRS="",
)
def test_proof_is_consumed_before_telemetry_and_task_publication(
    instrumented_api: tuple[Flask, InMemorySpanExporter],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    proof: str,
) -> None:
    app, exporter = instrumented_api
    exporter.clear()
    monkeypatch.setenv("OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_SERVER_REQUEST", "X-.*")
    task_headers: dict[str, object] = {}

    def publish_and_audit(_sender: Flask, response: Response) -> None:
        ext_celery.before_task_publish.send(sender="test.publish", headers=task_headers)
        emit_personal_request(
            token_id="token",
            account_id="account",
            operation="item",
            target_route="/items/<item>",
            target_ids={},
            http_status=response.status_code,
            streaming=False,
            trace_id=get_trace_id(),
        )

    headers = {
        "X-Request-ID": _GATEWAY_ID,
        "X-Dify-Request-ID-Proof": proof,
        "X-Probe": "captured",
        "traceparent": "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01",
    }
    with request_finished.connected_to(publish_and_audit, app), caplog.at_level(logging.DEBUG):
        response = app.test_client().post("/items/test", headers=headers)
    assert response.status_code == 201
    assert response.text == "private-response"
    assert "X-Dify-Request-ID-Proof" not in response.headers
    (record,) = _captured_records(caplog, logging.INFO)
    resolved = vars(record)["attributes"]["request_id"]
    if proof == _PROOF:
        assert resolved == _GATEWAY_ID
    else:
        assert resolved != _GATEWAY_ID
        assert UUID(resolved).version == 4
    (audit,) = [r for r in caplog.records if vars(r).get("event") == "pat.request.openapi"]
    assert vars(audit)["trace_id"] == ""
    assert task_headers == {"X-Request-ID": resolved, "dify_suppress_trace_correlation": True}
    (span,) = exporter.get_finished_spans()
    assert span.attributes is not None
    assert span.attributes["dify.request_id"] == resolved
    assert span.attributes["http.request.header.x_probe"] == ("captured",)
    assert "http.request.header.x_dify_request_id_proof" not in span.attributes
    outputs = str(([vars(r) for r in caplog.records], span.to_json(), response.headers, response.text, task_headers))
    assert _SECRET not in outputs
    assert proof not in outputs
    assert get_logging_context() == LoggingContext()
    assert not is_trace_correlation_suppressed()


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
