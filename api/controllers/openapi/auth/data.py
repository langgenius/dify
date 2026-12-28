"""The identity a request's bearer carries, published per request for the handlers behind the auth pipeline."""

from __future__ import annotations

import uuid
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from constants.oauth_bearer import Scope, SubjectType, TokenType
from services.authorization_server.contracts import StoredGrant
from services.openapi_resource.grant_policy import GRANT_BOUND_SCOPES


class ExternalIdentity(BaseModel):
    model_config = ConfigDict(frozen=True)

    email: str
    issuer: str | None = None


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
    grant: StoredGrant | None = None
    # Aware UTC time of the login. None for `sk-` and `dpat_`, which no one signs in with.
    signed_in_at: datetime | None = None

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
    """The bearer identity of the current request; raises ``LookupError`` outside the auth pipeline."""
    return _auth_ctx_var.get()
