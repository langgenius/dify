import logging
import queue
import threading
import time
from collections.abc import Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from typing import override
from unittest.mock import patch

import pytest
from httpx import HTTPStatusError, Request, Response
from pydantic import BaseModel, ConfigDict, RootModel

from core.mcp.error import MCPAuthError, MCPConnectionError
from core.mcp.session.base_session import BaseSession, RequestResponder
from core.mcp.types import (
    CancelledNotification,
    ClientMessageMetadata,
    ClientNotification,
    ClientRequest,
    ErrorData,
    JSONRPCError,
    JSONRPCMessage,
    JSONRPCNotification,
    JSONRPCRequest,
    JSONRPCResponse,
    Notification,
    NotificationParams,
    RequestParams,
    ServerMessageMetadata,
    SessionMessage,
)
from core.mcp.types import (
    Request as MCPRequest,
)

# A request without a response or timeout waits forever, so every test is bounded.
pytestmark = pytest.mark.timeout(5)


class MockRequestParams(RequestParams):
    name: str = "default"
    model_config = ConfigDict(extra="allow")


class MockRequest(MCPRequest[MockRequestParams, str]):
    method: str = "test/request"
    params: MockRequestParams = MockRequestParams()


class MockResult(BaseModel):
    result: str


class MockNotificationParams(NotificationParams):
    message: str


class MockNotification(Notification[MockNotificationParams, str]):
    method: str = "test/notification"
    params: MockNotificationParams


class ReceiveRequest(RootModel[MockRequest | ClientRequest]):
    pass


class ReceiveNotification(RootModel[CancelledNotification | MockNotification | JSONRPCNotification]):
    pass


class MockSession(BaseSession[MockRequest, MockNotification, MockResult, ReceiveRequest, ReceiveNotification]):  # pyrefly: ignore[bad-specialization]
    def __init__[**P](self, *args: P.args, **kwargs: P.kwargs) -> None:
        super().__init__(*args, **kwargs)  # pyrefly: ignore[bad-argument-type]
        self.received_requests: list[object] = []
        self.received_notifications: list[ReceiveNotification] = []
        self.handled_incoming: list[object] = []
        self.incoming_handled = threading.Event()

    @override
    def _received_request(self, responder: object) -> None:
        self.received_requests.append(responder)

    @override
    def _received_notification(self, notification: ReceiveNotification) -> None:
        self.received_notifications.append(notification)

    @override
    def _handle_incoming(self, req: object) -> None:
        self.handled_incoming.append(req)
        self.incoming_handled.set()


class FailingSession(MockSession):
    """Session whose message handler fails, which stops the receive loop."""

    @override
    def _handle_incoming(self, req: object) -> None:
        raise RuntimeError("handler failed")


ReadStream = queue.Queue[SessionMessage | Exception]
WriteStream = queue.Queue[SessionMessage]
Streams = tuple[ReadStream, WriteStream]
ResponseQueue = queue.Queue[JSONRPCResponse | JSONRPCError | HTTPStatusError | None]


@pytest.fixture
def streams() -> Streams:
    return queue.Queue(), queue.Queue()


def _message(payload: Mapping[str, object]) -> SessionMessage:
    return SessionMessage(message=JSONRPCMessage.model_validate({"jsonrpc": "2.0", **payload}))


def _http_error(status_code: int, message: str, headers: dict[str, str] | None = None) -> HTTPStatusError:
    request = Request("GET", "http://test")
    response = Response(status_code=status_code, headers=headers, request=request)
    return HTTPStatusError(message, request=request, response=response)


def _written(stream: WriteStream) -> list[dict[str, object] | None]:
    """Return everything written so far; None is the end-of-stream marker."""
    return [None if message is None else message.message.root.model_dump() for message in stream.queue]


def _answer(streams: Streams, outcome: Mapping[str, object] | ErrorData | Exception) -> SessionMessage:
    """Answer the next request as the server would and return the request message."""
    read_stream, write_stream = streams
    sent = write_stream.get(timeout=5)
    request = sent.message.root
    assert isinstance(request, JSONRPCRequest)
    match outcome:
        case Exception():
            read_stream.put(outcome)
        case ErrorData():
            read_stream.put(_message({"id": request.id, "error": outcome.model_dump()}))
        case _:
            read_stream.put(_message({"id": request.id, "result": outcome}))
    return sent


def _answer_directly(session: MockSession, stream: WriteStream, outcome: HTTPStatusError | None) -> None:
    """Hand the outcome to the waiting request without passing through the receive loop."""
    request = stream.get(timeout=5).message.root
    assert isinstance(request, JSONRPCRequest)
    session._response_streams[request.id].put(outcome)


def test_request_responder_respond(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    completed: list[object] = []
    request = ReceiveRequest(MockRequest(method="test", params=MockRequestParams(name="test")))

    responder = RequestResponder(  # pyrefly: ignore[bad-specialization]
        request_id=1, request_meta=None, request=request, session=session, on_complete=completed.append
    )

    with pytest.raises(RuntimeError, match="RequestResponder must be used as a context manager"):
        responder.respond(MockResult(result="ok"))

    # Leaving without a response does not complete the request.
    with responder:
        pass
    assert responder.completed is False
    assert completed == []

    with pytest.raises(RuntimeError, match="RequestResponder must be used as a context manager"):
        responder.respond(MockResult(result="ok"))

    with responder as r:
        r.respond(MockResult(result="ok"))
        with pytest.raises(AssertionError, match="Request already responded to"):
            r.respond(MockResult(result="error"))
        assert completed == []

    assert responder.completed
    assert completed == [responder]
    assert _written(write_stream) == [{"jsonrpc": "2.0", "id": 1, "result": {"result": "ok"}}]


def test_request_responder_cancel(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    completed: list[object] = []
    request = ReceiveRequest(MockRequest(method="test", params=MockRequestParams(name="test")))

    responder = RequestResponder(  # pyrefly: ignore[bad-specialization]
        request_id="req-2", request_meta=None, request=request, session=session, on_complete=completed.append
    )

    with pytest.raises(RuntimeError, match="RequestResponder must be used as a context manager"):
        responder.cancel()

    with responder as r:
        r.cancel()

    assert responder.completed is True
    assert completed == [responder]
    assert _written(write_stream) == [
        {"jsonrpc": "2.0", "id": "req-2", "error": {"code": 0, "message": "Request cancelled", "data": None}}
    ]


def test_base_session_lifecycle(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session as entered:
        assert entered is session
        executor = session._executor
        receiver = session._receiver_future
        assert executor is not None
        assert receiver is not None
        assert not receiver.done()

    # The loop has ended, the transport is told to stop, and the thread is released.
    assert receiver.done()
    assert read_stream.empty()
    assert _written(write_stream) == [None]
    with pytest.raises(RuntimeError, match="cannot schedule new futures after shutdown"):
        executor.submit(lambda: None)


def test_send_request_success(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    metadata = ClientMessageMetadata(resumption_token="resume-1")

    with ThreadPoolExecutor(max_workers=1) as server, session:
        answered = server.submit(_answer, streams, {"result": "hello world"})
        request = MockRequest(method="test", params=MockRequestParams(name="world"))
        assert session.send_request(request, MockResult, metadata=metadata) == MockResult(result="hello world")
        first = answered.result(timeout=5)

        answered = server.submit(_answer, streams, {"result": "hello again"})
        request = MockRequest(method="other", params=MockRequestParams(name="again"))
        assert session.send_request(request, MockResult) == MockResult(result="hello again")
        second = answered.result(timeout=5)

    assert first.message.root.model_dump() == {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "test",
        "params": {"name": "world"},
    }
    assert first.metadata is metadata
    assert second.message.root.model_dump() == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "other",
        "params": {"name": "again"},
    }
    assert second.metadata is None
    assert session._response_streams == {}
    assert session.handled_incoming == []


def test_send_request_matches_responses_by_id(streams: Streams) -> None:
    """Two requests wait at the same time and are answered in reverse order."""
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    def send(name: str) -> str:
        request = MockRequest(method="test", params=MockRequestParams(name=name))
        return session.send_request(request, MockResult).result

    def sent_id() -> str | int:
        root = write_stream.get(timeout=5).message.root
        assert isinstance(root, JSONRPCRequest)
        return root.id

    with ThreadPoolExecutor(max_workers=2) as callers, session:
        try:
            first = callers.submit(send, "first")
            first_id = sent_id()
            second = callers.submit(send, "second")
            second_id = sent_id()

            read_stream.put(_message({"id": second_id, "result": {"result": "for second"}}))
            assert second.result(timeout=5) == "for second"
            assert not first.done()
            read_stream.put(_message({"id": first_id, "result": {"result": "for first"}}))
            assert first.result(timeout=5) == "for first"
        finally:
            # Release callers that got no answer, or their threads would block the exit.
            for response_stream in list(session._response_streams.values()):
                response_stream.put(None)


@pytest.mark.parametrize(
    ("request_timeout", "session_timeout"),
    [
        pytest.param(timedelta(seconds=7), timedelta(seconds=11), id="request-over-session"),
        pytest.param(timedelta(seconds=8), None, id="request-only"),
        pytest.param(None, timedelta(seconds=12), id="session"),
        pytest.param(None, None, id="default"),
    ],
)
def test_send_request_keeps_polling_before_deadline(
    streams: Streams,
    monkeypatch: pytest.MonkeyPatch,
    request_timeout: timedelta | None,
    session_timeout: timedelta | None,
) -> None:
    read_stream, write_stream = streams
    session = MockSession(
        read_stream, write_stream, ReceiveRequest, ReceiveNotification, read_timeout_seconds=session_timeout
    )
    waits: list[float | None] = []

    class ResponseQueueWithExpiredWait(ResponseQueue):
        """Record each wait and let the first one expire at once."""

        @override
        def get(
            self, block: bool = True, timeout: float | None = None
        ) -> JSONRPCResponse | JSONRPCError | HTTPStatusError | None:
            waits.append(timeout)
            if len(waits) == 1:
                raise queue.Empty
            return super().get(block, timeout)

    # The streams already exist, so only the queue made for the response is replaced.
    monkeypatch.setattr(queue, "Queue", ResponseQueueWithExpiredWait)
    with ThreadPoolExecutor(max_workers=1) as server, session:
        server.submit(_answer, streams, {"result": "slow"})
        result = session.send_request(MockRequest(), MockResult, request_read_timeout_seconds=request_timeout)

    assert result.result == "slow"
    assert len(waits) >= 2
    assert set(waits) == {1.0}


@pytest.mark.parametrize(
    ("request_timeout", "session_timeout"),
    [
        pytest.param(timedelta(seconds=0.05), timedelta(seconds=10), id="request-over-session"),
        pytest.param(timedelta(0), timedelta(seconds=10), id="zero-request-over-session"),
        pytest.param(timedelta(seconds=0.05), None, id="request-only"),
        pytest.param(None, timedelta(seconds=0.05), id="session"),
    ],
)
def test_send_request_enforces_effective_deadline(
    streams: Streams,
    request_timeout: timedelta | None,
    session_timeout: timedelta | None,
) -> None:
    read_stream, write_stream = streams
    session = MockSession(
        read_stream, write_stream, ReceiveRequest, ReceiveNotification, read_timeout_seconds=session_timeout
    )

    with session, pytest.raises(TimeoutError, match="Timed out waiting for response"):
        session.send_request(MockRequest(), MockResult, request_read_timeout_seconds=request_timeout)

    assert session._response_streams == {}


@pytest.mark.parametrize(
    ("outcome", "code", "message"),
    [
        pytest.param(ErrorData(code=-32000, message="Error"), -32000, "Error", id="json-rpc"),
        pytest.param(_http_error(403, "Forbidden"), 403, "Forbidden", id="http-403"),
        pytest.param(_http_error(500, "Server Error"), 500, "Server Error", id="http-500"),
    ],
)
def test_send_request_connection_error(
    streams: Streams, outcome: ErrorData | HTTPStatusError, code: int, message: str
) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with ThreadPoolExecutor(max_workers=1) as server, session:
        server.submit(_answer, streams, outcome)
        with pytest.raises(MCPConnectionError) as exc:
            session.send_request(MockRequest(), MockResult)

    assert not isinstance(exc.value, MCPAuthError)
    assert exc.value.args == (ErrorData(code=code, message=message),)
    assert session._response_streams == {}


@pytest.mark.parametrize("message", ["Unauthorized", "Token expired"])
def test_send_request_auth_error(streams: Streams, message: str) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with ThreadPoolExecutor(max_workers=1) as server, session:
        server.submit(_answer, streams, ErrorData(code=401, message=message))
        with pytest.raises(MCPAuthError) as exc:
            session.send_request(MockRequest(), MockResult)

    assert exc.value.args == (message,)
    assert session._response_streams == {}


@pytest.mark.parametrize(
    ("headers", "metadata_url", "scope"),
    [
        pytest.param(
            {"WWW-Authenticate": 'Bearer resource_metadata="https://mcp.test/metadata", scope="tools:read"'},
            "https://mcp.test/metadata",
            "tools:read",
            id="with-hints",
        ),
        pytest.param(None, None, None, id="without-header"),
    ],
)
def test_send_request_http_status_auth_error(
    streams: Streams, headers: dict[str, str] | None, metadata_url: str | None, scope: str | None
) -> None:
    """A 401 keeps its response, because the OAuth flow reads the WWW-Authenticate hints."""
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    error = _http_error(401, "Unauthorized", headers)

    with ThreadPoolExecutor(max_workers=1) as server, session:
        server.submit(_answer, streams, error)
        with pytest.raises(MCPAuthError) as exc:
            session.send_request(MockRequest(), MockResult)

    assert exc.value.resource_metadata_url == metadata_url
    assert exc.value.scope_hint == scope
    assert session._response_streams == {}


@pytest.mark.parametrize(
    ("outcome", "code", "message"),
    [
        pytest.param(_http_error(403, "Forbidden"), 403, "Forbidden", id="http-403"),
        pytest.param(_http_error(502, "Bad Gateway"), 502, "Bad Gateway", id="http-502"),
        pytest.param(None, 500, "No response received", id="none"),
    ],
)
def test_send_request_direct_outcome(
    streams: Streams, outcome: HTTPStatusError | None, code: int, message: str
) -> None:
    """The receive loop never queues these outcomes, but send_request accepts them."""
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with ThreadPoolExecutor(max_workers=1) as server, session:
        server.submit(_answer_directly, session, write_stream, outcome)
        with pytest.raises(MCPConnectionError) as exc:
            session.send_request(MockRequest(), MockResult)

    assert not isinstance(exc.value, MCPAuthError)
    assert exc.value.args == (ErrorData(code=code, message=message),)


def test_send_request_raises_when_receiver_fails_while_waiting(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = FailingSession(
        read_stream, write_stream, ReceiveRequest, ReceiveNotification, read_timeout_seconds=timedelta(seconds=0.05)
    )

    def run_session(server: ThreadPoolExecutor) -> None:
        with session:
            server.submit(_answer, streams, ValueError("broken transport"))
            with pytest.raises(RuntimeError, match="handler failed"):
                session.send_request(MockRequest(), MockResult)

    with ThreadPoolExecutor(max_workers=1) as server:
        # Leaving the session reports the same failure.
        with pytest.raises(RuntimeError, match="handler failed"):
            run_session(server)

    assert session._response_streams == {}


def test_check_receiver_status_fail(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = FailingSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    session.check_receiver_status()  # not started yet

    read_stream.put(ValueError("broken transport"))
    session.__enter__()
    receiver = session._receiver_future
    assert receiver is not None
    assert isinstance(receiver.exception(timeout=5), RuntimeError)

    with pytest.raises(RuntimeError, match="handler failed"):
        session.check_receiver_status()
    with pytest.raises(RuntimeError, match="handler failed"):
        session.send_request(MockRequest(), MockResult)
    with pytest.raises(RuntimeError, match="handler failed"):
        session.send_notification(MockNotification(params=MockNotificationParams(message="hi")))
    assert _written(write_stream) == []

    with pytest.raises(RuntimeError, match="handler failed"):
        session.__exit__(None, None, None)
    assert _written(write_stream) == [None]


@pytest.mark.parametrize("related_request_id", ["rel-1", 7, None])
def test_send_notification(streams: Streams, related_request_id: str | int | None) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    notification = MockNotification(method="notify", params=MockNotificationParams(message="hi"))

    session.send_notification(notification, related_request_id=related_request_id)

    assert _written(write_stream) == [{"jsonrpc": "2.0", "method": "notify", "params": {"message": "hi"}}]
    metadata = write_stream.get_nowait().metadata
    if related_request_id is None:
        assert metadata is None
    else:
        assert metadata == ServerMessageMetadata(related_request_id=related_request_id)


def test_receive_loop_request(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    # Leaving the session handles everything that was queued before.
    with session:
        read_stream.put(_message({"id": 1, "method": "test/request", "params": {"name": "test"}}))
        params = {"name": "b", "_meta": {"progressToken": "tok"}}
        read_stream.put(_message({"id": "req-2", "method": "test/request", "params": params}))

    assert len(session.received_requests) == 2
    first, second = session.received_requests
    assert isinstance(first, RequestResponder)
    assert first.request_id == 1
    assert first.request.root.method == "test/request"
    assert first.request.root.params == MockRequestParams(name="test")
    assert first.request_meta is None
    assert isinstance(second, RequestResponder)
    assert second.request_id == "req-2"
    assert second.request_meta == RequestParams.Meta(progressToken="tok")

    # Nothing answered the requests, so they are passed on and stay in flight.
    assert session.handled_incoming == [first, second]
    assert session._in_flight == {1: first, "req-2": second}
    assert _written(write_stream) == [None]


def test_receive_loop_notification(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        read_stream.put(_message({"method": "test/notification", "params": {"message": "hello"}}))

    assert len(session.received_notifications) == 1
    notification = session.received_notifications[0]
    assert isinstance(notification, ReceiveNotification)
    assert isinstance(notification.root, MockNotification)
    assert notification.root.method == "test/notification"
    assert notification.root.params.message == "hello"
    assert session.handled_incoming == [notification]


def test_receive_loop_cancel_notification(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ClientNotification)

    with session:
        read_stream.put(_message({"id": "req-1", "method": "test/request", "params": {"name": "test"}}))
        assert session.incoming_handled.wait(timeout=5)
        responder = session._in_flight["req-1"]

        with responder:
            # Only the named request is cancelled; an unknown id is ignored.
            read_stream.put(_message({"method": "notifications/cancelled", "params": {"requestId": "other"}}))
            read_stream.put(_message({"method": "notifications/cancelled", "params": {"requestId": "req-1"}}))
            response = write_stream.get(timeout=5)

        assert responder.completed is True
        assert session._in_flight == {}

    assert response.message.root.model_dump() == {
        "jsonrpc": "2.0",
        "id": "req-1",
        "error": {"code": 0, "message": "Request cancelled", "data": None},
    }
    assert _written(write_stream) == [None]
    assert session.received_notifications == []
    assert session.handled_incoming == [responder]


def test_receive_loop_exception(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    error = Exception("Unexpected error")

    with session:
        read_stream.put(error)

    assert session.handled_incoming == [error]


@pytest.mark.parametrize(
    ("error", "converted"),
    [
        pytest.param(_http_error(401, "Unauthorized"), None, id="401-kept"),
        pytest.param(
            _http_error(500, "Server Error"),
            JSONRPCError(jsonrpc="2.0", id=2, error=ErrorData(code=500, message="Server Error")),
            id="500-converted",
        ),
    ],
)
def test_receive_loop_http_status_error(
    streams: Streams, error: HTTPStatusError, converted: JSONRPCError | None
) -> None:
    # The error has no request id and goes to the latest one, the wrong caller if several requests wait.
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    latest: ResponseQueue = queue.Queue()
    session._request_id = 3
    session._response_streams = {2: latest}

    with session:
        read_stream.put(error)

    assert latest.get_nowait() == (error if converted is None else converted)
    assert latest.empty()
    assert session.handled_incoming == []


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"id": 999, "result": {"ok": True}}, id="response"),
        pytest.param({"id": 999, "error": {"code": 500, "message": "late"}}, id="error"),
    ],
)
def test_receive_loop_unknown_request_id(streams: Streams, payload: Mapping[str, object]) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        read_stream.put(_message(payload))

    assert len(session.handled_incoming) == 1
    error = session.handled_incoming[0]
    assert isinstance(error, RuntimeError)
    assert str(error).startswith("Server Error: ")
    assert "id=999" in str(error)


def test_receive_loop_http_error_unknown_id(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        read_stream.put(_http_error(401, "Unauthorized"))

    assert len(session.handled_incoming) == 1
    error = session.handled_incoming[0]
    assert isinstance(error, RuntimeError)
    assert str(error) == "Received response with an unknown request ID: Unauthorized"


def test_receive_loop_validation_error_notification(streams: Streams, caplog: pytest.LogCaptureFixture) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, RootModel[MockNotification])

    with caplog.at_level(logging.WARNING, logger="core.mcp.session.base_session"):
        with session:
            read_stream.put(_message({"method": "bad", "params": {"some": "data"}}))
            read_stream.put(_message({"method": "good", "params": {"message": "next"}}))

    assert "Failed to validate notification" in caplog.text
    # The loop goes on with the next message.
    expected = RootModel[MockNotification].model_validate(
        {"jsonrpc": "2.0", "method": "good", "params": {"message": "next"}}
    )
    assert session.received_notifications == [expected]
    assert session.handled_incoming == [expected]


# Leaving the session waits 5 seconds for the receiver.
@pytest.mark.timeout(15)
def test_session_exit_timeout(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    future = Future()
    session._receiver_future = future
    with ThreadPoolExecutor(max_workers=1) as executor:
        session._executor = executor
        with patch.object(executor, "shutdown", wraps=executor.shutdown) as shutdown:
            session.__exit__(None, None, None)

            assert future.cancelled()
            shutdown.assert_called_once_with(wait=False)
            with pytest.raises(RuntimeError, match="cannot schedule new futures after shutdown"):
                executor.submit(lambda: None)


def test_receive_loop_fatal_exception(streams: Streams, caplog: pytest.LogCaptureFixture) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with patch.object(read_stream, "get", side_effect=RuntimeError("Fatal loop error")):
        with caplog.at_level(logging.ERROR, logger="core.mcp.session.base_session"):
            with pytest.raises(RuntimeError, match="Fatal loop error"):
                with session:
                    pass
            assert "Error in message processing loop" in caplog.text


def test_receive_loop_keeps_polling_idle_stream() -> None:
    class IdleStream(queue.Queue[SessionMessage | Exception]):
        """Report when a wait for the next message expired."""

        def __init__(self) -> None:
            super().__init__()
            self.wait_expired = threading.Event()

        @override
        def get(self, block: bool = True, timeout: float | None = None) -> SessionMessage | Exception:
            try:
                return super().get(block, timeout)
            except queue.Empty:
                self.wait_expired.set()
                raise

    read_stream = IdleStream()
    write_stream: WriteStream = queue.Queue()
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    error = ValueError("after idle")

    with session:
        assert read_stream.wait_expired.wait(timeout=4)
        read_stream.put(error)

    assert session.handled_incoming == [error]


@pytest.mark.timeout(2)
def test_base_methods_noop(streams: Streams, caplog: pytest.LogCaptureFixture) -> None:
    read_stream, write_stream = streams
    session = BaseSession(  # pyrefly: ignore[bad-specialization]
        read_stream, write_stream, ReceiveRequest, ReceiveNotification
    )

    with caplog.at_level(logging.WARNING, logger="core.mcp.session.base_session"):
        with session:
            read_stream.put(_message({"id": 1, "method": "test/request", "params": {"name": "test"}}))
            read_stream.put(_message({"method": "test/notification", "params": {"message": "hello"}}))
            read_stream.put(Exception("ignored"))
            session.send_progress_notification("token", 0.5)

    assert _written(write_stream) == [None]
    # A failing notification hook would only be logged.
    assert "Failed to validate notification" not in caplog.text


def test_send_request_enforces_overall_deadline(streams: Streams) -> None:
    """A configured read timeout must bound the whole wait, not each poll."""
    read_stream, write_stream = streams
    session = MockSession(
        read_stream,
        write_stream,
        ReceiveRequest,
        ReceiveNotification,
        read_timeout_seconds=timedelta(seconds=0.15),
    )
    request = MockRequest(method="test/request", params=MockRequestParams(name="world"))

    start = time.monotonic()
    with session, pytest.raises(TimeoutError, match="Timed out waiting for response"):
        session.send_request(request, MockResult)
    assert time.monotonic() - start < 0.6


def test_send_request_emits_single_cancelled_notification_on_timeout(streams: Streams) -> None:
    """On timeout exactly one notifications/cancelled frame must be emitted."""
    read_stream, write_stream = streams
    session = MockSession(
        read_stream,
        write_stream,
        ReceiveRequest,
        ReceiveNotification,
        read_timeout_seconds=timedelta(seconds=0.15),
    )
    request = MockRequest(method="test/request", params=MockRequestParams(name="world"))

    with session, pytest.raises(TimeoutError):
        session.send_request(request, MockResult)

    assert _written(write_stream) == [
        {"jsonrpc": "2.0", "id": 0, "method": "test/request", "params": {"name": "world"}},
        {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 0, "reason": "Request timed out"},
        },
        None,
    ]


def test_send_request_without_deadline_retries_until_reply(
    streams: Streams, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no timeout configured, empty polls keep retrying until a reply arrives."""
    monkeypatch.setattr("core.mcp.session.base_session.DEFAULT_RESPONSE_READ_TIMEOUT", 0.02)
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    request = MockRequest(method="test/request", params=MockRequestParams(name="world"))

    def reply() -> None:
        sent = write_stream.get(timeout=2)
        root = sent.message.root
        assert isinstance(root, JSONRPCRequest)
        time.sleep(0.1)
        read_stream.put(_message({"id": root.id, "result": {"result": "ok"}}))

    with ThreadPoolExecutor(max_workers=1) as server, session:
        answered = server.submit(reply)
        result = session.send_request(request, MockResult)
        answered.result(timeout=5)

    assert result.result == "ok"
    assert _written(write_stream) == [None]


def test_send_request_initialize_timeout_does_not_cancel(streams: Streams) -> None:
    """MCP spec forbids cancelling `initialize`: no cancelled frame on its timeout."""
    read_stream, write_stream = streams
    session = MockSession(
        read_stream,
        write_stream,
        ReceiveRequest,
        ReceiveNotification,
        read_timeout_seconds=timedelta(seconds=0.15),
    )
    # MockRequest exposes `method`, so this exercises the initialize exclusion.
    request = MockRequest(method="initialize", params=MockRequestParams(name="world"))

    with session, pytest.raises(TimeoutError):
        session.send_request(request, MockResult)

    assert _written(write_stream) == [
        {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"name": "world"}},
        None,
    ]
