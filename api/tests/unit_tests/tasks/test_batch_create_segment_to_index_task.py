from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from models.dataset import Dataset, Document, DocumentSegment
from models.enums import DataSourceType, DocumentCreatedFrom, IndexingStatus, SegmentStatus
from models.model import UploadFile
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.segments.contracts import SegmentImportResult
from tasks.batch_create_segment_to_index_task import batch_create_segment_to_index_task


@pytest.mark.parametrize("failure", [None, "download"])
@pytest.mark.parametrize("foreign_owner", [None, "dataset", "document_tenant", "document_dataset", "upload"])
def test_batch_create_segment_to_index_task_validates_scope_and_indexes_committed_batch(
    sqlite_session: Session,
    sqlite_engine: Engine,
    foreign_owner: str | None,
    failure: str | None,
) -> None:
    tenant_id = str(uuid4())
    user_id = str(uuid4())
    dataset = Dataset(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="Batch import dataset",
        data_source_type=DataSourceType.UPLOAD_FILE,
        created_by=user_id,
        indexing_technique=IndexTechniqueType.ECONOMY,
    )
    document = Document(
        id=str(uuid4()),
        tenant_id=tenant_id,
        dataset_id=dataset.id,
        position=1,
        data_source_type=DataSourceType.UPLOAD_FILE,
        batch="batch-1",
        name="document.txt",
        created_from=DocumentCreatedFrom.WEB,
        created_by=user_id,
        indexing_status=IndexingStatus.COMPLETED,
        enabled=True,
        archived=False,
        doc_form=IndexStructureType.PARAGRAPH_INDEX,
        word_count=0,
    )
    upload_file = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.LOCAL,
        key="batch-import.csv",
        name="batch-import.csv",
        size=32,
        extension=".csv",
        mime_type="text/csv",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=user_id,
        created_at=datetime.now(UTC),
        used=False,
    )
    existing_segment = DocumentSegment(
        tenant_id=tenant_id,
        dataset_id=dataset.id,
        document_id=document.id,
        position=7,
        content="existing",
        word_count=1,
        tokens=1,
        created_by=user_id,
        index_node_id="existing-node",
        index_node_hash="existing-hash",
        status=SegmentStatus.COMPLETED,
    )
    if foreign_owner == "dataset":
        dataset.tenant_id = str(uuid4())
    elif foreign_owner == "document_tenant":
        document.tenant_id = str(uuid4())
    elif foreign_owner == "document_dataset":
        document.dataset_id = str(uuid4())
    elif foreign_owner == "upload":
        upload_file.tenant_id = str(uuid4())
    sqlite_session.add_all([dataset, document, upload_file, existing_segment])
    sqlite_session.commit()

    def mock_download(_key: str, file_path: str) -> None:
        if failure == "download":
            raise RuntimeError("download failed")
        Path(file_path).write_bytes(b"\xef\xbb\xbfcontent\r\nfirst\r\n")

    def import_csv(ref: DocumentRef, *, actor_id: str, lines: TextIO) -> SegmentImportResult:
        assert ref == DatasetRef(tenant_id, dataset.id).document(document.id)
        assert actor_id == user_id
        assert lines.read() == "content\r\nfirst\r\n"
        return SegmentImportResult(success_count=1, failed_count=0, errors=())

    max_position_queries: list[str] = []

    def count_max_position_query(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        normalized_statement = statement.lower()
        if "max(" in normalized_statement and "document_segments.position" in normalized_statement:
            max_position_queries.append(statement)

    job_id = str(uuid4())
    event.listen(sqlite_engine, "before_cursor_execute", count_max_position_query)
    try:
        with (
            patch("tasks.batch_create_segment_to_index_task.storage.download", side_effect=mock_download) as download,
            patch("extensions.ext_application_services.application_services") as services,
            patch("tasks.batch_create_segment_to_index_task.redis_client.setex") as set_status,
        ):
            imported = services.return_value.knowledge.segments.import_segments
            imported.side_effect = import_csv
            expectation = (
                pytest.raises(RuntimeError, match="download failed")
                if foreign_owner is None and failure
                else nullcontext()
            )
            with expectation:
                batch_create_segment_to_index_task(
                    job_id=job_id,
                    upload_file_id=upload_file.id,
                    dataset_id=dataset.id,
                    document_id=document.id,
                    tenant_id=tenant_id,
                    user_id=user_id,
                )
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", count_max_position_query)

    set_status.assert_any_call(f"segment_batch_import_{job_id}_dataset_{tenant_id}", 600, dataset.id)
    if foreign_owner is not None:
        download.assert_not_called()
        services.assert_not_called()
        assert not max_position_queries
        assert sqlite_session.scalars(select(DocumentSegment.id)).all() == [existing_segment.id]
        return

    if failure:
        set_status.assert_any_call(f"segment_batch_import_{job_id}", 600, "error")
        services.assert_not_called()
        return

    positions = sqlite_session.scalars(
        select(DocumentSegment.position)
        .where(DocumentSegment.document_id == document.id)
        .order_by(DocumentSegment.position)
    ).all()
    # The worker delegates all persistence and indexing to the shared command.
    assert positions == [7]
    assert not max_position_queries
    imported.assert_called_once()
    set_status.assert_any_call(f"segment_batch_import_{job_id}", 600, "completed")
    result = SegmentImportResult.model_validate_json(set_status.call_args_list[-2].args[2])
    assert (result.success_count, result.failed_count) == (1, 0)
