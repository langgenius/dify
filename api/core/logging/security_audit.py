"""Metadata-only model audit. Logs and spans use the same scalar allowlist.

Callers supply resolved identifiers, never credentials, content, URLs or exception bodies.
Context variables are scoped to an execution, including copied contexts in indexing workers.
No lookup, billing mutation or plugin payload is needed for correlation.
"""

import logging
import re
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, nullcontext, suppress
from contextvars import ContextVar
from time import perf_counter
from typing import LiteralString, overload, override
from uuid import uuid4

from opentelemetry import trace
from opentelemetry.trace import get_tracer

from configs import dify_config
from core.logging.context import get_logging_context
from extensions.otel.decorators.handler import SpanHandler
from extensions.otel.runtime import is_instrument_flag_enabled

logger = logging.getLogger(__name__)

type Attributes = dict[str, str | int | float]
_RESOURCE_IDS = frozenset({"dataset_id", "document_id", "index_task_id", "task_id", "batch_id", "app_id"})
_CORRELATION_IDS = _RESOURCE_IDS | {"invocation_id", "attempt_id"}
_IDS = _CORRELATION_IDS | {
    "tenant_id",
    "user_id",
    "request_id",
    "workflow_run_id",
    "credential_id",
    "load_balancing_config_id",
    "validation_id",
}
_LABELS = {
    "operation_type",
    "validation_scope",
    "model_type",
    "provider_type",
    "input_type",
    "error_class",
    "result",
}
_IDENTIFIER = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_MODEL_NAME = re.compile(r"[A-Za-z0-9_.-]+(?:[/:][A-Za-z0-9_.-]+)*")
_PLUGIN_UID = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+:[A-Za-z0-9_.+-]+@[A-Za-z0-9_-]+")
_SECRET_PREFIX = re.compile(r"(?i)(?:^|[/:])(?:sk-|bearer[._-]|gh[pousr]_|eyJ[\w-]+\.)")
_resources = ContextVar[Mapping[str, str] | None]("embedding_resources", default=None)
_attempt = ContextVar[Mapping[str, str] | None]("model_attempt", default=None)
_protected = ContextVar("model_dependency_logging", default=False)


def safe_attributes(fields: Mapping[str, object]) -> Attributes:
    """Accept only bounded domain identifiers and measured numbers. Ignore unknown or malformed fields."""
    values: Attributes = {}
    for key, value in fields.items():
        if (
            key in {"duration_ms", "input_count"}
            and isinstance(value, int | float)
            and not isinstance(value, bool)
            and value >= 0
        ):
            values[key] = value
        elif isinstance(value, str) and len(value) <= 256 and not _SECRET_PREFIX.search(value):
            if (
                (key in _IDS or key in _LABELS)
                and _IDENTIFIER.fullmatch(value)
                or key in {"model", "provider", "plugin_id"}
                and _MODEL_NAME.fullmatch(value)
                or key == "plugin_unique_identifier"
                and _PLUGIN_UID.fullmatch(value)
            ):
                values[key] = value
    return values


def _ids(fields: Mapping[str, object], keys: frozenset[str]) -> dict[str, str]:
    """Project internal metadata onto the selected correlation keys without inspecting unrelated values."""
    return {
        key: value
        for key in keys
        if isinstance(value := fields.get(key), str)
        and _IDENTIFIER.fullmatch(value)
        and not _SECRET_PREFIX.search(value)
    }


@contextmanager
def embedding_context(**fields: object) -> Generator[None]:
    """Bind resolved resource IDs for one task member or retrieval, restoring the caller even on failure."""
    resources = _ids(fields, _RESOURCE_IDS | {"tenant_id"})
    outer = _resources.get()
    if (
        outer
        and resources.get("dataset_id") == outer.get("dataset_id")
        and resources.get("tenant_id") == outer.get("tenant_id")
    ):
        resources = {**outer, **resources}
    token = _resources.set(resources)
    try:
        yield
    finally:
        _resources.reset(token)


_batch_invocation = ContextVar[str | None]("embedding_invocation", default=None)


@contextmanager
def embedding_batch(**fields: object) -> Generator[None]:
    """Associate a single uncached batch with the model invocation and all of its retries."""
    invocation_id = str(uuid4())
    token = _batch_invocation.set(invocation_id)
    try:
        with operation("embedding.cache_miss", invocation_id=invocation_id, **fields):
            yield
    finally:
        _batch_invocation.reset(token)


def invocation_id() -> str:
    """Use the enclosing embedding batch once per dispatch or generate a fresh independent invocation ID."""
    return _batch_invocation.get() or str(uuid4())


def embedding_metadata(request_metadata: Mapping[str, object] | None) -> dict[str, str]:
    """Propagate only correlation IDs. The local resource and selected attempt take precedence."""
    return {
        **_ids(request_metadata or {}, _CORRELATION_IDS),
        **_ids((_resources.get() or {}), _RESOURCE_IDS),
        **(_attempt.get() or {}),
    }


def dispatch_ids(metadata: Mapping[str, object] | None) -> dict[str, str]:
    """Correlate a real embedding dispatch, including direct callers without an enclosing ModelInstance."""
    ids = embedding_metadata(metadata)
    if "invocation_id" not in ids:
        ids["invocation_id"] = invocation_id()
    if "attempt_id" not in ids:
        ids["attempt_id"] = str(uuid4())
    return ids


def _context() -> Attributes:
    """Read only already-bound identity and resource snapshots, without resolving a user."""
    context = get_logging_context()
    return safe_attributes(
        {
            "tenant_id": context.identity.tenant_id,
            "user_id": context.identity.user_id,
            **(_resources.get() or {}),
            **context.attributes(),
        }
    )


def _write(span: trace.Span | None, fields: Attributes, *, failed: bool = False) -> None:
    """Enrich a recording audit span without turning telemetry failure into a provider error."""
    with suppress(Exception):
        if span is not None and span.is_recording():
            span.set_attributes({f"dify.{key}": value for key, value in fields.items()})
            if failed:
                span.set_status(trace.StatusCode.ERROR)


def emit(event: LiteralString, **fields: object) -> None:
    """Log a fixed event with safe fields at any sampling rate. Never attach exception information."""
    attributes = {**_context(), **safe_attributes(fields)}
    logger.info(event, extra={"attributes": attributes}, stacklevel=2)
    if dify_config.ENABLE_OTEL or is_instrument_flag_enabled():
        with suppress(Exception):
            span = trace.get_current_span()
            if span.is_recording():
                span.add_event(event, {f"dify.{key}": value for key, value in attributes.items()})


def failure(
    target: logging.Logger, event: LiteralString, error: BaseException, *, level: int = logging.ERROR, **fields: object
) -> None:
    """Preserve the owning logger and severity while excluding the exception, its cause and traceback."""
    attributes = {**_context(), **safe_attributes(fields), **safe_attributes({"error_class": type(error).__name__})}
    target.log(level, event, extra={"attributes": attributes}, stacklevel=2)


def redact_dependency_error(record: logging.LogRecord) -> bool:
    """Sanitize dependency errors before any formatter or exception-to-span handler sees them.

    Only model operations in this context opt in. Concurrent non-model uses of the shared
    plugin transport retain their own logging policy.
    """
    if not _protected.get():
        return True
    error = record.exc_info[1] if record.exc_info else None
    if error is None and isinstance(record.args, tuple):
        error = next((value for value in record.args if isinstance(value, BaseException)), None)
    if error is not None:
        record.msg = "model.dependency_error"
        record.args = ()
        record.exc_info = record.exc_text = record.stack_info = None
        record.attributes = {**_context(), **safe_attributes({"error_class": type(error).__name__})}
    return True


class MetadataSpanHandler(SpanHandler):
    """Preserve existing retrieval span names while disabling automatic exception serialization."""

    @override
    def wrapper[**P, R](self, tracer: trace.Tracer, wrapped: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        """Propagate the original result or error without exporting inputs, outputs or error messages."""
        with tracer.start_as_current_span(
            self._build_span_name(wrapped), record_exception=False, set_status_on_exception=False
        ) as span:
            _write(span, _context())
            try:
                return wrapped(*args, **kwargs)
            except Exception as error:
                _write(span, safe_attributes({"error_class": type(error).__name__}), failed=True)
                raise


class AuditOperation:
    """One operation owns one span, detached while a lazy response is in the caller's hands."""

    def __init__(self, event: LiteralString, **fields: object) -> None:
        """Capture the invocation snapshot and start an optional child span without activating it."""
        self.event = event
        self.fields = {**_context(), **safe_attributes(fields)}
        self.started = perf_counter()
        self.result = "success"
        self.deferred = False
        self.span: trace.Span | None = None
        if dify_config.ENABLE_OTEL or is_instrument_flag_enabled():
            with suppress(Exception):
                self.span = get_tracer(__name__).start_span(event)
                _write(self.span, self.fields)

    def enrich(self, **fields: object) -> None:
        """Accept resolved record IDs only after the owning lookup has matched the resource."""
        self.fields.update(safe_attributes(fields))

    @contextmanager
    def active(self) -> Generator[None]:
        """Restrict dependency errors to metadata and disable SDK exception serialization during provider work."""
        token = _protected.set(True)
        try:
            scope = (
                trace.use_span(self.span, record_exception=False, set_status_on_exception=False)
                if self.span is not None
                else nullcontext()
            )
            with scope:
                yield
        finally:
            _protected.reset(token)

    def finish(self, error: BaseException | None = None) -> None:
        """Emit the terminal result once, preserving failures by class only, then close the owned span."""
        if error is not None:
            self.result = "cancelled" if isinstance(error, GeneratorExit) else "exception"
            self.fields.update(safe_attributes({"error_class": type(error).__name__}))
        elif self.result == "false":
            self.fields["error_class"] = "ValidationRejected"
        self.fields.update(result=self.result, duration_ms=round((perf_counter() - self.started) * 1000, 3))
        attributes = safe_attributes(self.fields)
        _write(self.span, attributes, failed=self.result in {"false", "exception"})
        with self.active():
            logger.info(self.event, extra={"attributes": attributes})
        if self.span is not None:
            with suppress(Exception):
                self.span.end()

    @overload
    def observe[T, S, R](self, response: Generator[T, S, R]) -> Generator[T, S, R]: ...

    @overload
    def observe[T](self, response: T) -> T: ...

    def observe(self, response: object) -> object:
        """Leave eager results untouched. Prime only the observer so even close-before-first-read is visible."""
        if not isinstance(response, Generator):
            return response
        stream = self._stream(response)
        next(stream)
        self.deferred = True
        return stream

    def _stream[T, S, R](self, source: Generator[T, S, R]) -> Generator[T | None, S, R]:
        """Forward send, throw, close and return values without retaining an active span across a yield."""
        try:
            value = yield None
            with self.active():
                item = source.send(value)
            while True:
                try:
                    value = yield item
                except GeneratorExit:
                    raise
                except BaseException as exc:
                    with self.active():
                        item = source.throw(exc)
                else:
                    with self.active():
                        item = source.send(value)
        except StopIteration as done:
            self.finish()
            return done.value  # noqa: B901 - preserve the delegated generator return value
        except GeneratorExit as closed:
            try:
                with self.active():
                    source.close()
            except BaseException as error:
                self.finish(error)
                raise
            self.finish(closed)
            raise
        except BaseException as error:
            self.finish(error)
            raise


@contextmanager
def operation(event: LiteralString, **fields: object) -> Generator[AuditOperation]:
    """Report success, failure or deferred stream completion without swallowing caller exceptions."""
    audit = AuditOperation(event, **fields)
    try:
        with audit.active():
            yield audit
    except BaseException as error:
        audit.finish(error)
        raise
    else:
        if not audit.deferred:
            audit.finish()


@contextmanager
def model_attempt(invocation_id: str, metadata: object, **fields: object) -> Generator[AuditOperation]:
    """Give each selected provider call a fresh attempt ID, independent of caller or billing metadata."""
    resources = _ids(metadata, _RESOURCE_IDS) if isinstance(metadata, Mapping) else {}
    ids = {
        **resources,
        **_ids((_resources.get() or {}), _RESOURCE_IDS),
        "invocation_id": invocation_id,
        "attempt_id": str(uuid4()),
    }
    token = _attempt.set(ids)
    batch = _batch_invocation.set(None)
    try:
        with operation("model.attempt", **ids, **fields) as audit:
            emit("model.credential_selected", **audit.fields)
            yield audit
    finally:
        _batch_invocation.reset(batch)
        _attempt.reset(token)


_validation = ContextVar[AuditOperation | None]("credential_validation", default=None)


@contextmanager
def validation(scope: str, **fields: object) -> Generator[AuditOperation]:
    """Own a validation ID from entry through the synchronous plugin call, even on pre-dispatch failure."""
    with operation("credential.validation", validation_id=str(uuid4()), validation_scope=scope, **fields) as audit:
        audit.result = "true"
        token = _validation.set(audit)
        try:
            yield audit
        finally:
            _validation.reset(token)


@contextmanager
def plugin_validation(scope: str, **fields: object) -> Generator[AuditOperation]:
    """Preserve the daemon boolean for the entry audit even when the runtime's public contract returns None."""
    parent = _validation.get()
    shared = parent.fields if parent else {"validation_id": str(uuid4()), "validation_scope": scope}
    attributes = {**shared, **safe_attributes(fields), "operation_type": scope}
    with operation("plugin.credential_validation", **attributes) as audit:
        if parent:
            parent.enrich(**{key: fields.get(key) for key in ("plugin_id", "plugin_unique_identifier", "user_id")})
        audit.result = "false"
        yield audit
        if parent:
            parent.result = audit.result
