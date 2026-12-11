"""Types, errors and ports shared by the authorization server modules, and what a resource registers with.

Nothing here touches the database or Redis, so a resource's own contracts can import it.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol, overload
from urllib.parse import urlsplit

from constants.oauth_bearer import TokenType

ClientMetadataFetcher = Callable[[str], tuple[int, bytes]]
Clock = Callable[[], datetime]

CONNECTIONS_UNAVAILABLE = "MCP connections are not enabled"

# PostgreSQL partial unique indexes treat NULLs as distinct. Account tokens use
# a non-null issuer so the active-token uniqueness key remains stable.
ACCOUNT_ISSUER_SENTINEL = "dify:account"

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]", "::1"})


class Reach(StrEnum):
    """Which workspaces a connection covers."""

    WORKSPACE = "workspace"
    ALL = "all"

    def grant_tenant_id(self, workspace_id: str) -> str | None:
        """The grant's ``tenant_id`` when consent was given in ``workspace_id``; None means every workspace."""
        return None if self is Reach.ALL else workspace_id


class GrantKind(StrEnum):
    """How a connection was made: an OAuth sign-in, or a personal token minted in the Console."""

    OAUTH = "oauth"
    PERSONAL = "personal"


# How a client is known: a metadata document it points to, or dynamic registration.
class ClientKind(StrEnum):
    CIMD = "cimd"
    DCR = "dcr"


class ConsentSection(StrEnum):
    """A server's own field on the consent page; the web shows one component per member."""

    KNOWLEDGE_BASES = "knowledge_bases"


@dataclass(frozen=True, slots=True)
class ConsentForm:
    """The consent page as data.

    ``reaches``: several let the member pick, the first being the default; one is shown fixed.
    The access choice is not here: it shows when the resource has more than one scope.
    """

    reaches: tuple[Reach, ...]
    sections: tuple[ConsentSection, ...] = ()


@dataclass(frozen=True, slots=True)
class ResourceSpec:
    """The constants of one protected resource.

    ``path`` is what new ``oauth_grants.resource`` rows store; ``aliases`` are older paths that
    stored grants may still carry. ``scopes`` run from least to most access.
    """

    path: str
    aliases: tuple[str, ...]
    name: str
    scopes: tuple[str, ...]
    default_scope: str
    consent: ConsentForm
    token_row_client_id: str
    audit_grant_created: str
    audit_grant_revoked: str

    @property
    def paths(self) -> tuple[str, ...]:
        return (self.path, *self.aliases)


class ResourcePolicy(Protocol):
    """The resource's say in a connection: whether it is offered, what consent covers, what a grant is limited to."""

    def enabled(self) -> bool:
        """Whether this deployment offers connections to the resource."""
        ...

    def describe_consent(self, *, account_id: str, tenant_id: str) -> Mapping[ConsentSection, Mapping[str, object]]:
        """What each section of the resource's consent form shows, one entry per section."""
        ...

    def check_consent(self, *, account_id: str, tenant_id: str, section: ConsentSection, answer: object) -> object:
        """The JSON-shaped limits the member approved in ``section``, or ``AccessError``.

        The limits of every section travel in the authorization code and come back to ``on_grant_created``.
        """
        ...

    def on_grant_created(self, *, grant_id: str, tenant_id: str | None, limits: object) -> None:
        """Store the approved limits of a new grant, in a transaction of its own.

        Called once the grant is committed; ``tenant_id`` None means every workspace. ``limits``
        maps each section to what ``check_consent`` returned for it. If it raises, the server
        revokes the grant.
        """
        ...


class RevocationReason(StrEnum):
    """Why a connection was ended, as its audit record states."""

    DISCONNECTED = "disconnected"
    REPLACED = "replaced"
    GRANT_LIMITS_NOT_STORED = "grant_limits_not_stored"
    AUTHORIZATION_CODE_REPLAYED = "authorization_code_replayed"
    REFRESH_TOKEN_REUSED = "refresh_token_reused"
    CLIENT_REVOCATION = "client_revocation"


class OAuthError(Exception):
    """An RFC 6749 error response (`{error, error_description}`).

    ``retry_after`` is the number of seconds a rate-limited caller should wait; the HTTP layer
    sends it as the ``Retry-After`` header.
    """

    def __init__(self, error: str, description: str, status: int = 400, *, retry_after: int | None = None) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.status = status
        self.retry_after = retry_after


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


@dataclass(frozen=True, slots=True)
class AuthorizationUrlSettings:
    """The configured public bases: the issuer, MCP servers and token endpoints on the API host, consent on the web.

    A base left empty is taken from the request's own host, which is whatever the caller put in the
    ``Host`` header. That is good enough to answer the caller but never trusted for a security
    decision: a discovery document built from it must not be publicly cacheable. Production
    deployments should set both.
    """

    service_api_url: str
    console_web_url: str

    @property
    def configured(self) -> bool:
        """Whether every public URL comes from configuration, none from the request's ``Host`` header."""
        return bool(self.service_api_url and self.console_web_url)

    def for_request(self, request_root: str) -> AuthorizationUrls:
        """The public URLs, with ``request_root`` standing in for a base that is not configured."""
        api_base = (self.service_api_url or request_root).rstrip("/")
        web_base = (self.console_web_url or request_root).rstrip("/")
        oauth_base = f"{api_base}/openapi/v1/oauth"
        return AuthorizationUrls(
            issuer=api_base,
            authorize=f"{web_base}/account/mcp/authorize",
            token=f"{oauth_base}/token",
            register=f"{oauth_base}/register",
            revocation=f"{oauth_base}/revoke",
        )


class ChallengeError(StrEnum):
    """The RFC 6750 error a 401 or 403 challenge names."""

    INVALID_TOKEN = "invalid_token"
    INSUFFICIENT_SCOPE = "insufficient_scope"


def challenge(
    spec: ResourceSpec,
    urls: AuthorizationUrls,
    *,
    served_path: str,
    error: ChallengeError | None = None,
    scope: str | None = None,
) -> str:
    """The ``WWW-Authenticate`` value of a resource served at ``served_path``; ``scope`` None asks for its default."""
    value = (
        f'Bearer resource_metadata="{urls.resource_metadata_url(served_path)}", scope="{scope or spec.default_scope}"'
    )
    if error is not None:
        value += f', error="{error}"'
    return value


class InvalidToken(Exception):  # noqa: N818
    """The bearer is unknown, not live, or not for the server it was sent to."""


@dataclass(frozen=True, slots=True)
class VerifiedBearer:
    """What a bearer may do on the server that verified it."""

    token_type: TokenType
    token_id: str
    # None for an external SSO subject, which has no account.
    account_id: str | None
    # Email, client and expiry are None only when the token cache entry did not hold them; the
    # issuer may also be None in the row itself.
    subject_email: str | None
    subject_issuer: str | None
    client_id: str | None
    # None for a token with no grant: a device token.
    grant_id: str | None
    # The grant's scopes; for a token with no grant, its subject's.
    scopes: frozenset[str]
    # None means every workspace.
    tenant_ids: frozenset[str] | None
    expires_at: datetime | None


class BearerVerifier(Protocol):
    def verify(self, token: str, *, resource: str) -> VerifiedBearer:
        """The bearer as the server at ``resource`` (a path or alias) sees it, or ``InvalidToken``."""
        ...


@dataclass(frozen=True, slots=True)
class StoredGrant:
    grant_id: str
    resource: str
    scopes: frozenset[str]
    # None means every workspace.
    tenant_id: str | None

    @property
    def tenant_ids(self) -> frozenset[str] | None:
        return None if self.tenant_id is None else frozenset({self.tenant_id})


@dataclass(frozen=True, slots=True)
class StoredToken:
    """A live token row and its live grant."""

    token_id: str
    # None when read from the token cache, which does not hold it.
    prefix: str | None
    # None for an external SSO subject.
    account_id: str | None
    # Email, client and expiry are None only when the token cache entry did not hold them; the
    # issuer may also be None in the row itself.
    subject_email: str | None
    subject_issuer: str | None
    client_id: str | None
    expires_at: datetime | None
    # None for a token with no grant: a device token.
    grant: StoredGrant | None


class TokenLookup(Protocol):
    def find_live(self, token_hash: str) -> StoredToken | None:
        """The live row stored under ``token_hash``; None when there is none or its grant has ended."""
        ...


@dataclass(frozen=True, slots=True)
class IssuedToken:
    """A new personal token: shown to its owner once, then only its grant remains to refer to."""

    grant_id: str
    token: str


class GrantIssuer(Protocol):
    def issue_personal_token(
        self,
        *,
        account_id: str,
        tenant_id: str,
        name: str,
        scopes: Sequence[str],
        expires_at: datetime | None,
        limits: object,
    ) -> IssuedToken:
        """Mint a token on a new personal grant; ``expires_at`` None means never.

        ``limits`` reach the resource's ``on_grant_created`` as a sign-in's consent answers do.
        """
        ...


@dataclass(frozen=True, slots=True)
class Connection:
    """One live grant of an account, on one MCP server."""

    grant_id: str
    # The server's own path, whichever of its paths the grant was stored under.
    resource_path: str
    resource_name: str
    kind: GrantKind
    name: str
    # None for a personal token, or when the client's registration is gone.
    client_name: str | None
    account_id: str
    # None means every workspace.
    tenant_id: str | None
    scopes: tuple[str, ...]
    created_at: datetime
    # None means no expiry.
    expires_at: datetime | None
    # None means never used.
    last_used_at: datetime | None
    # None for an OAuth connection, whose tokens are never shown.
    token_hint: str | None


class ConnectionDirectory(Protocol):
    """An account's live connections across every server, and the one way to end one."""

    def list_connections(self, *, account_id: str) -> tuple[Connection, ...]:
        """The account's live connections, newest first."""
        ...

    def list_workspace_connections(self, *, tenant_id: str, resource_path: str) -> tuple[Connection, ...]:
        """Every member's live connections to one server in one workspace, newest first.

        A connection that reaches every workspace is not listed.
        """
        ...

    def revoke_connection(self, *, account_id: str, grant_id: str) -> None:
        """End a connection of ``account_id`` and every token under it, or raise ``AccessError`` 404.

        A connection already revoked, or another account's, is not found; an expired one can still be ended.
        """
        ...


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


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def is_loopback_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        hostname = parts.hostname or ""
    except ValueError:
        return False
    return parts.scheme == "http" and (hostname in _LOOPBACK_HOSTS or f"[{hostname}]" in _LOOPBACK_HOSTS)
