"""Who may open an app's web app: the one rule for reading and changing it, whichever API the member comes through."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from enums import WebAppAccessMode
from services.app.run_access import AppTarget


@dataclass(frozen=True, slots=True)
class AllowedGroup:
    id: str
    name: str
    size: int


@dataclass(frozen=True, slots=True)
class AllowedMember:
    id: str
    name: str
    email: str
    avatar: str


@dataclass(frozen=True, slots=True)
class AllowedSubjects:
    """The groups and members a private app lets in."""

    groups: Sequence[AllowedGroup]
    members: Sequence[AllowedMember]


@dataclass(frozen=True, slots=True)
class WebAppAccessChange:
    """``group_ids`` and ``member_ids`` replace the allowed list when ``mode`` is private; other modes keep it."""

    mode: WebAppAccessMode
    group_ids: Sequence[str] = ()
    member_ids: Sequence[str] = ()


class WebAppAccessSettingsRefusedError(Exception):
    """This member may not read or change who opens the app."""


class PublicWebAppAccessDisabledError(Exception):
    """This server does not allow public web apps."""


class WorkspaceApps(Protocol):
    def require_app(self, *, workspace_id: str, app_id: str) -> None:
        """Raise ConsoleAppNotFoundError unless the workspace has this app."""
        ...


class AccessPointPermissions(Protocol):
    """What a workspace member may do with the ways into an app, with RBAC on or off."""

    def may_view_access_point(self, account_id: str, app: AppTarget) -> bool: ...

    def may_manage_access_point(self, account_id: str, app: AppTarget) -> bool: ...


class WebAppAccessStore(Protocol):
    """The enterprise server's record. Each raises WebAppAccessUnavailableError when that server gives no answer."""

    def get_access_mode(self, app_id: str) -> WebAppAccessMode: ...

    def get_allowed_subjects(self, app_id: str) -> AllowedSubjects: ...

    def update_access(self, app_id: str, change: WebAppAccessChange) -> None: ...


class WebAppAccessSettingsService:
    """Callers admit the login first; ``app.workspace_id`` is a workspace that login belongs to."""

    def __init__(
        self,
        *,
        apps: WorkspaceApps,
        permissions: AccessPointPermissions,
        store: WebAppAccessStore,
        public_access_enabled: bool,
    ) -> None:
        self._apps = apps
        self._permissions = permissions
        self._store = store
        self._public_access_enabled = public_access_enabled

    def get_mode(self, account_id: str, app: AppTarget) -> WebAppAccessMode:
        self._require_view(account_id, app)
        return self._store.get_access_mode(app.app_id)

    def get_allowed_subjects(self, account_id: str, app: AppTarget) -> AllowedSubjects:
        self._require_view(account_id, app)
        return self._store.get_allowed_subjects(app.app_id)

    def update(self, account_id: str, app: AppTarget, change: WebAppAccessChange) -> None:
        self._apps.require_app(workspace_id=app.workspace_id, app_id=app.app_id)
        if not self._permissions.may_manage_access_point(account_id, app):
            raise WebAppAccessSettingsRefusedError
        if change.mode is WebAppAccessMode.PUBLIC and not self._public_access_enabled:
            raise PublicWebAppAccessDisabledError
        self._store.update_access(app.app_id, change)

    def _require_view(self, account_id: str, app: AppTarget) -> None:
        self._apps.require_app(workspace_id=app.workspace_id, app_id=app.app_id)
        if not self._permissions.may_view_access_point(account_id, app):
            raise WebAppAccessSettingsRefusedError
