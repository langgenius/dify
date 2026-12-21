from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.dataset import Dataset
from models.enums import DataSourceType
from models.knowledge_fs import KnowledgeFSUpgradeJob
from repositories.knowledge.upgrades.upgrade_repository import SQLAlchemyUpgradeRepository
from services.knowledge.upgrades.errors import KnowledgeFSUpgradeConflictError


# spec: knowledge-upgrade/key-reused-for-a-different-request
def test_concurrent_starts_share_the_tenant_key_across_datasets(sqlite_session_factory: sessionmaker[Session]) -> None:
    """Force both replay checks to miss, then let the unique constraint choose one job."""
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Workspace")
        owner = Account(name="Owner", email="owner@example.com")
        session.add_all([tenant, owner])
        session.flush()
        tenant_id, owner_id = tenant.id, owner.id
        session.add(TenantAccountJoin(tenant_id=tenant_id, account_id=owner_id, role=TenantAccountRole.OWNER))
        datasets = [
            Dataset(tenant_id=tenant_id, created_by=owner_id, name=name, data_source_type=DataSourceType.UPLOAD_FILE)
            for name in ("first", "second")
        ]
        session.add_all(datasets)
        session.flush()
        ids = [dataset.id for dataset in datasets]

    both_ready = Barrier(2, timeout=10)

    def before_flush(session: Session, _context: object, _instances: object) -> None:
        if any(isinstance(row, KnowledgeFSUpgradeJob) for row in session.new):
            both_ready.wait()

    repository = SQLAlchemyUpgradeRepository(sqlite_session_factory)

    def start(dataset_id: str) -> str:
        job = repository.create(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            requested_by_account_id=owner_id,
            idempotency_key="shared-upgrade-key",
        )
        return job.id

    event.listen(sqlite_session_factory, "before_flush", before_flush)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(start, dataset_id) for dataset_id in ids]
    finally:
        event.remove(sqlite_session_factory, "before_flush", before_flush)

    with sqlite_session_factory() as session:
        winner = session.scalars(select(KnowledgeFSUpgradeJob)).one()
        assert winner.idempotency_key == "shared-upgrade-key"
        for dataset_id, attempt in zip(ids, attempts, strict=True):
            if dataset_id == winner.old_dataset_id:
                assert attempt.result() == winner.id
            else:
                with pytest.raises(KnowledgeFSUpgradeConflictError, match="another Dataset"):
                    attempt.result()
