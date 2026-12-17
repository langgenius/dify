"""Native runs own counters; production Redis event writes only persist sealed summaries.

FunctionModel drives the real native toolset/runner. MockTransport is only the
remote core-tools HTTP boundary, and fakeredis executes the normal store's Lua.
Cancellation uses a private real Redis server; these tests do not claim real
provider or deployment coverage.
"""

import asyncio
import hashlib
import pathlib
import shutil
import subprocess
import tempfile

import httpx
import pytest
from fakeredis.aioredis import FakeRedis
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from dify_agent.layers.dify_plugin import llm_layer
from dify_agent.protocol.schemas import (
    CancelRunRequest,
    PydanticAIStreamRunEvent,
    RunCancelledEvent,
    RunFailedEvent,
    RunLayerSpec,
    RunSucceededEvent,
)
from dify_agent.protocol.tool_call_limits import (
    ToolCallLimitSnapshot,
    tool_call_digest,
    unconfirmed_reservation,
    validated_call_limit,
)
from dify_agent.runtime.context import Deps, Services
from dify_agent.runtime.event_sink import InMemoryRunEventSink
from dify_agent.runtime.run_scheduler import RunScheduler
from dify_agent.runtime.runner import AgentRunRunner, AgentRunValidationError
from dify_agent.runtime.tool_call_limits import ToolCallLimitRunUnavailable
from dify_agent.storage.redis_keys import run_record_key
from dify_agent.storage.redis_run_store import RedisRunStore
from tests.local.dify_agent.runtime.test_runner import request


@pytest.fixture
async def cancellation_redis():
    """Use real blocking XREAD cancellation: fakeredis leaves that lock held.

    An optional private Unix-socket Redis process owns no shared port or data.
    Environments without redis-server skip only these native cancellation tests.
    """
    executable = shutil.which("redis-server")
    if executable is None:
        pytest.skip("native cancellation storage tests require redis-server")
    with tempfile.TemporaryDirectory(prefix="agent-limits-", dir="/tmp") as directory:
        address = str(pathlib.Path(directory) / "redis.sock")
        process = subprocess.Popen(
            [executable, "--port", "0", "--unixsocket", address, "--save", "", "--appendonly", "no"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            async with Redis(unix_socket_path=address) as client:
                async with asyncio.timeout(3):
                    ready = False
                    while not ready:
                        try:
                            await client.ping()
                            ready = True
                        except RedisConnectionError:
                            await asyncio.sleep(0.01)
                yield client
        finally:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)


def limited_tools(limit: int = 1) -> RunLayerSpec:
    return RunLayerSpec(
        name="core_tools",
        config={
            "tools": [
                {
                    "provider_type": "builtin",
                    "provider_id": "search",
                    "tool_name": "search",
                    "max_calls_per_run": limit,
                    "parameters_json_schema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                    },
                }
            ],
        },
    )


def native_model(*, fail_after_tool: bool = False, calls: int = 2) -> FunctionModel:
    turns = 0

    async def stream(messages, info):
        nonlocal turns
        turns += 1
        if turns == 1:
            yield {
                i: DeltaToolCall(name="search", json_args='{"query":"example"}', tool_call_id=f"call-{i}")
                for i in range(calls)
            }
        elif fail_after_tool:
            raise RuntimeError("model stopped after tool dispatch")
        else:
            yield "done"

    return FunctionModel(stream_function=stream)


def advance_loop_time(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    """Make the run deadline and its admission callback due on the next loop turn."""
    loop = asyncio.get_running_loop()
    monotonic = loop.time
    monkeypatch.setattr(loop, "time", lambda: monotonic() + seconds)


@pytest.mark.anyio
@pytest.mark.parametrize("first_calls,skip_middle", [(2, False), (3, False), (2, True)])
async def test_structured_output_retry_restores_history_and_explicit_tool_reservations(
    monkeypatch, first_calls, skip_middle
):
    dispatched = []
    summaries = {}
    snapshot = None
    output = RunLayerSpec(
        name="output",
        config={
            "json_schema": {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
        },
    )

    def transport(incoming):
        dispatched.append(incoming)
        return httpx.Response(200, json={"observation": "existing evidence", "messages": [], "metadata": {}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        services = Services(client, client)
        calls_by_attempt = [first_calls, 0, 2] if skip_middle else [first_calls, 2]
        for attempt, calls in enumerate(calls_by_attempt):
            turns = 0

            async def stream(messages, info):
                nonlocal turns
                turns += 1
                assert "search" in {tool.name for tool in info.function_tools}
                if turns == 1 and attempt:
                    returns = [
                        part for message in messages for part in message.parts if isinstance(part, ToolReturnPart)
                    ]
                    assert any(part.tool_call_id == "output-0" for part in returns)
                    assert any(part.content == "existing evidence" for part in returns)
                if calls and turns == 1:
                    yield {
                        i: DeltaToolCall(
                            name="search", json_args='{"query":"example"}', tool_call_id=f"call-{attempt}-{i}"
                        )
                        for i in range(calls)
                    }
                else:
                    if attempt == len(calls_by_attempt) - 1:
                        decisions = [
                            decision
                            for message in messages
                            for part in message.parts
                            if isinstance(part, ToolReturnPart)
                            and part.tool_call_id.startswith(f"call-{attempt}-")
                            and (decision := validated_call_limit(part.metadata)) is not None
                        ]
                        assert sum(decision.execution_status == "executed" for decision in decisions) == 3 - first_calls
                        assert all(decision.limit == 3 and decision.used == 3 for decision in decisions)
                        assert any(decision.reason == "call_limit_reached" for decision in decisions)
                    yield {
                        0: DeltaToolCall(
                            name=info.output_tools[0].name,
                            json_args='{"answer":"done"}',
                            tool_call_id=f"output-{attempt}",
                        )
                    }

            monkeypatch.setattr(
                llm_layer.Capability, "build_model", lambda self, deps: FunctionModel(stream_function=stream)
            )
            incoming = request(
                limited_tools(3), output, snapshot=snapshot, user="correct output" if attempt else "hello"
            )
            incoming.initial_tool_call_limits = summaries
            sink = InMemoryRunEventSink()
            run_id = f"attempt-{attempt}"
            runner = AgentRunRunner(sink=sink, request=incoming, run_id=run_id, services=services)
            await runner.run()
            terminal = sink.events[run_id][-1]
            assert isinstance(terminal, RunSucceededEvent)
            assert terminal.data.output == {"answer": "done"}
            snapshot = terminal.data.session_snapshot
            assert "tool_call_limits" not in snapshot.model_dump_json()
            summaries = terminal.tool_call_limits
            assert next(iter(summaries.values())).used == (3 if attempt == len(calls_by_attempt) - 1 else first_calls)
        assert len(dispatched) == 3


@pytest.mark.anyio
async def test_cancellation_before_runner_entry_preserves_inherited_reservations():
    identity = '["builtin","search","search"]'
    summary = ToolCallLimitSnapshot(tool_identity=identity, limit=3, used=2, call_ids={"a": 1, "b": 2})
    incoming = request(limited_tools(3))
    incoming.initial_tool_call_limits = {tool_call_digest(identity): summary}
    async with httpx.AsyncClient() as client:
        runner = AgentRunRunner(
            sink=InMemoryRunEventSink(), request=incoming, run_id="cancelled", services=Services(client, client)
        )
        runner.close_tool_admission()
        assert runner.terminal_tool_call_limits == incoming.initial_tool_call_limits
        assert runner.terminal_session_snapshot is None


@pytest.mark.anyio
@pytest.mark.parametrize("limit", [1, 4, None])
async def test_inherited_limit_conflict_fails_before_model_execution(monkeypatch, limit):
    identity = '["builtin","search","search"]'
    initial = ToolCallLimitSnapshot(tool_identity=identity, limit=3, used=2, call_ids={"a": 1, "b": 2})
    incoming = request(limited_tools(limit))
    incoming.initial_tool_call_limits = {tool_call_digest(identity): initial}

    def forbidden(*args):
        pytest.fail("conflicting inherited limit must fail before model construction")

    monkeypatch.setattr(llm_layer.Capability, "build_model", forbidden)
    async with httpx.AsyncClient() as client:
        sink = InMemoryRunEventSink()
        runner = AgentRunRunner(sink=sink, request=incoming, run_id="conflicting", services=Services(client, client))
        with pytest.raises(AgentRunValidationError, match="conflicts"):
            await runner.run()
        assert isinstance(sink.events["conflicting"][-1], RunFailedEvent)
        assert runner.terminal_tool_call_limits == incoming.initial_tool_call_limits


@pytest.mark.anyio
@pytest.mark.parametrize("outcome", ["succeeded", "failed", "timeout"])
async def test_native_terminal_snapshot_charges_dispatch_without_live_redis_quota(monkeypatch, outcome):
    dispatched = []

    async def transport(incoming):
        dispatched.append(incoming)
        if outcome == "timeout":
            advance_loop_time(monkeypatch, runner.run_timeout_seconds)
            await asyncio.Event().wait()
        return httpx.Response(200, json={"observation": "result", "messages": [], "metadata": {}})

    monkeypatch.setattr(
        llm_layer.Capability, "build_model", lambda self, deps: native_model(fail_after_tool=outcome == "failed")
    )
    async with FakeRedis() as redis, httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        store = RedisRunStore(redis)
        record = await store.create_run()
        runner = AgentRunRunner(
            sink=store,
            request=request(limited_tools()),
            run_id=record.run_id,
            services=Services(client, client),
            run_timeout_seconds=5,
        )
        if outcome == "succeeded":
            await runner.run()
        else:
            with pytest.raises(UsageLimitExceeded if outcome == "timeout" else RuntimeError):
                await runner.run()
        events = (await store.get_events(record.run_id)).events
        terminal = events[-1]
        assert isinstance(terminal, RunSucceededEvent if outcome == "succeeded" else RunFailedEvent)
        assert len(dispatched) == 1
        assert len(terminal.tool_call_limits) == 1
        summary = next(iter(terminal.tool_call_limits.values()))
        assert summary.used == summary.limit == 1
        assert len(summary.call_ids) == 1
        assert terminal.tool_call_limits == runner.terminal_tool_call_limits
        raw_record = await redis.get(run_record_key(store.prefix, record.run_id))
        assert raw_record is not None and b"tool_call_limits" not in raw_record
        assert len(await redis.keys("*")) == 2  # normal run record and event stream
        if outcome == "timeout":
            missing = unconfirmed_reservation("call-0", terminal.tool_call_limits) or unconfirmed_reservation(
                "call-1", terminal.tool_call_limits
            )
            assert missing is not None and missing.used == 1 and missing.execution_status == "unconfirmed"
        before = terminal.model_dump_json()
        runner.terminal_tool_call_limits.clear()
        assert terminal.model_dump_json() == before


@pytest.mark.anyio
async def test_new_native_runs_with_shared_services_and_restored_history_have_fresh_counters(monkeypatch):
    dispatched = []

    def transport(incoming):
        dispatched.append(incoming)
        return httpx.Response(200, json={"observation": "result", "messages": [], "metadata": {}})

    monkeypatch.setattr(llm_layer.Capability, "build_model", lambda self, deps: native_model())
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        services = Services(client, client)
        snapshot = None
        for run_id in ("first", "second"):
            sink = InMemoryRunEventSink()
            runner = AgentRunRunner(
                sink=sink, request=request(limited_tools(), snapshot=snapshot), run_id=run_id, services=services
            )
            await runner.run()
            snapshot = runner.terminal_session_snapshot
            assert snapshot is not None
            terminal = sink.events[run_id][-1]
            assert isinstance(terminal, RunSucceededEvent)
            assert next(iter(terminal.tool_call_limits.values())).used == 1
            assert "tool_call_limits" not in snapshot.model_dump_json()
        assert len(dispatched) == 2


@pytest.mark.anyio
@pytest.mark.parametrize("stop", ["cancel", "shutdown", "observer_failure", "timeout"])
async def test_owner_closes_admission_before_cancel_cleanup_and_persists_unconfirmed_attempt(
    monkeypatch, stop, cancellation_redis
):
    dispatched = asyncio.Event()
    cleanup_started = asyncio.Event()
    finish_cleanup = asyncio.Event()
    deps_by_run: dict[str, Deps] = {}
    cleanup_denied = []

    def build_model(self, deps):
        deps_by_run[deps.run_id] = deps
        return native_model(calls=1)

    async def transport(incoming):
        dispatched.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            deps = next(iter(deps_by_run.values()))
            with pytest.raises(ToolCallLimitRunUnavailable):
                await deps.tool_call_limit_store.reserve(
                    run_id=deps.run_id, tool_identity="cleanup", tool_call_id="late", limit=3
                )
            cleanup_denied.append(True)
            cleanup_started.set()
            await finish_cleanup.wait()
            # Simulate a provider result arriving during cancellation cleanup.
            return httpx.Response(200, json={"observation": "late result", "messages": [], "metadata": {}})

    monkeypatch.setattr(llm_layer.Capability, "build_model", build_model)
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        redis = cancellation_redis
        store = RedisRunStore(redis)
        scheduler = RunScheduler(
            store=store,
            services=Services(client, client),
            shutdown_grace_seconds=0,
            run_timeout_seconds=5,
        )
        incoming = request(limited_tools(3)).model_copy(update={"idempotency_key": "same-request"})
        record = await scheduler.create_run(incoming)
        supervisor = scheduler.active_tasks[record.run_id]
        await asyncio.wait_for(dispatched.wait(), 2)
        replay = await scheduler.create_run(incoming)
        assert replay.run_id == record.run_id and len(deps_by_run) == 1
        if stop == "observer_failure":
            async with asyncio.timeout(2):
                observers = []
                while not observers:
                    observers = [entry for entry in await redis.client_list() if entry["cmd"] == "xread"]
                    if not observers:
                        await asyncio.sleep(0.01)
            assert await redis.client_unblock(int(observers[0]["id"]), error=True)
            shutdown = None
        elif stop == "timeout":
            advance_loop_time(monkeypatch, scheduler.run_timeout_seconds)
            shutdown = None
        elif stop == "cancel":
            await scheduler.cancel_run(record.run_id, CancelRunRequest(reason="user_stop"))
            shutdown = None
        else:
            shutdown = asyncio.create_task(scheduler.shutdown())
        await asyncio.wait_for(cleanup_started.wait(), 2)
        assert (await store.get_run(record.run_id)).status == "running"
        finish_cleanup.set()
        await asyncio.wait_for(asyncio.gather(supervisor, return_exceptions=True), 2)
        if shutdown is not None:
            await asyncio.wait_for(shutdown, 2)
        events = (await store.get_events(record.run_id)).events
        terminal = events[-1]
        assert isinstance(terminal, RunCancelledEvent if stop == "cancel" else RunFailedEvent)
        assert cleanup_denied == [True]
        assert (
            len(
                [event for event in events if isinstance(event, (RunSucceededEvent, RunFailedEvent, RunCancelledEvent))]
            )
            == 1
        )
        summary = next(iter(terminal.tool_call_limits.values()))
        assert summary.used == 1 and summary.limit == 3
        assert summary.call_ids == {hashlib.sha256(b"call-0").hexdigest(): 1}
        assert not any(
            isinstance(event, PydanticAIStreamRunEvent) and event.data.event_kind == "function_tool_result"
            for event in events
        )
        assert not scheduler.active_tasks
        replay = await scheduler.create_run(incoming) if stop != "shutdown" else await store.get_run(record.run_id)
        assert replay.run_id == record.run_id and len(deps_by_run) == 1
        raw_record = await redis.get(run_record_key(store.prefix, record.run_id))
        assert raw_record is not None and b"tool_call_limits" not in raw_record
