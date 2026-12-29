from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from functools import partial
from http import HTTPStatus
from typing import Any, ClassVar, assert_never, override

from flask import Response, current_app, request
from flask_login import user_logged_in
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden, ServiceUnavailable, Unauthorized

from configs import dify_config
from controllers.openapi._catalog import CATALOG_HEADER, current_catalog
from controllers.openapi._errors import CatalogStale
from controllers.openapi._inner_call import CallStep, current_step
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext, reset_auth_ctx, set_auth_ctx
from controllers.openapi.auth.grant_access import CheckGrantScope, CheckGrantWorkspace
from controllers.openapi.auth.loaders import load_caller
from controllers.openapi.auth.personal_access import CheckPersonalAccess
from controllers.openapi.auth.requirements import (
    Rank,
    Requirement,
    ResolveCaller,
)
from controllers.openapi.auth.resource_access import CheckResourceAccess
from controllers.openapi.auth.spec import EndpointSpec
from controllers.openapi.auth.subjects import AccountSubject, ExternalSsoSubject, ResourceAccessSubject, Subject
from enums import DeploymentEdition
from extensions.ext_application_services import application_services
from machinery.context import AppRequestContext
from models.account import Account
from models.model import EndUser
from services.web_passport_service import WebPassportAccessDeniedError
from services.webapp_access_query_service import WebAppAccessUnavailableError

_PIPELINES: dict[type[Subject], Pipeline] = {}


class Pipeline:
    fixed: ClassVar[tuple[Requirement, ...]] = ()

    def __init_subclass__(cls, serves: type[Subject] | None = None, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if serves is not None:
            _PIPELINES[serves] = cls()

    def run(
        self,
        *,
        subject: Subject,
        auth: AuthContext,
        spec: EndpointSpec,
        ctx: Context,
        session: Session,
        call: Callable[..., Any],
    ) -> Any:
        """Endpoint-declared requirements are merged ahead of the fixed ones,
        so a stable sort leaves them first at equal rank — which is what keeps
        `CheckSubject` ahead of `_RequiresEnterprise`.

        A call that is only being checked (`CallStep`) stops after the requirements that decide access: 204, with no
        end user made, no budget spent and no handler run.
        """
        requirements = sorted(spec.requirements + self.fixed, key=lambda item: item.rank)
        for requirement in requirements:
            if requirement.rank < Rank.CALLER:
                requirement.run(subject, ctx, session)
        if current_step() is not CallStep.RAN:
            return Response(status=HTTPStatus.NO_CONTENT)
        for requirement in requirements:
            if requirement.rank >= Rank.CALLER:
                requirement.run(subject, ctx, session)
        with mounted(subject, auth, ctx):
            # Bind handler arguments while the admission Session is still open.
            handler_call: Callable[[], Any]
            match spec.context:
                case None:
                    handler_call = call
                case "orm":
                    handler_call = partial(call, ctx=ctx)
                case "workspace":
                    handler_call = partial(call, ctx=ctx.request_context)
                case "app":
                    app_context = AppRequestContext(tenant_id=ctx.app.tenant_id, app_id=ctx.app.id)
                    handler_call = partial(call, ctx=app_context)
                case unexpected:
                    assert_never(unexpected)

            if spec.context != "orm":
                session.commit()
                session.close()
            return handler_call()


def pipeline_for_subject(subject: Subject) -> Pipeline:
    return _PIPELINES[type(subject)]


class _RequiresCurrentCatalog(Requirement):
    """A client that names the catalog it built the request from (difyctl) is
    refused before a handler runs when that catalog is not the current one, so
    a tampered or stale local copy can never pick the route. A request that
    names none (an MCP client, a script, any other HTTP client) is not checked.
    Fixed on every pipeline rather than declared per route, so no endpoint can
    leave it out; `_catalog` and `_version` are unguarded and stay reachable
    to recover.
    """

    rank = Rank.FIRST

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        sent = request.headers.get(CATALOG_HEADER)
        if sent is None:
            return
        _, fingerprint = current_catalog()
        if sent != fingerprint:
            raise CatalogStale()


class AccountPipeline(Pipeline, serves=AccountSubject):
    fixed = (
        _RequiresCurrentCatalog(),
        CheckPersonalAccess(),
        CheckGrantWorkspace(),
        CheckGrantScope(),
        ResolveCaller(),
    )


class ResourceAccessPipeline(Pipeline, serves=ResourceAccessSubject):
    fixed = (_RequiresCurrentCatalog(), CheckResourceAccess(), ResolveCaller())


class _RequiresEnterprise(Requirement):
    """A gate on the token kind, not on a route, so no endpoint declares it.
    It runs after `authenticate` on purpose: a `dfoe_` string no row backs
    answers 401 like any bad bearer, so the edition cannot be probed. The
    licence is the router's, checked before any bearer is read.
    """

    rank = Rank.FIRST

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.ENTERPRISE:
            raise Forbidden("external_sso_requires_ee")


class _RequiresLoginSinceSsoChange(Requirement):
    """An outside user signs in again once the outside SSO settings change, as in the web app."""

    rank = Rank.FIRST

    @override
    def run(self, subject: Subject, ctx: Context, session: Session) -> None:
        signed_in_at = subject.auth.signed_in_at
        if signed_in_at is None:
            raise Unauthorized("The sign-in time of this login is unknown. Please sign in again.")
        try:
            application_services().webapp_access.require_login_since_sso_change(
                signed_in_at=signed_in_at, external=True
            )
        except WebPassportAccessDeniedError as error:
            raise Unauthorized("SSO settings have been updated. Please sign in again.") from error
        except WebAppAccessUnavailableError as error:
            raise ServiceUnavailable("The SSO settings could not be checked. Please try again later.") from error


class ExternalSsoPipeline(Pipeline, serves=ExternalSsoSubject):
    fixed = (
        _RequiresCurrentCatalog(),
        _RequiresEnterprise(),
        _RequiresLoginSinceSsoChange(),
        ResolveCaller(),
    )


@contextmanager
def mounted(subject: Subject, auth: AuthContext, ctx: Context) -> Generator[None]:
    user = load_caller(ctx) if subject.mounts_caller(ctx) else None
    reset_token = set_auth_ctx(auth)
    try:
        if user is not None:
            _mount_flask_login(user)
        yield
    finally:
        reset_auth_ctx(reset_token)


def _mount_flask_login(user: Account | EndUser) -> None:
    current_app.login_manager._update_request_context_with_user(user)  # type: ignore[attr-defined]
    user_logged_in.send(current_app._get_current_object(), user=user)  # type: ignore[attr-defined]
