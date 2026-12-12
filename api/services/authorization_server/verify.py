"""The bearer check every MCP server and openapi share: a token works only on the server it was issued for."""

from __future__ import annotations

import logging
from dataclasses import replace

from constants.oauth_bearer import TokenType
from libs.hashing import sha256_hex
from services.authorization_server.contracts import (
    BearerVerifier,
    InvalidToken,
    StoredToken,
    TokenLookup,
    VerifiedBearer,
)
from services.authorization_server.registry import ProtectedResource, ResourceRegistry

logger = logging.getLogger(__name__)


class TokenVerifier(BearerVerifier):
    """Checks a bearer against its stored row and the server it was sent to.

    Which server a row works on comes from its grant, never from its prefix, and only while that
    server is enabled. A row with no grant (a device token) works only on ``ungranted_path``.
    """

    def __init__(self, *, lookup: TokenLookup, resources: ResourceRegistry, ungranted_path: str) -> None:
        self._lookup = lookup
        self._resources = resources
        self._ungranted_path = ungranted_path

    def verify(self, token: str, *, resource: str) -> VerifiedBearer:
        served = self._resources.served(resource)
        token_type = _stored_token_type(token)
        stored = self._lookup.find_live(sha256_hex(token))
        if stored is None:
            raise InvalidToken
        if not _issued_as(stored, token_type):
            raise InvalidToken
        if not self._admits(stored, served):
            raise InvalidToken
        self._lookup.record_use(token_id=stored.token_id, grant_id=stored.grant.grant_id if stored.grant else None)
        return _verified(stored, token_type)

    def _admits(self, stored: StoredToken, served: ProtectedResource) -> bool:
        grant = stored.grant
        if grant is None:
            return served.spec.path == self._ungranted_path
        # Only an account can consent to a grant; a grant on any other row is not one this server made.
        if stored.account_id is None:
            return False
        if not served.policy.enabled():
            return False
        return self._resources.by_path(grant.resource) is served


def _stored_token_type(token: str) -> TokenType:
    token_type = TokenType.for_token(token)
    if token_type is None:
        raise InvalidToken
    if not token_type.oauth_stored:
        raise InvalidToken
    return token_type


def _issued_as(stored: StoredToken, token_type: TokenType) -> bool:
    """Whether the row is one the token's type issues: its prefix and its account binding agree."""
    bound = (stored.account_id is not None) == token_type.subject.bound_to_account
    # A cache entry does not hold the prefix; the token's hash, which found the entry, includes it.
    if stored.prefix is None:
        return bound
    matches = bound and stored.prefix in token_type.prefixes
    if not matches:
        # The hash of the whole token found this row, so a mismatch means a corrupted row.
        logger.error(
            "internal_state_invariant: account_id/prefix mismatch token_id=%s prefix=%s",
            stored.token_id,
            stored.prefix,
        )
    return matches


def _verified(stored: StoredToken, token_type: TokenType) -> VerifiedBearer:
    bearer = VerifiedBearer(
        token_type=token_type,
        token_id=stored.token_id,
        account_id=stored.account_id,
        subject_email=stored.subject_email,
        subject_issuer=stored.subject_issuer,
        client_id=stored.client_id,
        grant_id=None,
        scopes=token_type.subject.scopes,
        tenant_ids=None,
        expires_at=stored.expires_at,
    )
    grant = stored.grant
    if grant is None:
        return bearer
    return replace(bearer, grant_id=grant.grant_id, scopes=grant.scopes, tenant_ids=grant.tenant_ids)
