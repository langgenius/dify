"""InnoDB admissions must observe both the latest receipt and current pool size."""

from datetime import datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from domain.app_quota import AppQuotaAllowance
from models.account import Tenant
from models.app_quota import AppQuotaTransition
from models.model import App
from repositories.app_quota_repository import admit_app_quota_growth, count_app_quota_resources
from services.errors.base import NoPermissionError
from tests.helpers.unit.model_factories import make_app, make_tenant


def test_stale_snapshot_cannot_create_after_downgrade(mysql_session: Session) -> None:
    sessions = sessionmaker(bind=mysql_session.get_bind().execution_options(isolation_level="REPEATABLE READ"))
    tenant = str(uuid4())
    with sessions.begin() as setup:
        setup.add(make_tenant(tenant_id=tenant))
    try:
        with sessions() as creator:
            assert count_app_quota_resources(creator, tenant_id=tenant) == 0
            with sessions.begin() as writer:
                writer.add(make_app(app_id=str(uuid4()), tenant_id=tenant))
                writer.add(
                    AppQuotaTransition(
                        tenant_id=tenant,
                        transition_id=str(uuid4()),
                        revision=1,
                        effective_at=datetime(2026, 1, 1),
                        target_limit=1,
                        disable_excess=True,
                        disabled_apps=0,
                        disabled_agents=0,
                    )
                )
            with pytest.raises(NoPermissionError):
                admit_app_quota_growth(creator, tenant_id=tenant, quota=AppQuotaAllowance(None, guard_transitions=True))
    finally:
        with sessions.begin() as cleanup:
            cleanup.execute(sa.delete(AppQuotaTransition).where(AppQuotaTransition.tenant_id == tenant))
            cleanup.execute(sa.delete(App).where(App.tenant_id == tenant))
            cleanup.execute(sa.delete(Tenant).where(Tenant.id == tenant))
