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
import json
import math
import time
from collections.abc import AsyncGenerator, Callable, Generator, Iterator
from contextlib import aclosing, closing
from hashlib import sha256
from io import IncrementalNewlineDecoder
from json import JSONDecodeError
from types import TracebackType
from typing import Any, NoReturn, Self, TypeVar, cast
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError
from pydantic_ai.messages import FunctionToolResultEvent

from dify_agent.client._http_deadline import RemainingTime, stream_async, stream_sync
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
    """Raised when an HTTP request times out or an operation exceeds its deadline."""


class DifyAgentStreamError(DifyAgentClientError):
    """Raised for malformed SSE frames, caller cancellation, or non-timeout reconnect exhaustion."""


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
        self._lines = _SSELineDecoder()
        self._event_id = None
        self._event_type = None
        self._data_lines = []

    def feed_text(self, text: str) -> Iterator[RunEvent]:
        """Yield the complete frames in a decoded response chunk."""
        return self._decode_lines(self._lines.decode(text))

    def finish(self) -> Iterator[RunEvent]:
        """Consume a trailing line when the response reaches EOF."""
        return self._decode_lines(self._lines.flush())

    def _decode_lines(self, lines: list[str]) -> Iterator[RunEvent]:
        for line in lines:
            event = self.feed_line(line)
            if event is not None:
                yield event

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
    context manager. Standard HTTPX transports use deadline-aware network adapters
    for requests with a total budget, including when a caller supplies the client.
    """

    _base_url: str
    _timeout: float | httpx.Timeout
    _stream_timeout: float | httpx.Timeout | None
    _binding_file_download_timeout: float | httpx.Timeout
    _headers: dict[str, str]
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
        if self._sync_closed:
            return
        if self._owns_sync_http_client and self._sync_http_client is not None:
            self._sync_http_client.close()
        self._sync_closed = True

    async def aclose(self) -> None:
        """Close owned asynchronous resources and any owned sync client already opened."""
        if not self._async_closed:
            if self._owns_async_http_client and self._async_http_client is not None:
                await self._async_http_client.aclose()
            self._async_closed = True
        if self._owns_sync_http_client and self._sync_http_client is not None:
            self.close_sync()

    async def create_run(self, request: CreateRunRequest, *, timeout_seconds: float | None = None) -> CreateRunResponse:
        """Create one run and return its accepted status response.

        ``request`` must already be a public ``CreateRunRequest`` DTO. This
        method performs exactly one ``POST /runs`` attempt. A supplied timeout
        bounds the full request and expiry raises ``DifyAgentTimeoutError``.
        """
        request_model = _validate_create_run_request(request)
        response = await self._post_async_json(
            "create_run", "/runs", request_model, deadline=_deadline_after(timeout_seconds)
        )
        return _parse_model_response(response, CreateRunResponse)

    def create_run_sync(self, request: CreateRunRequest, *, timeout_seconds: float | None = None) -> CreateRunResponse:
        """Synchronous variant of ``create_run`` with the same no-retry contract."""
        request_model = _validate_create_run_request(request)
        response = self._post_sync_json(
            "create_run_sync", "/runs", request_model, deadline=_deadline_after(timeout_seconds)
        )
        return _parse_model_response(response, CreateRunResponse)

    async def cancel_run(
        self, run_id: str, request: CancelRunRequest | None = None, *, timeout_seconds: float | None = None
    ) -> CancelRunResponse:
        """Request explicit cancellation for ``run_id``.

        Acceptance atomically persists cancellation intent. The process executing
        the run publishes ``run_cancelled`` after runner cleanup completes.
        An optional non-negative timeout bounds the request, including its response body.
        """
        response = await self._post_async_json(
            "cancel_run",
            f"/runs/{quote(run_id, safe='')}/cancel",
            request or CancelRunRequest(),
            deadline=_deadline_after(timeout_seconds),
        )
        return _parse_model_response(response, CancelRunResponse)

    def cancel_run_sync(
        self, run_id: str, request: CancelRunRequest | None = None, *, timeout_seconds: float | None = None
    ) -> CancelRunResponse:
        """Synchronous variant of ``cancel_run``."""
        response = self._post_sync_json(
            "cancel_run_sync",
            f"/runs/{quote(run_id, safe='')}/cancel",
            request or CancelRunRequest(),
            deadline=_deadline_after(timeout_seconds),
        )
        return _parse_model_response(response, CancelRunResponse)

    async def cancel_run_and_wait(
        self,
        run_id: str,
        request: CancelRunRequest | None = None,
        *,
        after: str | None = None,
        timeout_seconds: float | None = None,
    ) -> RunCancelledEvent:
        """Request cancellation and wait for its public terminal event.

        A non-negative ``timeout_seconds`` shares one deadline across the cancel
        request, status lookup, and event stream. Expiry raises DifyAgentTimeoutError.
        With ``None``, only the configured transport timeouts and retry limit apply.
        Close the event iterator on return, errors, and task cancellation.
        """
        deadline = _deadline_after(timeout_seconds)
        timeout_message = f"Cancellation for run {run_id!r} exceeded its timeout"
        _ = await self.cancel_run(run_id, request, timeout_seconds=_time_remaining(deadline, timeout_message))
        resume_after = after
        if (
            after is not None
            and (await self.get_run(run_id, timeout_seconds=_time_remaining(deadline, timeout_message))).status
            == "cancelled"
        ):
            resume_after = None
        async with aclosing(
            self.stream_events(run_id, after=resume_after, timeout_seconds=_time_remaining(deadline, timeout_message))
        ) as events:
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
        timeout_seconds: float | None = None,
    ) -> RunCancelledEvent:
        """Synchronous variant of ``cancel_run_and_wait`` with the same shared deadline."""
        deadline = _deadline_after(timeout_seconds)
        timeout_message = f"Cancellation for run {run_id!r} exceeded its timeout"
        _ = self.cancel_run_sync(run_id, request, timeout_seconds=_time_remaining(deadline, timeout_message))
        resume_after = after
        if (
            after is not None
            and self.get_run_sync(run_id, timeout_seconds=_time_remaining(deadline, timeout_message)).status
            == "cancelled"
        ):
            resume_after = None
        with closing(
            self.stream_events_sync(
                run_id, after=resume_after, timeout_seconds=_time_remaining(deadline, timeout_message)
            )
        ) as events:
            for event in events:
                if isinstance(event, RunCancelledEvent):
                    return event
                if event.type in _TERMINAL_EVENT_TYPES:
                    raise DifyAgentClientError(f"run {run_id!r} finished with {event.type!r} before cancellation")
        raise DifyAgentStreamError(f"run {run_id!r} stream ended before run_cancelled")

    async def get_run(self, run_id: str, *, timeout_seconds: float | None = None) -> RunStatusResponse:
        """Return the run status under an optional total HTTP deadline."""
        response = await self._request_async(
            "get_run", "GET", f"/runs/{quote(run_id, safe='')}", deadline=_deadline_after(timeout_seconds)
        )
        return _parse_model_response(response, RunStatusResponse)

    def get_run_sync(self, run_id: str, *, timeout_seconds: float | None = None) -> RunStatusResponse:
        """Synchronous variant of ``get_run`` with the same optional deadline."""
        response = self._request_sync(
            "get_run_sync", "GET", f"/runs/{quote(run_id, safe='')}", deadline=_deadline_after(timeout_seconds)
        )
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
        not failed by periodic disconnects (for example proxy connection limits).
        Exhausting the limit raises ``DifyAgentTimeoutError`` if the last attempt
        timed out and ``DifyAgentStreamError`` for other failures. By default,
        ``until_terminal=True`` closes the response before yielding a
        succeeded, failed, or cancelled terminal event and ends iteration immediately
        after that event. With
        ``until_terminal=False``, iteration may consume the remainder of the current
        response, but after observing a terminal event it will not reconnect when that
        response ends normally or raises a reconnectable transport error.

        A finite non-negative ``timeout_seconds`` sets a deadline for HTTP I/O, retries
        and backoff. Each reconnect delay is capped by the remaining budget.
        While the response is open, each read uses the remaining
        budget on the same connection. The client checks ``should_stop`` and
        the deadline before connecting, before reconnect sleeps, on each chunk,
        and immediately before yielding each decoded or flushed event. With
        ``until_terminal=True``, the client closes the response after accepting a
        terminal event and delivers the event while budget remains, including when
        the caller requests stop during cleanup. A stop before event acceptance
        closes the active response and raises ``DifyAgentStreamError``. An expired
        deadline raises ``DifyAgentTimeoutError``.

        If you stop consuming early, close the returned async generator with
        ``await events.aclose()`` or ``contextlib.aclosing`` to release the active
        response promptly without reconnecting. HTTPX errors during caller-driven
        cleanup raise ``DifyAgentTimeoutError`` or ``DifyAgentStreamError``.
        """
        _validate_stream_options(max_reconnects, reconnect_delay_seconds)
        cursor = after or "0-0"
        reconnect_attempts = 0
        terminal_event_seen = False
        deadline = _deadline_after(timeout_seconds)
        while True:
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
            terminal_event: RunEvent | None = None
            try:
                async with aclosing(
                    self._stream_events_once(run_id, after=cursor, deadline=deadline, should_stop=should_stop)
                ) as connection:
                    async for event in connection:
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
                if terminal_event_seen:
                    return
                _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                if not reconnect:
                    raise exc.error from exc
                reconnect_attempts = _next_reconnect_attempt(
                    reconnect_attempts,
                    max_reconnects=max_reconnects,
                    error=exc.error,
                )
                await _sleep_async(_bounded_sleep_seconds(reconnect_delay_seconds, deadline))
                continue
            except (DifyAgentTimeoutError, DifyAgentStreamError):
                # A captured terminal event takes precedence over response cleanup errors.
                if terminal_event is None:
                    raise
            if terminal_event is not None:
                _time_remaining(deadline, f"SSE stream for run {run_id!r} exceeded its timeout")
                yield terminal_event
            if terminal_event_seen:
                return
            if not reconnect:
                return
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
            reconnect_attempts = _next_reconnect_attempt(
                reconnect_attempts,
                max_reconnects=max_reconnects,
                error=DifyAgentStreamError("SSE stream ended before a terminal event"),
            )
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
        """Synchronous variant of ``stream_events`` with the same deadline, stop, and reconnect rules.

        By default, ``until_terminal=True`` closes the response before yielding a
        terminal event, and a captured terminal event takes precedence over response
        cleanup errors. If you stop consuming early, close the returned generator
        with ``events.close()`` or ``contextlib.closing`` to release the active
        response promptly without reconnecting; HTTPX errors during caller-driven
        cleanup raise ``DifyAgentTimeoutError`` or ``DifyAgentStreamError``.
        """
        _validate_stream_options(max_reconnects, reconnect_delay_seconds)
        cursor = after or "0-0"
        reconnect_attempts = 0
        terminal_event_seen = False
        deadline = _deadline_after(timeout_seconds)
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
                if terminal_event_seen:
                    return
                _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                if not reconnect:
                    raise exc.error from exc
                reconnect_attempts = _next_reconnect_attempt(
                    reconnect_attempts,
                    max_reconnects=max_reconnects,
                    error=exc.error,
                )
                _sleep_sync(_bounded_sleep_seconds(reconnect_delay_seconds, deadline))
                continue
            except (DifyAgentTimeoutError, DifyAgentStreamError):
                # A captured terminal event takes precedence over response cleanup errors.
                if terminal_event is None:
                    raise
            if terminal_event is not None:
                _time_remaining(deadline, f"SSE stream for run {run_id!r} exceeded its timeout")
                yield terminal_event
            if terminal_event_seen:
                return
            if not reconnect:
                return
            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
            reconnect_attempts = _next_reconnect_attempt(
                reconnect_attempts,
                max_reconnects=max_reconnects,
                error=DifyAgentStreamError("SSE stream ended before a terminal event"),
            )
            _sleep_sync(_bounded_sleep_seconds(reconnect_delay_seconds, deadline))

    async def wait_run(
        self,
        run_id: str,
        *,
        poll_interval_seconds: float = 1.0,
        timeout_seconds: float | None = None,
    ) -> RunStatusResponse:
        """Check the current status, then poll for a terminal status until the deadline.

        A finite positive timeout covers response cleanup. Return a terminal status
        only while budget remains after the response closes. Positive infinity leaves
        polling open-ended with the configured HTTP timeouts for each request.

        With a zero timeout, query once using the configured HTTP request timeout.
        A terminal run returns immediately and a nonterminal run raises DifyAgentTimeoutError.
        """
        _validate_poll_interval(poll_interval_seconds)
        deadline = _deadline_after(timeout_seconds)
        timeout_message = f"run {run_id!r} did not finish before timeout"
        while True:
            request_timeout = None if timeout_seconds == 0 else _time_remaining(deadline, timeout_message)
            status = await self.get_run(run_id, timeout_seconds=request_timeout)
            if timeout_seconds != 0:
                _time_remaining(deadline, timeout_message)
            if status.status in _TERMINAL_RUN_STATUSES:
                return status
            sleep_for = _next_sleep_seconds(poll_interval_seconds, deadline)
            if sleep_for is None:
                break
            await _sleep_async(sleep_for)
        raise DifyAgentTimeoutError(timeout_message)

    def wait_run_sync(
        self,
        run_id: str,
        *,
        poll_interval_seconds: float = 1.0,
        timeout_seconds: float | None = None,
    ) -> RunStatusResponse:
        """Synchronous variant of ``wait_run``."""
        _validate_poll_interval(poll_interval_seconds)
        deadline = _deadline_after(timeout_seconds)
        timeout_message = f"run {run_id!r} did not finish before timeout"
        while True:
            request_timeout = None if timeout_seconds == 0 else _time_remaining(deadline, timeout_message)
            status = self.get_run_sync(run_id, timeout_seconds=request_timeout)
            if timeout_seconds != 0:
                _time_remaining(deadline, timeout_message)
            if status.status in _TERMINAL_RUN_STATUSES:
                return status
            sleep_for = _next_sleep_seconds(poll_interval_seconds, deadline)
            if sleep_for is None:
                break
            _sleep_sync(sleep_for)
        raise DifyAgentTimeoutError(timeout_message)

    async def _stream_events_once(
        self,
        run_id: str,
        *,
        after: str,
        deadline: float | None,
        should_stop: Callable[[], bool] | None,
    ) -> AsyncGenerator[RunEvent]:
        """Yield events from one connection, bounding all I/O by its deadline.

        Stop conditions are checked per chunk (for comment/heartbeat chunks that
        emit no events) and immediately before each decoded or flushed yield.
        Caller interruptions and already-raised stop or stream errors take
        precedence over retrying a failed response cleanup.
        """
        client = self._get_async_http_client()
        timeout = httpx.Timeout(self._stream_timeout)
        request = client.build_request(
            "GET",
            self._url(f"/runs/{quote(run_id, safe='')}/events/sse"),
            params={"after": after},
            headers=self._merged_headers(),
            timeout=timeout,
        )
        caller_interrupted = False
        stop_error: DifyAgentStreamError | DifyAgentTimeoutError | None = None
        try:
            async with stream_async(client, request, timeout, _request_budget(deadline)) as response:
                try:
                    if response.status_code >= 400:
                        _ = await response.aread()
                    _raise_for_stream_status(response)
                    decoder = _SSEDecoder()
                    async for text in response.aiter_text():
                        # Check per chunk so comment/heartbeat chunks still observe cancellation and deadlines.
                        _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                        for event in decoder.feed_text(text):
                            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                            yield event
                    for event in decoder.finish():
                        _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                        yield event
                except (GeneratorExit, asyncio.CancelledError):
                    caller_interrupted = True
                    raise
                except (DifyAgentStreamError, DifyAgentTimeoutError) as exc:
                    stop_error = exc
                    raise
        except (httpx.TransportError, httpx.StreamError) as exc:
            _raise_stream_transport_error(exc, stop_error=stop_error, caller_interrupted=caller_interrupted)

    def _stream_events_once_sync(
        self,
        run_id: str,
        *,
        after: str,
        deadline: float | None,
        should_stop: Callable[[], bool] | None,
    ) -> Generator[RunEvent]:
        """Yield events from one sync connection, bounding all I/O by its deadline.

        Stop conditions are checked per chunk (for comment/heartbeat chunks that
        emit no events) and immediately before each decoded or flushed yield.
        Caller interruptions and already-raised stop or stream errors take
        precedence over retrying a failed response cleanup.
        """
        client = self._get_sync_http_client()
        timeout = httpx.Timeout(self._stream_timeout)
        request = client.build_request(
            "GET",
            self._url(f"/runs/{quote(run_id, safe='')}/events/sse"),
            params={"after": after},
            headers=self._merged_headers(),
            timeout=timeout,
        )
        caller_interrupted = False
        stop_error: DifyAgentStreamError | DifyAgentTimeoutError | None = None
        try:
            with stream_sync(client, request, timeout, _request_budget(deadline)) as response:
                try:
                    if response.status_code >= 400:
                        _ = response.read()
                    _raise_for_stream_status(response)
                    decoder = _SSEDecoder()
                    for text in response.iter_text():
                        # Check per chunk so comment/heartbeat chunks still observe cancellation and deadlines.
                        _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                        for event in decoder.feed_text(text):
                            _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                            yield event
                    for event in decoder.finish():
                        _raise_if_stream_stopped(run_id, deadline=deadline, should_stop=should_stop)
                        yield event
                except (GeneratorExit, KeyboardInterrupt):
                    caller_interrupted = True
                    raise
                except (DifyAgentStreamError, DifyAgentTimeoutError) as exc:
                    stop_error = exc
                    raise
        except (httpx.TransportError, httpx.StreamError) as exc:
            _raise_stream_transport_error(exc, stop_error=stop_error, caller_interrupted=caller_interrupted)

    def _get_sync_http_client(self) -> httpx.Client:
        """Return an open sync HTTPX client, creating an owned one lazily."""
        if self._sync_closed:
            raise DifyAgentClientError("sync client is closed")
        if self._sync_http_client is None:
            self._sync_http_client = httpx.Client(timeout=self._timeout, headers=self._headers)
        return self._sync_http_client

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
        deadline: float | None = None,
    ) -> httpx.Response:
        return await self._request_async(
            operation, "POST", path, body=request_model, timeout=timeout, deadline=deadline
        )

    async def _request_async(
        self,
        operation: str,
        method: str,
        path: str,
        *,
        body: BaseModel | None = None,
        timeout: float | httpx.Timeout | None = None,
        deadline: float | None = None,
    ) -> httpx.Response:
        """Read an API response under one budget, including every body read."""
        client = self._get_async_http_client()
        configured_timeout = httpx.Timeout(self._timeout if timeout is None else timeout)
        request = client.build_request(
            method,
            self._url(path),
            content=body.model_dump_json() if body is not None else None,
            headers=self._merged_headers({"Content-Type": "application/json"} if body is not None else None),
            timeout=configured_timeout,
        )
        try:
            async with stream_async(client, request, configured_timeout, _request_budget(deadline)) as response:
                await response.aread()
                return response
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
        deadline: float | None = None,
    ) -> httpx.Response:
        return self._request_sync(operation, "POST", path, body=request_model, timeout=timeout, deadline=deadline)

    def _request_sync(
        self,
        operation: str,
        method: str,
        path: str,
        *,
        body: BaseModel | None = None,
        timeout: float | httpx.Timeout | None = None,
        deadline: float | None = None,
    ) -> httpx.Response:
        """Synchronously read an API response under the same budget as its request."""
        client = self._get_sync_http_client()
        configured_timeout = httpx.Timeout(self._timeout if timeout is None else timeout)
        request = client.build_request(
            method,
            self._url(path),
            content=body.model_dump_json() if body is not None else None,
            headers=self._merged_headers({"Content-Type": "application/json"} if body is not None else None),
            timeout=configured_timeout,
        )
        try:
            with stream_sync(client, request, configured_timeout, _request_budget(deadline)) as response:
                response.read()
                return response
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


def _raise_stream_transport_error(
    exc: httpx.TransportError | httpx.StreamError,
    *,
    stop_error: DifyAgentStreamError | DifyAgentTimeoutError | None,
    caller_interrupted: bool,
) -> NoReturn:
    """Preserve a recorded stop and allow reconnect only during active consumption."""
    if stop_error is not None:
        raise stop_error from stop_error.__cause__
    error = (
        DifyAgentTimeoutError("SSE stream timed out")
        if isinstance(exc, httpx.TimeoutException)
        else DifyAgentStreamError(f"SSE stream failed: {exc}")
    )
    if caller_interrupted:
        raise error from exc
    raise _ReconnectableStreamError(error) from exc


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
    """Count a reconnect, preserving timeout classification at retry exhaustion."""
    if max_reconnects is not None and reconnect_attempts >= max_reconnects:
        error_type = DifyAgentTimeoutError if isinstance(error, DifyAgentTimeoutError) else DifyAgentStreamError
        raise error_type("SSE stream reconnect attempts exhausted") from error
    return reconnect_attempts + 1


def _validate_stream_options(max_reconnects: int | None, reconnect_delay_seconds: float) -> None:
    """Reject negative reconnect limits and negative or NaN delays."""
    if max_reconnects is not None and max_reconnects < 0:
        raise DifyAgentValidationError(detail="max_reconnects must be non-negative")
    if math.isnan(reconnect_delay_seconds) or reconnect_delay_seconds < 0:
        raise DifyAgentValidationError(detail="reconnect_delay_seconds must be non-negative")


def _deadline_after(timeout_seconds: float | None) -> float | None:
    """Return a monotonic deadline, with None and positive infinity both meaning no deadline."""
    if timeout_seconds is None:
        return None
    if math.isnan(timeout_seconds) or timeout_seconds < 0:
        raise DifyAgentValidationError(detail="timeout_seconds must be non-negative")
    if math.isinf(timeout_seconds):
        return None
    return time.monotonic() + timeout_seconds


def _request_budget(deadline: float | None) -> RemainingTime | None:
    if deadline is None:
        return None
    return lambda: deadline - time.monotonic()


def _time_remaining(deadline: float | None, timeout_message: str) -> float | None:
    """Return a positive time budget or None for an operation without a deadline."""
    if deadline is None:
        return None
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DifyAgentTimeoutError(timeout_message)
    return remaining


def _raise_if_stream_stopped(
    run_id: str,
    *,
    deadline: float | None,
    should_stop: Callable[[], bool] | None,
) -> None:
    """Stop a live stream when its caller cancels or its total deadline expires."""
    if should_stop is not None and should_stop():
        raise DifyAgentStreamError(f"SSE stream for run {run_id!r} was cancelled by the caller")
    _time_remaining(deadline, f"SSE stream for run {run_id!r} exceeded its timeout")


def _bounded_sleep_seconds(seconds: float, deadline: float | None) -> float:
    """Keep reconnect backoff inside the total stream deadline."""
    if deadline is None:
        return seconds
    return max(0.0, min(seconds, deadline - time.monotonic()))


def _validate_poll_interval(poll_interval_seconds: float) -> None:
    """Reject a negative or NaN poll interval."""
    if math.isnan(poll_interval_seconds) or poll_interval_seconds < 0:
        raise DifyAgentValidationError(detail="poll_interval_seconds must be non-negative")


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
