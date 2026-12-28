"""Refusals of the authorization server, without protocol status; the transport decides how each is answered."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

CONNECTIONS_UNAVAILABLE = "MCP connections are not enabled"


class OAuthErrorCode(StrEnum):
    """The OAuth error codes this server answers with (RFC 6749, RFC 7591, RFC 8628, RFC 8707)."""

    INVALID_REQUEST = "invalid_request"
    INVALID_CLIENT = "invalid_client"
    INVALID_GRANT = "invalid_grant"
    INVALID_SCOPE = "invalid_scope"
    INVALID_TARGET = "invalid_target"
    UNSUPPORTED_GRANT_TYPE = "unsupported_grant_type"
    UNSUPPORTED_RESPONSE_TYPE = "unsupported_response_type"
    INVALID_CLIENT_METADATA = "invalid_client_metadata"
    INVALID_REDIRECT_URI = "invalid_redirect_uri"
    ACCESS_DENIED = "access_denied"
    SLOW_DOWN = "slow_down"
    TEMPORARILY_UNAVAILABLE = "temporarily_unavailable"


class AuthorizationServerError(Exception):
    """A client-visible refusal: a stable ``code``, a ``message`` for people and optional ``details``."""

    def __init__(self, code: str, message: str, details: Mapping[str, object] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details: Mapping[str, object] = details or {}


class ResourceUnavailableError(AuthorizationServerError):
    """The deployment does not offer the resource (or any resource) a Console or registration call is for."""

    def __init__(self) -> None:
        super().__init__("agent_access_unavailable", CONNECTIONS_UNAVAILABLE)


class ConnectionNotFoundError(AuthorizationServerError):
    """The account has no live connection with that id."""

    def __init__(self) -> None:
        super().__init__("connection_not_found", "Connection not found")


class SignInLimitReachedError(AuthorizationServerError):
    """The member already has the most sign-ins one MCP server allows."""

    def __init__(self, limit: int) -> None:
        super().__init__(
            "sign_in_limit_reached",
            f"You have {limit} agents signed in to this MCP server. Disconnect one before connecting another.",
            {"limit": limit},
        )


class WorkspaceChangedError(AuthorizationServerError):
    """The member approved for a workspace that is no longer the active one, so the page showed another."""

    def __init__(self) -> None:
        super().__init__("workspace_changed", "Your workspace changed. Reload the page and review the request again.")


class InvalidAuthorizationRequestError(AuthorizationServerError):
    """An authorization request or consent answer the server or the resource cannot accept."""


class OAuthError(AuthorizationServerError):
    """An RFC 6749 error response (``{error, error_description}``) of the token, revocation or registration endpoint.

    ``retry_after`` is the number of seconds a rate-limited caller should wait.
    """

    def __init__(self, code: OAuthErrorCode, description: str, *, retry_after: int | None = None) -> None:
        super().__init__(code, description)
        self.retry_after = retry_after


class RegistrationClosedError(OAuthError):
    """Dynamic client registration is turned off for this deployment."""

    def __init__(self) -> None:
        super().__init__(OAuthErrorCode.ACCESS_DENIED, "Client registration is turned off")


class RegistrationThrottledError(OAuthError):
    """Too many registrations in the current window; ``retry_after`` is the seconds until it reopens."""

    def __init__(self, code: OAuthErrorCode, description: str, *, retry_after: int) -> None:
        super().__init__(code, description, retry_after=retry_after)
