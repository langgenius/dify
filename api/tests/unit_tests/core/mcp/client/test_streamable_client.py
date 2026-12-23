"""
Tests for the StreamableHTTP client transport.

Contains tests for only the client side of the StreamableHTTP transport.
"""

import json
import queue
import threading
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from typing import TypedDict, override
from unittest.mock import patch

import httpx
import pytest
from httpx_sse import ServerSentEvent, SSEError
from pydantic import ValidationError

from core.mcp.client.streamable_client import (
    LAST_EVENT_ID,
    MCP_SESSION_ID,
    RequestContext,
    ResumptionError,
    ServerToClientQueue,
    StreamableHTTPError,
    StreamableHTTPTransport,
    streamablehttp_client,
)
from core.mcp.error import MCPConnectionError
from core.mcp.session.client_session import ClientSession
from core.mcp.types import (
    INTERNAL_ERROR,
    ClientMessageMetadata,
    JSONRPCError,
    JSONRPCMessage,
    JSONRPCNotification,
    JSONRPCRequest,
    JSONRPCResponse,
    ServerMessageMetadata,
    SessionMessage,
)

SSE_HEADERS = {"content-type": "text/event-stream"}
CREATE_CLIENT = "core.mcp.client.streamable_client.create_ssrf_proxy_mcp_http_client"
NOTIFICATION: dict[str, object] = {"jsonrpc": "2.0", "method": "notifications/something"}
# The source sends this positive value; JSON-RPC defines -32600, so it is probably a mistake, not a promise.
SENT_ERROR_CODE = 32600


class TimeoutOptions(TypedDict, total=False):
    timeout: float | timedelta
    sse_read_timeout: float | timedelta


class CloseOptions(TypedDict, total=False):
    terminate_on_close: bool


# ── helpers ───────────────────────────────────────────────────────────────────


def _make_request_msg(method: str = "ping", req_id: int = 1) -> JSONRPCMessage:
    return JSONRPCMessage(root=JSONRPCRequest(jsonrpc="2.0", id=req_id, method=method))


def _make_response_msg(req_id: int = 1) -> JSONRPCMessage:
    return JSONRPCMessage(root=JSONRPCResponse(jsonrpc="2.0", id=req_id, result={}))


def _make_notification_msg(method: str = "notifications/initialized") -> JSONRPCMessage:
    return JSONRPCMessage(root=JSONRPCNotification(jsonrpc="2.0", method=method))


def _result(req_id: int = 1) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": req_id, "result": {}}


def _sse(*payloads: dict[str, object]) -> str:
    return "".join(f"data: {json.dumps(payload)}\n\n" for payload in payloads)


def _new_transport(url: str = "http://example.com/mcp", **kwargs) -> StreamableHTTPTransport:
    return StreamableHTTPTransport(url, **kwargs)


def _make_ctx(
    transport: StreamableHTTPTransport,
    q: queue.Queue,
    client: httpx.Client,
    message: JSONRPCMessage | None = None,
    metadata: ClientMessageMetadata | None = None,
) -> RequestContext:
    return RequestContext(
        client=client,
        headers=transport.request_headers,
        session_id=transport.session_id,
        session_message=SessionMessage(message or _make_request_msg("tools/list", 1)),
        metadata=metadata,
        server_to_client_queue=q,
        sse_read_timeout=60,
    )


def _client_returning(response: httpx.Response) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(lambda _request: response))


@contextmanager
def _client_answering_once(
    is_expected: Callable[[httpx.Request], bool], response: httpx.Response
) -> Generator[httpx.Client]:
    """Answer exactly one expected request.

    pytest.fail does not raise an Exception, so code under test that swallows errors cannot hide it.
    """
    responses = [response]

    def respond(request: httpx.Request) -> httpx.Response:
        if not responses or not is_expected(request):
            pytest.fail(f"Unexpected request: {request.method} {request.url} {request.headers} {request.extensions}")
        return responses.pop()

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        yield client
    assert not responses, "The expected request was not sent"


def _payload(item: object) -> dict[str, object]:
    """Return the JSON-RPC payload of a delivered message."""
    assert isinstance(item, SessionMessage)
    return item.message.model_dump(exclude_none=True)


def _payloads(q: queue.Queue) -> list[dict[str, object]]:
    """Take every queued message, in order."""
    return [_payload(q.get_nowait()) for _ in range(q.qsize())]


# ── streamablehttp_client ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({}, httpx.Timeout(30, read=300)),
        ({"timeout": 12, "sse_read_timeout": 34}, httpx.Timeout(12, read=34)),
        (
            {"timeout": timedelta(milliseconds=1500), "sse_read_timeout": timedelta(minutes=2)},
            httpx.Timeout(1.5, read=120),
        ),
    ],
    ids=["default", "seconds", "timedelta"],
)
def test_streamablehttp_client_timeout_configuration(
    monkeypatch: pytest.MonkeyPatch, options: TimeoutOptions, expected: httpx.Timeout
):
    """Pass configured timeouts and authorization to the HTTP client factory."""
    configurations: list[tuple[dict[str, str], httpx.Timeout]] = []

    def create_client(*, headers: dict[str, str], timeout: httpx.Timeout) -> httpx.Client:
        configurations.append((headers, timeout))
        return httpx.Client(
            headers=headers, timeout=timeout, transport=httpx.MockTransport(lambda _r: httpx.Response(200))
        )

    monkeypatch.setattr(CREATE_CLIENT, create_client)
    with streamablehttp_client("http://test.example/mcp", headers={"Authorization": "Bearer test-token"}, **options):
        assert len(configurations) == 1
        headers, timeout = configurations[0]
        assert headers["Authorization"] == "Bearer test-token"
        assert timeout == expected


def test_streamablehttp_client_headers_propagation(monkeypatch: pytest.MonkeyPatch):
    """Send custom headers on an actual serialized HTTP request."""
    custom_headers = {
        "Authorization": "Bearer header-token",
        "X-Custom-Header": "test-value",
        "User-Agent": "test-client/1.0",
    }
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_result())

    def create_client(*, headers: dict[str, str], timeout: httpx.Timeout) -> httpx.Client:
        return httpx.Client(headers=headers, timeout=timeout, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(CREATE_CLIENT, create_client)
    with streamablehttp_client("http://test.example/mcp", headers=custom_headers) as (read_queue, write_queue, _):
        write_queue.put(SessionMessage(_make_request_msg()))
        assert isinstance(read_queue.get(timeout=2), SessionMessage)
    assert len(requests) == 1
    for key, value in custom_headers.items():
        assert requests[0].headers[key] == value


@pytest.mark.parametrize("content_type", ["application/json", "text/event-stream"])
@pytest.mark.parametrize(
    ("sent", "received"),
    [
        # Numeric string IDs are coerced so that the response matches the integer request ID.
        (
            {"id": "789", "result": {"protocolVersion": "2024-11-05"}},
            {"id": 789, "result": {"protocolVersion": "2024-11-05"}},
        ),
        (
            {"id": 789, "error": {"code": -32601, "message": "Method not found"}},
            {"id": 789, "error": {"code": -32601, "message": "Method not found"}},
        ),
    ],
    ids=["result", "error"],
)
def test_streamablehttp_client_json_vs_sse_mode(
    monkeypatch: pytest.MonkeyPatch, content_type: str, sent: dict[str, object], received: dict[str, object]
):
    """Decode JSON and SSE responses through the real writer and HTTP client."""
    payload = {"jsonrpc": "2.0", **sent}
    response = httpx.Response(
        200,
        headers={"content-type": content_type},
        content=_sse(payload) if content_type == "text/event-stream" else json.dumps(payload),
    )
    client = _client_returning(response)
    monkeypatch.setattr(CREATE_CLIENT, lambda **_kwargs: client)
    with streamablehttp_client("http://test.example/mcp") as (read_queue, write_queue, _):
        write_queue.put(SessionMessage(_make_request_msg(req_id=789)))
        assert _payload(read_queue.get(timeout=2)) == {"jsonrpc": "2.0", **received}


@pytest.mark.parametrize(
    ("options", "session_id", "methods"),
    [
        ({}, "default-session", ["POST", "DELETE"]),
        ({"terminate_on_close": True}, "terminated-session", ["POST", "DELETE"]),
        ({"terminate_on_close": False}, "kept-session", ["POST"]),
    ],
    ids=["default", "enabled", "disabled"],
)
def test_streamablehttp_client_terminate_on_close(
    monkeypatch: pytest.MonkeyPatch, options: CloseOptions, session_id: str, methods: list[str]
):
    """Delete initialized sessions on close only when termination is enabled."""
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, headers={MCP_SESSION_ID: session_id}, json=_result())

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(CREATE_CLIENT, lambda **_kwargs: client)
    with streamablehttp_client("http://test.example/mcp", **options) as (rq, wq, get_session_id):
        wq.put(SessionMessage(_make_request_msg("initialize")))
        assert isinstance(rq.get(timeout=2), SessionMessage)
        assert get_session_id() == session_id
    assert client.is_closed
    assert [request.method for request in requests] == methods
    if "DELETE" in methods:
        assert requests[-1].headers[MCP_SESSION_ID] == session_id


def test_streamablehttp_client_resumption_token_handling(monkeypatch: pytest.MonkeyPatch):
    """Deliver SSE event IDs to the caller's resumption callback."""
    tokens: queue.Queue[str] = queue.Queue()
    response = httpx.Response(200, headers=SSE_HEADERS, content=f"id: resume-token-123\n{_sse(_result())}")
    client = _client_returning(response)
    monkeypatch.setattr(CREATE_CLIENT, lambda **_kwargs: client)
    with streamablehttp_client("http://test.example/mcp") as (read_queue, write_queue, _):
        metadata = ClientMessageMetadata(on_resumption_token_update=tokens.put)
        write_queue.put(SessionMessage(_make_request_msg(), metadata=metadata))
        assert isinstance(read_queue.get(timeout=2), SessionMessage)
        assert tokens.get(timeout=2) == "resume-token-123"


def test_streamablehttp_client_premature_sse_eof_unblocks_client_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail an in-flight ClientSession request when the SSE response stream closes early."""
    response = httpx.Response(200, headers=SSE_HEADERS, content="event: ping\n\n")
    client = _client_returning(response)
    monkeypatch.setattr(CREATE_CLIENT, lambda **_kwargs: client)
    with streamablehttp_client("http://test.example/mcp") as (read_stream, write_stream, _):
        with ClientSession(read_stream, write_stream, read_timeout_seconds=timedelta(seconds=0.1)) as session:
            with pytest.raises(MCPConnectionError, match="SSE response stream closed"):
                session.send_ping()


# ── StreamableHTTPTransport.__init__ ─────────────────────────────────────────


class TestStreamableHTTPTransportInit:
    def test_defaults(self):
        t = _new_transport()
        assert t.url == "http://example.com/mcp"
        assert t.headers == {}
        assert t.timeout == 30
        assert t.sse_read_timeout == 300
        assert t.session_id is None
        assert not t.stop_event.is_set()
        assert t._active_responses == []

    def test_custom_headers_merged_into_request_headers(self):
        t = _new_transport(headers={"Authorization": "Bearer tok"})
        assert t.request_headers == {
            "Accept": "application/json, text/event-stream",
            "content-type": "application/json",
            "Authorization": "Bearer tok",
        }


# ── _update_headers_with_session ─────────────────────────────────────────────


class TestUpdateHeadersWithSession:
    """The session header goes on a copy; the shared base headers stay unchanged."""

    def test_no_session_id_returns_copy_without_session_header(self):
        t = _new_transport()
        base = {"X-Foo": "bar"}
        result = t._update_headers_with_session(base)
        assert result == {"X-Foo": "bar"}
        assert result is not base

    def test_with_session_id_adds_header(self):
        t = _new_transport()
        t.session_id = "sess-abc"
        base = {"X-Foo": "bar"}
        assert t._update_headers_with_session(base) == {"X-Foo": "bar", MCP_SESSION_ID: "sess-abc"}
        assert base == {"X-Foo": "bar"}


# ── _register_response / _unregister_response / close_active_responses ────────


class TestResponseRegistry:
    def test_register_and_unregister(self):
        t = _new_transport()
        resp = httpx.Response(200, stream=httpx.ByteStream(b""))
        t._register_response(resp)
        assert resp in t._active_responses
        t._unregister_response(resp)
        assert resp not in t._active_responses

    def test_unregister_not_registered_does_not_raise(self):
        t = _new_transport()
        resp = httpx.Response(200, stream=httpx.ByteStream(b""))
        t._unregister_response(resp)  # Should swallow ValueError silently

    def test_close_active_responses_calls_close(self):
        t = _new_transport()
        resp1 = httpx.Response(200, stream=httpx.ByteStream(b""))
        resp2 = httpx.Response(200, stream=httpx.ByteStream(b""))
        t._register_response(resp1)
        t._register_response(resp2)
        assert not resp1.is_closed
        assert not resp2.is_closed
        t.close_active_responses()
        assert resp1.is_closed
        assert resp2.is_closed
        assert t._active_responses == []

    def test_close_active_responses_swallows_runtime_error(self):
        """One response that fails to close does not keep the next one open."""
        t = _new_transport()
        resp = httpx.Response(200, stream=httpx.ByteStream(b""))
        other = httpx.Response(200, stream=httpx.ByteStream(b""))
        t._register_response(resp)
        t._register_response(other)
        with patch.object(resp, "close", side_effect=RuntimeError("already closed")):
            t.close_active_responses()  # Should not raise
        assert other.is_closed
        resp.close()


# ── _is_initialization_request / _is_initialized_notification ────────────────


class TestMessageClassifiers:
    @pytest.mark.parametrize(
        ("message", "expected"),
        [
            (_make_request_msg("initialize"), True),
            (_make_request_msg("tools/list"), False),
            (_make_notification_msg("initialize"), False),
            (_make_response_msg(), False),
        ],
        ids=["initialize", "other_method", "notification", "response"],
    )
    def test_is_initialization_request(self, message: JSONRPCMessage, expected: bool):
        assert _new_transport()._is_initialization_request(message) is expected

    @pytest.mark.parametrize(
        ("message", "expected"),
        [
            (_make_notification_msg("notifications/initialized"), True),
            (_make_notification_msg("notifications/cancelled"), False),
            (_make_request_msg("notifications/initialized"), False),
        ],
        ids=["initialized", "other_method", "request"],
    )
    def test_is_initialized_notification(self, message: JSONRPCMessage, expected: bool):
        assert _new_transport()._is_initialized_notification(message) is expected


# ── _handle_sse_event ─────────────────────────────────────────────────────────


class TestHandleSseEvent:
    @pytest.mark.parametrize(
        ("payload", "is_complete"),
        [
            (_result(), True),
            ({"jsonrpc": "2.0", "id": 1, "error": {"code": -32600, "message": "bad"}}, True),
            (NOTIFICATION, False),
            ({"jsonrpc": "2.0", "id": 1, "method": "ping"}, False),
        ],
        ids=["response", "error", "notification", "server_request"],
    )
    def test_message_is_delivered_and_only_responses_complete(self, payload: dict[str, object], is_complete: bool):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        assert t._handle_sse_event(ServerSentEvent(event="message", data=json.dumps(payload)), q) is is_complete
        assert _payloads(q) == [payload]

    @pytest.mark.parametrize(
        ("event", "data"),
        [("message", ""), ("message", "   "), ("ping", ""), ("custom_event", "{}")],
        ids=["empty_message", "blank_message", "ping", "unknown"],
    )
    def test_ignored_events(self, event: str, data: str):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        assert t._handle_sse_event(ServerSentEvent(event=event, data=data), q) is False
        assert q.empty()

    def test_message_event_invalid_json_puts_exception(self):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        assert t._handle_sse_event(ServerSentEvent(event="message", data="{bad json}"), q) is False
        assert isinstance(q.get_nowait(), ValidationError)

    @pytest.mark.parametrize(
        ("payload", "original_id", "expected_id"),
        [
            (_result(), 999, 999),
            (_result(), 0, 0),
            ({"jsonrpc": "2.0", "id": 1, "error": {"code": -32600, "message": "bad"}}, 999, 999),
            ({"jsonrpc": "2.0", "id": 1, "method": "ping"}, 999, 1),
        ],
        ids=["response", "zero_id", "error", "server_request_keeps_its_id"],
    )
    def test_original_request_id_replaces_response_id(
        self,
        payload: dict[str, object],
        original_id: int,
        expected_id: int,
    ):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        sse = ServerSentEvent(event="message", data=json.dumps(payload))
        t._handle_sse_event(sse, q, original_request_id=original_id)
        assert _payloads(q) == [{**payload, "id": expected_id}]

    def test_resumption_callback_receives_each_event_id(self):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        tokens: list[str] = []
        for payload, sse_id in ((_result(), "token-abc"), (_result(), ""), (NOTIFICATION, "token-def")):
            sse = ServerSentEvent(event="message", data=json.dumps(payload), id=sse_id)
            t._handle_sse_event(sse, q, resumption_callback=tokens.append)
        assert tokens == ["token-abc", "token-def"]


# ── handle_get_stream ─────────────────────────────────────────────────────────


class TestHandleGetStream:
    def test_skips_when_no_session_id(self):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200)

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            t.handle_get_stream(client, q)
        assert requests == []

    @pytest.mark.parametrize("stopped", [False, True])
    def test_handles_messages_unless_stopped(self, stopped: bool):
        """The stream is not tied to a request, so a response does not end it."""
        t = _new_transport(timeout=7, sse_read_timeout=70)
        t.session_id = "sess-1"
        if stopped:
            t.stop_event.set()
        q: queue.Queue = queue.Queue()

        def is_expected(request: httpx.Request) -> bool:
            return (
                (request.method, str(request.url)) == ("GET", "http://example.com/mcp")
                and request.headers.get(MCP_SESSION_ID) == "sess-1"
                and request.extensions["timeout"] == {"connect": 7, "read": 70, "write": 7, "pool": 7}
            )

        response = httpx.Response(200, headers=SSE_HEADERS, content=_sse(_result(), NOTIFICATION))
        with _client_answering_once(is_expected, response) as client:
            t.handle_get_stream(client, q)

        assert _payloads(q) == ([] if stopped else [_result(), NOTIFICATION])
        assert t._active_responses == []

    @pytest.mark.parametrize("stopped", [False, True])
    def test_connection_exception_does_not_raise(self, stopped: bool):
        t = _new_transport()
        t.session_id = "sess-1"
        if stopped:
            t.stop_event.set()
        q: queue.Queue = queue.Queue()

        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection error", request=request)

        with httpx.Client(transport=httpx.MockTransport(refuse)) as client:
            t.handle_get_stream(client, q)
        assert q.empty()


# ── _handle_resumption_request ────────────────────────────────────────────────


class TestHandleResumptionRequest:
    @pytest.mark.parametrize("metadata", [None, ClientMessageMetadata(resumption_token=None)])
    def test_raises_resumption_error_without_token(self, metadata: ClientMessageMetadata | None):
        t = _new_transport()
        q: queue.Queue = queue.Queue()

        def unexpected_request(request: httpx.Request) -> httpx.Response:
            pytest.fail(f"Unexpected request without resumption token: {request.url}")

        with httpx.Client(transport=httpx.MockTransport(unexpected_request)) as client:
            with pytest.raises(ResumptionError) as exc_info:
                t._handle_resumption_request(_make_ctx(t, q, client, metadata=metadata))
        assert isinstance(exc_info.value, StreamableHTTPError)

    def test_sets_last_event_id_header(self):
        t = _new_transport(timeout=7, sse_read_timeout=70)
        t.session_id = "sess-1"
        q: queue.Queue = queue.Queue()
        tokens: list[str] = []

        def is_expected(request: httpx.Request) -> bool:
            return (
                (request.method, str(request.url)) == ("GET", "http://example.com/mcp")
                and request.headers.get(LAST_EVENT_ID) == "resume-999"
                and request.headers.get(MCP_SESSION_ID) == "sess-1"
                and request.extensions["timeout"] == {"connect": 7, "read": 70, "write": 7, "pool": 7}
            )

        response = httpx.Response(200, headers=SSE_HEADERS, content=f"id: resume-next\n{_sse(_result(42))}")
        metadata = ClientMessageMetadata(resumption_token="resume-999", on_resumption_token_update=tokens.append)
        with _client_answering_once(is_expected, response) as client:
            ctx = _make_ctx(t, q, client, _make_request_msg("tools/list", 42), metadata)
            t._handle_resumption_request(ctx)

        assert tokens == ["resume-next"]
        assert _payloads(q) == [_result(42)]
        assert t._active_responses == []

    @pytest.mark.parametrize("earlier", [[], [NOTIFICATION]], ids=["first_event", "after_notification"])
    def test_stops_when_response_complete(self, earlier: list[dict[str, object]]):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        content = _sse(*earlier, _result(42), _result(43))

        with _client_returning(httpx.Response(200, headers=SSE_HEADERS, content=content)) as client:
            metadata = ClientMessageMetadata(resumption_token="token-123")
            t._handle_resumption_request(_make_ctx(t, q, client, _make_request_msg("tools/list", 42), metadata))

        assert _payloads(q) == [*earlier, _result(42)]

    def test_stops_when_stop_event_set(self):
        t = _new_transport()
        t.stop_event.set()
        q: queue.Queue = queue.Queue()

        with _client_returning(httpx.Response(200, headers=SSE_HEADERS, content=_sse(_result()))) as client:
            metadata = ClientMessageMetadata(resumption_token="token-123")
            t._handle_resumption_request(_make_ctx(t, q, client, metadata=metadata))

        assert q.empty()

    def test_premature_eof_enqueues_jsonrpc_error(self) -> None:
        t = _new_transport()
        q: ServerToClientQueue = queue.Queue()

        with _client_returning(httpx.Response(200, headers=SSE_HEADERS, content="event: ping\n\n")) as client:
            metadata = ClientMessageMetadata(resumption_token="token-123")
            t._handle_resumption_request(_make_ctx(t, q, client, _make_request_msg("tools/list", 42), metadata))

        assert _payloads(q) == [
            {
                "jsonrpc": "2.0",
                "id": 42,
                "error": {
                    "code": INTERNAL_ERROR,
                    "message": "SSE response stream closed before receiving a response",
                },
            }
        ]


# ── _handle_post_request ──────────────────────────────────────────────────────


class TestHandlePostRequest:
    @pytest.mark.parametrize("status_code", [202, 204])
    def test_response_without_content_puts_nothing(self, status_code: int):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        with _client_returning(httpx.Response(status_code)) as client:
            t._handle_post_request(_make_ctx(t, q, client))
        assert q.empty()

    @pytest.mark.parametrize("status_code", [401, 500])
    def test_error_status_raises(self, status_code: int):
        """The caller needs the response of a 401 to start authorization."""
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        with _client_returning(httpx.Response(status_code, json=_result())) as client:
            with pytest.raises(httpx.HTTPStatusError) as exc_info:
                t._handle_post_request(_make_ctx(t, q, client))
        assert exc_info.value.response.status_code == status_code
        assert q.empty()

    def test_404_sends_session_terminated_error_for_request(self):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        with _client_returning(httpx.Response(404)) as client:
            t._handle_post_request(_make_ctx(t, q, client, _make_request_msg("tools/list", 77)))
        assert _payloads(q) == [
            {"jsonrpc": "2.0", "id": 77, "error": {"code": SENT_ERROR_CODE, "message": "Session terminated by server"}}
        ]

    def test_404_on_initialization_includes_url_in_error(self):
        t = _new_transport(url="http://example.com/mcp/server/abc123/mcp")
        q: queue.Queue = queue.Queue()
        with _client_returning(httpx.Response(404)) as client:
            t._handle_post_request(_make_ctx(t, q, client, _make_request_msg("initialize", 1)))
        item = q.get_nowait()
        assert isinstance(item, SessionMessage)
        assert isinstance(item.message.root, JSONRPCError)
        assert item.message.root.id == 1
        assert item.message.root.error.code == SENT_ERROR_CODE
        assert "404 Not Found" in item.message.root.error.message
        assert "http://example.com/mcp/server/abc123/mcp" in item.message.root.error.message

    def test_404_for_notification_no_error_sent(self):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        with _client_returning(httpx.Response(404)) as client:
            t._handle_post_request(_make_ctx(t, q, client, _make_notification_msg("some/notification")))
        assert q.empty()

    @pytest.mark.parametrize(
        ("content_type", "content"),
        [
            ("application/json", json.dumps(_result())),
            ("Application/JSON; charset=utf-8", json.dumps(_result())),
            ("text/event-stream", f"event: message\n{_sse(_result())}"),
            ("text/event-stream; charset=utf-8", f"event: message\n{_sse(_result())}"),
        ],
        ids=["json", "json_mixed_case_with_charset", "sse", "sse_with_charset"],
    )
    def test_response_puts_session_message(self, content_type: str, content: str):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        response = httpx.Response(200, headers={"content-type": content_type}, content=content)
        with _client_returning(response) as client:
            t._handle_post_request(_make_ctx(t, q, client))
        assert _payloads(q) == [_result()]
        assert t._active_responses == []

    def test_json_response_invalid_json_puts_exception(self):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        response = httpx.Response(200, headers={"content-type": "application/json"}, content=b"{bad json!")
        with _client_returning(response) as client:
            t._handle_post_request(_make_ctx(t, q, client))
        assert isinstance(q.get_nowait(), ValidationError)

    @pytest.mark.parametrize(
        ("headers", "message"),
        [
            ({"content-type": "text/plain"}, "Unexpected content type: text/plain"),
            ({"content-type": "text/html"}, "Unexpected content type: text/html"),
            ({}, "Unexpected content type: "),
        ],
        ids=["plain", "html", "missing"],
    )
    def test_unexpected_content_type_puts_value_error(self, headers: dict[str, str], message: str):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        with _client_returning(httpx.Response(200, headers=headers)) as client:
            t._handle_post_request(_make_ctx(t, q, client))
        item = q.get_nowait()
        assert isinstance(item, ValueError)
        assert str(item) == message

    @pytest.mark.parametrize(
        ("method", "current", "headers", "expected"),
        [
            ("initialize", None, {MCP_SESSION_ID: "new-sid"}, "new-sid"),
            ("initialize", "old-sid", {MCP_SESSION_ID: "newer-sid"}, "newer-sid"),
            ("initialize", None, {}, None),
            ("initialize", "old-sid", {}, "old-sid"),
            ("tools/list", None, {MCP_SESSION_ID: "ignored-sid"}, None),
        ],
        ids=["new", "replaced", "absent", "absent_keeps_current", "not_initialization"],
    )
    def test_only_initialization_sets_session_id(
        self, method: str, current: str | None, headers: dict[str, str], expected: str | None
    ):
        t = _new_transport()
        t.session_id = current
        q: queue.Queue = queue.Queue()
        with _client_returning(httpx.Response(200, headers=headers, json=_result())) as client:
            t._handle_post_request(_make_ctx(t, q, client, _make_request_msg(method, 1)))
        assert t.session_id == expected

    def test_notification_skips_response_processing(self):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        with _client_returning(httpx.Response(200, json=_result())) as client:
            t._handle_post_request(_make_ctx(t, q, client, _make_notification_msg("notifications/something")))
        assert q.empty()


# ── _handle_sse_response ──────────────────────────────────────────────────────


class TestHandleSseResponse:
    @pytest.fixture
    def client(self) -> Iterator[httpx.Client]:
        with _client_returning(httpx.Response(500)) as client:
            yield client

    def test_stops_when_stop_event_set(self, client: httpx.Client):
        t = _new_transport()
        t.stop_event.set()
        q: queue.Queue = queue.Queue()
        response = httpx.Response(200, headers=SSE_HEADERS, content=_sse(_result()))
        t._handle_sse_response(response, _make_ctx(t, q, client))
        assert q.empty()

    @pytest.mark.parametrize("earlier", [[], [NOTIFICATION]], ids=["first_event", "after_notification"])
    def test_stops_when_complete(self, client: httpx.Client, earlier: list[dict[str, object]]):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        response = httpx.Response(200, headers=SSE_HEADERS, content=_sse(*earlier, _result(1), _result(2)))
        t._handle_sse_response(response, _make_ctx(t, q, client))
        assert _payloads(q) == [*earlier, _result(1)]

    def test_exception_outside_stop_puts_to_queue(self, client: httpx.Client):
        t = _new_transport()
        q: queue.Queue = queue.Queue()
        response = httpx.Response(200, headers={"content-type": "application/json"}, content="{}")
        t._handle_sse_response(response, _make_ctx(t, q, client))
        assert isinstance(q.get_nowait(), SSEError)
        assert t._active_responses == []

    def test_exception_suppressed_when_stopped(self, client: httpx.Client):
        t = _new_transport()
        t.stop_event.set()
        q: queue.Queue = queue.Queue()
        response = httpx.Response(200, headers={"content-type": "application/json"}, content="{}")
        t._handle_sse_response(response, _make_ctx(t, q, client))
        assert q.empty()

    @pytest.mark.parametrize(
        ("content", "earlier"),
        [
            ("", []),
            (f"event: ping\n\n{_sse(NOTIFICATION)}", [NOTIFICATION]),
        ],
        ids=["empty", "after_ping_and_notification"],
    )
    def test_premature_eof_enqueues_jsonrpc_error(
        self, client: httpx.Client, content: str, earlier: list[dict[str, object]]
    ) -> None:
        t = _new_transport()
        q: ServerToClientQueue = queue.Queue()
        response = httpx.Response(200, headers=SSE_HEADERS, content=content)

        t._handle_sse_response(response, _make_ctx(t, q, client))

        assert _payloads(q) == [
            *earlier,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "error": {
                    "code": INTERNAL_ERROR,
                    "message": "SSE response stream closed before receiving a response",
                },
            },
        ]


# ── _send_session_terminated_error ────────────────────────────────────────────


def test_send_session_terminated_error_default_message():
    t = _new_transport()
    q: queue.Queue = queue.Queue()
    t._send_session_terminated_error(q, 42)
    assert _payloads(q) == [
        {"jsonrpc": "2.0", "id": 42, "error": {"code": SENT_ERROR_CODE, "message": "Session terminated by server"}}
    ]


# ── post_writer ───────────────────────────────────────────────────────────────


class TestPostWriter:
    @pytest.fixture
    def requests(self) -> list[httpx.Request]:
        return []

    @pytest.fixture
    def client(self, requests: list[httpx.Request]) -> Iterator[httpx.Client]:
        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.method == "GET":
                return httpx.Response(200, headers=SSE_HEADERS, content=_sse(_result(5)))
            return httpx.Response(200, json=_result(5))

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            yield client

    def test_none_message_exits_loop(self, client: httpx.Client, requests: list[httpx.Request]):
        t = _new_transport()
        c2s: queue.Queue = queue.Queue()
        s2c: queue.Queue = queue.Queue()
        c2s.put(None)
        t.post_writer(client, c2s, s2c, lambda: None)
        assert requests == []
        assert s2c.empty()

    def test_stop_event_exits_loop(self, client: httpx.Client, requests: list[httpx.Request]):
        """A stopped writer leaves queued messages unsent."""
        t = _new_transport()
        t.stop_event.set()
        c2s: queue.Queue = queue.Queue()
        s2c: queue.Queue = queue.Queue()
        c2s.put(SessionMessage(_make_request_msg("tools/list", 5)))
        c2s.put(None)
        t.post_writer(client, c2s, s2c, lambda: None)
        assert requests == []
        assert c2s.qsize() == 2
        assert s2c.empty()

    def test_initialized_notification_calls_start_get_stream(self):
        t = _new_transport()
        c2s: queue.Queue = queue.Queue()
        s2c: queue.Queue = queue.Queue()
        started: list[bool] = []
        c2s.put(SessionMessage(_make_notification_msg("notifications/initialized")))
        c2s.put(None)

        body = {"jsonrpc": "2.0", "method": "notifications/initialized"}

        def is_expected(request: httpx.Request) -> bool:
            return (request.method, json.loads(request.content)) == ("POST", body)

        with _client_answering_once(is_expected, httpx.Response(200, json=_result(5))) as client:
            t.post_writer(client, c2s, s2c, lambda: started.append(True))

        assert started == [True]
        assert s2c.empty()

    def test_resumption_message_calls_handle_resumption_request(
        self, client: httpx.Client, requests: list[httpx.Request]
    ):
        t = _new_transport()
        c2s: queue.Queue = queue.Queue()
        s2c: queue.Queue = queue.Queue()
        started: list[bool] = []
        metadata = ClientMessageMetadata(resumption_token="resume-abc")
        c2s.put(SessionMessage(_make_request_msg("tools/list", 10), metadata=metadata))
        c2s.put(None)

        t.post_writer(client, c2s, s2c, lambda: started.append(True))

        assert len(requests) == 1
        assert requests[0].method == "GET"
        assert requests[0].headers[LAST_EVENT_ID] == "resume-abc"
        assert started == []
        assert _payloads(s2c) == [_result(10)]

    def test_regular_message_calls_handle_post_request(self):
        t = _new_transport(headers={"Authorization": "Bearer tok"})
        t.session_id = "sess-1"
        c2s: queue.Queue = queue.Queue()
        s2c: queue.Queue = queue.Queue()
        started: list[bool] = []
        c2s.put(SessionMessage(_make_request_msg("tools/list", 5)))
        c2s.put(None)

        def is_expected(request: httpx.Request) -> bool:
            return (
                (request.method, str(request.url)) == ("POST", "http://example.com/mcp")
                and json.loads(request.content) == {"jsonrpc": "2.0", "id": 5, "method": "tools/list"}
                and request.headers.get("Accept") == "application/json, text/event-stream"
                and request.headers.get("Authorization") == "Bearer tok"
                and request.headers.get(MCP_SESSION_ID) == "sess-1"
            )

        with _client_answering_once(is_expected, httpx.Response(200, json=_result(5))) as client:
            t.post_writer(client, c2s, s2c, lambda: started.append(True))

        assert started == []
        assert _payloads(s2c) == [_result(5)]

    def test_exception_in_handler_put_to_s2c_when_not_stopped(self):
        """A failed request is reported and does not stop the writer."""
        t = _new_transport()
        c2s: queue.Queue = queue.Queue()
        s2c: queue.Queue = queue.Queue()
        c2s.put(SessionMessage(_make_request_msg("tools/list", 5)))
        c2s.put(SessionMessage(_make_request_msg("tools/list", 6)))
        c2s.put(None)
        boom = RuntimeError("oops")

        def respond(request: httpx.Request) -> httpx.Response:
            if json.loads(request.content)["id"] == 5:
                raise boom
            return httpx.Response(200, json=_result(6))

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            t.post_writer(client, c2s, s2c, lambda: None)

        assert s2c.get_nowait() is boom
        assert _payloads(s2c) == [_result(6)]

    def test_exception_suppressed_when_stopped(self, requests: list[httpx.Request]):
        """An error caused by a shutdown during the request is not reported."""
        t = _new_transport()
        c2s: queue.Queue = queue.Queue()
        s2c: queue.Queue = queue.Queue()
        c2s.put(SessionMessage(_make_request_msg("tools/list", 5)))
        c2s.put(None)

        def fail(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            t.stop_event.set()
            raise RuntimeError("oops")

        with httpx.Client(transport=httpx.MockTransport(fail)) as failing_client:
            t.post_writer(failing_client, c2s, s2c, lambda: None)

        assert len(requests) == 1
        assert s2c.empty()

    def test_queue_empty_timeout_continues_loop(self, client: httpx.Client, monkeypatch: pytest.MonkeyPatch):
        """A message that arrives after an empty poll is still sent."""
        t = _new_transport()
        c2s: queue.Queue = queue.Queue()
        s2c: queue.Queue = queue.Queue()
        original_get = c2s.get
        first_poll_expired = threading.Event()

        def get(block: bool = True, timeout: float | None = None):
            if not first_poll_expired.is_set():
                first_poll_expired.set()
                raise queue.Empty
            return original_get(block, timeout)

        monkeypatch.setattr(c2s, "get", get)
        c2s.put(SessionMessage(_make_request_msg("tools/list", 5)))
        c2s.put(None)

        t.post_writer(client, c2s, s2c, lambda: None)

        assert first_poll_expired.is_set()
        assert c2s.empty()
        assert _payloads(s2c) == [_result(5)]

    def test_non_client_metadata_treated_as_none(self):
        """Metadata that is not ClientMessageMetadata is ignored, also when a streamed reply looks for its callback."""
        t = _new_transport()
        c2s: queue.Queue = queue.Queue()
        s2c: queue.Queue = queue.Queue()
        c2s.put(SessionMessage(_make_request_msg("tools/list", 5), metadata=ServerMessageMetadata()))
        c2s.put(None)

        response = httpx.Response(200, headers=SSE_HEADERS, content=_sse(_result(5)))
        with _client_answering_once(lambda request: request.method == "POST", response) as client:
            t.post_writer(client, c2s, s2c, lambda: None)

        assert _payloads(s2c) == [_result(5)]


# ── terminate_session ─────────────────────────────────────────────────────────


class TestTerminateSession:
    def test_no_session_id_skips(self):
        t = _new_transport()
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200)

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            t.terminate_session(client)
        assert requests == []

    @pytest.mark.parametrize("status_code", [200, 405, 500])
    def test_server_response_does_not_raise(self, status_code: int):
        t = _new_transport()
        t.session_id = "sess-1"
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(status_code)

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            t.terminate_session(client)
        assert [(request.method, str(request.url)) for request in requests] == [("DELETE", "http://example.com/mcp")]
        assert requests[0].headers[MCP_SESSION_ID] == "sess-1"

    def test_exception_is_swallowed(self):
        t = _new_transport()
        t.session_id = "sess-1"

        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        with httpx.Client(transport=httpx.MockTransport(refuse)) as client:
            t.terminate_session(client)


# ── streamablehttp_client threads and cleanup ─────────────────────────────────


class OpenEventStream(httpx.SyncByteStream):
    """Send one chunk, then block the reading thread until the response is closed."""

    def __init__(self, chunk: bytes):
        self.chunk = chunk
        self.closed = threading.Event()

    @override
    def __iter__(self) -> Iterator[bytes]:
        yield self.chunk
        # Bounded, so a missing close fails the test instead of hanging it.
        self.closed.wait(timeout=5)

    @override
    def close(self) -> None:
        self.closed.set()


class TestStreamablehttpClientContextManager:
    @pytest.fixture
    def requests(self) -> list[httpx.Request]:
        return []

    @pytest.fixture
    def client(self, monkeypatch: pytest.MonkeyPatch, requests: list[httpx.Request]) -> Iterator[httpx.Client]:
        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json=_result())

        # Not entered here: the client under test enters it, and httpx allows that only once.
        client = httpx.Client(transport=httpx.MockTransport(respond))
        monkeypatch.setattr(CREATE_CLIENT, lambda **_kwargs: client)
        yield client
        client.close()

    @pytest.fixture(autouse=True)
    def executor(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[ThreadPoolExecutor]:
        """The real executor used by the client under test."""
        with ThreadPoolExecutor(max_workers=2) as executor:

            def create_executor(*, max_workers: int) -> ThreadPoolExecutor:
                assert max_workers == 2
                return executor

            monkeypatch.setattr("core.mcp.client.streamable_client.ThreadPoolExecutor", create_executor)
            yield executor

    @pytest.fixture(autouse=True)
    def submissions(self, executor: ThreadPoolExecutor, monkeypatch: pytest.MonkeyPatch) -> list[Future]:
        futures: list[Future] = []
        original_submit = executor.submit

        def submit(fn, *args, **kwargs):
            future = original_submit(fn, *args, **kwargs)
            futures.append(future)
            return future

        monkeypatch.setattr(executor, "submit", submit)
        return futures

    def test_unused_client_sends_nothing(self, client: httpx.Client, requests: list[httpx.Request]):
        with streamablehttp_client("http://example.com/mcp") as (s2c, c2s, get_sid):
            assert isinstance(s2c, queue.Queue)
            assert isinstance(c2s, queue.Queue)
            assert get_sid() is None
        assert client.is_closed
        assert requests == []

    def test_cleanup_on_client_factory_failure(self, monkeypatch: pytest.MonkeyPatch, executor: ThreadPoolExecutor):
        """The error reaches the caller and the executor is shut down."""

        def fail(**_kwargs):
            raise RuntimeError("connection failed")

        monkeypatch.setattr(CREATE_CLIENT, fail)
        with pytest.raises(RuntimeError, match="connection failed"):
            with streamablehttp_client("http://example.com/mcp"):
                pytest.fail("Client factory failure must prevent context entry")
        with pytest.raises(RuntimeError, match="after shutdown"):
            executor.submit(int)

    def test_writer_runs_on_executor_and_stops(self, client: httpx.Client, submissions: list[Future]):
        """The submitted writer processes a message on the real executor."""
        with streamablehttp_client("http://example.com/mcp") as (s2c, c2s, _):
            c2s.put(SessionMessage(_make_request_msg()))
            assert isinstance(s2c.get(timeout=2), SessionMessage)
            assert len(submissions) == 1
        assert client.is_closed
        submissions[0].result(timeout=2)

    def test_cleanup_puts_none_sentinels_to_queues(
        self, client: httpx.Client, executor: ThreadPoolExecutor, submissions: list[Future]
    ):
        """After the writer exits, context cleanup leaves one sentinel in each queue."""
        with streamablehttp_client("http://example.com/mcp") as (s2c, c2s, _):
            c2s.put(None)
            submissions[0].result(timeout=2)
        assert client.is_closed
        assert c2s.get_nowait() is None
        assert c2s.empty()
        assert s2c.get_nowait() is None
        assert s2c.empty()
        with pytest.raises(RuntimeError, match="after shutdown"):
            executor.submit(int)

    def test_initialized_client_receives_server_messages_until_close(
        self, monkeypatch: pytest.MonkeyPatch, submissions: list[Future]
    ):
        """The initialized notification opens the GET stream, and closing the client ends it."""
        stream = OpenEventStream(_sse(NOTIFICATION).encode())
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.method == "GET":
                return httpx.Response(200, headers=SSE_HEADERS, stream=stream)
            return httpx.Response(200, headers={MCP_SESSION_ID: "active-session"}, json=_result())

        client = httpx.Client(transport=httpx.MockTransport(respond))
        monkeypatch.setattr(CREATE_CLIENT, lambda **_kwargs: client)
        with streamablehttp_client("http://example.com/mcp") as (s2c, c2s, _):
            c2s.put(SessionMessage(_make_request_msg("initialize")))
            assert _payload(s2c.get(timeout=2)) == _result()
            c2s.put(SessionMessage(_make_notification_msg("notifications/initialized")))
            assert _payload(s2c.get(timeout=2)) == NOTIFICATION
            assert not stream.closed.is_set()

        assert stream.closed.is_set()
        # The writer submits the GET stream, so both futures are recorded once the writer has finished.
        submissions[0].result(timeout=2)
        assert len(submissions) == 2
        submissions[1].result(timeout=2)
        get_requests = [request for request in requests if request.method == "GET"]
        assert [request.headers[MCP_SESSION_ID] for request in get_requests] == ["active-session"]
