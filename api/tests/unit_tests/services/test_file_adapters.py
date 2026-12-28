"""Regression tests for the owner checks used by upload file cleanup."""

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import SegmentAttachmentBinding
from models.model import MessageAnnotation
from repositories.file.upload_file_repository import UploadFileRepository
from services.file_adapters import build_upload_file_reclaimer
from tests.helpers.unit.model_factories import make_app, make_upload_file


def test_segment_attachment_skips_chat_queries(sqlite_session_factory: sessionmaker[Session]) -> None:
    upload = make_upload_file()
    binding = SegmentAttachmentBinding(
        tenant_id=upload.tenant_id,
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="segment-1",
        attachment_id=upload.id,
    )
    reclaimer = build_upload_file_reclaimer(
        session_factory=sqlite_session_factory, files=UploadFileRepository(session_factory=sqlite_session_factory)
    )
    statements: list[str] = []
    with sqlite_session_factory.begin() as session:
        session.add_all([upload, binding])
        session.flush()

        @event.listens_for(session.connection(), "before_cursor_execute")
        def record_sql(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
            statements.append(statement)

        deleted = reclaimer.delete_unreferenced_files_in_session(
            session, tenant_id=upload.tenant_id, file_ids=(upload.id,), delete_blob=pytest.fail
        )

    assert deleted == ()
    assert any("segment_attachment_bindings" in sql for sql in statements)
    assert not any(
        table in sql
        for sql in statements
        for table in ("message_files", "conversations", "messages", "message_annotations")
    )


@pytest.mark.parametrize("scan_full_chat_history", [False, True], ids=["online", "maintenance"])
def test_annotation_text_alone_does_not_retain_uploads(
    sqlite_session_factory: sessionmaker[Session], scan_full_chat_history: bool
) -> None:
    app = make_app()
    question = make_upload_file(key="uploads/question.png")
    answer = make_upload_file(key="uploads/answer.png")
    with sqlite_session_factory.begin() as session:
        session.add_all([app, question, answer])
        session.add(
            MessageAnnotation(
                app_id=app.id,
                account_id="account-1",
                question=f"![question](/files/{question.id}/image-preview)",
                content=f"![answer](/files/{answer.id}/image-preview)",
            )
        )

    reclaimer = build_upload_file_reclaimer(
        session_factory=sqlite_session_factory,
        files=UploadFileRepository(session_factory=sqlite_session_factory),
        scan_full_chat_history=scan_full_chat_history,
    )
    deleted_blobs: list[str] = []
    deleted = reclaimer.delete_unreferenced_files(
        tenant_id=app.tenant_id, file_ids=(question.id, answer.id), delete_blob=deleted_blobs.append
    )
    assert set(deleted) == {question.id, answer.id}
    assert set(deleted_blobs) == {question.key, answer.key}
