"""Admit OAuth bearers on openapi, and hold a bearer bound to an MCP grant to what its grant allows."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any, Final, override

from flask import request
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden

from constants.oauth_bearer import Scope
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext, GrantLimits
from controllers.openapi.auth.loaders import load_app, load_workspace, route_has_app, route_has_workspace
from controllers.openapi.auth.requirements import Rank, Requirement
from controllers.openapi.auth.subjects import Subject
from extensions.ext_application_services import application_services
from libs.hashing import sha256_hex
from libs.rate_limit import enforce_bearer_rate_limit
from services.authorization_server.contracts import ChallengeError, VerifiedBearer, challenge
from services.openapi_resource.profile import OPENAPI_RESOURCE

if TYPE_CHECKING:
    from _typeshed.wsgi import WSGIEnvironment

WWW_AUTHENTICATE: Final = "WWW-Authenticate"
_SCOPE_UNDECLARED: Final = "grant_scope_undeclared"
_WORKSPACE_NOT_GRANTED: Final = "workspace_not_granted"


def openapi_challenge(*, error: ChallengeError | None = None, scope: str | None = None) -> dict[str, str]:
    """The ``WWW-Authenticate`` header that sends an MCP client to sign in to the openapi server."""
    urls = application_services().authorization_server.urls.for_request(request.host_url)
    value = challenge(OPENAPI_RESOURCE, urls, served_path=OPENAPI_RESOURCE.path, error=error, scope=scope)
    return {WWW_AUTHENTICATE: value}


def authenticate_oauth_token(token: str) -> AuthContext:
    """Rate-limit then verify a bearer whose rows live in ``oauth_access_tokens``; raises ``InvalidToken``.

    Whether it is bound to a grant is read from its row, never from its prefix.
    """
    enforce_bearer_rate_limit(sha256_hex(token))
    verified = application_services().authorization_server.verifier.verify(token, resource=OPENAPI_RESOURCE.path)
    return AuthContext(
        token_type=verified.token_type,
        subject_email=verified.subject_email,
        subject_issuer=verified.subject_issuer,
        account_id=uuid.UUID(verified.account_id) if verified.account_id else None,
        client_id=verified.client_id,
        token_id=uuid.UUID(verified.token_id),
        expires_at=verified.expires_at,
        grant=_grant_limits(verified),
    )


def _grant_limits(verified: VerifiedBearer) -> GrantLimits | None:
    if verified.grant_id is None:
        return None
    return GrantLimits(grant_id=uuid.UUID(verified.grant_id), scopes=verified.scopes, tenant_ids=verified.tenant_ids)


class InsufficientGrantScope(Forbidden):
    """403 for an op the grant does not allow; the challenge asks the client to sign in again with write access."""

    def __init__(self) -> None:
        super().__init__(ChallengeError.INSUFFICIENT_SCOPE.value)
        self._challenge = openapi_challenge(error=ChallengeError.INSUFFICIENT_SCOPE, scope=Scope.OPENAPI_WRITE)

    @override
    def get_headers(
        self, environ: WSGIEnvironment | None = None, scope: dict[str, Any] | None = None
    ) -> list[tuple[str, str]]:
        return [*super().get_headers(environ, scope), *self._challenge.items()]


class CheckGrant(Requirement):
    """Hold a grant-bound bearer to its grant: write ops and ops that reveal a secret need write access,
    and only its workspaces are reached.

    Write access includes read. A grant that names its workspaces narrows workspace listings to
    them, as a personal access token's do; one that reaches every workspace leaves the account's
    memberships as they are.
    """

    rank = Rank.EARLY

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        grant = subject.auth.grant
        if grant is None:
            return
        if ctx.grant_scopes is None:
            raise Forbidden(_SCOPE_UNDECLARED)
        if not all(_allows(grant, scope) for scope in ctx.grant_scopes):
            raise InsufficientGrantScope()
        if grant.tenant_ids is None:
            return
        workspace_id = _addressed_workspace_id(ctx)
        if workspace_id is not None:
            if workspace_id not in grant.tenant_ids:
                raise Forbidden(_WORKSPACE_NOT_GRANTED)
        ctx.personal_workspace_ids = grant.tenant_ids


def _allows(grant: GrantLimits, scope: Scope) -> bool:
    if scope in grant.scopes:
        return True
    return Scope.OPENAPI_WRITE in grant.scopes


def _addressed_workspace_id(ctx: Context) -> str | None:
    if route_has_app(ctx):
        return str(load_app(ctx).tenant_id)
    if route_has_workspace(ctx):
        return str(load_workspace(ctx).id)
    return None
