"""SQLAlchemy repository for per-application Service API log-deletion settings."""

from typing import override

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.account import Tenant, TenantAccountJoin, TenantStatus
from repositories.app.console_repository import find_console_app
from services.log_deletion.settings_service import (
    AppApiLogDeletionSettings,
    AppApiLogDeletionSettingsStore,
    AppLogDeletionTarget,
    WorkspaceMemberRoleQuery,
)


class SQLAlchemyAppApiLogDeletionSettingsRepository(AppApiLogDeletionSettingsStore, WorkspaceMemberRoleQuery):
    """Read and mutate per-app Service API log-deletion toggle in scoped sessions."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def get_role(self, *, tenant_id: str, account_id: str) -> str | None:
        with self._session_factory() as session:
            role = session.scalar(
                select(TenantAccountJoin.role)
                .join(Tenant, Tenant.id == TenantAccountJoin.tenant_id)
                .where(
                    TenantAccountJoin.tenant_id == tenant_id,
                    TenantAccountJoin.account_id == account_id,
                    Tenant.status == TenantStatus.NORMAL,
                )
                .limit(1)
            )
            if role is None:
                return None
            return role.value if hasattr(role, "value") else str(role)

    @override
    def get_target(self, *, tenant_id: str, app_id: str) -> AppLogDeletionTarget | None:
        with self._session_factory() as session:
            app = find_console_app(session, workspace_id=tenant_id, app_id=app_id)
            if app is None:
                return None
            return AppLogDeletionTarget(
                tenant_id=app.tenant_id,
                app_id=app.id,
                mode=app.mode.value,
                enable_api_log_deletion=bool(app.enable_api_log_deletion),
            )

    @override
    def set_enabled(
        self,
        *,
        tenant_id: str,
        app_id: str,
        enabled: bool,
        updated_by: str,
    ) -> AppApiLogDeletionSettings | None:
        with self._session_factory.begin() as session:
            app = find_console_app(session, workspace_id=tenant_id, app_id=app_id)
            if app is None:
                return None
            if app.enable_api_log_deletion != enabled:
                app.enable_api_log_deletion = enabled
                app.updated_by = updated_by
                app.updated_at = naive_utc_now()
            return AppApiLogDeletionSettings(
                app_id=app.id,
                enable_api_log_deletion=bool(app.enable_api_log_deletion),
            )
