from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from unittest.mock import create_autospec, patch

import pytest
from sqlalchemy import delete, event, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker

from core.credit_usage import CreditUsageCreatedBy
from core.errors.error import LLMBadRequestError, ProviderTokenNotInitError
from core.model_context import get_credit_usage_metadata
from core.model_manager import ModelManager
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.index_processor.index_processor_base import SummaryIndexSettingDict
from core.rag.index_processor.processor.paragraph_index_processor import ParagraphIndexProcessor
from core.rag.models.document import ChildDocument
from core.rag.models.document import Document as IndexDocument
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage
from libs.helper import generate_text_hash
from libs.pagination import PaginatedResult
from machinery.context import RequestContext
from models.account import TenantAccountJoin, TenantAccountRole
from models.dataset import ChildChunk, Dataset, Document, DocumentSegment, SegmentAttachmentBinding
from models.enums import (
    DatasetRuntimeMode,
    DataSourceType,
    DocumentCreatedFrom,
    IndexingStatus,
    SegmentStatus,
    SummaryStatus,
)
from models.model import UploadFile
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.knowledge.segment_repository import SQLAlchemySegmentRepository
from repositories.knowledge.upload_file_repository import SQLAlchemyKnowledgeUploadRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.knowledge.dataset_access import DatasetAccessService
from services.knowledge.entities.resource_scope import DatasetRef, SegmentRef
from services.knowledge.entities.segments import ChildChunkUpdateArgs
from services.knowledge.segments.adapters import (
    CelerySegmentBatchImportDispatcher,
    ModelManagerSegmentGuard,
    RedisSegmentIndexingState,
    SegmentPresentationAdapter,
)
from services.knowledge.segments.application import (
    DatasetSegmentApplicationService,
    SegmentBatchImportDispatcher,
    SegmentDatasetNotFoundError,
    SegmentDocumentDisabledError,
    SegmentDocumentNotCompletedError,
    SegmentIndex,
    SegmentIndexingState,
    SegmentModelGuard,
    SegmentModelProviderError,
    SegmentPermissionDeniedError,
    SegmentStatusUpdateError,
    SegmentUploadFileNotFoundError,
)
from services.knowledge.segments.contracts import (
    ChildChunkState,
    SegmentBatchImport,
    SegmentCreateRecord,
    SegmentDatasetRecord,
    SegmentDetail,
    SegmentDocumentMutationBusyError,
    SegmentImportIssue,
    SegmentImportResult,
    SegmentListFilter,
    SegmentStatusAction,
)
from services.knowledge.segments.indexing import SegmentIndexingGateway


@dataclass
class SegmentLimitsStub:
    SINGLE_CHUNK_ATTACHMENT_LIMIT: int = 10
    DATASET_MAX_SEGMENTS_PER_REQUEST: int = 100


def test_celery_dispatcher_preserves_task_argument_order() -> None:
    calls: list[tuple[str, ...]] = []

    def delay(*args: str) -> None:
        calls.append(args)

    dispatcher = CelerySegmentBatchImportDispatcher(delay=delay)
    dispatcher.dispatch(
        job_id="job-1",
        upload_file_id="file-1",
        dataset_id="dataset-1",
        document_id="document-1",
        workspace_id="workspace-1",
        actor_id="account-1",
    )

    assert calls == [("job-1", "file-1", "dataset-1", "document-1", "workspace-1", "account-1")]


def _dataset(dataset_id: str, workspace_id: str, *, permission: str = "partial_members") -> Dataset:
    return Dataset(
        id=dataset_id,
        tenant_id=workspace_id,
        name="Dataset",
        description="",
        provider="vendor",
        permission=permission,
        indexing_technique="economy",
        created_by="account-1",
        maintainer="maintainer-1",
    )


def _document(document_id: str, workspace_id: str, dataset_id: str) -> Document:
    return Document(
        id=document_id,
        tenant_id=workspace_id,
        dataset_id=dataset_id,
        position=1,
        data_source_type=DataSourceType("upload_file"),
        batch="batch-1",
        name="Document",
        created_from=DocumentCreatedFrom.API,
        created_by="account-1",
        doc_form=IndexStructureType("text_model"),
        word_count=0,
        indexing_status=IndexingStatus.COMPLETED,
    )


def _segment(segment_id: str, workspace_id: str, dataset_id: str, document_id: str) -> DocumentSegment:
    segment = DocumentSegment(
        tenant_id=workspace_id,
        dataset_id=dataset_id,
        document_id=document_id,
        position=1,
        content="content",
        word_count=7,
        tokens=2,
        created_by="account-1",
        status=SegmentStatus.COMPLETED,
    )
    segment.id = segment_id
    return segment


def _upload(file_id: str, workspace_id: str, name: str) -> UploadFile:
    upload = UploadFile(
        tenant_id=workspace_id,
        storage_type=StorageType.OPENDAL,
        key=f"key-{file_id}",
        name=name,
        size=1,
        extension="csv",
        mime_type="text/csv",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        created_at=datetime(2026, 1, 1),
        used=False,
    )
    upload.id = file_id
    return upload


def _segment_create_record(segment_id: str) -> SegmentCreateRecord:
    now = datetime(2026, 1, 1)
    return SegmentCreateRecord(
        segment_id=segment_id,
        content="content",
        answer=None,
        word_count=7,
        tokens=2,
        index_node_id=f"node-{segment_id}",
        index_node_hash=f"hash-{segment_id}",
        created_by="account-1",
        indexing_at=now,
        completed_at=now,
    )


def test_summary_image_query_prefers_bound_images_then_falls_back_to_markdown(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    attachment = _upload("attachment-image", "workspace-1", "attachment.png")
    attachment.extension = "png"
    attachment.mime_type = "image/png"
    markdown = _upload("11111111-1111-4111-8111-111111111111", "workspace-1", "markdown.jpg")
    markdown.extension = "jpg"
    markdown.mime_type = "image/jpeg"
    segment = _segment("segment-1", "workspace-1", "dataset-1", "document-1")
    segment.content = "![image](/files/11111111-1111-4111-8111-111111111111/image-preview)"
    binding = SegmentAttachmentBinding(
        tenant_id="workspace-1",
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="segment-1",
        attachment_id="attachment-image",
    )
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document("document-1", "workspace-1", "dataset-1"),
                segment,
                attachment,
                markdown,
                binding,
            ]
        )

    ref = DatasetRef("workspace-1", "dataset-1").document("document-1").segment("segment-1")
    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    assert [file.id for file in repository.get_summary_image_files(ref)] == ["attachment-image"]

    with sqlite_session_factory.begin() as session:
        persisted_binding = session.get(SegmentAttachmentBinding, binding.id)
        assert persisted_binding is not None
        session.delete(persisted_binding)

    assert [file.id for file in repository.get_summary_image_files(ref)] == ["11111111-1111-4111-8111-111111111111"]


def test_scope_lookup_enforces_owner_chain(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(_document("document-1", "workspace-1", "dataset-1"))

    store = SQLAlchemyDatasetRepository(
        session_factory=sqlite_session_factory,
        revoke_keys_after_commit=lambda _session, _tokens: None,
    )
    scope = store.get_segment_scope(
        dataset_ref=DatasetRef("workspace-1", "dataset-1"),
        document_id="document-1",
        actor_id="account-1",
    )

    assert scope.dataset is not None
    assert scope.document is not None
    assert (
        store.get_segment_scope(
            dataset_ref=DatasetRef("workspace-2", "dataset-1"),
            document_id="document-1",
            actor_id="account-1",
        ).dataset
        is None
    )


def test_batch_import_rejects_same_workspace_member_without_dataset_access(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dispatcher = create_autospec(SegmentBatchImportDispatcher, instance=True, spec_set=True)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1", permission="only_me"),
                _document("document-1", "workspace-1", "dataset-1"),
                _upload("file-1", "workspace-1", "segments.csv"),
                TenantAccountJoin(
                    tenant_id="workspace-1",
                    account_id="account-2",
                    role=TenantAccountRole.EDITOR,
                ),
            ]
        )
    application = _application(
        sqlite_session_factory,
        dispatcher=dispatcher,
        legacy_permissions_enabled=True,
    )

    with pytest.raises(SegmentPermissionDeniedError):
        application.start_batch_import(
            RequestContext("request-1", None, "account-2", "workspace-1"),
            dataset_id="dataset-1",
            document_id="document-1",
            upload_file_id="file-1",
        )

    dispatcher.dispatch.assert_not_called()


def test_batch_import_allows_workspace_editor_with_dataset_access(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dispatcher = create_autospec(SegmentBatchImportDispatcher, instance=True, spec_set=True)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1", permission="all_team_members"),
                _document("document-1", "workspace-1", "dataset-1"),
                _upload("file-1", "workspace-1", "segments.csv"),
                TenantAccountJoin(
                    tenant_id="workspace-1",
                    account_id="account-2",
                    role=TenantAccountRole.EDITOR,
                ),
            ]
        )
    application = _application(
        sqlite_session_factory,
        dispatcher=dispatcher,
        legacy_permissions_enabled=True,
    )

    result = application.start_batch_import(
        RequestContext("request-1", None, "account-2", "workspace-1"),
        dataset_id="dataset-1",
        document_id="document-1",
        upload_file_id="file-1",
    )

    assert (result.job_id, result.job_status) == ("job-1", "waiting")
    dispatcher.dispatch.assert_called_once_with(
        job_id="job-1",
        upload_file_id="file-1",
        dataset_id="dataset-1",
        document_id="document-1",
        workspace_id="workspace-1",
        actor_id="account-2",
    )


def test_batch_import_rejects_cross_workspace_owner_chain(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dispatcher = create_autospec(SegmentBatchImportDispatcher, instance=True, spec_set=True)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1", permission="all_team_members"),
                _document("document-1", "workspace-1", "dataset-1"),
                _upload("file-1", "workspace-1", "segments.csv"),
                TenantAccountJoin(
                    tenant_id="workspace-2",
                    account_id="account-2",
                    role=TenantAccountRole.EDITOR,
                ),
            ]
        )
    application = _application(
        sqlite_session_factory,
        dispatcher=dispatcher,
        legacy_permissions_enabled=True,
    )

    with pytest.raises(SegmentDatasetNotFoundError):
        application.start_batch_import(
            RequestContext("request-1", None, "account-2", "workspace-2"),
            dataset_id="dataset-1",
            document_id="document-1",
            upload_file_id="file-1",
        )

    dispatcher.dispatch.assert_not_called()


def test_upload_lookup_is_tenant_scoped(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _upload("file-1", "workspace-1", "one.csv"),
                _upload("file-2", "workspace-2", "two.csv"),
            ]
        )

    store = SQLAlchemyKnowledgeUploadRepository(session_factory=sqlite_session_factory)

    assert store.get_file_name(workspace_id="workspace-1", upload_file_id="file-1") == "one.csv"
    assert store.get_file_name(workspace_id="workspace-1", upload_file_id="file-2") is None
    assert store.get_existing_file_ids(workspace_id="workspace-1", file_ids=("file-1", "file-2")) == frozenset(
        {"file-1"}
    )
    assert store.get_existing_file_ids(workspace_id="workspace-1", file_ids=()) == frozenset()


def test_segment_lookup_rejects_segment_from_another_owner_chain(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _dataset("dataset-2", "workspace-2"),
                _document("document-1", "workspace-1", "dataset-1"),
                _document("document-2", "workspace-2", "dataset-2"),
                _segment("segment-1", "workspace-2", "dataset-2", "document-2"),
            ]
        )

    store = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    assert store.get_segment(DatasetRef("workspace-1", "dataset-1").document("document-1").segment("segment-2")) is None


def test_segment_update_state_enforces_complete_owner_chain(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    store = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1").segment("segment-1")
    for owner_field in ("tenant_id", "dataset_id", "document_id"):
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegment))
            segment = _segment("segment-1", "workspace-1", "dataset-1", "document-1")
            setattr(segment, owner_field, "foreign-owner")
            session.add(segment)
        assert store.get_segment_update_state(ref) is None


def test_empty_segment_list_returns_materialized_page(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(_document("document-1", "workspace-1", "dataset-1"))

    store = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    with patch("repositories.knowledge.segment_repository.dify_config") as config:
        config.SQLALCHEMY_DATABASE_URI_SCHEME = "mysql"
        result = store.list_segments(
            DatasetRef("workspace-1", "dataset-1").document("document-1"),
            SegmentListFilter(page=1, limit=20, keyword="missing"),
        )

    assert result.items == ()
    assert result.total == 0
    assert result.limit == 20


def test_segment_pagination_uses_id_to_break_duplicate_position_ties(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(_document("document-1", "workspace-1", "dataset-1"))
        session.add_all(
            [
                _segment("segment-c", "workspace-1", "dataset-1", "document-1"),
                _segment("segment-a", "workspace-1", "dataset-1", "document-1"),
                _segment("segment-b", "workspace-1", "dataset-1", "document-1"),
            ]
        )

    store = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    document_ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    ids = [
        store.list_segments(document_ref, SegmentListFilter(page=page, limit=1)).items[0].values["id"]
        for page in (1, 2, 3)
    ]

    assert ids == ["segment-a", "segment-b", "segment-c"]


def test_segment_list_rejects_rows_with_a_changed_owner_chain(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    store = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    document_ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    for owner_change in ("dataset_tenant", "document_tenant", "document_dataset", "deleted_document"):
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegment))
            session.execute(delete(Document))
            session.execute(delete(Dataset))
            dataset = _dataset("dataset-1", "workspace-1")
            document = _document("document-1", "workspace-1", "dataset-1")
            session.add_all([dataset, document, _segment("segment-1", "workspace-1", "dataset-1", "document-1")])
            session.flush()
            if owner_change == "dataset_tenant":
                dataset.tenant_id = "other-workspace"
            elif owner_change == "document_tenant":
                document.tenant_id = "other-workspace"
            elif owner_change == "document_dataset":
                document.dataset_id = "other-dataset"
            else:
                session.delete(document)

        page = store.list_segments(document_ref, SegmentListFilter())
        assert page.items == ()
        assert page.total == 0


def test_segment_presentation_signs_detached_snapshot_without_database_io(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    file_id = "00000000-0000-0000-0000-000000000001"
    with sqlite_session_factory.begin() as session:
        segment = _segment("segment-1", "workspace-1", "dataset-1", "document-1")
        segment.content = f"![image](/files/{file_id}/image-preview?sign=old)"
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document("document-1", "workspace-1", "dataset-1"),
                segment,
                _upload(file_id, "workspace-1", "image.png"),
                SegmentAttachmentBinding(
                    tenant_id="workspace-1",
                    dataset_id="dataset-1",
                    document_id="document-1",
                    segment_id="segment-1",
                    attachment_id=file_id,
                ),
            ]
        )

    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    detail = repository.get_segment(DatasetRef("workspace-1", "dataset-1").document("document-1").segment("segment-1"))
    assert detail is not None
    assert "sign_content" not in detail.data.values
    statements: list[str] = []
    engine = sqlite_session_factory.kw["bind"]

    def executed(_connection, _cursor, statement: str, *_args: object) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", executed)
    try:
        record = SegmentPresentationAdapter().present((detail.data,))[0]
    finally:
        event.remove(engine, "before_cursor_execute", executed)

    assert statements == []
    assert "sign=old" not in record.sign_content
    assert "?timestamp=" in record.sign_content
    assert "?timestamp=" in record.attachments[0].source_url


def test_postgresql_keyword_filter_keeps_json_array_guard(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(_document("document-1", "workspace-1", "dataset-1"))

    page = PaginatedResult[DocumentSegment](items=[], total=0, page=1, per_page=20)
    store = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    with (
        patch("repositories.knowledge.segment_repository.dify_config") as config,
        patch("repositories.knowledge.segment_repository.paginate_query", return_value=page) as paginate,
    ):
        config.SQLALCHEMY_DATABASE_URI_SCHEME = "postgresql"
        store.list_segments(
            DatasetRef("workspace-1", "dataset-1").document("document-1"),
            SegmentListFilter(keyword="知识"),
        )

    statement = paginate.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "jsonb_typeof" in sql
    assert "jsonb_array_elements_text" in sql
    assert "CASE WHEN" in sql


def _application(
    factory: sessionmaker[Session],
    *,
    indexing: SegmentIndex | None = None,
    store: SQLAlchemySegmentRepository | None = None,
    dispatcher: SegmentBatchImportDispatcher | None = None,
    legacy_permissions_enabled: bool = False,
) -> DatasetSegmentApplicationService:
    datasets = SQLAlchemyDatasetRepository(
        session_factory=factory,
        revoke_keys_after_commit=lambda _session, _tokens: None,
    )
    index = create_autospec(SegmentIndex, instance=True, spec_set=True)
    index.count_tokens.return_value = 0
    index.count_tokens_many.side_effect = lambda _dataset, texts: [0] * len(texts)
    state = create_autospec(SegmentIndexingState, instance=True, spec_set=True)
    state.is_segment_indexing.return_value = False
    state.is_document_indexing.return_value = False
    return DatasetSegmentApplicationService(
        dataset_access=DatasetAccessService(
            datasets=datasets,
            workspace_roles=WorkspaceRepository(session_factory=factory),
            legacy_permissions_enabled=legacy_permissions_enabled,
        ),
        scopes=datasets,
        store=store if store is not None else SQLAlchemySegmentRepository(session_factory=factory),
        presenter=SegmentPresentationAdapter(),
        limits=SegmentLimitsStub(),
        text_hash=generate_text_hash,
        index=indexing or index,
        uploads=SQLAlchemyKnowledgeUploadRepository(session_factory=factory),
        model_guard=create_autospec(SegmentModelGuard, instance=True, spec_set=True),
        indexing_state=state,
        batch_dispatcher=dispatcher or create_autospec(SegmentBatchImportDispatcher, instance=True, spec_set=True),
        job_id_factory=lambda: "job-1",
    )


def test_mutations_use_request_actor_without_a_flask_request(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(_document("document-1", "workspace-1", "dataset-1"))
    app = _application(sqlite_session_factory)
    context = RequestContext("request-1", None, "author-1", "workspace-1")
    created = app.create_segment(
        context, dataset_id="dataset-1", document_id="document-1", values={"content": "original"}
    )
    assert created.data.created_by == "author-1"
    updated = app.update_segment(
        RequestContext("request-2", None, "editor-2", "workspace-1"),
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id=created.data.id,
        values={"content": "updated content"},
    )
    assert updated.data.updated_by == "editor-2"
    assert updated.data.content == "updated content"
    assert isinstance(updated.data.created_at, datetime)
    with sqlite_session_factory() as session:
        segment = session.get(DocumentSegment, created.data.id)
        assert segment is not None
        assert segment.created_by == "author-1"
        assert segment.updated_by == "editor-2"
        assert segment.status == SegmentStatus.COMPLETED


def test_batch_segment_create_rolls_back_every_row_after_a_late_transaction_failure(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    upload = _upload("attachment-1", "workspace-1", "attachment.csv")
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document("document-1", "workspace-1", "dataset-1"),
                upload,
            ]
        )
    now = datetime(2026, 1, 1)
    records = tuple(
        SegmentCreateRecord(
            segment_id=f"segment-{position}",
            content=f"content-{position}",
            answer=None,
            word_count=9,
            tokens=0,
            index_node_id=f"node-{position}",
            index_node_hash=f"hash-{position}",
            created_by="account-1",
            indexing_at=now,
            completed_at=now,
            attachment_ids=(upload.id,) if position == 2 else (),
        )
        for position in (1, 2)
    )
    engine = sqlite_session_factory.kw["bind"]

    def fail_after_binding_insert(_connection, _cursor, statement: str, *_args: object) -> None:
        if "INSERT INTO segment_attachment_bindings" in statement:
            raise RuntimeError("late binding failure")

    event.listen(engine, "after_cursor_execute", fail_after_binding_insert)
    try:
        with pytest.raises(RuntimeError, match="late binding failure"):
            SQLAlchemySegmentRepository(session_factory=sqlite_session_factory).create_segments(
                DatasetRef("workspace-1", "dataset-1").document("document-1"),
                records,
            )
    finally:
        event.remove(engine, "after_cursor_execute", fail_after_binding_insert)

    with sqlite_session_factory() as session:
        assert session.scalars(select(DocumentSegment).where(DocumentSegment.document_id == "document-1")).all() == []
        assert (
            session.scalars(
                select(SegmentAttachmentBinding).where(SegmentAttachmentBinding.document_id == "document-1")
            ).all()
            == []
        )
        document = session.get(Document, "document-1")
        assert document is not None
        assert document.word_count == 0


def test_active_document_rejects_segment_create(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), _document("document-1", "workspace-1", "dataset-1")])
    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    document_ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    for runtime_mode in (DatasetRuntimeMode.RAG_PIPELINE, DatasetRuntimeMode.GENERAL):
        for status in (
            IndexingStatus.WAITING,
            IndexingStatus.PARSING,
            IndexingStatus.CLEANING,
            IndexingStatus.SPLITTING,
            IndexingStatus.INDEXING,
        ):
            with sqlite_session_factory.begin() as session:
                session.get_one(Dataset, "dataset-1").runtime_mode = runtime_mode
                session.get_one(Document, "document-1").indexing_status = status

            with pytest.raises(SegmentDocumentMutationBusyError, match="being indexed"):
                repository.create_segments(document_ref, (_segment_create_record("segment-1"),))

            with sqlite_session_factory() as session:
                assert session.get(DocumentSegment, "segment-1") is None


@pytest.mark.parametrize("status", [IndexingStatus.COMPLETED, IndexingStatus.ERROR])
def test_rag_pipeline_terminal_document_allows_segment_create(
    sqlite_session_factory: sessionmaker[Session],
    status: IndexingStatus,
) -> None:
    dataset = _dataset("dataset-1", "workspace-1")
    dataset.runtime_mode = DatasetRuntimeMode.RAG_PIPELINE
    document = _document("document-1", "workspace-1", "dataset-1")
    document.indexing_status = status
    with sqlite_session_factory.begin() as session:
        session.add_all([dataset, document])

    SQLAlchemySegmentRepository(session_factory=sqlite_session_factory).create_segments(
        DatasetRef("workspace-1", "dataset-1").document("document-1"),
        (_segment_create_record("segment-1"),),
    )

    with sqlite_session_factory() as session:
        assert session.get(DocumentSegment, "segment-1") is not None


def _set_document_state(document: Document, state: str) -> None:
    if state == "disabled":
        document.enabled = False
    elif state == "archived":
        document.archived = True
    elif state == "error":
        document.indexing_status = IndexingStatus.ERROR
    elif state == "paused":
        document.indexing_status = IndexingStatus.PAUSED
        document.is_paused = True
    else:
        raise AssertionError(state)


def test_idle_document_keeps_segment_writes_available_at_the_store(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Only active indexing blocks chunk writes; disabled/archived/errored documents stay editable."""
    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    document_ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    segment_ref = document_ref.segment("segment-1")

    for state in ("disabled", "archived", "error", "paused"):
        document = _document("document-1", "workspace-1", "dataset-1")
        document.doc_form = IndexStructureType.PARENT_CHILD_INDEX
        _set_document_state(document, state)
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegment))
            session.execute(delete(Document))
            session.execute(delete(Dataset))
            session.add_all(
                [
                    _dataset("dataset-1", "workspace-1"),
                    document,
                    _segment("segment-1", "workspace-1", "dataset-1", "document-1"),
                ]
            )

        repository.create_segments(document_ref, (_segment_create_record("segment-2"),))
        repository.save_segment(segment_ref, {"content": "edited"})
        transitions = repository.stage_segment_status(
            document_ref, ("segment-1",), action=SegmentStatusAction.DISABLE, actor_id="account-1"
        )
        with repository.child_mutation(segment_ref):
            pass
        repository.delete_segments(document_ref, ("segment-2",))

        assert [transition.applied.enabled for transition in transitions] == [False]
        with sqlite_session_factory() as session:
            assert session.get_one(DocumentSegment, "segment-1").content == "edited"
            assert session.get_one(DocumentSegment, "segment-1").enabled is False
            assert session.get(DocumentSegment, "segment-2") is None


def test_active_document_rejects_every_segment_write_at_the_store(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _dataset("dataset-1", "workspace-1"),
                _document("document-1", "workspace-1", "dataset-1"),
                _segment("segment-1", "workspace-1", "dataset-1", "document-1"),
            ]
        )
    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    document_ref = DatasetRef("workspace-1", "dataset-1").document("document-1")

    for status in (
        IndexingStatus.WAITING,
        IndexingStatus.PARSING,
        IndexingStatus.CLEANING,
        IndexingStatus.SPLITTING,
        IndexingStatus.INDEXING,
    ):
        with sqlite_session_factory.begin() as session:
            session.get_one(Document, "document-1").indexing_status = status

        with pytest.raises(SegmentDocumentMutationBusyError, match="being indexed"):
            repository.delete_segments(document_ref, ("segment-1",))
        with pytest.raises(SegmentDocumentMutationBusyError, match="being indexed"):
            repository.stage_segment_status(
                document_ref, ("segment-1",), action=SegmentStatusAction.DISABLE, actor_id="account-1"
            )
        with pytest.raises(SegmentDocumentMutationBusyError, match="being indexed"):
            with repository.child_mutation(document_ref.segment("segment-1")):
                raise AssertionError("child mutation must not start while the document is indexing")

        with sqlite_session_factory() as session:
            assert session.get_one(DocumentSegment, "segment-1").enabled is True


def test_service_api_create_requires_completed_enabled_document_while_console_does_not(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    app = _application(sqlite_session_factory)
    context = RequestContext("request-1", None, "author-1", "workspace-1")
    cases: tuple[tuple[str, type[Exception] | None, str | None], ...] = (
        ("disabled", SegmentDocumentDisabledError, "Document is disabled."),
        ("archived", None, None),
        ("error", SegmentDocumentNotCompletedError, "Document is not completed."),
        ("paused", SegmentDocumentNotCompletedError, "Document is not completed."),
    )
    for state, error_type, message in cases:
        document = _document("document-1", "workspace-1", "dataset-1")
        _set_document_state(document, state)
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegment))
            session.execute(delete(Document))
            session.execute(delete(Dataset))
            session.add_all([_dataset("dataset-1", "workspace-1"), document])

        # Console single-chunk create never had a document-state precondition.
        console = app.create_segment(
            context, dataset_id="dataset-1", document_id="document-1", values={"content": "console"}
        )
        assert console.data.content == "console"

        def service_api_create() -> tuple[SegmentDetail, ...]:
            return app.create_segments(
                context, dataset_id="dataset-1", document_id="document-1", values=[{"content": "service"}]
            )

        if error_type is None:
            assert [item.data.content for item in service_api_create()] == ["service"]
        else:
            with pytest.raises(error_type) as raised:
                service_api_create()
            assert str(raised.value) == message
        with sqlite_session_factory() as session:
            contents = session.scalars(select(DocumentSegment.content).order_by(DocumentSegment.content)).all()
        assert contents == (["console", "service"] if error_type is None else ["console"])


def test_list_revalidates_owner_chain_for_paginated_reads(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(_document("document-1", "workspace-1", "dataset-1"))
    statements: list[str] = []
    engine = sqlite_session_factory.kw["bind"]

    def record(_conn, _cursor, statement: str, _parameters, _context, _executemany) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        page = _application(sqlite_session_factory).list_segments(
            RequestContext("request-1", None, "account-1", "workspace-1"),
            dataset_id="dataset-1",
            document_id="document-1",
            query=SegmentListFilter(),
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert page.items == ()
    assert sum("FROM datasets" in statement for statement in statements) == 1
    assert sum("JOIN documents" in statement or "FROM documents" in statement for statement in statements) == 3


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (LLMBadRequestError(), "bad_request"),
        (ProviderTokenNotInitError("token missing"), "token"),
    ],
)
def test_model_guard_translates_provider_errors(error: Exception, kind: str) -> None:
    from core.model_manager import ModelManager

    model = create_autospec(ModelManager, instance=True, spec_set=True)
    model.get_model_instance.side_effect = error
    dataset = SegmentDatasetRecord(
        id="dataset-1",
        workspace_id="workspace-1",
        indexing_technique="high_quality",
        embedding_model_provider="provider",
        embedding_model="model",
    )

    with patch("services.knowledge.segments.adapters.ModelManager.for_tenant", return_value=model):
        with pytest.raises(SegmentModelProviderError) as raised:
            ModelManagerSegmentGuard().check(dataset)

    assert raised.value.kind == kind


def test_redis_state_uses_existing_keys_and_decodes_status() -> None:
    from services.knowledge.indexing.locks import KnowledgeIndexingLock
    from services.knowledge.segments.adapters import RedisSegmentClient

    redis = create_autospec(RedisSegmentClient, instance=True, spec_set=True)
    report = SegmentImportResult(success_count=1, failed_count=1, errors=(SegmentImportIssue(row=3, message="Empty"),))
    redis.get.side_effect = [b"running", b"completed", None, b"completed", report.model_dump_json().encode()]
    locks = create_autospec(KnowledgeIndexingLock, instance=True, spec_set=True)
    state = RedisSegmentIndexingState(redis, locks=locks)

    assert state.is_document_indexing("document-1") is True
    state.set_batch_waiting("job-1", DatasetRef("workspace-1", "dataset-1"))
    assert state.get_batch_status("job-1") == SegmentBatchImport("job-1", "completed")
    assert state.get_batch_status("job-2") == SegmentBatchImport("job-2", "completed", report)
    redis.get.side_effect = [b"dataset-1", None]
    assert state.get_batch_dataset_id("workspace-1", "job-1") == "dataset-1"
    assert state.get_batch_dataset_id("workspace-2", "job-1") is None
    redis.setex.assert_called_once_with("segment_batch_import_job-1_dataset_workspace-1", 86_400, "dataset-1")
    redis.get.assert_any_call("segment_batch_import_job-1_dataset_workspace-1")
    redis.get.assert_any_call("segment_batch_import_job-1_dataset_workspace-2")
    redis.get.assert_any_call("document_document-1_indexing")
    redis.set.assert_called_once_with("segment_batch_import_job-1", "waiting", nx=True, ex=86_400)


def test_redis_state_lock_waits_only_as_long_as_the_caller_allows() -> None:
    from services.knowledge.indexing.locks import KnowledgeIndexingLock
    from services.knowledge.segments.adapters import RedisSegmentClient

    locks = create_autospec(KnowledgeIndexingLock, instance=True, spec_set=True)
    state = RedisSegmentIndexingState(
        create_autospec(RedisSegmentClient, instance=True, spec_set=True),
        locks=locks,
    )

    held = state.lock("lock-name", timeout=600, blocking_timeout=5)

    assert held is locks.hold.return_value
    locks.hold.assert_called_once_with("lock-name", timeout=600, blocking_timeout=5)


def test_child_chunk_mutations_preserve_explicit_actors(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        document = _document("document-1", "workspace-1", "dataset-1")
        document.doc_form = IndexStructureType.PARENT_CHILD_INDEX
        session.add(document)
        session.add(_segment("segment-1", "workspace-1", "dataset-1", "document-1"))
    app = _application(sqlite_session_factory)
    created = app.create_child_chunk(
        RequestContext("create", None, "creator", "workspace-1"),
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="segment-1",
        content="first",
    )
    app.update_child_chunk(
        RequestContext("update", None, "editor", "workspace-1"),
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="segment-1",
        child_chunk_id=created.id,
        content="second",
    )
    with sqlite_session_factory() as session:
        chunk = session.get(ChildChunk, created.id)
        assert chunk is not None
        assert chunk.created_by == "creator"
        assert chunk.updated_by == "editor"
    results = app.update_child_chunks(
        RequestContext("batch", None, "batch-editor", "workspace-1"),
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="segment-1",
        chunks=[ChildChunkUpdateArgs(id=created.id, content="third"), ChildChunkUpdateArgs(content="new child")],
    )
    with sqlite_session_factory() as session:
        chunks = [session.get(ChildChunk, result.id) for result in results]
        assert len(chunks) == 2
        existing, added = chunks
        assert existing is not None
        assert added is not None
        assert existing.updated_by == "batch-editor"
        assert added.created_by == "batch-editor"


@dataclass
class IndexRedisStub:
    def get(self, name: str | bytes) -> None:
        del name

    def setnx(self, name: str | bytes, value: object) -> bool:
        del name, value
        return True

    def set(self, name: str | bytes, value: object, *, nx: bool = False, ex: int | None = None) -> bool:
        del name, value, nx, ex
        return True

    def setex(self, name: str, time: int, value: object) -> bool:
        del name, time, value
        return True

    def lock(self, name: str, timeout: int) -> nullcontext[None]:
        del name, timeout
        return nullcontext()


@dataclass
class VectorProbe:
    active_transactions: set[Connection]
    child_publication_depth: int = 0
    fail: bool = False
    writes: int = 0
    deleted_ids: list[str] = field(default_factory=list)
    tasks: list[tuple[str, tuple[object, ...]]] = field(default_factory=list)
    batches: list[tuple[str, ...]] = field(default_factory=list)

    def add_texts(self, documents: Sequence[IndexDocument], **_kwargs: object) -> None:
        assert not self.active_transactions or self.child_publication_depth > 0, (
            "Only child publication may retain owner/file locks during index I/O"
        )
        self.writes += len(documents)
        if self.fail:
            raise RuntimeError("index unavailable")

    def create(self, documents: Sequence[IndexDocument], **kwargs: object) -> None:
        self.batches.append(tuple(document.page_content for document in documents))
        self.add_texts(documents, **kwargs)

    def delete_by_ids(self, ids: Sequence[str]) -> None:
        assert ids
        assert not self.active_transactions or self.child_publication_depth > 0
        if self.fail:
            raise RuntimeError("index unavailable")
        self.deleted_ids.extend(ids)

    def create_multimodal(self, documents: Sequence[IndexDocument], **kwargs: object) -> None:
        assert not self.active_transactions
        upload_file_keys = kwargs["upload_file_keys"]
        assert isinstance(upload_file_keys, dict)
        assert upload_file_keys
        assert all(
            isinstance(file_id, str) and isinstance(key, str) and key == f"key-{file_id}"
            for file_id, key in upload_file_keys.items()
        )
        self.add_texts(documents)


type IndexingProbe = tuple[DatasetSegmentApplicationService, SQLAlchemySegmentRepository, VectorProbe]


@pytest.fixture
def indexing_probe(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[IndexingProbe]:
    from core.rag.datasource.keyword.jieba import jieba as jieba_module
    from services.knowledge.segments import indexing as indexing_module

    class KeywordExtractor:
        def extract_keywords(self, text: str, _keyword_number: int = 10) -> set[str]:
            return set(text.split())

    # Segment tests exercise index lifecycle, not Jieba's global TF-IDF initialization.
    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", KeywordExtractor)

    with sqlite_session_factory.begin() as session:
        dataset = _dataset("dataset-1", "workspace-1")
        dataset.indexing_technique = IndexTechniqueType.HIGH_QUALITY
        dataset.index_struct = '{"type": "qdrant"}'
        session.add(dataset)
        session.add(_document("document-1", "workspace-1", "dataset-1"))
    engine = sqlite_session_factory.kw["bind"]
    active: set[Connection] = set()
    begin = active.add
    finish = active.discard
    event.listen(engine, "begin", begin)
    event.listen(engine, "commit", finish)
    event.listen(engine, "rollback", finish)
    probe = VectorProbe(active)

    def vector(dataset: Dataset, *, session: Session | None, vector_type: str) -> VectorProbe:
        assert dataset.tenant_id == "workspace-1"
        assert session is None
        assert vector_type == "qdrant"
        assert not active or probe.child_publication_depth > 0
        return probe

    class TokenModel:
        def get_text_embedding_num_tokens(self, texts: Sequence[str]) -> list[int]:
            assert not active
            return [len(text) for text in texts]

    class ModelLookup:
        def get_model_instance(self, **kwargs: object) -> TokenModel:
            assert kwargs["tenant_id"] == "workspace-1"
            assert not active
            return TokenModel()

    monkeypatch.setattr(indexing_module, "Vector", vector)
    monkeypatch.setattr(indexing_module.ModelManager, "for_tenant", lambda **_kwargs: ModelLookup())
    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    original_child_mutation = repository.child_mutation

    @contextmanager
    def child_mutation(
        segment_ref: SegmentRef,
        *,
        added: Sequence[ChildChunkState] = (),
        updated: Sequence[ChildChunkState] = (),
        deleted: Sequence[ChildChunkState] = (),
    ) -> Generator[None]:
        # Allow vector I/O only inside the real child owner/file-lock scope.
        # Tokenization, attachment, summary and ordinary segment paths retain
        # their existing transaction-free assertions.
        with original_child_mutation(segment_ref, added=added, updated=updated, deleted=deleted):
            probe.child_publication_depth += 1
            try:
                yield
            finally:
                probe.child_publication_depth -= 1

    monkeypatch.setattr(repository, "child_mutation", child_mutation)

    def dispatch(kind: str, *args: object) -> None:
        assert not active
        probe.tasks.append((kind, args))

    gateway = indexing_module.SegmentIndexingGateway(
        segments=repository,
        uploads=SQLAlchemyKnowledgeUploadRepository(session_factory=sqlite_session_factory),
        redis=IndexRedisStub(),
        new_session=sqlite_session_factory,
        delete_task=lambda *args: dispatch("delete", *args),
        enable_task=lambda *args: dispatch("enable", *args),
        disable_task=lambda *args: dispatch("disable", *args),
    )
    yield _application(sqlite_session_factory, indexing=gateway, store=repository), repository, probe
    event.remove(engine, "begin", begin)
    event.remove(engine, "commit", finish)
    event.remove(engine, "rollback", finish)


@pytest.fixture
def segment_update(indexing_probe: IndexingProbe) -> Callable[..., SegmentDetail]:
    app, _, _ = indexing_probe
    return app.update_segment


def test_enable_only_patch_queues_reindexing_without_replacing_content(
    segment_update: Callable[..., SegmentDetail],
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _, _, probe = indexing_probe
    # A disabled segment has no vector to update. Only the asynchronous load path is valid.
    probe.fail = True
    for doc_form in IndexStructureType:
        probe.tasks.clear()
        probe.deleted_ids.clear()
        probe.writes = 0
        answer = "answer" if doc_form == IndexStructureType.QA_INDEX else None
        word_count = 13 if answer else 7
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegment))
            segment = _segment("segment-1", "workspace-1", "dataset-1", "document-1")
            segment.enabled = False
            segment.disabled_at = datetime(2026, 1, 1)
            segment.disabled_by = "previous-editor"
            segment.answer = answer
            segment.word_count = word_count
            segment.keywords = ["original"]
            segment.index_node_id = "index-1"
            session.add(segment)
            document = session.get(Document, "document-1")
            assert document is not None
            document.doc_form = doc_form
            document.word_count = word_count

        result = segment_update(
            RequestContext("request", None, "editor", "workspace-1"),
            dataset_id="dataset-1",
            document_id="document-1",
            segment_id="segment-1",
            values={"enabled": True},
        )

        assert result.data.enabled is True
        assert result.data.status == "completed"
        assert result.data.disabled_at is None
        assert result.data.disabled_by is None
        assert result.data.content == "content"
        assert result.data.answer == answer
        assert result.data.keywords == ("original",)
        assert result.data.word_count == word_count
        assert probe.tasks == [("enable", (["segment-1"], "dataset-1", "document-1"))]
        assert probe.deleted_ids == []
        assert probe.writes == 0
        with sqlite_session_factory() as session:
            document = session.get(Document, "document-1")
            assert document is not None
            assert document.word_count == word_count


@pytest.mark.parametrize("values", [{"content": "changed"}, {"keywords": ["replacement"]}])
def test_reenable_patch_with_edits_keeps_synchronous_index_update(
    segment_update: Callable[..., SegmentDetail],
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    values: dict[str, object],
) -> None:
    _, _, probe = indexing_probe
    with sqlite_session_factory.begin() as session:
        segment = _segment("segment-1", "workspace-1", "dataset-1", "document-1")
        segment.enabled = False
        segment.index_node_id = "index-1"
        session.add(segment)

    result = segment_update(
        RequestContext("request", None, "editor", "workspace-1"),
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="segment-1",
        values={"enabled": True, **values},
    )

    assert result.data.enabled is True
    assert result.data.status == "completed"
    assert result.data.content == values.get("content", "content")
    if "keywords" in values:
        assert result.data.keywords == ("replacement",)
    assert probe.tasks == []
    assert probe.deleted_ids == ["index-1"]
    assert probe.writes == 1


@pytest.mark.parametrize("enabled", [True, False])
def test_delete_segment_with_legacy_scalar_keywords(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    enabled: bool,
) -> None:
    app, _, probe = indexing_probe
    with sqlite_session_factory.begin() as session:
        segment = _segment("segment-1", "workspace-1", "dataset-1", "document-1")
        segment.keywords = "legacy-scalar"
        segment.enabled = enabled
        segment.index_node_id = "index-1"
        session.add(segment)
        document = session.get(Document, "document-1")
        assert document is not None
        document.word_count = segment.word_count

    app.delete_segment(
        RequestContext("request", None, "author", "workspace-1"),
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="segment-1",
    )

    with sqlite_session_factory() as session:
        assert session.get(DocumentSegment, "segment-1") is None
        document = session.get(Document, "document-1")
        assert document is not None
        assert document.word_count == 0
    assert probe.tasks == [("delete", (["index-1"], "dataset-1", "document-1", ["segment-1"], []))]


def test_update_repairs_legacy_keywords_without_validating_presentation_first(
    segment_update: Callable[..., SegmentDetail],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    for keywords in ("legacy-scalar", 42, {"invalid": "object"}, [{"invalid": "item"}]):
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegment))
            segment = _segment("segment-1", "workspace-1", "dataset-1", "document-1")
            segment.keywords = keywords
            segment.index_node_id = "index-1"
            segment.index_node_hash = generate_text_hash(segment.content)
            session.add(segment)

        result = segment_update(
            RequestContext("request", None, "editor", "workspace-1"),
            dataset_id="dataset-1",
            document_id="document-1",
            segment_id="segment-1",
            values={"content": "content", "keywords": ["replacement"]},
        )

        assert result.data.status == "completed"
        assert result.data.keywords == ("replacement",)
        with sqlite_session_factory() as session:
            segment = session.get(DocumentSegment, "segment-1")
            assert segment is not None
            assert segment.keywords == ["replacement"]


def test_segment_update_preserves_or_replaces_attachments(
    segment_update: Callable[..., SegmentDetail],
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    app, _, probe = indexing_probe
    context = RequestContext("request", None, "author", "workspace-1")
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [_upload("image-1", "workspace-1", "chart.png"), _upload("image-2", "workspace-1", "replacement.png")]
        )
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        dataset.is_multimodal = True
    attachment_cases: tuple[tuple[dict[str, object], list[str]], ...] = (
        ({}, ["image-1"]),
        ({"attachment_ids": None}, ["image-1"]),
        ({"attachment_ids": []}, []),
        ({"attachment_ids": ["image-2"]}, ["image-2"]),
    )
    for content in ("original", "changed text"):
        for attachment_values, expected_ids in attachment_cases:
            created = app.create_segment(
                context,
                dataset_id="dataset-1",
                document_id="document-1",
                values={"content": "original", "attachment_ids": ["image-1"]},
            )
            assert [attachment.id for attachment in created.data.attachments] == ["image-1"]
            deleted_before = tuple(probe.deleted_ids)

            updated = segment_update(
                context,
                dataset_id="dataset-1",
                document_id="document-1",
                segment_id=created.data.id,
                values={"content": content, **attachment_values},
            )

            assert updated.data.status == "completed"
            assert [attachment.id for attachment in updated.data.attachments] == expected_ids
            with sqlite_session_factory() as session:
                attachment_ids = list(
                    session.scalars(
                        select(SegmentAttachmentBinding.attachment_id).where(
                            SegmentAttachmentBinding.segment_id == created.data.id
                        )
                    )
                )
            assert attachment_ids == expected_ids
            assert "image-1" not in probe.deleted_ids[len(deleted_before) :]


def test_removing_shared_attachment_keeps_vector_and_other_owner_binding(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    app, _, probe = indexing_probe
    context = RequestContext("request", None, "author", "workspace-1")
    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, "dataset-1")
        dataset.is_multimodal = True
        session.add(_upload("shared-image", "workspace-1", "shared.png"))

    first = app.create_segment(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        values={"content": "first", "attachment_ids": ["shared-image"]},
    )
    second = app.create_segment(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        values={"content": "second", "attachment_ids": ["shared-image"]},
    )
    probe.deleted_ids.clear()

    app.update_segment(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id=first.data.id,
        values={"attachment_ids": []},
    )

    assert "shared-image" not in probe.deleted_ids
    with sqlite_session_factory() as session:
        bindings = session.scalars(
            select(SegmentAttachmentBinding).where(SegmentAttachmentBinding.attachment_id == "shared-image")
        ).all()
    assert [binding.segment_id for binding in bindings] == [second.data.id]


@pytest.mark.parametrize("attachment_id", ["missing-image", "foreign-image"])
def test_segment_create_rejects_unowned_attachments_before_persisting_rows(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    attachment_id: str,
) -> None:
    app, _, probe = indexing_probe
    with sqlite_session_factory.begin() as session:
        session.add(_upload("foreign-image", "workspace-2", "foreign.png"))

    with pytest.raises(SegmentUploadFileNotFoundError, match="current workspace"):
        app.create_segment(
            RequestContext("request", None, "author", "workspace-1"),
            dataset_id="dataset-1",
            document_id="document-1",
            values={"content": "segment", "attachment_ids": [attachment_id]},
        )

    assert probe.writes == 0
    with sqlite_session_factory() as session:
        assert session.scalars(select(DocumentSegment)).all() == []
        assert session.scalars(select(SegmentAttachmentBinding)).all() == []


def test_segment_indexing_and_summary_use_closed_read_sessions(
    segment_update: Callable[..., SegmentDetail],
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    from models.dataset import DocumentSegmentSummary

    app, repository, probe = indexing_probe
    context = RequestContext("request", None, "author", "workspace-1")
    created = app.create_segment(context, dataset_id="dataset-1", document_id="document-1", values={"content": "first"})
    updated = segment_update(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id=created.data.id,
        values={"content": "second", "summary": "manual summary"},
    )
    assert updated.data.status == "completed"
    assert updated.data.summary == "manual summary"
    with sqlite_session_factory() as session:
        summary = session.scalar(select(DocumentSegmentSummary))
        assert summary is not None
        assert summary.status == "completed"
        document = session.get(Document, "document-1")
        assert document is not None
        assert document.word_count == len("second")
    assert probe.writes >= 3
    probe.fail = True
    failed = segment_update(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id=created.data.id,
        values={"content": "failed change"},
    )
    assert failed.data.status == "error"
    assert failed.data.enabled is False
    assert failed.data.error == "index unavailable"


def test_child_index_failure_leaves_database_unchanged(indexing_probe: IndexingProbe) -> None:
    from services.knowledge.segments.application import (
        ChildChunkDeleteIndexApplicationError,
        ChildChunkIndexingApplicationError,
    )

    app, repository, probe = indexing_probe
    context = RequestContext("request", None, "author", "workspace-1")
    parent = app.create_segment(context, dataset_id="dataset-1", document_id="document-1", values={"content": "parent"})
    child = app.create_child_chunk(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id=parent.data.id,
        content="original",
    )
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1").segment(parent.data.id)
    before = repository.get_children(ref)
    probe.fail = True

    for operation in ("create", "update", "replace", "delete"):

        def mutate(op: str = operation) -> None:
            match op:
                case "create":
                    app.create_child_chunk(
                        context,
                        dataset_id="dataset-1",
                        document_id="document-1",
                        segment_id=parent.data.id,
                        content="new",
                    )
                case "update":
                    app.update_child_chunk(
                        context,
                        dataset_id="dataset-1",
                        document_id="document-1",
                        segment_id=parent.data.id,
                        child_chunk_id=child.id,
                        content="changed",
                    )
                case "replace":
                    app.update_child_chunks(
                        context,
                        dataset_id="dataset-1",
                        document_id="document-1",
                        segment_id=parent.data.id,
                        chunks=[ChildChunkUpdateArgs(content="replacement")],
                    )
                case "delete":
                    app.delete_child_chunk(
                        context,
                        dataset_id="dataset-1",
                        document_id="document-1",
                        segment_id=parent.data.id,
                        child_chunk_id=child.id,
                    )

        with pytest.raises((ChildChunkIndexingApplicationError, ChildChunkDeleteIndexApplicationError)):
            mutate()
        assert repository.get_children(ref) == before


def test_upload_batch_uses_one_scoped_query(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _upload("file-1", "workspace-1", "one.csv"),
                _upload("file-2", "workspace-1", "two.csv"),
                _upload("foreign", "workspace-2", "foreign.csv"),
            ]
        )
    engine = sqlite_session_factory.kw["bind"]
    statements = []

    def record_sql(_conn, _cursor, statement: str, _parameters, _context, _executemany) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record_sql)
    try:
        uploads = SQLAlchemyKnowledgeUploadRepository(session_factory=sqlite_session_factory).get_by_ids(
            workspace_id="workspace-1", file_ids=("file-2", "file-1", "foreign", "missing")
        )
    finally:
        event.remove(engine, "before_cursor_execute", record_sql)
    assert set(uploads) == {"file-1", "file-2"}
    assert len(statements) == 1


def test_child_query_escapes_wildcards_and_enforces_complete_scope(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    from services.knowledge.segments.application import ChildChunkListFilter

    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(_document("document-1", "workspace-1", "dataset-1"))
        session.add(_segment("segment-1", "workspace-1", "dataset-1", "document-1"))
        for position, (workspace, text) in enumerate(
            [("workspace-1", "50%_literal"), ("workspace-1", "5000literal"), ("workspace-2", "50%_literal")], start=1
        ):
            session.add(
                ChildChunk(
                    tenant_id=workspace,
                    dataset_id="dataset-1",
                    document_id="document-1",
                    segment_id="segment-1",
                    position=position,
                    content=text,
                    word_count=len(text),
                    created_by="author",
                )
            )
    repo = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    page = repo.list_child_chunks(
        DatasetRef("workspace-1", "dataset-1").document("document-1").segment("segment-1"),
        ChildChunkListFilter(keyword="%_", limit=1),
    )
    assert page is not None
    assert page.total == 1
    assert [child.content for child in page.items] == ["50%_literal"]


def test_csv_import_reports_match_persisted_segments(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    app, _, _ = indexing_probe
    cases: tuple[tuple[str, list[str], int, int | None, str | None], ...] = (
        ('segment content\r\n"first, chunk"\r\n"next\nline"\r\n', ["first, chunk", "next\nline"], 0, None, None),
        ("another column\r\n", [], 0, 1, "no data rows"),
        ('segment content\r\n""\r\n', [], 1, 2, "Content is empty"),
        ("segment content\r\n\udcff\udcfe\udc80\r\n", [], 1, 2, "UTF-8"),
        ('segment content\r\n"valid\nchunk"\r\n""\r\nlast\r\n', ["valid\nchunk", "last"], 1, 4, "Content is empty"),
        (' \t\r\ncontent\r\n\r\n"one\r\n   \r\ntwo"\r\n \t\r\n""\r\n', ["one\r\n   \r\ntwo"], 1, 8, "Content is empty"),
        ("content\nfirst\nbad\x00text\nlast\n", ["first", "last"], 1, 3, "NUL"),
        ('content\n"unterminated', [], 1, 2, "Invalid CSV"),
    )
    for csv_text, expected_content, failed, error_line, reason in cases:
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegment))
            session.get_one(Document, "document-1").word_count = 0
        result = app.import_segments(
            DatasetRef("workspace-1", "dataset-1").document("document-1"),
            actor_id="author",
            lines=csv_text.splitlines(keepends=True),
        )
        assert (result.success_count, result.failed_count) == (len(expected_content), failed)
        if reason:
            assert len(result.errors) == 1
            assert result.errors[0].row == error_line
            assert reason in result.errors[0].message
        else:
            assert not result.errors
        with sqlite_session_factory() as session:
            saved = session.scalars(select(DocumentSegment.content).order_by(DocumentSegment.position)).all()
            assert list(saved) == expected_content


def test_batch_status_and_delete_only_modify_scoped_segments(
    indexing_probe: IndexingProbe, sqlite_session_factory: sessionmaker[Session]
) -> None:
    app, repository, probe = indexing_probe
    context = RequestContext("request", None, "author", "workspace-1")
    first = app.create_segment(context, dataset_id="dataset-1", document_id="document-1", values={"content": "first"})
    second = app.create_segment(context, dataset_id="dataset-1", document_id="document-1", values={"content": "second"})
    with sqlite_session_factory.begin() as session:
        session.add(_segment("foreign", "workspace-2", "dataset-1", "document-1"))
    segment_ids = [first.data.id, second.data.id, "foreign"]
    app.change_segment_status(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_ids=segment_ids,
        action=SegmentStatusAction.DISABLE,
    )
    kind, task_args = probe.tasks[-1]
    assert kind == "disable"
    assert isinstance(task_args[0], list)
    assert set(task_args[0]) == {first.data.id, second.data.id}
    assert task_args[1:] == ("dataset-1", "document-1")
    with sqlite_session_factory() as session:
        first_row = session.get(DocumentSegment, first.data.id)
        assert first_row is not None
        assert first_row.enabled is False
        foreign_row = session.get(DocumentSegment, "foreign")
        assert foreign_row is not None
        assert foreign_row.enabled is True
    app.delete_segments(context, dataset_id="dataset-1", document_id="document-1", segment_ids=segment_ids)
    with sqlite_session_factory() as session:
        assert session.get(DocumentSegment, first.data.id) is None
        assert session.get(DocumentSegment, second.data.id) is None
        assert session.get(DocumentSegment, "foreign") is not None
        document = session.get(Document, "document-1")
        assert document is not None
        assert document.word_count == 0


def test_status_publish_accepted_then_error_restores_state_and_same_action_retries(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_dataset("dataset-1", "workspace-1"))
        session.add(_document("document-1", "workspace-1", "dataset-1"))
        session.add(_segment("segment-1", "workspace-1", "dataset-1", "document-1"))

    accepted: list[tuple[object, ...]] = []

    def disable(*args: object) -> None:
        accepted.append(args)
        if len(accepted) == 1:
            raise RuntimeError("broker accepted before disconnect")

    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    gateway = SegmentIndexingGateway(
        segments=repository,
        uploads=SQLAlchemyKnowledgeUploadRepository(session_factory=sqlite_session_factory),
        redis=IndexRedisStub(),
        new_session=sqlite_session_factory,
        delete_task=lambda *_args: None,
        enable_task=lambda *_args: None,
        disable_task=disable,
    )
    application = _application(sqlite_session_factory, indexing=gateway)
    context = RequestContext("request", None, "account-1", "workspace-1")

    with pytest.raises(SegmentStatusUpdateError, match="broker accepted"):
        application.change_segment_status(
            context,
            dataset_id="dataset-1",
            document_id="document-1",
            segment_ids=("segment-1",),
            action=SegmentStatusAction.DISABLE,
        )

    with sqlite_session_factory() as session:
        restored = session.get(DocumentSegment, "segment-1")
        assert restored is not None
        assert restored.enabled is True
        assert restored.disabled_at is None
        assert restored.disabled_by is None

    application.change_segment_status(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_ids=("segment-1",),
        action=SegmentStatusAction.DISABLE,
    )

    with sqlite_session_factory() as session:
        disabled = session.get(DocumentSegment, "segment-1")
        assert disabled is not None
        assert disabled.enabled is False
        assert disabled.disabled_by == "account-1"
        assert disabled.disabled_at is not None
        assert disabled.disabled_at.microsecond == 0
    assert accepted == [
        (["segment-1"], "dataset-1", "document-1"),
        (["segment-1"], "dataset-1", "document-1"),
    ]


@pytest.mark.parametrize("technique", [IndexTechniqueType.ECONOMY, IndexTechniqueType.HIGH_QUALITY])
def test_child_regeneration_reuses_splitter_outside_transaction(
    segment_update: Callable[..., SegmentDetail],
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    technique: IndexTechniqueType,
) -> None:
    import json

    from core.rag.datasource.keyword.jieba import jieba as jieba_module
    from core.rag.datasource.keyword.jieba.jieba import Jieba
    from core.rag.index_processor.processor.parent_child_index_processor import ParentChildIndexProcessor
    from models.dataset import DatasetProcessRule
    from models.enums import ProcessRuleMode
    from tests.helpers.unit.config_override import apply_config_overrides

    app, repository, probe = indexing_probe
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        dataset.indexing_technique = technique
        dataset.embedding_model_provider = "provider"
        rule = DatasetProcessRule(
            dataset_id="dataset-1",
            mode=ProcessRuleMode.HIERARCHICAL,
            rules=json.dumps({"parent_mode": "full-doc", "subchunk_segmentation": {"max_tokens": 100}}),
            created_by="author",
        )
        session.add(rule)
        document = session.get(Document, "document-1")
        assert document is not None
        document.doc_form = IndexStructureType.PARENT_CHILD_INDEX
        document.dataset_process_rule_id = rule.id

    class KeywordExtractor:
        def extract_keywords(self, text: str, _keyword_number: int = 10) -> set[str]:
            return {text}

    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", KeywordExtractor)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE="database")

    def hits(term: str) -> list[str]:
        with sqlite_session_factory() as session:
            dataset = session.get(Dataset, "dataset-1")
            assert dataset is not None
            return [result.page_content for result in Jieba(dataset).search(term, session=session)]

    def split(_self, document: IndexDocument, _rule, _mode, _model) -> list[ChildDocument]:
        assert not probe.active_transactions
        return [
            ChildDocument(
                page_content=document.page_content, metadata={"doc_id": document.page_content, "doc_hash": "hash"}
            )
        ]

    monkeypatch.setattr(ParentChildIndexProcessor, "split_child_nodes", split)
    context = RequestContext("request", None, "author", "workspace-1")
    created = app.create_segment(context, dataset_id="dataset-1", document_id="document-1", values={"content": "first"})
    assert created.data.status == "completed"
    assert hits("first") == ["first"]
    updated = segment_update(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id=created.data.id,
        values={"content": "second", "regenerate_child_chunks": True},
    )
    assert updated.data.status == "completed"
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1").segment(created.data.id)
    children = repository.get_children(ref)
    assert children is not None
    assert [child.data.content for child in children] == ["second"]
    assert hits("first") == []
    assert hits("second") == ["second"]


def test_summary_updates_preserve_generation_and_manual_edit_rules(
    segment_update: Callable[..., SegmentDetail],
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, repository, _ = indexing_probe
    context = RequestContext("request", None, "author", "workspace-1")
    calls: list[str] = []

    def generate(_tenant_id: str, text: str, _setting: object, **_kwargs: object) -> tuple[str, LLMUsage]:
        calls.append(text)
        return "new summary", LLMUsage.empty_usage()

    monkeypatch.setattr(ParagraphIndexProcessor, "generate_summary_from_inputs", staticmethod(generate))
    cases: tuple[tuple[str, str | None, bool, str | None, bool], ...] = (
        ("new text", "old summary", True, "new summary", True),
        ("new text", None, True, "new summary", True),
        ("old text", "old summary", True, "old summary", False),
        ("new text", "manual summary", True, "manual summary", False),
        ("new text", "", True, None, False),
        ("new text", " \n\t ", True, None, False),
        ("new text", "old summary", False, "old summary", False),
        ("new text", None, False, "old summary", False),
    )
    for content, submitted_summary, summary_enabled, expected_summary, generated in cases:
        calls.clear()
        created = app.create_segment(
            context, dataset_id="dataset-1", document_id="document-1", values={"content": "old text"}
        )
        reference = DatasetRef("workspace-1", "dataset-1").document("document-1").segment(created.data.id)
        repository.save_summary(reference, "old summary")
        with sqlite_session_factory.begin() as session:
            dataset = session.get(Dataset, "dataset-1")
            assert dataset is not None
            dataset.summary_index_setting = {
                "enable": summary_enabled,
                "model_name": "llm-model",
                "model_provider_name": "provider",
            }
        updated = segment_update(
            context,
            dataset_id="dataset-1",
            document_id="document-1",
            segment_id=created.data.id,
            values={"content": content, "summary": submitted_summary},
        )
        assert calls == ([content] if generated else [])
        assert updated.data.summary == expected_summary


def test_automatic_summary_keeps_knowledge_credit_attribution(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, repository, _ = indexing_probe
    context = RequestContext("request", None, "author", "workspace-1")
    created = app.create_segment(
        context, dataset_id="dataset-1", document_id="document-1", values={"content": "old text"}
    )
    reference = DatasetRef("workspace-1", "dataset-1").document("document-1").segment(created.data.id)
    repository.save_summary(reference, "old summary")
    setting: SummaryIndexSettingDict = {"enable": True, "model_name": "llm-model", "model_provider_name": "provider"}
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        dataset.summary_index_setting = setting
    metadata: list[Mapping[str, object] | None] = []

    class ModelProbe:
        credentials: dict[str, str] = {}

        @property
        def model_type_instance(self) -> "ModelProbe":
            return self

        def get_model_schema(self, _name: str, _credentials: object) -> None:
            return None

        def get_text_embedding_num_tokens(self, texts: Sequence[str]) -> list[int]:
            return [len(text) for text in texts]

        def invoke_llm(self, **_kwargs: object) -> LLMResult:
            metadata.append(get_credit_usage_metadata())
            return LLMResult(
                model="llm-model", message=AssistantPromptMessage(content="new summary"), usage=LLMUsage.empty_usage()
            )

        def get_model_instance(self, **_kwargs: object) -> "ModelProbe":
            return self

    monkeypatch.setattr(ModelManager, "for_tenant", lambda **_kwargs: ModelProbe())
    # Both public summary entry points must preserve the credit-usage context.
    with sqlite_session_factory() as session:
        ParagraphIndexProcessor.generate_summary("workspace-1", "old text", setting, session=session)
    assert metadata.pop() == {"created_by": CreditUsageCreatedBy.KNOWLEDGE_INDEXING}
    updated = app.update_segment(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id=created.data.id,
        values={"content": "new text"},
    )
    assert updated.data.summary == "new summary"
    assert metadata == [{"created_by": CreditUsageCreatedBy.KNOWLEDGE_INDEXING}]
    assert get_credit_usage_metadata() is None


@pytest.mark.parametrize("storage_type", ["database", "file"])
def test_economy_index_shares_persistence_with_existing_keyword_calls(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    storage_type: str,
) -> None:
    from core.rag.datasource.keyword.jieba import jieba as jieba_module
    from core.rag.datasource.keyword.keyword_factory import Keyword
    from repositories.knowledge import keyword_table_repository as table_module
    from tests.helpers.unit.config_override import apply_config_overrides

    app, repository, probe = indexing_probe
    reads: list[str] = []
    writes: list[str] = []

    class FileStorageProbe:
        def load_once(self, key: str) -> bytes:
            assert not probe.active_transactions
            reads.append(key)
            return (tmp_path / key).read_bytes()

        def exists(self, key: str) -> bool:
            assert not probe.active_transactions
            return (tmp_path / key).exists()

        def save(self, key: str, data: bytes) -> None:
            assert not probe.active_transactions
            writes.append(key)
            path = tmp_path / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        def delete(self, key: str) -> None:
            assert not probe.active_transactions
            (tmp_path / key).unlink()

    class KeywordExtractor:
        def extract_keywords(self, text: str, _keyword_number: int = 10) -> set[str]:
            assert not probe.active_transactions
            return set(text.split())

    storage = FileStorageProbe()
    monkeypatch.setattr(jieba_module, "storage", storage)
    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", KeywordExtractor)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE=storage_type)
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        dataset.indexing_technique = IndexTechniqueType.ECONOMY
    context = RequestContext("request", None, "author", "workspace-1")
    first = app.create_segment(
        context, dataset_id="dataset-1", document_id="document-1", values={"content": "initial 中文"}
    )
    second = app.create_segment(
        context, dataset_id="dataset-1", document_id="document-1", values={"content": "other", "keywords": ["manual"]}
    )
    updated = app.update_segment(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id=first.data.id,
        values={"content": "replacement"},
    )
    assert first.data.status == second.data.status == updated.data.status == "completed"
    assert first.data.index_node_id is not None
    assert second.data.index_node_id is not None
    assert set(first.data.keywords or ()) == {"initial", "中文"}
    assert second.data.keywords == ("manual",)
    assert updated.data.keywords == ("replacement",)
    dataset_ref = DatasetRef("workspace-1", "dataset-1")
    source_type, data = repository.get_keyword_table(dataset_ref)
    payload = table_module.load_keyword_table(
        storage=storage, tenant_id="workspace-1", dataset_id="dataset-1", storage_type=source_type, data=data
    )
    assert payload is not None
    assert payload["__data__"]["table"] == {
        "replacement": {first.data.index_node_id},
        "manual": {second.data.index_node_id},
    }
    if storage_type == "database":
        assert reads == writes == []
    else:
        assert writes == ["keyword_files/workspace-1/dataset-1.txt"] * 3

    # The existing session-taking API must consume the exact payload written by
    # the repository-backed path. Only that existing API retains caller sessions.
    class SessionFileStorage:
        def load_once(self, key: str) -> bytes:
            return (tmp_path / key).read_bytes()

        def exists(self, key: str) -> bool:
            return (tmp_path / key).exists()

        def save(self, key: str, data: bytes) -> None:
            (tmp_path / key).write_bytes(data)

        def delete(self, key: str) -> None:
            (tmp_path / key).unlink()

    session_storage = SessionFileStorage()
    monkeypatch.setattr(jieba_module, "storage", session_storage)
    monkeypatch.setattr(jieba_module, "redis_client", IndexRedisStub())
    with sqlite_session_factory() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        keyword = Keyword(dataset)
        assert keyword.text_exists(first.data.index_node_id, session=session)
        assert keyword.text_exists(second.data.index_node_id, session=session)
        keyword.delete_by_ids([first.data.index_node_id], session)
        session.commit()
    source_type, data = repository.get_keyword_table(dataset_ref)
    payload = table_module.load_keyword_table(
        storage=session_storage, tenant_id="workspace-1", dataset_id="dataset-1", storage_type=source_type, data=data
    )
    assert payload is not None
    assert payload["__data__"]["table"] == {"manual": {second.data.index_node_id}}


def test_summary_generation_failure_preserves_the_completed_segment(
    segment_update: Callable[..., SegmentDetail],
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from models.dataset import DocumentSegmentSummary

    app, repository, probe = indexing_probe
    context = RequestContext("request", None, "author", "workspace-1")
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        dataset.summary_index_setting = {"enable": True, "model_name": "model", "model_provider_name": "provider"}

    for generated_summary in (None, "", " \n\t "):
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegmentSummary))
            session.execute(delete(DocumentSegment))
        probe.deleted_ids.clear()
        created = app.create_segment(
            context, dataset_id="dataset-1", document_id="document-1", values={"content": "original"}
        )
        reference = DatasetRef("workspace-1", "dataset-1").document("document-1").segment(created.data.id)
        repository.save_summary(reference, "original summary")
        with sqlite_session_factory.begin() as session:
            summary = session.scalar(select(DocumentSegmentSummary))
            assert summary is not None
            summary.summary_index_node_id = "original-summary-node"

        def generate(*_args: object, value: str | None = generated_summary, **_kwargs: object) -> tuple[str, LLMUsage]:
            assert not probe.active_transactions
            if value is not None:
                return value, LLMUsage.empty_usage()
            raise RuntimeError("LLM unavailable")

        monkeypatch.setattr(ParagraphIndexProcessor, "generate_summary_from_inputs", staticmethod(generate))
        updated = segment_update(
            context,
            dataset_id="dataset-1",
            document_id="document-1",
            segment_id=created.data.id,
            values={"content": "replacement", "summary": "original summary"},
        )
        assert updated.data.content == "replacement"
        assert updated.data.enabled is True
        assert updated.data.status == "completed"
        assert updated.data.summary == "original summary"
        assert "original-summary-node" not in probe.deleted_ids
        with sqlite_session_factory() as session:
            summary = session.scalar(select(DocumentSegmentSummary))
            assert summary is not None
            assert summary.status == "error"
            assert summary.summary_index_node_id == "original-summary-node"
            assert summary.error == (
                "Generated summary is empty" if generated_summary is not None else "LLM unavailable"
            )


def test_summary_commit_retries_use_fresh_sessions_and_persist_outcome(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Require fresh retry sessions while leaving unrelated background sleeps intact.

    Pre: failed commits are controlled by this test's session listener. Post:
    only the summary adapter uses the captured retry clock; global time.sleep
    stays unchanged and all transaction/backoff/outcome assertions still apply.
    """
    from models.dataset import DocumentSegmentSummary
    from services.knowledge.summaries import adapters as summary_module

    app, _, probe = indexing_probe
    context = RequestContext("request", None, "author", "workspace-1")
    attempts: list[Session] = []
    delays: list[float] = []
    current_limit = 0

    def fail_summary_commit(session: Session) -> None:
        if any(
            isinstance(record, DocumentSegmentSummary) and record.status == SummaryStatus.COMPLETED
            for record in session.new | session.dirty
        ):
            attempts.append(session)
            if len(attempts) <= current_limit:
                raise ConnectionError("connection lost before commit")

    def wait(seconds: float) -> None:
        assert not probe.active_transactions
        delays.append(seconds)

    # Replace only the adapter's backoff so other threads keep their own sleep.
    monkeypatch.setattr(summary_module, "sleep", wait)
    for failed_commits in (1, 2, 3):
        current_limit = failed_commits
        attempts.clear()
        delays.clear()
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegmentSummary))
            session.execute(delete(DocumentSegment))
        created = app.create_segment(
            context, dataset_id="dataset-1", document_id="document-1", values={"content": "original"}
        )
        event.listen(sqlite_session_factory.class_, "before_commit", fail_summary_commit)
        try:
            updated = app.update_segment(
                context,
                dataset_id="dataset-1",
                document_id="document-1",
                segment_id=created.data.id,
                values={"content": "original", "summary": "manual summary"},
            )
            assert updated.data.status == "completed"
            assert updated.data.enabled is True
            assert not probe.active_transactions
        finally:
            event.remove(sqlite_session_factory.class_, "before_commit", fail_summary_commit)
            for session in attempts:
                session.close()

        assert len(attempts) == min(failed_commits + 1, 3)
        assert len({id(session) for session in attempts}) == len(attempts)
        assert delays == [2.0, 4.0][: min(failed_commits, 2)]
        with sqlite_session_factory() as session:
            summary = session.scalar(select(DocumentSegmentSummary))
            assert summary is not None
            assert summary.summary_content == "manual summary"
            if failed_commits < 3:
                assert summary.status == SummaryStatus.COMPLETED
                assert summary.summary_index_node_id is not None
                assert summary.summary_index_node_hash is not None
                assert summary.error is None
            else:
                assert summary.status == SummaryStatus.ERROR
                assert summary.error == "Vectorization failed: connection lost before commit"


def test_summary_noop_does_not_open_a_database_transaction(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    from services.knowledge.segments.indexing import SegmentIndexingGateway

    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    gateway = SegmentIndexingGateway(
        segments=repository,
        uploads=SQLAlchemyKnowledgeUploadRepository(session_factory=sqlite_session_factory),
        redis=IndexRedisStub(),
        new_session=sqlite_session_factory,
        delete_task=lambda *_args: None,
        enable_task=lambda *_args: None,
        disable_task=lambda *_args: None,
    )
    engine = sqlite_session_factory.kw["bind"]
    connections: list[Connection] = []
    record_connection = connections.append
    event.listen(engine, "begin", record_connection)
    try:
        gateway.update_summary(
            DatasetRef("workspace-1", "dataset-1").document("document-1").segment("segment-1"),
            summary=None,
            content_changed=False,
        )
    finally:
        event.remove(engine, "begin", record_connection)
    assert connections == []


def _persist_index_batch(
    session_factory: sessionmaker[Session], *, doc_form: IndexStructureType = IndexStructureType.PARAGRAPH_INDEX
) -> None:
    with session_factory.begin() as session:
        document = session.get(Document, "document-1")
        assert document is not None
        document.doc_form = doc_form
        for position, content in enumerate(("first", "second"), start=1):
            segment = _segment(content, "workspace-1", "dataset-1", "document-1")
            segment.position = position
            segment.content = content
            segment.index_node_id = f"node-{content}"
            segment.index_node_hash = f"hash-{content}"
            session.add(segment)


@pytest.mark.parametrize("doc_form", [IndexStructureType.PARAGRAPH_INDEX, IndexStructureType.QA_INDEX])
def test_batch_index_materializes_ordered_documents_before_one_vector_write(
    indexing_probe: IndexingProbe, sqlite_session_factory: sessionmaker[Session], doc_form: IndexStructureType
) -> None:
    app, _, probe = indexing_probe
    _persist_index_batch(sqlite_session_factory, doc_form=doc_form)

    app.mutations.index_segments(
        DatasetRef("workspace-1", "dataset-1").document("document-1"), segment_ids=["second", "first"]
    )

    assert probe.batches == [("second", "first")]
    assert probe.writes == 2
    assert not probe.active_transactions


def test_batch_index_failure_persists_errors_on_every_committed_segment(
    indexing_probe: IndexingProbe, sqlite_session_factory: sessionmaker[Session]
) -> None:
    app, _, probe = indexing_probe
    _persist_index_batch(sqlite_session_factory)
    probe.fail = True

    with pytest.raises(RuntimeError, match="index unavailable"):
        app.mutations.index_segments(
            DatasetRef("workspace-1", "dataset-1").document("document-1"), segment_ids=["first", "second"]
        )

    with sqlite_session_factory() as session:
        segments = session.scalars(select(DocumentSegment)).all()
        assert len(segments) == 2
        assert all(segment.status == "error" and not segment.enabled for segment in segments)
        assert all(segment.error == "index unavailable" and segment.disabled_at is not None for segment in segments)


def test_batch_index_validates_every_segment_owner_before_external_io(
    indexing_probe: IndexingProbe, sqlite_session_factory: sessionmaker[Session]
) -> None:
    app, _, probe = indexing_probe
    _persist_index_batch(sqlite_session_factory)
    for owner_field, original in (
        ("tenant_id", "workspace-1"),
        ("dataset_id", "dataset-1"),
        ("document_id", "document-1"),
    ):
        with sqlite_session_factory.begin() as session:
            foreign = session.get(DocumentSegment, "second")
            assert foreign is not None
            setattr(foreign, owner_field, "foreign-owner")

        with pytest.raises(LookupError, match="Segment no longer exists"):
            app.mutations.index_segments(
                DatasetRef("workspace-1", "dataset-1").document("document-1"), segment_ids=["first", "second"]
            )

        assert not probe.batches
        with sqlite_session_factory.begin() as session:
            foreign = session.get(DocumentSegment, "second")
            assert foreign is not None
            assert foreign.status == "completed"
            setattr(foreign, owner_field, original)


def test_batch_index_preserves_owned_attachments(
    indexing_probe: IndexingProbe, sqlite_session_factory: sessionmaker[Session]
) -> None:
    app, _, probe = indexing_probe
    _persist_index_batch(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        dataset.is_multimodal = True
        session.add_all([_upload("owned", "workspace-1", "image.png"), _upload("foreign", "workspace-2", "other.png")])
        for file_id in ("owned", "foreign"):
            session.add(
                SegmentAttachmentBinding(
                    tenant_id="workspace-1",
                    dataset_id="dataset-1",
                    document_id="document-1",
                    segment_id="first",
                    attachment_id=file_id,
                )
            )

    app.mutations.index_segments(
        DatasetRef("workspace-1", "dataset-1").document("document-1"), segment_ids=["first", "second"]
    )

    assert probe.writes == 3
    with sqlite_session_factory() as session:
        assert len(session.scalars(select(SegmentAttachmentBinding)).all()) == 2


def test_batch_index_keeps_manual_keywords_aligned_with_segments(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.rag.datasource.keyword.jieba import jieba as jieba_module
    from tests.helpers.unit.config_override import apply_config_overrides

    app, _, probe = indexing_probe
    _persist_index_batch(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        dataset.indexing_technique = IndexTechniqueType.ECONOMY

    class Extractor:
        def extract_keywords(self, text: str, _keyword_number: int = 10) -> set[str]:
            assert not probe.active_transactions
            return {text}

    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", Extractor)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE="database")
    app.mutations.index_segments(
        DatasetRef("workspace-1", "dataset-1").document("document-1"),
        segment_ids=["second", "first"],
        keywords_list=[["manual"], None],
    )

    with sqlite_session_factory() as session:
        assert {s.id: s.keywords for s in session.scalars(select(DocumentSegment))} == {
            "first": ["first"],
            "second": ["manual"],
        }
    assert not probe.batches


@pytest.mark.parametrize("technique", [IndexTechniqueType.ECONOMY, IndexTechniqueType.HIGH_QUALITY])
def test_batch_parent_child_index_uses_shared_splitter_without_open_transactions(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    technique: IndexTechniqueType,
) -> None:
    from core.rag.datasource.keyword.jieba import jieba as jieba_module
    from core.rag.datasource.keyword.jieba.jieba import Jieba
    from core.rag.index_processor.processor.parent_child_index_processor import ParentChildIndexProcessor
    from models.dataset import DatasetProcessRule
    from models.enums import ProcessRuleMode
    from tests.helpers.unit.config_override import apply_config_overrides

    app, repository, probe = indexing_probe
    _persist_index_batch(sqlite_session_factory, doc_form=IndexStructureType.PARENT_CHILD_INDEX)
    with sqlite_session_factory.begin() as session:
        rule = DatasetProcessRule(
            dataset_id="dataset-1",
            mode=ProcessRuleMode.HIERARCHICAL,
            rules='{"parent_mode":"full-doc","subchunk_segmentation":{"max_tokens":100}}',
            created_by="author",
        )
        session.add(rule)
        document = session.get(Document, "document-1")
        dataset = session.get(Dataset, "dataset-1")
        assert document is not None
        assert dataset is not None
        dataset.indexing_technique = technique
        dataset.embedding_model_provider = "provider"
        document.dataset_process_rule_id = rule.id

    checking_indexing = True

    class KeywordExtractor:
        def extract_keywords(self, text: str, _keyword_number: int = 10) -> set[str]:
            if checking_indexing:
                assert not probe.active_transactions
            return {text}

    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", KeywordExtractor)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE="database")

    def split(_self, document: IndexDocument, _rule, _mode, _model) -> list[ChildDocument]:
        assert not probe.active_transactions
        return [
            ChildDocument(
                page_content=document.page_content, metadata={"doc_id": document.page_content, "doc_hash": "hash"}
            )
        ]

    monkeypatch.setattr(ParentChildIndexProcessor, "split_child_nodes", split)
    document_ref = DatasetRef("workspace-1", "dataset-1").document("document-1")
    app.mutations.index_segments(document_ref, segment_ids=["first", "second"])
    checking_indexing = False

    assert probe.batches == ([("first",), ("second",)] if technique == IndexTechniqueType.HIGH_QUALITY else [])
    for segment_id in ("first", "second"):
        children = repository.get_children(document_ref.segment(segment_id))
        assert children is not None
        assert len(children) == 1
        assert children[0].data.content == segment_id
        with sqlite_session_factory() as session:
            dataset = session.get(Dataset, "dataset-1")
            assert dataset is not None
            hits = Jieba(dataset).search(segment_id, session=session)
            assert [hit.page_content for hit in hits] == [segment_id]


@pytest.mark.parametrize("technique", [IndexTechniqueType.ECONOMY, IndexTechniqueType.HIGH_QUALITY])
def test_child_crud_keeps_keyword_index_in_sync(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    technique: IndexTechniqueType,
) -> None:
    from core.rag.datasource.keyword.jieba import jieba as jieba_module
    from core.rag.datasource.keyword.jieba.jieba import Jieba
    from tests.helpers.unit.config_override import apply_config_overrides

    app, _, probe = indexing_probe
    _persist_index_batch(sqlite_session_factory, doc_form=IndexStructureType.PARENT_CHILD_INDEX)
    with sqlite_session_factory.begin() as session:
        dataset = session.get(Dataset, "dataset-1")
        assert dataset is not None
        dataset.indexing_technique = technique

    class KeywordExtractor:
        def extract_keywords(self, text: str, _keyword_number: int = 10) -> set[str]:
            assert probe.child_publication_depth == 0
            return set(text.split())

    monkeypatch.setattr(jieba_module, "JiebaKeywordTableHandler", KeywordExtractor)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE="database")

    def hits(term: str) -> list[str]:
        with sqlite_session_factory() as session:
            dataset = session.get(Dataset, "dataset-1")
            assert dataset is not None
            return [result.page_content for result in Jieba(dataset).search(term, session=session)]

    context = RequestContext("request", None, "author", "workspace-1")
    first = app.create_child_chunk(
        context, dataset_id="dataset-1", document_id="document-1", segment_id="first", content="alpha"
    )
    second = app.create_child_chunk(
        context, dataset_id="dataset-1", document_id="document-1", segment_id="first", content="beta"
    )
    assert hits("alpha") == ["alpha"]
    assert hits("beta") == ["beta"]

    app.update_child_chunk(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="first",
        child_chunk_id=first.id,
        content="gamma",
    )
    assert hits("alpha") == []
    assert hits("gamma") == ["gamma"]

    updated = app.update_child_chunks(
        context,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="first",
        chunks=[ChildChunkUpdateArgs(id=first.id, content="delta"), ChildChunkUpdateArgs(content="epsilon")],
    )
    assert hits("beta") == []
    assert hits("gamma") == []
    assert hits("delta") == ["delta"]
    assert hits("epsilon") == ["epsilon"]
    with sqlite_session_factory() as session:
        assert session.get(ChildChunk, second.id) is None

    for item in updated:
        app.delete_child_chunk(
            context, dataset_id="dataset-1", document_id="document-1", segment_id="first", child_chunk_id=item.id
        )
    assert hits("delta") == []
    assert hits("epsilon") == []
    if technique == IndexTechniqueType.ECONOMY:
        assert probe.writes == 0


def test_child_keywords_are_published_when_commit_succeeds_but_acknowledgement_fails(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Publish both vectors and keywords when a reread confirms the child commit really succeeded."""
    from core.rag.datasource.keyword.jieba.jieba import Jieba
    from tests.helpers.unit.config_override import apply_config_overrides

    app, _, probe = indexing_probe
    _persist_index_batch(sqlite_session_factory, doc_form=IndexStructureType.PARENT_CHILD_INDEX)
    apply_config_overrides(monkeypatch, KEYWORD_DATA_SOURCE_TYPE="database")
    child_writers: set[Session] = set()

    def remember_child_write(session: Session, _context: object, _instances: object) -> None:
        """Mark sessions adding a child so unrelated transactions are left untouched."""
        if any(isinstance(row, ChildChunk) for row in session.new):
            child_writers.add(session)

    def lose_acknowledgement(session: Session) -> None:
        """Simulate a connection error after the real child commit, not before it."""
        if session in child_writers:
            child_writers.remove(session)
            raise RuntimeError("child commit acknowledgement lost")

    event.listen(sqlite_session_factory.class_, "before_flush", remember_child_write)
    event.listen(sqlite_session_factory.class_, "after_commit", lose_acknowledgement)
    try:
        child = app.create_child_chunk(
            RequestContext("request", None, "author", "workspace-1"),
            dataset_id="dataset-1",
            document_id="document-1",
            segment_id="first",
            content="alpha",
        )
    finally:
        event.remove(sqlite_session_factory.class_, "after_commit", lose_acknowledgement)
        event.remove(sqlite_session_factory.class_, "before_flush", remember_child_write)

    with sqlite_session_factory() as session:
        dataset = session.get_one(Dataset, "dataset-1")
        persisted = session.get_one(ChildChunk, child.id)
        hits = Jieba(dataset).search("alpha", session=session)
        assert [hit.metadata["doc_id"] for hit in hits] == [persisted.index_node_id]
    assert probe.writes == 1
    assert not probe.deleted_ids


def test_child_keyword_error_does_not_revert_committed_child_or_vector(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report a keyword publication failure without rolling back the already committed child."""
    from core.rag.datasource.keyword.jieba.jieba import JiebaKeywordTableHandler
    from services.knowledge.segments.application import ChildChunkIndexingApplicationError

    app, repository, probe = indexing_probe
    _persist_index_batch(sqlite_session_factory, doc_form=IndexStructureType.PARENT_CHILD_INDEX)

    def fail_keyword_extraction(_handler: JiebaKeywordTableHandler, _text: str, _count: int) -> set[str]:
        """Fail the keyword path after verifying the child transaction released its locks."""
        assert probe.child_publication_depth == 0
        raise RuntimeError("keyword extraction unavailable")

    monkeypatch.setattr(JiebaKeywordTableHandler, "extract_keywords", fail_keyword_extraction)
    with pytest.raises(ChildChunkIndexingApplicationError, match="keyword extraction unavailable"):
        app.create_child_chunk(
            RequestContext("request", None, "author", "workspace-1"),
            dataset_id="dataset-1",
            document_id="document-1",
            segment_id="first",
            content="alpha",
        )
    ref = DatasetRef("workspace-1", "dataset-1").document("document-1").segment("first")
    children = repository.get_children(ref)
    assert children is not None
    assert [child.data.content for child in children] == ["alpha"]
    assert probe.writes == 1
    assert not probe.deleted_ids


def test_retrieval_snapshot_authorizes_complete_current_owner_chain(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    cases: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("valid", ("segment-1",)),
        ("dataset_tenant", ()),
        ("document_tenant", ()),
        ("document_dataset", ()),
        ("document_status", ()),
        ("document_disabled", ()),
        ("document_archived", ()),
        ("segment_tenant", ()),
        ("segment_dataset", ()),
        ("segment_status", ()),
        ("segment_disabled", ()),
    )
    for owner_change, expected_ids in cases:
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegment))
            session.execute(delete(Document))
            session.execute(delete(Dataset))
            dataset = _dataset("dataset-1", "workspace-1")
            document = _document("document-1", "workspace-1", "dataset-1")
            document.indexing_status = IndexingStatus.COMPLETED
            segment = _segment("segment-1", "workspace-1", "dataset-1", "document-1")
            segment.index_node_id = "node-1"
            if owner_change == "dataset_tenant":
                dataset.tenant_id = "other-workspace"
            elif owner_change == "document_tenant":
                document.tenant_id = "other-workspace"
            elif owner_change == "document_dataset":
                document.dataset_id = "other-dataset"
            elif owner_change == "document_status":
                document.indexing_status = IndexingStatus.ERROR
            elif owner_change == "document_disabled":
                document.enabled = False
            elif owner_change == "document_archived":
                document.archived = True
            elif owner_change == "segment_tenant":
                segment.tenant_id = "other-workspace"
            elif owner_change == "segment_dataset":
                segment.dataset_id = "other-dataset"
            elif owner_change == "segment_status":
                segment.status = SegmentStatus.ERROR
            elif owner_change == "segment_disabled":
                segment.enabled = False
            session.add_all([dataset, document, segment])

        snapshot = repository.get_retrieval_snapshot(
            DatasetRef("workspace-1", "dataset-1"),
            node_pairs=(("document-1", "node-1"),),
            summary_pairs=(),
            attachment_pairs=(),
        )

        assert tuple(segment.id for segment in snapshot.segments) == expected_ids
        assert snapshot.children == ()
        assert snapshot.attachments == ()
        assert snapshot.summaries == {}


def test_segment_update_rechecks_queued_document_under_row_lock(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    document = _document("document-1", "workspace-1", "dataset-1")
    segment = _segment("segment-1", "workspace-1", "dataset-1", "document-1")
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document, segment])
    repository = SQLAlchemySegmentRepository(session_factory=sqlite_session_factory)
    segment_ref = DatasetRef("workspace-1", "dataset-1").document("document-1").segment("segment-1")

    for status in (IndexingStatus.WAITING, IndexingStatus.PARSING, IndexingStatus.SPLITTING, IndexingStatus.INDEXING):
        with sqlite_session_factory.begin() as session:
            session.get_one(Document, document.id).indexing_status = status
        with pytest.raises(SegmentDocumentMutationBusyError):
            repository.save_segment(segment_ref, {"content": "must not publish"})
        with sqlite_session_factory() as session:
            assert session.get_one(DocumentSegment, segment.id).content == "content"


def test_partial_qa_update_preserves_answer_and_document_word_count(
    indexing_probe: IndexingProbe,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    application, _, _ = indexing_probe
    with sqlite_session_factory.begin() as session:
        session.get_one(Document, "document-1").doc_form = IndexStructureType.QA_INDEX
    context = RequestContext("request", None, "author", "workspace-1")
    cases: tuple[tuple[dict[str, object], str], ...] = (
        ({"answer": "new answer"}, "new answer"),
        ({"content": "new question", "answer": "new answer"}, "new answer"),
        ({"content": "new question"}, "answer"),
        ({"keywords": ["keyword"]}, "answer"),
    )
    for values, answer in cases:
        with sqlite_session_factory.begin() as session:
            session.execute(delete(DocumentSegment))
            session.get_one(Document, "document-1").word_count = 0
        created = application.create_segment(
            context,
            dataset_id="dataset-1",
            document_id="document-1",
            values={"content": "question", "answer": "answer"},
        )
        updated = application.update_segment(
            context,
            dataset_id="dataset-1",
            document_id="document-1",
            segment_id=created.data.id,
            values=values,
        )
        assert updated.data.content == values.get("content", "question")
        assert updated.data.answer == answer
        with sqlite_session_factory() as session:
            segment = session.get_one(DocumentSegment, created.data.id)
            document = session.get_one(Document, "document-1")
            assert segment.word_count == len(segment.content) + len(answer)
            assert document.word_count == segment.word_count
            if "content" in values or "answer" in values:
                assert segment.tokens == segment.word_count
