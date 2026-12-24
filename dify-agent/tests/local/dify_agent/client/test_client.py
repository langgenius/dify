from __future__ import annotations

import asyncio
import gzip
import inspect
import json
import time
from collections.abc import AsyncIterator, Callable, Generator, Iterator
from contextlib import aclosing, closing, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from typing import cast, override

import httpx
import pytest

from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.layers.execution_context import DifyExecutionContextLayerConfig
from dify_agent.client import _client as client_module
from dify_agent.client import (
    Client,
    DifyAgentClientError,
    DifyAgentHTTPError,
    DifyAgentNotFoundError,
    DifyAgentStreamError,
    DifyAgentTimeoutError,
    DifyAgentValidationError,
)
from dify_agent.protocol import (
    BindingFileDownloadRequest,
    BindingFileDownloadResponse,
    BindingFileListResponse,
    BindingFileReadResponse,
    CancelRunRequest,
    CancelRunResponse,
    CreateExecutionBindingRequest,
    CreateHomeSnapshotFromBindingRequest,
    CreateRunRequest,
    DestroyExecutionBindingRequest,
    RUN_EVENT_ADAPTER,
    RunCancelledEvent,
    RunCancelledEventData,
    RunEvent,
    RunEventsResponse,
    RunFailedEvent,
    RunFailedEventData,
    RunStartedEvent,
    RunSucceededEvent,
    RunSucceededEventData,
)


def _create_run_payload() -> dict[str, object]:
    return {
        "composition": {
            "schema_version": 2,
            "layers": [{"name": "prompt", "config": {"user": "hello"}}],
        }
    }


def _event_frame(event: RunEvent, *, event_id: str | None = None, exclude_id: bool = False) -> str:
    payload = RUN_EVENT_ADAPTER.dump_json(event, exclude={"id"} if exclude_id else None).decode()
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"data: {payload}")
    return "\n".join(lines) + "\n\n"


def _run_succeeded_event(*, event_id: str = "2-0", run_id: str = "run-1") -> RunSucceededEvent:
    return RunSucceededEvent(
        id=event_id,
        run_id=run_id,
        data=RunSucceededEventData(output="done", session_snapshot=SessionSnapshot(layers={})),
    )


def _run_failed_event(error: str, *, event_id: str = "2-0", run_id: str = "run-1") -> RunFailedEvent:
    return RunFailedEvent(
        id=event_id,
        run_id=run_id,
        data=RunFailedEventData(error=error),
    )


def _run_status_json(status: str) -> dict[str, object]:
    now = datetime(2026, 5, 11, tzinfo=UTC).isoformat()
    return {"run_id": "run-1", "status": status, "created_at": now, "updated_at": now, "error": None}


def _binding_file_download_request(path: str = "report.txt") -> BindingFileDownloadRequest:
    return BindingFileDownloadRequest(
        backend_binding_ref="binding-ref",
        path=path,
        execution_context=DifyExecutionContextLayerConfig(
            tenant_id="tenant-1",
            user_id="account-1",
            user_from="account",
            agent_mode="agent_app",
            invoke_from="debugger",
        ),
    )


def _assert_binding_download_timeout(request: httpx.Request, expected: float = 240.0) -> None:
    timeout = cast(dict[str, float], request.extensions["timeout"])
    assert timeout == {"connect": expected, "read": expected, "write": expected, "pool": expected}


def _function_tool_result_payload(key: str) -> dict[str, object]:
    return {
        "type": "pydantic_ai_event",
        "run_id": "run-1",
        "created_at": datetime(2026, 5, 11, tzinfo=UTC).isoformat(),
        "data": {
            "event_kind": "function_tool_result",
            key: {
                "tool_name": "shell_run",
                "content": "ok",
                "tool_call_id": "call-1",
                "part_kind": "tool-return",
            },
        },
    }


class DisconnectingSyncStream(httpx.SyncByteStream):
    chunks: list[bytes]

    def __init__(self, *chunks: str) -> None:
        self.chunks = [chunk.encode() for chunk in chunks]
        self.closed = False

    @override
    def close(self) -> None:
        self.closed = True

    @override
    def __iter__(self) -> Iterator[bytes]:
        yield from self.chunks
        raise httpx.ReadError("stream disconnected")


class DisconnectingAsyncStream(httpx.AsyncByteStream):
    chunks: list[bytes]

    def __init__(self, *chunks: str) -> None:
        self.chunks = [chunk.encode() for chunk in chunks]
        self.closed = False

    @override
    async def aclose(self) -> None:
        self.closed = True

    @override
    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            yield chunk
        raise httpx.ReadError("stream disconnected")


class TrackingSyncStream(httpx.SyncByteStream):
    def __init__(
        self,
        *chunks: str,
        close_error: httpx.HTTPError | httpx.StreamError | None = None,
        on_chunk: Callable[[], None] | None = None,
    ) -> None:
        self.chunks = [chunk.encode() for chunk in chunks]
        self.closed = False
        self.close_error = close_error
        self.on_chunk = on_chunk

    @override
    def close(self) -> None:
        self.closed = True
        if self.close_error is not None:
            raise self.close_error

    @override
    def __iter__(self) -> Iterator[bytes]:
        for chunk in self.chunks:
            if self.on_chunk is not None:
                self.on_chunk()
            yield chunk


class OpenSyncStream(TrackingSyncStream):
    """Keep the synchronous response open until the client closes it, rejecting further reads."""

    @override
    def __iter__(self) -> Iterator[bytes]:
        yield from super().__iter__()
        raise AssertionError("stream was read past expected frames before close")


class TrackingAsyncStream(httpx.AsyncByteStream):
    def __init__(
        self,
        *chunks: str,
        close_error: httpx.HTTPError | httpx.StreamError | None = None,
        on_chunk: Callable[[], None] | None = None,
    ) -> None:
        self.chunks = [chunk.encode() for chunk in chunks]
        self.closed = False
        self.close_error = close_error
        self.on_chunk = on_chunk

    @override
    async def aclose(self) -> None:
        self.closed = True
        if self.close_error is not None:
            raise self.close_error

    @override
    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            if self.on_chunk is not None:
                self.on_chunk()
            yield chunk


class OpenAsyncStream(TrackingAsyncStream):
    """Keep the response open until the client closes it, rejecting further reads."""

    @override
    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in super().__aiter__():
            yield chunk
        raise AssertionError("stream was read past expected frames before close")


def test_sse_decoder_accepts_function_tool_result_part_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "_function_tool_result_payload_key_cache", "part")
    decoder = client_module._SSEDecoder()
    payload = _function_tool_result_payload("result")

    assert decoder.feed_line(f"data: {json.dumps(payload)}") is None
    event = decoder.feed_line("")

    assert event is not None
    assert event.type == "pydantic_ai_event"
    assert event.data.event_kind == "function_tool_result"
    assert event.data.part.tool_name == "shell_run"


def test_function_tool_result_payload_normalization_supports_old_part_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(client_module, "_function_tool_result_payload_key_cache", "part")
    payload = _function_tool_result_payload("result")

    normalized = client_module._normalize_run_event_payload_for_local_pydantic_ai(payload)

    assert normalized["data"]["part"]["tool_name"] == "shell_run"
    assert "result" not in normalized["data"]


def test_sync_methods_parse_protocol_dtos_and_send_create_request_dto() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/runs":
            payload = cast(dict[str, object], json.loads(request.content))
            composition = cast(dict[str, object], payload["composition"])
            layers = cast(list[dict[str, object]], composition["layers"])
            assert layers[0]["config"] == {"user": "hello"}
            assert "compositor" not in payload
            assert "agent_profile" not in payload
            return httpx.Response(202, json={"run_id": "run-1", "status": "running"})
        if request.method == "GET" and request.url.path == "/runs/run-1":
            return httpx.Response(200, json=_run_status_json("running"))
        if request.method == "GET" and request.url.path == "/runs/run-1/events":
            assert request.url.params["after"] == "0-0"
            assert request.url.params["limit"] == "10"
            event = RunStartedEvent(id="1-0", run_id="run-1")
            return httpx.Response(
                200,
                json={
                    "run_id": "run-1",
                    "events": [cast(object, json.loads(RUN_EVENT_ADAPTER.dump_json(event)))],
                    "next_cursor": "1-0",
                },
            )
        if request.method == "POST" and request.url.path == "/runs/run-1/cancel":
            payload = cast(dict[str, object], json.loads(request.content))
            assert payload == {"reason": "user_cancelled", "message": None}
            return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(base_url="http://testserver", sync_http_client=http_client)

    created = client.create_run_sync(CreateRunRequest.model_validate(_create_run_payload()))
    status = client.get_run_sync(created.run_id)
    events = client.get_events_sync(created.run_id, after="0-0", limit=10)
    cancelled = client.cancel_run_sync(created.run_id, CancelRunRequest(reason="user_cancelled"))

    assert created.status == "running"
    assert status.status == "running"
    assert isinstance(events, RunEventsResponse)
    assert [event.type for event in events.events] == ["run_started"]
    assert isinstance(cancelled, CancelRunResponse)
    assert cancelled.status == "cancelled"


def test_async_methods_and_wait_run_parse_protocol_dtos() -> None:
    statuses = iter(["running", "succeeded"])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/runs":
            return httpx.Response(202, json={"run_id": "run-1", "status": "running"})
        if request.method == "GET" and request.url.path == "/runs/run-1":
            return httpx.Response(200, json=_run_status_json(next(statuses)))
        if request.method == "GET" and request.url.path == "/runs/run-1/events":
            return httpx.Response(200, json={"run_id": "run-1", "events": [], "next_cursor": "0-0"})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)
        request = CreateRunRequest.model_validate(_create_run_payload())

        created = await client.create_run(request)
        events = await client.get_events(created.run_id)
        terminal = await client.wait_run(created.run_id, poll_interval_seconds=0)

        assert created.run_id == "run-1"
        assert events.events == []
        assert terminal.status == "succeeded"
        await http_client.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("sync", [False, True], ids=["async", "sync"])
def test_wait_run_does_not_poll_after_its_deadline(monkeypatch: pytest.MonkeyPatch, sync: bool) -> None:
    class PollingClock:
        def __init__(self) -> None:
            self.now = 0.0

        def monotonic(self) -> float:
            return self.now

        def sleep(self, seconds: float) -> None:
            self.now += seconds

        async def sleep_async(self, seconds: float) -> None:
            self.sleep(seconds)

    clock = PollingClock()
    request_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        assert request.method == "GET"
        assert request.url.path == "/runs/run-1"
        request_count += 1
        return httpx.Response(200, json=_run_status_json("running" if request_count == 1 else "succeeded"))

    monkeypatch.setattr(client_module, "time", clock)
    monkeypatch.setattr(client_module, "_sleep_sync", clock.sleep)
    monkeypatch.setattr(client_module, "_sleep_async", clock.sleep_async)
    transport = httpx.MockTransport(handler)

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=transport) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            await client.wait_run("run-1", poll_interval_seconds=2, timeout_seconds=1)

    with pytest.raises(DifyAgentTimeoutError, match="did not finish before timeout"):
        if sync:
            with httpx.Client(transport=transport) as http_client:
                client = Client(base_url="http://testserver", sync_http_client=http_client)
                client.wait_run_sync("run-1", poll_interval_seconds=2, timeout_seconds=1)
        else:
            asyncio.run(scenario())
    assert request_count == 1
    assert clock.now == 1


def test_cancel_run_and_wait_sync_resumes_after_cursor_and_returns_cancelled_snapshot() -> None:
    snapshot = SessionSnapshot(layers={})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
        if request.url.path == "/runs/run-1":
            return httpx.Response(
                200,
                json={
                    "run_id": "run-1",
                    "status": "running",
                    "created_at": "2026-08-17T00:00:00Z",
                    "updated_at": "2026-08-17T00:00:00Z",
                },
            )
        assert request.url.params["after"] == "3-0"
        event = RunCancelledEvent(
            id="4-0",
            run_id="run-1",
            data=RunCancelledEventData(reason="stopped", session_snapshot=snapshot),
        )
        return httpx.Response(200, content=_event_frame(event))

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    event = client.cancel_run_and_wait_sync(
        "run-1",
        CancelRunRequest(reason="stopped"),
        after="3-0",
    )

    assert event.data.session_snapshot == snapshot


def test_cancel_run_and_wait_sync_replays_when_cursor_already_points_to_cancelled_event() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
        if request.url.path == "/runs/run-1":
            return httpx.Response(
                200,
                json={
                    "run_id": "run-1",
                    "status": "cancelled",
                    "created_at": "2026-08-17T00:00:00Z",
                    "updated_at": "2026-08-17T00:00:01Z",
                },
            )
        assert request.url.params["after"] == "0-0"
        return httpx.Response(200, content=_event_frame(RunCancelledEvent(id="4-0", run_id="run-1")))

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    event = client.cancel_run_and_wait_sync("run-1", after="4-0")

    assert event.id == "4-0"


def _track_stream_events_sync(monkeypatch: pytest.MonkeyPatch, client: Client) -> list[Generator[RunEvent]]:
    created_events: list[Generator[RunEvent]] = []
    original_stream_events_sync = client.stream_events_sync

    def track_stream_events_sync(run_id: str, *, after: str | None = None) -> Generator[RunEvent]:
        events = original_stream_events_sync(run_id, after=after)
        created_events.append(events)
        return events

    monkeypatch.setattr(client, "stream_events_sync", track_stream_events_sync)
    return created_events


def test_cancel_run_and_wait_sync_returns_cancelled_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = OpenSyncStream(_event_frame(RunCancelledEvent(id="2-0", run_id="run-1")))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
        if request.url.path == "/runs/run-1":
            return httpx.Response(200, json=_run_status_json("running"))
        assert request.url.params["after"] == "1-0"
        return httpx.Response(200, stream=stream)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        client = Client(base_url="http://testserver", sync_http_client=http_client)
        created_events = _track_stream_events_sync(monkeypatch, client)

        event = client.cancel_run_and_wait_sync("run-1", after="1-0")
        assert event.type == "run_cancelled"
        assert stream.closed
        assert len(created_events) == 1
        assert inspect.getgeneratorstate(created_events[0]) == inspect.GEN_CLOSED


@pytest.mark.parametrize("terminal_event", [_run_succeeded_event(), _run_failed_event("failed")])
def test_cancel_run_and_wait_sync_closes_response_on_unexpected_terminal(
    monkeypatch: pytest.MonkeyPatch, terminal_event: RunEvent
) -> None:
    stream = OpenSyncStream(_event_frame(terminal_event))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
        return httpx.Response(200, stream=stream)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        client = Client(base_url="http://testserver", sync_http_client=http_client)
        created_events = _track_stream_events_sync(monkeypatch, client)

        with pytest.raises(DifyAgentClientError, match="before cancellation"):
            _ = client.cancel_run_and_wait_sync("run-1")
        assert stream.closed
        assert len(created_events) == 1
        assert inspect.getgeneratorstate(created_events[0]) == inspect.GEN_CLOSED


@pytest.mark.parametrize("close_error", [None, httpx.ReadError])
def test_cancel_run_and_wait_sync_closes_response_when_interrupted(
    monkeypatch: pytest.MonkeyPatch, close_error: type[httpx.HTTPError] | None
) -> None:
    class InterruptingSyncStream(TrackingSyncStream):
        @override
        def __iter__(self) -> Iterator[bytes]:
            yield from self.chunks
            assert not self.closed
            raise KeyboardInterrupt

    stream = InterruptingSyncStream(
        _event_frame(RunStartedEvent(id="1-0", run_id="run-1")),
        close_error=close_error("response close failed") if close_error is not None else None,
    )
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        if request.method == "POST":
            return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
        calls += 1
        assert calls == 1, "interruption must not reconnect the SSE stream"
        return httpx.Response(200, stream=stream)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        client = Client(base_url="http://testserver", sync_http_client=http_client)
        created_events = _track_stream_events_sync(monkeypatch, client)

        expected_error = KeyboardInterrupt if close_error is None else DifyAgentStreamError
        with pytest.raises(expected_error):
            _ = client.cancel_run_and_wait_sync("run-1")
        assert stream.closed
        assert len(created_events) == 1
        assert inspect.getgeneratorstate(created_events[0]) == inspect.GEN_CLOSED
        assert calls == 1


def test_cancel_run_and_wait_async_returns_cancelled_terminal() -> None:
    stream = OpenAsyncStream(_event_frame(RunCancelledEvent(id="2-0", run_id="run-1")))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
        if request.url.path == "/runs/run-1":
            return httpx.Response(200, json=_run_status_json("running"))
        assert request.url.params["after"] == "1-0"
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)
        event = await client.cancel_run_and_wait("run-1", after="1-0")
        assert event.type == "run_cancelled"
        assert stream.closed
        await http_client.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("terminal_event", [_run_succeeded_event(), _run_failed_event("failed")])
def test_cancel_run_and_wait_async_closes_response_on_unexpected_terminal(terminal_event: RunEvent) -> None:
    stream = OpenAsyncStream(_event_frame(terminal_event))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            with pytest.raises(DifyAgentClientError, match="before cancellation"):
                await client.cancel_run_and_wait("run-1")
            assert stream.closed

    asyncio.run(scenario())


@pytest.mark.parametrize("close_error", [None, httpx.ReadError])
def test_cancel_run_and_wait_async_closes_response_when_cancelled(close_error: type[httpx.HTTPError] | None) -> None:
    async def scenario() -> None:
        waiting = asyncio.Event()

        class WaitingAsyncStream(TrackingAsyncStream):
            @override
            async def __aiter__(self) -> AsyncIterator[bytes]:
                for chunk in self.chunks:
                    yield chunk
                waiting.set()
                await asyncio.Event().wait()

        stream = WaitingAsyncStream(
            _event_frame(RunStartedEvent(id="1-0", run_id="run-1")),
            close_error=close_error("response close failed") if close_error is not None else None,
        )
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            if request.method == "POST":
                return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
            calls += 1
            assert calls == 1, "task cancellation must not reconnect the SSE stream"
            return httpx.Response(200, stream=stream)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            task = asyncio.create_task(client.cancel_run_and_wait("run-1"))
            await asyncio.wait_for(waiting.wait(), timeout=1)
            assert not stream.closed
            task.cancel()
            expected_error = asyncio.CancelledError if close_error is None else DifyAgentStreamError
            with pytest.raises(expected_error):
                await task
            assert stream.closed
            assert calls == 1

    asyncio.run(scenario())


def test_cancel_run_and_wait_async_replays_when_cursor_already_points_to_cancelled_event() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, json={"run_id": "run-1", "status": "cancelled"})
        if request.url.path == "/runs/run-1":
            return httpx.Response(200, json=_run_status_json("cancelled"))
        assert request.url.params["after"] == "0-0"
        return httpx.Response(200, content=_event_frame(RunCancelledEvent(id="4-0", run_id="run-1")))

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)
        event = await client.cancel_run_and_wait("run-1", after="4-0")
        assert event.id == "4-0"
        await http_client.aclose()

    asyncio.run(scenario())


def test_sync_binding_file_methods_post_dtos_and_parse_responses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/execution-bindings/files/list":
            payload = cast(dict[str, object], json.loads(request.content))
            assert payload["path"] == "."
            assert payload["backend_binding_ref"] == "binding-ref"
            return httpx.Response(200, json={"path": ".", "entries": [], "truncated": False})
        if request.url.path == "/execution-bindings/files/read":
            payload = cast(dict[str, object], json.loads(request.content))
            assert payload["path"] == "note.txt"
            assert payload["max_bytes"] == 128
            return httpx.Response(
                200, json={"path": "note.txt", "size": 5, "truncated": False, "binary": False, "text": "hello"}
            )
        if request.url.path == "/execution-bindings/files/download":
            _assert_binding_download_timeout(request)
            payload = cast(dict[str, object], json.loads(request.content))
            assert payload["path"] == "report.txt"
            return httpx.Response(
                200,
                json={"reference": "dify-file-ref:file-1"},
            )
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    client = Client(base_url="http://testserver", sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)))

    listing = client.list_binding_files_sync("binding-ref", ".")
    preview = client.read_binding_file_sync("binding-ref", "note.txt", max_bytes=128)
    downloaded = client.download_binding_file_sync(_binding_file_download_request())

    assert isinstance(listing, BindingFileListResponse)
    assert listing.path == "."
    assert isinstance(preview, BindingFileReadResponse)
    assert preview.text == "hello"
    assert isinstance(downloaded, BindingFileDownloadResponse)
    assert downloaded.reference == "dify-file-ref:file-1"


def test_async_binding_file_methods_post_dtos_and_parse_responses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/execution-bindings/files/list":
            return httpx.Response(200, json={"path": ".", "entries": [], "truncated": False})
        if request.url.path == "/execution-bindings/files/read":
            payload = cast(dict[str, object], json.loads(request.content))
            assert payload["max_bytes"] == 262144
            return httpx.Response(
                200, json={"path": "note.txt", "size": 5, "truncated": False, "binary": False, "text": "hello"}
            )
        if request.url.path == "/execution-bindings/files/download":
            _assert_binding_download_timeout(request, expected=123.5)
            return httpx.Response(200, json={"reference": "dify-file-ref:file-1"})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(
            base_url="http://testserver",
            binding_file_download_timeout=123.5,
            async_http_client=http_client,
        )

        listing = await client.list_binding_files("binding-ref", ".")
        preview = await client.read_binding_file("binding-ref", "note.txt")
        downloaded = await client.download_binding_file(_binding_file_download_request())

        assert listing.path == "."
        assert preview.text == "hello"
        assert downloaded.reference == "dify-file-ref:file-1"
        await http_client.aclose()

    asyncio.run(scenario())


def test_sync_execution_binding_client_uses_private_binding_routes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = cast(dict[str, object], json.loads(request.content))
        if request.url.path == "/execution-bindings":
            assert payload["binding_id"] == "binding-1"
            assert payload["home_snapshot_ref"] == "home-ref"
            return httpx.Response(201, json={"binding_ref": "backend-binding", "workspace_ref": "backend-workspace"})
        assert request.url.path == "/execution-bindings/destroy"
        assert payload == {
            "binding_ref": "backend-binding",
            "destroy_workspace": True,
            "workspace_ref": "backend-workspace",
        }
        return httpx.Response(204)

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    allocation = client.create_execution_binding_sync(
        CreateExecutionBindingRequest(
            tenant_id="tenant-1",
            agent_id="agent-1",
            binding_id="binding-1",
            workspace_id="workspace-1",
            existing_workspace_ref=None,
            home_snapshot_ref="home-ref",
        )
    )
    client.destroy_execution_binding_sync(
        DestroyExecutionBindingRequest(
            binding_ref=allocation.binding_ref,
            workspace_ref=allocation.workspace_ref,
            destroy_workspace=True,
        )
    )

    assert allocation.binding_ref == "backend-binding"


def _create_home_snapshot_from_binding_request() -> CreateHomeSnapshotFromBindingRequest:
    return CreateHomeSnapshotFromBindingRequest(
        tenant_id="tenant-1",
        agent_id="agent-1",
        home_snapshot_id="home-2",
        backend_binding_ref="binding-ref",
    )


def test_sync_home_snapshot_client_parses_checkpoint_and_delete() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            if request.url.path == "/home-snapshots/from-binding":
                assert json.loads(request.content) == _create_home_snapshot_from_binding_request().model_dump(
                    mode="json"
                )
                return httpx.Response(201, json={"snapshot_ref": "team/home 1"})
            assert request.url.path == "/home-snapshots/delete"
            assert json.loads(request.content) == {"snapshot_ref": "team/home 1"}
            return httpx.Response(204)
        raise AssertionError(request.url)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(base_url="http://testserver", sync_http_client=http_client)

    created = client.create_home_snapshot_from_binding_sync(_create_home_snapshot_from_binding_request())
    client.delete_home_snapshot_sync(created.snapshot_ref)

    assert created.snapshot_ref == "team/home 1"
    http_client.close()


def test_async_home_snapshot_client_parses_checkpoint_and_delete() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            if request.url.path == "/home-snapshots/from-binding":
                return httpx.Response(201, json={"snapshot_ref": "team/home 1"})
            assert request.url.path == "/home-snapshots/delete"
            return httpx.Response(204)
        raise AssertionError(request.url)

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)

        created = await client.create_home_snapshot_from_binding(_create_home_snapshot_from_binding_request())
        await client.delete_home_snapshot(created.snapshot_ref)

        assert created.snapshot_ref == "team/home 1"
        await http_client.aclose()

    asyncio.run(scenario())


def test_home_snapshot_client_maps_sync_validation_and_async_http_errors() -> None:
    sync_http_client = httpx.Client(transport=httpx.MockTransport(lambda _request: httpx.Response(200, json={})))
    sync_client = Client(
        base_url="http://testserver",
        sync_http_client=sync_http_client,
    )

    with pytest.raises(DifyAgentValidationError):
        _ = sync_client.create_home_snapshot_from_binding_sync(_create_home_snapshot_from_binding_request())
    sync_http_client.close()

    async def scenario() -> None:
        http_client = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(502, json={"detail": {"code": "backend_failed"}})
            )
        )
        client = Client(base_url="http://testserver", async_http_client=http_client)

        with pytest.raises(DifyAgentHTTPError) as exc_info:
            _ = await client.create_home_snapshot_from_binding(_create_home_snapshot_from_binding_request())
        assert exc_info.value.status_code == 502
        assert exc_info.value.detail == {"code": "backend_failed"}
        await http_client.aclose()

    asyncio.run(scenario())


def test_sync_download_binding_file_rejects_missing_reference() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/execution-bindings/files/download":
            raise AssertionError(f"unexpected request: {request.method} {request.url}")
        return httpx.Response(
            200,
            json={},
        )

    client = Client(base_url="http://testserver", sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)))

    with pytest.raises(DifyAgentValidationError):
        _ = client.download_binding_file_sync(_binding_file_download_request())


def test_sync_binding_file_methods_map_invalid_json_to_validation_error() -> None:
    responses = iter([httpx.Response(200, text="not-json"), httpx.Response(404, json={"detail": "missing"})])

    def handler(_request: httpx.Request) -> httpx.Response:
        return next(responses)

    client = Client(base_url="http://testserver", sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)))

    with pytest.raises(DifyAgentValidationError):
        _ = client.list_binding_files_sync("binding-ref", ".")

    with pytest.raises(DifyAgentHTTPError) as http_error:
        _ = client.read_binding_file_sync("binding-ref", "missing.txt")
    assert http_error.value.status_code == 404


def test_error_mapping_and_create_run_input_validation() -> None:
    responses = iter(
        [
            httpx.Response(404, json={"detail": "run not found"}),
            httpx.Response(422, json={"detail": "invalid"}),
            httpx.Response(500, json={"detail": "boom"}),
        ]
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return next(responses)

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(DifyAgentNotFoundError) as not_found:
        _ = client.get_run_sync("missing")
    assert not_found.value.status_code == 404
    assert not_found.value.detail == "run not found"

    with pytest.raises(DifyAgentValidationError) as validation:
        _ = client.get_run_sync("bad")
    assert validation.value.status_code == 422

    with pytest.raises(DifyAgentHTTPError) as server_error:
        _ = client.get_run_sync("bad")
    assert server_error.value.status_code == 500

    with pytest.raises(DifyAgentValidationError):
        _ = client.create_run_sync({"unknown": "field"})  # pyright: ignore[reportArgumentType]


def test_http_timeout_maps_to_client_timeout_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(DifyAgentTimeoutError):
        _ = client.get_run_sync("run-1")


def test_create_run_is_not_retried_after_timeout() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectTimeout("cannot connect", request=request)

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(DifyAgentTimeoutError):
        _ = client.create_run_sync(CreateRunRequest.model_validate(_create_run_payload()))
    assert attempts == 1


@pytest.mark.parametrize("chunk_size", [1, 3, 8, 64])
def test_sse_line_decoder_is_independent_of_chunk_boundaries(chunk_size: int) -> None:
    data_line = "data: a\x85b\u2028c\u2029d"
    text = f"id: 1\r\n{data_line}\r\r: keepalive\n\npartial"
    decoder = client_module._SSELineDecoder()

    lines: list[str] = []
    for start in range(0, len(text), chunk_size):
        lines.extend(decoder.decode(text[start : start + chunk_size]))

    assert lines == ["id: 1", data_line, "", ": keepalive", ""]
    assert decoder.flush() == ["partial"]
    assert decoder.flush() == []


@pytest.mark.parametrize("line", ["", "data: ok"])
def test_sse_line_decoder_flushes_a_trailing_cr_at_eof(line: str) -> None:
    decoder = client_module._SSELineDecoder()

    assert decoder.decode(line + "\r") == []
    assert decoder.decode("") == []
    assert decoder.flush() == [line]
    assert decoder.flush() == []


def test_sync_sse_parser_supports_comments_multiline_data_and_id_fill() -> None:
    payload = RUN_EVENT_ADAPTER.dump_json(RunStartedEvent(run_id="run-1"), exclude={"id"}).decode()
    before_type, after_type = payload.split('"type"', maxsplit=1)
    body = f': keepalive\nid: 5-0\nevent: run_started\ndata: {before_type}\ndata: "type"{after_type}\n\n'

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["after"] == "0-0"
        return httpx.Response(200, content=body)

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", until_terminal=False, reconnect=False))

    assert [event.id for event in events] == ["5-0"]
    assert [event.type for event in events] == ["run_started"]


@pytest.mark.parametrize("separator", ["\x85", "\u2028", "\u2029"])
def test_sync_sse_parser_preserves_unicode_line_separators(separator: str) -> None:
    error = f"before{separator}after"
    body = _event_frame(_run_failed_event(error))

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", reconnect=False))

    assert len(events) == 1
    assert isinstance(events[0], RunFailedEvent)
    assert events[0].data.error == error


def test_stream_events_stops_after_terminal_event() -> None:
    calls = 0
    body = "".join(
        [
            _event_frame(RunStartedEvent(id="1-0", run_id="run-1")),
            _event_frame(_run_succeeded_event()),
        ]
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=body)

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", reconnect_delay_seconds=0))

    assert [event.type for event in events] == ["run_started", "run_succeeded"]
    assert calls == 1


def test_stream_events_stops_after_cancelled_terminal_event() -> None:
    calls = 0
    body = "".join(
        [
            _event_frame(RunStartedEvent(id="1-0", run_id="run-1")),
            _event_frame(RunCancelledEvent(id="2-0", run_id="run-1")),
        ]
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=body)

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", reconnect_delay_seconds=0))

    assert [event.type for event in events] == ["run_started", "run_cancelled"]
    assert calls == 1


def test_stream_events_does_not_reconnect_after_terminal_when_until_terminal_is_false() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=_event_frame(_run_succeeded_event()))

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", until_terminal=False, reconnect_delay_seconds=0))

    assert [event.type for event in events] == ["run_succeeded"]
    assert calls == 1


def test_stream_events_does_not_reconnect_after_terminal_transport_error() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=DisconnectingSyncStream(_event_frame(_run_succeeded_event())))

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", until_terminal=False, reconnect_delay_seconds=0))

    assert [event.type for event in events] == ["run_succeeded"]
    assert calls == 1


def test_stream_events_reconnects_from_latest_event_id() -> None:
    seen_after: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_after.append(request.url.params["after"])
        if len(seen_after) == 1:
            return httpx.Response(
                200,
                stream=DisconnectingSyncStream(_event_frame(RunStartedEvent(id="1-0", run_id="run-1"))),
            )
        return httpx.Response(200, content=_event_frame(_run_succeeded_event()))

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", reconnect_delay_seconds=0))

    assert seen_after == ["0-0", "1-0"]
    assert [event.type for event in events] == ["run_started", "run_succeeded"]


def test_stream_events_reconnects_after_http_5xx_response() -> None:
    seen_after: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_after.append(request.url.params["after"])
        if len(seen_after) == 1:
            return httpx.Response(503, json={"detail": "temporarily unavailable"})
        return httpx.Response(200, content=_event_frame(_run_succeeded_event()))

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", reconnect_delay_seconds=0))

    assert seen_after == ["0-0", "0-0"]
    assert [event.type for event in events] == ["run_succeeded"]


def test_stream_events_raises_when_reconnects_are_exhausted() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=DisconnectingSyncStream())

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(DifyAgentStreamError):
        _ = list(client.stream_events_sync("run-1", max_reconnects=1, reconnect_delay_seconds=0))
    assert calls == 2


def test_stream_events_resets_reconnect_budget_after_each_delivered_event() -> None:
    """A proxy that drops every connection must not fail a run that keeps resuming."""
    seen_after: list[str] = []
    progress_events = 5

    def handler(request: httpx.Request) -> httpx.Response:
        seen_after.append(request.url.params["after"])
        index = len(seen_after)
        if index <= progress_events:
            return httpx.Response(
                200,
                stream=DisconnectingSyncStream(_event_frame(RunStartedEvent(id=f"{index}-0", run_id="run-1"))),
            )
        return httpx.Response(200, content=_event_frame(_run_succeeded_event(event_id=f"{index}-0")))

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", max_reconnects=1, reconnect_delay_seconds=0))

    assert seen_after == ["0-0", "1-0", "2-0", "3-0", "4-0", "5-0"]
    assert [event.type for event in events] == ["run_started"] * progress_events + ["run_succeeded"]


def test_stream_events_still_bounds_consecutive_reconnects_after_progress() -> None:
    """Only a delivered event restores spent retries; comment-only heartbeats do not."""
    seen_after: list[str] = []
    progress_event = RunStartedEvent(id="1-0", run_id="run-1")

    def handler(request: httpx.Request) -> httpx.Response:
        seen_after.append(request.url.params["after"])
        assert len(seen_after) <= 4, "heartbeats must not restore the reconnect budget"
        if len(seen_after) == 2:
            return httpx.Response(
                200,
                stream=DisconnectingSyncStream(_event_frame(progress_event)),
            )
        return httpx.Response(200, stream=DisconnectingSyncStream(": keepalive\n\n"))

    events: list[RunEvent] = []
    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        client = Client(base_url="http://testserver", sync_http_client=http_client)
        with pytest.raises(DifyAgentStreamError, match="^SSE stream reconnect attempts exhausted$"):
            for event in client.stream_events_sync("run-1", max_reconnects=2, reconnect_delay_seconds=0):
                events.append(event)

    assert seen_after == ["0-0", "0-0", "1-0", "1-0"]
    assert events == [progress_event]


def test_stream_events_default_reconnect_budget_is_finite() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content="")

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(DifyAgentStreamError, match="reconnect attempts exhausted"):
        _ = list(client.stream_events_sync("run-1", reconnect_delay_seconds=0))
    assert calls == 4


def test_stream_events_enforces_total_timeout_before_connecting() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content="")

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
        _ = list(client.stream_events_sync("run-1", timeout_seconds=0))
    assert calls == 0


class _QuietHTTPRequestHandler(BaseHTTPRequestHandler):
    @override
    def log_message(self, format: str, *args: object) -> None:
        del format, args


@contextmanager
def _serve_http(handler: type[BaseHTTPRequestHandler]) -> Generator[str]:
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("heartbeat", [False, True])
def test_stream_events_times_out_during_idle_read(sync: bool, heartbeat: bool) -> None:
    disconnected = Event()
    heartbeat_sent = Event()
    requests = 0

    class Handler(_QuietHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal requests
            requests += 1
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            try:
                self.wfile.write(_event_frame(RunStartedEvent(id="1-0", run_id="run-1")).encode())
                self.wfile.flush()
                if heartbeat:
                    time.sleep(0.4)
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    heartbeat_sent.set()
                self.connection.settimeout(2)
                if not self.connection.recv(1):
                    disconnected.set()
            except (BrokenPipeError, ConnectionResetError):
                disconnected.set()
            except TimeoutError:
                return

    max_elapsed = 0.9 if heartbeat else 1.2

    async def consume_async() -> None:
        async with httpx.AsyncClient(trust_env=False) as http:
            client = Client(base_url=url, async_http_client=http, stream_timeout=None)
            async with aclosing(
                client.stream_events("run-1", timeout_seconds=0.6, reconnect_delay_seconds=0)
            ) as events:
                start = time.monotonic()
                assert (await anext(events)).type == "run_started"
                with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
                    _ = await anext(events)
                assert 0.5 <= time.monotonic() - start < max_elapsed
                assert not heartbeat or heartbeat_sent.is_set()
                assert await asyncio.to_thread(disconnected.wait, 1)

    with _serve_http(Handler) as url:
        if sync:
            with httpx.Client(trust_env=False) as http:
                client = Client(base_url=url, sync_http_client=http, stream_timeout=None)
                with closing(
                    client.stream_events_sync("run-1", timeout_seconds=0.6, reconnect_delay_seconds=0)
                ) as events:
                    start = time.monotonic()
                    assert next(events).type == "run_started"
                    with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
                        _ = next(events)
                    assert 0.5 <= time.monotonic() - start < max_elapsed
                    assert not heartbeat or heartbeat_sent.is_set()
                    assert disconnected.wait(1)
        else:
            asyncio.run(consume_async())
        assert requests == 1


@pytest.mark.parametrize("sync", [True, False])
def test_timed_stream_releases_pool_while_error_body_keeps_arriving(sync: bool) -> None:
    sending_error = Event()
    sse_requests = 0

    class Handler(_QuietHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal sse_requests
            if self.path == "/health":
                self.send_response(204)
                self.end_headers()
                return
            sse_requests += 1
            self.send_response(503)
            self.end_headers()
            try:
                for _ in range(200):
                    self.wfile.write(b"retry later")
                    sending_error.set()
                    time.sleep(0.01)
            except (BrokenPipeError, ConnectionResetError):
                return

    async def consume_async() -> None:
        async with httpx.AsyncClient(trust_env=False, limits=httpx.Limits(max_connections=1)) as http:
            client = Client(base_url=url, async_http_client=http)
            async with aclosing(
                client.stream_events("run-1", timeout_seconds=0.2, reconnect_delay_seconds=0)
            ) as events:
                with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
                    _ = await anext(events)
            assert sending_error.is_set()
            assert (await http.get(f"{url}/health", timeout=0.5)).status_code == 204

    with _serve_http(Handler) as url:
        if sync:
            with httpx.Client(trust_env=False, limits=httpx.Limits(max_connections=1)) as http:
                client = Client(base_url=url, sync_http_client=http)
                with closing(
                    client.stream_events_sync("run-1", timeout_seconds=0.2, reconnect_delay_seconds=0)
                ) as events:
                    with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
                        _ = next(events)
                assert sending_error.is_set()
                assert http.get(f"{url}/health", timeout=0.5).status_code == 204
        else:
            asyncio.run(consume_async())
        assert sse_requests == 1


@pytest.mark.parametrize("sync", [True, False])
def test_stream_events_reconnects_on_read_timeout_before_deadline(monkeypatch: pytest.MonkeyPatch, sync: bool) -> None:
    now = 0.0
    calls = 0
    seen_timeouts: list[dict[str, float | None]] = []
    stream_timeout = httpx.Timeout(None, connect=5.0, read=0.5, write=2.0)
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls, now
        calls += 1
        seen_timeouts.append(cast(dict[str, float | None], request.extensions["timeout"]))
        if calls == 1:
            now = 0.5
            raise httpx.ReadTimeout("stream stalled", request=request)
        return httpx.Response(200, content=_event_frame(_run_succeeded_event()))

    async def consume_async() -> list[RunEvent]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = Client(base_url="http://testserver", async_http_client=http, stream_timeout=stream_timeout)
            return [
                event async for event in client.stream_events("run-1", timeout_seconds=2.0, reconnect_delay_seconds=0)
            ]

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            client = Client(base_url="http://testserver", sync_http_client=http, stream_timeout=stream_timeout)
            events = list(client.stream_events_sync("run-1", timeout_seconds=2.0, reconnect_delay_seconds=0))
        assert seen_timeouts == [
            {"connect": 2.0, "read": 0.5, "write": 2.0, "pool": 2.0},
            {"connect": 1.5, "read": 0.5, "write": 1.5, "pool": 1.5},
        ]
    else:
        events = asyncio.run(consume_async())

    assert calls == 2
    assert [event.type for event in events] == ["run_succeeded"]


@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize(("reconnect", "max_reconnects"), [(False, 3), (True, 0), (True, 3)])
def test_stream_events_read_timeout_at_deadline_does_not_reconnect(
    monkeypatch: pytest.MonkeyPatch,
    sync: bool,
    reconnect: bool,
    max_reconnects: int,
) -> None:
    now = 0.0
    calls = 0
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls, now
        calls += 1
        now = 1.0
        raise httpx.ReadTimeout("stream stalled", request=request)

    async def consume_async() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = Client(base_url="http://testserver", async_http_client=http)
            with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
                _ = [
                    event
                    async for event in client.stream_events(
                        "run-1",
                        reconnect=reconnect,
                        max_reconnects=max_reconnects,
                        reconnect_delay_seconds=0,
                        timeout_seconds=1.0,
                    )
                ]

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            client = Client(base_url="http://testserver", sync_http_client=http)
            with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
                _ = list(
                    client.stream_events_sync(
                        "run-1",
                        reconnect=reconnect,
                        max_reconnects=max_reconnects,
                        reconnect_delay_seconds=0,
                        timeout_seconds=1.0,
                    )
                )
    else:
        asyncio.run(consume_async())

    assert calls == 1


def test_timed_sync_error_body_reads_gzip_404_and_reconnects_503() -> None:
    class ChunkedBytesStream(httpx.SyncByteStream):
        def __init__(self, *chunks: bytes) -> None:
            self.chunks = chunks
            self.closed = False

        @override
        def __iter__(self) -> Iterator[bytes]:
            yield from self.chunks

        @override
        def close(self) -> None:
            self.closed = True

    compressed_404 = gzip.compress(json.dumps({"detail": "run not found"}).encode())
    not_found_stream = ChunkedBytesStream(compressed_404[:10], compressed_404[10:])
    not_found_calls = 0

    def not_found_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal not_found_calls
        not_found_calls += 1
        return httpx.Response(
            404,
            headers={"Content-Encoding": "gzip", "Content-Type": "application/json"},
            stream=not_found_stream,
        )

    with httpx.Client(transport=httpx.MockTransport(not_found_handler)) as http:
        client = Client(base_url="http://testserver", sync_http_client=http)
        with pytest.raises(DifyAgentNotFoundError) as exc_info:
            _ = list(client.stream_events_sync("run-1", timeout_seconds=1.0, reconnect_delay_seconds=0))
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "run not found"
    assert not_found_stream.closed
    assert not_found_calls == 1

    error_body = json.dumps({"detail": "temporarily unavailable"}).encode()
    unavailable_stream = ChunkedBytesStream(error_body[:12], error_body[12:])
    retry_calls = 0

    def retry_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal retry_calls
        retry_calls += 1
        if retry_calls == 1:
            return httpx.Response(503, headers={"Content-Type": "application/json"}, stream=unavailable_stream)
        return httpx.Response(200, content=_event_frame(_run_succeeded_event()))

    with httpx.Client(transport=httpx.MockTransport(retry_handler)) as http:
        client = Client(base_url="http://testserver", sync_http_client=http)
        events = list(client.stream_events_sync("run-1", timeout_seconds=1.0, reconnect_delay_seconds=0))
    assert unavailable_stream.closed
    assert retry_calls == 2
    assert [event.type for event in events] == ["run_succeeded"]


@pytest.mark.parametrize("close_error_cls", [httpx.CloseError, httpx.ReadTimeout])
def test_timed_sync_error_body_timeout_takes_precedence_over_close_error(
    monkeypatch: pytest.MonkeyPatch, close_error_cls: type[httpx.HTTPError]
) -> None:
    now = 0.0
    calls = 0
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)

    def advance_past_deadline() -> None:
        nonlocal now
        now = 1.0

    stream = TrackingSyncStream(
        "retry later",
        close_error=close_error_cls("response close failed"),
        on_chunk=advance_past_deadline,
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, stream=stream)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        client = Client(base_url="http://testserver", sync_http_client=http)
        with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout") as exc_info:
            _ = list(
                client.stream_events_sync(
                    "run-1",
                    timeout_seconds=1.0,
                    max_reconnects=0,
                    reconnect_delay_seconds=0,
                )
            )

    assert exc_info.value.__suppress_context__ is True
    assert exc_info.value.__cause__ is None
    assert stream.closed
    assert calls == 1


@pytest.mark.parametrize("timeout_seconds", [None, 1.0])
@pytest.mark.parametrize(
    ("close_error_cls", "expected_error"),
    [
        (httpx.CloseError, DifyAgentStreamError),
        (httpx.ReadTimeout, DifyAgentTimeoutError),
    ],
)
def test_sync_error_body_keyboard_interrupt_with_close_error_does_not_reconnect(
    timeout_seconds: float | None,
    close_error_cls: type[httpx.HTTPError],
    expected_error: type[DifyAgentClientError],
) -> None:
    class InterruptingErrorSyncStream(TrackingSyncStream):
        @override
        def __iter__(self) -> Iterator[bytes]:
            raise KeyboardInterrupt

    stream = InterruptingErrorSyncStream(close_error=close_error_cls("response close failed"))
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, stream=stream)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        client = Client(base_url="http://testserver", sync_http_client=http)
        with pytest.raises(expected_error):
            _ = list(
                client.stream_events_sync(
                    "run-1",
                    timeout_seconds=timeout_seconds,
                    reconnect_delay_seconds=0,
                )
            )

    assert stream.closed
    assert calls == 1


@pytest.mark.parametrize("close_error_cls", [httpx.ReadError, httpx.ReadTimeout])
def test_async_stream_events_idle_timeout_takes_precedence_over_close_error(
    close_error_cls: type[httpx.HTTPError],
) -> None:
    class BlockingAsyncStream(TrackingAsyncStream):
        @override
        async def __aiter__(self) -> AsyncIterator[bytes]:
            for chunk in self.chunks:
                yield chunk
            await asyncio.Event().wait()

    stream = BlockingAsyncStream(
        _event_frame(RunStartedEvent(id="1-0", run_id="run-1")),
        close_error=close_error_cls("response close failed"),
    )
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = Client(base_url="http://testserver", async_http_client=http)
            async with aclosing(
                client.stream_events("run-1", timeout_seconds=0.05, reconnect_delay_seconds=0)
            ) as events:
                assert (await anext(events)).type == "run_started"
                with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
                    _ = await anext(events)

    asyncio.run(scenario())
    assert stream.closed
    assert calls == 1


def test_async_stream_events_does_not_cancel_caller_work_between_yields() -> None:
    stream = OpenAsyncStream(_event_frame(RunStartedEvent(id="1-0", run_id="run-1")))
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = Client(base_url="http://testserver", async_http_client=http)
            async with aclosing(
                client.stream_events("run-1", timeout_seconds=0.05, reconnect_delay_seconds=0)
            ) as events:
                assert (await anext(events)).type == "run_started"
                assert not stream.closed
                await asyncio.sleep(0.08)
                assert not stream.closed
                await events.aclose()

    asyncio.run(scenario())
    assert stream.closed
    assert calls == 1


def test_timed_stream_discards_owned_client_created_after_close(monkeypatch: pytest.MonkeyPatch) -> None:
    started = Event()
    release = Event()
    closed = Event()
    requests: list[httpx.Request] = []

    class Transport(httpx.MockTransport):
        @override
        def close(self) -> None:
            closed.set()

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200)

    http = httpx.Client(transport=Transport(handler))

    def create_client(**kwargs: object) -> httpx.Client:
        started.set()
        assert release.wait(2)
        return http

    monkeypatch.setattr(client_module.httpx, "Client", create_client)
    try:
        with Client(base_url="http://testserver") as client:
            with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
                next(client.stream_events_sync("run-1", timeout_seconds=0.2))
            assert started.is_set()
    finally:
        release.set()
    assert closed.wait(1)
    assert http.is_closed
    assert requests == []


def test_timed_stream_preserves_request_context() -> None:
    request_id = ContextVar("request_id", default="missing")
    seen: list[str] = []

    def hook(_request: httpx.Request) -> None:
        seen.append(request_id.get())

    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=_event_frame(_run_succeeded_event())))
    with httpx.Client(transport=transport, event_hooks={"request": [hook]}) as http:
        client = Client(base_url="http://testserver", sync_http_client=http)
        token = request_id.set("trace-1")
        try:
            assert next(client.stream_events_sync("run-1", timeout_seconds=1)).type == "run_succeeded"
        finally:
            request_id.reset(token)
    assert seen == ["trace-1"]


@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("stop_reason", ["cancel", "timeout"])
def test_stream_events_observes_caller_stop_on_heartbeat(
    monkeypatch: pytest.MonkeyPatch, sync: bool, stop_reason: str
) -> None:
    now = 0.0
    stopped = False
    chunks_delivered = 0
    calls = 0
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)

    def on_heartbeat_chunk() -> None:
        nonlocal chunks_delivered, now, stopped
        chunks_delivered += 1
        if stop_reason == "cancel":
            stopped = True
        else:
            now = 1.0

    stream: OpenSyncStream | OpenAsyncStream = (
        OpenSyncStream(": keepalive\n\n", on_chunk=on_heartbeat_chunk)
        if sync
        else OpenAsyncStream(": keepalive\n\n", on_chunk=on_heartbeat_chunk)
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=stream)

    expected_error = DifyAgentStreamError if stop_reason == "cancel" else DifyAgentTimeoutError
    expected_message = "cancelled by the caller" if stop_reason == "cancel" else "exceeded its timeout"

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            with pytest.raises(expected_error, match=expected_message):
                _ = [
                    event
                    async for event in client.stream_events(
                        "run-1",
                        should_stop=lambda: stopped,
                        timeout_seconds=1,
                        reconnect_delay_seconds=0,
                    )
                ]

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", sync_http_client=http_client)
            with pytest.raises(expected_error, match=expected_message):
                _ = list(
                    client.stream_events_sync(
                        "run-1",
                        should_stop=lambda: stopped,
                        timeout_seconds=1,
                        reconnect_delay_seconds=0,
                    )
                )
    else:
        asyncio.run(scenario())

    assert chunks_delivered == 1
    assert stream.closed
    assert calls == 1


@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("stop_reason", ["cancel", "timeout"])
def test_stream_events_finishes_cleanly_at_eof_after_last_event(
    monkeypatch: pytest.MonkeyPatch, sync: bool, stop_reason: str
) -> None:
    now = 0.0
    stopped = False
    calls = 0
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)
    body = _event_frame(RunStartedEvent(id="1-0", run_id="run-1")) + ": trailing\r"
    stream: TrackingSyncStream | TrackingAsyncStream = TrackingSyncStream(body) if sync else TrackingAsyncStream(body)

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=stream, headers={"content-type": "text/event-stream"})

    def trigger_stop() -> None:
        nonlocal now, stopped
        if stop_reason == "cancel":
            stopped = True
        else:
            now = 1.0

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            async with aclosing(
                client.stream_events(
                    "run-1",
                    reconnect=False,
                    should_stop=lambda: stopped,
                    timeout_seconds=1,
                )
            ) as events:
                assert (await anext(events)).type == "run_started"
                trigger_stop()
                assert [event.type async for event in events] == []

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", sync_http_client=http_client)
            events = client.stream_events_sync(
                "run-1",
                reconnect=False,
                should_stop=lambda: stopped,
                timeout_seconds=1,
            )
            try:
                assert next(events).type == "run_started"
                trigger_stop()
                assert [event.type for event in events] == []
            finally:
                events.close()
    else:
        asyncio.run(scenario())

    assert stream.closed
    assert calls == 1


@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("stop_reason", ["cancel", "timeout", None])
@pytest.mark.parametrize("frame_ending", ["\n", "\r"])
def test_stream_events_checks_stop_between_buffered_events(
    monkeypatch: pytest.MonkeyPatch, sync: bool, stop_reason: str | None, frame_ending: str
) -> None:
    now = 0.0
    stopped = False
    calls = 0
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)
    body = _event_frame(RunStartedEvent(id="1-0", run_id="run-1")) + _event_frame(_run_succeeded_event())
    body = body[:-1] + frame_ending
    if sync:
        stream: TrackingSyncStream | TrackingAsyncStream = (
            OpenSyncStream(body) if frame_ending == "\n" else TrackingSyncStream(body)
        )
    else:
        stream = OpenAsyncStream(body) if frame_ending == "\n" else TrackingAsyncStream(body)

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=stream, headers={"content-type": "text/event-stream"})

    def stop_after_first_event() -> None:
        nonlocal now, stopped
        if stop_reason == "cancel":
            stopped = True
        elif stop_reason == "timeout":
            now = 1.0

    expected_error = DifyAgentStreamError if stop_reason == "cancel" else DifyAgentTimeoutError
    expected_message = "cancelled by the caller" if stop_reason == "cancel" else "exceeded its timeout"

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            async with aclosing(
                client.stream_events("run-1", should_stop=lambda: stopped, timeout_seconds=1, reconnect_delay_seconds=0)
            ) as events:
                assert (await anext(events)).type == "run_started"
                stop_after_first_event()
                if stop_reason is None:
                    assert [event.type async for event in events] == ["run_succeeded"]
                else:
                    with pytest.raises(expected_error, match=expected_message):
                        _ = await anext(events)
                    assert stream.closed

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", sync_http_client=http_client)
            events = client.stream_events_sync(
                "run-1", should_stop=lambda: stopped, timeout_seconds=1, reconnect_delay_seconds=0
            )
            try:
                assert next(events).type == "run_started"
                stop_after_first_event()
                if stop_reason is None:
                    assert [event.type for event in events] == ["run_succeeded"]
                else:
                    with pytest.raises(expected_error, match=expected_message):
                        _ = next(events)
                    assert stream.closed
            finally:
                events.close()
    else:
        asyncio.run(scenario())

    assert stream.closed
    assert calls == 1


@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("stop_reason", ["cancel", "timeout"])
@pytest.mark.parametrize("close_error_cls", [httpx.CloseError, httpx.ReadTimeout])
def test_stream_events_preserves_stop_error_when_response_close_fails(
    monkeypatch: pytest.MonkeyPatch,
    sync: bool,
    stop_reason: str,
    close_error_cls: type[httpx.HTTPError],
) -> None:
    now = 0.0
    cancel_once = False
    calls = 0
    monkeypatch.setattr(client_module.time, "monotonic", lambda: now)
    body = _event_frame(RunStartedEvent(id="1-0", run_id="run-1")) + _event_frame(
        _run_failed_event("synthetic failure")
    )
    close_error = close_error_cls("response close failed")
    stream: OpenSyncStream | OpenAsyncStream = (
        OpenSyncStream(body, close_error=close_error) if sync else OpenAsyncStream(body, close_error=close_error)
    )

    def should_stop() -> bool:
        nonlocal cancel_once
        if cancel_once:
            cancel_once = False
            return True
        return False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=stream, headers={"content-type": "text/event-stream"})

    expected_error = DifyAgentStreamError if stop_reason == "cancel" else DifyAgentTimeoutError
    expected_message = "cancelled by the caller" if stop_reason == "cancel" else "exceeded its timeout"
    max_reconnects = 3 if stop_reason == "cancel" else 0

    def trigger_stop() -> None:
        nonlocal cancel_once, now
        if stop_reason == "cancel":
            cancel_once = True
        else:
            now = 1.0

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            async with aclosing(
                client.stream_events(
                    "run-1",
                    should_stop=should_stop,
                    timeout_seconds=1,
                    max_reconnects=max_reconnects,
                    reconnect_delay_seconds=0,
                )
            ) as events:
                assert (await anext(events)).type == "run_started"
                trigger_stop()
                with pytest.raises(expected_error, match=expected_message):
                    _ = await anext(events)
                assert stream.closed

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", sync_http_client=http_client)
            events = client.stream_events_sync(
                "run-1",
                should_stop=should_stop,
                timeout_seconds=1,
                max_reconnects=max_reconnects,
                reconnect_delay_seconds=0,
            )
            try:
                assert next(events).type == "run_started"
                trigger_stop()
                with pytest.raises(expected_error, match=expected_message):
                    _ = next(events)
                assert stream.closed
            finally:
                events.close()
    else:
        asyncio.run(scenario())

    assert calls == 1


def test_malformed_sse_frame_does_not_reconnect() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content="data: not-json\n\n")

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(DifyAgentStreamError):
        _ = list(client.stream_events_sync("run-1", reconnect_delay_seconds=0))
    assert calls == 1


@pytest.mark.parametrize(
    "terminal_event",
    [_run_succeeded_event(), _run_failed_event("failed"), RunCancelledEvent(id="2-0", run_id="run-1")],
)
@pytest.mark.parametrize("close_error", [None, httpx.ReadError, httpx.StreamError, httpx.ReadTimeout])
@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("timeout_seconds", [None, 1.0])
def test_stream_events_yields_terminal_event(
    terminal_event: RunEvent,
    close_error: type[httpx.HTTPError | httpx.StreamError] | None,
    sync: bool,
    timeout_seconds: float | None,
) -> None:
    stream_type = OpenSyncStream if sync else OpenAsyncStream
    stream = stream_type(
        _event_frame(terminal_event),
        close_error=close_error("response close failed") if close_error is not None else None,
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)

        async with aclosing(client.stream_events("run-1", timeout_seconds=timeout_seconds)) as events:
            assert await anext(events) == terminal_event
            assert stream.closed
            with pytest.raises(StopAsyncIteration):
                _ = await anext(events)
        await http_client.aclose()

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", sync_http_client=http_client)
            with closing(client.stream_events_sync("run-1", timeout_seconds=timeout_seconds)) as events:
                assert next(events) == terminal_event
                assert stream.closed
                with pytest.raises(StopIteration):
                    _ = next(events)
    else:
        asyncio.run(scenario())


@pytest.mark.parametrize("sync", [True, False])
def test_stream_events_closes_response_when_the_iterator_is_closed(sync: bool) -> None:
    stream: OpenSyncStream | OpenAsyncStream = (
        OpenSyncStream(_event_frame(RunStartedEvent(id="1-0", run_id="run-1")))
        if sync
        else OpenAsyncStream(_event_frame(RunStartedEvent(id="1-0", run_id="run-1")))
    )
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, stream=stream))

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=transport) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            events = client.stream_events("run-1")
            assert (await anext(events)).type == "run_started"
            assert not stream.closed
            await events.aclose()
            assert stream.closed

    if sync:
        with httpx.Client(transport=transport) as http_client:
            client = Client(base_url="http://testserver", sync_http_client=http_client)
            events = client.stream_events_sync("run-1")
            assert next(events).type == "run_started"
            assert not stream.closed
            events.close()
            assert stream.closed
    else:
        asyncio.run(scenario())


@pytest.mark.parametrize("exit_method", ["close", "throw"])
@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("timeout_seconds", [None, 1.0])
@pytest.mark.parametrize(
    ("close_error", "expected_error"),
    [
        (httpx.ReadError, DifyAgentStreamError),
        (httpx.StreamError, DifyAgentStreamError),
        (httpx.ReadTimeout, DifyAgentTimeoutError),
    ],
)
def test_stream_events_does_not_reconnect_when_interrupted_close_fails(
    exit_method: str,
    close_error: type[httpx.HTTPError | httpx.StreamError],
    expected_error: type[DifyAgentClientError],
    sync: bool,
    timeout_seconds: float | None,
) -> None:
    stream_type = OpenSyncStream if sync else OpenAsyncStream
    stream = stream_type(
        _event_frame(RunStartedEvent(id="1-0", run_id="run-1")),
        close_error=close_error("response close failed"),
    )
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert calls == 1, "caller-driven iterator exit must not reconnect the SSE stream"
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            async with aclosing(
                client.stream_events("run-1", reconnect_delay_seconds=0, timeout_seconds=timeout_seconds)
            ) as events:
                assert (await anext(events)).type == "run_started"
                assert not stream.closed
                with pytest.raises(expected_error):
                    if exit_method == "close":
                        await events.aclose()
                    else:
                        await events.athrow(ValueError("caller stopped"))
                assert stream.closed
                assert calls == 1

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", sync_http_client=http_client)
            with closing(
                client.stream_events_sync("run-1", reconnect_delay_seconds=0, timeout_seconds=timeout_seconds)
            ) as events:
                assert next(events).type == "run_started"
                assert not stream.closed
                with pytest.raises(expected_error):
                    if exit_method == "close":
                        events.close()
                    else:
                        events.throw(ValueError("caller stopped"))
                assert stream.closed
                assert calls == 1
    else:
        asyncio.run(scenario())


def test_async_stream_events_enforces_total_timeout_before_connecting() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content="")

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)

            with pytest.raises(DifyAgentTimeoutError, match="exceeded its timeout"):
                _ = [event async for event in client.stream_events("run-1", timeout_seconds=0)]

    asyncio.run(scenario())

    assert calls == 0


@pytest.mark.parametrize("stream_kind", ["eof", "disconnect"])
@pytest.mark.parametrize("sync", [True, False])
def test_stream_events_consumes_response_after_terminal_without_reconnecting(
    stream_kind: str,
    sync: bool,
) -> None:
    terminal_event = _run_succeeded_event()
    trailing_event = RunStartedEvent(id="3-0", run_id="run-1")
    frames = (_event_frame(terminal_event), _event_frame(trailing_event))
    stream: TrackingSyncStream | DisconnectingSyncStream | TrackingAsyncStream | DisconnectingAsyncStream
    if sync:
        stream = TrackingSyncStream(*frames) if stream_kind == "eof" else DisconnectingSyncStream(*frames)
    else:
        stream = TrackingAsyncStream(*frames) if stream_kind == "eof" else DisconnectingAsyncStream(*frames)
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            async with aclosing(client.stream_events("run-1", until_terminal=False)) as events:
                assert await anext(events) == terminal_event
                assert not stream.closed
                assert await anext(events) == trailing_event
                assert not stream.closed
                with pytest.raises(StopAsyncIteration):
                    _ = await anext(events)
                assert stream.closed
                assert calls == 1

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", sync_http_client=http_client)
            with closing(client.stream_events_sync("run-1", until_terminal=False)) as events:
                assert next(events) == terminal_event
                assert not stream.closed
                assert next(events) == trailing_event
                assert not stream.closed
                with pytest.raises(StopIteration):
                    _ = next(events)
                assert stream.closed
                assert calls == 1
    else:
        asyncio.run(scenario())


@pytest.mark.parametrize("sync", [True, False])
def test_stream_events_until_terminal_false_surfaces_caller_close_error_after_terminal(sync: bool) -> None:
    terminal_event = _run_succeeded_event()
    close_error = httpx.ReadError("response close failed")
    stream: OpenSyncStream | OpenAsyncStream = (
        OpenSyncStream(_event_frame(terminal_event), close_error=close_error)
        if sync
        else OpenAsyncStream(_event_frame(terminal_event), close_error=close_error)
    )
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert calls == 1, "caller-driven close after terminal must not reconnect the SSE stream"
        return httpx.Response(200, stream=stream)

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            async with aclosing(
                client.stream_events("run-1", until_terminal=False, reconnect_delay_seconds=0)
            ) as events:
                assert await anext(events) == terminal_event
                assert not stream.closed
                with pytest.raises(DifyAgentStreamError):
                    await events.aclose()
                assert stream.closed
                assert calls == 1

    if sync:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", sync_http_client=http_client)
            with closing(client.stream_events_sync("run-1", until_terminal=False, reconnect_delay_seconds=0)) as events:
                assert next(events) == terminal_event
                assert not stream.closed
                with pytest.raises(DifyAgentStreamError):
                    events.close()
                assert stream.closed
                assert calls == 1
    else:
        asyncio.run(scenario())


def test_async_stream_events_reconnects_from_latest_event_after_transport_error() -> None:
    seen_after: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_after.append(request.url.params["after"])
        if len(seen_after) == 1:
            return httpx.Response(
                200,
                stream=DisconnectingAsyncStream(_event_frame(RunStartedEvent(id="1-0", run_id="run-1"))),
            )
        return httpx.Response(200, content=_event_frame(_run_succeeded_event()))

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)

        events = [event async for event in client.stream_events("run-1", reconnect_delay_seconds=0)]

        assert seen_after == ["0-0", "1-0"]
        assert [event.type for event in events] == ["run_started", "run_succeeded"]
        await http_client.aclose()

    asyncio.run(scenario())


def test_async_stream_events_resets_reconnect_budget_after_each_delivered_event() -> None:
    seen_after: list[str] = []
    progress_events = 5

    def handler(request: httpx.Request) -> httpx.Response:
        seen_after.append(request.url.params["after"])
        index = len(seen_after)
        if index <= progress_events:
            return httpx.Response(
                200,
                stream=DisconnectingAsyncStream(_event_frame(RunStartedEvent(id=f"{index}-0", run_id="run-1"))),
            )
        return httpx.Response(200, content=_event_frame(_run_succeeded_event(event_id=f"{index}-0")))

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)

        events = [event async for event in client.stream_events("run-1", max_reconnects=1, reconnect_delay_seconds=0)]

        assert seen_after == ["0-0", "1-0", "2-0", "3-0", "4-0", "5-0"]
        assert [event.type for event in events] == ["run_started"] * progress_events + ["run_succeeded"]
        await http_client.aclose()

    asyncio.run(scenario())


def test_async_stream_events_still_bounds_consecutive_reconnects_after_progress() -> None:
    """Only a delivered event restores spent retries; comment-only heartbeats do not."""
    seen_after: list[str] = []
    progress_event = RunStartedEvent(id="1-0", run_id="run-1")

    def handler(request: httpx.Request) -> httpx.Response:
        seen_after.append(request.url.params["after"])
        assert len(seen_after) <= 4, "heartbeats must not restore the reconnect budget"
        if len(seen_after) == 2:
            return httpx.Response(
                200,
                stream=DisconnectingAsyncStream(_event_frame(progress_event)),
            )
        return httpx.Response(200, stream=DisconnectingAsyncStream(": keepalive\n\n"))

    async def scenario() -> None:
        events: list[RunEvent] = []
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = Client(base_url="http://testserver", async_http_client=http_client)
            with pytest.raises(DifyAgentStreamError, match="^SSE stream reconnect attempts exhausted$"):
                async for event in client.stream_events("run-1", max_reconnects=2, reconnect_delay_seconds=0):
                    events.append(event)

        assert seen_after == ["0-0", "0-0", "1-0", "1-0"]
        assert events == [progress_event]

    asyncio.run(scenario())


def test_async_stream_events_reconnects_after_eof_before_terminal() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, content="")

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)

        with pytest.raises(DifyAgentStreamError, match="reconnect attempts exhausted"):
            _ = [
                event
                async for event in client.stream_events(
                    "run-1",
                    max_reconnects=1,
                    reconnect_delay_seconds=0,
                )
            ]

        assert calls == 2
        await http_client.aclose()

    asyncio.run(scenario())


def test_async_sse_parser_preserves_unicode_line_separators() -> None:
    error = "next-line:\x85line-separator:\u2028paragraph-separator:\u2029done"
    body = _event_frame(_run_failed_event(error))

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)

        events = [event async for event in client.stream_events("run-1")]

        assert len(events) == 1
        assert isinstance(events[0], RunFailedEvent)
        assert events[0].data.error == error
        await http_client.aclose()

    asyncio.run(scenario())


def test_async_stream_events_reconnects_after_http_5xx_response() -> None:
    seen_after: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_after.append(request.url.params["after"])
        if len(seen_after) == 1:
            return httpx.Response(502, json={"detail": "bad gateway"})
        return httpx.Response(200, content=_event_frame(_run_succeeded_event()))

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)

        events = [event async for event in client.stream_events("run-1", reconnect_delay_seconds=0)]

        assert seen_after == ["0-0", "0-0"]
        assert [event.type for event in events] == ["run_succeeded"]
        await http_client.aclose()

    asyncio.run(scenario())


def test_stream_timeout_can_reconnect_until_terminal() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("stream stalled", request=request)
        return httpx.Response(200, content=_event_frame(_run_succeeded_event()))

    client = Client(
        base_url="http://testserver",
        sync_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    events = list(client.stream_events_sync("run-1", reconnect_delay_seconds=0))

    assert calls == 2
    assert [event.type for event in events] == ["run_succeeded"]


def test_sync_home_snapshot_client_parses_null_snapshot_ref() -> None:
    """A backend that cannot snapshot reports explicit null; the client must
    preserve it instead of failing or fabricating a ref."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/home-snapshots/from-binding"
        return httpx.Response(201, json={"snapshot_ref": None})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = Client(base_url="http://testserver", sync_http_client=http_client)

    created = client.create_home_snapshot_from_binding_sync(_create_home_snapshot_from_binding_request())

    assert created.snapshot_ref is None
    http_client.close()


def test_async_home_snapshot_client_parses_null_snapshot_ref() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/home-snapshots/from-binding"
        return httpx.Response(201, json={"snapshot_ref": None})

    async def scenario() -> None:
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = Client(base_url="http://testserver", async_http_client=http_client)

        created = await client.create_home_snapshot_from_binding(_create_home_snapshot_from_binding_request())

        assert created.snapshot_ref is None
        await http_client.aclose()

    asyncio.run(scenario())
