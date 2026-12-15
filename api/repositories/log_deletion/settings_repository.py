"""Gray test only. Resolve app access in SQL and keep short-lived Service API grants in Redis."""

from typing import override

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from extensions.ext_redis import RedisClientWrapper
from models.account import Tenant, TenantAccountJoin, TenantStatus
from repositories.log_deletion.gray_schema import find_gray_app
from services.log_deletion.settings_service import (
    AppApiLogDeletionSettings,
    AppApiLogDeletionSettingsStore,
    AppLogDeletionTarget,
    WorkspaceMemberRoleQuery,
)


def _setting_key(tenant_id: str, app_id: str) -> str:
    """Use the scoped app's canonical IDs to isolate gray grants from normal settings and other apps."""
    return f"log_deletion_gray:service_api:{tenant_id}:{app_id}"


class SQLAlchemyAppApiLogDeletionSettingsRepository(AppApiLogDeletionSettingsStore, WorkspaceMemberRoleQuery):
    """Only scoped apps can receive temporary grants. Expiry or eviction restores the disabled default."""

    def __init__(self, *, session_factory: sessionmaker[Session], redis: RedisClientWrapper) -> None:
        """Use the supplied database and Redis clients without opening connections at construction."""
        self._session_factory = session_factory
        self._redis = redis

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
        """Return None for inaccessible apps. Only an explicit grant enables a visible app."""
        with self._session_factory() as session:
            app = find_gray_app(session, workspace_id=tenant_id, app_id=app_id)
            if app is None:
                return None
            tenant_id, app_id, mode = app.tenant_id, app.id, app.mode.value
        return AppLogDeletionTarget(
            tenant_id=tenant_id,
            app_id=app_id,
            mode=mode,
            enable_api_log_deletion=self._redis.get(_setting_key(tenant_id, app_id)) in (b"1", "1"),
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
        """After owner authorization, grant one hour or revoke immediately. Never mutate the app row."""
        del updated_by
        with self._session_factory() as session:
            app = find_gray_app(session, workspace_id=tenant_id, app_id=app_id)
            if app is None:
                return None
            app_id = app.id
            key = _setting_key(app.tenant_id, app_id)
        if enabled:
            self._redis.set(key, "1", ex=3600)
        else:
            self._redis.delete(key)
        return AppApiLogDeletionSettings(app_id=app_id, enable_api_log_deletion=enabled)
