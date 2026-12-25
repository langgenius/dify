"""Generic inner API service and contracts for OAuth access token lookup and revocation.

Invariants:
    - Lookup matches only active (``revoked_at IS NULL``) rows and never echoes ``token_hash``.
    - Revocation is an idempotent compare-and-set update (``WHERE id = :id AND revoked_at IS NULL``)
      that sets ``revoked_at`` and clears ``token_hash``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class InnerOAuthAccessTokenRecord:
    """Read projection of an active OAuth access token without its hash."""

    id: str
    subject_email: str
    subject_issuer: str | None
    account_id: str | None
    client_id: str
    device_label: str
    prefix: str
    expires_at: datetime
    last_used_at: datetime | None
    created_at: datetime


class InnerOAuthTokenRepository(Protocol):
    """Persistence port for inner OAuth access token lookup and CAS revocation."""

    def lookup_by_hash(self, token_hash: str) -> InnerOAuthAccessTokenRecord | None: ...

    def revoke_by_id(self, token_id: str) -> bool: ...


class InnerOAuthTokenService:
    """Thin application service for inner OAuth access token lookup and revocation."""

    def __init__(self, *, repository: InnerOAuthTokenRepository) -> None:
        self._repository = repository

    def lookup_by_hash(self, token_hash: str) -> InnerOAuthAccessTokenRecord | None:
        """Resolve an active OAuth access token by its SHA-256 hash.

        Preconditions:
            ``token_hash`` is a non-empty hex digest string.
        Postconditions:
            Returns the active ``InnerOAuthAccessTokenRecord`` (without echoing ``token_hash``),
            or ``None`` if absent or already revoked.
        """
        if not token_hash:
            return None
        return self._repository.lookup_by_hash(token_hash)

    def revoke(self, token_id: str) -> bool:
        """Idempotently revoke an active OAuth access token via CAS update.

        Preconditions:
            ``token_id`` is a canonical UUID string.
        Postconditions:
            Returns ``True`` if this call transitioned the row from active to revoked,
            or ``False`` if the row was missing or already revoked.
        """
        return self._repository.revoke_by_id(token_id)
