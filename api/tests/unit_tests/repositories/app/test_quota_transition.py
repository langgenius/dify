"""Admission observes the receipt Billing committed in the workspace database."""

from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from domain.app_quota import AppQuotaAllowance
from models.app_quota import AppQuotaTransition
from repositories.app_quota_repository import admit_app_quota_growth
from services.app_quota_service import AppQuotaService
from services.entities.feature_entities import FeatureModel, LimitationModel
from services.errors.base import NoPermissionError
from services.feature_service import FeatureService
from tests.helpers.unit.model_factories import make_app, make_tenant


def test_admission_observes_committed_revisions(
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
    assert stale == AppQuotaAllowance(None, guard_transitions=True)
    now = datetime(2026, 12, 1)
    with sqlite_session_factory.begin() as s:
        s.add_all(
            [
                make_tenant(tenant_id=tenant),
                make_app(tenant_id=tenant, app_id=str(uuid4())),
                AppQuotaTransition(
                    tenant_id=tenant,
                    transition_id=str(uuid4()),
                    revision=1,
                    effective_at=now,
                    target_limit=1,
                    disable_excess=True,
                    disabled_apps=0,
                    disabled_agents=0,
                ),
            ]
        )
    with sqlite_session_factory.begin() as s, pytest.raises(NoPermissionError):
        admit_app_quota_growth(s, tenant_id=tenant, quota=stale)
    with sqlite_session_factory.begin() as s:
        s.add(
            AppQuotaTransition(
                tenant_id=tenant,
                transition_id=str(uuid4()),
                revision=2,
                effective_at=now,
                target_limit=None,
                disable_excess=False,
                disabled_apps=0,
                disabled_agents=0,
            )
        )
    with sqlite_session_factory.begin() as s:
        admit_app_quota_growth(s, tenant_id=tenant, quota=stale)


@pytest.mark.parametrize("disabled_agents", [0, 1])
def test_confirmation_does_not_move_deadline(disabled_agents: int) -> None:
    effective = datetime(2026, 12, 1)
    receipt = AppQuotaTransition(
        tenant_id=str(uuid4()),
        transition_id=str(uuid4()),
        revision=1,
        effective_at=effective,
        target_limit=2,
        disable_excess=True,
        disabled_apps=0,
        disabled_agents=disabled_agents,
        confirmed_at=effective + timedelta(days=6),
    )
    assert receipt.adjustment_deadline == (effective + timedelta(days=7) if disabled_agents else None)
