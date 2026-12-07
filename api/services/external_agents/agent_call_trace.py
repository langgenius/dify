"""Read external internal steps only through an admitted Agent Call log path."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

from machinery.context import RequestContext
from machinery.scope import scope_admits
from services.agent_calls.contracts import ParentScope

from .observability import (
    InvocationObservationOwner,
    ObservationAccessDeniedError,
    ObservationConflictError,
    ObservationExpiredError,
    ObservationNotFoundError,
    TracePage,
    TraceQuery,
    TraceSnapshot,
)
from .traceability import ExternalTraceStep, TraceState

CALL_TRACE_CONTENT_KEY = "agent_call_trace_capture_content"


class InternalTraceCapabilityState(StrEnum):
    AVAILABLE = "available"
    NOT_COLLECTED = "not_collected"
    PERMISSION_DENIED = "permission_denied"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class InternalTraceCapability:
    state: InternalTraceCapabilityState
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class CallTraceAnchor:
    owner: InvocationObservationOwner
    capture_content: bool


@dataclass(frozen=True, slots=True)
class ExternalCallExecutionFacts:
    """Read-only, original Invocation facts usable by the root execution projector."""

    execution_id: str
    reported_total_tokens: int | None
    steps: tuple[ExternalTraceStep, ...]
    capture_enabled: bool
    capture_content: bool
    ended_at: datetime | None = None


class CallTraceStore(Protocol):
    def call_trace_anchor(self, scope: ParentScope, call_id: str, *, now: datetime) -> CallTraceAnchor: ...

    def call_trace_snapshot(
        self, scope: ParentScope, call_id: str, *, anchor: CallTraceAnchor, now: datetime
    ) -> TraceSnapshot | None: ...


class CallTraceAccess(Protocol):
    def call_internal_trace_read(self, context: RequestContext, owner: InvocationObservationOwner) -> None: ...


class ExternalCallInternalTrace:
    """Require a Call Log-admitted ParentScope and separately check access to its called External Agent."""

    def __init__(self, *, store: CallTraceStore, access: CallTraceAccess) -> None:
        self._store = store
        self._access = access

    def _authorized(self, context: RequestContext, scope: ParentScope, call_id: str, now: datetime) -> CallTraceAnchor:
        """Check the request grant and live target access before loading any steps."""
        if (
            context.active_workspace_id != scope.tenant_id
            or not context.account_id
            or not scope_admits(context.personal_app_ids, scope.app_id)
            or (context.resource_app_ids is not None and scope.app_id not in context.resource_app_ids)
        ):
            raise ObservationAccessDeniedError("trace_permission_denied")
        anchor = self._store.call_trace_anchor(scope, call_id, now=now)
        self._access.call_internal_trace_read(context, anchor.owner)
        return anchor

    def _snapshot(self, scope: ParentScope, call_id: str, anchor: CallTraceAnchor, now: datetime) -> TraceSnapshot:
        """Apply frozen root capture evidence before or after rechecking the retained trace."""
        owner = anchor.owner
        if not owner.tracing_enabled:
            return TraceSnapshot(TraceState.NOT_REQUESTED, 0, (), ())
        snapshot = self._store.call_trace_snapshot(scope, call_id, anchor=anchor, now=now)
        if snapshot is None:
            state = TraceState.NOT_RETURNED if owner.ended_at is not None else TraceState.COLLECTING
            return TraceSnapshot(state, 0, (), ())
        if snapshot.state == TraceState.COLLECTING and owner.ended_at is not None:
            snapshot = replace(snapshot, state=TraceState.NOT_RETURNED)
        if not anchor.capture_content:
            return replace(snapshot, steps=tuple(replace(step, error=None, raw_data={}) for step in snapshot.steps))
        return snapshot

    def status(
        self, context: RequestContext, scope: ParentScope, call_id: str, *, now: datetime | None = None
    ) -> InternalTraceCapability:
        """Advertise an entry only for retained reported steps under the same direct-read authority."""
        seen_at = now or datetime.now(UTC)
        try:
            anchor = self._authorized(context, scope, call_id, seen_at)
            snapshot = self._snapshot(scope, call_id, anchor, seen_at)
        except ObservationAccessDeniedError:
            return InternalTraceCapability(InternalTraceCapabilityState.PERMISSION_DENIED, "trace_permission_denied")
        except ObservationExpiredError:
            return InternalTraceCapability(InternalTraceCapabilityState.UNAVAILABLE, "trace_expired")
        except ObservationNotFoundError:
            return InternalTraceCapability(InternalTraceCapabilityState.UNAVAILABLE, "trace_invocation_unavailable")
        if snapshot.state == TraceState.RECEIVED and snapshot.steps:
            return InternalTraceCapability(InternalTraceCapabilityState.AVAILABLE)
        if snapshot.state == TraceState.UNAVAILABLE:
            return InternalTraceCapability(InternalTraceCapabilityState.UNAVAILABLE, "trace_unavailable")
        return InternalTraceCapability(InternalTraceCapabilityState.NOT_COLLECTED, f"trace_{snapshot.state.value}")

    def trace(
        self,
        context: RequestContext,
        scope: ParentScope,
        call_id: str,
        query: TraceQuery,
        *,
        now: datetime | None = None,
    ) -> TracePage:
        """Read one revision-pinned step page from the Invocation identified by the Call."""
        seen_at = now or datetime.now(UTC)
        anchor = self._authorized(context, scope, call_id, seen_at)
        snapshot = self._snapshot(scope, call_id, anchor, seen_at)
        if query.revision is not None and query.revision != snapshot.revision:
            raise ObservationConflictError("trace_revision_changed")
        steps = snapshot.steps[query.offset : query.offset + query.limit]
        following = query.offset + len(steps)
        return TracePage(
            anchor.owner.id,
            snapshot.state,
            snapshot.revision,
            len(snapshot.steps),
            steps,
            following if following < len(snapshot.steps) else None,
            snapshot.diagnostics,
        )

    def raw_data(
        self,
        context: RequestContext,
        scope: ParentScope,
        call_id: str,
        step_key: str,
        *,
        now: datetime | None = None,
    ) -> Mapping[str, Any]:
        """Read redacted raw data only when the root explicitly permitted content capture."""
        seen_at = now or datetime.now(UTC)
        anchor = self._authorized(context, scope, call_id, seen_at)
        if not anchor.capture_content or not anchor.owner.tracing_enabled:
            raise ObservationAccessDeniedError("trace_content_not_captured")
        snapshot = self._snapshot(scope, call_id, anchor, seen_at)
        step = next((item for item in snapshot.steps if item.key == step_key), None)
        if step is None:
            raise ObservationNotFoundError("trace_step_not_found")
        return step.raw_data
