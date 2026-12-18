"""Paused reclamation performs no transaction, owner scan, or storage operation."""

import logging

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from configs.feature import FileUploadConfig
from models.model import UploadFile
from repositories.file.upload_file_reclamation import find_referenced_upload_file_ids_in_session
from repositories.file.upload_file_repository import UploadFileRepository
from repositories.workspace.upload_file_references import get_referenced_upload_file_ids
from services.entities.upload_file import UploadFileReferenceCandidate
from services.file_adapters import build_upload_file_reclaimer
from tests.helpers.unit.model_factories import make_account, make_upload_file


def test_reclamation_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", raising=False)
    assert FileUploadConfig().ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION is False
    monkeypatch.setenv("ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", "true")
    assert FileUploadConfig().ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION is True


def test_pausing_deletion_does_not_hide_live_references(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dify_config, "ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", False)
    avatar = make_upload_file()
    owner = make_account()
    owner.avatar = avatar.id
    sqlite_session.add_all([avatar, owner])

    assert find_referenced_upload_file_ids_in_session(
        sqlite_session,
        tenant_id=avatar.tenant_id,
        candidates=(UploadFileReferenceCandidate(avatar.id, avatar.key),),
        reference_queries=(get_referenced_upload_file_ids,),
        retry_on_contention=True,
    ) == {avatar.id}


@pytest.mark.parametrize("in_session", [False, True])
@pytest.mark.parametrize("enabled", [False, True])
def test_reclamation_transaction_and_storage_boundary(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    enabled: bool,
    in_session: bool,
) -> None:
    monkeypatch.setattr(dify_config, "ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", enabled)
    upload = make_upload_file(tenant_id="tenant-1", key="uploads/retained")
    with sqlite_session_factory.begin() as session:
        session.add(upload)
    files = UploadFileRepository(session_factory=sqlite_session_factory)
    reclaimer = build_upload_file_reclaimer(session_factory=sqlite_session_factory, files=files)
    candidates = ("", upload.id, upload.id)
    deleted: list[str] = []
    caplog.set_level(logging.INFO, logger="repositories.file.upload_file_reclamation")

    def unexpected_transaction(*_args: object) -> None:
        pytest.fail("Paused reclamation opened a transaction or savepoint")

    if not enabled:
        event.listen(sqlite_session_factory, "after_transaction_create", unexpected_transaction)
        monkeypatch.setattr("extensions.ext_storage.storage.load_stream", lambda *_: pytest.fail("storage read"))
    try:
        if in_session:
            with sqlite_session_factory() as session:
                result = reclaimer.delete_unreferenced_files_in_session(
                    session, tenant_id=upload.tenant_id, file_ids=candidates, delete_blob=deleted.append
                )
                assert deleted == []
                assert session.in_transaction() is enabled
                if enabled:
                    session.commit()
        else:
            result = reclaimer.delete_unreferenced_files(
                tenant_id=upload.tenant_id, file_ids=candidates, delete_blob=deleted.append
            )
    finally:
        if not enabled:
            event.remove(sqlite_session_factory, "after_transaction_create", unexpected_transaction)

    assert result == ((upload.id,) if enabled else ())
    assert deleted == ([upload.key] if enabled else [])
    with sqlite_session_factory() as session:
        assert (session.get(UploadFile, upload.id) is None) is enabled
    if not enabled:
        assert "tenant_id=tenant-1" in caplog.text
        assert "candidate_count=1" in caplog.text
        assert caplog.text.count(upload.id) == 1
