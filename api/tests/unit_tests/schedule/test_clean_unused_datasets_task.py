from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker
from sqlalchemy.pool import QueuePool

from configs import dify_config
from enums import CloudPlan
from enums.creator import CreatorUserRole
from enums.knowledge import IndexStructureType, IndexTechniqueType
from extensions.application_services.knowledge import build_unused_dataset_cleanup_service
from models.dataset import (
    Dataset,
    DatasetAutoDisableLog,
    DatasetKeywordTable,
    DatasetQuery,
    Document,
)
from models.enums import DatasetQuerySource, IndexingStatus
from repositories.knowledge.unused_dataset_cleanup_repository import UnusedDatasetCleanupRepository
from schedule.clean_unused_datasets_task import clean_unused_datasets_task
from services.knowledge.keyword import jieba
from tests.helpers.unit.model_factories import make_dataset, make_document

pytestmark = pytest.mark.usefixtures("worker_application_services")


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_disable_failure_rolls_back_log_and_keyword_removal(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    storage_type: str,
) -> None:
    """A failed status update preserves the index and permits one successful retry."""
    old = datetime.now() - timedelta(days=60)
    cutoff = datetime.now() - timedelta(days=30)
    dataset = make_dataset(created_at=old, indexing_technique=IndexTechniqueType.ECONOMY)
    store = UnusedDatasetCleanupRepository(sqlite_session_factory)
    service = build_unused_dataset_cleanup_service(sqlite_session_factory)
    document = make_document(created_at=old, updated_at=old)
    document.indexing_status = IndexingStatus.COMPLETED
    row = DatasetKeywordTable(dataset_id=dataset.id, data_source_type=storage_type, keyword_table="{}")
    sqlite_session.add_all([dataset, document, row])
    sqlite_session.commit()
    (candidate,) = store.candidates(cutoff)
    deleted: list[str] = []
    held = False

    class Locks:
        def reacquire(self) -> bool:
            return True

        @contextmanager
        def lock(self, name: str, *, timeout: int) -> Generator[jieba.KeywordLease]:
            nonlocal held
            assert timeout == 600
            assert name == f"keyword_indexing_lock_{dataset.id}"
            held = True
            try:
                yield self
            finally:
                held = False

    class Files:
        def delete(self, key: str) -> None:
            assert held
            assert isinstance(sqlite_engine.pool, QueuePool)
            assert sqlite_engine.pool.checkedout() == 0
            deleted.append(key)

    def fail_status(state: ORMExecuteState) -> None:
        if state.is_update and state.bind_mapper is Document.__mapper__:
            assert held
            assert state.session.scalar(select(DatasetKeywordTable)) is None
            assert state.session.scalar(select(DatasetAutoDisableLog)) is not None
            raise RuntimeError("document update failed")

    monkeypatch.setattr(jieba, "redis_client", Locks())
    monkeypatch.setattr(jieba, "storage", Files())
    event.listen(sqlite_session_factory, "do_orm_execute", fail_status)
    try:
        with pytest.raises(RuntimeError, match="document update failed"):
            service.clean(candidate, add_logs=True)
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", fail_status)

    with sqlite_session_factory() as check:
        assert check.get_one(Document, document.id).enabled
        assert check.get_one(DatasetKeywordTable, row.id).keyword_table == "{}"
        assert check.scalar(select(DatasetAutoDisableLog)) is None
    assert not deleted
    service.clean(candidate, add_logs=True)
    with sqlite_session_factory() as check:
        assert not check.get_one(Document, document.id).enabled
        assert check.scalar(select(DatasetKeywordTable)) is None
        assert check.scalars(select(DatasetAutoDisableLog)).one().document_id == document.id
    assert deleted == ([jieba.keyword_file_key(dataset.tenant_id, dataset.id)] if storage_type == "file" else [])


def _old_candidate(session: Session, name: str) -> None:
    old = datetime.now() - timedelta(days=60)
    dataset = make_dataset(dataset_id=name, created_at=old, indexing_technique=IndexTechniqueType.ECONOMY)
    document = make_document(
        dataset_id=name, document_id=name, created_at=old, updated_at=old, doc_form=IndexStructureType.PARAGRAPH_INDEX
    )
    document.indexing_status = IndexingStatus.COMPLETED
    session.add_all(
        [dataset, document, DatasetKeywordTable(dataset_id=name, keyword_table="", data_source_type="file")]
    )
    session.commit()


@pytest.fixture
def keyword_cleanup(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(dify_config, "PLAN_SANDBOX_CLEAN_DAY_SETTING", 30)
    monkeypatch.setattr(dify_config, "PLAN_PRO_CLEAN_DAY_SETTING", 90)
    deleted: list[str] = []

    class Locks:
        def reacquire(self) -> bool:
            return True

        @contextmanager
        def lock(self, name: str, *, timeout: int) -> Generator[jieba.KeywordLease]:
            assert name.startswith("keyword_indexing_lock_")
            assert timeout == 600
            yield self

    class Files:
        def delete(self, name: str) -> None:
            deleted.append(name)

    monkeypatch.setattr(jieba, "redis_client", Locks())
    monkeypatch.setattr(jieba, "storage", Files())
    return deleted


def test_cleanup_visits_every_page_with_tied_creation_times(
    sqlite_session: Session, keyword_cleanup: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Removing a page from the candidate set must not skip any remaining datasets."""
    monkeypatch.setattr("repositories.knowledge.unused_dataset_cleanup_repository._PAGE_SIZE", 2)
    names = ("a", "b", "c", "d", "e")
    created_at = datetime.now() - timedelta(days=60)
    for name in names:
        _old_candidate(sqlite_session, name)
        sqlite_session.get_one(Dataset, name).created_at = created_at
    sqlite_session.commit()

    clean_unused_datasets_task.run()

    assert sorted(keyword_cleanup) == sorted(jieba.keyword_file_key("tenant-1", name) for name in names)
    assert sqlite_session.scalar(select(Document.id).where(Document.enabled.is_(True))) is None


@pytest.mark.parametrize("plan", [CloudPlan.SANDBOX, CloudPlan.PROFESSIONAL])
def test_second_cleanup_window_only_disables_sandbox_without_logs(
    sqlite_session: Session, keyword_cleanup: list[str], monkeypatch: pytest.MonkeyPatch, plan: CloudPlan
) -> None:
    """A dataset inside only the second window must pass the cached plan check before removal."""
    monkeypatch.setattr(dify_config, "PLAN_SANDBOX_CLEAN_DAY_SETTING", 90)
    monkeypatch.setattr(dify_config, "PLAN_PRO_CLEAN_DAY_SETTING", 30)
    cache = MagicMock()
    cache.get.return_value = plan.value.encode()
    monkeypatch.setattr("services.knowledge.indexing.adapters.cleanup.redis_client", cache)
    _old_candidate(sqlite_session, "candidate")

    clean_unused_datasets_task.run()

    cache.get.assert_called_once_with("features:tenant-1")
    assert sqlite_session.scalar(select(Document.enabled)) == (plan != CloudPlan.SANDBOX)
    assert sqlite_session.scalar(select(DatasetAutoDisableLog.id)) is None
    assert len(keyword_cleanup) == (1 if plan == CloudPlan.SANDBOX else 0)


def test_candidates_check_queries_after_the_previous_file_delete(
    sqlite_session: Session, keyword_cleanup: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """B sorts first. Activity on A during B's storage call must preserve A's live index."""
    for name in ("a", "b"):
        _old_candidate(sqlite_session, name)
    sqlite_session.get_one(Dataset, "a").created_at -= timedelta(days=1)
    sqlite_session.commit()

    def record_activity(key: str) -> None:
        keyword_cleanup.append(key)
        sqlite_session.add(
            DatasetQuery(
                dataset_id="a",
                content="recent",
                source=DatasetQuerySource.APP,
                source_app_id=None,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="user",
            )
        )
        sqlite_session.commit()

    monkeypatch.setattr(jieba.storage, "delete", record_activity)
    clean_unused_datasets_task.run()
    sqlite_session.expire_all()
    assert keyword_cleanup == [jieba.keyword_file_key("tenant-1", "b")]
    assert sqlite_session.get_one(Document, "a").enabled
    assert sqlite_session.scalars(select(DatasetKeywordTable.dataset_id)).one() == "a"


@pytest.mark.parametrize("provider_fails", [False, True])
def test_vector_cleanup_releases_sql_connection_before_provider_io(
    provider_fails: bool,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a successful deletion disables documents, even if a query arrives during the call."""
    monkeypatch.setattr(dify_config, "PLAN_SANDBOX_CLEAN_DAY_SETTING", 30)
    monkeypatch.setattr(dify_config, "PLAN_PRO_CLEAN_DAY_SETTING", 90)
    old = datetime.now() - timedelta(days=60)
    dataset = make_dataset(
        created_at=old, indexing_technique=IndexTechniqueType.HIGH_QUALITY, index_struct='{"type":"weaviate"}'
    )
    document = make_document(created_at=old, updated_at=old, doc_form=IndexStructureType.PARAGRAPH_INDEX)
    document.indexing_status = IndexingStatus.COMPLETED
    sqlite_session.add_all([dataset, document])
    sqlite_session.commit()
    states: list[tuple[bool, int]] = []
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)

    def remove() -> None:
        connections = pool.checkedout()
        with sqlite_session_factory.begin() as session:
            states.append((session.get_one(Document, document.id).enabled, connections))
            if provider_fails:
                raise TimeoutError("storage unavailable")
            session.add(
                DatasetQuery(
                    dataset_id=dataset.id,
                    content="recent",
                    source=DatasetQuerySource.APP,
                    source_app_id=None,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="user",
                )
            )

    vector = MagicMock()
    vector.return_value.delete.side_effect = remove
    monkeypatch.setattr("extensions.application_services.knowledge.Vector", vector)
    clean_unused_datasets_task.run()
    assert states == [(True, 0)]
    sqlite_session.expire_all()
    if provider_fails:
        assert document.enabled
        assert sqlite_session.scalar(select(DatasetAutoDisableLog)) is None
        return
    assert not document.enabled
    assert sqlite_session.scalars(select(DatasetAutoDisableLog.document_id)).one() == document.id
    assert sqlite_session.scalars(select(DatasetQuery.dataset_id)).one() == dataset.id
