"""Single-line structured JSON logging for the Dify Agent run server.

This module configures logging only for the ``dify_agent`` logger hierarchy and
never mutates Python's root logger or Uvicorn's loggers. Under Uvicorn's default
logging configuration, neither the root logger nor ``dify_agent`` has handlers,
so runtime errors previously fell back to ``logging.lastResort``, splitting
exception tracebacks across multiple stderr lines and dropping ``extra`` fields
such as ``run_id``.

Emitted JSON objects align with Dify API's structured log schema (``ts``,
``severity``, ``service``, ``caller``, ``message``, plus optional ``attributes``
and ``stack_trace``). Propagation on ``dify_agent`` intentionally stays enabled
(``propagate = True``): under Uvicorn's handler-free root logger each record is
written once as JSON to stderr, while root-attached collectors (such as pytest's
``caplog`` or external telemetry handlers) continue receiving ``dify_agent.*``
records.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any, ClassVar, override

# Built-in LogRecord attributes plus Formatter-populated fields excluded when
# collecting caller-supplied ``extra={...}`` entries into ``attributes``.
_STANDARD_RECORD_ATTRIBUTES = frozenset(
    {
        *logging.LogRecord("", 0, "", 0, "", (), None).__dict__,
        "asctime",
        "message",
    }
)


class AgentJSONFormatter(logging.Formatter):
    """Format each ``LogRecord`` as a single-line compact JSON object.

    Schema:
        - ``ts``: ISO 8601 UTC timestamp with millisecond precision (``...Z``)
          derived from ``record.created``.
        - ``severity``: Mapped from ``record.levelno`` (``WARNING`` -> ``"WARN"``,
          ``CRITICAL`` -> ``"ERROR"``), falling back to ``record.levelname`` for
          custom levels.
        - ``service``: Configured service name (default ``"dify-agent"``).
        - ``caller``: ``"<filename>:<lineno>"``.
        - ``message``: ``record.getMessage()``.
        - ``attributes``: Omitted when empty; otherwise all non-standard
          ``record.__dict__`` entries supplied via ``extra={...}``.
        - ``stack_trace``: Omitted when absent; otherwise formatted exception
          info (``record.exc_text`` or ``formatException(record.exc_info)``)
          and/or ``formatStack(record.stack_info)``, included for any log level.

    Serialization uses ``json.dumps(..., default=str)`` with ASCII escaping so
    non-JSON-native extras degrade cleanly to strings and every formatted record
    is guaranteed to occupy a single physical line with no raw line breaks
    (including ``\\n``, ``\\r``, and Unicode line separators).
    """

    SEVERITY_MAP: ClassVar[dict[int, str]] = {
        logging.DEBUG: "DEBUG",
        logging.INFO: "INFO",
        logging.WARNING: "WARN",
        logging.ERROR: "ERROR",
        logging.CRITICAL: "ERROR",
    }

    def __init__(self, service_name: str = "dify-agent") -> None:
        super().__init__()
        self._service_name = service_name

    @override
    def format(self, record: logging.LogRecord) -> str:
        log_dict: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "severity": self.SEVERITY_MAP.get(record.levelno, record.levelname),
            "service": self._service_name,
            "caller": f"{record.filename}:{record.lineno}",
            "message": record.getMessage(),
        }
        attributes = {key: value for key, value in record.__dict__.items() if key not in _STANDARD_RECORD_ATTRIBUTES}
        if attributes:
            log_dict["attributes"] = attributes

        stack_parts: list[str] = []
        if record.exc_text:
            stack_parts.append(record.exc_text)
        elif record.exc_info and record.exc_info[0] is not None:
            formatted_exception = self.formatException(record.exc_info)
            if formatted_exception:
                stack_parts.append(formatted_exception)
        if record.stack_info:
            formatted_stack = self.formatStack(record.stack_info)
            if formatted_stack:
                stack_parts.append(formatted_stack)
        if stack_parts:
            log_dict["stack_trace"] = "\n".join(stack_parts)

        return json.dumps(log_dict, default=str, separators=(",", ":"))


def configure_agent_logging() -> None:
    """Install the default JSON stderr handler on ``logging.getLogger("dify_agent")``.

    This setup is idempotent and respects external logging configuration: if
    ``dify_agent`` already has any handlers attached (from an earlier
    ``create_app()`` call or an operator-supplied ``--log-config``), it returns
    immediately without modifying handlers or level. Otherwise it attaches a
    ``logging.StreamHandler()`` (writing to ``sys.stderr``) configured with
    ``AgentJSONFormatter()`` and sets the logger level to ``logging.INFO`` only
    when the current level is ``logging.NOTSET`` (preserving explicit pre-set
    levels). ``propagate`` is left untouched (``True`` by default) so records
    emit once under Uvicorn's handler-free root logger while still reaching
    root-attached collectors such as pytest ``caplog``.
    """
    logger = logging.getLogger("dify_agent")
    if logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(AgentJSONFormatter())
    logger.addHandler(handler)
    if logger.level == logging.NOTSET:
        logger.setLevel(logging.INFO)


__all__ = ["AgentJSONFormatter", "configure_agent_logging"]
