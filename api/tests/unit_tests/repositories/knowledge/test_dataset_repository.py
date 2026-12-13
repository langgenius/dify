from datetime import datetime, timedelta

import pytest
from sqlalchemy import Engine, event, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from core.rag.index_processor.constant.index_type import IndexStructureType
from enums.creator import CreatorUserRole
from models.dataset import AppDatasetJoin, Dataset, DatasetPermission, DatasetQuery, Document
from models.enums import DatasetQuerySource, DataSourceType, DocumentCreatedFrom
from repositories.knowledge.dataset_read_repository import stage_dataset_queries
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository, sync_app_dataset_joins
from services.errors.file import UploadFileReferenceNotFoundError
from services.knowledge.dataset_access import DatasetNotFoundError
from services.knowledge.datasets.contracts import RagPipelineDatasetCreateMutation
from services.knowledge.entities.resource_scope import DatasetRef


def _dataset(
    dataset_id: str,
    workspace_id: str,
    *,
    permission: str = "only_me",
    data_source_type: str = "notion_import",
) -> Dataset:
    return Dataset(
        id=dataset_id,
        tenant_id=workspace_id,
        name=f"Dataset {dataset_id}",
        description="",
        provider="vendor",
        permission=permission,
        created_by="account-1",
        maintainer="account-1",
        data_source_type=data_source_type,
        indexing_technique="economy",
    )


def _repository(sqlite_session_factory: sessionmaker[Session]) -> SQLAlchemyDatasetRepository:
    return SQLAlchemyDatasetRepository(
        revoke_keys_after_commit=lambda _session, _tokens: None,
        session_factory=sqlite_session_factory,
    )


@pytest.mark.parametrize("size", [0, 1, 49, 50, 51])
def test_vector_migration_pages(sqlite_session_factory: sessionmaker[Session], size: int) -> None:
    repo = _repository(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("economy", "tenant"))
        for i in range(size):
            dataset = _dataset(str(i), "tenant")
            dataset.indexing_technique = "high_quality"
            dataset.created_at = datetime(2025, 1, 1) + timedelta(seconds=i)
            session.add(dataset)

    first = repo.vector_migration_page(1)
    second = repo.vector_migration_page(2)
    assert len(first) == min(size, 50)
    assert [row.ref for row in first + second] == [DatasetRef("tenant", str(i)) for i in reversed(range(size))]
    assert repo.vector_migration_page(3) == []


def test_vector_index_writes_are_independent_and_tenant_scoped(
    sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine
) -> None:
    repo = _repository(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset(name, "tenant") for name in ("first", "failed", "last")])
        session.connection().exec_driver_sql(
            """CREATE TRIGGER reject_index BEFORE UPDATE OF index_struct ON datasets
            WHEN NEW.id = 'failed' BEGIN SELECT RAISE(ABORT, 'write rejected'); END"""
        )
    repo.save_vector_index(DatasetRef("tenant", "first"), "first-index")
    rollbacks: list[object] = []
    event.listen(sqlite_engine, "rollback", rollbacks.append)
    with pytest.raises(IntegrityError, match="write rejected"):
        repo.save_vector_index(DatasetRef("tenant", "failed"), "failed-index")
    assert len(rollbacks) == 1
    with pytest.raises(DatasetNotFoundError):
        repo.save_vector_index(DatasetRef("foreign", "first"), "wrong-index")
    repo.save_vector_index(DatasetRef("tenant", "last"), "last-index")

    with sqlite_session_factory() as session:
        assert {d.id: d.index_struct for d in session.scalars(select(Dataset))} == {
            "first": "first-index",
            "failed": None,
            "last": "last-index",
        }


def test_migration_page_error_propagates(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.connection().exec_driver_sql("ALTER TABLE datasets RENAME TO unavailable_datasets")
    with pytest.raises(OperationalError, match="no such table"):
        _repository(sqlite_session_factory).vector_migration_page(1)


def test_rbac_maintainer_lookup_requires_owning_workspace(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset", "workspace"))

    repository = _repository(sqlite_session_factory)
    assert repository.get_maintainer_id("workspace", "dataset") == "account-1"
    assert repository.get_maintainer_id("other-workspace", "dataset") is None
    assert repository.get_maintainer_id("workspace", "missing") is None


def test_estimate_record_and_access_snapshot_are_separate_and_tenant_scoped(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1", permission="partial_members"))
        session.add(DatasetPermission(tenant_id="workspace-1", dataset_id="dataset-1", account_id="account-2"))

    repository = _repository(sqlite_session_factory)
    estimate_record = repository.get_estimate_record(DatasetRef("workspace-1", "dataset-1"))
    snapshot = repository.get_access_snapshot(workspace_id="workspace-1", dataset_id="dataset-1", actor_id="account-2")

    assert estimate_record is not None
    assert estimate_record.workspace_id == "workspace-1"
    assert estimate_record.indexing_technique == "economy"
    assert snapshot is not None
    assert snapshot.dataset.workspace_id == "workspace-1"
    assert snapshot.dataset.permission == "partial_members"
    assert snapshot.actor_has_partial_access is True
    assert repository.is_notion_dataset(DatasetRef("workspace-1", "dataset-1")) is True
    assert repository.is_notion_dataset(DatasetRef("workspace-2", "dataset-1")) is False
    assert repository.get_estimate_record(DatasetRef("workspace-2", "dataset-1")) is None
    assert (
        repository.get_access_snapshot(workspace_id="workspace-2", dataset_id="dataset-1", actor_id="account-2") is None
    )


def test_access_snapshot_ignores_revoked_permissions(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1", permission="partial_members"))
        session.add_all(
            [
                DatasetPermission(
                    tenant_id="workspace-1",
                    dataset_id="dataset-1",
                    account_id="granted-account",
                    has_permission=True,
                ),
                DatasetPermission(
                    tenant_id="workspace-1",
                    dataset_id="dataset-1",
                    account_id="revoked-account",
                    has_permission=False,
                ),
            ]
        )

    snapshot = _repository(sqlite_session_factory).get_access_snapshot(
        workspace_id="workspace-1", dataset_id="dataset-1", actor_id="revoked-account"
    )
    assert snapshot is not None
    assert snapshot.actor_has_partial_access is False


def test_notion_dataset_query_rejects_other_source_types(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1", data_source_type="upload_file"))

    assert _repository(sqlite_session_factory).is_notion_dataset(DatasetRef("workspace-1", "dataset-1")) is False


def test_document_creation_defaults_use_legacy_document_form(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(
            Document(
                id="document-1",
                tenant_id="workspace-1",
                dataset_id="dataset-1",
                position=1,
                data_source_type=DataSourceType.UPLOAD_FILE,
                batch="batch-1",
                name="source.txt",
                created_from=DocumentCreatedFrom.API,
                created_by="account-1",
                doc_form=IndexStructureType.PARENT_CHILD_INDEX,
            )
        )

    defaults = _repository(sqlite_session_factory).get_document_creation_defaults(
        DatasetRef("workspace-1", "dataset-1")
    )

    assert defaults is not None
    assert defaults.doc_form == "hierarchical_model"


def test_rag_pipeline_dataset_creation_revalidates_image_icon_upload(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    mutation = RagPipelineDatasetCreateMutation(
        tenant_id="workspace-1",
        actor_id="account-1",
        name="Pipeline Dataset",
        description="",
        permission="only_me",
        icon_info={"icon_type": "image", "icon": "removed-upload"},
    )

    with pytest.raises(UploadFileReferenceNotFoundError):
        _repository(sqlite_session_factory).create_rag_pipeline_dataset(mutation)

    with sqlite_session_factory() as session:
        assert session.scalar(select(Dataset)) is None


def test_child_write_helpers_require_a_tenant_owned_dataset(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))

    with sqlite_session_factory.begin() as session:
        assert (
            stage_dataset_queries(
                session,
                tenant_id="workspace-2",
                dataset_ids=["dataset-1", "missing"],
                content="query",
                source=DatasetQuerySource.APP,
                source_app_id="app-1",
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="account-1",
            )
            == 0
        )
        sync_app_dataset_joins(
            session,
            tenant_id="workspace-2",
            app_id="app-1",
            dataset_ids={"dataset-1", "missing"},
        )

    with sqlite_session_factory() as session:
        assert session.scalar(select(DatasetQuery)) is None
        assert session.scalar(select(AppDatasetJoin)) is None


def test_child_write_helpers_stage_valid_parents_in_stable_dataset_order(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-b", "workspace"), _dataset("dataset-a", "workspace")])

    with sqlite_session_factory.begin() as session:
        assert (
            stage_dataset_queries(
                session,
                tenant_id="workspace",
                dataset_ids=["dataset-b", "dataset-a", "dataset-b"],
                content="query",
                source=DatasetQuerySource.APP,
                source_app_id="app",
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by="account",
            )
            == 2
        )
        sync_app_dataset_joins(
            session,
            tenant_id="workspace",
            app_id="app",
            dataset_ids={"dataset-b", "dataset-a"},
        )

    with sqlite_session_factory() as session:
        assert list(session.scalars(select(DatasetQuery.dataset_id).order_by(DatasetQuery.dataset_id))) == [
            "dataset-a",
            "dataset-b",
        ]
        assert list(session.scalars(select(AppDatasetJoin.dataset_id).order_by(AppDatasetJoin.dataset_id))) == [
            "dataset-a",
            "dataset-b",
        ]
