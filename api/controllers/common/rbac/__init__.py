from flask import request
from werkzeug.exceptions import ServiceUnavailable

from controllers.common.errors import PaidPlanRequiredError
from core.rbac import RBACPermission, RBACResourceScope
from services.errors.billing import BillingError
from services.feature_service import FeatureService

from .checks import RBAC_CHECKS_ATTR, RBACCheck, enforce_rbac_checks
from .locators import (
    AgentBehindApp,
    AgentId,
    DatasetByDocument,
    DatasetByPipeline,
    DatasetBySegmentImport,
    DatasetId,
    PlainApp,
    ResourceIdentity,
    ResourceLocator,
    Workspace,
)

__all__ = [
    "RBAC_CHECKS_ATTR",
    "AgentBehindApp",
    "AgentId",
    "DatasetByDocument",
    "DatasetByPipeline",
    "DatasetBySegmentImport",
    "DatasetId",
    "PlainApp",
    "RBACCheck",
    "RBACPermission",
    "RBACResourceScope",
    "ResourceIdentity",
    "ResourceLocator",
    "Workspace",
    "enforce_cloud_paid_plan",
    "enforce_rbac_checks",
    "rbac_language",
]


def enforce_cloud_paid_plan(tenant_id: str) -> None:
    """Reject Cloud Sandbox mutations while leaving non-Cloud and paid Cloud workspaces unchanged.

    Preconditions: ``tenant_id`` identifies the active workspace for an admitted request.
    Postconditions: outside Cloud returns immediately without consulting Billing; on Cloud
    paid plans returns normally; on Cloud Sandbox raises ``PaidPlanRequiredError`` (403);
    on ``BillingError`` raises ``ServiceUnavailable`` (503).
    """
    try:
        plan = FeatureService.get_workspace_plan(tenant_id)
    except BillingError as exc:
        raise ServiceUnavailable("Billing entitlement is temporarily unavailable.") from exc
    if plan is not None and not plan.is_paid:
        raise PaidPlanRequiredError()


def rbac_language() -> str | None:
    """Read and normalize the optional RBAC label language from the query string."""
    value = (request.args.get("language") or "").strip().lower()
    return value if value in {"en", "ja", "zh"} else None
