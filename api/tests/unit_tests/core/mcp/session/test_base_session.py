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
from core.mcp.session.base_session import BaseSession, RequestHTTPStatusError, RequestResponder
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

# A request without a response waits forever, so every test is bounded.
# Waiting on after a read timeout is a suspected defect, not a promise.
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


ReadStream = queue.Queue[SessionMessage | Exception | None]
WriteStream = queue.Queue[SessionMessage | None]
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
    ("request_timeout", "session_timeout", "expected"),
    [
        pytest.param(timedelta(seconds=7), timedelta(seconds=11), 7.0, id="request-over-session"),
        pytest.param(timedelta(0), timedelta(seconds=11), 0.0, id="zero-request-over-session"),
        pytest.param(timedelta(seconds=8), None, 8.0, id="request-only"),
        pytest.param(None, timedelta(seconds=12), 12.0, id="session"),
        pytest.param(None, None, 1.0, id="default"),
    ],
)
def test_send_request_keeps_waiting_after_read_timeout(
    streams: Streams,
    monkeypatch: pytest.MonkeyPatch,
    request_timeout: timedelta | None,
    session_timeout: timedelta | None,
    expected: float,
) -> None:
    # Records today's behavior: never giving up after the timeout is a suspected defect, not a promise.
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
    assert set(waits) == {expected}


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


@pytest.mark.timeout(5)
def test_send_request_unblocks_when_receive_loop_closes(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(
        read_stream, write_stream, ReceiveRequest, ReceiveNotification, read_timeout_seconds=timedelta(seconds=5)
    )
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    import threading

    def close_reader() -> None:
        write_stream.get(timeout=2)
        read_stream.put(None)

    t = threading.Thread(target=close_reader, daemon=True)
    t.start()

    start = time.monotonic()
    with session:
        with pytest.raises(MCPConnectionError) as exc:
            session.send_request(request, MockResult)
    elapsed = time.monotonic() - start
    t.join(timeout=1)

    assert elapsed < 1.0
    assert exc.value.args[0].message == "No response received"


@pytest.mark.timeout(5)
def test_send_request_unblocks_on_receive_loop_exception(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(
        read_stream, write_stream, ReceiveRequest, ReceiveNotification, read_timeout_seconds=timedelta(seconds=5)
    )
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    def fail_incoming(_item: object) -> None:
        raise ValueError("stream failure")

    session._handle_incoming = fail_incoming  # type: ignore[method-assign]

    import threading

    def send_error_event() -> None:
        write_stream.get(timeout=2)
        read_stream.put(RuntimeError("stream failure"))

    t = threading.Thread(target=send_error_event, daemon=True)
    t.start()

    start = time.monotonic()
    with pytest.raises(ValueError, match="stream failure"):
        with session:
            session.send_request(request, MockResult)
    elapsed = time.monotonic() - start
    t.join(timeout=1)

    assert elapsed < 1.0


@pytest.mark.timeout(5)
def test_send_request_raises_immediately_when_receiver_closed(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(
        read_stream, write_stream, ReceiveRequest, ReceiveNotification, read_timeout_seconds=timedelta(seconds=5)
    )
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    with session:
        read_stream.put(None)
        assert session._receiver_future is not None
        session._receiver_future.result(timeout=2)

        start = time.monotonic()
        with pytest.raises(MCPConnectionError) as exc:
            session.send_request(request, MockResult)
        elapsed = time.monotonic() - start

    assert elapsed < 1.0
    assert exc.value.args[0].message == "No response received"


@pytest.mark.timeout(5)
def test_send_request_empty_timeout_exits_when_receiver_stops(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(
        read_stream, write_stream, ReceiveRequest, ReceiveNotification, read_timeout_seconds=timedelta(seconds=0.05)
    )
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    with session:
        calls = {"n": 0}

        def mark_closed() -> None:
            calls["n"] += 1
            if calls["n"] >= 2:
                session._receive_loop_closed = True

        with patch.object(session, "check_receiver_status", mark_closed):
            with pytest.raises(MCPConnectionError) as exc:
                session.send_request(request, MockResult)

    assert exc.value.args[0].message == "No response received"


@pytest.mark.timeout(5)
def test_receive_loop_targeted_http_status_error_routing(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        session._request_id = 2
        stream_0: queue.Queue = queue.Queue()
        stream_1: queue.Queue = queue.Queue()
        session._response_streams[0] = stream_0
        session._response_streams[1] = stream_1

        response_401 = Response(status_code=401, request=Request("POST", "http://test"))
        err_401 = RequestHTTPStatusError(
            HTTPStatusError("Unauthorized", request=response_401.request, response=response_401),
            request_id=0,
        )
        read_stream.put(err_401)

        response_503 = Response(status_code=503, request=Request("POST", "http://test"))
        err_503 = RequestHTTPStatusError(
            HTTPStatusError("Service Unavailable", request=response_503.request, response=response_503),
            request_id=0,
        )
        read_stream.put(err_503)

        got_first = stream_0.get(timeout=2)
        got_second = stream_0.get(timeout=2)
        assert got_first is err_401
        assert isinstance(got_second, JSONRPCError)
        assert got_second.id == 0
        assert got_second.error.code == 503
        assert stream_1.empty()
