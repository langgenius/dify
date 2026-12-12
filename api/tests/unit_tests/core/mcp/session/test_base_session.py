import contextlib
import logging
import queue
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from typing import Never, override
from unittest.mock import MagicMock, patch

import pytest
from httpx import HTTPStatusError, Request, Response
from pydantic import BaseModel, ConfigDict, RootModel

from core.mcp.error import MCPAuthError, MCPConnectionError
from core.mcp.session.base_session import BaseSession, RequestHTTPStatusError, RequestResponder
from core.mcp.types import (
    CancelledNotification,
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
        self.received_notifications: list[object] = []
        self.handled_incoming: list[object] = []

    @override
    def _received_request(self, responder: object) -> None:
        self.received_requests.append(responder)

    @override
    def _received_notification(self, notification: object) -> None:
        self.received_notifications.append(notification)

    @override
    def _handle_incoming(self, req: object) -> None:
        self.handled_incoming.append(req)


ReadStream = queue.Queue[SessionMessage | Exception | None]
WriteStream = queue.Queue[SessionMessage | None]
Streams = tuple[ReadStream, WriteStream]


@pytest.fixture
def streams() -> Streams:
    return queue.Queue(), queue.Queue()


@pytest.mark.timeout(5)
def test_request_responder_respond(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    on_complete = MagicMock()
    request = ReceiveRequest(MockRequest(method="test", params=MockRequestParams(name="test")))

    responder = RequestResponder(  # pyrefly: ignore[bad-specialization]
        request_id=1, request_meta=None, request=request, session=session, on_complete=on_complete
    )

    with pytest.raises(RuntimeError, match="RequestResponder must be used as a context manager"):
        responder.respond(MockResult(result="ok"))

    with responder as r:
        r.respond(MockResult(result="ok"))
        with pytest.raises(AssertionError, match="Request already responded to"):
            r.respond(MockResult(result="error"))

    assert responder.completed is True
    on_complete.assert_called_once_with(responder)

    msg = write_stream.get_nowait()
    assert isinstance(msg.message.root, JSONRPCResponse)
    assert msg.message.root.result == {"result": "ok"}


@pytest.mark.timeout(5)
def test_request_responder_cancel(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    on_complete = MagicMock()
    request = ReceiveRequest(MockRequest(method="test", params=MockRequestParams(name="test")))

    responder = RequestResponder(  # pyrefly: ignore[bad-specialization]
        request_id=1, request_meta=None, request=request, session=session, on_complete=on_complete
    )

    with pytest.raises(RuntimeError, match="RequestResponder must be used as a context manager"):
        responder.cancel()

    with responder as r:
        r.cancel()

    assert responder.completed is True
    on_complete.assert_called_once_with(responder)

    msg = write_stream.get_nowait()
    assert isinstance(msg.message.root, JSONRPCError)
    assert msg.message.root.error.message == "Request cancelled"


@pytest.mark.timeout(10)
def test_base_session_lifecycle(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session as s:
        assert isinstance(s, MockSession)
        assert s._executor is not None
        assert s._receiver_future is not None

    assert session._receiver_future is not None
    session._receiver_future.result(timeout=5.0)
    assert session._receiver_future.done()


@pytest.mark.timeout(5)
def test_send_request_success(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    def mock_response() -> None:
        try:
            msg = write_stream.get(timeout=2)
            root = msg.message.root
            assert isinstance(root, JSONRPCRequest)
            req_id = root.id
            response = JSONRPCResponse(jsonrpc="2.0", id=req_id, result={"result": "hello world"})
            read_stream.put(SessionMessage(message=JSONRPCMessage(response)))
        except Exception:
            pass

    import threading

    t = threading.Thread(target=mock_response, daemon=True)
    t.start()

    with session:
        result = session.send_request(request, MockResult)
        assert result.result == "hello world"
    t.join(timeout=1)


@pytest.mark.timeout(5)
def test_send_request_retry_loop_coverage(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    def mock_delayed_response() -> None:
        try:
            msg = write_stream.get(timeout=2)
            root = msg.message.root
            assert isinstance(root, JSONRPCRequest)
            req_id = root.id
            time.sleep(0.2)
            response = JSONRPCResponse(jsonrpc="2.0", id=req_id, result={"result": "slow"})
            read_stream.put(SessionMessage(message=JSONRPCMessage(response)))
        except BaseException:
            pass

    import threading

    t = threading.Thread(target=mock_delayed_response, daemon=True)
    t.start()

    with session:
        result = session.send_request(request, MockResult, request_read_timeout_seconds=timedelta(seconds=0.1))
        assert result.result == "slow"
    t.join(timeout=1)


@pytest.mark.timeout(5)
def test_send_request_jsonrpc_error(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    def mock_error() -> None:
        try:
            msg = write_stream.get(timeout=2)
            root = msg.message.root
            assert isinstance(root, JSONRPCRequest)
            req_id = root.id
            error = JSONRPCError(jsonrpc="2.0", id=req_id, error=ErrorData(code=-32000, message="Error"))
            read_stream.put(SessionMessage(message=JSONRPCMessage(error)))
        except BaseException:
            pass

    import threading

    t = threading.Thread(target=mock_error, daemon=True)
    t.start()

    with session:
        with pytest.raises(MCPConnectionError) as exc:
            session.send_request(request, MockResult)
        assert exc.value.args[0].message == "Error"
    t.join(timeout=1)


@pytest.mark.timeout(5)
def test_send_request_auth_error(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    def mock_error() -> None:
        try:
            msg = write_stream.get(timeout=2)
            root = msg.message.root
            assert isinstance(root, JSONRPCRequest)
            req_id = root.id
            error = JSONRPCError(jsonrpc="2.0", id=req_id, error=ErrorData(code=401, message="Unauthorized"))
            read_stream.put(SessionMessage(message=JSONRPCMessage(error)))
        except BaseException:
            pass

    import threading

    t = threading.Thread(target=mock_error, daemon=True)
    t.start()

    with session:
        with pytest.raises(MCPAuthError):
            session.send_request(request, MockResult)
    t.join(timeout=1)


@pytest.mark.timeout(5)
def test_send_request_http_status_error_coverage(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    def mock_direct_http_error() -> None:
        try:
            msg = write_stream.get(timeout=2)
            root = msg.message.root
            assert isinstance(root, JSONRPCRequest)
            req_id = root.id
            # To cover line 263 in base_session.py, we MUST put non-401 HTTPStatusError
            # DIRECTLY into response_streams, as _receive_loop would convert it to JSONRPCError.
            response = Response(status_code=403, request=Request("GET", "http://test"))
            error = HTTPStatusError("Forbidden", request=response.request, response=response)
            session._response_streams[req_id].put(error)
        except BaseException:
            pass

    import threading

    t = threading.Thread(target=mock_direct_http_error, daemon=True)
    t.start()

    # We still need the session for request ID generation and queue setup
    with session:
        with pytest.raises(MCPConnectionError) as exc:
            session.send_request(request, MockResult)
        assert exc.value.args[0].code == 403
    t.join(timeout=1)


@pytest.mark.timeout(5)
def test_send_request_http_status_auth_error(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    def mock_error() -> None:
        try:
            write_stream.get(timeout=2)
            response = Response(status_code=401, request=Request("GET", "http://test"))
            error = HTTPStatusError("Unauthorized", request=response.request, response=response)
            read_stream.put(error)
        except BaseException:
            pass

    import threading

    t = threading.Thread(target=mock_error, daemon=True)
    t.start()

    with session:
        with pytest.raises(MCPAuthError):
            session.send_request(request, MockResult)
    t.join(timeout=1)


@pytest.mark.timeout(5)
def test_send_notification(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    notification = MockNotification(method="notify", params=MockNotificationParams(message="hi"))

    session.send_notification(notification, related_request_id="rel-1")

    msg = write_stream.get_nowait()
    assert isinstance(msg.message.root, JSONRPCNotification)
    assert msg.message.root.method == "notify"
    assert msg.message.root.params == {"message": "hi"}
    assert isinstance(msg.metadata, ServerMessageMetadata)
    assert msg.metadata.related_request_id == "rel-1"


@pytest.mark.timeout(10)
def test_receive_loop_request(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        req_payload = {"jsonrpc": "2.0", "id": 1, "method": "test/request", "params": {"name": "test"}}
        read_stream.put(SessionMessage(message=JSONRPCMessage.model_validate(req_payload)))

        for _ in range(30):
            if session.received_requests:
                break
            time.sleep(0.1)

    assert len(session.received_requests) == 1
    responder = session.received_requests[0]
    assert isinstance(responder, RequestResponder)
    assert responder.request_id == 1
    assert responder.request.root.method == "test/request"


@pytest.mark.timeout(10)
def test_receive_loop_notification(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        notif_payload = {"jsonrpc": "2.0", "method": "test/notification", "params": {"message": "hello"}}
        read_stream.put(SessionMessage(message=JSONRPCMessage.model_validate(notif_payload)))

        for _ in range(30):
            if session.received_notifications:
                break
            time.sleep(0.1)

    assert len(session.received_notifications) == 1
    notification = session.received_notifications[0]
    assert isinstance(notification, ReceiveNotification)
    assert isinstance(notification.root, MockNotification)
    assert notification.root.method == "test/notification"


@pytest.mark.timeout(15)
def test_receive_loop_cancel_notification(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ClientNotification)

    with session:
        req_payload = {"jsonrpc": "2.0", "id": "req-1", "method": "test/request", "params": {"name": "test"}}
        read_stream.put(SessionMessage(message=JSONRPCMessage.model_validate(req_payload)))

        for _ in range(30):
            if "req-1" in session._in_flight:
                break
            time.sleep(0.1)

        assert "req-1" in session._in_flight
        responder = session._in_flight["req-1"]

        with responder:
            cancel_payload = {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": "req-1"}}
            read_stream.put(SessionMessage(message=JSONRPCMessage.model_validate(cancel_payload)))

            for _ in range(30):
                if responder.completed:
                    break
                time.sleep(0.1)

    assert responder.completed is True
    msg = write_stream.get(timeout=2)
    assert isinstance(msg.message.root, JSONRPCError)
    assert msg.message.root.id == "req-1"


@pytest.mark.timeout(10)
def test_receive_loop_exception(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        read_stream.put(Exception("Unexpected error"))
        for _ in range(30):
            if any(isinstance(x, Exception) for x in session.handled_incoming):
                break
            time.sleep(0.1)

    assert any(isinstance(x, Exception) and str(x) == "Unexpected error" for x in session.handled_incoming)


@pytest.mark.timeout(10)
def test_receive_loop_http_status_error(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        session._request_id = 1
        resp_queue = queue.Queue()
        session._response_streams[0] = resp_queue

        response = Response(status_code=401, request=Request("GET", "http://test"))
        # Using 401 specifically as _receive_loop preserves it
        error = HTTPStatusError("Unauthorized", request=response.request, response=response)
        read_stream.put(error)

        got = resp_queue.get(timeout=2)
        assert isinstance(got, HTTPStatusError)


@pytest.mark.timeout(10)
def test_receive_loop_http_status_error_non_401(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        session._request_id = 1
        resp_queue = queue.Queue()
        session._response_streams[0] = resp_queue

        response = Response(status_code=500, request=Request("GET", "http://test"))
        error = HTTPStatusError("Server Error", request=response.request, response=response)
        read_stream.put(error)

        got = resp_queue.get(timeout=2)
        assert isinstance(got, JSONRPCError)
        assert got.error.code == 500


@pytest.mark.timeout(5)
def test_check_receiver_status_fail(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    executor = ThreadPoolExecutor(max_workers=1)

    def raise_err() -> Never:
        raise RuntimeError("Receiver failed")

    future = executor.submit(raise_err)
    session._receiver_future = future

    with contextlib.suppress(BaseException):
        future.result()

    with pytest.raises(RuntimeError, match="Receiver failed"):
        session.check_receiver_status()
    executor.shutdown()


@pytest.mark.timeout(10)
def test_receive_loop_unknown_request_id(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        resp = JSONRPCResponse(jsonrpc="2.0", id=999, result={"ok": True})
        read_stream.put(SessionMessage(message=JSONRPCMessage(resp)))

        for _ in range(30):
            if any(isinstance(x, RuntimeError) and "Server Error" in str(x) for x in session.handled_incoming):
                break
            time.sleep(0.1)

    assert any("Server Error" in str(x) for x in session.handled_incoming)


@pytest.mark.timeout(10)
def test_receive_loop_http_error_unknown_id(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with session:
        response = Response(status_code=401, request=Request("GET", "http://test"))
        error = HTTPStatusError("Unauthorized", request=response.request, response=response)
        read_stream.put(error)

        for _ in range(30):
            if any(isinstance(x, RuntimeError) and "unknown request ID" in str(x) for x in session.handled_incoming):
                break
            time.sleep(0.1)

    assert any("unknown request ID" in str(x) for x in session.handled_incoming)


@pytest.mark.timeout(10)
def test_receive_loop_validation_error_notification(streams: Streams, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="core.mcp.session.base_session"):
        read_stream, write_stream = streams
        session = MockSession(read_stream, write_stream, ReceiveRequest, RootModel[MockNotification])

        with session:
            notif_payload = {"jsonrpc": "2.0", "method": "bad", "params": {"some": "data"}}
            read_stream.put(SessionMessage(message=JSONRPCMessage.model_validate(notif_payload)))
            time.sleep(1.0)

    assert "Failed to validate notification" in caplog.text


@pytest.mark.timeout(5)
def test_send_request_none_response(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    def mock_none() -> None:
        try:
            msg = write_stream.get(timeout=2)
            root = msg.message.root
            assert isinstance(root, JSONRPCRequest)
            req_id = root.id
            session._response_streams[req_id].put(None)
        except BaseException:
            pass

    import threading

    t = threading.Thread(target=mock_none, daemon=True)
    t.start()

    with session:
        with pytest.raises(MCPConnectionError) as exc:
            session.send_request(request, MockResult)
        assert exc.value.args[0].message == "No response received"
    t.join(timeout=1)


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


@pytest.mark.timeout(10)
def test_receive_loop_fatal_exception(streams: Streams, caplog: pytest.LogCaptureFixture) -> None:
    read_stream, write_stream = streams
    session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)

    with patch.object(read_stream, "get", side_effect=RuntimeError("Fatal loop error")):
        with caplog.at_level(logging.ERROR, logger="core.mcp.session.base_session"):
            with pytest.raises(RuntimeError, match="Fatal loop error"):
                with session:
                    pass
            assert "Error in message processing loop" in caplog.text


@pytest.mark.timeout(5)
def test_receive_loop_empty_coverage(streams: Streams) -> None:
    with patch("core.mcp.session.base_session.DEFAULT_RESPONSE_READ_TIMEOUT", 0.1):
        read_stream, write_stream = streams
        session = MockSession(read_stream, write_stream, ReceiveRequest, ReceiveNotification)
        with session:
            time.sleep(0.3)


@pytest.mark.timeout(2)
def test_base_methods_noop(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = BaseSession(  # pyrefly: ignore[bad-specialization]
        read_stream, write_stream, ReceiveRequest, ReceiveNotification
    )

    session._received_request(MagicMock())
    session._received_notification(MagicMock())
    session.send_progress_notification("token", 0.5)
    session._handle_incoming(MagicMock())


@pytest.mark.timeout(5)
def test_send_request_session_timeout_retry_6(streams: Streams) -> None:
    read_stream, write_stream = streams
    session = MockSession(
        read_stream, write_stream, ReceiveRequest, ReceiveNotification, read_timeout_seconds=timedelta(seconds=0.1)
    )

    request = MockRequest(method="test", params=MockRequestParams(name="world"))

    with patch.object(session, "check_receiver_status", side_effect=[None, RuntimeError("timeout_broken")]):
        with pytest.raises(RuntimeError, match="timeout_broken"):
            session.send_request(request, MockResult)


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
