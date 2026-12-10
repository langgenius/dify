"""OAuth bearer primitives."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import datetime
from functools import wraps
from typing import Protocol

from werkzeug.exceptions import ServiceUnavailable

from configs import dify_config
from constants.oauth_bearer import GRANT_BOUND_SCOPES, TOKEN_CACHE_KEY_FMT, Scope, SubjectType, TokenType


@dataclass(frozen=True, slots=True)
class GrantLimits:
    """The OAuth grant a bearer is bound to: its consented scopes and the workspaces it reaches."""

    grant_id: uuid.UUID
    scopes: frozenset[str]
    # None means every workspace the account belongs to.
    tenant_ids: frozenset[str] | None


@dataclass(frozen=True, slots=True)
class AuthContext:
    """Per-request identity published via :data:`_auth_ctx_var`. Subject and
    scopes derive from the token type, never from the row, so a corrupt row
    cannot elevate scope. A token bound to a grant never carries ``Scope.FULL``.
    """

    token_type: TokenType
    subject_email: str | None
    subject_issuer: str | None
    account_id: uuid.UUID | None
    client_id: str | None
    token_id: uuid.UUID
    expires_at: datetime | None
    # None means the token is not bound to a grant: `sk-`, `dpat_` and device tokens.
    grant: GrantLimits | None = None

    @property
    def subject_type(self) -> SubjectType:
        return self.token_type.subject

    @property
    def scopes(self) -> frozenset[Scope]:
        if self.grant is not None:
            return GRANT_BOUND_SCOPES
        if self.token_type is TokenType.PERSONAL_ACCESS:
            return frozenset()
        return self.token_type.subject.scopes


_auth_ctx_var: ContextVar[AuthContext] = ContextVar("openapi_auth_ctx")


def set_auth_ctx(ctx: AuthContext) -> Token[AuthContext]:
    return _auth_ctx_var.set(ctx)


def reset_auth_ctx(token: Token[AuthContext]) -> None:
    _auth_ctx_var.reset(token)


def get_auth_ctx() -> AuthContext:
    return _auth_ctx_var.get()


def try_get_auth_ctx() -> AuthContext | None:
    return _auth_ctx_var.get(None)


class _TokenCacheClient(Protocol):
    def delete(self, *names: str | bytes) -> object: ...


def invalidate_oauth_token_cache(client: _TokenCacheClient, token_hash: str) -> None:
    client.delete(TOKEN_CACHE_KEY_FMT.format(hash=token_hash))


def extract_bearer(req) -> str | None:
    """Pull the bearer token out of an HTTP request's Authorization header.

    Used by the openapi auth pipeline, which extracts once at the request
    boundary so the parsing rule lives in one place and later steps stay
    independent of the request object.
    """
    header = req.headers.get("Authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value:
        return None
    return value.strip()


def assert_bearer_feature_enabled() -> None:
    """503 if ENABLE_OAUTH_BEARER is off, so minted tokens are refused as a disabled feature, not a bad bearer."""
    if not dify_config.ENABLE_OAUTH_BEARER:
        raise ServiceUnavailable("bearer_auth_disabled: set ENABLE_OAUTH_BEARER=true to enable")


def bearer_feature_required[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    @wraps(fn)
    def inner(*args: P.args, **kwargs: P.kwargs) -> R:
        assert_bearer_feature_enabled()
        return fn(*args, **kwargs)

    return inner
