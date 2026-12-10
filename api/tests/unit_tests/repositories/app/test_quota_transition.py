"""A stale preflight allowance cannot override the limit committed by Billing."""

from collections.abc import Callable
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from repositories.app_quota_repository import admit_app_quota_growth
from services.app_quota_service import AppQuotaService
from services.billing_service import BillingService
from services.entities.feature_entities import FeatureModel, LimitationModel
from services.errors.app import AppQuotaCheckError
from services.errors.base import NoPermissionError
from services.feature_service import FeatureService
from tests.helpers.unit.model_factories import make_app, make_tenant


def test_guard_refreshes_even_unlimited_preflight(
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = str(uuid4())
    config_overrides(DEPLOYMENT_EDITION="CLOUD", ENABLE_APP_QUOTA_TRANSITION_GUARD=True)
    monkeypatch.setattr(
        FeatureService, "get_features", lambda *_a, **_kw: FeatureModel(apps=LimitationModel(size=1, limit=0))
    )
    stale = AppQuotaService.resolve_quota(tenant)
    assert stale.limit is None
    limit = 1

    def refresh(workspace: str, *, exclude_vector_space: bool, bypass_cache: bool) -> SimpleNamespace:
        assert workspace == tenant
        assert exclude_vector_space
        assert bypass_cache
        if limit < 0:
            raise TimeoutError
        return SimpleNamespace(apps=SimpleNamespace(limit=limit))

    monkeypatch.setattr(BillingService, "get_info", refresh)
    with sqlite_session_factory.begin() as session:
        session.add_all([make_tenant(tenant_id=tenant), make_app(tenant_id=tenant, app_id=str(uuid4()))])
    with sqlite_session_factory.begin() as session, pytest.raises(NoPermissionError):
        admit_app_quota_growth(session, tenant_id=tenant, quota=stale)
    limit = -1
    with sqlite_session_factory.begin() as session, pytest.raises(AppQuotaCheckError):
        admit_app_quota_growth(session, tenant_id=tenant, quota=stale)
    limit = 0
    with sqlite_session_factory.begin() as session:
        admit_app_quota_growth(session, tenant_id=tenant, quota=stale)
