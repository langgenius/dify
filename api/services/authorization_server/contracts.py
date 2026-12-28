"""Types and ports shared by the authorization server modules, and what a resource registers with.

Nothing here touches the database or Redis, so a resource's own contracts can import it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol
from urllib.parse import urlsplit

from constants.oauth_bearer import TokenType
from services.authorization_server.errors import InvalidAuthorizationRequestError, OAuthErrorCode

# The status and body of a client metadata document; body None when it is too large or cannot be measured.
ClientMetadataFetcher = Callable[[str], tuple[int, bytes | None]]
Clock = Callable[[], datetime]

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]", "::1"})
# Live OAuth sign-ins one account may hold on one MCP server; personal tokens are not counted.
MAX_SIGN_INS_PER_SERVER = 50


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


@dataclass(frozen=True, slots=True)
class ConsentForm:
    """The consent page as data.

    ``reaches``: several let the member pick, the first being the default; one is shown fixed.
    The access choice is not here: it shows when the resource has more than one scope.
    """

    reaches: tuple[Reach, ...]


@dataclass(frozen=True, slots=True)
class ResourceSpec:
    """The constants of one protected resource.

    ``path`` is what new ``oauth_grants.resource`` rows store; ``aliases`` are older paths that
    stored grants may still carry. ``scopes`` run from least to most access, so the first is the default.
    """

    path: str
    aliases: tuple[str, ...]
    name: str
    scopes: tuple[str, ...]
    consent: ConsentForm
    # The `client_id` of the grant's `oauth_access_tokens` row; the row links its grant by `grant_id`.
    token_row_client_id: str
    audit_grant_created: str
    audit_grant_revoked: str

    @property
    def paths(self) -> tuple[str, ...]:
        return (self.path, *self.aliases)

    @property
    def default_scope(self) -> str:
        return self.scopes[0]


class ResourcePolicy(Protocol):
    """The resource's say in a connection: whether it is offered, what consent covers, what a grant is limited to."""

    def enabled(self) -> bool:
        """Whether this deployment offers connections to the resource."""
        ...

    def describe_consent(self, *, account_id: str, tenant_id: str) -> Mapping[str, object] | None:
        """What the resource's own field on the consent page shows; by default it has none."""
        return None

    def check_consent(self, *, account_id: str, tenant_id: str, answer: object) -> object:
        """The JSON-shaped limits the member approved in the resource's own field; ``answer`` None if none was sent.

        Raises an ``AuthorizationServerError`` subtype for an answer it refuses; by default, any answer.
        The limits travel in the authorization code and come back to ``on_grant_created``.
        """
        if answer is not None:
            raise InvalidAuthorizationRequestError(OAuthErrorCode.INVALID_REQUEST, "This server has no consent field")
        return None

    def on_grant_created(self, *, grant_id: str, tenant_id: str | None, limits: object) -> None:
        """Store the approved limits of a new grant, in a transaction of its own; by default there are none.

        Called once the grant is committed; ``tenant_id`` None means every workspace. If it raises,
        the server revokes the grant.
        """
        return None


class RevocationReason(StrEnum):
    """Why a connection was ended, as its audit record states."""

    DISCONNECTED = "disconnected"
    REPLACED = "replaced"
    GRANT_LIMITS_NOT_STORED = "grant_limits_not_stored"
    AUTHORIZATION_CODE_REPLAYED = "authorization_code_replayed"
    REFRESH_TOKEN_REUSED = "refresh_token_reused"
    CLIENT_REVOCATION = "client_revocation"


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


@dataclass(frozen=True, slots=True)
class ResourceMetadata:
    """What a resource's RFC 9728 document states, for the resource as served at one of its paths."""

    # The URL of the path the document was asked for.
    resource: str
    issuer: str
    name: str
    scopes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ServerMetadata:
    """What the RFC 8414 document states beyond the protocol choices every deployment makes."""

    urls: AuthorizationUrls
    registration_enabled: bool
    # Every scope of the resources that are on, each once, in registration order.
    scopes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RegisteredClient:
    """A client dynamic registration (RFC 7591) created."""

    client_id: str
    issued_at: datetime
    name: str
    redirect_uris: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OAuthTokens:
    """What a code redemption or a refresh issues (RFC 6749 section 5.1)."""

    access_token: str
    refresh_token: str
    # Seconds the access token lives.
    expires_in: int
    scope: str


@dataclass(frozen=True, slots=True)
class AuthorizationRequest:
    """The OAuth authorization request the agent opened the consent page with; any parameter may be absent."""

    response_type: str | None
    client_id: str | None
    redirect_uri: str | None
    code_challenge: str | None
    code_challenge_method: str | None
    state: str | None
    scope: str | None
    resource: str | None


@dataclass(frozen=True, slots=True)
class ConsentAnswer:
    """The member's answer on the consent page.

    ``workspace_id`` is the workspace the page showed. ``reach`` None means this workspace and
    ``scopes`` None the resource's least access. ``resource_field`` is the JSON-shaped answer to the
    resource's own field, None when it has none.
    """

    approve: bool
    workspace_id: str
    reach: Reach | None
    scopes: tuple[str, ...] | None
    resource_field: object | None


@dataclass(frozen=True, slots=True)
class ConsentClient:
    kind: ClientKind
    name: str
    # The host the browser is sent back to.
    redirect_host: str


@dataclass(frozen=True, slots=True)
class ConsentWorkspace:
    id: str
    # Empty when the workspace has no name.
    name: str


@dataclass(frozen=True, slots=True)
class ConsentPage:
    """What the consent page shows for a valid authorization request."""

    resource: ResourceSpec
    client: ConsentClient
    # The scopes the agent asked for.
    scopes: tuple[str, ...]
    workspace: ConsentWorkspace
    # What the resource's own field shows; None when it has none.
    resource_field: Mapping[str, object] | None

    @property
    def form(self) -> ConsentForm:
        return self.resource.consent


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
    # Aware UTC. When this login was made; a new login on the same device resets it.
    created_at: datetime
    expires_at: datetime | None
    # None for a token with no grant: a device token.
    grant: StoredGrant | None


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
    # Aware UTC.
    created_at: datetime
    expires_at: datetime | None
    # None for a token with no grant: a device token.
    grant: StoredGrant | None


class TokenLookup(Protocol):
    def find_live(self, token_hash: str) -> StoredToken | None:
        """The live row stored under ``token_hash``; None when there is none or its grant has ended."""
        ...

    def record_use(self, *, token_id: str, grant_id: str | None) -> None:
        """Note that the token, and its grant if any, was just used; repeated uses within a few minutes write once."""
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
    """An account's live connections to each server, and the one way to end one.

    Every read and every revocation names its server, so the server filter runs in the query: a capped
    listing is capped on that server's grants only, and no server can end another server's connection.
    """

    def list_connections(self, *, account_id: str, resource_path: str) -> tuple[Connection, ...]:
        """The account's live connections to one server, newest first."""
        ...

    def list_workspace_connections(self, *, tenant_id: str, resource_path: str) -> tuple[Connection, ...]:
        """Every member's live connections to one server in one workspace, newest first.

        A connection that reaches every workspace is not listed.
        """
        ...

    def revoke_connection(self, *, account_id: str, grant_id: str, resource_path: str) -> None:
        """End a connection of ``account_id`` to one server and every token under it, or raise
        ``ConnectionNotFoundError``.

        A connection already revoked, another account's, or another server's is not found; an expired one
        can still be ended.
        """
        ...


def is_loopback_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        hostname = parts.hostname or ""
    except ValueError:
        return False
    return parts.scheme == "http" and (hostname in _LOOPBACK_HOSTS or f"[{hostname}]" in _LOOPBACK_HOSTS)
