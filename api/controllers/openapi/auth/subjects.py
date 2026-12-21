"""`TokenType` in `constants/oauth_bearer` owns the mint-time facts (prefix, subject,
scopes); a `Subject` owns the request-time behaviour, so `libs/` never has to
import the auth layer.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import ClassVar, override

from sqlalchemy.orm import Session
from werkzeug.exceptions import Unauthorized

from constants.oauth_bearer import Scope, SubjectType
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import ExternalIdentity
from controllers.openapi.auth.loaders import load_app, load_workspace, route_has_app
from enums.creator import CreatorUserRole
from extensions.ext_application_services import application_services
from libs.oauth_bearer import AuthContext
from models.account import Account, AccountStatus
from models.enums import EndUserType
from models.model import EndUser

_SUBJECT_CLASSES: dict[SubjectType, type[Subject]] = {}


class Subject(ABC):
    subject_type: ClassVar[SubjectType]
    caller_role: ClassVar[CreatorUserRole]

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        _SUBJECT_CLASSES[cls.subject_type] = cls

    def __init__(self, auth: AuthContext) -> None:
        self._auth = auth

    @property
    def auth(self) -> AuthContext:
        return self._auth

    @property
    def account_id(self) -> uuid.UUID | None:
        return self._auth.account_id

    @property
    def client_id(self) -> str | None:
        return self._auth.client_id

    @property
    def token_id(self) -> uuid.UUID:
        return self._auth.token_id

    @property
    def scopes(self) -> frozenset[Scope]:
        return self._auth.scopes

    @abstractmethod
    def resolve_caller(self, ctx: Context, session: Session) -> Account | EndUser:
        """Loads whatever workspace or app it needs itself, so a subject that
        lands on a route carrying neither fails where the requirement is,
        rather than silently resolving a caller bound to nothing.
        """

    @abstractmethod
    def mounts_caller(self, ctx: Context) -> bool: ...

    def bound_workspace_id(self, ctx: Context) -> str | None:
        """The workspace this login is bound to whatever the request names; None for a login that may act in many."""
        return None


class AccountSubject(Subject):
    subject_type = SubjectType.ACCOUNT
    caller_role = CreatorUserRole.ACCOUNT

    @override
    def resolve_caller(self, ctx: Context, session: Session) -> Account:
        account = application_services().accounts.identity.get_account_by_id(str(self.account_id))
        if account is None:
            raise Unauthorized("account not found")
        if account.status != AccountStatus.ACTIVE:
            raise Unauthorized("account is not active")
        if ctx._workspace is not None:
            account.set_current_tenant_with_session(ctx._workspace, session=session)
        return account

    @override
    def mounts_caller(self, ctx: Context) -> bool:
        return True


class ExternalSsoSubject(Subject):
    subject_type = SubjectType.EXTERNAL_SSO
    caller_role = CreatorUserRole.END_USER

    @property
    def external_identity(self) -> ExternalIdentity | None:
        if not self._auth.subject_email:
            return None
        return ExternalIdentity(email=self._auth.subject_email, issuer=self._auth.subject_issuer)

    @override
    def resolve_caller(self, ctx: Context, session: Session) -> EndUser:
        identity = self.external_identity
        if identity is None:
            raise Unauthorized("missing context for external user resolution")
        return application_services().app_scoped_end_users.commands.get_or_create_end_user_by_type(
            EndUserType.OPENAPI,
            tenant_id=load_workspace(ctx).id,
            app_id=load_app(ctx).id,
            user_id=identity.email,
        )

    @override
    def mounts_caller(self, ctx: Context) -> bool:
        """An external caller is an end user *of an app*; off an app-scoped
        route it has no caller to resolve at all.
        """
        return route_has_app(ctx)


class ResourceAccessSubject(Subject):
    subject_type = SubjectType.RESOURCE_ACCESS
    caller_role = CreatorUserRole.END_USER

    @override
    def resolve_caller(self, ctx: Context, session: Session) -> EndUser:
        return application_services().app_scoped_end_users.commands.get_or_create_end_user_by_type(
            EndUserType.OPENAPI,
            tenant_id=ctx.workspace.id,
            app_id=ctx.app.id,
            user_id=f"resource-token:{self.token_id}",
        )

    @override
    def mounts_caller(self, ctx: Context) -> bool:
        return route_has_app(ctx)

    @override
    def bound_workspace_id(self, ctx: Context) -> str | None:
        """A workspace token's own workspace, which admission loaded from its grant."""
        return str(ctx.workspace.id)


def subject_from_auth(auth: AuthContext) -> Subject:
    return _SUBJECT_CLASSES[auth.subject_type](auth)
