"""
Unit tests for DatasetDocumentStore.

Tests cover all public methods and error paths of the DatasetDocumentStore class
which provides document storage and retrieval functionality for datasets in the RAG system.
"""

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import ORMExecuteState, Session

from models.dataset import ChildChunk, Dataset, DocumentSegment, SegmentAttachmentBinding
from repositories.knowledge.segments.dataset_docstore import DatasetDocumentStore
from services.errors.file import UploadFileReferenceNotFoundError
from services.knowledge.entities.document import AttachmentDocument, ChildDocument, Document
from tests.helpers.unit.model_factories import make_dataset, make_upload_file

TENANT_ID = "00000000-0000-0000-0000-000000000001"
DATASET_ID = "00000000-0000-0000-0000-000000000002"
DOCUMENT_ID = "00000000-0000-0000-0000-000000000003"
USER_ID = "00000000-0000-0000-0000-000000000004"
ATTACHMENT_ID = "00000000-0000-0000-0000-000000000005"


def _dataset() -> Dataset:
    return make_dataset(dataset_id=DATASET_ID, tenant_id=TENANT_ID)


def _persist_segment(
    session: Session,
    *,
    index_node_id: str = "doc-1",
    index_node_hash: str = "hash-1",
    content: str = "Test content",
    tokens: int = 5,
) -> DocumentSegment:
    segment = _segment(
        index_node_id=index_node_id,
        index_node_hash=index_node_hash,
        content=content,
        tokens=tokens,
    )
    session.add(segment)
    session.flush()
    return segment


def _segment(
    *,
    index_node_id: str = "doc-1",
    index_node_hash: str = "hash-1",
    content: str = "Test content",
    tokens: int = 5,
) -> DocumentSegment:
    return DocumentSegment(
        tenant_id=TENANT_ID,
        dataset_id=DATASET_ID,
        document_id=DOCUMENT_ID,
        position=1,
        content=content,
        word_count=len(content),
        tokens=tokens,
        created_by=USER_ID,
        index_node_id=index_node_id,
        index_node_hash=index_node_hash,
    )


class TestDatasetDocumentStore:
    def test_batch_reads_segments_once(self, sqlite_session: Session) -> None:
        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)
        documents = [Document(page_content=str(i), metadata={"doc_id": str(i), "doc_hash": str(i)}) for i in range(10)]
        reads: list[str] = []

        def count_reads(state: ORMExecuteState) -> None:
            if state.is_select:
                reads.append(str(state.statement))

        event.listen(sqlite_session, "do_orm_execute", count_reads)
        store.add_documents(session=sqlite_session, docs=documents, token_counts=[1] * len(documents))
        event.remove(sqlite_session, "do_orm_execute", count_reads)
        assert len(reads) == 2
        assert sqlite_session.scalar(select(func.count()).select_from(DocumentSegment)) == len(documents)

    def test_add_documents_new_document_with_token_count(self, sqlite_session: Session) -> None:
        """Test adding a new document with a precomputed token count."""

        document = Document(
            page_content="Test content",
            metadata={"doc_id": "doc-1", "doc_hash": "hash-1"},
        )
        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

        store.add_documents(session=sqlite_session, docs=[document], token_counts=[10])
        sqlite_session.expire_all()

        segment = sqlite_session.scalar(
            select(DocumentSegment).where(
                DocumentSegment.dataset_id == DATASET_ID,
                DocumentSegment.index_node_id == "doc-1",
            )
        )
        assert segment is not None
        assert segment.content == "Test content"
        assert segment.tokens == 10
        assert segment.position == 1

    def test_add_documents_update_existing_document(self, sqlite_session: Session) -> None:
        """Test updating an existing segment by its index node."""

        existing_segment = _persist_segment(sqlite_session)
        document = Document(
            page_content="Updated content",
            metadata={"doc_id": "doc-1", "doc_hash": "new-hash"},
        )
        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

        store.add_documents(session=sqlite_session, docs=[document], token_counts=[0])
        sqlite_session.expire_all()

        updated_segment = sqlite_session.get(DocumentSegment, existing_segment.id)
        assert updated_segment is not None
        assert updated_segment.content == "Updated content"
        assert updated_segment.index_node_hash == "new-hash"
        assert updated_segment.tokens == 0

    def test_add_documents_with_answer_metadata(self, sqlite_session: Session) -> None:
        """Test adding document with answer in metadata."""

        document = Document(
            page_content="Test content",
            metadata={
                "doc_id": "doc-1",
                "doc_hash": "hash-1",
                "answer": "Test answer",
            },
        )
        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

        store.add_documents(session=sqlite_session, docs=[document], token_counts=[0])
        sqlite_session.expire_all()

        segment = sqlite_session.scalar(select(DocumentSegment))
        assert segment is not None
        assert segment.answer == "Test answer"
        assert "answer" not in document.metadata

    def test_add_documents_with_invalid_document_type(self, sqlite_session: Session) -> None:
        """Test that non-Document raises ValueError."""

        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

        with pytest.raises(ValueError, match="must be a Document"):
            store.add_documents(session=sqlite_session, docs=["not a document"], token_counts=[0])  # type: ignore[list-item]

    def test_add_documents_with_save_child(self, sqlite_session: Session) -> None:
        """Test adding documents with save_child=True."""

        document = Document(
            page_content="Test content",
            metadata={"doc_id": "doc-1", "doc_hash": "hash-1"},
            children=[
                ChildDocument(
                    page_content="Child content",
                    metadata={"doc_id": "child-1", "doc_hash": "child-hash"},
                )
            ],
        )
        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

        store.add_documents(
            session=sqlite_session,
            docs=[document],
            token_counts=[0],
            save_child=True,
        )
        sqlite_session.expire_all()

        child = sqlite_session.scalar(select(ChildChunk))
        assert child is not None
        assert child.content == "Child content"
        assert child.index_node_id == "child-1"

    def test_add_documents_rejects_mismatched_token_counts(self, sqlite_session: Session) -> None:
        document = Document(
            page_content="Test content",
            metadata={"doc_id": "doc-1", "doc_hash": "hash-1"},
        )
        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

        with pytest.raises(ValueError, match="zip\\(\\) argument 2 is shorter than argument 1"):
            store.add_documents(session=sqlite_session, docs=[document], token_counts=[])

        assert sqlite_session.scalar(select(func.count()).select_from(DocumentSegment)) == 0

    def test_attachment_bindings_require_an_owned_upload(self, sqlite_session: Session) -> None:
        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)
        document = Document(
            page_content="text",
            metadata={"doc_id": "node", "doc_hash": "hash"},
            attachments=[AttachmentDocument(page_content="image", metadata={"doc_id": ATTACHMENT_ID})],
        )
        with pytest.raises(UploadFileReferenceNotFoundError):
            store.add_documents(sqlite_session, [document], [1])
        upload = make_upload_file(tenant_id=TENANT_ID)
        upload.id = ATTACHMENT_ID
        sqlite_session.add(upload)
        sqlite_session.flush()
        store.add_documents(sqlite_session, [document], [1])
        binding = sqlite_session.scalars(select(SegmentAttachmentBinding)).one()
        assert binding.segment_id == sqlite_session.scalars(select(DocumentSegment.id)).one()
        assert binding.attachment_id == ATTACHMENT_ID

    def test_add_documents_update_existing_with_children(self, sqlite_session: Session) -> None:
        """Test updating existing document with save_child=True and children."""

        segment = _persist_segment(sqlite_session)
        sqlite_session.add(
            ChildChunk(
                tenant_id=TENANT_ID,
                dataset_id=DATASET_ID,
                document_id=DOCUMENT_ID,
                segment_id=segment.id,
                position=1,
                index_node_id="old-child",
                index_node_hash="old-child-hash",
                content="Old child content",
                word_count=len("Old child content"),
                created_by=USER_ID,
            )
        )
        sqlite_session.flush()
        document = Document(
            page_content="Updated content",
            metadata={"doc_id": "doc-1", "doc_hash": "new-hash"},
            children=[
                ChildDocument(
                    page_content="Updated child content",
                    metadata={"doc_id": "child-1", "doc_hash": "new-child-hash"},
                )
            ],
        )
        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

        store.add_documents(
            session=sqlite_session,
            docs=[document],
            token_counts=[0],
            save_child=True,
        )
        sqlite_session.expire_all()

        children = sqlite_session.scalars(select(ChildChunk).order_by(ChildChunk.position)).all()
        assert len(children) == 1
        assert children[0].content == "Updated child content"
        assert children[0].index_node_id == "child-1"

    def test_add_documents_update_existing_with_answer(self, sqlite_session: Session) -> None:
        """Test updating existing document with answer in metadata."""

        existing_segment = _persist_segment(sqlite_session)
        document = Document(
            page_content="Updated content",
            metadata={
                "doc_id": "doc-1",
                "doc_hash": "new-hash",
                "answer": "Updated answer",
            },
        )
        store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

        store.add_documents(session=sqlite_session, docs=[document], token_counts=[0])
        sqlite_session.expire_all()

        updated_segment = sqlite_session.get(DocumentSegment, existing_segment.id)
        assert updated_segment is not None
        assert updated_segment.answer == "Updated answer"
        assert "answer" not in document.metadata
        assert updated_segment.tokens == 0
