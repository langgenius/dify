"""Types, errors and ports shared by the authorization server modules.

Nothing here touches the database or Redis, so a resource's own contracts can import it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, overload

ClientMetadataFetcher = Callable[[str], tuple[int, bytes]]
Clock = Callable[[], datetime]

CONNECTIONS_UNAVAILABLE = "MCP connections are not enabled"


class AccessError(Exception):
    """A client-visible failure of a Console call (consent page, connection management)."""

    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}


def access_unavailable() -> AccessError:
    """The refusal of a Console or registration call while the deployment does not offer the resource."""
    return AccessError(404, "agent_access_unavailable", CONNECTIONS_UNAVAILABLE)


@dataclass(frozen=True, slots=True)
class AuthorizationServerSettings:
    """What the deployment decides for every resource the server protects.

    ``client_metadata_hosts`` holds lower-case host names; empty admits any host.
    """

    refresh_token_ttl: timedelta
    client_registration_enabled: bool
    client_metadata_hosts: frozenset[str]
    client_registrations_per_ip_per_hour: int
    client_registrations_per_hour: int


@dataclass(frozen=True, slots=True)
class AuthorizationUrls:
    """Public URLs of the authorization server, as the request reaches this deployment.

    The resources it protects live on the issuer's host.
    """

    issuer: str
    authorize: str
    token: str
    register: str
    revocation: str

    def resource_url(self, path: str) -> str:
        return f"{self.issuer}{path}"

    def resource_metadata_url(self, path: str) -> str:
        """Where the RFC 9728 document of the resource is; a 401 points the client to it."""
        return f"{self.issuer}/.well-known/oauth-protected-resource{path}"


class AuthorizationRedis(Protocol):
    """The Redis commands the authorization server uses: authorization codes, rate counters, the token cache."""

    def get(self, name: str, /) -> Any: ...

    def set(self, name: str, value: str, /, *, ex: int, nx: bool) -> Any: ...

    def setex(self, name: str, time: int, value: str, /) -> Any: ...

    def delete(self, *names: str | bytes) -> int: ...

    def incr(self, name: str, /) -> int: ...

    def expire(self, name: str, time: int, /) -> Any: ...

    def ttl(self, name: str, /) -> int: ...


def utcnow() -> datetime:
    """The default clock of the authorization server."""
    return datetime.now(UTC)


@overload
def aware(value: datetime) -> datetime: ...


@overload
def aware(value: datetime | None) -> datetime | None: ...


def aware(value: datetime | None) -> datetime | None:
    """Dialects without zone-aware DATETIME (MySQL, SQLite) return naive values stored in UTC."""
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
