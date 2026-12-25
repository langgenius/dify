from __future__ import annotations

import json
from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from models.dataset import ChildChunk, Dataset, DatasetProcessRule, DocumentSegment, SegmentAttachmentBinding
from models.dataset import Document as DatasetDocument
from models.enums import ProcessRuleMode, SegmentType
from repositories.file.upload_file_repository import lock_and_validate_owned_upload_files_in_session
from services.knowledge.entities.document import ChildDocument, Document
from services.knowledge.indexing.contracts import IndexDataset


class DatasetDocumentStore:
    def __init__(
        self,
        dataset: Dataset,
        user_id: str,
        document_id: str,
    ):
        self._dataset = dataset
        self._user_id = user_id
        self._document_id = document_id

    def add_documents(
        self,
        session: Session,
        docs: Sequence[Document],
        token_counts: list[int],
        save_child: bool = False,
    ) -> None:
        pairs = list(zip(docs, token_counts, strict=True))
        if not pairs:
            return
        if not all(isinstance(doc, Document) for doc in docs):
            raise ValueError("doc must be a Document")

        tenant_id = self._dataset.tenant_id
        dataset_id = self._dataset.id
        scope = (
            DocumentSegment.tenant_id == tenant_id,
            DocumentSegment.dataset_id == dataset_id,
            DocumentSegment.document_id == self._document_id,
        )
        lock_and_validate_owned_upload_files_in_session(
            session,
            tenant_id=tenant_id,
            upload_file_ids=tuple(file.metadata["doc_id"] for doc in docs for file in doc.attachments or ()),
        )
        position = session.scalar(select(func.max(DocumentSegment.position)).where(*scope)) or 0
        nodes = {doc.metadata["doc_id"] for doc in docs}
        segments = {
            row.index_node_id: row
            for row in session.scalars(select(DocumentSegment).where(*scope, DocumentSegment.index_node_id.in_(nodes)))
        }
        if save_child:
            replaced = {
                segments[doc.metadata["doc_id"]].id
                for doc in docs
                if doc.children and doc.metadata["doc_id"] in segments
            }
            if replaced:
                session.execute(
                    delete(ChildChunk).where(
                        ChildChunk.tenant_id == tenant_id,
                        ChildChunk.dataset_id == dataset_id,
                        ChildChunk.document_id == self._document_id,
                        ChildChunk.segment_id.in_(replaced),
                    )
                )

        children_by_segment: dict[str, Sequence[ChildDocument]] = {}
        for doc, tokens in pairs:
            node_id = doc.metadata["doc_id"]
            segment = segments.get(node_id)
            if segment is None:
                position += 1
                segment = DocumentSegment(
                    tenant_id=tenant_id,
                    dataset_id=dataset_id,
                    document_id=self._document_id,
                    index_node_id=node_id,
                    index_node_hash=doc.metadata["doc_hash"],
                    position=position,
                    content=doc.page_content,
                    word_count=len(doc.page_content),
                    tokens=tokens,
                    enabled=False,
                    created_by=self._user_id,
                )
                session.add(segment)
                segments[node_id] = segment
            else:
                segment.content = doc.page_content
                segment.index_node_hash = doc.metadata.get("doc_hash")
                segment.word_count = len(doc.page_content)
                segment.tokens = tokens
            if answer := doc.metadata.pop("answer", None):
                segment.answer = answer
            if save_child and doc.children:
                children_by_segment[node_id] = doc.children

        session.flush()
        for doc in docs:
            for attachment in doc.attachments or ():
                session.add(
                    SegmentAttachmentBinding(
                        tenant_id=tenant_id,
                        dataset_id=dataset_id,
                        document_id=self._document_id,
                        segment_id=segments[doc.metadata["doc_id"]].id,
                        attachment_id=attachment.metadata["doc_id"],
                    )
                )
        for node_id, children in children_by_segment.items():
            for index, child in enumerate(children, start=1):
                session.add(
                    ChildChunk(
                        tenant_id=tenant_id,
                        dataset_id=dataset_id,
                        document_id=self._document_id,
                        segment_id=segments[node_id].id,
                        position=index,
                        index_node_id=child.metadata.get("doc_id"),
                        index_node_hash=child.metadata.get("doc_hash"),
                        content=child.page_content,
                        word_count=len(child.page_content),
                        type=SegmentType.AUTOMATIC,
                        created_by=self._user_id,
                    )
                )
        session.flush()


def save_parent_mode(session: Session, document: DatasetDocument, parent_mode: str) -> None:
    rule = DatasetProcessRule(
        dataset_id=document.dataset_id,
        mode=ProcessRuleMode.HIERARCHICAL,
        rules=json.dumps({"parent_mode": parent_mode}),
        created_by=document.created_by,
    )
    session.add(rule)
    session.flush()
    document.dataset_process_rule_id = rule.id
    session.add(document)


def child_node_ids_for_segments(
    session: Session, dataset: Dataset | IndexDataset, node_ids: Sequence[str]
) -> list[str]:
    ids = session.scalars(
        select(ChildChunk.index_node_id)
        .join(DocumentSegment, ChildChunk.segment_id == DocumentSegment.id)
        .where(
            DocumentSegment.tenant_id == dataset.tenant_id,
            DocumentSegment.dataset_id == dataset.id,
            DocumentSegment.index_node_id.in_(node_ids),
            ChildChunk.tenant_id == dataset.tenant_id,
            ChildChunk.dataset_id == dataset.id,
            ChildChunk.document_id == DocumentSegment.document_id,
        )
    )
    return [node_id for node_id in ids if node_id]


def delete_index_children(
    session: Session, dataset: Dataset | IndexDataset, node_ids: Sequence[str] | None = None
) -> None:
    statement = delete(ChildChunk).where(ChildChunk.tenant_id == dataset.tenant_id, ChildChunk.dataset_id == dataset.id)
    if node_ids is not None:
        statement = statement.where(ChildChunk.index_node_id.in_(node_ids))
    session.execute(statement)
    session.flush()
