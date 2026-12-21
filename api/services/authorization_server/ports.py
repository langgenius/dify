"""What the authorization server needs from storage; kept out of ``contracts``, which protected resources import.

Every port owns its sessions or connections; only records cross it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Protocol

from services.authorization_server.contracts import (
    ClientKind,
    Connection,
    GrantKind,
    ResourceSpec,
    RevocationReason,
)
from services.authorization_server.errors import OAuthError, OAuthErrorCode


@dataclass(frozen=True, slots=True)
class StoredSecret:
    """A token as storage keeps it: its SHA-256 digest and when it stops working."""

    token_hash: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class NewGrant:
    """A connection about to be stored."""

    grant_id: str
    account_id: str
    # None means every workspace the account belongs to.
    tenant_id: str | None
    kind: GrantKind
    name: str
    scope: str
    # None for a personal token.
    client_ref: str | None
    # None means never.
    expires_at: datetime | None
    # The last characters of a personal token; None for an OAuth connection.
    token_hint: str | None = None


@dataclass(frozen=True, slots=True)
class OAuthConnection:
    """A redeemed authorization code: the grant to store with its first token pair."""

    spec: ResourceSpec
    grant: NewGrant
    access: StoredSecret
    refresh: StoredSecret
    # When the client completed the sign-in.
    used_at: datetime
    # The most live sign-ins the account may hold on the resource, leaving out those this one replaces.
    sign_in_limit: int


@dataclass(frozen=True, slots=True)
class RefreshRotation:
    """A refresh request: the token it presents and the pair that replaces it if it is accepted."""

    spec: ResourceSpec
    token_hash: str
    client_id: str
    # Whether the request names the grant's resource; a request without ``resource`` does.
    names_resource: bool
    access: StoredSecret
    refresh: StoredSecret
    now: datetime


class TokenRefusal(Enum):
    """Why the token endpoint issued nothing, with the RFC 6749 error it is answered with."""

    INVALID = (OAuthErrorCode.INVALID_GRANT, "The refresh token is invalid")
    OTHER_CLIENT = (OAuthErrorCode.INVALID_GRANT, "The refresh token belongs to another client")
    REUSED = (OAuthErrorCode.INVALID_GRANT, "The refresh token was already used")
    MEMBER_INACTIVE = (OAuthErrorCode.INVALID_GRANT, "The workspace membership is no longer active")
    NO_LONGER_VALID = (OAuthErrorCode.INVALID_GRANT, "The refresh token is no longer valid")
    WRONG_RESOURCE = (OAuthErrorCode.INVALID_TARGET, "resource does not match the authorization")
    SIGN_IN_LIMIT_REACHED = (
        OAuthErrorCode.INVALID_GRANT,
        "The account has the most sign-ins this MCP server allows; disconnect one and sign in again",
    )

    def __init__(self, code: OAuthErrorCode, message: str) -> None:
        self.code = code
        self.message = message

    def oauth_error(self) -> OAuthError:
        return OAuthError(self.code, self.message)


class GrantRepository(Protocol):
    """Grants of every registered resource, each with one bearer row (rotated in place) and its refresh tokens.

    Each operation is one transaction of its own. Writes audit each grant created and each grant
    revoked, using the names of the resource's ``ResourceSpec``. A revocation ends the grant, its
    bearer row and its refresh tokens together and drops the bearer from the token cache.
    ``resources`` limits an operation to grants stored under one of their paths or aliases.

    Concurrency:
    - ``connect`` locks the account's row for its whole transaction, so an account's sign-ins are
      stored one after another: each counts the account's sign-ins and reads the grants it replaces
      after every earlier one committed, and two of them can neither pass the limit together nor
      both stay live for one client and reach.
    - ``connect`` and ``rotate_refresh`` lock the active account and, for a single workspace, the
      active membership through token issuance. A disabled seat cannot acquire or rotate a token.
    - Every write to a grant's rows locks the grant row first, then its bearer and refresh token
      rows, so two writers of one grant queue instead of deadlocking.
    - ``rotate_refresh`` locks the grant and then the refresh token row for the whole transaction,
      so concurrent requests presenting one token run one after another: exactly one rotates it,
      and every later one finds it rotated and ends the grant (reuse detection).
    - ``revoke_owned`` locks the grant row, so of two concurrent disconnects one ends the grant
      and the other finds it ended.
    - Bearer rows are upserted under a lock on the grant's row in ``oauth_access_tokens``. A
      rotated bearer's cache entry is dropped only after the rotation commits; dropped earlier, a
      request racing the rotation could cache the old hash again.
    - Revocation is a conditional write (``revoked_at IS NULL``), so only the first one is audited.
    """

    def connect(self, connection: OAuthConnection) -> tuple[str, ...] | TokenRefusal:
        """Store the grant with its tokens and mark its client used, unless the account already holds
        ``connection.sign_in_limit`` other live sign-ins on the resource (``SIGN_IN_LIMIT_REACHED``,
        nothing stored). An inactive account or missing or disabled seat in the selected
        workspace returns ``MEMBER_INACTIVE`` without storing a grant.

        Returns the earlier live grants of the same account, workspace reach, client and resource,
        which the new grant replaces once its limits are stored; the caller ends them.
        """
        ...

    def count_other_sign_ins(
        self, *, spec: ResourceSpec, account_id: str, tenant_id: str | None, client_ref: str, now: datetime
    ) -> int:
        """The account's live OAuth sign-ins on the resource, leaving out those a new sign-in of this
        client with this workspace reach would replace."""
        ...

    def issue_personal(self, spec: ResourceSpec, grant: NewGrant, access: StoredSecret) -> None:
        """Store a personal grant with its bearer row."""
        ...

    def refresh_token_resource(self, token_hash: str) -> str | None:
        """The resource path of the grant a refresh token belongs to, read without a lock; never changes."""
        ...

    def rotate_refresh(self, rotation: RefreshRotation) -> str | TokenRefusal:
        """Rotate a refresh token and the grant's bearer under the refresh token's row lock; returns the grant's scope.

        Checked in this order, each on the locked row: the token and a live grant exist, the
        grant's client is the one presenting it, the token was not rotated before (otherwise the
        grant is revoked as ``REFRESH_TOKEN_REUSED``), it has not expired and the member is still
        active and, for a one-workspace grant, holds an active seat there, and the request names the resource.
        """
        ...

    def revoke(self, grant_ids: Sequence[str], *, resources: Sequence[ResourceSpec], reason: RevocationReason) -> None:
        """End, in one transaction, each grant that belongs to one of ``resources``; idempotent."""
        ...

    def revoke_by_token(self, token_hash: str, *, resources: Sequence[ResourceSpec], reason: RevocationReason) -> None:
        """End the grant a bearer or refresh token belongs to; an unknown token changes nothing."""
        ...

    def revoke_owned(
        self, *, account_id: str, grant_id: str, resources: Sequence[ResourceSpec], reason: RevocationReason
    ) -> bool:
        """End one of the account's unrevoked grants, expired or not; False when there is none."""
        ...

    def account_connections(
        self, *, account_id: str, resources: Sequence[ResourceSpec], now: datetime
    ) -> tuple[Connection, ...]:
        """The account's live grants, newest first, at most 500."""
        ...

    def workspace_connections(
        self, *, tenant_id: str, resources: Sequence[ResourceSpec], now: datetime
    ) -> tuple[Connection, ...]:
        """Every member's live grants for one workspace, newest first, at most 500; all-workspace grants excluded."""
        ...


@dataclass(frozen=True, slots=True)
class ClientRecord:
    """A registered client (``dcr``) or one known by its metadata URL (``cimd``)."""

    id: str
    client_id: str
    kind: ClientKind
    name: str
    redirect_uris: tuple[str, ...]
    # When the metadata document was last fetched; None for a registered client.
    metadata_fetched_at: datetime | None


class ClientStore(Protocol):
    """Public OAuth clients, found by their client id."""

    def find(self, client_id: str) -> ClientRecord | None: ...

    def register_dynamic(
        self, *, client_id: str, name: str, redirect_uris: Sequence[str], purge_idle_before: datetime, now: datetime
    ) -> None:
        """Add a registered client and, in the same transaction, delete registered clients idle since
        before ``purge_idle_before`` (neither used nor created since) that no grant live at ``now`` uses."""
        ...

    def save_metadata(
        self, *, client_id: str, name: str, redirect_uris: Sequence[str], fetched_at: datetime
    ) -> ClientRecord:
        """Insert or refresh the client a metadata document describes."""
        ...


class AuthorizationCodeStore(Protocol):
    """Single-use authorization codes and their replay memory, keyed by the code's digest.

    Concurrency: ``reserve`` is an atomic set-if-absent, made before the code is discarded, so of
    every presentation of one code exactly one reserves it, and the others find the reservation
    and the grant it names.
    """

    def save(self, code_ref: str, payload: Mapping[str, Any]) -> None:
        """Keep the approved request for the code's lifetime."""
        ...

    def load(self, code_ref: str) -> dict[str, Any] | None: ...

    def discard(self, code_ref: str) -> None: ...

    def reserve(self, code_ref: str, grant_id: str) -> bool:
        """Mark the code redeemed by the grant that will have ``grant_id``; False when it already was."""
        ...

    def release(self, code_ref: str) -> None:
        """Forget a reservation that issued nothing."""
        ...

    def redeemed_grant(self, code_ref: str) -> str | None:
        """The grant a redemption of the code reserved, while it is remembered."""
        ...

    def mark_replayed(self, code_ref: str) -> None: ...

    def was_replayed(self, code_ref: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class AttemptCount:
    """Attempts in the current fixed window and the seconds until it reopens."""

    count: int
    retry_after: int


class RegistrationRateLimit(Protocol):
    """Fixed one-hour windows counting client registration attempts.

    Concurrency: each count is an atomic increment of a counter created together with its expiry.
    """

    def count_from(self, ip_address: str | None) -> AttemptCount:
        """Count an attempt from the caller address; an unknown address shares one window."""
        ...

    def count_all(self) -> AttemptCount:
        """Count an attempt against the deployment-wide window."""
        ...


class WorkspaceNames(Protocol):
    def names_by_ids(self, workspace_ids: Sequence[str]) -> dict[str, str]: ...
