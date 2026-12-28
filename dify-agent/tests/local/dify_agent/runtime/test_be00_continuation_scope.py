"""Executable BE-00 reference for continuation ownership and one active writer.

The execution-context DTO and Call delivery channel are production components.
The ownership/claim ledger below is a test-local reference contract, not a new
API or an existing database capability. It accepts identities already admitted
by the Dify API; it does not verify login, signatures, resource ACLs, or current
authorization itself. Actor kind is explicit, including scheduled Account and
plugin/webhook EndUser execution. Cross-worker admission still requires an
atomic database claim/CAS, owner fencing, and release/reconciliation policy.

Run directly in the pinned Agent environment, optionally with --output PATH.
No pytest dependency, Redis, external provider, or deployment is required.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from enum import StrEnum
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from dify_agent.layers.execution_context.configs import DifyExecutionContextLayerConfig
from dify_agent.runtime.call_delivery import (
    CallDeliveryChannel,
    CallHistoryEvent,
    CallTerminalStatus,
    FeedResult,
    TerminalResult,
    WaitResult,
    WaitTimeout,
)


class ActorKind(StrEnum):
    ACCOUNT = "account"
    END_USER = "end-user"


class EntryPoint(StrEnum):
    AGENT_APP = "agent_app"
    WORKFLOW = "workflow"


class ScopeDeniedError(ValueError):
    """Unknown identities and out-of-scope identities reveal no retained state."""


class ContinuationBusyError(RuntimeError):
    """An authorized context already has one active continuation."""


class ClaimLostError(RuntimeError):
    """A stale claimant cannot publish into a replacement continuation."""


@dataclass(frozen=True, slots=True)
class Actor:
    kind: ActorKind
    id: str


@dataclass(frozen=True, slots=True)
class AgentAppOwner:
    tenant_id: str
    app_id: str
    parent_agent_id: str
    conversation_id: str


@dataclass(frozen=True, slots=True)
class WorkflowOwner:
    tenant_id: str
    app_id: str
    parent_agent_id: str
    workflow_id: str
    workflow_run_id: str
    node_id: str
    node_execution_id: str


type Owner = AgentAppOwner | WorkflowOwner


@dataclass(frozen=True, slots=True)
class ParentAuthority:
    owner: Owner
    actor: Actor
    backend_parent_run_id: str


def _required(value: str | None) -> str:
    """Reject absent admitted fields instead of inferring them from entrypoint labels."""
    if value is None or not value.strip():
        raise ScopeDeniedError("The admitted parent identity is incomplete")
    return value


def admitted_parent(
    context: DifyExecutionContextLayerConfig, *, entrypoint: EntryPoint, backend_run_id: str
) -> ParentAuthority:
    """Project an API-admitted DTO into stable ownership plus current run authority.

    The server chooses entrypoint and backend_run_id; model input supplies
    neither. Actor kind is never inferred from invoke_from. Workflow node ID
    alone cannot address a context: its actual run and node execution are required.
    """
    tenant = _required(context.tenant_id)
    app = _required(context.app_id)
    agent = _required(context.agent_id)
    actor = Actor(ActorKind(_required(context.user_from)), _required(context.user_id))
    if entrypoint == EntryPoint.AGENT_APP:
        if context.agent_mode != "agent_app":
            raise ScopeDeniedError("The admitted parent entrypoint does not match")
        owner: Owner = AgentAppOwner(tenant, app, agent, _required(context.conversation_id))
    else:
        if context.agent_mode not in {"workflow_run", "single_step"}:
            raise ScopeDeniedError("The admitted parent entrypoint does not match")
        owner = WorkflowOwner(
            tenant,
            app,
            agent,
            _required(context.workflow_id),
            _required(context.workflow_run_id),
            _required(context.node_id),
            _required(context.node_execution_id),
        )
    return ParentAuthority(owner, actor, _required(backend_run_id))


@dataclass(frozen=True, slots=True)
class TerminalCall:
    id: str
    parent: ParentAuthority
    context_id: str
    input: str
    output: str
    messages: tuple[str, ...]
    snapshot_id: str
    status: CallTerminalStatus
    continues_from: str | None = None


@dataclass(frozen=True, slots=True)
class Claim:
    token: str
    call_id: str
    parent: ParentAuthority
    context_id: str
    task: str
    snapshot_id: str
    continues_from: str


@dataclass(slots=True)
class RetainedContext:
    owner: Owner
    actor: Actor
    snapshot_id: str
    latest_call_id: str
    history: tuple[str, ...]
    claim: Claim | None = None


class ContinuationReference:
    """One-event-loop reference; the short claim lock contains no external I/O.

    Owner/actor/current-policy checks precede busy observation and Call creation.
    Immutable old Calls are retained. A matching claim must finish or cancel
    before another execution may continue this context; stale claims cannot
    release or overwrite a replacement. This lock is not a multi-worker fence.
    """

    def __init__(self) -> None:
        self.contexts: dict[str, RetainedContext] = {}
        self.calls: dict[str, TerminalCall | Claim] = {}
        self._lock = asyncio.Lock()

    def retain(self, original: TerminalCall) -> None:
        """Register an already-finished Call without copying any parent history."""
        assert original.id not in self.calls and original.context_id not in self.contexts
        self.calls[original.id] = original
        self.contexts[original.context_id] = RetainedContext(
            original.parent.owner,
            original.parent.actor,
            original.snapshot_id,
            original.id,
            original.messages,
        )

    async def begin(
        self,
        parent: ParentAuthority,
        *,
        context_id: str,
        call_id: str,
        task: str,
        currently_authorized: bool,
        snapshot_available: bool,
    ) -> Claim:
        """Claim one authorized idle context, or reject without creating a Call.

        Current authorization and snapshot availability come from trusted policy
        evaluation. Their absence is not replaced with a permissive default.
        Context owner/actor mismatches have the same outcome as unknown contexts.
        """
        async with self._lock:
            context = self.contexts.get(context_id)
            if (
                context is None
                or context.owner != parent.owner
                or context.actor != parent.actor
                or not currently_authorized
                or not snapshot_available
            ):
                raise ScopeDeniedError("The context is unavailable to this parent")
            if context.claim is not None:
                raise ContinuationBusyError("The context already has an active continuation")
            if call_id in self.calls:
                raise ClaimLostError("A new continuation needs a distinct Call identity")
            claim = Claim(str(uuid4()), call_id, parent, context_id, task, context.snapshot_id, context.latest_call_id)
            context.claim = claim
            self.calls[call_id] = claim
            return claim

    async def finish(
        self,
        parent: ParentAuthority,
        claim: Claim,
        *,
        output: str,
        messages: tuple[str, ...],
        status: CallTerminalStatus,
    ) -> TerminalCall:
        """Publish only the current matching claimant and atomically release its slot."""
        async with self._lock:
            context = self.contexts.get(claim.context_id)
            if parent != claim.parent:
                raise ScopeDeniedError("The claim is unavailable to this parent")
            if context is None or context.claim != claim:
                raise ClaimLostError("The continuation claim is no longer current")
            record = TerminalCall(
                claim.call_id,
                parent,
                claim.context_id,
                claim.task,
                output,
                messages,
                claim.snapshot_id,
                status,
                claim.continues_from,
            )
            self.calls[record.id] = record
            context.latest_call_id = record.id
            context.history = (*context.history, *messages)
            context.claim = None
            return record

    def model_handles(self, parent: ParentAuthority) -> tuple[dict[str, str], ...]:
        """Expose only handles owned by this actual Parent run; no identity/config inspection API."""
        return tuple(
            {"call_id": record.call_id if isinstance(record, Claim) else record.id, "context_id": record.context_id}
            for record in self.calls.values()
            if record.parent == parent
        )


class ParentControlReference:
    """Guard real delivery operations before any wait, feed or cancel side effect."""

    def __init__(self) -> None:
        self.channel = CallDeliveryChannel()
        self.parents: dict[str, ParentAuthority] = {}
        self.wait_registrations = 0
        self.cancel_requests: list[str] = []

    async def register(self, parent: ParentAuthority, call_id: str) -> None:
        """Register a new owned Call through the production delivery channel."""
        assert call_id not in self.parents
        await self.channel.register_call(call_id)
        self.parents[call_id] = parent

    def _guard(self, parent: ParentAuthority, call_id: str) -> None:
        if self.parents.get(call_id) != parent:
            raise ScopeDeniedError("The Call is unavailable to this parent")

    async def query(self, parent: ParentAuthority, call_id: str) -> tuple[CallHistoryEvent, ...]:
        self._guard(parent, call_id)
        return await self.channel.history(call_id)

    async def wait(self, parent: ParentAuthority, call_id: str) -> WaitResult:
        self._guard(parent, call_id)
        self.wait_registrations += 1
        return await self.channel.wait(call_id, timeout=0)

    async def feed(self, parent: ParentAuthority, call_id: str) -> FeedResult:
        self._guard(parent, call_id)
        return await self.channel.feed(call_id, message_id="supplement", content="supplied")

    async def stop(self, parent: ParentAuthority, call_id: str) -> None:
        """Record authorized cancellation intent; intent does not invent a terminal."""
        self._guard(parent, call_id)
        self.cancel_requests.append(call_id)


def _app_context(**changes: Any) -> DifyExecutionContextLayerConfig:
    return DifyExecutionContextLayerConfig.model_validate(
        {
            "tenant_id": "tenant-A",
            "app_id": "app-A",
            "agent_id": "parent-A",
            "conversation_id": "conversation-A",
            "user_id": "actor-A",
            "user_from": "end-user",
            "agent_mode": "agent_app",
            "invoke_from": "service-api",
            **changes,
        }
    )


def _workflow_context(**changes: Any) -> DifyExecutionContextLayerConfig:
    return DifyExecutionContextLayerConfig.model_validate(
        {
            "tenant_id": "tenant-A",
            "app_id": "workflow-app",
            "agent_id": "parent-A",
            "workflow_id": "workflow-A",
            "workflow_run_id": "workflow-run-A",
            "node_id": "node-A",
            "node_execution_id": "node-execution-A",
            "user_id": "actor-A",
            "user_from": "account",
            "agent_mode": "workflow_run",
            "invoke_from": "service-api",
            **changes,
        }
    )


def _parent(context: DifyExecutionContextLayerConfig, *, run: str = "parent-run-A") -> ParentAuthority:
    entrypoint = EntryPoint.AGENT_APP if context.agent_mode == "agent_app" else EntryPoint.WORKFLOW
    return admitted_parent(context, entrypoint=entrypoint, backend_run_id=run)


def _original(parent: ParentAuthority, *, status: CallTerminalStatus = CallTerminalStatus.SUCCEEDED) -> TerminalCall:
    return TerminalCall(
        "original-call",
        parent,
        "child-context",
        "original input",
        "original output",
        ("original request", "original response"),
        "child-v7",
        status,
    )


def _denied(operation: Callable[[], object], error: type[Exception] = ScopeDeniedError) -> None:
    try:
        operation()
    except error:
        return
    raise AssertionError("Expected a rejected operation")


async def _denied_async(operation: Awaitable[object], error: type[Exception] = ScopeDeniedError) -> None:
    try:
        await operation
    except error:
        return
    raise AssertionError("Expected a rejected operation")


def test_explicit_actor_types_and_required_admitted_fields() -> None:
    console = _parent(_app_context(user_from="account", invoke_from="debugger"))
    end_user = _parent(_app_context())
    scheduled = _parent(_workflow_context(user_from="account", invoke_from="service-api"))
    webhook = _parent(_workflow_context(user_from="end-user", invoke_from="trigger"))
    assert console.actor.kind == scheduled.actor.kind == ActorKind.ACCOUNT
    assert end_user.actor.kind == webhook.actor.kind == ActorKind.END_USER
    assert console.actor.id == end_user.actor.id and console.actor != end_user.actor
    for field in ["user_id", "user_from", "conversation_id", "agent_id", "app_id"]:
        _denied(lambda field=field: _parent(_app_context(**{field: None})))
    for field in ["workflow_run_id", "node_execution_id"]:
        _denied(lambda field=field: _parent(_workflow_context(**{field: None})))
    _denied(
        lambda: DifyExecutionContextLayerConfig.model_validate({**_app_context().model_dump(), "claimed_admin": True}),
        ValidationError,
    )


def test_continuation_owner_matrix_and_original_snapshot_are_preserved() -> None:
    async def scenario() -> None:
        for source in [_app_context(), _workflow_context()]:
            parent = _parent(source)
            original = _original(parent, status=CallTerminalStatus.FAILED)
            ledger = ContinuationReference()
            ledger.retain(original)
            changes = [
                {"tenant_id": "foreign"},
                {"app_id": "another"},
                {"agent_id": "another"},
                {"user_id": "another"},
                {"user_from": "account" if source.user_from == "end-user" else "end-user"},
            ]
            changes += (
                [{"conversation_id": "another"}]
                if source.agent_mode == "agent_app"
                else [
                    {"workflow_run_id": "another"},
                    {"node_execution_id": "same-node-next-execution"},
                    {"workflow_id": "another"},
                    {"node_id": "another"},
                ]
            )
            for change in changes:
                other = _parent(source.model_copy(update=change), run="another-parent-run")
                await _denied_async(
                    ledger.begin(
                        other,
                        context_id=original.context_id,
                        call_id="denied",
                        task="task",
                        currently_authorized=True,
                        snapshot_available=True,
                    )
                )
                assert ledger.calls == {original.id: original}
            for authorized, snapshot in [(False, True), (True, False)]:
                await _denied_async(
                    ledger.begin(
                        parent,
                        context_id=original.context_id,
                        call_id="denied",
                        task="task",
                        currently_authorized=authorized,
                        snapshot_available=snapshot,
                    )
                )
            later = _parent(source.model_copy(update={"agent_config_version_id": "parent-v8"}), run="next-parent-turn")
            claim = await ledger.begin(
                later,
                context_id=original.context_id,
                call_id="new-call",
                task="follow-up",
                currently_authorized=True,
                snapshot_available=True,
            )
            assert claim.snapshot_id == "child-v7" and claim.continues_from == original.id
            completed = await ledger.finish(
                later,
                claim,
                output="new output",
                messages=("new request", "new response"),
                status=CallTerminalStatus.SUCCEEDED,
            )
            assert completed.id != original.id and ledger.calls[original.id] == original
            assert ledger.contexts[original.context_id].history == (*original.messages, "new request", "new response")

    asyncio.run(scenario())


def test_call_controls_reject_other_parent_before_any_effect() -> None:
    async def scenario() -> None:
        parent = _parent(_app_context())
        controls = ParentControlReference()
        await controls.register(parent, "known-call")
        before = await controls.channel.history("known-call")
        intruders = [
            _parent(_app_context(), run="same-owner-independent-run"),
            _parent(_app_context(conversation_id="another")),
            _parent(_app_context(user_from="account")),
            _parent(_app_context(tenant_id="foreign")),
        ]
        for other in intruders:
            await _denied_async(controls.query(other, "known-call"))
            await _denied_async(controls.wait(other, "known-call"))
            await _denied_async(controls.feed(other, "known-call"))
            await _denied_async(controls.stop(other, "known-call"))
        assert await controls.channel.history("known-call") == before
        assert controls.wait_registrations == 0 and controls.cancel_requests == []
        assert isinstance(await controls.wait(parent, "known-call"), WaitTimeout)
        assert (await controls.feed(parent, "known-call")).kind == "accepted"
        await controls.stop(parent, "known-call")
        assert controls.cancel_requests == ["known-call"]
        assert not isinstance(await controls.wait(parent, "known-call"), TerminalResult)

    asyncio.run(scenario())


def test_two_continuations_reject_busy_and_cancellation_releases_only_its_claim() -> None:
    async def scenario() -> None:
        for source in [_app_context(), _workflow_context()]:
            parent = _parent(source)
            ledger = ContinuationReference()
            original = _original(parent)
            ledger.retain(original)
            start, claimed, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
            winners: list[Claim] = []
            busy: list[str] = []

            async def contender(call_id: str) -> None:
                await start.wait()
                try:
                    claim = await ledger.begin(
                        parent,
                        context_id=original.context_id,
                        call_id=call_id,
                        task=call_id,
                        currently_authorized=True,
                        snapshot_available=True,
                    )
                except ContinuationBusyError:
                    busy.append(call_id)
                    return
                winners.append(claim)
                claimed.set()
                try:
                    await release.wait()
                    await ledger.finish(
                        parent, claim, output="done", messages=(call_id,), status=CallTerminalStatus.SUCCEEDED
                    )
                except asyncio.CancelledError:
                    await ledger.finish(
                        parent, claim, output="", messages=("cancelled request",), status=CallTerminalStatus.CANCELLED
                    )
                    raise

            tasks = [asyncio.create_task(contender(call_id)) for call_id in ["continuation-1", "continuation-2"]]
            start.set()
            await claimed.wait()
            await asyncio.sleep(0)
            assert len(winners) == len(busy) == 1 and len(ledger.calls) == 2
            winner = winners[0]
            other_parent = replace(parent, backend_parent_run_id="sibling-run")
            await _denied_async(
                ledger.finish(
                    other_parent, winner, output="bad", messages=("bad",), status=CallTerminalStatus.SUCCEEDED
                )
            )
            assert ledger.contexts[original.context_id].claim == winner
            assert ledger.model_handles(other_parent) == ()
            assert all(set(handle) == {"call_id", "context_id"} for handle in ledger.model_handles(parent))
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            assert ledger.contexts[original.context_id].claim is None
            assert ledger.calls[original.id] == original
            next_claim = await ledger.begin(
                parent,
                context_id=original.context_id,
                call_id="after-cancel",
                task="retry explicitly",
                currently_authorized=True,
                snapshot_available=True,
            )
            await _denied_async(
                ledger.finish(parent, winner, output="late", messages=("late",), status=CallTerminalStatus.SUCCEEDED),
                ClaimLostError,
            )
            assert ledger.contexts[original.context_id].claim == next_claim
            await ledger.finish(
                parent,
                next_claim,
                output="new result",
                messages=("explicit retry",),
                status=CallTerminalStatus.SUCCEEDED,
            )
            assert ledger.calls[original.id] == original

    asyncio.run(scenario())


def main() -> None:
    """Run the plain-Python contract proof and optionally retain a sanitized receipt."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    checks = [
        test_explicit_actor_types_and_required_admitted_fields,
        test_continuation_owner_matrix_and_original_snapshot_are_preserved,
        test_call_controls_reject_other_parent_before_any_effect,
        test_two_continuations_reject_busy_and_cancellation_releases_only_its_claim,
    ]
    for check in checks:
        check()
    receipt = {
        "result": "passed",
        "checks": [check.__name__ for check in checks],
        "components": [
            "production execution-context DTO",
            "production CallDeliveryChannel",
            "test-local ownership and continuation claim reference",
        ],
        "actors": [
            "admitted Console Account",
            "App EndUser",
            "scheduled Workflow Account",
            "plugin/webhook Workflow EndUser",
        ],
        "policy": "one active continuation; authorized overlap rejects busy without creating a second Call",
        "not_claimed": [
            "login/signature/ACL verification",
            "production persistence",
            "multi-worker atomicity",
            "model credential/config inspection exposure",
        ],
        "required_durable_key": "tenant + stable Parent owner + child context, with atomic active claim and claimant fencing",
    }
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
