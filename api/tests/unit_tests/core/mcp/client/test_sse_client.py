import contextlib
import json
import queue
import threading
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import override

import httpx
import pytest
from httpx_sse import EventSource
from pydantic import ValidationError
from sseclient import SSEClient

from core.mcp import types
from core.mcp.client.sse_client import (
    ReadQueue,
    SSETransport,
    StatusQueue,
    WriteQueue,
    _StatusError,
    _StatusReady,
    read_messages,
    send_message,
    sse_client,
)
from core.mcp.error import MCPAuthError, MCPConnectionError, MCPTransportClosedError
from core.mcp.session.client_session import ClientSession

type HTTPClientFactory = Callable[[httpx.Response | Exception], tuple[httpx.Client, list[httpx.Request]]]

SSE_HEADERS = {"content-type": "text/event-stream"}
SSE_ENDPOINT = "event: endpoint\ndata: /messages/?session_id=test-123\n\n"
MESSAGES_URL = "http://example.com/messages/"
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}

InstallSSEResponse = Callable[[httpx.Response | Exception], list[httpx.Request]]
MakeHTTPClient = Callable[[httpx.Response | Exception], tuple[httpx.Client, list[httpx.Request]]]


@pytest.mark.parametrize("failure", [401, 500, "read", "connect", "timeout"])
def test_post_failure_closes_session(failure: int | str, make_http_client: HTTPClientFactory) -> None:
    """A failed writer releases queued requests and rejects reuse, even with an open reader."""
    from core.mcp.client.sse_client import ReadQueue, SSETransport, WriteQueue

    incoming: ReadQueue = queue.Queue()
    outgoing: WriteQueue = queue.Queue()
    response = (
        httpx.Response(
            failure,
            headers={"WWW-Authenticate": 'Bearer resource_metadata="https://auth.example/metadata", scope="mcp:read"'},
        )
        if isinstance(failure, int)
        else {"read": httpx.ReadError, "connect": httpx.ConnectError, "timeout": httpx.WriteTimeout}[failure](
            "write failed"
        )
    )
    client, requests = make_http_client(response)
    transport = SSETransport("http://example.com/sse")
    # A long polling interval proves delivery wakes requests, rather than relying
    # on the periodic receiver-status check.
    with ClientSession(incoming, outgoing, read_timeout_seconds=timedelta(seconds=30)) as session:
        with ThreadPoolExecutor(max_workers=3) as workers:
            first = workers.submit(session.send_ping)
            try:
                first_message = outgoing.get(timeout=2)
                second = workers.submit(session.send_ping)
                second_message = outgoing.get(timeout=2)
                outgoing.put(first_message)
                outgoing.put(second_message)
                writer = workers.submit(
                    transport.post_writer, client, "http://example.com/messages/", outgoing, incoming
                )
                writer.result(timeout=2)
                with pytest.raises(MCPConnectionError) as first_error:
                    first.result(timeout=2)
                if failure == 401:
                    assert isinstance(first_error.value, MCPAuthError)
                    assert first_error.value.resource_metadata_url == "https://auth.example/metadata"
                    assert first_error.value.scope_hint == "mcp:read"
                else:
                    assert type(first_error.value) is MCPConnectionError
                    assert first_error.value.args[0].code == 500
                with pytest.raises(MCPConnectionError, match="transport closed") as second_error:
                    second.result(timeout=2)
                assert type(second_error.value) is MCPConnectionError
                assert len(requests) == 1
                assert json.loads(requests[0].content)["id"] == 0

                queued_before_reuse = outgoing.qsize()
                third = workers.submit(session.send_ping)
                with pytest.raises(MCPConnectionError, match="transport closed"):
                    third.result(timeout=2)
                with pytest.raises(MCPConnectionError, match="transport closed"):
                    session.send_notification(types.ClientNotification(types.InitializedNotification()))
                assert outgoing.qsize() == queued_before_reuse
                assert session._receiver_future is not None
                session._receiver_future.result(timeout=2)
            finally:
                # Also release waiters when running this regression against old code.
                for responses in list(session._response_streams.values()):
                    responses.put(None)


@pytest.mark.parametrize("status", [401, 500])
def test_notification_post_failure_closes_waiting_session(status: int, make_http_client: HTTPClientFactory) -> None:
    """A failed notification closes the session without assigning its error to a request."""
    from core.mcp.client.sse_client import ReadQueue, SSETransport, WriteQueue

    incoming: ReadQueue = queue.Queue()
    outgoing: WriteQueue = queue.Queue()
    client, requests = make_http_client(httpx.Response(status))
    with ClientSession(incoming, outgoing, read_timeout_seconds=timedelta(seconds=30)) as session:
        session.send_notification(types.ClientNotification(types.InitializedNotification()))
        notification = outgoing.get(timeout=2)
        with ThreadPoolExecutor(max_workers=2) as workers:
            call = workers.submit(session.send_ping)
            try:
                request = outgoing.get(timeout=2)
                outgoing.put(notification)
                outgoing.put(request)
                writer = workers.submit(
                    SSETransport("http://example.com/sse").post_writer,
                    client,
                    "http://example.com/messages/",
                    outgoing,
                    incoming,
                )
                writer.result(timeout=2)
                with pytest.raises(MCPConnectionError, match="transport closed") as error:
                    call.result(timeout=2)
                assert type(error.value) is MCPConnectionError
                assert len(requests) == 1
                assert "id" not in json.loads(requests[0].content)
            finally:
                for responses in list(session._response_streams.values()):
                    responses.put(None)


def test_post_failure_closes_connected_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise connect() wiring while the GET stream stays open until cleanup."""
    closed = threading.Event()

    class OpenSSEStream(httpx.SyncByteStream):
        @override
        def __iter__(self) -> Iterator[bytes]:
            yield SSE_ENDPOINT.encode()
            closed.wait(timeout=5)

        @override
        def close(self) -> None:
            closed.set()

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=OpenSSEStream())
        return httpx.Response(500)

    monkeypatch.setattr(
        "core.mcp.client.sse_client.create_ssrf_proxy_mcp_http_client",
        lambda *, headers: httpx.Client(headers=headers, transport=httpx.MockTransport(handle)),
    )
    with sse_client("http://example.com/sse") as (incoming, outgoing):
        with ClientSession(incoming, outgoing, read_timeout_seconds=timedelta(seconds=30)) as session:
            with ThreadPoolExecutor(max_workers=1) as workers:
                call = workers.submit(session.send_ping)
                try:
                    with pytest.raises(MCPConnectionError) as error:
                        call.result(timeout=2)
                    assert error.value.args[0].code == 500
                    assert not closed.is_set()
                finally:
                    for responses in list(session._response_streams.values()):
                        responses.put(None)
    assert closed.is_set()


def test_transport_closes_during_request_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    """A request registering after terminal delivery must not miss the failure."""
    incoming: ReadQueue = queue.Queue()
    outgoing: WriteQueue = queue.Queue()
    with ClientSession(incoming, outgoing) as session:
        original_check = session.check_receiver_status

        def close_before_registration() -> None:
            original_check()
            incoming.put(MCPTransportClosedError(None, MCPConnectionError("write failed")))
            assert session._receiver_future is not None
            session._receiver_future.result(timeout=2)

        monkeypatch.setattr(session, "check_receiver_status", close_before_registration)
        with ThreadPoolExecutor(max_workers=1) as workers:
            call = workers.submit(session.send_ping)
            try:
                with pytest.raises(MCPConnectionError, match="transport closed"):
                    call.result(timeout=2)
                assert outgoing.empty()
                assert not session._response_streams
            finally:
                for responses in list(session._response_streams.values()):
                    responses.put(None)


@pytest.fixture
def install_sse_response(monkeypatch: pytest.MonkeyPatch) -> InstallSSEResponse:
    def install(response: httpx.Response | Exception) -> list[httpx.Request]:
        requests: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if isinstance(response, Exception):
                raise response
            return response

        def client(*, headers: dict[str, str]) -> httpx.Client:
            return httpx.Client(headers=headers, transport=httpx.MockTransport(handle))

        monkeypatch.setattr("core.mcp.client.sse_client.create_ssrf_proxy_mcp_http_client", client)
        return requests

    return install


@pytest.fixture
def make_http_client() -> Iterator[MakeHTTPClient]:
    with contextlib.ExitStack() as stack:

        def make(response: httpx.Response | Exception) -> tuple[httpx.Client, list[httpx.Request]]:
            requests: list[httpx.Request] = []

            def handle(request: httpx.Request) -> httpx.Response:
                requests.append(request)
                if isinstance(response, Exception):
                    raise response
                return response

            client = stack.enter_context(httpx.Client(transport=httpx.MockTransport(handle)))
            return client, requests

        yield make


@contextlib.contextmanager
def _client_accepting(*bodies: dict[str, str | int]) -> Generator[httpx.Client]:
    """Accept exactly these messages, in this order.

    pytest.fail does not raise an Exception, so code under test that catches errors cannot hide it.
    """
    remaining = list(bodies)

    def respond(request: httpx.Request) -> httpx.Response:
        is_post = (request.method, str(request.url)) == ("POST", MESSAGES_URL)
        if not remaining or not is_post or json.loads(request.content) != remaining.pop(0):
            pytest.fail(f"Unexpected request: {request.method} {request.url} {request.content!r}")
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        yield client
    assert not remaining, "Not every expected message was sent"


def _ping_message() -> types.SessionMessage:
    return types.SessionMessage(types.JSONRPCMessage.model_validate(PING))


def _drain[T](items: queue.Queue[T]) -> list[T]:
    """Take everything currently queued, in order."""
    return [items.get_nowait() for _ in range(items.qsize())]


def _describe(item: types.SessionMessage | Exception | None) -> object:
    """Reduce a queue item to a comparable value: message payload, exception type or None."""
    match item:
        case types.SessionMessage():
            return item.message.model_dump(exclude_none=True)
        case Exception():
            return type(item)
        case None:
            return None


def test_sse_message_id_coercion() -> None:
    """Test that string message IDs that look like integers are parsed as integers.

    See <https://github.com/modelcontextprotocol/python-sdk/pull/851> for more details.
    """
    msg = types.JSONRPCMessage.model_validate_json('{"jsonrpc": "2.0", "id": "123", "method": "ping", "params": null}')

    assert isinstance(msg.root, types.JSONRPCRequest)
    assert msg.root.id == 123
    assert msg.root.method == "ping"
    assert msg.root.jsonrpc == "2.0"


def test_sse_message_without_id_stays_notification() -> None:
    """Test that method messages without an ID still parse as notifications."""
    json_message = '{"jsonrpc": "2.0", "method": "ping", "params": null}'

    msg = types.JSONRPCMessage.model_validate_json(json_message)

    assert isinstance(msg.root, types.JSONRPCNotification)
    assert msg.root.method == "ping"
    assert msg.root.jsonrpc == "2.0"


def test_sse_client_message_id_handling(install_sse_response: InstallSSEResponse) -> None:
    """Parse numeric string IDs from actual SSE response bytes."""
    message_data = {"jsonrpc": "2.0", "id": "456", "result": {"test": "data"}}
    install_sse_response(
        httpx.Response(
            200, headers=SSE_HEADERS, text=SSE_ENDPOINT + f"event: message\ndata: {json.dumps(message_data)}\n\n"
        )
    )
    with sse_client("http://test.example/sse") as (read_queue, _write_queue):
        message = read_queue.get(timeout=1)
        assert isinstance(message, types.SessionMessage)
        assert isinstance(message.message.root, types.JSONRPCResponse)
        assert message.message.root.id == 456
        assert message.message.root.result == {"test": "data"}


def test_sse_client_posts_to_advertised_endpoint_with_custom_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SSE request and the messages posted by the writer thread carry the caller's headers."""
    headers = {
        "Authorization": "Bearer header-token",
        "X-Custom-Header": "test-value",
        "User-Agent": "test-client/1.0",
    }
    requests: queue.Queue[httpx.Request] = queue.Queue()

    def respond(request: httpx.Request) -> httpx.Response:
        requests.put(request)
        if request.method == "GET":
            return httpx.Response(200, headers=SSE_HEADERS, text=SSE_ENDPOINT)
        return httpx.Response(202)

    def create_client(*, headers: dict[str, str]) -> httpx.Client:
        return httpx.Client(headers=headers, transport=httpx.MockTransport(respond))

    monkeypatch.setattr("core.mcp.client.sse_client.create_ssrf_proxy_mcp_http_client", create_client)
    with sse_client("http://test.example/sse", headers=headers) as (_read_queue, write_queue):
        connect = requests.get(timeout=2)
        write_queue.put(_ping_message())
        post = requests.get(timeout=2)

    assert (connect.method, str(connect.url)) == ("GET", "http://test.example/sse")
    assert (post.method, str(post.url)) == ("POST", "http://test.example/messages/?session_id=test-123")
    assert json.loads(post.content) == PING
    for key, value in headers.items():
        assert connect.headers[key] == value
        assert post.headers[key] == value
    assert requests.empty()


def test_sse_client_rejects_endpoint_of_another_origin(install_sse_response: InstallSSEResponse) -> None:
    """A foreign endpoint prevents the connection and never receives a request."""
    requests = install_sse_response(
        httpx.Response(200, headers=SSE_HEADERS, text="event: endpoint\ndata: http://evil.example/messages/\n\n")
    )
    with pytest.raises(ValueError, match="Endpoint origin does not match .*: http://evil.example/messages/"):
        with sse_client("http://test.example/sse"):
            pytest.fail("A foreign endpoint must prevent connection establishment")
    assert [str(request.url) for request in requests] == ["http://test.example/sse"]


@pytest.mark.parametrize(
    ("headers", "metadata_url", "scope"),
    [
        ({}, None, None),
        ({"WWW-Authenticate": 'Bearer realm="example"'}, None, None),
        (
            {"WWW-Authenticate": 'Bearer resource_metadata="http://test.example/meta", scope="tools:read"'},
            "http://test.example/meta",
            "tools:read",
        ),
    ],
    ids=["no_challenge", "realm_only", "oauth_hints"],
)
def test_sse_client_unauthorized(
    install_sse_response: InstallSSEResponse, headers: dict[str, str], metadata_url: str | None, scope: str | None
) -> None:
    """A 401 becomes an auth error that keeps the OAuth hints of the server, if it sent any."""
    install_sse_response(httpx.Response(401, headers=headers))
    with pytest.raises(MCPAuthError) as exc_info:
        with sse_client("http://test.example/sse"):
            pytest.fail("An HTTP error must prevent connection establishment")
    assert exc_info.value.resource_metadata_url == metadata_url
    assert exc_info.value.scope_hint == scope


@pytest.mark.parametrize("headers", [{}, {"WWW-Authenticate": 'Bearer realm="example"'}], ids=["plain", "challenge"])
@pytest.mark.parametrize("status", [403, 500])
def test_sse_client_http_error(install_sse_response: InstallSSEResponse, status: int, headers: dict[str, str]) -> None:
    """Other HTTP errors are connection errors, not auth errors (which are a subclass)."""
    install_sse_response(httpx.Response(status, headers=headers))
    with pytest.raises(MCPConnectionError) as exc_info:
        with sse_client("http://test.example/sse"):
            pytest.fail("An HTTP error must prevent connection establishment")
    assert type(exc_info.value) is MCPConnectionError


@pytest.mark.parametrize(
    "transport_error",
    [
        httpx.ConnectError("[Errno 111] Connection refused"),
        httpx.RemoteProtocolError("Server disconnected without sending a response."),
        httpx.ReadTimeout("timed out"),
    ],
    ids=["connect_error", "remote_protocol_error", "read_timeout"],
)
def test_sse_client_wraps_transport_errors(
    install_sse_response: InstallSSEResponse, transport_error: httpx.RequestError
) -> None:
    """Transport failures must surface as MCPConnectionError, not raw httpx errors.

    Callers rely on the MCP error contract: MCPClient only falls back to
    streamable HTTP on MCPConnectionError/ValueError, and the console API maps
    those to a 4xx with a readable message instead of a bare 500.
    """
    install_sse_response(transport_error)

    with pytest.raises(MCPConnectionError) as exc_info:
        with sse_client("http://test.example/sse"):
            pytest.fail("A transport error must prevent connection establishment")

    assert type(exc_info.value) is MCPConnectionError
    # The underlying reason must survive so the user can act on it.
    assert str(transport_error) in str(exc_info.value)


def test_sse_client_timeout_configuration(install_sse_response: InstallSSEResponse) -> None:
    """Pass the configured or default timeouts through the actual HTTP request."""
    requests = install_sse_response(httpx.Response(200, headers=SSE_HEADERS, text=SSE_ENDPOINT))
    with sse_client(
        "http://test.example/sse", headers={"Authorization": "Bearer test-token"}, timeout=10.0, sse_read_timeout=300.0
    ):
        assert len(requests) == 1
        assert requests[0].headers["Authorization"] == "Bearer test-token"
        assert requests[0].extensions["timeout"] == {"connect": 10.0, "read": 300.0, "write": 10.0, "pool": 10.0}

    requests = install_sse_response(httpx.Response(200, headers=SSE_HEADERS, text=SSE_ENDPOINT))
    with sse_client("http://test.example/sse"):
        assert len(requests) == 1
        assert "Authorization" not in requests[0].headers
        assert requests[0].extensions["timeout"] == {"connect": 5.0, "read": 60.0, "write": 5.0, "pool": 5.0}


def test_sse_client_queue_cleanup(install_sse_response: InstallSSEResponse, monkeypatch: pytest.MonkeyPatch) -> None:
    """Closing a connected client signals shutdown on both queues."""
    writer_finished = threading.Event()
    original_writer = SSETransport.post_writer

    def post_writer(
        self: SSETransport, client: httpx.Client, endpoint: str, messages: WriteQueue, responses: ReadQueue
    ) -> None:
        try:
            original_writer(self, client, endpoint, messages, responses)
        finally:
            writer_finished.set()

    monkeypatch.setattr(SSETransport, "post_writer", post_writer)
    install_sse_response(httpx.Response(200, headers=SSE_HEADERS, text=SSE_ENDPOINT))
    with sse_client("http://test.example/sse") as (read_queue, write_queue):
        # The finite SSE body first terminates the reader itself.
        assert read_queue.get(timeout=1) is None
    assert read_queue.get(timeout=1) is None
    # The writer consumes shutdown and enqueues its own final sentinel.
    assert writer_finished.wait(timeout=1)
    assert write_queue.get(timeout=1) is None


def test_runtime_error_on_close_is_suppressed(
    install_sse_response: InstallSSEResponse, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Suppress only RuntimeError from response.close during final cleanup."""
    response = httpx.Response(
        200, headers=SSE_HEADERS, text=SSE_ENDPOINT, request=httpx.Request("GET", "http://test.example/sse")
    )
    install_sse_response(response)
    closed: list[bool] = []

    def close() -> None:
        closed.append(True)
        raise RuntimeError("already closed")

    monkeypatch.setattr(response, "close", close)
    monkeypatch.setattr(
        "core.mcp.client.sse_client.ssrf_proxy_sse_connect",
        lambda *_args, **_kwargs: contextlib.nullcontext(EventSource(response)),
    )
    with sse_client("http://test.example/sse") as (read_queue, _write_queue):
        assert read_queue.get(timeout=1) is None
    assert closed == [True]


def test_transport_defaults() -> None:
    t = SSETransport("http://example.com/sse")
    assert t.url == "http://example.com/sse"
    assert t.headers == {}
    assert t.timeout == 5.0
    assert t.sse_read_timeout == 60.0
    assert t.endpoint_url is None
    assert t.event_source is None


class TestHandleEndpointEvent:
    """The server may only advertise an endpoint of the origin the client connected to."""

    @pytest.mark.parametrize(
        ("url", "endpoint", "expected"),
        [
            ("http://example.com/sse", "/messages/?session_id=abc", "http://example.com/messages/?session_id=abc"),
            (
                "http://example.com/sse",
                "http://example.com/messages/session123",
                "http://example.com/messages/session123",
            ),
            ("https://mcp.example.org:8443/v1/sse", "messages", "https://mcp.example.org:8443/v1/messages"),
        ],
    )
    def test_same_origin_is_ready(self, url: str, endpoint: str, expected: str) -> None:
        status_queue: StatusQueue = queue.Queue()

        SSETransport(url)._handle_endpoint_event(endpoint, status_queue)

        status = status_queue.get_nowait()
        assert isinstance(status, _StatusReady)
        assert status.endpoint_url == expected
        assert status_queue.empty()

    @pytest.mark.parametrize(
        ("url", "endpoint", "resolved"),
        [
            ("http://example.com/sse", "http://evil.com/messages/", "http://evil.com/messages/"),
            ("http://example.com/sse", "//evil.com/messages/", "http://evil.com/messages/"),
            ("http://example.com/sse", "http://example.com.evil.com/", "http://example.com.evil.com/"),
            ("http://example.com/sse", "https://example.com/messages/", "https://example.com/messages/"),
            ("http://example.com/sse", "http://example.com:8080/messages/", "http://example.com:8080/messages/"),
            ("https://mcp.example.org:8443/sse", "https://mcp.example.org/msg", "https://mcp.example.org/msg"),
        ],
        ids=["host", "protocol_relative", "host_prefix", "scheme", "added_port", "removed_port"],
    )
    def test_other_origin_is_an_error(self, url: str, endpoint: str, resolved: str) -> None:
        status_queue: StatusQueue = queue.Queue()

        SSETransport(url)._handle_endpoint_event(endpoint, status_queue)

        status = status_queue.get_nowait()
        assert isinstance(status, _StatusError)
        assert isinstance(status.exc, ValueError)
        assert str(status.exc) == f"Endpoint origin does not match connection origin: {resolved}"
        assert status_queue.empty()

    def test_one_transport_checks_each_endpoint_anew(self) -> None:
        transport = SSETransport("http://example.com/sse")
        accepted: list[bool] = []

        for endpoint in ("/messages/", "http://evil.com/messages/", "https://example.com/messages/", "/messages/"):
            status_queue: StatusQueue = queue.Queue()
            transport._handle_endpoint_event(endpoint, status_queue)
            accepted.append(isinstance(status_queue.get_nowait(), _StatusReady))

        assert accepted == [True, False, False, True]


class TestSSEReader:
    def test_messages_errors_and_unknown_events(self) -> None:
        """Unknown events are ignored and an unparsable message does not end the stream."""
        read_queue: ReadQueue = queue.Queue()
        status_queue: StatusQueue = queue.Queue()
        content = (
            f"event: message\ndata: {json.dumps(PING)}\n\n"
            "event: ping\ndata: {}\n\n"
            'event: message\ndata: {"invalid": json}\n\n'
            'event: message\ndata: {"jsonrpc": "2.0", "id": 2, "result": {}}\n\n'
        )

        SSETransport("http://example.com/sse").sse_reader(
            EventSource(httpx.Response(200, headers=SSE_HEADERS, text=content)), read_queue, status_queue
        )

        assert [_describe(item) for item in _drain(read_queue)] == [
            PING,
            ValidationError,
            {"jsonrpc": "2.0", "id": 2, "result": {}},
            None,
        ]
        assert status_queue.empty()

    @pytest.mark.parametrize(
        ("error", "is_reported"),
        [
            (httpx.ReadError("connection reset"), False),
            (httpx.ReadTimeout("timed out"), True),
            (RuntimeError("unexpected!"), True),
        ],
        ids=["read_error", "read_timeout", "runtime_error"],
    )
    def test_stream_failure(self, error: Exception, is_reported: bool) -> None:
        """Only a read error counts as a normal shutdown; the sentinel always follows."""
        read_queue: ReadQueue = queue.Queue()
        status_queue: StatusQueue = queue.Queue()

        def fail() -> bytes:
            raise error

        event_source = EventSource(httpx.Response(200, headers=SSE_HEADERS, content=iter(fail, b"")))

        SSETransport("http://example.com/sse").sse_reader(event_source, read_queue, status_queue)

        assert _drain(read_queue) == ([error, None] if is_reported else [None])


class TestPostWriter:
    """The writer runs until a None message or an error, and always leaves a None sentinel."""

    def _make_session_message(self):
        msg_json = '{"jsonrpc": "2.0", "id": 1, "method": "ping"}'
        msg = types.JSONRPCMessage.model_validate_json(msg_json)
        return types.SessionMessage(msg)

    def test_none_message_exits_loop(self, make_http_client):
        from core.mcp.client.sse_client import SSETransport

        transport = SSETransport("http://example.com/sse")
        write_queue: queue.Queue = queue.Queue()
        read_queue: ReadQueue = queue.Queue()
        write_queue.put(None)  # Signal shutdown immediately

        mock_client, _requests = make_http_client(httpx.Response(200))
        transport.post_writer(mock_client, "http://example.com/messages/", write_queue, read_queue)

        # Should put final None sentinel
        sentinel = write_queue.get_nowait()
        assert sentinel is None

    def test_exception_in_message_put_back_to_queue(self, make_http_client):
        from core.mcp.client.sse_client import SSETransport

        transport = SSETransport("http://example.com/sse")
        write_queue: queue.Queue = queue.Queue()
        read_queue: ReadQueue = queue.Queue()

        exc = ValueError("some error")
        write_queue.put(exc)  # Exception goes in first
        write_queue.put(None)  # Then shutdown signal

        mock_client, _requests = make_http_client(httpx.Response(200))
        transport.post_writer(mock_client, "http://example.com/messages/", write_queue, read_queue)

        # The exception should be re-queued, then None from loop exit, then None from finally
        item1 = write_queue.get_nowait()
        assert item1 is exc

    def test_read_error_reports_terminal_failure(self, make_http_client: HTTPClientFactory) -> None:
        from core.mcp.client.sse_client import SSETransport

        transport = SSETransport("http://example.com/sse")
        write_queue: queue.Queue = queue.Queue()
        read_queue: ReadQueue = queue.Queue()

        session_msg = self._make_session_message()
        write_queue.put(session_msg)

        mock_client, _requests = make_http_client(httpx.ReadError("connection dropped"))

        # post_writer calls _send_message which calls client.post → ReadError propagates
        # The ReadError is raised inside _send_message → propagates out of the while loop
        transport.post_writer(mock_client, "http://example.com/messages/", write_queue, read_queue)

        error = read_queue.get_nowait()
        assert isinstance(error, MCPTransportClosedError)
        assert error.request_id == 1
        assert "connection dropped" in error.request_error.args[0].message

        # finally always puts None
        sentinel = write_queue.get_nowait()
        assert sentinel is None

    def test_generic_exception_puts_exc_in_queue(self, make_http_client):
        from core.mcp.client.sse_client import SSETransport

        transport = SSETransport("http://example.com/sse")
        write_queue: queue.Queue = queue.Queue()
        read_queue: ReadQueue = queue.Queue()

        session_msg = self._make_session_message()
        write_queue.put(session_msg)

        boom = RuntimeError("boom")
        mock_client, _requests = make_http_client(boom)

        transport.post_writer(mock_client, "http://example.com/messages/", write_queue, read_queue)

        exc_item = read_queue.get_nowait()
        assert isinstance(exc_item, MCPTransportClosedError)
        assert exc_item.request_id == 1
        assert exc_item.request_error.args[0].message == "boom"

        sentinel = write_queue.get_nowait()
        assert sentinel is None

    def test_messages_are_posted_in_order(self) -> None:
        write_queue: WriteQueue = queue.Queue()
        write_queue.put(_ping_message())
        notification = types.JSONRPCNotification(jsonrpc="2.0", method="notifications/initialized", params=None)
        write_queue.put(types.SessionMessage(types.JSONRPCMessage(notification)))
        write_queue.put(None)

        with _client_accepting(PING, {"jsonrpc": "2.0", "method": "notifications/initialized"}) as client:
            SSETransport("http://example.com/sse").post_writer(client, MESSAGES_URL, write_queue, queue.Queue())

        assert _drain(write_queue) == [None]

    @pytest.mark.parametrize(
        "error",
        [httpx.ReadError("connection dropped"), RuntimeError("boom")],
        ids=["read_error", "runtime_error"],
    )
    def test_request_failure(self, make_http_client: MakeHTTPClient, error: Exception) -> None:
        write_queue: WriteQueue = queue.Queue()
        read_queue: ReadQueue = queue.Queue()
        write_queue.put(_ping_message())

        client, requests = make_http_client(error)
        SSETransport("http://example.com/sse").post_writer(client, MESSAGES_URL, write_queue, read_queue)

        assert len(requests) == 1
        assert isinstance(read_queue.get_nowait(), MCPTransportClosedError)
        assert _drain(write_queue) == [None]

    @pytest.mark.parametrize("status", [401, 500])
    def test_error_status_is_put_in_the_write_queue(self, make_http_client: MakeHTTPClient, status: int) -> None:
        """Suspected defect: only the writer reads this queue, so the caller never sees the error."""
        write_queue: WriteQueue = queue.Queue()
        read_queue: ReadQueue = queue.Queue()
        write_queue.put(_ping_message())

        client, _requests = make_http_client(httpx.Response(status))
        SSETransport("http://example.com/sse").post_writer(client, MESSAGES_URL, write_queue, read_queue)

        error = read_queue.get_nowait()
        assert isinstance(error, MCPTransportClosedError)
        assert _drain(write_queue) == [None]

    def test_empty_queue_timeout_keeps_writer_running(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A message that arrives after an empty poll is still sent."""
        write_queue: WriteQueue = queue.Queue()
        original_get = write_queue.get
        first_poll_expired = threading.Event()

        def get(block: bool = True, timeout: float | None = None) -> types.SessionMessage | Exception | None:
            if not first_poll_expired.is_set():
                first_poll_expired.set()
                raise queue.Empty
            return original_get(block, timeout)

        monkeypatch.setattr(write_queue, "get", get)
        write_queue.put(_ping_message())
        write_queue.put(None)

        with _client_accepting(PING) as client:
            SSETransport("http://example.com/sse").post_writer(client, MESSAGES_URL, write_queue, queue.Queue())

        assert first_poll_expired.is_set()
        # The writer took the stop marker and left its own sentinel.
        assert _drain(write_queue) == [None]


class TestWaitForEndpoint:
    def test_raises_on_empty_queue(self) -> None:
        status_queue: StatusQueue = queue.Queue()

        with pytest.raises(ValueError, match="failed to get endpoint URL"):
            SSETransport("http://example.com/sse")._wait_for_endpoint(status_queue)

    def test_raises_status_error_exception(self) -> None:
        status_queue: StatusQueue = queue.Queue()
        exc = ValueError("malicious endpoint")
        status_queue.put(_StatusError(exc))

        with pytest.raises(ValueError, match="malicious endpoint") as exc_info:
            SSETransport("http://example.com/sse")._wait_for_endpoint(status_queue)

        assert exc_info.value is exc


class TestStandaloneSendMessage:
    """Tests for the module-level send_message() function."""

    def test_send_message_success(self, make_http_client: MakeHTTPClient) -> None:
        client, requests = make_http_client(httpx.Response(200))

        send_message(client, MESSAGES_URL, _ping_message())

        assert len(requests) == 1
        assert requests[0].method == "POST"
        assert str(requests[0].url) == MESSAGES_URL
        assert json.loads(requests[0].content) == PING

    def test_send_message_raises_on_connection_error(self, make_http_client: MakeHTTPClient) -> None:
        client, _requests = make_http_client(httpx.ConnectError("refused"))

        with pytest.raises(httpx.ConnectError, match="refused"):
            send_message(client, MESSAGES_URL, _ping_message())

    def test_send_message_raises_for_status_failure(self, make_http_client: MakeHTTPClient) -> None:
        client, _requests = make_http_client(httpx.Response(404))

        with pytest.raises(httpx.HTTPStatusError) as exc_info:
            send_message(client, MESSAGES_URL, _ping_message())

        assert exc_info.value.response.status_code == 404


class TestReadMessages:
    """Tests for the module-level read_messages() generator."""

    @pytest.mark.parametrize(
        ("events", "expected"),
        [
            ([("message", json.dumps(PING))], [PING]),
            ([("message", "{not valid json}")], [ValidationError]),
            ([("endpoint", "/messages/")], []),
            (
                [
                    ("endpoint", "/messages/"),
                    ("message", '{"jsonrpc": "2.0", "id": 2, "result": {}}'),
                    ("message", "{bad json}"),
                    ("message", json.dumps(PING)),
                ],
                [{"jsonrpc": "2.0", "id": 2, "result": {}}, ValidationError, PING],
            ),
        ],
        ids=["message", "invalid_json", "other_event", "mixed"],
    )
    def test_events(self, events: list[tuple[str, str]], expected: list[object]) -> None:
        stream = [f"event: {event}\ndata: {data}\n\n".encode() for event, data in events]

        assert [_describe(item) for item in read_messages(SSEClient(iter(stream)))] == expected

    def test_stream_failure_yields_exception(self) -> None:
        boom = RuntimeError("stream broken")

        def fail() -> bytes:
            raise boom

        assert list(read_messages(SSEClient(iter(fail, b"")))) == [boom]
