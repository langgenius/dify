import logging
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from core.logging import security_audit
from extensions.otel import propagate_context
from models.dataset import Dataset, Document
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus
from services.knowledge.entities.resource_scope import DocumentRef
from services.knowledge.indexing.execution import DocumentIndexingService
from tasks.document_indexing_task import document_indexing_task


def test_indexing_binds_each_persisted_document_to_the_celery_delivery(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    dataset = Dataset(id=str(uuid4()), tenant_id=str(uuid4()), name="Test", created_by=str(uuid4()))
    documents = [
        Document(
            id=str(uuid4()),
            tenant_id=dataset.tenant_id,
            dataset_id=dataset.id,
            position=i,
            name="private-filename",
            batch=f"batch-{i}",
            created_from=DocumentCreatedFrom.WEB,
            created_by=dataset.created_by,
            data_source_type=DataSourceType.UPLOAD_FILE,
            indexing_status=IndexingStatus.WAITING,
        )
        for i in (1, 2)
    ]
    sqlite_session.add_all([dataset, *documents])
    sqlite_session.commit()
    observed: list[dict[str, str]] = []

    def index(_service: DocumentIndexingService, refs: list[DocumentRef]) -> None:
        with ThreadPoolExecutor(max_workers=1) as executor:
            context = executor.submit(propagate_context(security_audit.embedding_metadata), None).result()
        assert refs[0].document_id == context["document_id"]
        observed.append(context)

    monkeypatch.setattr(DocumentIndexingService, "run", index)
    caplog.set_level(logging.INFO, logger=security_audit.logger.name)
    document_ids = [doc.id for doc in documents]
    document_indexing_task.apply(args=(dataset.id, [*document_ids, "missing"]), task_id="delivery", throw=True)
    assert observed == [
        {"dataset_id": dataset.id, "document_id": doc.id, "batch_id": doc.batch, "index_task_id": "delivery"}
        for doc in documents
    ]
    assert security_audit.embedding_metadata(None) == {}
    assert "private-filename" not in caplog.text
