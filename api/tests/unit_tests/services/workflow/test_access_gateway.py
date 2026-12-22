"""Workspace member visibility through the configured console workflow gateway."""

from collections.abc import Callable

import pytest

from extensions.ext_application_services import ApplicationServices
from machinery.context import RequestContext
from services.enterprise.rbac_service import RBACService
from services.rbac.contracts import (
    MyPermissionsResponse,
    ResourcePermissionKeys,
    ResourcePermissionSnapshot,
    ResourceWhitelistResources,
)


def test_workflow_visibility_uses_member_permissions_and_keeps_maintained_apps(
    application_service_graph: ApplicationServices,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(RBAC_ENABLED=True)
    context = RequestContext("request", None, "account", "workspace")

    def permissions(workspace_id: str, account_id: str) -> MyPermissionsResponse:
        """Require the active actor and grant preview only for the shared app."""
        assert (workspace_id, account_id) == ("workspace", "account")
        grant = ResourcePermissionKeys(resource_id="shared", permission_keys=["app.preview"])
        return MyPermissionsResponse(app=ResourcePermissionSnapshot(overrides=[grant]))

    monkeypatch.setattr(application_service_graph.rbac.members, "permissions", permissions)
    monkeypatch.setattr(
        RBACService.AppAccess, "whitelist_resources", lambda *_args: ResourceWhitelistResources(unrestricted=True)
    )
    maintainers = {"owned": "account", "shared": "other", "hidden": None}

    assert application_service_graph.console_workflows._access.accessible_app_ids(context, maintainers) == {
        "owned",
        "shared",
    }
