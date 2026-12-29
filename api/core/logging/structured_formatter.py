"""Structured JSON log formatter for Dify."""

import logging
import traceback
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NotRequired, TypedDict, override

import orjson

from configs import dify_config
from core.logging.context import IdentityContext, get_logging_context, get_trace_context

_API_ROOT = Path(__file__).parents[2]


def _caller(record: logging.LogRecord) -> str:
    """Qualify API sources without exposing installation paths for dependencies."""
    path = Path(record.pathname)
    if path.is_relative_to(_API_ROOT) and "site-packages" not in path.parts:
        return f"{path.relative_to(_API_ROOT).as_posix()}:{record.lineno}"
    return f"{record.filename}:{record.lineno}"


class IdentityDict(TypedDict, total=False):
    tenant_id: str
    user_id: str
    user_type: str


class LogDict(TypedDict):
    ts: str
    severity: str
    service: str
    caller: str
    message: str
    trace_id: NotRequired[str]
    span_id: NotRequired[str]
    identity: NotRequired[IdentityDict]
    attributes: NotRequired[dict[str, Any]]
    stack_trace: NotRequired[str]


class StructuredJSONFormatter(logging.Formatter):
    """
    JSON log formatter following the specified schema:
    {
      "ts": "ISO 8601 UTC",
      "severity": "INFO|ERROR|WARN|DEBUG",
      "service": "service name",
      "caller": "file:line",
      "trace_id": "hex 32",
      "span_id": "hex 16",
      "identity": { "tenant_id", "user_id", "user_type" },
      "message": "log message",
      "attributes": { ... },
      "stack_trace": "..."
    }
    """

    SEVERITY_MAP: dict[int, str] = {
        logging.DEBUG: "DEBUG",
        logging.INFO: "INFO",
        logging.WARNING: "WARN",
        logging.ERROR: "ERROR",
        logging.CRITICAL: "ERROR",
    }

    def __init__(self, service_name: str | None = None):
        super().__init__()
        self._service_name = service_name or dify_config.APPLICATION_NAME

    @override
    def format(self, record: logging.LogRecord) -> str:
        log_dict = self._build_log_dict(record)
        try:
            return orjson.dumps(log_dict).decode("utf-8")
        except TypeError:
            # Fallback: convert non-serializable objects to string
            import json

            return json.dumps(log_dict, default=str, ensure_ascii=False)

    def _build_log_dict(self, record: logging.LogRecord) -> LogDict:
        """Serialize one emission snapshot and leave the caller’s business attributes unchanged."""
        log_dict: LogDict = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "severity": self.SEVERITY_MAP.get(record.levelno, "INFO"),
            "service": self._service_name,
            "caller": _caller(record),
            "message": record.getMessage(),
        }

        # Use the emission-time snapshot when filtered, even when formatting later.
        fields = vars(record)
        if "_dify_trace_context" in fields:
            trace_id, span_id = fields["_dify_trace_context"]
        else:
            trace_id, span_id = get_trace_context()
        if trace_id and span_id:
            log_dict["trace_id"] = trace_id
            log_dict["span_id"] = span_id

        context = fields.get("_dify_logging_context") or get_logging_context()
        identity = self._extract_identity(record, context.identity)
        if identity:
            log_dict["identity"] = identity

        # Preserve business extras without mutating a mapping shared by handlers.
        extras = fields.get("attributes")
        attributes = dict(extras) if isinstance(extras, Mapping) else {}
        attributes.update(context.execution_attributes())
        if attributes:
            log_dict["attributes"] = attributes

        if record.levelno >= logging.ERROR:
            if record.exc_info:
                log_dict["stack_trace"] = self._format_exception(record.exc_info)
            elif record.stack_info:
                log_dict["stack_trace"] = record.stack_info

        return log_dict

    def _extract_identity(self, record: logging.LogRecord, snapshot: IdentityContext) -> IdentityDict | None:
        """Use the emission snapshot as a unit when the identity filter is absent."""
        fields = vars(record)
        if fields.keys().isdisjoint(("tenant_id", "user_id", "user_type")):
            tenant_id, user_id, user_type = snapshot
        else:
            tenant_id = fields.get("tenant_id")
            user_id = fields.get("user_id")
            user_type = fields.get("user_type")

        if not any([tenant_id, user_id, user_type]):
            return None

        identity: IdentityDict = {}
        if tenant_id:
            identity["tenant_id"] = tenant_id
        if user_id:
            identity["user_id"] = user_id
        if user_type:
            identity["user_type"] = user_type
        return identity

    def _format_exception(self, exc_info: tuple[Any, ...]) -> str:
        if exc_info and exc_info[0] is not None:
            return "".join(traceback.format_exception(*exc_info))
        return ""
