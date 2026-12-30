"""Sample complete runs consistently with Runner. Only opaque UUIDs and timing counters leave this module."""

import hashlib
import json
import logging
import socket
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter
from uuid import UUID

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from google.protobuf.message import Message
from sqlalchemy import event
from sqlalchemy.engine import Engine

from configs import dify_config

logger = logging.getLogger(__name__)
_replica = socket.gethostname()
_current: ContextVar[dict[str, int | float | str] | None] = ContextVar("runner_audit", default=None)


def _before_sql(conn, cursor, statement, parameters, context, executemany) -> None:
    """Start a cursor timer only inside sampled handlers; never retain statement text or parameters."""
    if _current.get() is not None:
        context._runner_sql_start = perf_counter()


def _after_sql(conn, cursor, statement, parameters, context, executemany) -> None:
    """Add completed cursor executions to the current handler's SQL total."""
    record = _current.get()
    start = getattr(context, "_runner_sql_start", None)
    if record is not None and start is not None:
        record["sql_ms"] = float(record.get("sql_ms", 0)) + (perf_counter() - start) * 1000
        record["sql_count"] = int(record.get("sql_count", 0)) + 1


def observe_sql(engine: Engine) -> None:
    """Install cursor timers once on the host's engine when sampling is enabled."""
    if not event.contains(engine, "before_cursor_execute", _before_sql):
        event.listen(engine, "before_cursor_execute", _before_sql)
        event.listen(engine, "after_cursor_execute", _after_sql)


def sampled(run_id: str) -> bool:
    """Accept canonical run UUIDs in the configured SHA-256 bucket; skip other caller-supplied strings."""
    percent = dify_config.APP_RUNNER_AUDIT_PERCENT
    if not percent or len(run_id) != 36:
        return False
    try:
        return (
            str(UUID(run_id)) == run_id and int.from_bytes(hashlib.sha256(run_id.encode()).digest()[:4]) % 100 < percent
        )
    except ValueError:
        return False


@contextmanager
def phase(name: str) -> Generator[None]:
    """Accumulate elapsed milliseconds for a fixed internal phase, preserving exceptions."""
    record = _current.get()
    start = perf_counter()
    try:
        yield
    finally:
        if record is not None:
            record[name] = float(record.get(name, 0)) + (perf_counter() - start) * 1000


class Call:
    """Collect counts and event offsets without retaining protobufs."""

    def __init__(self, method: str, request: Message, run_id: str, role: str) -> None:
        """Start a sampled call with a trusted method name and validated run ID."""
        self.start = perf_counter()
        self.fields: dict[str, int | float | str] = {
            "audit": "runner_rpc",
            "role": role,
            "replica": _replica,
            "run_id": run_id,
            "method": method,
            "request_bytes": request.ByteSize(),
            "response_bytes": 0,
            "count": 0,
        }
        self.attempt(
            getattr(request, "expected_task_id", "")
            or getattr(getattr(request, "key", None), "task_id", "")
            or getattr(getattr(request, "identity", None), "attempt_id", "")
        )
        if method in ("BatchSaveNodeExecutions", "PublishReplay"):
            self.fields["batch_size"] = len(getattr(request, "executions", getattr(request, "events", ())))

    def attempt(self, value: str) -> None:
        """Keep only canonical task UUIDs; ignore missing or malformed values."""
        if len(value) == 36:
            try:
                if str(UUID(value)) == value:
                    self.fields["attempt"] = value
            except ValueError:
                pass

    def receive(self, message: Message) -> None:
        """Count one response and capture stream milestones without copying event contents."""
        if isinstance(message, app.ApplicationEvent):
            elapsed = (perf_counter() - self.start) * 1000
            self.fields.setdefault("first_ms", elapsed)
            if message.WhichOneof("event") in ("workflow_finished", "workflow_paused") or message.event_type in (
                "workflow_finished",
                "workflow_failed",
                "workflow_stopped",
                "workflow_paused",
            ):
                self.fields["terminal_ms"] = elapsed
        if "attempt" not in self.fields:
            self.attempt(getattr(message, "task_id", ""))
        self.fields["count"] = int(self.fields["count"]) + 1
        self.fields["response_bytes"] = int(self.fields["response_bytes"]) + message.ByteSize()


@contextmanager
def rpc(
    method: str, request: Message, timeout: float | None, context: grpc.ServicerContext | None = None
) -> Generator[Call | None]:
    """Observe a client call or host handler; propagate errors and never log details or metadata."""
    run_id = getattr(request, "run_id", "") or getattr(getattr(request, "key", None), "run_id", "")
    if not sampled(run_id):
        yield None
        return
    call = Call(method, request, run_id, "host_server" if context is not None else "api_client")
    if timeout is not None:
        call.fields["deadline_ms"] = timeout * 1000
    token = _current.set(call.fields) if context is not None else None
    status = grpc.StatusCode.OK
    try:
        yield call
    except BaseException as exc:
        status = grpc.StatusCode.CANCELLED if isinstance(exc, GeneratorExit) else grpc.StatusCode.UNKNOWN
        if isinstance(exc, grpc.Call):
            status = exc.code() or status
        raise
    finally:
        if token is not None:
            _current.reset(token)
        if context is not None:
            status = getattr(context, "code", lambda: None)() or status
        call.fields.update(status=status.name, duration_ms=(perf_counter() - call.start) * 1000)
        logger.info("%s", json.dumps(call.fields, separators=(",", ":")))


class HostAudit(grpc.ServerInterceptor):
    """Measure the execution and replay methods used by the scale benchmark."""

    def intercept_service(self, continuation, handler_call_details):
        """Wrap only registered unary handlers, retaining their serializers and error contract."""
        handler = continuation(handler_call_details)
        method = handler_call_details.method.rsplit("/", 1)[-1]
        if handler is None or method not in {
            "StartRun",
            "BatchSaveNodeExecutions",
            "FinishRun",
            "PublishReplay",
            "ReadReplay",
        }:
            return handler

        def measured(request, context):
            """Return the original RPC result or propagate its failure."""
            with rpc(method, request, context.time_remaining(), context) as call:
                response = handler.unary_unary(request, context)
                if call is not None:
                    call.receive(response)
                return response

        return grpc.unary_unary_rpc_method_handler(measured, handler.request_deserializer, handler.response_serializer)
