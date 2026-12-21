"""One-line JSON logging for the Dify Agent server."""

import json
import logging
import sys
import traceback
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, TextIO, override

_STANDARD_RECORD_ATTRIBUTES = frozenset(
    {
        *logging.LogRecord("", 0, "", 0, "", (), None).__dict__,
        "asctime",
        "message",
        "taskName",
    }
)


class AgentJSONFormatter(logging.Formatter):
    """Format each record as one JSON line, including exception tracebacks."""

    SEVERITY_MAP: dict[int, str] = {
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
            "severity": self.SEVERITY_MAP.get(record.levelno, "INFO"),
            "service": self._service_name,
            "caller": f"{record.filename}:{record.lineno}",
            "message": record.getMessage(),
        }
        for field_name in ("trace_id", "span_id"):
            value = getattr(record, field_name, None)
            if value:
                log_dict[field_name] = value
        attributes = self._extract_attributes(record)
        if attributes:
            log_dict["attributes"] = attributes
        if record.exc_info and record.exc_info[0] is not None:
            log_dict["stack_trace"] = "".join(traceback.format_exception(*record.exc_info))
        elif record.stack_info:
            log_dict["stack_trace"] = record.stack_info
        return json.dumps(log_dict, ensure_ascii=False, default=str, separators=(",", ":"))

    @staticmethod
    def _extract_attributes(record: logging.LogRecord) -> dict[str, Any]:
        attributes: dict[str, Any] = {}
        record_attributes = getattr(record, "attributes", None)
        if isinstance(record_attributes, Mapping):
            attributes.update(record_attributes)
        for key, value in record.__dict__.items():
            if key in _STANDARD_RECORD_ATTRIBUTES or key == "attributes":
                continue
            attributes.setdefault(key, value)
        return attributes


def configure_agent_logging(stream: TextIO | None = None) -> None:
    """Install the process JSON handler on the ``dify_agent`` logger hierarchy.

    ``stream`` is injectable for tests; production writes to stderr, matching the
    stream Python's fallback handler already used.
    """
    logger = logging.getLogger("dify_agent")
    for handler in list(logger.handlers):
        if getattr(handler, "_dify_agent_json_handler", False):
            logger.removeHandler(handler)
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(AgentJSONFormatter())
    setattr(handler, "_dify_agent_json_handler", True)
    logger.addHandler(handler)


__all__ = ["AgentJSONFormatter", "configure_agent_logging"]
