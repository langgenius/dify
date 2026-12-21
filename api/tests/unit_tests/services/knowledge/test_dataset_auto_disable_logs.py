from collections.abc import Callable
from datetime import datetime, timedelta
from unittest.mock import create_autospec

import pytest
from sqlalchemy.orm import Session, sessionmaker

import services.knowledge.datasets.adapters as dataset_adapters
from enums import CloudPlan, DeploymentEdition
from models import Dataset
from models.dataset import DatasetAutoDisableLog
from repositories.knowledge.datasets.dataset_repository import SQLAlchemyDatasetRepository
from services.app.query_service import RelatedApps
from services.knowledge.datasets.adapters import DatasetOperationsAdapter
from services.knowledge.entities.resource_scope import DatasetRef
from services.rbac.members import MemberService
from services.tag_application_service import TagTargetQuery


class _FixedDateTime(datetime):
    current = datetime(2026, 10, 19, 12, 0, 0)

    @classmethod
    def now(cls, tz=None):  # type: ignore[no-untyped-def]
        return cls.current if tz is None else tz.fromutc(cls.current.replace(tzinfo=tz))


class _FixedDatetimeModule:
    datetime = _FixedDateTime
    timedelta = timedelta


def _dataset(*, dataset_id: str, tenant_id: str) -> Dataset:
    return Dataset(
        id=dataset_id,
        tenant_id=tenant_id,
        name=dataset_id,
        created_by="actor",
        maintainer="actor",
        indexing_technique="economy",
        permission="all_team_members",
    )


def _log(*, tenant_id: str, dataset_id: str, document_id: str, created_at: datetime) -> DatasetAutoDisableLog:
    log = DatasetAutoDisableLog(tenant_id=tenant_id, dataset_id=dataset_id, document_id=document_id)
    log.created_at = created_at
    return log


def _operations(session_factory: sessionmaker[Session]) -> DatasetOperationsAdapter:
    return DatasetOperationsAdapter(
        datasets=SQLAlchemyDatasetRepository(
            session_factory=session_factory, revoke_keys_after_commit=lambda _session, _tokens: None
        ),
        tags=create_autospec(TagTargetQuery, instance=True, spec_set=True),
        app_queries=create_autospec(RelatedApps, instance=True, spec_set=True),
        members=create_autospec(MemberService, instance=True, spec_set=True),
    )


def test_auto_disable_logs_enforce_owner_chain_and_thirty_day_window(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    monkeypatch.setattr(dataset_adapters, "datetime", _FixedDatetimeModule)
    monkeypatch.setattr(
        dataset_adapters.FeatureService,
        "get_workspace_plan",
        lambda _tenant_id: CloudPlan.PROFESSIONAL,
    )
    now = _FixedDateTime.current
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset(dataset_id="dataset", tenant_id="tenant"),
                _dataset(dataset_id="sibling", tenant_id="tenant"),
                _dataset(dataset_id="foreign", tenant_id="other"),
                _log(
                    tenant_id="tenant",
                    dataset_id="dataset",
                    document_id="recent",
                    created_at=now - timedelta(days=1),
                ),
                _log(
                    tenant_id="tenant",
                    dataset_id="dataset",
                    document_id="boundary",
                    created_at=now - timedelta(days=30),
                ),
                _log(
                    tenant_id="tenant",
                    dataset_id="dataset",
                    document_id="expired",
                    created_at=now - timedelta(days=30, seconds=1),
                ),
                _log(
                    tenant_id="tenant",
                    dataset_id="sibling",
                    document_id="sibling-document",
                    created_at=now - timedelta(days=1),
                ),
                _log(
                    tenant_id="other",
                    dataset_id="dataset",
                    document_id="foreign-tenant-document",
                    created_at=now - timedelta(days=1),
                ),
            ]
        )

    result = _operations(sqlite_session_factory).auto_disable_logs(DatasetRef("tenant", "dataset"))

    assert result == {"document_ids": ["recent", "boundary"], "count": 2}
