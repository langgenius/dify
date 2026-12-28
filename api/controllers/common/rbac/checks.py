from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from flask import request
from werkzeug.exceptions import Forbidden, NotFound

from configs import dify_config
from core.rbac import RBACPermission, RBACResourceScope
from services.rbac.resource_access import may_use_resource

from .locators import ResourceLocator, Workspace

__all__ = ["RBAC_CHECKS_ATTR", "InvalidRBACCheckError", "RBACCheck", "enforce_rbac_checks"]

RBAC_CHECKS_ATTR = "rbac_checks"


class InvalidRBACCheckError(RuntimeError):
    """A route declares a permission scene with an incompatible resource locator."""


@dataclass(frozen=True)
class RBACCheck:
    scene: RBACPermission
    locator: ResourceLocator

    def __post_init__(self) -> None:
        if isinstance(self.locator, Workspace) or self.scene.scope is RBACResourceScope.WORKSPACE:
            return
        if self.locator.scope is not self.scene.scope:
            raise InvalidRBACCheckError(
                f"{self.scene} is a {self.scene.scope} scene but {self.locator!r} locates {self.locator.scope}"
            )


def enforce_rbac_checks(
    *,
    tenant_id: str,
    account_id: str,
    checks: Sequence[RBACCheck],
    path_args: Mapping[str, object] | None = None,
) -> None:
    if not dify_config.RBAC_ENABLED:
        return
    try:
        view_args = request.view_args or {}
    except RuntimeError:
        view_args = {}
    merged: dict[str, object] = {**view_args, **(path_args or {})}
    applicable = [
        (check, identity) for check in checks if (identity := check.locator.locate(tenant_id, merged)) is not None
    ]
    if not applicable:
        raise NotFound()
    for check, identity in applicable:
        owner_id = check.locator.owner_id(tenant_id, identity)
        if may_use_resource(tenant_id, account_id, scene=check.scene, resource=identity, owner_id=owner_id):
            return
    raise Forbidden()
