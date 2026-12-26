import json
from dataclasses import replace
from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import Engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

import tasks.clean_document_task as clean_document_task_module
from core.rag.index_processor.constant.index_type import IndexStructureType
from domain.website_crawl.job_ref import StoredWebsiteSource
from domain.website_crawl.provider import WebsiteCrawlProvider
from enums.account import TenantAccountRole
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from models.account import TenantAccountJoin
from models.dataset import Dataset, DatasetProcessRule, Document
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, ProcessRuleMode
from models.model import UploadFile
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository, save_prepared_documents
from services.knowledge.documents.contracts import (
    DocumentBatchCleanupJob,
    DocumentCleanupJob,
    DocumentSourceFileNotFoundError,
    DocumentWriteConfig,
    DocumentWriteNotionPage,
    DocumentWriteNotionSource,
    DocumentWriteProcessRule,
    DocumentWriteSource,
)
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.errors import DocumentIsDeletedPausedError, DocumentIsPausedError
from tests.helpers.unit.model_factories import make_account, make_tenant, make_upload_file
from tests.helpers.unit.second_precision_datetimes import second_precision_datetimes


def _dataset(dataset_id: str, workspace_id: str) -> Dataset:
    return Dataset(
        id=dataset_id,
        tenant_id=workspace_id,
        name=f"Dataset {dataset_id}",
        description="",
        provider="vendor",
        created_by="account-1",
        maintainer="account-1",
        data_source_type="notion_import",
        indexing_technique="economy",
    )


def _document(
    document_id: str,
    *,
    workspace_id: str = "workspace-1",
    dataset_id: str = "dataset-1",
    source_type: DataSourceType = DataSourceType.NOTION_IMPORT,
    enabled: bool = True,
    archived: bool = False,
    status: IndexingStatus = IndexingStatus.COMPLETED,
    batch: str = "batch-1",
    doc_metadata: dict[str, object] | None = None,
    pending_file_ids: tuple[str, ...] = (),
) -> Document:
    source_info: dict[str, object] = (
        {"notion_page_id": f"page-{document_id}"}
        if source_type == DataSourceType.NOTION_IMPORT
        else {"upload_file_id": f"file-{document_id}"}
    )
    if pending_file_ids:
        source_info["_pending_upload_cleanup_ids"] = list(pending_file_ids)
    row = Document(
        id=document_id,
        tenant_id=workspace_id,
        dataset_id=dataset_id,
        position=1,
        data_source_type=source_type,
        data_source_info=json.dumps(source_info),
        batch=batch,
        name=f"Document {document_id}",
        created_from=DocumentCreatedFrom.API,
        created_by="account-1",
        indexing_status=status,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
        word_count=1,
        enabled=enabled,
        archived=archived,
        is_paused=False,
        doc_metadata=doc_metadata,
    )
    row.created_at = datetime(2026, 1, 1)
    row.updated_at = datetime(2026, 1, 1)
    return row


def _upload_file(*, key: str) -> UploadFile:
    return UploadFile(
        tenant_id="workspace-1",
        storage_type=StorageType.LOCAL,
        key=key,
        name=f"{key}.png",
        size=10,
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        created_at=datetime(2026, 1, 1),
        used=False,
    )


def test_retry_accepts_and_reenables_disabled_error_document(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document("failed", status=IndexingStatus.ERROR, enabled=False),
            ]
        )
        failed = session.get_one(Document, "failed")
        failed.disabled_at = datetime(2026, 1, 2)
        failed.disabled_by = "account-1"

    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    batch = repository.retry_documents(
        DatasetRef("workspace-1", "dataset-1"),
        ["failed"],
        actor_id="account-1",
    )

    assert batch is not None
    assert batch.document_ids == ("failed",)
    with sqlite_session_factory() as session:
        failed = session.get_one(Document, "failed")
        assert failed.indexing_status == IndexingStatus.WAITING
        assert failed.enabled is True
        assert failed.disabled_at is None
        assert failed.disabled_by is None


def test_retry_dispatch_failure_compensates_with_second_precision_storage(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), _document("failed", status=IndexingStatus.ERROR)])

    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    dataset_ref = DatasetRef("workspace-1", "dataset-1")
    with (
        second_precision_datetimes(sqlite_engine),
        patch(
            "repositories.knowledge.document_repository.naive_utc_now",
            return_value=datetime(2026, 10, 29, 12, 30, 45, 654321),
        ),
    ):
        batch = repository.retry_documents(dataset_ref, ["failed"], actor_id="account-1")
        assert batch is not None
        repository.fail_retry_dispatch(dataset_ref, batch)

    with sqlite_session_factory() as session:
        failed = session.get_one(Document, "failed")
        assert failed.processing_started_at == batch.started_at
        assert failed.indexing_status == IndexingStatus.ERROR
        assert failed.error == "Document retry could not be queued."


def test_retry_dispatch_failure_compensates_only_the_same_generation(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document("failed", status=IndexingStatus.ERROR),
                _document("newer", status=IndexingStatus.ERROR),
            ]
        )

    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    dataset_ref = DatasetRef("workspace-1", "dataset-1")
    retry_generation = datetime(2026, 10, 29, 12, 30, 45, 123456)
    with patch("repositories.knowledge.document_repository.naive_utc_now", return_value=retry_generation):
        batch = repository.retry_documents(dataset_ref, ["failed", "newer"], actor_id="account-1")
    assert batch is not None
    assert batch.document_ids == ("failed", "newer")
    # The generation token is second-precision so it equals the stored column on every backend.
    assert batch.started_at == retry_generation.replace(microsecond=0)

    newer_generation = datetime(2026, 10, 29, 12, 30, 46)
    with sqlite_session_factory.begin() as session:
        newer = session.get_one(Document, "newer")
        newer.processing_started_at = newer_generation

    repository.fail_retry_dispatch(dataset_ref, batch)

    with sqlite_session_factory() as session:
        failed = session.get_one(Document, "failed")
        assert failed.indexing_status == IndexingStatus.ERROR
        assert failed.processing_started_at == batch.started_at
        assert failed.error == "Document retry could not be queued."
        assert failed.stopped_at is not None
        newer = session.get_one(Document, "newer")
        assert newer.indexing_status == IndexingStatus.WAITING
        assert newer.processing_started_at == newer_generation
        assert newer.error is None


def test_status_dispatch_failure_rolls_back_only_the_matching_committed_transition(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    disabled_at = datetime(2026, 1, 2)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document("published", enabled=False),
                _document("failed", enabled=False),
            ]
        )
        for document_id in ("published", "failed"):
            document = session.get_one(Document, document_id)
            document.disabled_at = disabled_at
            document.disabled_by = "account-1"

    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1")
    mutation = repository.change_status(
        ref,
        ("published", "failed"),
        action="enable",
        actor_id="account-1",
    )
    failed_rollback = tuple(rollback for rollback in mutation.rollbacks if rollback.document_id == "failed")

    assert repository.rollback_status_change(ref, failed_rollback) == ("failed",)
    with sqlite_session_factory() as session:
        published = session.get_one(Document, "published")
        failed = session.get_one(Document, "failed")
        assert published.enabled is True
        assert published.disabled_at is None
        assert failed.enabled is False
        assert failed.disabled_at == disabled_at
        assert failed.disabled_by == "account-1"

    retry = repository.change_status(
        ref,
        ("published", "failed"),
        action="enable",
        actor_id="account-1",
    )
    assert retry.indexing_document_ids == ("failed",)


def test_status_dispatch_compensation_does_not_overwrite_a_newer_state(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), _document("document-1", enabled=False)])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1")
    mutation = repository.change_status(ref, ("document-1",), action="enable", actor_id="account-1")

    with sqlite_session_factory.begin() as session:
        document = session.get_one(Document, "document-1")
        document.archived = True
        document.updated_at = datetime(2026, 1, 3)

    assert repository.rollback_status_change(ref, mutation.rollbacks) == ()
    with sqlite_session_factory() as session:
        document = session.get_one(Document, "document-1")
        assert document.enabled is True
        assert document.archived is True


@pytest.mark.parametrize("archived", [False, True])
def test_delete_returns_batch_cleanup_job_with_document_removal(
    sqlite_session_factory: sessionmaker[Session],
    archived: bool,
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document(
                    "document-1",
                    source_type=DataSourceType.UPLOAD_FILE,
                    archived=archived,
                    pending_file_ids=("old-image",),
                ),
            ]
        )

    cleanup = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).delete_document(
        DatasetRef("workspace-1", "dataset-1").document("document-1")
    )

    with sqlite_session_factory() as session:
        assert session.get(Document, "document-1") is None
    assert cleanup == DocumentBatchCleanupJob(
        document_ids=("document-1",),
        dataset_id="dataset-1",
        doc_form="text_model",
        file_ids=("old-image", "file-document-1"),
    )


def test_batch_delete_allows_archived_documents(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document(
                    "archived",
                    source_type=DataSourceType.UPLOAD_FILE,
                    archived=True,
                    pending_file_ids=("old-image",),
                ),
            ]
        )

    cleanup = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).delete_documents(
        DatasetRef("workspace-1", "dataset-1"),
        ["archived"],
    )

    with sqlite_session_factory() as session:
        assert session.get(Document, "archived") is None
    assert cleanup == DocumentBatchCleanupJob(
        document_ids=("archived",),
        dataset_id="dataset-1",
        doc_form="text_model",
        file_ids=("old-image", "file-archived"),
    )


def test_notion_selection_stages_removed_document_and_complete_cleanup_job(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    tenant = make_tenant(tenant_id="workspace-1")
    account = make_account(account_id="account-1", tenant=tenant)
    process_rule = DatasetProcessRule(
        dataset_id="dataset-1",
        mode=ProcessRuleMode.AUTOMATIC,
        rules=json.dumps(DatasetProcessRule.AUTOMATIC_RULES),
        created_by=account.id,
    )
    kept = _document("kept")
    removed = _document("removed", pending_file_ids=("pending-image",))
    config = DocumentWriteConfig(
        original_document_id=None,
        duplicate=False,
        indexing_technique="economy",
        data_source=DocumentWriteSource(
            data_source_type="notion_import",
            notion_sources=(
                DocumentWriteNotionSource(
                    credential_id="credential-1",
                    workspace_id="notion-workspace-1",
                    pages=(
                        DocumentWriteNotionPage(
                            page_id="page-kept",
                            page_name="Kept",
                            page_icon=None,
                            type="page",
                        ),
                    ),
                ),
            ),
        ),
        process_rule=None,
        retrieval_model=None,
        summary_index_setting=None,
        doc_form="text_model",
        doc_language="English",
        embedding_model=None,
        embedding_model_provider=None,
        name=None,
        is_multimodal=False,
    )

    with sqlite_session_factory.begin() as session:
        dataset = _dataset("dataset-1", "workspace-1")
        session.add_all([tenant, dataset, process_rule, kept, removed])
        session.flush()

        documents, _batch, jobs = save_prepared_documents(
            dataset,
            config,
            account,
            dataset_process_rule=process_rule,
            session=session,
        )

        assert [document.id for document in documents] == ["kept"]
        assert jobs.removed_notion_cleanup == DocumentBatchCleanupJob(
            document_ids=("removed",),
            dataset_id="dataset-1",
            doc_form="text_model",
            file_ids=("pending-image",),
        )

    with sqlite_session_factory() as session:
        assert session.get(Document, "kept") is not None
        assert session.get(Document, "removed") is None

    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, "dataset-1")
        persisted_rule = session.get_one(DatasetProcessRule, process_rule.id)
        documents, _batch, repeated_jobs = save_prepared_documents(
            dataset,
            config,
            account,
            dataset_process_rule=persisted_rule,
            session=session,
        )

        assert [document.id for document in documents] == ["kept"]
        assert repeated_jobs.created == ()
        assert repeated_jobs.removed_notion_cleanup is None


def test_single_delete_without_pending_cleanup_keeps_document_task_contract(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document("document-1", source_type=DataSourceType.UPLOAD_FILE),
            ]
        )

    cleanup = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).delete_document(
        DatasetRef("workspace-1", "dataset-1").document("document-1")
    )

    with sqlite_session_factory() as session:
        assert session.get(Document, "document-1") is None
    assert cleanup == DocumentCleanupJob(
        document_id="document-1",
        dataset_id="dataset-1",
        doc_form="text_model",
        file_id="file-document-1",
    )


def test_delete_commit_failure_preserves_document(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), _document("document-1")])

    def fail_commit(_session: Session) -> None:
        raise RuntimeError("commit failed")

    event.listen(sqlite_session_factory.class_, "before_commit", fail_commit, once=True)
    with pytest.raises(RuntimeError, match="commit failed"):
        SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).delete_document(
            DatasetRef("workspace-1", "dataset-1").document("document-1")
        )

    with sqlite_session_factory() as session:
        assert session.get(Document, "document-1") is not None


def test_cleanup_job_retains_pending_file_for_task_retry(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old_image = _upload_file(key="old-indexing-image")
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document("document-1", pending_file_ids=(old_image.id,)),
                old_image,
            ]
        )

    cleanup = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).delete_document(
        DatasetRef("workspace-1", "dataset-1").document("document-1")
    )
    assert isinstance(cleanup, DocumentBatchCleanupJob)
    assert cleanup.file_ids == (old_image.id,)

    def fail_commit(session: Session) -> None:
        if not session.in_nested_transaction():
            raise RuntimeError("commit failed")

    deleted_keys: list[str] = []
    monkeypatch.setattr(clean_document_task_module.storage, "delete", deleted_keys.append)
    event.listen(sqlite_session_factory.class_, "before_commit", fail_commit)
    try:
        with pytest.raises(RuntimeError, match="commit failed"):
            clean_document_task_module._delete_document_rows_and_unreferenced_files(
                tenant_id="workspace-1",
                dataset_id="dataset-1",
                document_ids=("document-1",),
                file_ids=(old_image.id,),
            )
    finally:
        event.remove(sqlite_session_factory.class_, "before_commit", fail_commit)

    with sqlite_session_factory() as session:
        assert session.get(UploadFile, old_image.id) is not None
    assert cleanup.file_ids == (old_image.id,)
    assert deleted_keys == []

    clean_document_task_module._delete_document_rows_and_unreferenced_files(
        tenant_id="workspace-1",
        dataset_id="dataset-1",
        document_ids=("document-1",),
        file_ids=(old_image.id,),
    )

    with sqlite_session_factory() as session:
        assert session.get(UploadFile, old_image.id) is None
    assert deleted_keys == [old_image.key]


def test_document_queries_enforce_the_complete_owner_chain(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _dataset("dataset-2", "workspace-2"),
                _document("document-1"),
                _document("document-2", workspace_id="workspace-2", dataset_id="dataset-2"),
            ]
        )

    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    document_ref = DatasetRef("workspace-1", "dataset-1").document("document-1")

    record = repository.get_estimate_document(document_ref)

    assert record is not None
    assert record.workspace_id == "workspace-1"
    assert record.data_source_info == {"notion_page_id": "page-document-1"}
    assert repository.get_estimate_document(DatasetRef("workspace-2", "dataset-1").document("document-1")) is None


def test_retrieval_document_batches_validate_owners_and_current_state(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document_ids = ["owned", "foreign", "broken-chain", "wrong-document-tenant", "disabled", "archived", "pending"]
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _dataset("dataset-2", "workspace-2"),
                _document("owned"),
                _document("foreign", workspace_id="workspace-2", dataset_id="dataset-2"),
                _document("broken-chain", dataset_id="dataset-2"),
                _document("wrong-document-tenant", workspace_id="workspace-2"),
                _document("disabled", enabled=False),
                _document("archived", archived=True),
                _document("pending", status=IndexingStatus.INDEXING),
            ]
        )
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1")

    documents = repository.get_retrieval_documents(ref, document_ids)

    assert set(documents) == {"owned"}
    assert documents["owned"].values["name"] == "Document owned"
    assert repository.get_hit_testing_document_filter(ref, {"conditions": None}) == ["owned"]
    assert repository.get_retrieval_documents(DatasetRef("workspace-2", "dataset-1"), document_ids) == {}
    assert repository.get_retrieval_documents(ref, []) == {}


def test_metadata_empty_filters_use_extracted_scalar_null_semantics(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    metadata_by_document: dict[str, dict[str, object]] = {
        "missing": {},
        "json-null": {"topic": None},
        "text": {"topic": "value"},
        "zero": {"topic": 0},
        "false": {"topic": False},
        "empty-string": {"topic": ""},
    }
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add_all(
            [_document(document_id, doc_metadata=metadata) for document_id, metadata in metadata_by_document.items()]
        )
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1")

    def matching(operator: str) -> set[str]:
        return set(
            repository.get_hit_testing_document_filter(
                ref,
                {
                    "logical_operator": "and",
                    "conditions": [{"name": "topic", "comparison_operator": operator, "value": None}],
                },
            )
        )

    assert matching("empty") == {"missing", "json-null"}
    assert matching("not empty") == {"text", "zero", "false", "empty-string"}


def test_document_store_owns_sessions_and_scopes_writes(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(_document("document-1"))

    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    assert repository.exists(workspace_id="workspace-1", dataset_id="dataset-1", document_id="document-1")
    assert not repository.exists(workspace_id="workspace-2", dataset_id="dataset-1", document_id="document-1")
    repository.mark_failed(
        workspace_id="workspace-2",
        dataset_id="dataset-1",
        document_id="document-1",
        error="foreign",
    )
    with sqlite_session_factory() as session:
        document = session.get(Document, "document-1")
        assert document is not None
        assert document.indexing_status == IndexingStatus.COMPLETED


def test_active_notion_sync_excludes_archived_while_binding_includes_it(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add_all(
            [
                _document("notion"),
                _document("upload", source_type=DataSourceType.UPLOAD_FILE),
                _document("disabled", enabled=False),
                _document("archived", archived=True),
            ]
        )

    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    dataset_ref = DatasetRef("workspace-1", "dataset-1")

    assert repository.list_active_notion_refs(dataset_ref) == (dataset_ref.document("notion"),)
    assert repository.list_bound_notion_page_ids(dataset_ref) == frozenset({"page-notion", "page-archived"})


def test_document_records_normalize_invalid_mapping_data_and_ignore_invalid_notion_page_ids(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    invalid_json = _document("invalid-json")
    invalid_json.data_source_info = "{invalid"
    missing_info = _document("missing-info")
    missing_info.data_source_info = None
    invalid_page_id = _document("invalid-page-id")
    invalid_page_id.data_source_info = json.dumps({"notion_page_id": 42})
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add_all([invalid_json, missing_info, invalid_page_id])

    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    dataset_ref = DatasetRef("workspace-1", "dataset-1")

    invalid_record = repository.get_estimate_document(dataset_ref.document("invalid-json"))
    missing_record = repository.get_estimate_document(dataset_ref.document("missing-info"))
    assert invalid_record is not None
    assert invalid_record.data_source_info == {}
    assert missing_record is not None
    assert missing_record.data_source_info is None
    assert repository.list_bound_notion_page_ids(dataset_ref) == frozenset()


def test_batch_query_is_scoped_and_keeps_explicit_state_semantics(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _dataset("dataset-2", "workspace-1"),
                _dataset("dataset-3", "workspace-2"),
            ]
        )
        session.add_all(
            [
                _document("available"),
                _document("waiting", status=IndexingStatus.WAITING),
                _document("disabled", enabled=False),
                _document("archived", archived=True),
                _document("other-batch", batch="batch-2"),
                _document("other-dataset", dataset_id="dataset-2"),
                _document("other-workspace", workspace_id="workspace-2", dataset_id="dataset-3"),
            ]
        )

    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    dataset_ref = DatasetRef("workspace-1", "dataset-1")

    assert {record.id for record in repository.list_estimate_documents_by_batch(dataset_ref, "batch-1")} == {
        "available",
        "waiting",
        "disabled",
        "archived",
    }


@pytest.mark.parametrize(
    ("tenant", "dataset", "document"),
    [
        ("wrong", "dataset-1", "document-1"),
        ("workspace-1", "wrong", "document-1"),
        ("workspace-1", "dataset-1", "wrong"),
    ],
)
def test_indexing_state_writes_reject_wrong_owner_chain(
    sqlite_session_factory: sessionmaker[Session], tenant: str, dataset: str, document: str
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), _document("document-1")])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef(tenant, dataset).document(document)
    for operation in [
        lambda: repository.get_indexing_document(ref),
        lambda: repository.mark_splitting(ref),
        lambda: repository.complete_indexing(ref, tokens=9, latency=1),
    ]:
        with pytest.raises(DocumentIsDeletedPausedError):
            operation()
    repository.fail_indexing(ref, "wrong owner")
    with sqlite_session_factory() as session:
        persisted_document = session.get(Document, "document-1")
        assert persisted_document is not None
        assert persisted_document.error is None


def test_indexing_load_validates_dataset_owner_and_process_rule(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        document = _document("document-1")
        document.dataset_process_rule_id = "other-rule"
        rule = DatasetProcessRule(
            dataset_id="dataset-2", mode=ProcessRuleMode.AUTOMATIC, rules="{}", created_by="account-1"
        )
        rule.id = "other-rule"
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _dataset("dataset-2", "workspace-2"),
                document,
                rule,
            ]
        )
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    assert repository.get_indexing_document(ref).processing_rule == {}
    with sqlite_session_factory.begin() as session:
        persisted_dataset = session.get(Dataset, "dataset-1")
        assert persisted_dataset is not None
        persisted_dataset.tenant_id = "workspace-2"
    with pytest.raises(DocumentIsDeletedPausedError):
        repository.get_indexing_document(ref)


def test_notion_source_version_is_staged_and_published_only_on_completion(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document = _document("document-1", status=IndexingStatus.PARSING)
    document.data_source_info = json.dumps(
        {
            "notion_page_id": "page-document-1",
            "last_edited_time": "2026-01-01T00:00:00Z",
        }
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")

    SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).mark_splitting(
        ref,
        source_version="2026-02-01T00:00:00Z",
    )

    with sqlite_session_factory() as session:
        staged = session.get(Document, document.id)
        assert staged is not None
        assert staged.data_source_info_dict["last_edited_time"] == "2026-01-01T00:00:00Z"
        assert staged.data_source_info_dict["pending_last_edited_time"] == "2026-02-01T00:00:00Z"
        assert staged.indexing_status == IndexingStatus.SPLITTING

    # Recovery may run in a different process; completion must read the persisted pending version.
    SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory).complete_indexing(ref, tokens=37, latency=2)

    with sqlite_session_factory() as session:
        completed = session.get(Document, document.id)
        assert completed is not None
        assert completed.data_source_info_dict["last_edited_time"] == "2026-02-01T00:00:00Z"
        assert "pending_last_edited_time" not in completed.data_source_info_dict
        assert (completed.indexing_status, completed.tokens, completed.indexing_latency) == (
            IndexingStatus.COMPLETED,
            37,
            2,
        )


def test_failed_notion_indexing_discards_pending_source_version(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document = _document("document-1", status=IndexingStatus.PARSING)
    document.data_source_info = json.dumps(
        {
            "notion_page_id": "page-document-1",
            "last_edited_time": "2026-01-01T00:00:00Z",
        }
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    repository.mark_splitting(ref, source_version="2026-02-01T00:00:00Z")

    repository.fail_indexing(ref, "provider unavailable")

    with sqlite_session_factory() as session:
        failed = session.get(Document, document.id)
        assert failed is not None
        assert failed.data_source_info_dict["last_edited_time"] == "2026-01-01T00:00:00Z"
        assert "pending_last_edited_time" not in failed.data_source_info_dict
        assert failed.indexing_status == IndexingStatus.ERROR


@pytest.mark.parametrize("status", [IndexingStatus.PARSING, IndexingStatus.INDEXING])
def test_stale_unchanged_notion_sync_does_not_overwrite_active_indexing(
    sqlite_session_factory: sessionmaker[Session],
    status: IndexingStatus,
) -> None:
    document = _document("document-1", status=status)
    document.data_source_info = json.dumps({"last_edited_time": "2026-01-01T00:00:00Z"})
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")

    outcome = repository.complete_unchanged_notion_sync(
        ref,
        expected_source_info={"last_edited_time": "2026-01-01T00:00:00Z"},
    )

    assert outcome == "stale"
    with sqlite_session_factory() as session:
        persisted = session.get_one(Document, document.id)
        assert persisted.indexing_status == status
        assert persisted.completed_at is None


def test_stale_unchanged_notion_sync_cannot_complete_a_replaced_source_with_the_same_version(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document = _document("document-1", status=IndexingStatus.WAITING)
    document.data_source_info = json.dumps(
        {
            "notion_workspace_id": "workspace-1",
            "notion_page_id": "replacement-page",
            "type": "page",
            "credential_id": "credential-1",
            "last_edited_time": "2026-01-01T00:00:00Z",
        }
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")

    outcome = repository.complete_unchanged_notion_sync(
        ref,
        expected_source_info={
            "notion_workspace_id": "workspace-1",
            "notion_page_id": "original-page",
            "type": "page",
            "credential_id": "credential-1",
            "last_edited_time": "2026-01-01T00:00:00Z",
        },
    )

    assert outcome == "stale"
    with sqlite_session_factory() as session:
        persisted = session.get_one(Document, document.id)
        assert persisted.indexing_status == IndexingStatus.WAITING
        assert persisted.completed_at is None


def test_unchanged_first_notion_index_requires_real_indexing(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document = _document("document-1", status=IndexingStatus.WAITING)
    document.data_source_info = json.dumps({"last_edited_time": "2026-01-01T00:00:00Z"})
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")

    outcome = repository.complete_unchanged_notion_sync(
        ref,
        expected_source_info={"last_edited_time": "2026-01-01T00:00:00Z"},
    )

    assert outcome == "requires_indexing"
    with sqlite_session_factory() as session:
        persisted = session.get_one(Document, document.id)
        assert persisted.indexing_status == IndexingStatus.WAITING
        assert persisted.completed_at is None


def test_unchanged_notion_sync_restores_a_previously_completed_document(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document = _document("document-1", status=IndexingStatus.COMPLETED)
    document.completed_at = datetime(2026, 1, 1)
    document.data_source_info = json.dumps({"last_edited_time": "2026-01-01T00:00:00Z"})
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    repository.sync_notion(ref)
    with sqlite_session_factory() as session:
        expected_source_info = session.get_one(Document, document.id).data_source_info_dict

    outcome = repository.complete_unchanged_notion_sync(
        ref,
        expected_source_info=expected_source_info,
    )

    assert outcome == "completed"
    with sqlite_session_factory() as session:
        persisted = session.get_one(Document, document.id)
        assert persisted.indexing_status == IndexingStatus.COMPLETED
        assert persisted.data_source_info_dict == {"last_edited_time": "2026-01-01T00:00:00Z"}


@pytest.mark.parametrize(
    ("completed_at", "expected_outcome", "expected_status"),
    [
        (datetime(2026, 1, 1), "restored", IndexingStatus.COMPLETED),
        (None, "failed", IndexingStatus.ERROR),
    ],
)
def test_notion_preflight_failure_resolves_only_the_matching_waiting_attempt(
    sqlite_session_factory: sessionmaker[Session],
    completed_at: datetime | None,
    expected_outcome: str,
    expected_status: IndexingStatus,
) -> None:
    status = IndexingStatus.COMPLETED if completed_at is not None else IndexingStatus.WAITING
    document = _document("document-1", status=status)
    document.completed_at = completed_at
    document.data_source_info = json.dumps({"last_edited_time": "2026-01-01T00:00:00Z"})
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    repository.sync_notion(ref)
    if completed_at is not None:
        # Duplicate dispatch admission must preserve the same healthy waiting
        # attempt rather than erase its recovery marker.
        repository.sync_notion(ref)
    with sqlite_session_factory() as session:
        expected_source_info = session.get_one(Document, document.id).data_source_info_dict

    outcome = repository.resolve_notion_sync_preflight_failure(
        ref,
        expected_source_info=expected_source_info,
        error="Notion preflight failed.",
    )

    assert outcome == expected_outcome
    with sqlite_session_factory() as session:
        persisted = session.get_one(Document, document.id)
        assert persisted.indexing_status == expected_status
        assert persisted.completed_at == completed_at
        assert persisted.error == (None if completed_at is not None else "Notion preflight failed.")
        assert persisted.data_source_info_dict == {"last_edited_time": "2026-01-01T00:00:00Z"}


def test_notion_cleanup_boundary_discards_recovery_eligibility_before_destructive_work(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document = _document("document-1", status=IndexingStatus.COMPLETED)
    document.completed_at = datetime(2026, 1, 1)
    document.data_source_info = json.dumps({"last_edited_time": "2026-01-01T00:00:00Z"})
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    repository.sync_notion(ref)
    with sqlite_session_factory() as session:
        expected_source_info = session.get_one(Document, document.id).data_source_info_dict

    outcome = repository.begin_notion_sync_cleanup(ref, expected_source_info=expected_source_info)

    assert outcome == "cleaning"
    with sqlite_session_factory() as session:
        persisted = session.get_one(Document, document.id)
        assert persisted.indexing_status == IndexingStatus.CLEANING
        assert persisted.completed_at is None
        assert persisted.data_source_info_dict == {"last_edited_time": "2026-01-01T00:00:00Z"}


@pytest.mark.parametrize("stale_kind", ["source", "status"])
def test_notion_cleanup_boundary_does_not_overwrite_newer_state(
    sqlite_session_factory: sessionmaker[Session],
    stale_kind: str,
) -> None:
    document = _document("document-1", status=IndexingStatus.COMPLETED)
    document.completed_at = datetime(2026, 1, 1)
    document.data_source_info = json.dumps({"notion_page_id": "original-page"})
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    repository.sync_notion(ref)
    with sqlite_session_factory.begin() as session:
        persisted = session.get_one(Document, document.id)
        expected_source_info = persisted.data_source_info_dict
        if stale_kind == "source":
            source_info = persisted.data_source_info_dict
            source_info["notion_page_id"] = "replacement-page"
            persisted.data_source_info = json.dumps(source_info)
        else:
            persisted.indexing_status = IndexingStatus.PARSING

    outcome = repository.begin_notion_sync_cleanup(ref, expected_source_info=expected_source_info)

    assert outcome == "stale"
    with sqlite_session_factory() as session:
        persisted = session.get_one(Document, document.id)
        assert persisted.indexing_status == (
            IndexingStatus.PARSING if stale_kind == "status" else IndexingStatus.WAITING
        )
        assert persisted.completed_at == datetime(2026, 1, 1)
        assert persisted.data_source_info_dict["notion_page_id"] == (
            "replacement-page" if stale_kind == "source" else "original-page"
        )


def test_error_notion_sync_with_stale_completed_at_is_not_recoverable(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document = _document("document-1", status=IndexingStatus.ERROR)
    document.completed_at = datetime(2026, 1, 1)
    document.data_source_info = json.dumps({"last_edited_time": "2026-01-01T00:00:00Z"})
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")

    repository.sync_notion(ref)
    with sqlite_session_factory() as session:
        queued = session.get_one(Document, document.id)
        expected_source_info = queued.data_source_info_dict
        assert queued.indexing_status == IndexingStatus.WAITING
        assert queued.completed_at is None
        assert queued.data_source_info_dict == {"last_edited_time": "2026-01-01T00:00:00Z"}

    outcome = repository.resolve_notion_sync_preflight_failure(
        ref,
        expected_source_info=expected_source_info,
        error="Notion preflight failed.",
    )

    assert outcome == "failed"
    with sqlite_session_factory() as session:
        persisted = session.get_one(Document, document.id)
        assert persisted.indexing_status == IndexingStatus.ERROR
        assert persisted.completed_at is None
        assert persisted.error == "Notion preflight failed."


@pytest.mark.parametrize("stale_kind", ["source", "status"])
def test_notion_preflight_failure_does_not_overwrite_newer_state(
    sqlite_session_factory: sessionmaker[Session],
    stale_kind: str,
) -> None:
    status = IndexingStatus.PARSING if stale_kind == "status" else IndexingStatus.WAITING
    document = _document("document-1", status=status)
    document.completed_at = datetime(2026, 1, 1)
    source_page = "replacement-page" if stale_kind == "source" else "original-page"
    document.data_source_info = json.dumps({"notion_page_id": source_page})
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")

    outcome = repository.resolve_notion_sync_preflight_failure(
        ref,
        expected_source_info={"notion_page_id": "original-page"},
        error="Notion preflight failed.",
    )

    assert outcome == "stale"
    with sqlite_session_factory() as session:
        persisted = session.get_one(Document, document.id)
        assert persisted.indexing_status == status
        assert persisted.data_source_info_dict["notion_page_id"] == source_page
        assert persisted.error is None


def test_indexing_transitions_preserve_pause(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), _document("document-1", status=IndexingStatus.PARSING)])
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    repository.mark_splitting(ref, source_version="2026-02-01T00:00:00Z")
    with sqlite_session_factory.begin() as session:
        row = session.get(Document, "document-1")
        assert row is not None
        row.is_paused = True
    with pytest.raises(DocumentIsPausedError):
        repository.fail_indexing(ref, "late worker error")
    with sqlite_session_factory() as session:
        persisted_document = session.get(Document, "document-1")
        assert persisted_document is not None
        assert persisted_document.error is None
        assert persisted_document.data_source_info_dict["pending_last_edited_time"] == "2026-02-01T00:00:00Z"


_CREATION_TENANT_ID = "creation-tenant"
_CREATION_DATASET_ID = "creation-dataset"
_CREATION_ACTOR_ID = "creation-actor"
_CREATION_FILE_ID = "creation-file"


def _creation_config(*, file_ids: tuple[str, ...] = (_CREATION_FILE_ID,)) -> DocumentWriteConfig:
    return DocumentWriteConfig(
        original_document_id=None,
        duplicate=False,
        indexing_technique="economy",
        data_source=DocumentWriteSource("upload_file", file_ids=file_ids),
        process_rule=DocumentWriteProcessRule(ProcessRuleMode.AUTOMATIC, None),
        retrieval_model=None,
        summary_index_setting=None,
        doc_form="text_model",
        doc_language="English",
        embedding_model=None,
        embedding_model_provider=None,
        name=None,
        is_multimodal=False,
    )


@pytest.fixture
def creation_factory(sqlite_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=_CREATION_TENANT_ID, name="Tenant"),
                make_account(
                    account_id=_CREATION_ACTOR_ID,
                    name="Actor",
                    email="creation-actor@example.com",
                ),
                TenantAccountJoin(
                    tenant_id=_CREATION_TENANT_ID,
                    account_id=_CREATION_ACTOR_ID,
                    role=TenantAccountRole.OWNER,
                    current=True,
                ),
                Dataset(
                    id=_CREATION_DATASET_ID,
                    tenant_id=_CREATION_TENANT_ID,
                    name="Dataset",
                    created_by=_CREATION_ACTOR_ID,
                ),
            ]
        )
    return sqlite_session_factory


def _assert_no_creation_writes(session: Session) -> None:
    dataset = session.get_one(Dataset, _CREATION_DATASET_ID)
    assert dataset.data_source_type is None
    assert dataset.indexing_technique is None
    assert session.scalar(select(func.count()).select_from(DatasetProcessRule)) == 0
    assert session.scalar(select(func.count()).select_from(Document)) == 0


def test_empty_upload_file_id_is_rejected_before_creation(creation_factory: sessionmaker[Session]) -> None:
    repository = SQLAlchemyDocumentRepository(session_factory=creation_factory)

    with pytest.raises(DocumentSourceFileNotFoundError):
        repository.persist_creation(
            DatasetRef(_CREATION_TENANT_ID, _CREATION_DATASET_ID),
            _creation_config(file_ids=("",)),
            actor_id=_CREATION_ACTOR_ID,
            initialize=False,
            created_from=DocumentCreatedFrom.API,
            priority=False,
        )

    with creation_factory() as observer:
        _assert_no_creation_writes(observer)


def test_committed_upload_from_another_session_joins_atomic_creation(
    creation_factory: sessionmaker[Session],
) -> None:
    with creation_factory.begin() as uploader:
        uploader.add(
            make_upload_file(
                file_id=_CREATION_FILE_ID,
                tenant_id=_CREATION_TENANT_ID,
                name="guide.txt",
                created_by=_CREATION_ACTOR_ID,
            )
        )

    result, jobs = SQLAlchemyDocumentRepository(session_factory=creation_factory).persist_creation(
        DatasetRef(_CREATION_TENANT_ID, _CREATION_DATASET_ID),
        _creation_config(),
        actor_id=_CREATION_ACTOR_ID,
        initialize=False,
        created_from=DocumentCreatedFrom.API,
        priority=False,
    )

    assert result.batch
    assert [document.name for document in result.documents] == ["guide.txt"]
    assert len(jobs.created) == 1
    with creation_factory() as observer:
        dataset = observer.get_one(Dataset, _CREATION_DATASET_ID)
        assert dataset.data_source_type == "upload_file"
        assert dataset.indexing_technique == "economy"
        document = observer.scalar(select(Document).where(Document.dataset_id == _CREATION_DATASET_ID))
        assert document is not None
        assert document.id == jobs.created[0]
        assert document.data_source_info_dict == {"upload_file_id": _CREATION_FILE_ID}


@pytest.mark.parametrize(
    ("source", "expected_info"),
    [
        (None, {"notion_page_id": "page-existing"}),
        (DocumentWriteSource("upload_file", file_ids=(_CREATION_FILE_ID,)), {"upload_file_id": _CREATION_FILE_ID}),
    ],
    ids=["rename", "replace-upload"],
)
def test_api_update_of_existing_document_preserves_created_from(
    creation_factory: sessionmaker[Session], source: DocumentWriteSource | None, expected_info: dict[str, str]
) -> None:
    document = _document("existing", workspace_id=_CREATION_TENANT_ID, dataset_id=_CREATION_DATASET_ID)
    with creation_factory.begin() as session:
        session.add_all(
            [
                document,
                make_upload_file(
                    file_id=_CREATION_FILE_ID,
                    tenant_id=_CREATION_TENANT_ID,
                    name="updated.txt",
                    created_by=_CREATION_ACTOR_ID,
                ),
            ]
        )

    result, jobs = SQLAlchemyDocumentRepository(session_factory=creation_factory).persist_creation(
        DatasetRef(_CREATION_TENANT_ID, _CREATION_DATASET_ID),
        replace(_creation_config(), original_document_id="existing", data_source=source, name="Updated"),
        actor_id=_CREATION_ACTOR_ID,
        initialize=False,
        created_from=DocumentCreatedFrom.API,
        priority=False,
    )

    (updated,) = result.documents
    assert result.batch == "batch-1"
    assert updated.id == jobs.updated == "existing"
    assert updated.created_from == DocumentCreatedFrom.API
    with creation_factory() as observer:
        persisted = observer.get_one(Document, "existing")
        assert persisted.created_from == DocumentCreatedFrom.API
        assert persisted.name == "Updated"
        assert persisted.data_source_info_dict == expected_info


@pytest.mark.parametrize("file_tenant", [None, "other-tenant"])
def test_missing_or_foreign_upload_rolls_back_all_creation_writes(
    creation_factory: sessionmaker[Session],
    file_tenant: str | None,
) -> None:
    if file_tenant is not None:
        with creation_factory.begin() as uploader:
            uploader.add(
                make_upload_file(
                    file_id=_CREATION_FILE_ID,
                    tenant_id=file_tenant,
                    created_by=_CREATION_ACTOR_ID,
                )
            )

    with pytest.raises(DocumentSourceFileNotFoundError, match="One or more files not found"):
        SQLAlchemyDocumentRepository(session_factory=creation_factory).persist_creation(
            DatasetRef(_CREATION_TENANT_ID, _CREATION_DATASET_ID),
            _creation_config(),
            actor_id=_CREATION_ACTOR_ID,
            initialize=False,
            created_from=DocumentCreatedFrom.API,
            priority=False,
        )

    with creation_factory() as observer:
        _assert_no_creation_writes(observer)


def test_response_materialization_failure_rolls_back_the_creation_transaction(
    creation_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with creation_factory.begin() as uploader:
        uploader.add(
            make_upload_file(
                file_id=_CREATION_FILE_ID,
                tenant_id=_CREATION_TENANT_ID,
                created_by=_CREATION_ACTOR_ID,
            )
        )

    def fail_response(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise RuntimeError("response construction failed")

    monkeypatch.setattr("repositories.knowledge.document_repository._created_response", fail_response)

    with pytest.raises(RuntimeError, match="response construction failed"):
        SQLAlchemyDocumentRepository(session_factory=creation_factory).persist_creation(
            DatasetRef(_CREATION_TENANT_ID, _CREATION_DATASET_ID),
            _creation_config(),
            actor_id=_CREATION_ACTOR_ID,
            initialize=False,
            created_from=DocumentCreatedFrom.API,
            priority=False,
        )

    with creation_factory() as observer:
        _assert_no_creation_writes(observer)


_FIRECRAWL_INSTANCE = WebsiteCrawlProvider.FIRECRAWL.instance_id()


def _stored_source_document(
    document_id: str,
    source_info: str | None,
    *,
    workspace_id: str = "workspace-1",
    dataset_id: str = "dataset-1",
    source_type: DataSourceType = DataSourceType.WEBSITE_CRAWL,
) -> Document:
    row = _document(document_id, workspace_id=workspace_id, dataset_id=dataset_id, source_type=source_type)
    row.data_source_info = source_info
    return row


def _website_document(
    document_id: str,
    job_id: str,
    *,
    instance: str | None = _FIRECRAWL_INSTANCE,
    workspace_id: str = "workspace-1",
    dataset_id: str = "dataset-1",
) -> Document:
    info: dict[str, object] = {"provider": "firecrawl", "job_id": job_id, "url": "https://example.com"}
    if instance is not None:
        info["provider_instance_id"] = instance
    return _stored_source_document(document_id, json.dumps(info), workspace_id=workspace_id, dataset_id=dataset_id)


def _website_source(job_id: str, instance: str | None = _FIRECRAWL_INSTANCE) -> StoredWebsiteSource:
    return StoredWebsiteSource(provider=WebsiteCrawlProvider.FIRECRAWL, job_id=job_id, provider_instance_id=instance)


def _firecrawl_jobs(*job_ids: str) -> frozenset[tuple[WebsiteCrawlProvider, str]]:
    return frozenset((WebsiteCrawlProvider.FIRECRAWL, job_id) for job_id in job_ids)


def test_lists_one_datasets_website_sources(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _website_document("doc-1", "job-1"),
                _website_document("doc-2", "job-2", instance=None),
                _website_document("doc-3", "job-1"),
                _website_document("doc-4", "job-other-dataset", dataset_id="dataset-2"),
                _website_document("doc-5", "job-other-tenant", workspace_id="workspace-2"),
                _stored_source_document(
                    "doc-6",
                    json.dumps({"provider": "firecrawl", "job_id": "job-not-a-website"}),
                    source_type=DataSourceType.UPLOAD_FILE,
                ),
            ]
        )
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)

    sources = repository.list_dataset_website_sources("workspace-1", "dataset-1")

    assert sources == {_website_source("job-1"), _website_source("job-2", None)}


def test_lists_the_workspaces_references_to_the_given_jobs_only(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _website_document("doc-1", "job-1", dataset_id="dataset-1"),
                _website_document("doc-2", "job-1", dataset_id="dataset-2", instance=None),
                _website_document("doc-3", "job-2", dataset_id="dataset-2"),
                _website_document("doc-4", "job-3", dataset_id="dataset-3"),
                _website_document("doc-5", "job-1", dataset_id="dataset-2", workspace_id="workspace-2"),
                _stored_source_document(
                    "doc-6",
                    json.dumps({"provider": "watercrawl", "job_id": "job-1"}),
                    dataset_id="dataset-3",
                ),
            ]
        )
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)

    assert repository.list_website_sources_of_jobs("workspace-1", _firecrawl_jobs("job-1", "job-2")) == {
        _website_source("job-1"),
        _website_source("job-1", None),
        _website_source("job-2"),
    }
    assert repository.list_website_sources_of_jobs(
        "workspace-1", _firecrawl_jobs("job-1", "job-2"), excluding_dataset_id="dataset-2"
    ) == {_website_source("job-1")}
    assert repository.list_website_sources_of_jobs("workspace-1", frozenset()) == frozenset()


def test_skips_documents_whose_stored_source_names_no_job(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _website_document("doc-1", "job-1"),
                _stored_source_document("doc-2", None),
                _stored_source_document("doc-3", ""),
                _stored_source_document("doc-4", "{not json"),
                _stored_source_document("doc-5", json.dumps(["firecrawl", "job"])),
                _stored_source_document("doc-6", json.dumps({"provider": "notion", "job_id": "job"})),
                _stored_source_document("doc-7", json.dumps({"provider": "firecrawl"})),
                _stored_source_document("doc-8", json.dumps({"provider": "firecrawl", "job_id": 5})),
                _stored_source_document(
                    "doc-9",
                    json.dumps({"provider": "firecrawl", "job_id": "job", "provider_instance_id": "not-a-hash"}),
                ),
                _stored_source_document("doc-10", json.dumps({"provider": "firecrawl", "job_id": "a/b"})),
                _stored_source_document("doc-11", json.dumps({"provider": "firecrawl", "job_id": "a\\b"})),
                _stored_source_document("doc-12", json.dumps({"provider": "firecrawl", "job_id": "a\x00b"})),
            ]
        )
    repository = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)

    assert repository.list_dataset_website_sources("workspace-1", "dataset-1") == {_website_source("job-1")}
    assert repository.list_website_sources_of_jobs(
        "workspace-1", _firecrawl_jobs("job-1", "job", "a/b", "a\\b", "a\x00b")
    ) == {_website_source("job-1")}
