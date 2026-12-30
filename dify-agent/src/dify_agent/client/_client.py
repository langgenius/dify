"""HTTPX-based client for the Dify Agent HTTP API.

The client uses the public DTOs from ``dify_agent.protocol`` for request and
response parsing across run-management and working-environment endpoints. It
intentionally does not retry non-idempotent ``POST`` requests such as
``/runs``. SSE streams are the only operation with reconnect logic: transient
stream, connect, or read failures, stream timeouts, and HTTP 5xx stream
responses reconnect with the latest observed event id, while HTTP 4xx
responses, DTO validation failures, and malformed SSE frames fail immediately.
"""

from __future__ import annotations

import asyncio
import inspect
from hashlib import sha256
import json
import time
from collections.abc import AsyncGenerator, Callable, Generator, Iterator
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import AbstractContextManager, ExitStack, aclosing, closing, contextmanager
from contextvars import copy_context
from io import IncrementalNewlineDecoder
from json import JSONDecodeError
from threading import Lock
from types import TracebackType
from typing import Any, Self, TypeVar, cast, override
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError
from pydantic_ai.messages import FunctionToolResultEvent

from dify_agent.protocol import (
    CancelRunRequest,
    CancelRunResponse,
    BindingFileDownloadRequest,
    BindingFileDownloadResponse,
    BindingFileListRequest,
    BindingFileListResponse,
    BindingFileReadRequest,
    BindingFileReadResponse,
    CreateRunRequest,
    CreateRunResponse,
    CreateExecutionBindingRequest,
    CreateExecutionBindingResponse,
    CreateHomeSnapshotFromBindingRequest,
    DeleteHomeSnapshotRequest,
    DestroyExecutionBindingRequest,
    HomeSnapshotResponse,
    RUN_EVENT_ADAPTER,
    RunCancelledEvent,
    RunEvent,
    RunEventsResponse,
    RunStatusResponse,
)

_ResponseModelT = TypeVar("_ResponseModelT", bound=BaseModel)
_TERMINAL_EVENT_TYPES = {"run_succeeded", "run_failed", "run_cancelled"}
_TERMINAL_RUN_STATUSES = {"succeeded", "failed", "cancelled"}
_EOF_HANDOFF_GRACE_SECONDS = 0.05
_function_tool_result_payload_key_cache: str | None = None


class DifyAgentClientError(RuntimeError):
    """Base class for errors raised by the Dify Agent Python client."""


class DifyAgentHTTPError(DifyAgentClientError):
    """Raised for HTTP 4xx/5xx responses not covered by a narrower subclass."""

    status_code: int
    detail: object

    def __init__(self, status_code: int, detail: object) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"Dify Agent HTTP {status_code}: {detail}")


class DifyAgentNotFoundError(DifyAgentHTTPError):
    """Raised when the server returns ``404`` for a requested Dify Agent resource."""


class DifyAgentValidationError(DifyAgentHTTPError):
    """Raised for local input validation, invalid DTO responses, or HTTP ``422``."""

    def __init__(self, detail: object, *, status_code: int = 422) -> None:
        super().__init__(status_code=status_code, detail=detail)


class DifyAgentTimeoutError(DifyAgentClientError):
    """Raised when an HTTPX timeout occurs outside successful SSE reconnects."""


class DifyAgentStreamError(DifyAgentClientError):
    """Raised for malformed SSE frames or exhausted SSE reconnect attempts."""


class _ReconnectableStreamError(Exception):
    """Internal wrapper for stream failures that may be retried by the caller."""

    error: DifyAgentClientError

    def __init__(self, error: DifyAgentClientError) -> None:
        self.error = error
        super().__init__(str(error))


class _SSELineDecoder:
    """Normalize only CR, LF and CRLF; join an unfinished line once, never on each read."""

    def __init__(self) -> None:
        self._newlines = IncrementalNewlineDecoder(None, translate=True)
        self._fragments: list[str] = []

    def decode(self, text: str) -> list[str]:
        lines = self._newlines.decode(text).split("\n")
        tail = lines.pop()
        if lines and self._fragments:
            self._fragments.append(lines[0])
            lines[0] = self._finish_line()
        if tail:
            self._fragments.append(tail)
        return lines

    def flush(self) -> list[str]:
        # A trailing CR can terminate an empty line even when there are no fragments.
        final_newline = self._newlines.decode("", final=True)
        return [self._finish_line()] if final_newline or self._fragments else []

    def _finish_line(self) -> str:
        line = "".join(self._fragments)
        self._fragments.clear()
        return line


class _SSEDecoder:
    """Incrementally decode SSE lines into typed run events.

    The decoder keeps only the fields for the current frame. Comments are ignored,
    ``data`` fields are joined with newlines as required by the SSE specification,
    and payload JSON is validated by ``RUN_EVENT_ADAPTER``. The frame ``id`` is
    copied into the decoded event only when the JSON payload omits ``event.id``.
    """

    _event_id: str | None
    _event_type: str | None
    _data_lines: list[str]

    def __init__(self) -> None:
        self._event_id = None
        self._event_type = None
        self._data_lines = []

    def feed_line(self, raw_line: str) -> RunEvent | None:
        """Consume one SSE line and return an event when a frame completes.

        Empty lines dispatch the current frame. Comment-only frames and frames
        without ``data`` are ignored so server heartbeats do not surface to users.
        Malformed event payloads raise ``DifyAgentStreamError`` and must not be
        retried because replaying would repeat the same invalid frame.
        """
        line = raw_line.rstrip("\r")
        if line == "":
            return self._dispatch()
        if line.startswith(":"):
            return None

        field, separator, value = line.partition(":")
        if separator and value.startswith(" "):
            value = value[1:]
        if field == "id":
            self._event_id = value
        elif field == "event":
            self._event_type = value
        elif field == "data":
            self._data_lines.append(value)
        return None

    def _dispatch(self) -> RunEvent | None:
        """Validate and return the current frame, then clear decoder state."""
        if not self._data_lines:
            self._reset()
            return None

        frame_id = self._event_id
        frame_event_type = self._event_type
        data = "\n".join(self._data_lines)
        self._reset()

        try:
            payload = _normalize_run_event_payload_for_local_pydantic_ai(json.loads(data))
            event = RUN_EVENT_ADAPTER.validate_python(payload)
        except (JSONDecodeError, ValidationError) as exc:
            raise DifyAgentStreamError("malformed SSE data frame") from exc
        if frame_event_type is not None and frame_event_type != event.type:
            raise DifyAgentStreamError(
                f"SSE event field {frame_event_type!r} does not match payload type {event.type!r}"
            )
        if frame_id is not None and event.id is None:
            return event.model_copy(update={"id": frame_id})
        return event

    def _reset(self) -> None:
        """Clear the current frame without changing decoder configuration."""
        self._event_id = None
        self._event_type = None
        self._data_lines = []


def _function_tool_result_payload_key() -> str:
    """Return the local pydantic-ai wire key for function tool results.

    ``pydantic-ai`` renamed the field from ``part`` to ``result`` across
    versions. Dify Agent server and API may temporarily run different versions
    during local development or rolling deploys, so the client normalizes the
    remote frame into the local schema before Pydantic validation.
    """
    global _function_tool_result_payload_key_cache
    if _function_tool_result_payload_key_cache is not None:
        return _function_tool_result_payload_key_cache

    parameters = list(inspect.signature(FunctionToolResultEvent).parameters)
    _function_tool_result_payload_key_cache = "part" if parameters and parameters[0] == "part" else "result"
    return _function_tool_result_payload_key_cache


def _normalize_run_event_payload_for_local_pydantic_ai(payload: Any) -> Any:
    """Normalize known pydantic-ai event field renames in one SSE frame."""
    if not isinstance(payload, dict) or payload.get("type") != "pydantic_ai_event":
        return payload

    data = payload.get("data")
    if not isinstance(data, dict) or data.get("event_kind") != "function_tool_result":
        return payload

    target_key = _function_tool_result_payload_key()
    source_key = "result" if target_key == "part" else "part"
    if target_key not in data and source_key in data:
        normalized_payload = dict(payload)
        normalized_data = dict(data)
        normalized_data[target_key] = normalized_data.pop(source_key)
        normalized_payload["data"] = normalized_data
        return normalized_payload

    return payload


class Client:
    """Unified synchronous and asynchronous client for the Dify Agent HTTP API.

    The instance is intentionally small and stateful: it stores base URL, default
    headers, timeout settings, optional external HTTPX clients, and lazy-owned
    clients for whichever sync/async side is used. It is the shared transport
    boundary for both run-management endpoints (create/status/events/cancel) and
    Binding-file endpoints (list/read/download). External clients are never closed
    by this wrapper. Owned sync clients close via ``close_sync`` or the sync
    context manager; owned async clients close via ``aclose`` or the async
    context manager.
    """

    _base_url: str
    _timeout: float | httpx.Timeout
    _stream_timeout: float | httpx.Timeout | None
    _binding_file_download_timeout: float | httpx.Timeout
    _headers: dict[str, str]
    _sync_client_lock: Lock
    _sync_http_client: httpx.Client | None
    _async_http_client: httpx.AsyncClient | None
    _owns_sync_http_client: bool
    _owns_async_http_client: bool
    _sync_closed: bool
    _async_closed: bool

    def __init__(
        self,
        *,
        base_url: str,
        timeout: float | httpx.Timeout = 30.0,
        stream_timeout: float | httpx.Timeout | None = 30.0,
        binding_file_download_timeout: float | httpx.Timeout = 240.0,
        headers: dict[str, str] | None = None,
        sync_http_client: httpx.Client | None = None,
        async_http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._stream_timeout = stream_timeout
        self._binding_file_download_timeout = binding_file_download_timeout
        self._headers = dict(headers or {})
        self._sync_client_lock = Lock()
        self._sync_http_client = sync_http_client
        self._async_http_client = async_http_client
        self._owns_sync_http_client = sync_http_client is None
        self._owns_async_http_client = async_http_client is None
        self._sync_closed = False
        self._async_closed = False

    def __enter__(self) -> Self:
        """Enter a sync context and return this client without opening the network."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the owned sync HTTP client when leaving a sync context."""
        del exc_type, exc_value, traceback
        self.close_sync()

    async def __aenter__(self) -> Self:
        """Enter an async context and return this client without opening the network."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close owned async resources when leaving an async context."""
        del exc_type, exc_value, traceback
        await self.aclose()

    def close_sync(self) -> None:
        """Close the owned synchronous HTTPX client if it was created."""
        with self._sync_client_lock:
            if self._sync_closed:
                return
            self._sync_closed = True
            client = self._sync_http_client
        if self._owns_sync_http_client and client is not None:
            client.close()

    async def aclose(self) -> None:
        """Close owned asynchronous resources and any owned sync client already opened."""
        if not self._async_closed:
            if self._owns_async_http_client and self._async_http_client is not None:
                await self._async_http_client.aclose()
            self._async_closed = True
        if self._owns_sync_http_client and self._sync_http_client is not None:
            self.close_sync()

    async def create_run(self, request: CreateRunRequest) -> CreateRunResponse:
        """Create one run and return its accepted status response.

        ``request`` must already be a public ``CreateRunRequest`` DTO. This
        method performs exactly one ``POST /runs`` attempt and maps HTTPX
        timeouts to ``DifyAgentTimeoutError``.
        """
        request_model = _validate_create_run_request(request)
        try:
            response = await self._get_async_http_client().post(
                self._url("/runs"),
                content=request_model.model_dump_json(),
                headers=self._merged_headers({"Content-Type": "application/json"}),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("create_run timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"create_run request failed: {exc}") from exc
        return _parse_model_response(response, CreateRunResponse)

    def create_run_sync(self, request: CreateRunRequest) -> CreateRunResponse:
        """Synchronous variant of ``create_run`` with the same no-retry contract."""
        request_model = _validate_create_run_request(request)
        try:
            response = self._get_sync_http_client().post(
                self._url("/runs"),
                content=request_model.model_dump_json(),
                headers=self._merged_headers({"Content-Type": "application/json"}),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("create_run_sync timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"create_run_sync request failed: {exc}") from exc
        return _parse_model_response(response, CreateRunResponse)

    async def cancel_run(self, run_id: str, request: CancelRunRequest | None = None) -> CancelRunResponse:
        """Request explicit cancellation for ``run_id``.

        Acceptance atomically persists cancellation intent. The process executing
        the run publishes ``run_cancelled`` after runner cleanup completes.
        """
        request_model = request or CancelRunRequest()
        try:
            response = await self._get_async_http_client().post(
                self._url(f"/runs/{quote(run_id, safe='')}/cancel"),
                content=request_model.model_dump_json(),
                headers=self._merged_headers({"Content-Type": "application/json"}),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("cancel_run timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"cancel_run request failed: {exc}") from exc
        return _parse_model_response(response, CancelRunResponse)

    def cancel_run_sync(self, run_id: str, request: CancelRunRequest | None = None) -> CancelRunResponse:
        """Synchronous variant of ``cancel_run``."""
        request_model = request or CancelRunRequest()
        try:
            response = self._get_sync_http_client().post(
                self._url(f"/runs/{quote(run_id, safe='')}/cancel"),
                content=request_model.model_dump_json(),
                headers=self._merged_headers({"Content-Type": "application/json"}),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("cancel_run_sync timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"cancel_run_sync request failed: {exc}") from exc
        return _parse_model_response(response, CancelRunResponse)

    async def cancel_run_and_wait(
        self,
        run_id: str,
        request: CancelRunRequest | None = None,
        *,
        after: str | None = None,
    ) -> RunCancelledEvent:
        """Request cancellation and wait for its public terminal event.

        Close the event iterator on return, errors, and task cancellation.
        """
        _ = await self.cancel_run(run_id, request)
        resume_after = after
        if after is not None and (await self.get_run(run_id)).status == "cancelled":
            resume_after = None
        async with aclosing(self.stream_events(run_id, after=resume_after)) as events:
            async for event in events:
                if isinstance(event, RunCancelledEvent):
                    return event
                if event.type in _TERMINAL_EVENT_TYPES:
                    raise DifyAgentClientError(f"run {run_id!r} finished with {event.type!r} before cancellation")
        raise DifyAgentStreamError(f"run {run_id!r} stream ended before run_cancelled")

    def cancel_run_and_wait_sync(
        self,
        run_id: str,
        request: CancelRunRequest | None = None,
        *,
        after: str | None = None,
    ) -> RunCancelledEvent:
        """Synchronous variant of ``cancel_run_and_wait``."""
        _ = self.cancel_run_sync(run_id, request)
        resume_after = after
        if after is not None and self.get_run_sync(run_id).status == "cancelled":
            resume_after = None
        with closing(self.stream_events_sync(run_id, after=resume_after)) as events:
            for event in events:
                if isinstance(event, RunCancelledEvent):
                    return event
                if event.type in _TERMINAL_EVENT_TYPES:
                    raise DifyAgentClientError(f"run {run_id!r} finished with {event.type!r} before cancellation")
        raise DifyAgentStreamError(f"run {run_id!r} stream ended before run_cancelled")

    async def get_run(self, run_id: str) -> RunStatusResponse:
        """Return the current status for ``run_id`` or raise a mapped client error."""
        try:
            response = await self._get_async_http_client().get(
                self._url(f"/runs/{quote(run_id, safe='')}"),
                headers=self._merged_headers(),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("get_run timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"get_run request failed: {exc}") from exc
        return _parse_model_response(response, RunStatusResponse)

    def get_run_sync(self, run_id: str) -> RunStatusResponse:
        """Synchronous variant of ``get_run``."""
        try:
            response = self._get_sync_http_client().get(
                self._url(f"/runs/{quote(run_id, safe='')}"),
                headers=self._merged_headers(),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("get_run_sync timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"get_run_sync request failed: {exc}") from exc
        return _parse_model_response(response, RunStatusResponse)

    def get_run_admission_sync(self, idempotency_key: str) -> CreateRunResponse:
        """Read an existing admission after disconnecting without repeating create."""
        key_digest = sha256(idempotency_key.encode()).hexdigest()
        try:
            response = self._get_sync_http_client().get(
                self._url(f"/runs/admissions/{key_digest}"),
                headers=self._merged_headers(),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("get_run_admission_sync timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError("get_run_admission_sync request failed") from exc
        return _parse_model_response(response, CreateRunResponse)

    async def get_events(self, run_id: str, *, after: str = "0-0", limit: int = 100) -> RunEventsResponse:
        """Return one cursor-paginated page of events for ``run_id``."""
        try:
            response = await self._get_async_http_client().get(
                self._url(f"/runs/{quote(run_id, safe='')}/events"),
                params={"after": after, "limit": str(limit)},
                headers=self._merged_headers(),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("get_events timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"get_events request failed: {exc}") from exc
        return _parse_model_response(response, RunEventsResponse)

    def get_events_sync(self, run_id: str, *, after: str = "0-0", limit: int = 100) -> RunEventsResponse:
        """Synchronous variant of ``get_events``."""
        try:
            response = self._get_sync_http_client().get(
                self._url(f"/runs/{quote(run_id, safe='')}/events"),
                params={"after": after, "limit": str(limit)},
                headers=self._merged_headers(),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("get_events_sync timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"get_events_sync request failed: {exc}") from exc
        return _parse_model_response(response, RunEventsResponse)

    async def list_binding_files(self, backend_binding_ref: str, path: str) -> BindingFileListResponse:
        request_model = BindingFileListRequest(backend_binding_ref=backend_binding_ref, path=path)
        response = await self._post_async_json("list_binding_files", "/execution-bindings/files/list", request_model)
        return _parse_model_response(response, BindingFileListResponse)

    def list_binding_files_sync(self, backend_binding_ref: str, path: str) -> BindingFileListResponse:
        request_model = BindingFileListRequest(backend_binding_ref=backend_binding_ref, path=path)
        response = self._post_sync_json("list_binding_files_sync", "/execution-bindings/files/list", request_model)
        return _parse_model_response(response, BindingFileListResponse)

    async def read_binding_file(
        self,
        backend_binding_ref: str,
        path: str,
        max_bytes: int = 262144,
    ) -> BindingFileReadResponse:
        request_model = BindingFileReadRequest(backend_binding_ref=backend_binding_ref, path=path, max_bytes=max_bytes)
        response = await self._post_async_json("read_binding_file", "/execution-bindings/files/read", request_model)
        return _parse_model_response(response, BindingFileReadResponse)

    def read_binding_file_sync(
        self,
        backend_binding_ref: str,
        path: str,
        max_bytes: int = 262144,
    ) -> BindingFileReadResponse:
        request_model = BindingFileReadRequest(backend_binding_ref=backend_binding_ref, path=path, max_bytes=max_bytes)
        response = self._post_sync_json("read_binding_file_sync", "/execution-bindings/files/read", request_model)
        return _parse_model_response(response, BindingFileReadResponse)

    async def download_binding_file(self, request: BindingFileDownloadRequest) -> BindingFileDownloadResponse:
        response = await self._post_async_json(
            "download_binding_file",
            "/execution-bindings/files/download",
            request,
            timeout=self._binding_file_download_timeout,
        )
        return _parse_model_response(response, BindingFileDownloadResponse)

    def download_binding_file_sync(self, request: BindingFileDownloadRequest) -> BindingFileDownloadResponse:
        response = self._post_sync_json(
            "download_binding_file_sync",
            "/execution-bindings/files/download",
            request,
            timeout=self._binding_file_download_timeout,
        )
        return _parse_model_response(response, BindingFileDownloadResponse)

    async def create_execution_binding(self, request: CreateExecutionBindingRequest) -> CreateExecutionBindingResponse:
        response = await self._post_async_json("create_execution_binding", "/execution-bindings", request)
        return _parse_model_response(response, CreateExecutionBindingResponse)

    def create_execution_binding_sync(self, request: CreateExecutionBindingRequest) -> CreateExecutionBindingResponse:
        response = self._post_sync_json("create_execution_binding_sync", "/execution-bindings", request)
        return _parse_model_response(response, CreateExecutionBindingResponse)

    async def destroy_execution_binding(self, request: DestroyExecutionBindingRequest) -> None:
        response = await self._post_async_json("destroy_execution_binding", "/execution-bindings/destroy", request)
        _raise_for_status(response)

    def destroy_execution_binding_sync(self, request: DestroyExecutionBindingRequest) -> None:
        response = self._post_sync_json("destroy_execution_binding_sync", "/execution-bindings/destroy", request)
        _raise_for_status(response)

    async def create_home_snapshot_from_binding(
        self,
        request: CreateHomeSnapshotFromBindingRequest,
    ) -> HomeSnapshotResponse:
        """Checkpoint Home from the exact Execution Binding identified by the request."""
        response = await self._post_async_json(
            "create_home_snapshot_from_binding",
            "/home-snapshots/from-binding",
            request,
        )
        return _parse_model_response(response, HomeSnapshotResponse)

    def create_home_snapshot_from_binding_sync(
        self,
        request: CreateHomeSnapshotFromBindingRequest,
    ) -> HomeSnapshotResponse:
        """Synchronous variant of ``create_home_snapshot_from_binding``."""
        response = self._post_sync_json(
            "create_home_snapshot_from_binding_sync",
            "/home-snapshots/from-binding",
            request,
        )
        return _parse_model_response(response, HomeSnapshotResponse)

    async def delete_home_snapshot(self, snapshot_ref: str) -> None:
        """Idempotently delete one backend Home Snapshot."""
        try:
            response = await self._get_async_http_client().post(
                self._url("/home-snapshots/delete"),
                content=DeleteHomeSnapshotRequest(snapshot_ref=snapshot_ref).model_dump_json(),
                headers=self._merged_headers({"Content-Type": "application/json"}),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("delete_home_snapshot timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"delete_home_snapshot request failed: {exc}") from exc
        _raise_for_status(response)

    def delete_home_snapshot_sync(self, snapshot_ref: str) -> None:
        """Synchronous variant of ``delete_home_snapshot``."""
        try:
            response = self._get_sync_http_client().post(
                self._url("/home-snapshots/delete"),
                content=DeleteHomeSnapshotRequest(snapshot_ref=snapshot_ref).model_dump_json(),
                headers=self._merged_headers({"Content-Type": "application/json"}),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError("delete_home_snapshot_sync timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"delete_home_snapshot_sync request failed: {exc}") from exc
        _raise_for_status(response)

    async def stream_events(
        self,
        run_id: str,
        *,
        after: str | None = None,
        reconnect: bool = True,
        max_reconnects: int | None = 3,
        reconnect_delay_seconds: float = 1.0,
        until_terminal: bool = True,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> AsyncGenerator[RunEvent]:
        """Yield typed events from SSE with cursor-based reconnect.

        The initial cursor is ``after`` or ``"0-0"``. After every yielded event
        with an id, reconnects resume from that id using the ``after`` query
        parameter. HTTP 5xx stream responses are retried, but HTTP 4xx responses,
        DTO validation failures, and malformed SSE frames are not retried.
        ``max_reconnects`` limits consecutive reconnects that deliver no event; the
        count resets whenever an event arrives, so a run that keeps progressing is
        not failed by periodic disconnects (for example proxy connection limits). By
        default, ``until_terminal=True`` closes the response before yielding a
        succeeded, failed, or cancelled terminal event and ends iteration immediately
        after that event. With
        ``until_terminal=False``, iteration may consume the remainder of the current
        response, but after observing a terminal event it will not reconnect when that
        response ends normally or raises a reconnectable transport error.

        ``timeout_seconds`` bounds the entire stream, including connection setup,
        idle reads and reconnects. ``should_stop`` is checked before connecting,
        before reconnect sleeps, on each chunk and before yielding each event.
        Either condition stops iteration without reconnecting and raises
        ``DifyAgentTimeoutError`` or ``DifyAgentStreamError``, respectively.

        If you stop consuming early, close the returned async generator with
        ``await events.aclose()`` or ``contextlib.aclosing`` to release the active
        response promptly without reconnecting. HTTPX errors during caller-driven
        cleanup raise ``DifyAgentTimeoutError`` or ``DifyAgentStreamError``.
        """
        _validate_stream_options(max_reconnects, reconnect_delay_seconds, timeout_seconds)
        cursor = after or "0-0"
        reconnect_attempts = 0
        terminal_event_seen = False
        deadline = time.monotonic() + timeout_seconds if timeout_seconds is not None else None
        while True:
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
            terminal_event: RunEvent | None = None
            try:
                async with aclosing(
                    self._stream_events_once(run_id, after=cursor, deadline=deadline, should_stop=should_stop)
                ) as connection:
                    while (event := await _next_stream_event(connection, run_id, deadline)) is not None:
                        if event.id is not None:
                            cursor = event.id
                        # The budget bounds consecutive failed connections; a delivered event proves the
                        # stream is resuming from its cursor, so a long run may outlive many disconnects.
                        reconnect_attempts = 0
                        if event.type in _TERMINAL_EVENT_TYPES:
                            terminal_event_seen = True
                            if until_terminal:
                                # Leave aclosing(connection) before yielding so the HTTPX response is already closed.
                                terminal_event = event
                                break
                        yield event
            except _ReconnectableStreamError as exc:
                if not terminal_event_seen:
                    if not reconnect:
                        raise exc.error from exc
                    reconnect_attempts = _next_reconnect_attempt(
                        reconnect_attempts,
                        max_reconnects=max_reconnects,
                        error=exc.error,
                    )
                    _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                    await _sleep_async(_bounded_sleep_seconds(reconnect_delay_seconds, deadline))
                    continue
            except (DifyAgentTimeoutError, DifyAgentStreamError):
                # A captured terminal event takes precedence over response cleanup errors.
                if terminal_event is None:
                    raise
            if terminal_event is not None:
                yield terminal_event
            if terminal_event_seen:
                return
            if not reconnect:
                return
            reconnect_attempts = _next_reconnect_attempt(
                reconnect_attempts,
                max_reconnects=max_reconnects,
                error=DifyAgentStreamError("SSE stream ended before a terminal event"),
            )
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
            await _sleep_async(_bounded_sleep_seconds(reconnect_delay_seconds, deadline))

    def stream_events_sync(
        self,
        run_id: str,
        *,
        after: str | None = None,
        reconnect: bool = True,
        max_reconnects: int | None = 3,
        reconnect_delay_seconds: float = 1.0,
        until_terminal: bool = True,
        timeout_seconds: float | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> Generator[RunEvent]:
        """Synchronous variant of ``stream_events`` with the same reconnect and stop rules.

        With a total timeout, a worker handles blocking HTTP reads. If the
        deadline expires during a read, the worker closes the response once
        that read returns, without delaying the caller.

        By default, ``until_terminal=True`` closes the response before yielding a
        terminal event, and a captured terminal event takes precedence over response
        cleanup errors. If you stop consuming early, close the returned generator
        with ``events.close()`` or ``contextlib.closing`` to release the active
        response promptly without reconnecting; HTTPX errors during caller-driven
        cleanup raise ``DifyAgentTimeoutError`` or ``DifyAgentStreamError``.
        """
        _validate_stream_options(max_reconnects, reconnect_delay_seconds, timeout_seconds)
        cursor = after or "0-0"
        reconnect_attempts = 0
        terminal_event_seen = False
        deadline = time.monotonic() + timeout_seconds if timeout_seconds is not None else None
        while True:
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
            terminal_event: RunEvent | None = None
            try:
                with closing(
                    self._stream_events_once_sync(run_id, after=cursor, deadline=deadline, should_stop=should_stop)
                ) as connection:
                    for event in connection:
                        if event.id is not None:
                            cursor = event.id
                        # The budget bounds consecutive failed connections; a delivered event proves the
                        # stream is resuming from its cursor, so a long run may outlive many disconnects.
                        reconnect_attempts = 0
                        if event.type in _TERMINAL_EVENT_TYPES:
                            terminal_event_seen = True
                            if until_terminal:
                                # Leave closing(connection) before yielding so the HTTPX response is already closed.
                                terminal_event = event
                                break
                        yield event
            except _ReconnectableStreamError as exc:
                if not terminal_event_seen:
                    if not reconnect:
                        raise exc.error from exc
                    reconnect_attempts = _next_reconnect_attempt(
                        reconnect_attempts,
                        max_reconnects=max_reconnects,
                        error=exc.error,
                    )
                    _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                    _sleep_sync(_bounded_sleep_seconds(reconnect_delay_seconds, deadline))
                    continue
            except (DifyAgentTimeoutError, DifyAgentStreamError):
                # A captured terminal event takes precedence over response cleanup errors.
                if terminal_event is None:
                    raise
            if terminal_event is not None:
                yield terminal_event
            if terminal_event_seen:
                return
            if not reconnect:
                return
            reconnect_attempts = _next_reconnect_attempt(
                reconnect_attempts,
                max_reconnects=max_reconnects,
                error=DifyAgentStreamError("SSE stream ended before a terminal event"),
            )
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
            _sleep_sync(_bounded_sleep_seconds(reconnect_delay_seconds, deadline))

    async def wait_run(
        self,
        run_id: str,
        *,
        poll_interval_seconds: float = 1.0,
        timeout_seconds: float | None = None,
    ) -> RunStatusResponse:
        """Check the current status, then poll for a terminal status until the deadline."""
        _validate_wait_options(poll_interval_seconds, timeout_seconds)
        deadline = time.monotonic() + timeout_seconds if timeout_seconds is not None else None
        while True:
            status = await self.get_run(run_id)
            if status.status in _TERMINAL_RUN_STATUSES:
                return status
            sleep_for = _next_sleep_seconds(poll_interval_seconds, deadline)
            if sleep_for is None:
                break
            await _sleep_async(sleep_for)
            if deadline is not None and time.monotonic() >= deadline:
                break
        raise DifyAgentTimeoutError(f"run {run_id!r} did not finish before timeout")

    def wait_run_sync(
        self,
        run_id: str,
        *,
        poll_interval_seconds: float = 1.0,
        timeout_seconds: float | None = None,
    ) -> RunStatusResponse:
        """Synchronous variant of ``wait_run``."""
        _validate_wait_options(poll_interval_seconds, timeout_seconds)
        deadline = time.monotonic() + timeout_seconds if timeout_seconds is not None else None
        while True:
            status = self.get_run_sync(run_id)
            if status.status in _TERMINAL_RUN_STATUSES:
                return status
            sleep_for = _next_sleep_seconds(poll_interval_seconds, deadline)
            if sleep_for is None:
                break
            _sleep_sync(sleep_for)
            if deadline is not None and time.monotonic() >= deadline:
                break
        raise DifyAgentTimeoutError(f"run {run_id!r} did not finish before timeout")

    async def _stream_events_once(
        self,
        run_id: str,
        *,
        after: str,
        deadline: float | None,
        should_stop: Callable[[], bool] | None,
    ) -> AsyncGenerator[RunEvent]:
        """Open one SSE connection and yield events until it ends or fails.

        When ``deadline`` is set, the caller enforces it across connection
        setup, HTTP error-body reads, and idle reads via ``_next_stream_event``.
        Stop conditions are also checked per chunk (for comment/heartbeat chunks
        that emit no events) and immediately before each decoded or flushed
        yield. Caller interruption and already-raised stop/stream errors must
        not make response cleanup failures reconnectable, and already-raised
        stop/stream errors take precedence over response cleanup failures.
        """
        caller_interrupted = False
        stop_error: DifyAgentStreamError | DifyAgentTimeoutError | None = None
        try:
            async with self._get_async_http_client().stream(
                "GET",
                self._url(f"/runs/{quote(run_id, safe='')}/events/sse"),
                params={"after": after},
                headers=self._merged_headers(),
                timeout=self._stream_timeout,
            ) as response:
                try:
                    if response.status_code >= 400:
                        _ = await response.aread()
                    _raise_for_stream_status(response)
                    decoder = _SSEDecoder()
                    line_decoder = _SSELineDecoder()
                    async for text in response.aiter_text():
                        # Check per chunk so comment/heartbeat chunks still observe cancellation and deadlines.
                        _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                        for line in line_decoder.decode(text):
                            event = decoder.feed_line(line)
                            if event is not None:
                                # Re-check immediately before yielding so buffered events stop promptly.
                                _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                                yield event
                    for line in line_decoder.flush():
                        event = decoder.feed_line(line)
                        if event is not None:
                            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                            yield event
                except (GeneratorExit, asyncio.CancelledError):
                    caller_interrupted = True
                    raise
                except (DifyAgentStreamError, DifyAgentTimeoutError) as exc:
                    stop_error = exc
                    raise
        except DifyAgentHTTPError:
            raise
        except (DifyAgentStreamError, DifyAgentTimeoutError):
            raise
        except httpx.TimeoutException as exc:
            if stop_error is not None:
                raise stop_error from stop_error.__cause__
            timeout_error = DifyAgentTimeoutError("SSE stream timed out")
            if caller_interrupted:
                raise timeout_error from exc
            # Once the total deadline has elapsed, the total timeout takes precedence over reconnecting.
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=None)
            raise _ReconnectableStreamError(timeout_error) from exc
        except (httpx.TransportError, httpx.StreamError) as exc:
            if stop_error is not None:
                raise stop_error from stop_error.__cause__
            stream_error = DifyAgentStreamError(f"SSE stream failed: {exc}")
            if caller_interrupted:
                raise stream_error from exc
            raise _ReconnectableStreamError(stream_error) from exc

    @contextmanager
    def _stream_text_sync(self, run_id: str, after: str, deadline: float | None) -> Generator[Iterator[str]]:
        """Open one sync SSE response and yield its decoded text chunk iterator.

        Entered directly on the caller thread when ``deadline`` is ``None`` and
        hosted on a worker inside ``_timed_stream_text`` when ``deadline`` is
        set. With a deadline, all four HTTPX timeout limits are capped to the
        remaining budget and HTTP ``>= 400`` error bodies are wrapped in
        ``_TimedErrorStream``. Error-body reading enforces the same
        ``stop_error`` and ``caller_interrupted`` precedence over response close
        failures as event streaming.
        """
        client = self._get_sync_http_client()
        timeout = self._stream_timeout
        if deadline is not None:
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=None)
            # Bound the worker's network waits even when stream_timeout is disabled.
            remaining = max(0.0, deadline - time.monotonic())
            limits = httpx.Timeout(timeout).as_dict()
            timeout = httpx.Timeout(
                **{key: remaining if value is None else min(value, remaining) for key, value in limits.items()}
            )
        caller_interrupted = False
        stop_error: DifyAgentStreamError | DifyAgentTimeoutError | None = None
        try:
            with client.stream(
                "GET",
                self._url(f"/runs/{quote(run_id, safe='')}/events/sse"),
                params={"after": after},
                headers=self._merged_headers(),
                timeout=timeout,
            ) as response:
                try:
                    if response.status_code >= 400:
                        if deadline is not None:
                            response.stream = _TimedErrorStream(
                                cast(httpx.SyncByteStream, response.stream), run_id, deadline
                            )
                        _ = response.read()
                    _raise_for_stream_status(response)
                except (GeneratorExit, KeyboardInterrupt):
                    caller_interrupted = True
                    raise
                except (DifyAgentStreamError, DifyAgentTimeoutError) as exc:
                    stop_error = exc
                    raise
                yield response.iter_text()
        except httpx.TimeoutException as exc:
            if stop_error is not None:
                raise stop_error from stop_error.__cause__
            if caller_interrupted:
                raise DifyAgentTimeoutError("SSE stream timed out") from exc
            raise
        except (httpx.TransportError, httpx.StreamError) as exc:
            if stop_error is not None:
                raise stop_error from stop_error.__cause__
            if caller_interrupted:
                raise DifyAgentStreamError(f"SSE stream failed: {exc}") from exc
            raise

    def _stream_events_once_sync(
        self,
        run_id: str,
        *,
        after: str,
        deadline: float | None,
        should_stop: Callable[[], bool] | None,
    ) -> Generator[RunEvent]:
        """Open one synchronous SSE connection and yield events until it ends or fails.

        When ``deadline`` is set, ``_timed_stream_text`` and
        ``_stream_text_sync`` enforce it across connection setup, HTTP
        error-body reads, and idle reads. Stop conditions are also checked per
        chunk (for comment/heartbeat chunks that emit no events) and immediately
        before each decoded or flushed yield. Caller interruption and
        already-raised stop/stream errors must not make response cleanup
        failures reconnectable, and already-raised stop/stream errors take
        precedence over response cleanup failures.
        """
        caller_interrupted = False
        stop_error: DifyAgentStreamError | DifyAgentTimeoutError | None = None
        try:
            stream = self._stream_text_sync(run_id, after, deadline)
            if deadline is not None:
                stream = _timed_stream_text(stream, run_id, deadline)
            with stream as chunks:
                try:
                    decoder = _SSEDecoder()
                    line_decoder = _SSELineDecoder()
                    for text in chunks:
                        # Check per chunk so comment/heartbeat chunks still observe cancellation and deadlines.
                        _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                        for line in line_decoder.decode(text):
                            event = decoder.feed_line(line)
                            if event is not None:
                                # Re-check immediately before yielding so buffered events stop promptly.
                                _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                                yield event
                    for line in line_decoder.flush():
                        event = decoder.feed_line(line)
                        if event is not None:
                            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                            yield event
                except (GeneratorExit, KeyboardInterrupt):
                    caller_interrupted = True
                    raise
                except (DifyAgentStreamError, DifyAgentTimeoutError) as exc:
                    stop_error = exc
                    raise
        except DifyAgentHTTPError:
            raise
        except (DifyAgentStreamError, DifyAgentTimeoutError):
            raise
        except httpx.TimeoutException as exc:
            if stop_error is not None:
                raise stop_error from stop_error.__cause__
            timeout_error = DifyAgentTimeoutError("SSE stream timed out")
            if caller_interrupted:
                raise timeout_error from exc
            # Once the total deadline has elapsed, the total timeout takes precedence over reconnecting.
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=None)
            raise _ReconnectableStreamError(timeout_error) from exc
        except (httpx.TransportError, httpx.StreamError) as exc:
            if stop_error is not None:
                raise stop_error from stop_error.__cause__
            stream_error = DifyAgentStreamError(f"SSE stream failed: {exc}")
            if caller_interrupted:
                raise stream_error from exc
            raise _ReconnectableStreamError(stream_error) from exc

    def _get_sync_http_client(self) -> httpx.Client:
        """Return an open sync HTTPX client, creating an owned one lazily."""
        with self._sync_client_lock:
            if self._sync_closed:
                raise DifyAgentClientError("sync client is closed")
            if self._sync_http_client is not None:
                return self._sync_http_client
        # Construction may outlive a timed read. Don't block close_sync on it.
        candidate = httpx.Client(timeout=self._timeout, headers=self._headers)
        discard = False
        with self._sync_client_lock:
            if self._sync_closed:
                discard = True
                client: httpx.Client | None = None
            elif self._sync_http_client is not None:
                discard = True
                client = self._sync_http_client
            else:
                self._sync_http_client = candidate
                client = candidate
        if discard:
            candidate.close()
        if client is None:
            raise DifyAgentClientError("sync client is closed")
        return client

    def _get_async_http_client(self) -> httpx.AsyncClient:
        """Return an open async HTTPX client, creating an owned one lazily."""
        if self._async_closed:
            raise DifyAgentClientError("async client is closed")
        if self._async_http_client is None:
            self._async_http_client = httpx.AsyncClient(timeout=self._timeout, headers=self._headers)
        return self._async_http_client

    def _url(self, path: str) -> str:
        """Build an absolute URL from the configured base and API path."""
        return f"{self._base_url}{path}"

    def _merged_headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        """Return per-request headers without mutating client defaults."""
        headers = dict(self._headers)
        if extra is not None:
            headers.update(extra)
        return headers

    async def _post_async_json(
        self,
        operation: str,
        path: str,
        request_model: BaseModel,
        *,
        timeout: float | httpx.Timeout | None = None,
    ) -> httpx.Response:
        try:
            return await self._get_async_http_client().post(
                self._url(path),
                content=request_model.model_dump_json(),
                headers=self._merged_headers({"Content-Type": "application/json"}),
                timeout=self._timeout if timeout is None else timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError(f"{operation} timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"{operation} request failed: {exc}") from exc

    def _post_sync_json(
        self,
        operation: str,
        path: str,
        request_model: BaseModel,
        *,
        timeout: float | httpx.Timeout | None = None,
    ) -> httpx.Response:
        try:
            return self._get_sync_http_client().post(
                self._url(path),
                content=request_model.model_dump_json(),
                headers=self._merged_headers({"Content-Type": "application/json"}),
                timeout=self._timeout if timeout is None else timeout,
            )
        except httpx.TimeoutException as exc:
            raise DifyAgentTimeoutError(f"{operation} timed out") from exc
        except httpx.RequestError as exc:
            raise DifyAgentClientError(f"{operation} request failed: {exc}") from exc


def _validate_create_run_request(request: CreateRunRequest) -> CreateRunRequest:
    """Reject raw payloads so create-run uses the public request DTO boundary."""
    if isinstance(request, CreateRunRequest):
        return request
    raise DifyAgentValidationError(detail="request must be a CreateRunRequest")


def _build_request_model[_RequestModelT: BaseModel](
    model_type: type[_RequestModelT], /, **payload: object
) -> _RequestModelT:
    """Validate one request DTO built from method parameters."""
    try:
        return model_type.model_validate(payload)
    except ValidationError as exc:
        raise DifyAgentValidationError(detail=exc.errors(include_url=False)) from exc


def _parse_model_response(response: httpx.Response, model_type: type[_ResponseModelT]) -> _ResponseModelT:
    """Map HTTP errors and parse a Pydantic response DTO."""
    _raise_for_status(response)
    try:
        return model_type.model_validate_json(response.content)
    except ValidationError as exc:
        raise DifyAgentValidationError(
            detail=exc.errors(include_url=False),
            status_code=response.status_code,
        ) from exc


def _raise_for_status(response: httpx.Response) -> None:
    """Raise the configured client exception for HTTP 4xx/5xx responses."""
    if response.status_code < 400:
        return
    detail = _extract_error_detail(response)
    if response.status_code == 404:
        raise DifyAgentNotFoundError(status_code=response.status_code, detail=detail)
    if response.status_code == 422:
        raise DifyAgentValidationError(status_code=response.status_code, detail=detail)
    raise DifyAgentHTTPError(status_code=response.status_code, detail=detail)


def _raise_for_stream_status(response: httpx.Response) -> None:
    """Raise terminal 4xx errors or wrap retryable SSE 5xx responses."""
    try:
        _raise_for_status(response)
    except DifyAgentHTTPError as exc:
        if response.status_code >= 500:
            raise _ReconnectableStreamError(
                DifyAgentStreamError(f"SSE stream HTTP {response.status_code}: {exc.detail}")
            ) from exc
        raise


def _extract_error_detail(response: httpx.Response) -> object:
    """Extract FastAPI's ``detail`` field when present, falling back to text."""
    try:
        payload = cast(object, response.json())
    except (ValueError, httpx.ResponseNotRead):
        return response.text or response.reason_phrase
    if isinstance(payload, dict) and "detail" in payload:
        return cast(object, payload["detail"])
    return cast(object, payload)


def _next_reconnect_attempt(
    reconnect_attempts: int,
    *,
    max_reconnects: int | None,
    error: DifyAgentClientError,
) -> int:
    """Increment reconnect attempts or raise when the configured budget is spent."""
    if max_reconnects is not None and reconnect_attempts >= max_reconnects:
        raise DifyAgentStreamError("SSE stream reconnect attempts exhausted") from error
    return reconnect_attempts + 1


def _validate_stream_options(
    max_reconnects: int | None,
    reconnect_delay_seconds: float,
    timeout_seconds: float | None,
) -> None:
    """Reject stream options that cannot produce deterministic reconnect behavior."""
    if max_reconnects is not None and max_reconnects < 0:
        raise DifyAgentValidationError(detail="max_reconnects must be non-negative")
    if reconnect_delay_seconds < 0:
        raise DifyAgentValidationError(detail="reconnect_delay_seconds must be non-negative")
    if timeout_seconds is not None and timeout_seconds < 0:
        raise DifyAgentValidationError(detail="timeout_seconds must be non-negative")


async def _next_stream_event(
    connection: AsyncGenerator[RunEvent], run_id: str, deadline: float | None
) -> RunEvent | None:
    """Advance one async SSE connection by a single event within ``deadline``.

    Each ``anext`` call enters its own ``asyncio.timeout`` scope so caller work
    between yields stays outside cancellation. This intentionally avoids
    raising before entering ``asyncio.timeout`` when ``deadline - time.monotonic() <= 0``
    so an already-drained stream at EOF can finish cleanly. If expiry cancels
    the generator and ``response.aclose()`` raises a mapped
    ``DifyAgentStreamError`` or ``DifyAgentTimeoutError``, ``timeout.expired()``
    normalizes it to the total deadline error while leaving external
    cancellation and non-expired errors intact.
    """
    if deadline is None:
        return await anext(connection, None)
    # Keep the caller's work between yields outside the cancellation scope.
    timeout = asyncio.timeout(deadline - time.monotonic())
    try:
        async with timeout:
            return await anext(connection, None)
    except (TimeoutError, DifyAgentStreamError, DifyAgentTimeoutError) as exc:
        if not timeout.expired():
            raise
        raise DifyAgentTimeoutError(f"SSE stream for run {run_id!r} exceeded its timeout") from exc


class _TimedErrorStream(httpx.SyncByteStream):
    """Stop HTTPX read() even if the server continuously sends error body bytes."""

    def __init__(self, stream: httpx.SyncByteStream, run_id: str, deadline: float) -> None:
        self.stream = stream
        self.run_id = run_id
        self.deadline = deadline

    @override
    def __iter__(self) -> Iterator[bytes]:
        for chunk in self.stream:
            _raise_if_stream_stopped(self.run_id, deadline=self.deadline, should_stop=None)
            yield chunk

    @override
    def close(self) -> None:
        self.stream.close()


@contextmanager
def _timed_stream_text(
    stream: AbstractContextManager[Iterator[str]], run_id: str, deadline: float
) -> Generator[Iterator[str]]:
    """Run a sync SSE text stream on a single worker thread bounded by ``deadline``.

    Entering ``stream`` is deferred until the first chunk is requested so
    connection setup, error-body reads, and reads stay demand-driven (no
    prefetching) and within ``deadline``. Worker calls execute under a copy of
    the caller's ``ContextVar`` context. After a chunk has been yielded,
    subsequent waits keep a monotonic floor of ``_EOF_HANDOFF_GRACE_SECONDS`` so
    an immediately available EOF can still finish cleanly; callers must still
    run ``_raise_if_stream_stopped`` on every yielded chunk so no new events are
    delivered past ``deadline``. On exit, idle cleanup runs synchronously and
    propagates close errors; if a read is still blocked, cleanup is queued
    behind it so the caller returns immediately.
    """
    resources = ExitStack()
    worker = ThreadPoolExecutor(max_workers=1)
    context = copy_context()
    pending: Future[str | None] | None = None

    def open_stream() -> Iterator[str]:
        yield from resources.enter_context(stream)

    def read_chunks() -> Iterator[str]:
        nonlocal pending
        chunks = open_stream()
        has_chunk = False
        while True:
            remaining = deadline - time.monotonic()
            pending = worker.submit(context.run, next, chunks, None)
            wait_timeout = max(remaining, _EOF_HANDOFF_GRACE_SECONDS) if has_chunk else max(0.0, remaining)
            if not wait([pending], timeout=wait_timeout).done:
                raise DifyAgentTimeoutError(f"SSE stream for run {run_id!r} exceeded its timeout")
            text = pending.result()
            if text is None:
                return
            has_chunk = True
            yield text

    try:
        yield read_chunks()
    finally:
        if pending is None:
            worker.shutdown(wait=False)
        else:
            # Queue close behind any outstanding read. Joining a blocked worker
            # here would make the caller wait past the deadline again.
            cleanup = worker.submit(context.run, resources.close)
            worker.shutdown(wait=False)
            if pending.done():
                cleanup.result()


def _raise_if_stream_stopped(
    run_id: str,
    *,
    deadline: float | None,
    should_stop: Callable[[], bool] | None,
) -> None:
    """Stop a live stream when its caller cancels or its total deadline expires."""
    if should_stop is not None and should_stop():
        raise DifyAgentStreamError(f"SSE stream for run {run_id!r} was cancelled by the caller")
    if deadline is not None and time.monotonic() >= deadline:
        raise DifyAgentTimeoutError(f"SSE stream for run {run_id!r} exceeded its timeout")


def _bounded_sleep_seconds(seconds: float, deadline: float | None) -> float:
    """Keep reconnect backoff inside the total stream deadline."""
    if deadline is None:
        return seconds
    return max(0.0, min(seconds, deadline - time.monotonic()))


def _validate_wait_options(poll_interval_seconds: float, timeout_seconds: float | None) -> None:
    """Reject wait options that would make polling ambiguous."""
    if poll_interval_seconds < 0:
        raise DifyAgentValidationError(detail="poll_interval_seconds must be non-negative")
    if timeout_seconds is not None and timeout_seconds < 0:
        raise DifyAgentValidationError(detail="timeout_seconds must be non-negative")


def _next_sleep_seconds(poll_interval_seconds: float, deadline: float | None) -> float | None:
    """Return the next polling sleep duration, or ``None`` when timed out."""
    if deadline is None:
        return poll_interval_seconds
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    return min(poll_interval_seconds, remaining)


async def _sleep_async(seconds: float) -> None:
    """Sleep asynchronously, skipping the call for zero-second test delays."""
    if seconds > 0:
        await asyncio.sleep(seconds)


def _sleep_sync(seconds: float) -> None:
    """Sleep synchronously, skipping the call for zero-second test delays."""
    if seconds > 0:
        time.sleep(seconds)


__all__ = [
    "Client",
    "DifyAgentClientError",
    "DifyAgentHTTPError",
    "DifyAgentNotFoundError",
    "DifyAgentStreamError",
    "DifyAgentTimeoutError",
    "DifyAgentValidationError",
]
