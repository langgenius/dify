"""Tests for DatasetDocumentStore against real SQLite rows.

``expire_all`` before a read discards changes that the store did not flush.
"""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.rag.docstore.dataset_docstore import DatasetDocumentStore
from core.rag.models.document import AttachmentDocument, ChildDocument, Document
from models.dataset import ChildChunk, Dataset, DocumentSegment, SegmentAttachmentBinding
from models.enums import SegmentType
from services.errors.file import UploadFileReferenceNotFoundError
from tests.helpers.unit.model_factories import make_dataset, make_upload_file

TENANT_ID = "00000000-0000-0000-0000-000000000001"
DATASET_ID = "00000000-0000-0000-0000-000000000002"
DOCUMENT_ID = "00000000-0000-0000-0000-000000000003"
USER_ID = "00000000-0000-0000-0000-000000000004"
ATTACHMENT_ID = "00000000-0000-0000-0000-000000000005"
OTHER_TENANT_ID = "00000000-0000-0000-0000-000000000011"
OTHER_DATASET_ID = "00000000-0000-0000-0000-000000000012"
OTHER_DOCUMENT_ID = "00000000-0000-0000-0000-000000000013"
OTHER_USER_ID = "00000000-0000-0000-0000-000000000014"


def _dataset() -> Dataset:
    return make_dataset(dataset_id=DATASET_ID, tenant_id=TENANT_ID)


def _persist_segment(
    session: Session,
    *,
    tenant_id: str = TENANT_ID,
    dataset_id: str = DATASET_ID,
    document_id: str = DOCUMENT_ID,
    index_node_id: str = "doc-1",
    index_node_hash: str = "hash-1",
    content: str = "Test content",
    position: int = 1,
) -> DocumentSegment:
    segment = DocumentSegment(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        document_id=document_id,
        position=position,
        content=content,
        word_count=len(content),
        tokens=5,
        created_by=USER_ID,
        index_node_id=index_node_id,
        index_node_hash=index_node_hash,
    )
    session.add(segment)
    session.flush()
    return segment


def _document(doc_id: str = "doc-1", doc_hash: str = "hash-1", content: str = "Test content") -> Document:
    return Document(page_content=content, metadata={"doc_id": doc_id, "doc_hash": doc_hash})


def _child(doc_id: str, doc_hash: str, content: str) -> ChildDocument:
    return ChildDocument(page_content=content, metadata={"doc_id": doc_id, "doc_hash": doc_hash})


def _saved_children(session: Session, segment_id: str) -> list[tuple[int, str | None, str | None, str, int]]:
    """Read the children of one segment that carry the store's tenant, dataset, document and user."""
    session.expire_all()
    children = session.scalars(
        select(ChildChunk)
        .where(
            ChildChunk.tenant_id == TENANT_ID,
            ChildChunk.dataset_id == DATASET_ID,
            ChildChunk.document_id == DOCUMENT_ID,
            ChildChunk.segment_id == segment_id,
            ChildChunk.type == SegmentType.AUTOMATIC,
            ChildChunk.created_by == USER_ID,
        )
        .order_by(ChildChunk.position)
    ).all()
    return [
        (child.position, child.index_node_id, child.index_node_hash, child.content, child.word_count)
        for child in children
    ]


def test_exposes_dataset_and_user_ids() -> None:
    store = DatasetDocumentStore(dataset=make_dataset(dataset_id="test-dataset-id"), user_id="test-user-id")

    assert store.dataset_id == "test-dataset-id"
    assert store.user_id == "test-user-id"
    assert store.to_dict() == {"dataset_id": "test-dataset-id"}


def test_from_dict_configures_the_owner_of_new_segments(sqlite_session: Session) -> None:
    store = DatasetDocumentStore.from_dict(
        {
            "dataset": make_dataset(dataset_id=OTHER_DATASET_ID, tenant_id=OTHER_TENANT_ID),
            "user_id": OTHER_USER_ID,
            "document_id": OTHER_DOCUMENT_ID,
        }
    )

    store.add_documents(session=sqlite_session, docs=[_document()], token_counts=[1])

    segment = sqlite_session.scalars(select(DocumentSegment)).one()
    assert segment.tenant_id == OTHER_TENANT_ID
    assert segment.dataset_id == OTHER_DATASET_ID
    assert segment.document_id == OTHER_DOCUMENT_ID
    assert segment.created_by == OTHER_USER_ID


def test_get_docs_returns_every_segment_of_the_dataset(sqlite_session: Session) -> None:
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID)
    assert store.get_docs(sqlite_session) == {}

    _persist_segment(sqlite_session, dataset_id=OTHER_DATASET_ID, index_node_id="foreign")
    _persist_segment(sqlite_session, index_node_id="node-1")
    first = Document(
        page_content="Test content",
        metadata={"doc_id": "node-1", "doc_hash": "hash-1", "document_id": DOCUMENT_ID, "dataset_id": DATASET_ID},
    )
    assert store.get_docs(sqlite_session) == {"node-1": first}

    _persist_segment(
        sqlite_session,
        document_id=OTHER_DOCUMENT_ID,
        index_node_id="node-2",
        index_node_hash="hash-2",
        content="Second content",
    )
    second = Document(
        page_content="Second content",
        metadata={"doc_id": "node-2", "doc_hash": "hash-2", "document_id": OTHER_DOCUMENT_ID, "dataset_id": DATASET_ID},
    )
    assert store.get_docs(sqlite_session) == {"node-1": first, "node-2": second}


@pytest.mark.parametrize(("answer", "tokens"), [(None, 10), ("Test answer", 0)], ids=["no-answer", "answer"])
def test_add_documents_creates_segment(sqlite_session: Session, answer: str | None, tokens: int) -> None:
    document = _document()
    if answer is not None:
        document.metadata["answer"] = answer
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    store.add_documents(session=sqlite_session, docs=[document], token_counts=[tokens])
    sqlite_session.expire_all()

    segment = sqlite_session.scalars(select(DocumentSegment)).one()
    assert segment.tenant_id == TENANT_ID
    assert segment.dataset_id == DATASET_ID
    assert segment.document_id == DOCUMENT_ID
    assert segment.created_by == USER_ID
    assert segment.index_node_id == "doc-1"
    assert segment.index_node_hash == "hash-1"
    assert segment.content == "Test content"
    assert segment.word_count == 12
    assert segment.tokens == tokens
    assert segment.position == 1
    assert segment.enabled is False
    assert segment.answer == answer


@pytest.mark.parametrize("answer", [None, "Updated answer"], ids=["no-answer", "answer"])
def test_add_documents_updates_existing_segment(sqlite_session: Session, answer: str | None) -> None:
    existing_segment = _persist_segment(sqlite_session)
    document = _document(doc_hash="new-hash", content="Updated content")
    if answer is not None:
        document.metadata["answer"] = answer
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    store.add_documents(session=sqlite_session, docs=[document], token_counts=[0])
    sqlite_session.expire_all()

    segment = sqlite_session.scalars(select(DocumentSegment)).one()
    assert segment.id == existing_segment.id
    assert segment.content == "Updated content"
    assert segment.index_node_hash == "new-hash"
    assert segment.word_count == 15
    assert segment.tokens == 0
    assert segment.position == 1
    assert segment.answer == answer


def test_add_documents_updates_in_place_and_appends_after_last_position(sqlite_session: Session) -> None:
    _persist_segment(sqlite_session, position=4)
    _persist_segment(sqlite_session, document_id=OTHER_DOCUMENT_ID, index_node_id="foreign", position=9)
    with_children = _document("doc-3")
    with_children.children = [_child("child-1", "child-hash", "Child content")]
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    store.add_documents(
        session=sqlite_session,
        docs=[_document("doc-1"), _document("doc-2"), with_children],
        token_counts=[1, 2, 3],
    )
    sqlite_session.expire_all()

    segments = sqlite_session.scalars(select(DocumentSegment).order_by(DocumentSegment.position)).all()
    assert [(segment.index_node_id, segment.position, segment.tokens) for segment in segments] == [
        ("doc-1", 4, 1),
        ("doc-2", 5, 2),
        ("doc-3", 6, 3),
        ("foreign", 9, 5),
    ]
    # Children are saved only on request.
    assert sqlite_session.scalar(select(func.count()).select_from(ChildChunk)) == 0


def test_add_documents_raises_when_update_is_not_allowed(sqlite_session: Session) -> None:
    _persist_segment(sqlite_session)
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    with pytest.raises(ValueError, match="^doc_id doc-1 already exists"):
        store.add_documents(
            session=sqlite_session,
            docs=[_document(content="Updated content")],
            token_counts=[0],
            allow_update=False,
        )

    assert sqlite_session.scalars(select(DocumentSegment.content)).all() == ["Test content"]


def test_add_documents_rejects_non_document(sqlite_session: Session) -> None:
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    with pytest.raises(ValueError, match="must be a Document"):
        store.add_documents(session=sqlite_session, docs=["not a document"], token_counts=[0])  # type: ignore[list-item]


def test_add_documents_rejects_mismatched_token_counts(sqlite_session: Session) -> None:
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    with pytest.raises(ValueError, match="zip\\(\\) argument 2 is shorter than argument 1"):
        store.add_documents(session=sqlite_session, docs=[_document()], token_counts=[])

    assert sqlite_session.scalar(select(func.count()).select_from(DocumentSegment)) == 0


def test_add_documents_saves_children_of_new_segment(sqlite_session: Session) -> None:
    document = _document()
    document.children = [_child("child-1", "child-hash", "Child content")]
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    store.add_documents(session=sqlite_session, docs=[document], token_counts=[0], save_child=True)

    segment = sqlite_session.scalars(select(DocumentSegment)).one()
    assert _saved_children(sqlite_session, segment.id) == [(1, "child-1", "child-hash", "Child content", 13)]
    assert sqlite_session.scalar(select(func.count()).select_from(ChildChunk)) == 1


def test_add_documents_replaces_children_of_existing_segment(sqlite_session: Session) -> None:
    segment_id = _persist_segment(sqlite_session).id
    for owner_id in (segment_id, "other-segment"):
        sqlite_session.add(
            ChildChunk(
                tenant_id=TENANT_ID,
                dataset_id=DATASET_ID,
                document_id=DOCUMENT_ID,
                segment_id=owner_id,
                position=1,
                index_node_id="old-child",
                index_node_hash="old-child-hash",
                content="Old child",
                word_count=9,
                created_by=USER_ID,
            )
        )
    sqlite_session.flush()
    document = _document(doc_hash="new-hash", content="Updated content")
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    # Neither an empty list nor an update without save_child replaces existing chunks.
    for save_child, children in [(True, []), (False, [_child("ignored", "ignored-hash", "Ignored")])]:
        document.children = children
        store.add_documents(session=sqlite_session, docs=[document], token_counts=[0], save_child=save_child)
        assert _saved_children(sqlite_session, segment_id) == [(1, "old-child", "old-child-hash", "Old child", 9)]

    document.children = [_child("child-1", "new-child-hash", "Updated child content")]
    store.add_documents(session=sqlite_session, docs=[document], token_counts=[0], save_child=True)
    assert _saved_children(sqlite_session, segment_id) == [
        (1, "child-1", "new-child-hash", "Updated child content", 21),
    ]
    assert sqlite_session.scalar(select(func.count()).select_from(ChildChunk)) == 2

    document.children = [_child("child-2", "hash-2", "First child"), _child("child-3", "hash-3", "Second child")]
    store.add_documents(session=sqlite_session, docs=[document], token_counts=[0], save_child=True)
    assert _saved_children(sqlite_session, segment_id) == [
        (1, "child-2", "hash-2", "First child", 11),
        (2, "child-3", "hash-3", "Second child", 12),
    ]
    assert _saved_children(sqlite_session, "other-segment") == [(1, "old-child", "old-child-hash", "Old child", 9)]
    assert sqlite_session.scalar(select(func.count()).select_from(ChildChunk)) == 3


def test_lookups_return_the_requested_segment(sqlite_session: Session) -> None:
    # Without a document id, the store finds segments of every document in the dataset.
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID)
    first = _persist_segment(sqlite_session)
    second = _persist_segment(
        sqlite_session,
        document_id=OTHER_DOCUMENT_ID,
        index_node_id="doc-2",
        index_node_hash="hash-2",
        content="Second content",
    )

    for segment, doc_id, doc_hash, content, document_id in (
        (first, "doc-1", "hash-1", "Test content", DOCUMENT_ID),
        (second, "doc-2", "hash-2", "Second content", OTHER_DOCUMENT_ID),
    ):
        assert store.document_exists(doc_id, session=sqlite_session) is True
        assert store.get_document_segment(doc_id, session=sqlite_session) is segment
        assert store.get_document_hash(doc_id, session=sqlite_session) == doc_hash
        assert store.get_document(doc_id, session=sqlite_session, raise_error=False) == Document(
            page_content=content,
            metadata={"doc_id": doc_id, "doc_hash": doc_hash, "document_id": document_id, "dataset_id": DATASET_ID},
        )


@pytest.mark.parametrize(
    ("segment_owner", "store_document_id"),
    [
        (None, None),
        ((OTHER_TENANT_ID, DATASET_ID, DOCUMENT_ID), None),
        ((TENANT_ID, OTHER_DATASET_ID, DOCUMENT_ID), None),
        ((TENANT_ID, DATASET_ID, OTHER_DOCUMENT_ID), DOCUMENT_ID),
    ],
    ids=["no-segment", "other-tenant", "other-dataset", "other-document"],
)
def test_segment_outside_the_store_scope_is_not_found(
    sqlite_session: Session, segment_owner: tuple[str, str, str] | None, store_document_id: str | None
) -> None:
    if segment_owner is not None:
        tenant_id, dataset_id, document_id = segment_owner
        _persist_segment(sqlite_session, tenant_id=tenant_id, dataset_id=dataset_id, document_id=document_id)
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=store_document_id)

    assert store.document_exists("doc-1", session=sqlite_session) is False
    assert store.get_document_segment("doc-1", session=sqlite_session) is None
    assert store.get_document_hash("doc-1", session=sqlite_session) is None
    assert store.set_document_hash("doc-1", "new-hash", session=sqlite_session) is None
    assert store.get_document("doc-1", session=sqlite_session, raise_error=False) is None
    assert store.delete_document("doc-1", session=sqlite_session, raise_error=False) is None
    with pytest.raises(ValueError, match="^doc_id doc-1 not found"):
        store.get_document("doc-1", session=sqlite_session)
    with pytest.raises(ValueError, match="^doc_id doc-1 not found"):
        store.delete_document("doc-1", session=sqlite_session)

    remaining_hashes = sqlite_session.scalars(select(DocumentSegment.index_node_hash)).all()
    assert remaining_hashes == ([] if segment_owner is None else ["hash-1"])


def test_delete_document_removes_only_the_requested_segment(sqlite_session: Session) -> None:
    segment = _persist_segment(sqlite_session)
    _persist_segment(sqlite_session, index_node_id="doc-2")
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID)

    store.delete_document("doc-1", session=sqlite_session)

    # Read by identity first: a query would flush a delete that the store left pending.
    assert sqlite_session.get(DocumentSegment, segment.id) is None
    assert sqlite_session.scalars(select(DocumentSegment.index_node_id)).all() == ["doc-2"]


def test_set_document_hash_updates_segment(sqlite_session: Session) -> None:
    segment = _persist_segment(sqlite_session, index_node_hash="old-hash")
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID)

    store.set_document_hash("doc-1", "new-hash", session=sqlite_session)
    sqlite_session.expire_all()

    assert segment.index_node_hash == "new-hash"


def test_writes_stay_in_the_callers_transaction(sqlite_session: Session) -> None:
    _persist_segment(sqlite_session)
    _persist_segment(sqlite_session, index_node_id="doc-2", index_node_hash="hash-2")
    sqlite_session.commit()
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    store.add_documents(session=sqlite_session, docs=[_document("doc-3")], token_counts=[1])
    store.set_document_hash("doc-1", "new-hash", session=sqlite_session)
    store.delete_document("doc-2", session=sqlite_session)
    sqlite_session.rollback()

    segments = sqlite_session.scalars(select(DocumentSegment).order_by(DocumentSegment.index_node_id)).all()
    assert [(segment.index_node_id, segment.index_node_hash) for segment in segments] == [
        ("doc-1", "hash-1"),
        ("doc-2", "hash-2"),
    ]


def test_attachment_binding_records_its_owner(sqlite_session: Session) -> None:
    sqlite_session.add(make_upload_file(file_id=ATTACHMENT_ID, tenant_id=TENANT_ID))
    sqlite_session.flush()
    attachment = AttachmentDocument(page_content="attachment", metadata={"doc_id": ATTACHMENT_ID})
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    store.add_multimodel_documents_binding("seg-1", [attachment], session=sqlite_session)

    binding = sqlite_session.scalars(select(SegmentAttachmentBinding)).one()
    assert binding.tenant_id == TENANT_ID
    assert binding.dataset_id == DATASET_ID
    assert binding.document_id == DOCUMENT_ID
    assert binding.segment_id == "seg-1"
    assert binding.attachment_id == ATTACHMENT_ID


@pytest.mark.parametrize("existing", [False, True], ids=["insert", "update"])
def test_add_documents_binds_attachments_without_saving_children(sqlite_session: Session, existing: bool) -> None:
    """Given an uploaded file, inserting or updating a segment must bind it even with child saving disabled."""
    if existing:
        _persist_segment(sqlite_session)
    sqlite_session.add(make_upload_file(file_id=ATTACHMENT_ID, tenant_id=TENANT_ID))
    sqlite_session.flush()
    document = _document()
    document.attachments = [AttachmentDocument(page_content="attachment", metadata={"doc_id": ATTACHMENT_ID})]
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    store.add_documents(session=sqlite_session, docs=[document], token_counts=[0], save_child=False)

    segment = sqlite_session.scalars(select(DocumentSegment)).one()
    binding = sqlite_session.scalars(select(SegmentAttachmentBinding)).one()
    assert (binding.segment_id, binding.attachment_id) == (segment.id, ATTACHMENT_ID)


@pytest.mark.parametrize(
    ("attachments", "document_id"),
    [
        (None, DOCUMENT_ID),
        ([], DOCUMENT_ID),
        ([AttachmentDocument(page_content="attachment", metadata={"doc_id": ATTACHMENT_ID})], None),
    ],
    ids=["no-attachments", "empty-attachments", "no-document-id"],
)
def test_attachment_binding_is_skipped(
    sqlite_session: Session, attachments: list[AttachmentDocument] | None, document_id: str | None
) -> None:
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=document_id)

    store.add_multimodel_documents_binding("seg-1", attachments, session=sqlite_session)

    assert sqlite_session.scalar(select(func.count()).select_from(SegmentAttachmentBinding)) == 0


def test_attachment_binding_rejects_missing_upload(sqlite_session: Session) -> None:
    attachment = AttachmentDocument(page_content="attachment", metadata={"doc_id": ATTACHMENT_ID})
    store = DatasetDocumentStore(dataset=_dataset(), user_id=USER_ID, document_id=DOCUMENT_ID)

    with pytest.raises(UploadFileReferenceNotFoundError):
        store.add_multimodel_documents_binding("seg-1", [attachment], session=sqlite_session)

    assert sqlite_session.scalar(select(func.count()).select_from(SegmentAttachmentBinding)) == 0
