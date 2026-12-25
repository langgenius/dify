"""One parent's process-local Call delivery contract for the BE-00 spike.

All admission, selection and terminal checks share one asyncio condition. The
first selected action is delivered once; a Call terminal or parent close that
wins before selection leaves pending material in history without delivering it.
This module owns no Agent runs, transport, durable records or recovery claims.
"""

import asyncio
import math
from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue

DEFAULT_WAIT_TIMEOUT_SECONDS = 30.0


class CallTerminalStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ParentCloseReason(StrEnum):
    FINISHED = "finished"
    STOPPED = "stopped"


class InactiveReason(StrEnum):
    CALL_FINISHED = "call_finished"
    PARENT_FINISHED = "parent_finished"
    PARENT_STOPPED = "parent_stopped"


class CallDeliveryConflictError(ValueError):
    """One event or message identity was reused for different content."""


class ParentAlreadyClosedError(RuntimeError):
    """A closed parent cannot register a new Call."""


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CallActionEvent(_Payload):
    kind: Literal["action_request"] = "action_request"
    call_id: str
    event_id: str
    question: str
    artifacts: tuple[JsonValue, ...] = ()


class CallTerminalEvent(_Payload):
    kind: Literal["terminal"] = "terminal"
    call_id: str
    event_id: str
    status: CallTerminalStatus
    output: JsonValue = None


class SupplementMessage(_Payload):
    kind: Literal["supplement"] = "supplement"
    call_id: str
    message_id: str
    content: JsonValue
    request_event_id: str | None = None


class ActionableResult(_Payload):
    kind: Literal["actionable"] = "actionable"
    terminal: Literal[False] = False
    event: CallActionEvent


class TerminalResult(_Payload):
    kind: Literal["terminal"] = "terminal"
    terminal: Literal[True] = True
    event: CallTerminalEvent


class WaitTimeout(_Payload):
    kind: Literal["timeout"] = "timeout"
    terminal: Literal[False] = False
    call_id: str
    timeout: float | None


class ParentClosed(_Payload):
    kind: Literal["parent_closed"] = "parent_closed"
    terminal: Literal[False] = False
    call_id: str
    reason: ParentCloseReason


class FeedAccepted(_Payload):
    kind: Literal["accepted"] = "accepted"
    message: SupplementMessage
    duplicate: bool = False


class CallNoLongerActive(_Payload):
    kind: Literal["no_longer_active"] = "no_longer_active"
    call_id: str
    reason: InactiveReason


type WaitResult = ActionableResult | TerminalResult | WaitTimeout | ParentClosed
type FeedResult = FeedAccepted | CallNoLongerActive
type FeedWaitResult = FeedAccepted | CallNoLongerActive | WaitTimeout
type CallHistoryEvent = CallActionEvent | CallTerminalEvent | SupplementMessage


@dataclass(slots=True)
class _Call:
    events: dict[str, CallActionEvent | CallTerminalEvent] = field(default_factory=dict)
    pending_actions: deque[str] = field(default_factory=deque)
    messages: dict[str, SupplementMessage] = field(default_factory=dict)
    delivered_messages: set[str] = field(default_factory=set)
    terminal: CallTerminalEvent | None = None
    history: list[CallHistoryEvent] = field(default_factory=list)


def _require_identity(value: str, name: str) -> None:
    if not value.strip():
        raise ValueError(f"{name} must not be blank")


def _validate_timeout(timeout: float | None) -> None:
    if timeout is not None and (not math.isfinite(timeout) or timeout < 0):
        raise ValueError("timeout must be finite and nonnegative, or None")


class CallDeliveryChannel:
    """Serialize one parent's Calls on one event loop; no state is shared across parents.

    Callers register opaque Call IDs and separately own the corresponding runs.
    A returned action is a nonterminal observation, never successful completion.
    Closing the parent suppresses future delivery but does not terminate child
    runs. History remains readable, including late actions and terminal facts.
    """

    def __init__(self) -> None:
        self._condition = asyncio.Condition()
        self._calls: dict[str, _Call] = {}
        self._parent_closed: ParentCloseReason | None = None

    async def register_call(self, call_id: str) -> bool:
        """Register once while the parent is active; return False for an existing ID."""
        _require_identity(call_id, "call_id")
        async with self._condition:
            if self._parent_closed is not None:
                raise ParentAlreadyClosedError(self._parent_closed.value)
            if call_id in self._calls:
                return False
            self._calls[call_id] = _Call()
            return True

    async def publish_action(
        self, call_id: str, *, event_id: str, question: str, artifacts: tuple[JsonValue, ...] = ()
    ) -> bool:
        """Record a request once, retaining late facts without making them deliverable.

        Requires a registered Call and nonblank identities/question. True means
        newly recorded, not delivered. Replaying identical content returns False;
        conflicting reuse fails without changing history or pending delivery.
        """
        _require_identity(event_id, "event_id")
        _require_identity(question, "question")
        event = CallActionEvent(call_id=call_id, event_id=event_id, question=question, artifacts=artifacts)
        async with self._condition:
            call = self._calls[call_id]
            existing = call.events.get(event_id)
            if existing is not None:
                if existing != event:
                    raise CallDeliveryConflictError(event_id)
                return False
            stored = event.model_copy(deep=True)
            call.events[event_id] = stored
            call.history.append(stored)
            if call.terminal is None and self._parent_closed is None:
                call.pending_actions.append(event_id)
            self._condition.notify_all()
            return True

    async def finish_call(
        self, call_id: str, *, event_id: str, status: CallTerminalStatus | str, output: JsonValue = None
    ) -> bool:
        """Record only the first terminal fact, including after the parent closes.

        A terminal supersedes undelivered actions, not their history. Repeated
        terminal completion returns False; conflicting reuse of an existing
        event ID raises without overwriting the winning terminal.
        """
        _require_identity(event_id, "event_id")
        event = CallTerminalEvent(call_id=call_id, event_id=event_id, status=CallTerminalStatus(status), output=output)
        async with self._condition:
            call = self._calls[call_id]
            existing = call.events.get(event_id)
            if existing is not None and existing != event:
                raise CallDeliveryConflictError(event_id)
            if call.terminal is not None:
                return False
            stored = event.model_copy(deep=True)
            call.events[event_id] = stored
            call.terminal = stored
            call.history.append(stored)
            self._condition.notify_all()
            return True

    def _wait_result(self, call_id: str, call: _Call) -> ActionableResult | TerminalResult | ParentClosed | None:
        if self._parent_closed is not None:
            return ParentClosed(call_id=call_id, reason=self._parent_closed)
        if call.terminal is not None:
            return TerminalResult(event=call.terminal.model_copy(deep=True))
        if call.pending_actions:
            event = call.events[call.pending_actions.popleft()]
            assert isinstance(event, CallActionEvent)
            return ActionableResult(event=event.model_copy(deep=True))
        return None

    async def wait(self, call_id: str, *, timeout: float | None = DEFAULT_WAIT_TIMEOUT_SECONDS) -> WaitResult:
        """Select only this Call's next action or terminal, atomically with lifecycle checks.

        A timeout ends this wait only. Parent close is reported for cleanup and
        must not be used to resume the parent model. Terminal results remain
        queryable on later waits; an actionable event is selected at most once.
        """
        _validate_timeout(timeout)
        async with self._condition:
            call = self._calls[call_id]
            result = self._wait_result(call_id, call)
            try:
                async with asyncio.timeout(timeout):
                    while result is None:
                        await self._condition.wait()
                        result = self._wait_result(call_id, call)
            except TimeoutError:
                return WaitTimeout(call_id=call_id, timeout=timeout)
            return result

    def _inactive(self, call_id: str, call: _Call) -> CallNoLongerActive | None:
        if self._parent_closed is not None:
            reason = (
                InactiveReason.PARENT_FINISHED
                if self._parent_closed == ParentCloseReason.FINISHED
                else InactiveReason.PARENT_STOPPED
            )
            return CallNoLongerActive(call_id=call_id, reason=reason)
        if call.terminal is not None:
            return CallNoLongerActive(call_id=call_id, reason=InactiveReason.CALL_FINISHED)
        return None

    async def feed(
        self, call_id: str, *, message_id: str, content: JsonValue, request_event_id: str | None = None
    ) -> FeedResult:
        """Accept material only while both the parent and Call are active.

        The supplied request ID, if any, must name this Call's explicit action.
        Accepted material remains history, even if a terminal wins before child
        delivery. A later retry after termination clearly reports no longer active.
        """
        _require_identity(message_id, "message_id")
        message = SupplementMessage(
            call_id=call_id, message_id=message_id, content=content, request_event_id=request_event_id
        )
        async with self._condition:
            call = self._calls[call_id]
            inactive = self._inactive(call_id, call)
            if inactive is not None:
                return inactive
            if request_event_id is not None and not isinstance(call.events.get(request_event_id), CallActionEvent):
                raise ValueError("request_event_id does not name an action from this Call")
            existing = call.messages.get(message_id)
            if existing is not None:
                if existing != message:
                    raise CallDeliveryConflictError(message_id)
                return FeedAccepted(message=existing.model_copy(deep=True), duplicate=True)
            stored = message.model_copy(deep=True)
            call.messages[message_id] = stored
            call.history.append(stored)
            self._condition.notify_all()
            return FeedAccepted(message=stored.model_copy(deep=True))

    @staticmethod
    def _take_feed(call: _Call, request_event_id: str | None) -> FeedAccepted | None:
        message = next(
            (
                message
                for key, message in call.messages.items()
                if key not in call.delivered_messages
                and (request_event_id is None or message.request_event_id == request_event_id)
            ),
            None,
        )
        if message is None:
            return None
        call.delivered_messages.add(message.message_id)
        return FeedAccepted(message=message.model_copy(deep=True))

    async def wait_for_feed(
        self,
        call_id: str,
        *,
        request_event_id: str | None = None,
        timeout: float | None = DEFAULT_WAIT_TIMEOUT_SECONDS,
    ) -> FeedWaitResult:
        """Select material once for the child, sharing consumption with drain_feeds.

        A terminal/parent close that precedes selection returns no longer active
        even when material was accepted earlier. Waiting never creates a Call or
        changes its execution status, and caller cancellation does not consume input.
        """
        _validate_timeout(timeout)
        async with self._condition:
            call = self._calls[call_id]
            result = self._inactive(call_id, call) or self._take_feed(call, request_event_id)
            try:
                async with asyncio.timeout(timeout):
                    while result is None:
                        await self._condition.wait()
                        result = self._inactive(call_id, call) or self._take_feed(call, request_event_id)
            except TimeoutError:
                return WaitTimeout(call_id=call_id, timeout=timeout)
            return result

    async def drain_feeds(self, call_id: str) -> tuple[SupplementMessage, ...]:
        """Select remaining input for a natural next model request without reviving ended runs."""
        async with self._condition:
            call = self._calls[call_id]
            if self._inactive(call_id, call) is not None:
                return ()
            messages = tuple(message for key, message in call.messages.items() if key not in call.delivered_messages)
            call.delivered_messages.update(message.message_id for message in messages)
            return tuple(message.model_copy(deep=True) for message in messages)

    async def close_parent(self, reason: ParentCloseReason | str = ParentCloseReason.FINISHED) -> bool:
        """Close delivery once, wake local waiters for cleanup, and leave all child facts intact."""
        parsed = ParentCloseReason(reason)
        async with self._condition:
            if self._parent_closed is not None:
                return False
            self._parent_closed = parsed
            self._condition.notify_all()
            return True

    async def history(self, call_id: str) -> tuple[CallHistoryEvent, ...]:
        """Return a detached ordered record; callers cannot mutate this parent's retained facts."""
        async with self._condition:
            return tuple(event.model_copy(deep=True) for event in self._calls[call_id].history)
