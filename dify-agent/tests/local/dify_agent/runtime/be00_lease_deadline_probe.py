"""Measure native Agent wait and deadline behavior against a disposable Local sandbox.

The model is deterministic. The runtime capability, shellctl Binding and
RuntimeLease, and AgentRunRunner are real. The pre-run hold is a fixture for
queue time, not an implementation of a scheduler queue.
"""

import asyncio
import json
import os
from dataclasses import dataclass, field
from time import monotonic
from types import ModuleType
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict
from pydantic_ai import RunContext
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ModelRequest, ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from pydantic_ai.toolsets import FunctionToolset

from dify_agent.layers.dify_plugin import llm_layer
from dify_agent.protocol.schemas import CreateRunRequest, RunComposition, RunFailedEvent, RunFailureType, RunLayerSpec
from dify_agent.runtime.call_delivery import CallDeliveryChannel
from dify_agent.runtime.context import Deps, Services
from dify_agent.runtime.event_sink import InMemoryRunEventSink, RunFinalizationResult, TerminalRunEvent
from dify_agent.runtime.modules import REGISTRY
from dify_agent.runtime.runner import AgentRunRunner
from dify_agent.runtime_backend.local import LocalExecutionBindingBackend
from dify_agent.runtime_backend.noop import NoopHomeSnapshotBackend
from dify_agent.runtime_backend.protocols import (
    ExecutionBindingCreateSpec,
    ExecutionBindingDestroySpec,
    RuntimeBackendProfile,
    RuntimeLease,
)


_MODULE = "be00_lease_probe"
_RUN_LIMIT = 1.4
_WAIT_LIMIT = 0.06


@dataclass
class Evidence:
    case: str
    origin: float = field(default_factory=monotonic)
    rows: list[dict[str, object]] = field(default_factory=list)
    active_leases: int = 0

    def record(self, event: str, **details: object) -> None:
        self.rows.append(
            {
                "event": event,
                "elapsed_s": round(monotonic() - self.origin, 4),
                "active_leases": self.active_leases,
                **details,
            }
        )


class ObservedLocalBackend(LocalExecutionBindingBackend):
    """Measure successful lease acquisition and cleanup without replacing either."""

    def __init__(self, *, endpoint: str, auth_token: str, evidence: Evidence) -> None:
        super().__init__(endpoint=endpoint, auth_token=auth_token)
        self.evidence = evidence

    async def acquire(self, binding_ref: str) -> RuntimeLease:
        lease = await super().acquire(binding_ref)
        self.evidence.active_leases += 1
        self.evidence.record("lease_acquired")
        return lease

    async def release(self, lease: RuntimeLease) -> None:
        await super().release(lease)
        self.evidence.active_leases -= 1
        self.evidence.record("lease_released")


class ObservedSink(InMemoryRunEventSink):
    """Capture whether the real runner releases a lease before finalization."""

    def __init__(self, evidence: Evidence) -> None:
        super().__init__()
        self.evidence = evidence

    async def finalize_run(self, event: TerminalRunEvent) -> RunFinalizationResult:
        assert self.evidence.active_leases == 0, "Native runner finalized before the real lease was released"
        self.evidence.record("run_finalized", terminal_event=event.type)
        return await super().finalize_run(event)


def fixture_module(evidence: Evidence, channel: CallDeliveryChannel) -> ModuleType:
    """Make a native Toolset that uses the same delivery contract as the Console probe."""

    class Config(BaseModel):
        model_config = ConfigDict(extra="forbid")

    class State(BaseModel):
        model_config = ConfigDict(extra="forbid")

    async def probe_wait(ctx: RunContext[Deps]) -> dict[str, object]:
        assert ctx.deps.resources.leases.get("runtime") is not None
        assert evidence.active_leases == 1
        evidence.record("wait_started")
        result = await channel.wait("A", timeout=_WAIT_LIMIT)
        assert result.kind == "timeout"
        assert evidence.active_leases == 1
        evidence.record("wait_timed_out_child_still_active")
        if evidence.case == "run_deadline":
            evidence.record("parent_kept_waiting")
            await asyncio.Event().wait()
        await channel.finish_call("A", event_id="a-result", status="succeeded", output="child result")
        delivery = await channel.wait("A")
        assert delivery.kind == "terminal" and delivery.event.output == "child result"
        evidence.record("child_terminal_read_after_wait_timeout")
        return {"kind": delivery.kind}

    class Toolset(FunctionToolset[Deps]):
        def __init__(self, name: str):
            super().__init__(id=name)
            self.add_function(probe_wait)

    module = ModuleType(_MODULE)
    module.Config, module.State, module.Toolset = Config, State, Toolset
    return module


def request(backend_binding_ref: str) -> CreateRunRequest:
    return CreateRunRequest(
        composition=RunComposition(
            layers=[
                RunLayerSpec(
                    name="execution_context",
                    config={
                        "tenant_id": "be00-isolated",
                        "user_id": "be00-fixture",
                        "user_from": "account",
                        "app_id": "be00-isolated",
                        "agent_mode": "agent_app",
                        "invoke_from": "debugger",
                    },
                ),
                RunLayerSpec(name="llm", config={"plugin_id": "openai", "model_provider": "openai", "model": "be00"}),
                RunLayerSpec(name="prompt", config={"user": "Run the controlled BE-00 fixture."}),
                RunLayerSpec(name="runtime", config={"backend_binding_ref": backend_binding_ref}),
                RunLayerSpec(name=_MODULE),
            ]
        )
    )


async def model_stream(messages, _info):
    if isinstance(messages[-1], ModelRequest) and any(isinstance(p, ToolReturnPart) for p in messages[-1].parts):
        yield "normal completion"
    else:
        yield {0: DeltaToolCall(name="probe_wait", json_args="{}", tool_call_id="be00-wait")}


async def exercise(endpoint: str, auth_token: str, case: str) -> dict[str, object]:
    evidence = Evidence(case)
    backend = ObservedLocalBackend(endpoint=endpoint, auth_token=auth_token, evidence=evidence)
    suffix = uuid4().hex
    binding = await backend.create_binding(
        ExecutionBindingCreateSpec("be00-isolated", "be00-fixture", f"probe-b-{suffix}", f"probe-w-{suffix}", None)
    )
    channel = CallDeliveryChannel()
    await channel.register_call("A")
    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            services = Services(
                plugin_daemon_http_client=client,
                dify_api_http_client=client,
                runtime_backend_profile=RuntimeBackendProfile(NoopHomeSnapshotBackend(), backend),
            )
            sink = ObservedSink(evidence)
            runner = AgentRunRunner(
                sink=sink,
                request=request(binding.binding_ref),
                run_id=suffix,
                services=services,
                registry={**REGISTRY, _MODULE: fixture_module(evidence, channel)},
                run_timeout_seconds=_RUN_LIMIT,
            )
            evidence.record("fixture_queue_started")
            if case == "run_deadline":
                await asyncio.sleep(_RUN_LIMIT + 0.12)
                assert not sink.events and evidence.active_leases == 0
            evidence.record("runner_dispatched", wall_limit_s=_RUN_LIMIT)
            try:
                await runner.run()
            except UsageLimitExceeded:
                assert case == "run_deadline"
            else:
                assert case == "ordinary_wait"
            if case == "run_deadline":
                outcome = sink.events[suffix][-1]
                assert isinstance(outcome, RunFailedEvent)
                assert outcome.data.error_type == RunFailureType.AGENT_RUN_LIMIT_EXCEEDED
                assert (await channel.wait("A", timeout=0)).kind == "timeout"
            else:
                assert sink.statuses[suffix] == "succeeded"
        reattached = await backend.acquire(binding.binding_ref)
        await backend.release(reattached)
        evidence.record("binding_still_reacquirable")
        return {"case": case, "run_id": suffix, "status": sink.statuses[suffix], "events": evidence.rows}
    finally:
        await backend.destroy_binding(ExecutionBindingDestroySpec(binding.binding_ref, True, binding.workspace_ref))


async def main() -> None:
    if os.environ.get("BE00_ISOLATED_FIXTURE") != "1":
        raise SystemExit("Run only in a disposable Local sandbox with BE00_ISOLATED_FIXTURE=1")
    endpoint = os.environ["BE00_LEASE_ENDPOINT"]
    if urlsplit(endpoint).hostname not in {"127.0.0.1", "localhost", "local_sandbox"}:
        raise SystemExit("Expected a loopback Local sandbox or the dedicated Local sandbox container")
    auth_token = os.environ["BE00_LEASE_TOKEN"]
    original_model = llm_layer.Capability.build_model
    llm_layer.Capability.build_model = lambda _self, _deps: FunctionModel(stream_function=model_stream)
    try:
        results = [await exercise(endpoint, auth_token, case) for case in ("ordinary_wait", "run_deadline")]
    finally:
        llm_layer.Capability.build_model = original_model
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), timeout=35))
