"""Cloud Apps quota entitlement lookup, preflight checks, and cache invalidation."""

import logging
from collections.abc import Callable

from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import UnboundExecutionError
from sqlalchemy.orm import Session

from core.db.session_factory import session_factory
from repositories.app_quota_repository import APP_QUOTA_EXCEEDED_MESSAGE, count_app_quota_resources
from services.billing_service import BillingService
from services.errors.app import AppQuotaCheckError
from services.errors.base import NoPermissionError
from services.feature_service import FeatureService

logger = logging.getLogger(__name__)


def _session_bind(session: Session | None) -> Engine | Connection | None:
    if session is None:
        return None
    try:
        return session.get_bind()
    except UnboundExecutionError:
        return None


class AppQuotaService:
    """Resolve Cloud Apps quota entitlements outside write locks and keep Billing cache fresh."""

    @staticmethod
    def get_quota_limit(tenant_id: str) -> int | None:
        """Return the finite Cloud Apps limit, or ``None`` when unlimited or non-Cloud.

        Billing lookup failures raise ``AppQuotaCheckError`` so callers fail closed without
        confusing upstream outages with exhausted quota.
        """
        if not FeatureService.has_app_subscription_limits():
            return None
        if not tenant_id:
            raise ValueError("Current tenant is not set")
        try:
            apps = FeatureService.get_features(tenant_id, exclude_vector_space=True).apps
        except Exception as error:
            raise AppQuotaCheckError("Unable to check the app quota.") from error
        return apps.limit if apps.limit > 0 else None

    @staticmethod
    def check_preflight_quota(
        *,
        tenant_id: str,
        added_slots: int,
        session: Session | None = None,
        session_factory: Callable[[], Session] | None = None,
    ) -> int | None:
        """Preflight positive slot growth before expensive side effects or materialization.

        Billing I/O runs before any database session is opened. When a database bind or
        session factory is available, the authoritative ``app_quota_resources`` projection
        is counted in a short-lived read session so neither stale-high nor stale-low Billing
        cache distorts admission. Returns the finite ``quota_limit`` for reuse in the
        subsequent locked write transaction, or ``None`` when unlimited/non-Cloud/zero-growth.
        """
        if added_slots <= 0 or not FeatureService.has_app_subscription_limits():
            return None
        if not tenant_id:
            raise ValueError("Current tenant is not set")
        try:
            apps = FeatureService.get_features(tenant_id, exclude_vector_space=True).apps
        except Exception as error:
            raise AppQuotaCheckError("Unable to check the app quota.") from error
        if apps.limit <= 0:
            return None

        current_usage: int
        if session_factory is not None:
            with session_factory() as read_session:
                if _session_bind(read_session) is not None:
                    current_usage = count_app_quota_resources(read_session, tenant_id=tenant_id)
                else:
                    current_usage = apps.size
        elif (bind := _session_bind(session)) is not None:
            if session is not None and session.in_transaction():
                current_usage = count_app_quota_resources(session, tenant_id=tenant_id)
            else:
                with Session(bind) as read_session:
                    current_usage = count_app_quota_resources(read_session, tenant_id=tenant_id)
        else:
            current_usage = apps.size

        if current_usage + added_slots > apps.limit:
            raise NoPermissionError(APP_QUOTA_EXCEEDED_MESSAGE)
        return apps.limit

    @staticmethod
    def check_workspace_preflight_quota(*, tenant_id: str, added_slots: int = 1) -> int | None:
        """Preflight positive slot growth using the application's configured session factory."""
        return AppQuotaService.check_preflight_quota(
            tenant_id=tenant_id,
            added_slots=added_slots,
            session_factory=session_factory.create_session,
        )

    @staticmethod
    def invalidate_billing_cache(tenant_id: str) -> None:
        """Clear cached Billing subscription info after Cloud Apps/Agent quota usage changes."""
        if not FeatureService.has_app_subscription_limits() or not tenant_id:
            return
        try:
            BillingService.clean_billing_info_cache(tenant_id)
        except Exception:
            logger.warning(
                "Failed to invalidate billing info cache after Cloud Apps quota mutation: tenant_id=%s",
                tenant_id,
                exc_info=True,
            )
