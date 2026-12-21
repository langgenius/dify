"""Who may read or change an app's web app access: the workspace's app, the member's permission, the public switch."""

from collections.abc import Callable
from dataclasses import dataclass, field

import pytest

from enums import WebAppAccessMode
from services.app.console_service import ConsoleAppNotFoundError
from services.app.run_access import AppTarget
from services.app.webapp_access_settings import (
    AllowedGroup,
    AllowedMember,
    AllowedSubjects,
    PublicWebAppAccessDisabledError,
    WebAppAccessChange,
    WebAppAccessSettingsRefusedError,
    WebAppAccessSettingsService,
)

APP = AppTarget(workspace_id="workspace-1", app_id="app-1")
SUBJECTS = AllowedSubjects(
    groups=[AllowedGroup(id="group-1", name="Support", size=2)],
    members=[AllowedMember(id="account-2", name="Ada", email="ada@example.com", avatar="")],
)


class Apps:
    def require_app(self, *, workspace_id: str, app_id: str) -> None:
        if (workspace_id, app_id) != ("workspace-1", "app-1"):
            raise ConsoleAppNotFoundError("App not found.")


@dataclass
class Permissions:
    views: bool = False
    manages: bool = False

    def may_view_access_point(self, account_id: str, app: AppTarget) -> bool:
        return self.views and (account_id, app) == ("account-1", APP)

    def may_manage_access_point(self, account_id: str, app: AppTarget) -> bool:
        return self.manages and (account_id, app) == ("account-1", APP)


@dataclass
class Store:
    changes: list[tuple[str, WebAppAccessChange]] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)

    def get_access_mode(self, app_id: str) -> WebAppAccessMode:
        self.reads.append(app_id)
        return WebAppAccessMode.PRIVATE

    def get_allowed_subjects(self, app_id: str) -> AllowedSubjects:
        self.reads.append(app_id)
        return SUBJECTS

    def update_access(self, app_id: str, change: WebAppAccessChange) -> None:
        self.changes.append((app_id, change))


def _service(store: Store, permissions: Permissions, *, public: bool = True) -> WebAppAccessSettingsService:
    return WebAppAccessSettingsService(apps=Apps(), permissions=permissions, store=store, public_access_enabled=public)


def test_a_viewer_reads_the_mode_and_the_list_but_changes_nothing() -> None:
    store = Store()
    service = _service(store, Permissions(views=True))

    assert service.get_mode("account-1", APP) is WebAppAccessMode.PRIVATE
    assert service.get_allowed_subjects("account-1", APP) == SUBJECTS
    with pytest.raises(WebAppAccessSettingsRefusedError):
        service.update("account-1", APP, WebAppAccessChange(mode=WebAppAccessMode.PRIVATE_ALL))
    assert store.changes == []


def test_a_manager_changes_the_mode_and_the_list() -> None:
    store = Store()
    change = WebAppAccessChange(mode=WebAppAccessMode.PRIVATE, group_ids=["group-1"], member_ids=["account-2"])

    _service(store, Permissions(manages=True)).update("account-1", APP, change)

    assert store.changes == [("app-1", change)]


def _read_mode(service: WebAppAccessSettingsService, app: AppTarget) -> None:
    service.get_mode("account-1", app)


def _read_subjects(service: WebAppAccessSettingsService, app: AppTarget) -> None:
    service.get_allowed_subjects("account-1", app)


def _update(service: WebAppAccessSettingsService, app: AppTarget) -> None:
    service.update("account-1", app, WebAppAccessChange(mode=WebAppAccessMode.PRIVATE_ALL))


@pytest.mark.parametrize("use", [_read_mode, _read_subjects, _update])
@pytest.mark.parametrize(
    ("target", "permissions", "error"),
    [
        (APP, Permissions(), WebAppAccessSettingsRefusedError),
        (
            AppTarget(workspace_id="workspace-2", app_id="app-1"),
            Permissions(views=True, manages=True),
            ConsoleAppNotFoundError,
        ),
    ],
    ids=["no permission", "another workspace's app"],
)
def test_the_enterprise_server_is_never_asked_for_a_refused_member(
    use: Callable[[WebAppAccessSettingsService, AppTarget], None],
    target: AppTarget,
    permissions: Permissions,
    error: type[Exception],
) -> None:
    store = Store()
    with pytest.raises(error):
        use(_service(store, permissions), target)
    assert (store.reads, store.changes) == ([], [])


@pytest.mark.parametrize("mode", list(WebAppAccessMode))
def test_only_public_access_is_refused_when_the_server_disables_it(mode: WebAppAccessMode) -> None:
    store = Store()
    service = _service(store, Permissions(manages=True), public=False)
    change = WebAppAccessChange(mode=mode)

    if mode is WebAppAccessMode.PUBLIC:
        with pytest.raises(PublicWebAppAccessDisabledError):
            service.update("account-1", APP, change)
        assert store.changes == []
        return
    service.update("account-1", APP, change)
    assert store.changes == [("app-1", change)]
