from typing import Literal


class AppGenerateError(ValueError):
    """Base application-generation failure; response boundaries choose the public representation."""


class ModerationInvocationError(AppGenerateError):
    """A model moderation failure that consumers must not downgrade to a best-effort result."""

    error_code: Literal["moderation_rejected", "moderation_unavailable"]


class GenerateTaskStoppedError(Exception):
    pass


def format_exception_message(exc: Exception) -> str:
    """Return a non-blank error string for an exception, preferring `str(exc)`, then `.description`, then class name."""
    message = str(exc)
    if message.strip():
        return message
    description = getattr(exc, "description", None)
    if isinstance(description, str) and description.strip():
        return description
    return type(exc).__name__
