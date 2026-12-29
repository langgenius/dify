import uuid
from collections.abc import Sequence
from unittest.mock import MagicMock, call, patch

import pytest
from sqlalchemy.orm import Session

import tasks.clean_document_task as task_module
from models.dataset import DocumentSegment, SegmentAttachmentBinding
from models.enums import DataSourceType
from models.model import UploadFile
from services.knowledge.indexing.adapters import cleanup
from services.knowledge.indexing.locks import KnowledgeIndexingLeaseLostError, KnowledgeIndexingLockBusyError
from tasks.clean_document_task import clean_document_task
from tests.helpers.unit.model_factories import make_dataset, make_upload_file


def test_clean_documents_deduplicates_ids_and_refreshes_billing_after_index_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    index_calls: list[dict[str, object]] = []
    relational_calls: list[dict[str, object]] = []
    refreshed: list[str] = []

    monkeypatch.setattr(task_module, "_resolve_tenant_id", lambda **_kwargs: "tenant-1")
    monkeypatch.setattr(
        task_module,
        "clean_document_indexes",
        lambda **kwargs: index_calls.append(kwargs) or "tenant-1",
    )
    monkeypatch.setattr(
        task_module,
        "_delete_document_rows_and_unreferenced_files",
        lambda **kwargs: relational_calls.append(kwargs),
    )
    monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", refreshed.append)

    task_module._clean_documents(
        document_ids=("document-2", "document-1", "document-2"),
        dataset_id="dataset-1",
        doc_form="text_model",
        file_ids=("file-1",),
    )

    assert index_calls[0]["document_ids"] == ("document-1", "document-2")
    assert relational_calls == [
        {
            "tenant_id": "tenant-1",
            "dataset_id": "dataset-1",
            "document_ids": ("document-1", "document-2"),
            "file_ids": ("file-1",),
        }
    ]
    assert refreshed == ["tenant-1"]


def test_clean_documents_retries_before_relational_cleanup_when_index_cleanup_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    relational_calls: list[tuple[str, ...]] = []
    refreshed: list[str] = []

    monkeypatch.setattr(task_module, "_resolve_tenant_id", lambda **_kwargs: "tenant-1")

    def fail_index_cleanup(**_kwargs: object) -> None:
        raise RuntimeError("vector store unavailable")

    monkeypatch.setattr(task_module, "clean_document_indexes", fail_index_cleanup)

    def delete_rows(*, document_ids: Sequence[str], **_kwargs: object) -> None:
        relational_calls.append(tuple(document_ids))

    monkeypatch.setattr(task_module, "_delete_document_rows_and_unreferenced_files", delete_rows)
    monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", refreshed.append)

    with pytest.raises(RuntimeError, match="vector store unavailable"):
        task_module._clean_documents(
            document_ids=("document-1",),
            dataset_id="dataset-1",
            doc_form="text_model",
            file_ids=(),
        )

    assert relational_calls == []
    assert refreshed == []


def test_clean_document_task_preserves_original_celery_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(task_module, "_clean_documents", lambda **kwargs: calls.append(kwargs))

    clean_document_task.run("document-1", "dataset-1", "text_model", "file-1")

    assert calls == [
        {
            "document_ids": ("document-1",),
            "dataset_id": "dataset-1",
            "doc_form": "text_model",
            "file_ids": ("file-1",),
            "final_attempt": False,
        }
    ]
    assert clean_document_task.acks_late is True
    assert clean_document_task.reject_on_worker_lost is True


def test_clean_documents_requires_doc_form() -> None:
    with pytest.raises(ValueError, match="doc_form is required"):
        task_module._clean_documents(
            document_ids=("document-1",),
            dataset_id="dataset-1",
            doc_form="",
            file_ids=(),
        )


def _stub_failing_index_cleanup(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> tuple[list[tuple[str, ...]], list[str]]:
    relational_calls: list[tuple[str, ...]] = []
    refreshed: list[str] = []
    monkeypatch.setattr(task_module, "_resolve_tenant_id", lambda **_kwargs: "tenant-1")

    def fail_index_cleanup(**_kwargs: object) -> None:
        raise error

    def delete_rows(*, document_ids: Sequence[str], **_kwargs: object) -> None:
        relational_calls.append(tuple(document_ids))

    monkeypatch.setattr(task_module, "clean_document_indexes", fail_index_cleanup)
    monkeypatch.setattr(task_module, "_delete_document_rows_and_unreferenced_files", delete_rows)
    monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", refreshed.append)
    return relational_calls, refreshed


def test_clean_documents_still_removes_rows_once_index_cleanup_retries_are_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    relational_calls, refreshed = _stub_failing_index_cleanup(monkeypatch, RuntimeError("vector store unavailable"))

    task_module._clean_documents(
        document_ids=("document-1",),
        dataset_id="dataset-1",
        doc_form="text_model",
        file_ids=(),
        final_attempt=True,
    )

    # The deleted document's rows must not live forever; the orphan is identified for later reaping.
    assert relational_calls == [("document-1",)]
    assert refreshed == []
    assert "dataset_id=dataset-1" in caplog.text
    assert "document-1" in caplog.text


def test_clean_documents_still_removes_rows_after_a_non_retryable_index_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    relational_calls, _refreshed = _stub_failing_index_cleanup(monkeypatch, ValueError("unsupported vector type"))

    # ValueError is never auto-retried, so the first attempt is already terminal for index cleanup.
    task_module._clean_documents(
        document_ids=("document-1",),
        dataset_id="dataset-1",
        doc_form="text_model",
        file_ids=(),
    )

    assert relational_calls == [("document-1",)]


@pytest.mark.parametrize(
    "error",
    [KnowledgeIndexingLockBusyError("busy"), KnowledgeIndexingLeaseLostError("lost")],
)
def test_clean_documents_never_removes_rows_without_the_index_lock(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    relational_calls, _refreshed = _stub_failing_index_cleanup(monkeypatch, error)

    with pytest.raises(type(error)):
        task_module._clean_documents(
            document_ids=("document-1",),
            dataset_id="dataset-1",
            doc_form="text_model",
            file_ids=(),
            final_attempt=True,
        )

    assert relational_calls == []


@pytest.mark.parametrize(("retries", "expected_final"), [(0, False), (7, False), (8, True)])
def test_clean_document_task_reports_final_attempt_only_when_retries_are_exhausted(
    monkeypatch: pytest.MonkeyPatch,
    retries: int,
    expected_final: bool,
) -> None:
    observed: list[object] = []
    monkeypatch.setattr(task_module, "_clean_documents", lambda **kwargs: observed.append(kwargs["final_attempt"]))

    clean_document_task.push_request(retries=retries)
    try:
        clean_document_task.run("document-1", "dataset-1", "text_model", None)
    finally:
        clean_document_task.pop_request()

    assert observed == [expected_final]
    assert task_module.DOCUMENT_CLEANUP_MAX_RETRIES == 8


def _persist_attachment(
    session: Session,
    *,
    document_id: str,
    dataset_id: str,
    tenant_id: str,
    key: str,
) -> tuple[str, str, str]:
    """Persist a high-quality dataset, one segment, and one attachment bound to it."""
    created_by = str(uuid.uuid4())
    dataset = make_dataset(
        dataset_id=dataset_id,
        tenant_id=tenant_id,
        name="Attachment dataset",
        data_source_type=DataSourceType.UPLOAD_FILE,
        indexing_technique="high_quality",
        index_struct='{"type":"pgvector"}',
        created_by=created_by,
    )
    segment = DocumentSegment(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        document_id=document_id,
        position=1,
        content="segment content",
        word_count=2,
        tokens=2,
        created_by=created_by,
        index_node_id="segment-node",
    )
    attachment = make_upload_file(
        tenant_id=tenant_id,
        key=key,
        name=key.rsplit("/", maxsplit=1)[-1],
        extension="png",
        mime_type="image/png",
        created_by=created_by,
        used=True,
    )
    session.add_all([dataset, segment, attachment])
    session.flush()
    binding = SegmentAttachmentBinding(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        document_id=document_id,
        segment_id=segment.id,
        attachment_id=attachment.id,
    )
    session.add(binding)
    session.commit()
    return segment.id, attachment.id, binding.id


class TestSegmentAttachmentRelease:
    """Attachments are released through their bindings and honor retry and global-reference rules."""

    def test_orphan_attachment_is_released_with_the_document(
        self,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        document_id, dataset_id, tenant_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        segment_id, attachment_id, binding_id = _persist_attachment(
            sqlite_session,
            document_id=document_id,
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            key="attachments/orphan.png",
        )
        vector_backend = MagicMock()
        deleted_keys: list[str] = []
        monkeypatch.setattr(cleanup, "Vector", MagicMock(return_value=vector_backend))
        monkeypatch.setattr(task_module.storage, "delete", deleted_keys.append)
        monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", lambda _tenant_id: None)

        clean_document_task.run(document_id, dataset_id, "text_model", None)

        assert vector_backend.delete_by_ids.call_args_list == [call(["segment-node"]), call([attachment_id])]
        sqlite_session.expire_all()
        assert sqlite_session.get(DocumentSegment, segment_id) is None
        assert sqlite_session.get(SegmentAttachmentBinding, binding_id) is None
        assert sqlite_session.get(UploadFile, attachment_id) is None
        assert deleted_keys == ["attachments/orphan.png"]

    def test_failed_release_leaves_bindings_for_a_later_run(
        self,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        document_id, dataset_id, tenant_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        segment_id, attachment_id, binding_id = _persist_attachment(
            sqlite_session,
            document_id=document_id,
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            key="attachments/retry.png",
        )
        vector_backend = MagicMock()
        deleted_keys: list[str] = []
        monkeypatch.setattr(cleanup, "Vector", MagicMock(return_value=vector_backend))
        monkeypatch.setattr(task_module.storage, "delete", deleted_keys.append)
        monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", lambda _tenant_id: None)

        with (
            patch.object(
                task_module,
                "release_document_attachments",
                side_effect=RuntimeError("attachment release failed"),
            ),
            pytest.raises(RuntimeError, match="attachment release failed"),
        ):
            task_module._clean_documents(
                document_ids=(document_id,),
                dataset_id=dataset_id,
                doc_form="text_model",
                file_ids=(),
            )

        sqlite_session.expire_all()
        assert sqlite_session.get(DocumentSegment, segment_id) is not None
        assert sqlite_session.get(SegmentAttachmentBinding, binding_id) is not None
        assert sqlite_session.get(UploadFile, attachment_id) is not None
        assert deleted_keys == []

        task_module._clean_documents(
            document_ids=(document_id,),
            dataset_id=dataset_id,
            doc_form="text_model",
            file_ids=(),
        )

        sqlite_session.expire_all()
        assert sqlite_session.get(DocumentSegment, segment_id) is None
        assert sqlite_session.get(SegmentAttachmentBinding, binding_id) is None
        assert sqlite_session.get(UploadFile, attachment_id) is None
        assert deleted_keys == ["attachments/retry.png"]

    def test_failed_release_still_removes_rows_once_retries_are_exhausted(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        relational_calls: list[tuple[str, ...]] = []
        monkeypatch.setattr(task_module, "_resolve_tenant_id", lambda **_kwargs: "tenant-1")
        monkeypatch.setattr(task_module, "clean_document_indexes", lambda **_kwargs: "tenant-1")
        monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", lambda _tenant_id: None)

        def fail_attachment_release(**_kwargs: object) -> None:
            raise RuntimeError("vector store unavailable")

        def delete_rows(*, document_ids: Sequence[str], **_kwargs: object) -> None:
            relational_calls.append(tuple(document_ids))

        monkeypatch.setattr(task_module, "release_document_attachments", fail_attachment_release)
        monkeypatch.setattr(task_module, "_delete_document_rows_and_unreferenced_files", delete_rows)

        task_module._clean_documents(
            document_ids=("document-1",),
            dataset_id="dataset-1",
            doc_form="text_model",
            file_ids=(),
            final_attempt=True,
        )

        assert relational_calls == [("document-1",)]
        assert "dataset_id=dataset-1" in caplog.text
        assert "document-1" in caplog.text

    def test_attachment_referenced_by_another_segment_keeps_file_while_dropping_vector(
        self,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        document_id, other_document_id = str(uuid.uuid4()), str(uuid.uuid4())
        dataset_id, tenant_id = str(uuid.uuid4()), str(uuid.uuid4())
        _, attachment_id, binding_id = _persist_attachment(
            sqlite_session,
            document_id=document_id,
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            key="attachments/shared-content.png",
        )
        other_segment = DocumentSegment(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            document_id=other_document_id,
            position=1,
            content=f"![shared](/files/{attachment_id}/image-preview)",
            word_count=1,
            tokens=1,
            created_by=str(uuid.uuid4()),
        )
        sqlite_session.add(other_segment)
        sqlite_session.commit()

        vector_backend = MagicMock()
        deleted_keys: list[str] = []
        monkeypatch.setattr(cleanup, "Vector", MagicMock(return_value=vector_backend))
        monkeypatch.setattr(task_module.storage, "delete", deleted_keys.append)
        monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", lambda _tenant_id: None)

        clean_document_task.run(document_id, dataset_id, "text_model", None)

        assert vector_backend.delete_by_ids.call_args_list == [call(["segment-node"]), call([attachment_id])]
        sqlite_session.expire_all()
        assert sqlite_session.get(SegmentAttachmentBinding, binding_id) is None
        assert sqlite_session.get(UploadFile, attachment_id) is not None
        assert deleted_keys == []
