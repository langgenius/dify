"""Logging filters for structured logging."""

import logging
from typing import override

from core.logging.context import get_identity_context, get_logging_context, get_trace_context


class TraceContextFilter(logging.Filter):
    """Snapshot the active OTel pair and independent correlation IDs at emission."""

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        """Replace any caller-supplied trace IDs with the current valid pair or empty values."""
        pair = get_trace_context()
        record._dify_trace_context = pair
        record.trace_id, record.span_id = pair
        context = get_logging_context()
        record._dify_logging_context = context
        record.req_id = context.request_id
        record.app_id = context.app_id
        record.workflow_run_id = context.workflow_run_id
        return True


class IdentityContextFilter(logging.Filter):
    """Add an identity snapshot without invoking authentication or database work.

    Logging can run while other libraries hold internal locks, so this filter must
    only read primitive ContextVar values populated by authentication boundaries.
    """

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        identity = get_identity_context()
        record.tenant_id = identity.tenant_id
        record.user_id = identity.user_id
        record.user_type = identity.user_type
        return True
