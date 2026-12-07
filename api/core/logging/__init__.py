"""Structured logging components for Dify."""

from core.logging.context import (
    clear_request_context,
    get_request_id,
    get_trace_id,
    init_request_context,
)
from core.logging.filters import IdentityContextFilter, TraceContextFilter
from core.logging.structured_formatter import StructuredJSONFormatter

# Audit trail for agent config mutations. Routed under its own name so
# deployments can keep it enabled independently of the general app logger.
AGENT_AUDIT_LOGGER_NAME = "dify.audit.agent_config"

__all__ = [
    "AGENT_AUDIT_LOGGER_NAME",
    "IdentityContextFilter",
    "StructuredJSONFormatter",
    "TraceContextFilter",
    "clear_request_context",
    "get_request_id",
    "get_trace_id",
    "init_request_context",
]
