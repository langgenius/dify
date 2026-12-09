"""Infrastructure adapters implementing log-deletion entitlement ports."""

from typing import override

from services.errors.billing import BillingError
from services.feature_service import FeatureService

from .errors import LogDeletionEntitlementUnavailableError
from .settings_service import LogDeletionEntitlementPolicy


class CloudLogDeletionEntitlementAdapter(LogDeletionEntitlementPolicy):
    """Evaluate deployment edition and Cloud paid-plan subscription entitlement."""

    @override
    def requires_paid_plan(self) -> bool:
        return FeatureService.requires_paid_plan_for_log_deletion()

    @override
    def has_paid_plan(self, *, tenant_id: str) -> bool:
        try:
            plan = FeatureService.get_workspace_plan(tenant_id)
        except BillingError as exc:
            raise LogDeletionEntitlementUnavailableError("Billing entitlement is temporarily unavailable.") from exc
        return plan is not None and plan.is_paid
