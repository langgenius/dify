import logging
import queue
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError
from datetime import timedelta
from types import TracebackType
from typing import Any, Self

from httpx import HTTPStatusError
from pydantic import BaseModel

from core.mcp.error import MCPAuthError, MCPConnectionError
from core.mcp.types import (
    CancelledNotification,
    ClientNotification,
    ClientRequest,
    ClientResult,
    ErrorData,
    JSONRPCError,
    JSONRPCMessage,
    JSONRPCNotification,
    JSONRPCRequest,
    JSONRPCResponse,
    MessageMetadata,
    RequestId,
    RequestParams,
    ServerMessageMetadata,
    ServerNotification,
    ServerRequest,
    ServerResult,
    SessionMessage,
)

logger = logging.getLogger(__name__)


DEFAULT_RESPONSE_READ_TIMEOUT = 1.0


class RequestResponder[ReceiveRequestT: ClientRequest | ServerRequest, SendResultT: ClientResult | ServerResult]:
    """Handles responding to MCP requests and manages request lifecycle.

    This class MUST be used as a context manager to ensure proper cleanup and
    cancellation handling:

    Example:
        with request_responder as resp:
            resp.respond(result)

    The context manager ensures:
    1. Proper cancellation scope setup and cleanup
    2. Request completion tracking
    3. Cleanup of in-flight requests
    """

    request: ReceiveRequestT
    _session: "BaseSession[Any, Any, SendResultT, ReceiveRequestT, Any]"
    _on_complete: Callable[["RequestResponder[ReceiveRequestT, SendResultT]"], object]

    def __init__(
        self,
        request_id: RequestId,
        request_meta: RequestParams.Meta | None,
        request: ReceiveRequestT,
        session: "BaseSession[Any, Any, SendResultT, ReceiveRequestT, Any]",
        on_complete: Callable[["RequestResponder[ReceiveRequestT, SendResultT]"], object],
    ):
        self.request_id = request_id
        self.request_meta = request_meta
        self.request = request
        self._session = session
        self.completed = False
        self._on_complete = on_complete
        self._entered = False  # Track if we're in a context manager

    def __enter__(self) -> "RequestResponder[ReceiveRequestT, SendResultT]":
        """Enter the context manager, enabling request cancellation tracking."""
        self._entered = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ):
        """Exit the context manager, performing cleanup and notifying completion."""
        try:
            if self.completed:
                self._on_complete(self)
        finally:
            self._entered = False

    def respond(self, response: SendResultT | ErrorData):
        """Send a response for this request.

        Must be called within a context manager block.
        Raises:
            RuntimeError: If not used within a context manager
            AssertionError: If request was already responded to
        """
        if not self._entered:
            raise RuntimeError("RequestResponder must be used as a context manager")
        assert not self.completed, "Request already responded to"

        self.completed = True

        self._session.send_response(request_id=self.request_id, response=response)

    def cancel(self):
        """Cancel this request and mark it as completed."""
        if not self._entered:
            raise RuntimeError("RequestResponder must be used as a context manager")

        self.completed = True  # Mark as completed so it's removed from in_flight
        # Send an error response to indicate cancellation
        self._session.send_response(
            request_id=self.request_id,
            response=ErrorData(code=0, message="Request cancelled", data=None),
        )


class BaseSession[
    SendRequestT: ClientRequest | ServerRequest,
    SendNotificationT: ClientNotification | ServerNotification,
    SendResultT: ClientResult | ServerResult,
    ReceiveRequestT: ClientRequest | ServerRequest,
    ReceiveNotificationT: ClientNotification | ServerNotification,
]:
    """
    Implements an MCP "session" on top of read/write streams, including features
    like request/response linking, notifications, and progress.

    This class is a context manager that automatically starts processing
    messages when entered.
    """

    _response_streams: dict[RequestId, queue.Queue[JSONRPCResponse | JSONRPCError | HTTPStatusError | None]]
    _request_id: int
    _in_flight: dict[RequestId, RequestResponder[ReceiveRequestT, SendResultT]]
    _receive_request_type: type[ReceiveRequestT]
    _receive_notification_type: type[ReceiveNotificationT]

    def __init__(
        self,
        read_stream: queue.Queue,
        write_stream: queue.Queue,
        receive_request_type: type[ReceiveRequestT],
        receive_notification_type: type[ReceiveNotificationT],
        # If none, reading will never time out
        read_timeout_seconds: timedelta | None = None,
    ):
        self._read_stream = read_stream
        self._write_stream = write_stream
        self._response_streams = {}
        self._request_id = 0
        self._receive_request_type = receive_request_type
        self._receive_notification_type = receive_notification_type
        self._session_read_timeout_seconds = read_timeout_seconds
        self._in_flight = {}
        # Initialize executor and future to None for proper cleanup checks
        self._executor: ThreadPoolExecutor | None = None
        self._receiver_future: Future | None = None

    def __enter__(self) -> Self:
        # The thread pool is dedicated to running `_receive_loop`. Setting `max_workers` to 1
        # ensures no unnecessary threads are created.
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._receiver_future = self._executor.submit(self._receive_loop)
        return self

    def check_receiver_status(self):
        """`check_receiver_status` ensures that any exceptions raised during the
        execution of `_receive_loop` are retrieved and propagated."""
        if self._receiver_future and self._receiver_future.done():
            self._receiver_future.result()

    def __exit__(
        self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: TracebackType | None
    ):
        self._read_stream.put(None)
        self._write_stream.put(None)

        # Wait for the receiver loop to finish
        if self._receiver_future:
            try:
                self._receiver_future.result(timeout=5.0)  # Wait up to 5 seconds
            except TimeoutError:
                # If the receiver loop is still running after timeout, we'll force shutdown
                # Cancel the future to interrupt the receiver loop
                self._receiver_future.cancel()

        # Shutdown the executor
        if self._executor:
            # Use non-blocking shutdown to prevent hanging
            # The receiver thread should have already exited due to the None message in the queue
            self._executor.shutdown(wait=False)

    def send_request[T: BaseModel](
        self,
        request: SendRequestT,
        result_type: type[T],
        request_read_timeout_seconds: timedelta | None = None,
        metadata: MessageMetadata | None = None,
    ) -> T:
        """
        Sends a request and wait for a response. Raises an McpError if the
        response contains an error. If a request read timeout is provided, it
        will take precedence over the session read timeout.

        Do not use this method to emit notifications! Use send_notification()
        instead.
        """
        self.check_receiver_status()

        request_id = self._request_id
        self._request_id = request_id + 1

        response_queue: queue.Queue[JSONRPCResponse | JSONRPCError | HTTPStatusError | None] = queue.Queue()
        self._response_streams[request_id] = response_queue

        try:
            jsonrpc_request = JSONRPCRequest(
                jsonrpc="2.0",
                id=request_id,
                **request.model_dump(by_alias=True, mode="json", exclude_none=True),
            )

            self._write_stream.put(SessionMessage(message=JSONRPCMessage(jsonrpc_request), metadata=metadata))

            total_timeout: float | None = None
            if request_read_timeout_seconds is not None:
                total_timeout = request_read_timeout_seconds.total_seconds()
            elif self._session_read_timeout_seconds is not None:
                total_timeout = self._session_read_timeout_seconds.total_seconds()
            deadline = time.monotonic() + total_timeout if total_timeout is not None else None

            try:
                while True:
                    poll_timeout = DEFAULT_RESPONSE_READ_TIMEOUT
                    if deadline is not None:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError(f"Timed out waiting for response to request {request_id}")
                        poll_timeout = min(poll_timeout, remaining)
                    try:
                        response_or_error = response_queue.get(timeout=poll_timeout)
                        break
                    except queue.Empty:
                        self.check_receiver_status()
                        continue
            except BaseException as exc:
                # Let the server abort the in-flight request. `initialize` is
                # excluded because the MCP spec forbids cancelling it.
                if jsonrpc_request.method != "initialize":
                    reason = "Request timed out" if isinstance(exc, TimeoutError) else "Request interrupted"
                    self._send_cancelled_notification(request_id, reason)
                raise

            match response_or_error:
                case None:
                    raise MCPConnectionError(
                        ErrorData(
                            code=500,
                            message="No response received",
                        )
                    )
                case HTTPStatusError():
                    # HTTPStatusError from streamable_client with preserved response object
                    if response_or_error.response.status_code == 401:
                        raise MCPAuthError(response=response_or_error.response)
                    else:
                        raise MCPConnectionError(
                            ErrorData(code=response_or_error.response.status_code, message=str(response_or_error))
                        )
                case JSONRPCError():
                    if response_or_error.error.code == 401:
                        raise MCPAuthError(message=response_or_error.error.message)
                    else:
                        raise MCPConnectionError(
                            ErrorData(code=response_or_error.error.code, message=response_or_error.error.message)
                        )
                case _:
                    return result_type.model_validate(response_or_error.result)

        finally:
            self._response_streams.pop(request_id, None)

    def _send_cancelled_notification(self, request_id: RequestId, reason: str) -> None:
        """Best-effort MCP `notifications/cancelled` for an in-flight request."""
        try:
            notification = JSONRPCNotification(
                jsonrpc="2.0",
                method="notifications/cancelled",
                params={"requestId": request_id, "reason": reason},
            )
            self._write_stream.put(
                SessionMessage(
                    message=JSONRPCMessage(notification),
                    metadata=ServerMessageMetadata(related_request_id=request_id),
                )
            )
        except BaseException:
            # Cleanup must never mask the original timeout / receiver error.
            logger.warning("Failed to emit notifications/cancelled for request %s", request_id, exc_info=True)

    def send_notification(
        self,
        notification: SendNotificationT,
        related_request_id: RequestId | None = None,
    ):
        """
        Emits a notification, which is a one-way message that does not expect
        a response.
        """
        self.check_receiver_status()

        # Some transport implementations may need to set the related_request_id
        # to attribute to the notifications to the request that triggered them.
        jsonrpc_notification = JSONRPCNotification(
            jsonrpc="2.0",
            **notification.model_dump(by_alias=True, mode="json", exclude_none=True),
        )
        session_message = SessionMessage(
            message=JSONRPCMessage(jsonrpc_notification),
            metadata=ServerMessageMetadata(related_request_id=related_request_id) if related_request_id else None,
        )
        self._write_stream.put(session_message)

    def send_response(self, request_id: RequestId, response: SendResultT | ErrorData):
        if isinstance(response, ErrorData):
            jsonrpc_error = JSONRPCError(jsonrpc="2.0", id=request_id, error=response)
            session_message = SessionMessage(message=JSONRPCMessage(jsonrpc_error))
            self._write_stream.put(session_message)
        else:
            jsonrpc_response = JSONRPCResponse(
                jsonrpc="2.0",
                id=request_id,
                result=response.model_dump(by_alias=True, mode="json", exclude_none=True),
            )
            session_message = SessionMessage(message=JSONRPCMessage(jsonrpc_response))
            self._write_stream.put(session_message)

    def _receive_loop(self):
        """
        Main message processing loop.
        In a real synchronous implementation, this would likely run in a separate thread.
        """
        while True:
            try:
                # Attempt to receive a message (this would be blocking in a synchronous context)
                message = self._read_stream.get(timeout=DEFAULT_RESPONSE_READ_TIMEOUT)
                if message is None:
                    break
                match message:
                    case HTTPStatusError():
                        response_queue = self._response_streams.get(self._request_id - 1)
                        if response_queue is not None:
                            # For 401 errors, pass the HTTPStatusError directly to preserve response object
                            if message.response.status_code == 401:
                                response_queue.put(message)
                            else:
                                response_queue.put(
                                    JSONRPCError(
                                        jsonrpc="2.0",
                                        id=self._request_id - 1,
                                        error=ErrorData(code=message.response.status_code, message=message.args[0]),
                                    )
                                )
                        else:
                            self._handle_incoming(
                                RuntimeError(f"Received response with an unknown request ID: {message}")
                            )
                    case Exception():
                        self._handle_incoming(message)
                    case SessionMessage(message=JSONRPCMessage(root=JSONRPCRequest())):
                        request_root = message.message.root
                        if not isinstance(request_root, JSONRPCRequest):
                            continue

                        validated_request = self._receive_request_type.model_validate(
                            request_root.model_dump(by_alias=True, mode="json", exclude_none=True)
                        )

                        responder = RequestResponder[ReceiveRequestT, SendResultT](
                            request_id=request_root.id,
                            request_meta=validated_request.root.params.meta if validated_request.root.params else None,
                            request=validated_request,  # type: ignore[arg-type]  # mypy can't narrow constrained TypeVar from model_validate
                            session=self,
                            on_complete=lambda r: self._in_flight.pop(r.request_id, None),
                        )

                        self._in_flight[responder.request_id] = responder
                        self._received_request(responder)

                        if not responder.completed:
                            self._handle_incoming(responder)

                    case SessionMessage(message=JSONRPCMessage(root=JSONRPCNotification())):
                        try:
                            notification = self._receive_notification_type.model_validate(
                                message.message.root.model_dump(by_alias=True, mode="json", exclude_none=True)
                            )
                            # Handle cancellation notifications
                            if isinstance(notification.root, CancelledNotification):
                                cancelled_id = notification.root.params.requestId
                                if cancelled_id in self._in_flight:
                                    self._in_flight[cancelled_id].cancel()
                            else:
                                self._received_notification(notification)  # type: ignore[arg-type]
                                self._handle_incoming(notification)  # type: ignore[arg-type]
                        except Exception as e:
                            # For other validation errors, log and continue
                            logger.warning(
                                "Failed to validate notification: %s. Message was: %s", e, message.message.root
                            )
                    case _:  # Response or error
                        response_root = message.message.root
                        if not isinstance(response_root, (JSONRPCResponse, JSONRPCError)):
                            self._handle_incoming(RuntimeError(f"Server Error: {message}"))
                            continue

                        response_queue = self._response_streams.get(response_root.id)
                        if response_queue is not None:
                            response_queue.put(response_root)
                        else:
                            self._handle_incoming(RuntimeError(f"Server Error: {message}"))
            except queue.Empty:
                continue
            except Exception:
                logger.exception("Error in message processing loop")
                raise

    def _received_request(self, responder: RequestResponder[ReceiveRequestT, SendResultT]):
        """
        Can be overridden by subclasses to handle a request without needing to
        listen on the message stream.

        If the request is responded to within this method, it will not be
        forwarded on to the message stream.
        """

    def _received_notification(self, notification: ReceiveNotificationT):
        """
        Can be overridden by subclasses to handle a notification without needing
        to listen on the message stream.
        """

    def send_progress_notification(self, progress_token: str | int, progress: float, total: float | None = None):
        """
        Sends a progress notification for a request that is currently being
        processed.
        """

    def _handle_incoming(
        self,
        req: RequestResponder[ReceiveRequestT, SendResultT] | ReceiveNotificationT | Exception,
    ):
        """A generic handler for incoming messages. Overwritten by subclasses."""
