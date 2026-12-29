from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

import tasks.document_indexing_task as task_module
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from enums import DeploymentEdition
from models.dataset import Document
from models.enums import IndexingStatus
from repositories.knowledge.document_repository import require_indexing_document
from services.knowledge.entities.resource_scope import DocumentRef
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_dataset, make_document


def test_pausing_one_document_preserves_sibling_indexing_and_summaries(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Given a paused middle document, the batch completes and queues summaries for both siblings only."""
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    first, paused, last = (str(uuid4()) for _ in range(3))
    document_ids = [first, paused, last]
    with sqlite_session_factory.begin() as session:
        dataset = make_dataset(indexing_technique=IndexTechniqueType.HIGH_QUALITY)
        dataset.summary_index_setting = {"enable": True}
        dataset_id = dataset.id
        session.add(dataset)
        for position, document_id in enumerate(document_ids, start=1):
            document = make_document(
                document_id=document_id,
                dataset_id=dataset_id,
                position=position,
                doc_form=IndexStructureType.PARAGRAPH_INDEX,
            )
            document.indexing_status = IndexingStatus.WAITING
            document.need_summary = True
            document.is_paused = document_id == paused
            session.add(document)

    class IndexingRunner:
        def run(self, refs: list[DocumentRef]) -> None:
            with sqlite_session_factory.begin() as writer:
                for ref in refs:
                    require_indexing_document(writer, ref).indexing_status = IndexingStatus.COMPLETED

    queued_ids: list[str] = []

    def record_summary(_dataset_id: str, document_id: str, _options: None) -> None:
        queued_ids.append(document_id)

    monkeypatch.setattr(task_module, "build_document_indexing_service", lambda **_kwargs: IndexingRunner())
    monkeypatch.setattr(task_module.generate_summary_index_task, "delay", record_summary)

    task_module._document_indexing(dataset_id, document_ids)

    with sqlite_session_factory() as session:
        assert session.get_one(Document, first).indexing_status == IndexingStatus.COMPLETED
        assert session.get_one(Document, paused).is_paused
        assert session.get_one(Document, last).indexing_status == IndexingStatus.COMPLETED
    assert sorted(queued_ids) == sorted([first, last])
