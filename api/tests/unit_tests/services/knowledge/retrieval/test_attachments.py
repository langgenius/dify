"""Published applications sign admin-uploaded images only through valid knowledge bindings."""

from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import Engine, delete, event, select
from sqlalchemy.dialects import mysql, postgresql
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker
from sqlalchemy.sql.selectable import Select

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.file_access import FileAccessScope, bind_file_access_scope, get_current_file_access_scope
from enums.creator import CreatorUserRole
from enums.knowledge import IndexStructureType
from extensions.storage.storage_type import StorageType
from models.dataset import Dataset, Document, DocumentSegment, DocumentSegmentSummary, SegmentAttachmentBinding
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus, SummaryStatus
from models.model import UploadFile
from models.tools import ToolFile
from repositories.knowledge.retrieval import retrieval_hits
from repositories.knowledge.retrieval.retrieval_source_repository import (
    SQLAlchemyRetrievalRepository,
    expand_attachment_document_filter,
)
from services.knowledge.entities.document import Document as RagDocument
from services.knowledge.retrieval import finalization as retrieval_finalization
from services.knowledge.retrieval.finalization import KnowledgeRetrievalFinalizer
from services.knowledge.retrieval.records import segment_score


@pytest.fixture
def graph(sqlite_session: Session) -> tuple[Dataset, Document, DocumentSegment, dict[str, str]]:
    dataset = Dataset(id=str(uuid4()), tenant_id=str(uuid4()), name="Dataset", created_by="admin")
    document = Document(
        id=str(uuid4()),
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="batch",
        name="Document",
        created_from=DocumentCreatedFrom.WEB,
        created_by="admin",
        doc_form=IndexStructureType("text_model"),
        doc_metadata={},
        indexing_status=IndexingStatus.COMPLETED,
    )
    segment = DocumentSegment(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=1,
        content="",
        word_count=1,
        tokens=1,
        created_by="admin",
        index_node_id=str(uuid4()),
        index_node_hash="hash",
        status=SegmentStatus.COMPLETED,
    )
    file_ids: dict[str, str] = {}
    for kind in ("valid", "unbound", "tenant", "file_tenant", "dataset", "document", "segment"):
        upload = UploadFile(
            tenant_id=str(uuid4()) if kind == "file_tenant" else dataset.tenant_id,
            storage_type=StorageType.LOCAL,
            key=f"{kind}.png",
            name=f"{kind}.png",
            size=1,
            extension="png",
            mime_type="image/png",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="admin",
            created_at=datetime.now(UTC),
            used=True,
        )
        file_ids[kind] = upload.id
        sqlite_session.add(upload)
        if kind != "unbound":
            sqlite_session.add(
                SegmentAttachmentBinding(
                    tenant_id=str(uuid4()) if kind == "tenant" else dataset.tenant_id,
                    dataset_id=str(uuid4()) if kind == "dataset" else dataset.id,
                    document_id=str(uuid4()) if kind == "document" else document.id,
                    segment_id=str(uuid4()) if kind == "segment" else segment.id,
                    attachment_id=upload.id,
                )
            )
    segment.content = "\n".join(
        f"![{kind}](/files/{file_id}/image-preview?sign=old)" for kind, file_id in file_ids.items()
    )
    sqlite_session.add_all([dataset, document, segment])
    sqlite_session.commit()
    return dataset, document, segment, file_ids


def test_attachment_filter_expansion_uses_only_complete_current_bindings(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session: Session,
) -> None:
    dataset, document, _segment, file_ids = graph

    identities = expand_attachment_document_filter(
        session=sqlite_session,
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_ids=(document.id,),
    )

    assert identities == (document.id, file_ids["valid"])


def test_finalizer_rejects_non_attachment_candidates_outside_logical_document_filter(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dataset, document, segment, _file_ids = graph
    candidate = RagDocument(
        page_content=segment.content,
        provider="dify",
        metadata={
            "doc_id": segment.index_node_id,
            "document_id": document.id,
            "dataset_id": dataset.id,
            "_retrieval_source_dataset_id": dataset.id,
            "_retrieval_allowed_document_ids": (str(uuid4()),),
            "score": 1.0,
        },
    )

    result = KnowledgeRetrievalFinalizer(
        repository=SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
    ).finalize_response(
        candidates=[candidate],
        tenant_id=dataset.tenant_id,
        dataset_ids=[dataset.id],
        top_k=0,
        retriever_from="workflow",
    )

    assert result.sources == ()


def test_published_retrieval_grants_bound_images_before_signing(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dataset, document, segment, file_ids = graph
    candidates = [
        RagDocument(
            page_content=segment.content,
            provider="dify",
            metadata={
                "doc_id": segment.index_node_id,
                "document_id": document.id,
                "dataset_id": dataset.id,
                "score": 0.8,
            },
        )
    ]
    scope = FileAccessScope(
        tenant_id=dataset.tenant_id,
        user_id=str(uuid4()),
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    with bind_file_access_scope(scope):
        result = KnowledgeRetrievalFinalizer(
            repository=SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
        ).finalize_response(
            candidates=candidates,
            tenant_id=dataset.tenant_id,
            dataset_ids=[dataset.id],
            top_k=0,
            retriever_from="workflow",
        )
        assert len(result.sources) == 1
        assert [attachment.storage_key for attachment in result.attachments] == ["valid.png"]
        content = result.sources[0].content
        current_scope = get_current_file_access_scope()
        assert current_scope is not None
        assert current_scope.granted_upload_file_ids == frozenset([file_ids["valid"]])
        assert segment.id in current_scope.granted_retriever_segment_ids
    assert content is not None
    assert f"/files/{file_ids['valid']}/image-preview?timestamp=" in content
    assert "sign=old" not in content
    for kind, file_id in file_ids.items():
        if kind != "valid":
            assert f"/files/{file_id}/image-preview)" in content


def test_unselected_attachment_candidate_cannot_authorize_selected_segment_content(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dataset, document, attachment_segment, file_ids = graph
    attachment_id = file_ids["valid"]
    attachment_segment.enabled = False
    selected_segment = DocumentSegment(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=2,
        content=f"![not-owned](/files/{attachment_id}/image-preview?sign=old)",
        word_count=1,
        tokens=1,
        created_by="admin",
        index_node_id=str(uuid4()),
        index_node_hash="selected-hash",
        status=SegmentStatus.COMPLETED,
    )
    sqlite_session.add(selected_segment)
    sqlite_session.commit()

    raw_candidates = [
        RagDocument(
            page_content=selected_segment.content,
            provider="dify",
            metadata={
                "doc_id": selected_segment.index_node_id,
                "document_id": document.id,
                "dataset_id": dataset.id,
                "score": 0.9,
            },
        ),
        RagDocument(
            page_content="attachment candidate",
            provider="dify",
            metadata={
                "doc_id": attachment_id,
                "doc_type": "image",
                "document_id": document.id,
                "dataset_id": dataset.id,
                "score": 0.99,
            },
        ),
    ]
    scope = FileAccessScope(
        tenant_id=dataset.tenant_id,
        user_id=str(uuid4()),
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )

    with bind_file_access_scope(scope):
        result = KnowledgeRetrievalFinalizer(
            repository=SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
        ).finalize_response(
            candidates=raw_candidates,
            tenant_id=dataset.tenant_id,
            dataset_ids=[dataset.id],
            top_k=1,
            retriever_from="workflow",
        )
        assert len(result.sources) == 1
        content = result.sources[0].content

        current_scope = get_current_file_access_scope()
        assert current_scope is not None
        assert current_scope.granted_upload_file_ids == frozenset()
        assert current_scope.granted_retriever_segment_ids == frozenset({selected_segment.id})

    assert attachment_segment.id not in current_scope.granted_retriever_segment_ids
    assert content is not None
    assert f"/files/{attachment_id}/image-preview)" in content
    assert "timestamp=" not in content


def test_finalizer_recheck_drops_attachment_unbound_after_formatter_read(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset, document, segment, file_ids = graph
    attachment_id = file_ids["valid"]
    retained_attachment = UploadFile(
        tenant_id=dataset.tenant_id,
        storage_type=StorageType.LOCAL,
        key="retained.png",
        name="retained.png",
        size=1,
        extension="png",
        mime_type="image/png",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="admin",
        created_at=datetime.now(UTC),
        used=True,
    )
    with sqlite_session_factory.begin() as session:
        session.add(retained_attachment)
        session.add(
            SegmentAttachmentBinding(
                tenant_id=dataset.tenant_id,
                dataset_id=dataset.id,
                document_id=document.id,
                segment_id=segment.id,
                attachment_id=retained_attachment.id,
            )
        )
    candidates = [
        RagDocument(
            page_content="stale high-score attachment candidate",
            provider="dify",
            metadata={
                "doc_id": attachment_id,
                "doc_type": "image",
                "document_id": document.id,
                "dataset_id": dataset.id,
                "_retrieval_source_dataset_id": dataset.id,
                "score": 0.99,
            },
        ),
        RagDocument(
            page_content="retained low-score attachment candidate",
            provider="dify",
            metadata={
                "doc_id": retained_attachment.id,
                "doc_type": "image",
                "document_id": document.id,
                "dataset_id": dataset.id,
                "_retrieval_source_dataset_id": dataset.id,
                "score": 0.2,
            },
        ),
    ]
    format_documents = retrieval_hits.format_retrieval_documents

    def format_then_unbind(session: Session, candidates: list[RagDocument]) -> list[retrieval_hits.SegmentHit]:
        records = format_documents(session, candidates)
        assert records[0].files is not None
        assert {file["id"] for file in records[0].files} == {attachment_id, retained_attachment.id}
        session.commit()
        with sqlite_session_factory.begin() as mutation_session:
            mutation_session.execute(
                delete(SegmentAttachmentBinding).where(
                    SegmentAttachmentBinding.segment_id == segment.id,
                    SegmentAttachmentBinding.attachment_id == attachment_id,
                )
            )
        return records

    monkeypatch.setattr(
        retrieval_hits,
        "format_retrieval_documents",
        format_then_unbind,
    )
    signed_file_ids: list[str] = []

    def sign_attachment(upload_file_id: str, _extension: str) -> str:
        signed_file_ids.append(upload_file_id)
        return f"signed:{upload_file_id}"

    monkeypatch.setattr(retrieval_finalization, "sign_upload_file_preview_url", sign_attachment)
    scope = FileAccessScope(
        tenant_id=dataset.tenant_id,
        user_id=str(uuid4()),
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    with bind_file_access_scope(scope):
        result = KnowledgeRetrievalFinalizer(
            repository=SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
        ).finalize_response(
            candidates=candidates,
            tenant_id=dataset.tenant_id,
            dataset_ids=[dataset.id],
            top_k=1,
            retriever_from="workflow",
        )
        current_scope = get_current_file_access_scope()

    assert result.sources == ()
    assert signed_file_ids == []
    assert current_scope is not None
    assert current_scope.granted_upload_file_ids == frozenset()
    assert current_scope.granted_retriever_segment_ids == frozenset()
    with sqlite_session_factory() as verify_session:
        assert verify_session.get(UploadFile, attachment_id) is not None
        assert (
            verify_session.scalar(
                select(SegmentAttachmentBinding.id).where(
                    SegmentAttachmentBinding.segment_id == segment.id,
                    SegmentAttachmentBinding.attachment_id == attachment_id,
                )
            )
            is None
        )
        assert (
            verify_session.scalar(
                select(SegmentAttachmentBinding.id).where(
                    SegmentAttachmentBinding.segment_id == segment.id,
                    SegmentAttachmentBinding.attachment_id == retained_attachment.id,
                )
            )
            is not None
        )


def test_shared_attachment_hit_expands_only_current_source_dataset_bindings(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    dataset, old_document, first_segment, file_ids = graph
    attachment_id = file_ids["valid"]
    current_document = Document(
        id=str(uuid4()),
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        position=2,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="batch-current",
        name="Current owner",
        created_from=DocumentCreatedFrom.WEB,
        created_by="admin",
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
        indexing_status=IndexingStatus.COMPLETED,
    )
    current_segment = DocumentSegment(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.id,
        document_id=current_document.id,
        position=1,
        content="current owner content",
        word_count=3,
        tokens=3,
        created_by="admin",
        index_node_id=str(uuid4()),
        index_node_hash="current-hash",
        status=SegmentStatus.COMPLETED,
    )
    other_dataset = Dataset(id=str(uuid4()), tenant_id=dataset.tenant_id, name="Other", created_by="admin")
    other_document = Document(
        id=str(uuid4()),
        tenant_id=dataset.tenant_id,
        dataset_id=other_dataset.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="batch-other",
        name="Other route owner",
        created_from=DocumentCreatedFrom.WEB,
        created_by="admin",
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
        indexing_status=IndexingStatus.COMPLETED,
    )
    other_segment = DocumentSegment(
        tenant_id=dataset.tenant_id,
        dataset_id=other_dataset.id,
        document_id=other_document.id,
        position=1,
        content="other route content",
        word_count=3,
        tokens=3,
        created_by="admin",
        index_node_id=str(uuid4()),
        index_node_hash="other-hash",
        status=SegmentStatus.COMPLETED,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([current_document, current_segment, other_dataset, other_document, other_segment])
        session.add_all(
            [
                SegmentAttachmentBinding(
                    tenant_id=dataset.tenant_id,
                    dataset_id=dataset.id,
                    document_id=current_document.id,
                    segment_id=current_segment.id,
                    attachment_id=attachment_id,
                ),
                # Historical duplicates must not duplicate response files.
                SegmentAttachmentBinding(
                    tenant_id=dataset.tenant_id,
                    dataset_id=dataset.id,
                    document_id=current_document.id,
                    segment_id=current_segment.id,
                    attachment_id=attachment_id,
                ),
                SegmentAttachmentBinding(
                    tenant_id=dataset.tenant_id,
                    dataset_id=other_dataset.id,
                    document_id=other_document.id,
                    segment_id=other_segment.id,
                    attachment_id=attachment_id,
                ),
            ]
        )
        # The vector's old unique metadata owner is deliberately no longer eligible.
        persisted_old_document = session.get_one(Document, old_document.id)
        persisted_old_document.enabled = False

    candidate = RagDocument(
        page_content="shared attachment hit",
        provider="dify",
        metadata={
            "doc_id": attachment_id,
            "doc_type": "image",
            "document_id": old_document.id,
            "dataset_id": other_dataset.id,
            "_retrieval_source_dataset_id": dataset.id,
            "_retrieval_allowed_document_ids": (current_document.id,),
            "score": 0.91,
        },
    )
    result = KnowledgeRetrievalFinalizer(
        repository=SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
    ).finalize_response(
        candidates=[candidate],
        tenant_id=dataset.tenant_id,
        dataset_ids=[dataset.id, other_dataset.id],
        top_k=0,
        retriever_from="workflow",
    )

    assert len(result.sources) == 1
    finalized = result.sources[0]
    assert finalized.metadata.segment_id == current_segment.id
    assert finalized.metadata.document_id == current_document.id
    assert [attachment.id for attachment in result.attachments] == [attachment_id]
    assert [file["id"] for file in finalized.files or []] == [attachment_id]
    assert first_segment.id != finalized.metadata.segment_id
    assert other_segment.id != finalized.metadata.segment_id


def test_finalizer_publishes_only_rechecked_attachment_metadata(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset, document, _segment, file_ids = graph
    attachment_id = file_ids["valid"]
    external_content = f"![external](/files/{file_ids['unbound']}/image-preview?sign=external-old)"
    candidates = [
        RagDocument(
            page_content="attachment candidate",
            provider="dify",
            metadata={
                "doc_id": attachment_id,
                "doc_type": "image",
                "document_id": document.id,
                "dataset_id": dataset.id,
                "_retrieval_source_dataset_id": dataset.id,
                "score": 0.9,
            },
        ),
        RagDocument(
            page_content=external_content,
            provider="external",
            metadata={"score": 1.0, "dataset_id": "external-dataset"},
        ),
    ]
    format_documents = retrieval_hits.format_retrieval_documents

    def format_then_update(session: Session, internal_candidates: list[RagDocument]) -> list[retrieval_hits.SegmentHit]:
        records = format_documents(session, internal_candidates)
        assert records[0].files == [
            {
                "id": attachment_id,
                "name": "valid.png",
                "extension": ".png",
                "mime_type": "image/png",
                "source_url": "",
                "size": 1,
            }
        ]
        session.commit()
        with sqlite_session_factory.begin() as mutation_session:
            upload = mutation_session.get(UploadFile, attachment_id)
            assert upload is not None
            upload.name = "fresh.webp"
            upload.extension = "webp"
            upload.mime_type = "image/webp"
            upload.size = 42
            upload.key = "fresh-key.webp"
        return records

    monkeypatch.setattr(
        retrieval_hits,
        "format_retrieval_documents",
        format_then_update,
    )
    signed_files: list[tuple[str, str]] = []

    def sign_attachment(upload_file_id: str, extension: str) -> str:
        signed_files.append((upload_file_id, extension))
        return f"signed:{upload_file_id}:{extension}"

    monkeypatch.setattr(retrieval_finalization, "sign_upload_file_preview_url", sign_attachment)
    scope = FileAccessScope(
        tenant_id=dataset.tenant_id,
        user_id=str(uuid4()),
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
        granted_upload_file_ids=frozenset({file_ids["unbound"]}),
    )
    with bind_file_access_scope(scope):
        result = KnowledgeRetrievalFinalizer(
            repository=SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
        ).finalize_response(
            candidates=candidates,
            tenant_id=dataset.tenant_id,
            dataset_ids=[dataset.id],
            top_k=0,
            retriever_from="workflow",
        )
        current_scope = get_current_file_access_scope()

    finalized = next(source for source in result.sources if source.metadata.data_source_type != "external")
    assert result.attachments[0].storage_key == "fresh-key.webp"
    assert finalized.files == [
        {
            "id": attachment_id,
            "name": "fresh.webp",
            "extension": ".webp",
            "mime_type": "image/webp",
            "source_url": f"signed:{attachment_id}:webp",
            "size": 42,
        }
    ]
    assert signed_files == [(attachment_id, "webp")]
    assert f"/files/{attachment_id}/image-preview?timestamp=" in (finalized.content or "")
    assert f"/files/{file_ids['unbound']}/image-preview)" in (finalized.content or "")
    external = next(source for source in result.sources if source.metadata.data_source_type == "external")
    assert external.content == external_content
    assert current_scope is not None
    assert current_scope.granted_upload_file_ids == frozenset({attachment_id, file_ids["unbound"]})


@pytest.mark.parametrize(
    "broken_owner",
    ["tenant", "dataset", "document", "document_status", "segment_status", "disabled", "archived"],
)
def test_invalid_segment_owner_chain_grants_no_access(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    broken_owner: str,
) -> None:
    dataset, document, segment, _ = graph
    if broken_owner == "tenant":
        document.tenant_id = str(uuid4())
    elif broken_owner == "dataset":
        document.dataset_id = str(uuid4())
    elif broken_owner == "document":
        segment.document_id = str(uuid4())
    elif broken_owner == "document_status":
        document.indexing_status = IndexingStatus.ERROR
    elif broken_owner == "segment_status":
        segment.status = SegmentStatus.ERROR
    elif broken_owner == "disabled":
        document.enabled = False
    else:
        document.archived = True
    sqlite_session.commit()
    scope = FileAccessScope(
        tenant_id=dataset.tenant_id,
        user_id=str(uuid4()),
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    candidate = RagDocument(
        page_content=segment.content,
        provider="dify",
        metadata={
            "doc_id": segment.index_node_id,
            "document_id": segment.document_id,
            "dataset_id": segment.dataset_id,
            "_retrieval_source_dataset_id": dataset.id,
            "score": 1.0,
        },
    )
    with bind_file_access_scope(scope):
        result = KnowledgeRetrievalFinalizer(
            repository=SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
        ).finalize_response(
            candidates=[candidate],
            tenant_id=dataset.tenant_id,
            dataset_ids=[dataset.id],
            top_k=0,
            retriever_from="workflow",
        )
        current_scope = get_current_file_access_scope()
        assert result.sources == ()
        assert current_scope is not None
        assert current_scope.granted_upload_file_ids == frozenset()
        assert current_scope.granted_retriever_segment_ids == frozenset()


@pytest.mark.parametrize("with_image", [False, True])
@pytest.mark.parametrize("signing_fails", [False, True])
def test_workflow_retrieval_releases_owned_connections_and_preserves_caller_transaction(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    with_image: bool,
    signing_fails: bool,
) -> None:
    dataset, document, segment, _ = graph
    if not with_image:
        segment.content = "Plain text"
        sqlite_session.commit()
    finalizer = KnowledgeRetrievalFinalizer(
        repository=SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
    )
    candidates = [
        RagDocument(
            page_content=segment.content,
            provider="dify",
            metadata={"doc_id": segment.index_node_id, "document_id": document.id, "dataset_id": dataset.id},
        )
    ]
    if signing_fails:
        monkeypatch.setattr(
            retrieval_finalization,
            "sign_segment_text",
            MagicMock(side_effect=RuntimeError("signing failed")),
        )
    scope = FileAccessScope(
        tenant_id=dataset.tenant_id,
        user_id="visitor",
        user_from=UserFrom.END_USER,
        invoke_from=InvokeFrom.WEB_APP,
    )
    engine = sqlite_session.get_bind()
    assert isinstance(engine, Engine)
    sessions: set[Session] = set()
    pool_events: list[str] = []

    def track_transaction(session: Session, *_args: object) -> None:
        # Hold references so garbage collection cannot hide an unclosed session.
        sessions.add(session)

    def track_checkout(*_args: object) -> None:
        pool_events.append("checkout")

    def track_checkin(*_args: object) -> None:
        pool_events.append("checkin")

    event.listen(Session, "after_begin", track_transaction)
    event.listen(engine, "checkout", track_checkout)
    event.listen(engine, "checkin", track_checkin)
    try:
        with bind_file_access_scope(scope), Session(engine) as caller_session, caller_session.begin() as caller_txn:
            if signing_fails:
                with pytest.raises(RuntimeError, match="signing failed"):
                    finalizer.finalize_response(
                        candidates=candidates,
                        tenant_id=dataset.tenant_id,
                        dataset_ids=[dataset.id],
                        top_k=0,
                        retriever_from="workflow",
                    )
            else:
                result = finalizer.finalize_response(
                    candidates=candidates,
                    tenant_id=dataset.tenant_id,
                    dataset_ids=[dataset.id],
                    top_k=0,
                    retriever_from="workflow",
                )
                assert len(result.sources) == 1
                assert result.sources[0].metadata.segment_id == segment.id
            assert caller_session.get_transaction() is caller_txn
            assert caller_txn.is_active
            assert sessions
            assert all(not session.in_transaction() for session in sessions if session is not caller_session)
            assert pool_events.count("checkout") > 0
            assert pool_events.count("checkout") == pool_events.count("checkin")
    finally:
        event.remove(Session, "after_begin", track_transaction)
        event.remove(engine, "checkout", track_checkout)
        event.remove(engine, "checkin", track_checkin)
        for session in sessions:
            session.close()


def test_file_access_queries_are_batched_and_scoped_per_segment(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    dataset, document, first, files = graph
    tool = ToolFile(
        user_id="actor", tenant_id=dataset.tenant_id, conversation_id=None, file_key="tool.png", mimetype="image/png"
    )
    sqlite_session.add(tool)
    first.content += f" /files/tools/{tool.id}.png"
    segments = [first]
    for position in range(2, 6):
        row = DocumentSegment(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id=document.id,
            position=position,
            content=first.content,
            word_count=1,
            tokens=1,
            created_by="admin",
            index_node_id=str(uuid4()),
            index_node_hash="hash",
            status=SegmentStatus.COMPLETED,
        )
        sqlite_session.add(row)
        segments.append(row)
    sqlite_session.commit()
    candidates = [
        RagDocument(
            page_content=row.content,
            provider="dify",
            metadata={"doc_id": row.index_node_id, "document_id": document.id, "dataset_id": dataset.id, "score": 1.0},
        )
        for row in segments
    ]
    queries: list[str] = []

    def count(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        queries.append(statement.lower())

    repository = SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
    event.listen(sqlite_engine, "before_cursor_execute", count)
    try:
        hits = repository.read_internal_candidates(
            candidates=candidates, tenant_id=dataset.tenant_id, dataset_ids=[dataset.id], scope=None
        )
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", count)
    assert len(hits) == len(candidates)
    assert sum("from tool_files" in sql for sql in queries) == 1
    assert sum("from upload_files" in sql for sql in queries) == 1
    for hit in hits:
        assert hit.file_access.tools == {tool.id}
        assert hit.file_access.uploads == ({files["valid"]} if hit.segment.id == first.id else set())


@pytest.mark.parametrize("mutation", ["delete", "content", "node", "disable", "status", "segment_node"])
@pytest.mark.parametrize("mixed", [False, True])
def test_summary_is_revalidated_after_formatting(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
    mixed: bool,
) -> None:
    dataset, document, segment, _ = graph
    summary = DocumentSegmentSummary(
        dataset_id=dataset.id,
        document_id=document.id,
        chunk_id=segment.id,
        status=SummaryStatus.COMPLETED,
        summary_index_node_id="summary-node",
        summary_content="old summary",
    )
    sqlite_session.add(summary)
    sqlite_session.commit()
    metadata = {"document_id": document.id, "dataset_id": dataset.id}
    candidates = [
        RagDocument(
            page_content="old summary",
            provider="dify",
            metadata={
                **metadata,
                "doc_id": "summary-node",
                "original_chunk_id": segment.id,
                "is_summary": True,
                "score": 0.99,
            },
        )
    ]
    if mixed:
        candidates.append(
            RagDocument(
                page_content=segment.content,
                provider="dify",
                metadata={**metadata, "doc_id": segment.index_node_id, "score": 0.35},
            )
        )
    original = retrieval_hits.format_retrieval_documents

    def change_after_read(session: Session, documents: list[RagDocument]) -> list[retrieval_hits.SegmentHit]:
        records = original(session, documents)
        assert records[0].summary_hit is not None
        assert records[0].summary_hit.content == "old summary"
        session.commit()
        with sqlite_session_factory.begin() as writer:
            row = writer.get_one(DocumentSegmentSummary, summary.id)
            if mutation == "delete":
                writer.delete(row)
                writer.get_one(DocumentSegment, segment.id).content = "updated body"
            elif mutation == "segment_node":
                writer.get_one(DocumentSegment, segment.id).index_node_id = "replaced"
                writer.delete(row)
            elif mutation == "content":
                row.summary_content = "updated summary"
            elif mutation == "node":
                row.summary_index_node_id = "other"
            elif mutation == "disable":
                row.enabled = False
            else:
                row.status = SummaryStatus.GENERATING
        return records

    monkeypatch.setattr(retrieval_hits, "format_retrieval_documents", change_after_read)
    hits = SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory).read_internal_candidates(
        candidates=candidates, tenant_id=dataset.tenant_id, dataset_ids=[dataset.id], scope=None
    )
    if mixed and mutation != "segment_node":
        assert len(hits) == 1
        assert hits[0].summary is None
        assert hits[0].score == 0.35
        if mutation == "delete":
            assert hits[0].segment.content == "updated body"
    else:
        assert hits == []


@pytest.mark.parametrize("mutation", ["delete", "node", "owner", "keep_summary", "keep_second"])
def test_child_hits_are_revalidated_with_summary(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    from enums.knowledge import IndexStructureType
    from models.dataset import ChildChunk

    dataset, document, segment, _ = graph
    document.doc_form = IndexStructureType.PARENT_CHILD_INDEX
    summary = DocumentSegmentSummary(
        dataset_id=dataset.id,
        document_id=document.id,
        chunk_id=segment.id,
        status=SummaryStatus.COMPLETED,
        summary_index_node_id="summary-node",
        summary_content="old summary",
    )
    sqlite_session.add(summary)
    metadata = {"document_id": document.id, "dataset_id": dataset.id}
    candidates = [
        RagDocument(
            page_content="old summary",
            provider="dify",
            metadata={
                **metadata,
                "doc_id": "summary-node",
                "original_chunk_id": segment.id,
                "is_summary": True,
                "score": 0.6,
            },
        )
    ]
    children = []
    for position, score in enumerate([0.9, 0.2] if mutation == "keep_second" else [0.9]):
        child = ChildChunk(
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            document_id=document.id,
            segment_id=segment.id,
            position=position,
            content="old child",
            word_count=2,
            index_node_id=f"child-{position}",
            created_by=segment.created_by,
        )
        children.append(child)
        sqlite_session.add(child)
        candidates.append(
            RagDocument(
                page_content=child.content,
                provider="dify",
                metadata={**metadata, "doc_id": child.index_node_id, "score": score},
            )
        )
    sqlite_session.commit()
    original = retrieval_hits.format_retrieval_documents

    def change_after_read(session: Session, documents: list[RagDocument]) -> list[retrieval_hits.SegmentHit]:
        records = original(session, documents)
        assert records[0].summary_hit
        assert records[0].child_chunks
        session.commit()
        with sqlite_session_factory.begin() as writer:
            if mutation != "keep_summary":
                writer.delete(writer.get_one(DocumentSegmentSummary, summary.id))
            first = writer.get_one(ChildChunk, children[0].id)
            if mutation == "node":
                first.index_node_id = "changed"
            elif mutation == "owner":
                first.segment_id = "other"
            else:
                writer.delete(first)
            if mutation == "keep_second":
                writer.get_one(ChildChunk, children[1].id).content = "fresh"
        return records

    monkeypatch.setattr(retrieval_hits, "format_retrieval_documents", change_after_read)
    hits = SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory).read_internal_candidates(
        candidates=candidates, tenant_id=dataset.tenant_id, dataset_ids=[dataset.id], scope=None
    )
    if mutation == "keep_summary":
        assert hits[0].score == 0.6
        assert hits[0].summary == "old summary"
        assert not hits[0].child_chunks
    elif mutation == "keep_second":
        assert hits[0].score == 0.2
        assert hits[0].summary is None
        assert [hit.content for hit in hits[0].child_chunks] == ["fresh"]
    else:
        assert hits == []


def test_segment_score_preserves_independent_hits_and_zero_baseline() -> None:
    assert segment_score(summary=None, direct=None, attachment=None, children=()) is None
    assert segment_score(summary=None, direct=-0.1, attachment=None, children=()) == 0.0
    assert segment_score(summary=0.2, direct=0.8, attachment=None, children=()) == 0.2
    assert segment_score(summary=0.2, direct=0.8, attachment=0.5, children=()) == 0.5


def test_authorize_retrieval_records_forces_primary_index_on_mysql_with_tenant_filter(
    graph: tuple[Dataset, Document, DocumentSegment, dict[str, str]],
    sqlite_session: Session,
) -> None:
    from repositories.knowledge.retrieval.retrieval_attachments import authorize_retrieval_records

    dataset, _document, segment, file_ids = graph
    upload_statements: list[Select[tuple[UploadFile]]] = []

    def capture_upload_statements(orm_execute_state: ORMExecuteState) -> None:
        if isinstance(orm_execute_state.statement, Select):
            normalized = " ".join(str(orm_execute_state.statement).lower().split())
            if " from upload_files " in normalized or normalized.endswith(" from upload_files"):
                upload_statements.append(orm_execute_state.statement)

    event.listen(sqlite_session, "do_orm_execute", capture_upload_statements)
    try:
        authorized = authorize_retrieval_records(
            [
                retrieval_hits.SegmentHit(
                    segment=segment,
                    child_chunks=[],
                    files=None,
                    summary_hit=None,
                    summary_score=None,
                    direct_score=None,
                    attachment_score=1.0,
                )
            ],
            matched_attachment_ids={segment.id: frozenset({file_ids["valid"]})},
            tenant_id=dataset.tenant_id,
            dataset_ids=[dataset.id],
            session=sqlite_session,
        )
    finally:
        event.remove(sqlite_session, "do_orm_execute", capture_upload_statements)

    assert len(authorized) == 1
    assert tuple(upload.id for upload in authorized[0][1]) == (file_ids["valid"],)
    assert len(upload_statements) == 1
    stmt = upload_statements[0]

    mysql_sql = " ".join(str(stmt.compile(dialect=mysql.dialect())).lower().split())
    assert "from upload_files force index (primary)" in mysql_sql
    assert "upload_files.tenant_id =" in mysql_sql
    assert "upload_files.id in (" in mysql_sql
    assert "order by upload_files.id" in mysql_sql
    assert mysql_sql.endswith(("for share", "lock in share mode"))

    pg_sql = " ".join(str(stmt.compile(dialect=postgresql.dialect())).lower().split())
    assert "force index" not in pg_sql
    assert "upload_files.tenant_id =" in pg_sql
    assert "upload_files.id in (" in pg_sql
    assert "order by upload_files.id" in pg_sql
    assert pg_sql.endswith("for share")
