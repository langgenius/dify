"""Unit tests for create_segment_to_index error persistence."""

from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.models.document import Document as RagDocument
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus
from tasks import create_segment_to_index_task as task_module
from tasks.create_segment_to_index_task import create_segment_to_index


def _persist_waiting_segment(session: Session) -> DocumentSegment:
    tenant_id = str(uuid4())
    dataset = Dataset(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="Dataset",
        data_source_type=DataSourceType.UPLOAD_FILE,
        indexing_technique=IndexTechniqueType.ECONOMY,
        created_by=str(uuid4()),
    )
    document = Document(
        id=str(uuid4()),
        tenant_id=tenant_id,
        dataset_id=dataset.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch=str(uuid4()),
        name="Document",
        created_from=DocumentCreatedFrom.WEB,
        created_by=str(uuid4()),
        indexing_status=IndexingStatus.COMPLETED,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
        enabled=True,
        archived=False,
    )
    session.add_all([dataset, document])
    segment = DocumentSegment(
        tenant_id=tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=1,
        content="original content",
        answer=None,
        word_count=2,
        tokens=2,
        keywords=None,
        index_node_id="node-1",
        index_node_hash="hash-1",
        hit_count=0,
        enabled=True,
        status=SegmentStatus.WAITING,
        created_by=document.created_by,
    )
    session.add(segment)
    session.commit()
    return segment


def test_segment_task_rolls_back_index_writes_before_persisting_failure(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    monkeypatch.setattr(task_module.session_factory, "create_session", sqlite_session_factory)
    segment = _persist_waiting_segment(sqlite_session)
    deleted: list[str] = []
    processor = MagicMock()

    def fail_load(_dataset: Dataset, _documents: list[RagDocument], **kwargs: object) -> None:
        session = kwargs["session"]
        assert isinstance(session, Session)
        session.execute(
            update(DocumentSegment)
            .where(DocumentSegment.id == segment.id)
            .values(content="corrupted by failed load")
            .execution_options(synchronize_session=False)
        )
        raise RuntimeError("load failed")

    processor.load.side_effect = fail_load

    create_segment_to_index(
        segment.id,
        processor_factory=lambda _form: processor,
        delete_marker=deleted.append,
    )

    with sqlite_session_factory() as observer:
        stored = observer.get_one(DocumentSegment, segment.id)
        assert stored.content == "original content"
        assert stored.status == SegmentStatus.ERROR
        assert stored.enabled is False
        assert stored.error == "load failed"
    assert deleted == [f"segment_{segment.id}_indexing"]
