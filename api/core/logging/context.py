"""Immutable logging snapshots, isolated across requests, tasks and copied contexts."""

import contextlib
import re
import uuid
from collections.abc import Generator
from contextvars import ContextVar
from typing import NamedTuple

from opentelemetry import trace


class IdentityContext(NamedTuple):
    """Immutable identity values captured for logging."""

    tenant_id: str = ""
    user_id: str = ""
    user_type: str = ""


class LoggingContext(NamedTuple):
    """Only primitive identifiers may cross a logging or execution boundary."""

    request_id: str = ""
    identity: IdentityContext = IdentityContext()
    app_id: str = ""
    workflow_run_id: str = ""

    def attributes(self) -> dict[str, str]:
        """Return a new mapping containing only resolved correlation IDs."""
        values = {"request_id": self.request_id, "app_id": self.app_id, "workflow_run_id": self.workflow_run_id}
        return {key: value for key, value in values.items() if value}


_EMPTY_CONTEXT = LoggingContext()
_context = ContextVar("log_context", default=_EMPTY_CONTEXT)
# Flask sends request_started before the app factory's generic before_request initializer.
_incoming_request_id = ContextVar("incoming_request_id", default="")
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")


def _safe_request_id(value: object) -> str:
    """Accept only a complete safe wire ID. Never expose a rejected value."""
    return value if isinstance(value, str) and _SAFE_REQUEST_ID.fullmatch(value) else ""


def get_logging_context() -> LoggingContext:
    """Read the current snapshot without resolving users or accessing storage."""
    return _context.get()


def get_request_id() -> str:
    """Return the bound request ID, or an empty string outside a request or task."""
    return _context.get().request_id


def get_trace_context() -> tuple[str, str]:
    """Return a valid OTel pair, including unsampled spans, or two empty strings."""
    with contextlib.suppress(Exception):
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"
    return "", ""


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
    _context.set(_context.get()._replace(identity=identity, app_id=app_id or ""))


def start_http_request(request_id: str | None) -> None:
    """Pin one safe ID from request entry until teardown, including repeated initialization."""
    _incoming_request_id.set(_safe_request_id(request_id) or str(uuid.uuid4()))
    init_request_context()


def init_request_context() -> None:
    """Discard previous identity and resources, reusing only an active HTTP ingress ID."""
    _context.set(LoggingContext(request_id=_incoming_request_id.get() or str(uuid.uuid4())))


def clear_request_context() -> None:
    """Remove all ingress, identity and resource state at a lifecycle boundary."""
    _incoming_request_id.set("")
    _context.set(_EMPTY_CONTEXT)


@contextlib.contextmanager
def task_logging_context(request_id: object) -> Generator[None]:
    """Bind only a propagated ID and restore an enclosing eager caller even on failure."""
    incoming = _incoming_request_id.set("")
    token = _context.set(LoggingContext(request_id=_safe_request_id(request_id)))
    try:
        yield
    finally:
        _context.reset(token)
        _incoming_request_id.reset(incoming)


@contextlib.contextmanager
def workflow_logging_context(
    *,
    workflow_run_id: str,
    tenant_id: str = "",
    app_id: str = "",
    user_id: str = "",
    user_type: str = "",
    request_id: str | None = None,
) -> Generator[None]:
    """Scope a resolved workflow to its execution and restore its caller on every exit."""
    identity = IdentityContext(tenant_id, user_id, user_type)
    # Delayed streaming dispatch may run after the HTTP context has already been torn down.
    correlation_id = get_request_id() or _safe_request_id(request_id)
    token = _context.set(LoggingContext(correlation_id, identity, app_id, workflow_run_id))
    try:
        yield
    finally:
        _context.reset(token)
