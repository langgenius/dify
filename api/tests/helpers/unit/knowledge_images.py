"""Real uploaded knowledge images shared by the Agent App and model gateway tests."""

from collections.abc import Sequence
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.rag.models.document import Document as RagDocument
from models.dataset import DocumentSegment, SegmentAttachmentBinding
from models.enums import IndexingStatus, SegmentStatus
from models.model import AppMode, UploadFile
from services.knowledge.retrieval import image_references
from services.knowledge.retrieval.finalization import KnowledgeRetrievalFinalizer
from tests.helpers.unit.knowledge_agent import FakeRedis
from tests.helpers.unit.model_factories import make_app, make_dataset, make_document, make_upload_file


def seed_image_hits(
    sqlite_session: Session,
    *,
    caller: image_references.KnowledgeImageCaller,
    uploads: Sequence[UploadFile | None],
    mode: AppMode = AppMode.AGENT,
    caption: str | None = None,
    page: str | None = None,
) -> list[RagDocument]:
    """Persist the owners of candidate hits. A None upload represents an ordinary text-only segment."""
    tenant = caller.tenant_id
    document = make_document(tenant_id=tenant, doc_form="text_model", doc_metadata={"caption": caption, "page": page})
    document.indexing_status = IndexingStatus.COMPLETED
    sqlite_session.add_all(
        [
            make_app(app_id=caller.app_id, tenant_id=tenant, mode=mode),
            make_dataset(tenant_id=tenant, indexing_technique="high_quality"),
            document,
        ]
    )
    hits = []
    for i, upload in enumerate(uploads, 1):
        segment = DocumentSegment(
            tenant_id=tenant,
            dataset_id=document.dataset_id,
            document_id=document.id,
            position=i,
            content=f"Text {i}",
            word_count=1,
            tokens=1,
            created_by="author",
            status=SegmentStatus.COMPLETED,
            index_node_id=str(uuid4()),
            index_node_hash=f"hash-{i}",
        )
        sqlite_session.add(segment)
        if upload:
            sqlite_session.add_all(
                [
                    upload,
                    SegmentAttachmentBinding(
                        tenant_id=tenant,
                        dataset_id=document.dataset_id,
                        document_id=document.id,
                        segment_id=segment.id,
                        attachment_id=upload.id,
                    ),
                ]
            )
        hits.append(
            RagDocument(
                page_content=segment.content,
                provider="dify",
                metadata={
                    "doc_id": segment.index_node_id,
                    "document_id": document.id,
                    "dataset_id": document.dataset_id,
                    "score": 1 / i,
                },
            )
        )
    sqlite_session.commit()
    return hits


def issue_test_image(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    *,
    caller: image_references.KnowledgeImageCaller,
    file_id: str | None = None,
    key: str = "uploads/diagram.png",
    name: str = "diagram.png",
    size: int = 100,
    caption: str | None = "Diagram",
    page: str | None = "7",
    cache: FakeRedis | None = None,
) -> str:
    """Seed an Agent App and a bound image in an empty SQLite DB; issue its real handle using an isolated cache."""
    upload = make_upload_file(
        file_id=file_id or str(uuid4()),
        tenant_id=caller.tenant_id,
        key=key,
        name=name,
        size=size,
        extension="png",
        mime_type="image/png",
        created_by="author",
    )
    hits = seed_image_hits(sqlite_session, caller=caller, uploads=[upload], caption=caption, page=page)
    finalizer = KnowledgeRetrievalFinalizer(session_factory=sessionmaker(bind=sqlite_session.get_bind()))
    finalized = finalizer.finalize_response(
        candidates=hits, tenant_id=caller.tenant_id, dataset_ids=["dataset-1"], top_k=1, retriever_from="workflow"
    )
    monkeypatch.setattr(image_references, "redis_client", cache or FakeRedis())
    result = image_references.issue_knowledge_image_references(
        caller=caller, sources=list(finalized.sources), attachments=finalized.attachments
    )
    assert result[0].files
    return result[0].files[0]["knowledge_ref"]
