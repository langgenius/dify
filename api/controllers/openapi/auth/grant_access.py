"""Admit OAuth bearers on openapi, and hold a bearer bound to an MCP grant to what its grant allows."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any, Final, override

from flask import request
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden

from constants.oauth_bearer import Scope
from controllers.common.authorization_server import ChallengeError, challenge
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.loaders import load_app, load_workspace, route_has_app, route_has_workspace
from controllers.openapi.auth.requirements import Rank, Requirement
from controllers.openapi.auth.subjects import Subject
from extensions.ext_application_services import application_services
from services.authorization_server.contracts import VerifiedBearer
from services.openapi_resource.grant_policy import (
    GrantLimits,
    GrantScopeInsufficientError,
    GrantWorkspaceNotReachedError,
    check_grant_scopes,
    grant_workspaces,
)
from services.openapi_resource.profile import OPENAPI_RESOURCE

if TYPE_CHECKING:
    from _typeshed.wsgi import WSGIEnvironment

WWW_AUTHENTICATE: Final = "WWW-Authenticate"
_WORKSPACE_NOT_GRANTED: Final = "workspace_not_granted"


def openapi_challenge(*, error: ChallengeError | None = None, scope: str | None = None) -> dict[str, str]:
    """The ``WWW-Authenticate`` header that sends an MCP client to sign in to the openapi server."""
    urls = application_services().authorization_server.urls.for_request(request.host_url)
    value = challenge(OPENAPI_RESOURCE, urls, served_path=OPENAPI_RESOURCE.path, error=error, scope=scope)
    return {WWW_AUTHENTICATE: value}


def authenticate_oauth_token(token: str) -> AuthContext:
    """Verify a bearer whose rows live in ``oauth_access_tokens``; raises ``InvalidToken``.

    Whether it is bound to a grant is read from its row, never from its prefix.
    """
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


class CheckGrantWorkspace(Requirement):
    """Hold a grant-bound bearer to the workspaces its grant reaches, and narrow its workspace listings.

    Ranked early, so ``workspace_not_granted`` answers before the route's own checks and before any
    prompt to sign in again, which could not lift it.
    """

    rank = Rank.EARLY

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        grant = subject.auth.grant
        if grant is None:
            return
        try:
            ctx.personal_workspace_ids = grant_workspaces(
                grant, addressed_workspace_id=lambda: _addressed_workspace_id(ctx)
            )
        except GrantWorkspaceNotReachedError:
            raise Forbidden(_WORKSPACE_NOT_GRANTED) from None


class CheckGrantScope(Requirement):
    """Hold a grant-bound bearer to the access its grant was approved for.

    It keeps the default rank, so it runs after the route's own checks: a sign-in is asked to sign in
    again for write access only when write access is all it lacks, never on a route that needs ``full``
    or that its role refuses. Checks that spend a budget rank after it, so a refused request spends none.
    """

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        grant = subject.auth.grant
        if grant is None:
            return
        try:
            check_grant_scopes(grant, needed=ctx.grant_scopes)
        except GrantScopeInsufficientError:
            raise InsufficientGrantScope() from None


def _addressed_workspace_id(ctx: Context) -> str | None:
    if route_has_app(ctx):
        return str(load_app(ctx).tenant_id)
    if route_has_workspace(ctx):
        return str(load_workspace(ctx).id)
    return None
