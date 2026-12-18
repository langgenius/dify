"""BE-00 capacity evidence through native PydanticAI tools and nested Calls.

The run-held semaphore deliberately models the unsafe policy. The alternative
releases only an executing-step slot around CallDeliveryChannel.wait and
reacquires it before the tool returns. Logical run owners are counted
separately: these tests acquire no sandbox/runtime lease and prove no lease
release, cross-process scheduling, or production quota policy.
"""

import asyncio
import json
from dataclasses import dataclass, field

from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.toolsets import FunctionToolset

from dify_agent.runtime.call_delivery import CallDeliveryChannel, CallTerminalEvent, CallTerminalStatus, TerminalResult

_ROOT_A = "root:A#1"
_CHILD_B = "root:A#1/B#1"
_NESTED_A = "root:A#1/B#1/A#2"
_RUNS = (_ROOT_A, _CHILD_B, _NESTED_A)
_CHILDREN = {_ROOT_A: _CHILD_B, _CHILD_B: _NESTED_A}
_PARENTS = {child: parent for parent, child in _CHILDREN.items()}
_TEST_DEADLINE_SECONDS = 3


@dataclass
class _ExecutionSlots:
    quota: int
    holders: set[str] = field(default_factory=set)
    peak: int = 0
    acquisitions: dict[str, int] = field(default_factory=dict)
    releases: dict[str, int] = field(default_factory=dict)
    blocked: dict[str, asyncio.Event] = field(default_factory=lambda: {run: asyncio.Event() for run in _RUNS})
    semaphore: asyncio.Semaphore = field(init=False)

    def __post_init__(self) -> None:
        self.semaphore = asyncio.Semaphore(self.quota)

    async def acquire(self, run_id: str) -> None:
        assert run_id not in self.holders
        if self.semaphore.locked():
            self.blocked[run_id].set()
        await self.semaphore.acquire()
        self.holders.add(run_id)
        self.acquisitions[run_id] = self.acquisitions.get(run_id, 0) + 1
        self.peak = max(self.peak, len(self.holders))
        assert len(self.holders) <= self.quota

    def release(self, run_id: str) -> None:
        if run_id in self.holders:
            self.holders.remove(run_id)
            self.releases[run_id] = self.releases.get(run_id, 0) + 1
            self.semaphore.release()


@dataclass
class _NestedRuns:
    quota: int
    release_on_wait: bool
    fail_leaf: bool = False
    slots: _ExecutionSlots = field(init=False)
    agents: dict[str, Agent[None, str]] = field(init=False)
    tasks: dict[str, asyncio.Task[str]] = field(default_factory=dict)
    channels: dict[str, CallDeliveryChannel] = field(
        default_factory=lambda: {parent: CallDeliveryChannel() for parent in _CHILDREN}
    )
    waiting: dict[str, asyncio.Event] = field(default_factory=lambda: {parent: asyncio.Event() for parent in _CHILDREN})
    model_entered: dict[str, asyncio.Event] = field(default_factory=lambda: {run: asyncio.Event() for run in _RUNS})
    model_requests: dict[str, int] = field(default_factory=dict)
    live_run_owners: set[str] = field(default_factory=set)
    peak_live_run_owners: int = 0
    released_for_wait: set[str] = field(default_factory=set)
    release_leaf: asyncio.Event = field(default_factory=asyncio.Event)

    def __post_init__(self) -> None:
        self.slots = _ExecutionSlots(self.quota)
        self.agents = {run_id: self._agent(run_id) for run_id in _RUNS}

    def start_root(self) -> asyncio.Task[str]:
        task = asyncio.create_task(self._run(_ROOT_A), name=_ROOT_A)
        self.tasks[_ROOT_A] = task
        return task

    def _agent(self, run_id: str) -> Agent[None, str]:
        tools = FunctionToolset[None](id=f"capacity:{run_id}")
        child_id = _CHILDREN.get(run_id)
        if child_id is not None:

            @tools.tool_plain
            async def delegate() -> str:
                """Start the configured independent child and return its Call identity."""
                assert child_id is not None
                await self.channels[run_id].register_call(child_id)
                self.tasks[child_id] = asyncio.create_task(self._run(child_id), name=child_id)
                return child_id

            @tools.tool_plain
            async def wait(call_id: str) -> str:
                """Wait for this branch's child, optionally releasing executing-step capacity."""
                assert call_id == child_id
                self.waiting[run_id].set()
                if self.release_on_wait:
                    self.slots.release(run_id)
                    self.released_for_wait.add(run_id)
                result = await self.channels[run_id].wait(call_id, timeout=None)
                if self.release_on_wait:
                    await self.slots.acquire(run_id)
                assert isinstance(result, TerminalResult)
                return f"{result.event.status.value}: {result.event.output}"

        async def model(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            self.model_requests[run_id] = self.model_requests.get(run_id, 0) + 1
            self.model_entered[run_id].set()
            if child_id is None:
                await self.release_leaf.wait()
                if self.fail_leaf:
                    raise RuntimeError("nested A model failed")
                return ModelResponse(parts=[TextPart("nested A evidence")])
            returns = [
                part
                for message in messages
                if isinstance(message, ModelRequest)
                for part in message.parts
                if isinstance(part, ToolReturnPart)
            ]
            if not returns:
                return ModelResponse(parts=[ToolCallPart("delegate", {}, tool_call_id=f"{run_id}:delegate")])
            if returns[-1].tool_name == "delegate":
                assert returns[-1].content == child_id
                return ModelResponse(parts=[ToolCallPart("wait", {"call_id": child_id}, tool_call_id=f"{run_id}:wait")])
            assert returns[-1].tool_name == "wait"
            return ModelResponse(parts=[TextPart(f"{run_id} received {returns[-1].content}")])

        return Agent(FunctionModel(model), name=run_id, deps_type=type(None), toolsets=[tools])

    async def _run(self, run_id: str) -> str:
        """Keep the logical run lifetime separate from executing-step reservations."""
        self.live_run_owners.add(run_id)
        self.peak_live_run_owners = max(self.peak_live_run_owners, len(self.live_run_owners))
        status = CallTerminalStatus.FAILED
        output = "run failed before producing output"
        try:
            await self.slots.acquire(run_id)
            result = await self.agents[run_id].run(f"Execute nested branch {run_id}")
            output = result.output
            status = CallTerminalStatus.SUCCEEDED
            return output
        except asyncio.CancelledError:
            status = CallTerminalStatus.CANCELLED
            output = "cancelled during the capacity probe"
            raise
        except Exception as exc:
            output = str(exc)
            raise
        finally:
            self.slots.release(run_id)
            self.live_run_owners.discard(run_id)
            own_channel = self.channels.get(run_id)
            if own_channel is not None:
                await own_channel.close_parent("finished" if status == CallTerminalStatus.SUCCEEDED else "stopped")
            parent_id = _PARENTS.get(run_id)
            if parent_id is not None:
                await self.channels[parent_id].finish_call(
                    run_id, event_id=f"{run_id}:terminal", status=status, output=output
                )

    async def cancel_and_join(self) -> None:
        for task in self.tasks.values():
            if not task.done():
                task.cancel()
        await asyncio.wait_for(
            asyncio.gather(*self.tasks.values(), return_exceptions=True), timeout=_TEST_DEADLINE_SECONDS
        )


async def _holding_run_slots_probe(quota: int) -> dict[str, object]:
    """All holders wait on descendants that cannot acquire the same run-held semaphore."""
    probe = _NestedRuns(quota=quota, release_on_wait=False)
    root = probe.start_root()
    blocked_child = _RUNS[quota]
    try:
        await asyncio.wait_for(
            asyncio.gather(
                probe.slots.blocked[blocked_child].wait(),
                *(probe.waiting[owner].wait() for owner in _RUNS[:quota]),
            ),
            timeout=_TEST_DEADLINE_SECONDS,
        )
        assert probe.slots.holders == set(_RUNS[:quota])
        assert probe.slots.semaphore.locked()
        assert not probe.model_entered[blocked_child].is_set()
        assert not root.done()
        assert probe.live_run_owners == set(_RUNS[: quota + 1])
        assert probe.released_for_wait == set()
        # Every holder is at a native wait tool, and the child that could resolve
        # the branch cannot acquire capacity. No elapsed-time guess is involved.
        assert all(not probe.tasks[owner].done() for owner in probe.live_run_owners)
        evidence: dict[str, object] = {
            "quota": quota,
            "policy": "run_held",
            "outcome": "deadlock_observed",
            "blocked_run": blocked_child,
            "slot_holders": sorted(probe.slots.holders),
            "live_run_owners": sorted(probe.live_run_owners),
            "model_requests": dict(probe.model_requests),
            "real_sandbox_leases_measured": False,
        }
    finally:
        await probe.cancel_and_join()
    assert probe.slots.holders == set()
    assert probe.live_run_owners == set()
    assert probe.slots.acquisitions == probe.slots.releases
    return {**evidence, "cleanup_slot_count": 0, "cleanup_run_owner_count": 0}


async def _releasing_step_slots_probe(quota: int, *, fail_leaf: bool = False) -> dict[str, object]:
    """Waiting frees execution capacity while both ancestors remain live run owners."""
    probe = _NestedRuns(quota=quota, release_on_wait=True, fail_leaf=fail_leaf)
    root = probe.start_root()
    try:
        await asyncio.wait_for(
            asyncio.gather(
                probe.model_entered[_NESTED_A].wait(),
                *(event.wait() for event in probe.waiting.values()),
            ),
            timeout=_TEST_DEADLINE_SECONDS,
        )
        assert probe.slots.holders == {_NESTED_A}
        assert probe.released_for_wait == {_ROOT_A, _CHILD_B}
        assert probe.live_run_owners == set(_RUNS)
        assert probe.peak_live_run_owners == 3
        owners_during_wait = sorted(probe.live_run_owners)
        probe.release_leaf.set()
        output = await asyncio.wait_for(root, timeout=_TEST_DEADLINE_SECONDS)
        assert ("nested A model failed" if fail_leaf else "nested A evidence") in output
        assert probe.model_requests == {_ROOT_A: 3, _CHILD_B: 3, _NESTED_A: 1}
        assert probe.slots.acquisitions == {_ROOT_A: 2, _CHILD_B: 2, _NESTED_A: 1}
        assert probe.slots.releases == probe.slots.acquisitions
        assert probe.slots.peak <= quota
        assert probe.slots.holders == set()
        assert probe.live_run_owners == set()
        for parent_id, child_id in _CHILDREN.items():
            history = await probe.channels[parent_id].history(child_id)
            assert len(history) == 1 and history[0].kind == "terminal"
        leaf_history = await probe.channels[_CHILD_B].history(_NESTED_A)
        assert isinstance(leaf_history[-1], CallTerminalEvent)
        expected = CallTerminalStatus.FAILED if fail_leaf else CallTerminalStatus.SUCCEEDED
        assert leaf_history[-1].status == expected
        return {
            "quota": quota,
            "policy": "release_step_slot_around_wait",
            "outcome": "model_error_cleaned_up" if fail_leaf else "completed",
            "branch": list(_RUNS),
            "live_run_owners_during_wait": owners_during_wait,
            "peak_step_slots": probe.slots.peak,
            "model_requests": dict(probe.model_requests),
            "slot_acquisitions": dict(probe.slots.acquisitions),
            "slot_releases": dict(probe.slots.releases),
            "cleanup_slot_count": 0,
            "cleanup_run_owner_count": 0,
            "real_sandbox_leases_measured": False,
        }
    finally:
        await probe.cancel_and_join()


def test_run_held_slots_deadlock_at_quota_one() -> None:
    asyncio.run(_holding_run_slots_probe(1))


def test_run_held_slots_deadlock_at_quota_two() -> None:
    asyncio.run(_holding_run_slots_probe(2))


def test_step_slots_complete_at_quota_one() -> None:
    asyncio.run(_releasing_step_slots_probe(1))


def test_step_slots_complete_at_quota_two() -> None:
    asyncio.run(_releasing_step_slots_probe(2))


def test_model_errors_release_slots_at_quota_one() -> None:
    asyncio.run(_releasing_step_slots_probe(1, fail_leaf=True))


def test_model_errors_release_slots_at_quota_two() -> None:
    asyncio.run(_releasing_step_slots_probe(2, fail_leaf=True))


if __name__ == "__main__":
    for quota in (1, 2):
        print(json.dumps(asyncio.run(_holding_run_slots_probe(quota)), sort_keys=True))
        print(json.dumps(asyncio.run(_releasing_step_slots_probe(quota)), sort_keys=True))
        print(json.dumps(asyncio.run(_releasing_step_slots_probe(quota, fail_leaf=True)), sort_keys=True))
