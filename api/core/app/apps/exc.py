from typing import Literal


class AppGenerateError(ValueError):
    """Base application-generation failure; response boundaries choose the public representation."""


class ModerationInvocationError(AppGenerateError):
    """A model moderation failure that consumers must not downgrade to a best-effort result."""

    error_code: Literal["moderation_rejected", "moderation_unavailable"]


class GenerateTaskStoppedError(Exception):
    pass


def format_exception_message(exc: Exception, *, prefer_description: bool = False) -> str:
    """Return a non-blank error string for an exception, falling back to its class name."""
    message = str(exc)
    description = getattr(exc, "description", None)
    description_text = description if isinstance(description, str) else ""
    candidates = (description_text, message) if prefer_description else (message, description_text)
    for candidate in candidates:
        if candidate.strip():
            return candidate
    return type(exc).__name__
