"""Immutable logging snapshots, isolated across requests, tasks and copied contexts."""

import contextlib
import uuid
from collections.abc import Generator
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Annotated, NamedTuple, TypedDict

from opentelemetry import trace
from pydantic import StringConstraints, TypeAdapter, ValidationError

type WireRequestID = Annotated[str, StringConstraints(strict=True, pattern=r"\A[A-Za-z0-9._-]{1,128}\z")]


class IdentityContext(NamedTuple):
    """Immutable identity values captured for logging."""

    tenant_id: str = ""
    user_id: str = ""
    user_type: str = ""


class CorrelationAttributes(TypedDict, total=False):
    request_id: str
    app_id: str
    workflow_run_id: str


@dataclass(frozen=True, slots=True)
class LoggingContext:
    """Only primitive identifiers may cross a logging or execution boundary."""

    request_id: str = ""
    identity: IdentityContext = IdentityContext()
    app_id: str = ""
    workflow_run_id: str = ""
    workflow_id: str = ""
    node_id: str = ""
    node_execution_id: str = ""
    node_attempt_id: str = ""
    caller_workflow_id: str = ""
    caller_node_execution_id: str = ""
    invocation_id: str = ""
    parent_invocation_id: str = ""
    callback_attempt_id: str = ""

    def attributes(self) -> CorrelationAttributes:
        """Return a new mapping containing only resolved correlation IDs."""
        values: CorrelationAttributes = {}
        if self.request_id:
            values["request_id"] = self.request_id
        if self.app_id:
            values["app_id"] = self.app_id
        if self.workflow_run_id:
            values["workflow_run_id"] = self.workflow_run_id
        return values

    def execution_attributes(self) -> dict[str, str]:
        """Extend the HTTP access-log contract only for execution logs and daemon propagation."""
        values = {
            **self.attributes(),
            "workflow_id": self.workflow_id,
            "node_id": self.node_id,
            "node_execution_id": self.node_execution_id,
            "node_attempt_id": self.node_attempt_id,
            "caller_workflow_id": self.caller_workflow_id,
            "caller_node_execution_id": self.caller_node_execution_id,
            "invocation_id": self.invocation_id,
            "parent_invocation_id": self.parent_invocation_id,
            "callback_attempt_id": self.callback_attempt_id,
        }
        return {key: value for key, value in values.items() if isinstance(value, str) and value}

    def for_tenant(self, tenant_id: str) -> "LoggingContext":
        """Keep the request but discard unrelated resources when changing tenants."""
        if self.identity.tenant_id and self.identity.tenant_id != tenant_id:
            return LoggingContext(request_id=self.request_id)
        return self


_EMPTY_CONTEXT = LoggingContext()
_context = ContextVar("log_context", default=_EMPTY_CONTEXT)
# Flask sends request_started before the app factory's generic before_request initializer.
_incoming_request_id = ContextVar("incoming_request_id", default="")
_suppress_trace_correlation = ContextVar("suppress_trace_correlation", default=False)
_REQUEST_ID = TypeAdapter(WireRequestID)


def validate_request_id(value: object) -> str:
    """Accept only a complete safe wire ID. Never expose a rejected value."""
    if value is None:
        return ""
    try:
        return _REQUEST_ID.validate_python(value)
    except ValidationError:
        return ""


def get_logging_context() -> LoggingContext:
    """Read the current snapshot without resolving users or accessing storage."""
    return _context.get()


def get_request_id() -> str:
    """Return the bound request ID, or an empty string outside a request or task."""
    return _context.get().request_id


def get_trace_context() -> tuple[str, str]:
    """Return a valid local OTel pair unless its ingress provenance is unverified."""
    if is_trace_correlation_suppressed():
        return "", ""
    with contextlib.suppress(Exception):
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid and not ctx.is_remote:
            return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"
    return "", ""


def is_trace_correlation_suppressed() -> bool:
    """Check whether this execution inherited an unverified HTTP trace."""
    return _suppress_trace_correlation.get()


def get_trace_id() -> str:
    """Return only the current OTel trace ID, or an empty string without a valid span."""
    return get_trace_context()[0]


def get_identity_context() -> IdentityContext:
    """Get the immutable tenant, user, and user-type snapshot for logging."""
    return _context.get().identity


def set_identity_context(
    *, tenant_id: str | None = None, user_id: str | None = None, user_type: str | None = None, app_id: str | None = None
) -> None:
    """Replace identity and app with resolved values while retaining the request and run."""
    identity = IdentityContext(tenant_id or "", user_id or "", user_type or "")
    _context.set(replace(_context.get().for_tenant(identity.tenant_id), identity=identity, app_id=app_id or ""))


def start_http_request(request_id: str, *, has_incoming_trace: bool = False) -> None:
    """Pin an already validated ID or a local UUID from request entry until teardown."""
    _incoming_request_id.set(request_id or str(uuid.uuid4()))
    _suppress_trace_correlation.set(has_incoming_trace)
    init_request_context()


def init_request_context() -> None:
    """Discard previous identity and resources, reusing only an active HTTP ingress ID."""
    _context.set(LoggingContext(request_id=_incoming_request_id.get() or str(uuid.uuid4())))


def clear_request_context() -> None:
    """Remove all ingress, identity and resource state at a lifecycle boundary."""
    _incoming_request_id.set("")
    _suppress_trace_correlation.set(False)
    _context.set(_EMPTY_CONTEXT)


@contextlib.contextmanager
def task_logging_context(request_id: object, *, suppress_trace_correlation: bool = False) -> Generator[None]:
    """Bind only a propagated ID and restore an enclosing eager caller even on failure."""
    incoming = _incoming_request_id.set("")
    trace_token = _suppress_trace_correlation.set(suppress_trace_correlation)
    token = _context.set(LoggingContext(request_id=validate_request_id(request_id)))
    try:
        yield
    finally:
        _context.reset(token)
        _suppress_trace_correlation.reset(trace_token)
        _incoming_request_id.reset(incoming)


@contextlib.contextmanager
def use_logging_context(context: LoggingContext) -> Generator[None]:
    """Bind one immutable snapshot for this activation and restore even on cancellation."""
    token = _context.set(context)
    try:
        yield
    finally:
        _context.reset(token)


@contextlib.contextmanager
def workflow_logging_context(
    *,
    workflow_run_id: str,
    workflow_id: str = "",
    tenant_id: str = "",
    app_id: str = "",
    user_id: str = "",
    user_type: str = "",
    request_id: str | None = None,
    caller_workflow_id: str = "",
    caller_node_execution_id: str = "",
    invocation_id: str = "",
    parent_invocation_id: str = "",
) -> Generator[None]:
    """Scope a resolved workflow to its execution and restore its caller on every exit."""
    identity = IdentityContext(tenant_id, user_id, user_type)
    # Delayed streaming dispatch may run after the HTTP context has already been torn down.
    correlation_id = get_request_id() or validate_request_id(request_id)
    parent = get_logging_context().for_tenant(tenant_id)
    nested = bool(parent.node_execution_id)
    context = LoggingContext(
        request_id=correlation_id,
        identity=identity,
        app_id=app_id,
        workflow_run_id=workflow_run_id,
        workflow_id=workflow_id,
        caller_workflow_id=caller_workflow_id or (parent.workflow_id if nested else parent.caller_workflow_id),
        caller_node_execution_id=caller_node_execution_id
        or parent.node_execution_id
        or parent.caller_node_execution_id,
        invocation_id=invocation_id or parent.invocation_id,
        parent_invocation_id=parent_invocation_id or parent.parent_invocation_id,
    )
    with use_logging_context(context):
        yield
