"""Who may run or describe one app through the OpenAPI surface.

Two doors lead to an app: the console, where members test it, and its web app, whose access mode the enterprise
server owns. The rule is chosen by the login kind, so a login kind without a rule reaches no app, and the console
door never opens for a login that is not a workspace member.
"""

from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Final, Protocol

from constants.oauth_bearer import SubjectType
from enums import WebAppAccessMode
from services.webapp_access_query_service import WebAppAccessUnavailableError

_OUTSIDE_SSO_MODES: Final = frozenset({WebAppAccessMode.PUBLIC, WebAppAccessMode.SSO_VERIFIED})


@dataclass(frozen=True, slots=True)
class AppLogin:
    """Who asks, as admission resolved it. ``account_id`` is None for every login that is not a member's."""

    kind: SubjectType
    account_id: str | None


@dataclass(frozen=True, slots=True)
class AppTarget:
    """An app admission already found, with the workspace that owns it."""

    workspace_id: str
    app_id: str


class AppAccessRefusedError(Exception):
    """This login may not use this app."""


class MemberAppAccessRefusedError(AppAccessRefusedError):
    """Neither the member's console permissions nor the app's web access lets them in."""


class OutsideAppAccessRefusedError(AppAccessRefusedError):
    """The app's web access mode does not serve outside SSO logins."""


class ConsoleAccessUnavailableError(WebAppAccessUnavailableError):
    """The enterprise server did not say what this member may do in the console."""


class WebAppAccess(Protocol):
    """The app's web access. Both raise WebAppAccessUnavailableError when the enterprise server gives no answer."""

    def get_configured_access_mode(self, *, app_id: str) -> WebAppAccessMode: ...

    def is_user_allowed(self, *, user_id: str, app_id: str) -> bool: ...


class ConsoleAppPermissions(Protocol):
    """What a workspace member may do with the app in the console, with RBAC on or off.

    All raise ConsoleAccessUnavailableError when the enterprise server gives no answer.
    """

    def may_test(self, account_id: str, app: AppTarget) -> bool: ...

    def may_view(self, account_id: str, app: AppTarget) -> bool: ...


type _AppRule = Callable[[AppLogin, AppTarget], None]


class AppRunAccessService:
    def __init__(self, *, console: ConsoleAppPermissions, web: WebAppAccess) -> None:
        self._console = console
        self._web = web
        self._rules: Mapping[SubjectType, _AppRule] = {
            SubjectType.ACCOUNT: self._member_runs,
            SubjectType.EXTERNAL_SSO: self._outside_sso_uses,
            SubjectType.RESOURCE_ACCESS: self._workspace_token_uses,
            SubjectType.KNOWLEDGE_AGENT: self._no_app,
        }

    def require_run(self, login: AppLogin, app: AppTarget) -> None:
        """Return when the login may run the published app; raise AppAccessRefusedError otherwise."""
        self._rules[login.kind](login, app)

    def require_describe(self, login: AppLogin, app: AppTarget) -> None:
        """Return when the login may run the app, or is a member who sees it in the console; raise otherwise."""
        # During a console outage the web app may still admit the member; if it does not, the run rule reports it.
        with suppress(ConsoleAccessUnavailableError):
            if login.account_id is not None and self._console.may_view(login.account_id, app):
                return
        self.require_run(login, app)

    def _member_runs(self, login: AppLogin, app: AppTarget) -> None:
        """A member who may test the app in the console runs it even when web access refuses or cannot answer."""
        if login.account_id is None:
            raise MemberAppAccessRefusedError
        refusal: Exception = MemberAppAccessRefusedError()
        try:
            if self._web.is_user_allowed(user_id=login.account_id, app_id=app.app_id):
                return
        except WebAppAccessUnavailableError as error:
            refusal = error
        if not self._console.may_test(login.account_id, app):
            raise refusal

    def _outside_sso_uses(self, login: AppLogin, app: AppTarget) -> None:
        if self._web.get_configured_access_mode(app_id=app.app_id) not in _OUTSIDE_SSO_MODES:
            raise OutsideAppAccessRefusedError

    def _workspace_token_uses(self, login: AppLogin, app: AppTarget) -> None:
        """Admission already refused every app outside the token's own bindings."""

    def _no_app(self, login: AppLogin, app: AppTarget) -> None:
        """A knowledge-agent connection reads knowledge bases and never uses an app."""
        raise AppAccessRefusedError
