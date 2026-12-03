"""Sanitized diagnostics for a failed IM provider operation."""

import logging

from core.human_input_v2.entities import IMProvider


def log_provider_failure(
    logger: logging.Logger,
    provider: IMProvider,
    operation: str,
    *,
    reason: str,
    error: Exception | None = None,
    provider_error_code: str | int | None = None,
    http_status: int | None = None,
) -> None:
    """Log a safe failure reason and the exception traceback or current call stack."""
    exc_info = None
    if error is not None:
        # SDK exception strings can contain request URLs, response bodies, or credentials.
        safe_error = Exception(f"{type(error).__qualname__}: {reason}")
        exc_info = (type(safe_error), safe_error, error.__traceback__)
    attributes = {
        "im_provider": provider.value,
        "operation": operation,
        "provider_error_code": provider_error_code,
        "http_status": http_status,
        "reason": reason,
    }
    logger.error(
        "IM provider operation failed: im_provider=%(im_provider)s operation=%(operation)s "
        "provider_error_code=%(provider_error_code)r http_status=%(http_status)s reason=%(reason)s",
        attributes,
        exc_info=exc_info,
        stack_info=error is None,
        extra={"attributes": attributes},
        stacklevel=2,
    )
