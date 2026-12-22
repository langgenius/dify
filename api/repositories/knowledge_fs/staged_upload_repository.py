"""Staged-upload rows of KnowledgeFS, with the upload files and stored bytes they own.

Every change locks the row first and runs in its own short session, so two requests for the same
upload see each other's decisions. The domain decides each step; this module applies it.

A row that ends (aborted or expired) is committed first, marked in ``last_error_code`` as still
owing the removal of its stored file. Files are removed after that commit, never inside the row's
transaction; the mark is cleared once the removal succeeded, and a removal that fails is retried by
the next cleanup run within ``FILE_RELEASE_RETRY_WINDOW``.
"""

import logging
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from domain.knowledge_fs.staged_upload import (
    ENDED_STATUSES,
    EXPIRABLE_STATUSES,
    FILE_RELEASE_RETRY_WINDOW,
    StagedUploadAbortStep,
    StagedUploadClaimStep,
    StagedUploadFileRelease,
    StagedUploadFinishStep,
    abort_step,
    claim_step,
    finish_step,
    holds_claim,
    records_claim_failure,
)
from enums.knowledge_fs import KnowledgeFSStagedUploadStatus
from models.knowledge_fs import KnowledgeFSControlSpaceState, KnowledgeFSStagedUpload
from models.model import UploadFile
from repositories.sqlalchemy_knowledge_fs_control_space_repository import SQLAlchemyKnowledgeFSControlSpaceRepository
from services.knowledge_fs.uploads.claims import claimed_document
from services.knowledge_fs.uploads.contracts import (
    ClaimedDocument,
    ClaimReplay,
    ClaimToRun,
    NewStagedUpload,
    PreparedUploadSession,
    StagedClaimFile,
    StagedUpload,
    StoredFile,
)
from services.knowledge_fs.uploads.errors import (
    KnowledgeFSStagedUploadConflictError,
    KnowledgeFSStagedUploadNotFoundError,
)

logger = logging.getLogger(__name__)


class StoredBytes(Protocol):
    """The part of Dify's file storage the rows need: removing a file's bytes."""

    def delete(self, filename: str) -> None: ...


class SQLAlchemyStagedUploadRepository:
    def __init__(self, *, session_maker: sessionmaker[Session], storage: StoredBytes) -> None:
        self._session_maker = session_maker
        self._storage = storage

    def add(self, upload: NewStagedUpload) -> StagedUpload:
        row = KnowledgeFSStagedUpload(
            tenant_id=upload.workspace_id,
            account_id=upload.account_id,
            upload_file_id=upload.file.id,
            file_name=upload.file.name,
            content_type=upload.content_type,
            size_bytes=upload.file.size,
            checksum_sha256_base64=upload.checksum_sha256_base64,
            expires_at=_naive(upload.expires_at),
        )
        try:
            with self._session_maker(expire_on_commit=False) as session:
                session.add(row)
                session.commit()
        except Exception:
            self._discard_unreferenced_file(upload.file)
            raise
        return StagedUpload(
            id=row.id,
            file_name=row.file_name,
            content_type=row.content_type,
            size_bytes=row.size_bytes,
            status=row.status,
            expires_at=row.expires_at,
        )

    def begin_claim(
        self, *, workspace_id: str, account_id: str, upload_id: str, control_space_id: str, now: datetime
    ) -> ClaimReplay | ClaimToRun:
        with self._session_maker(expire_on_commit=False) as session:
            row = session.scalar(_owned(workspace_id, account_id, upload_id).with_for_update())
            if row is None:
                raise KnowledgeFSStagedUploadNotFoundError("KnowledgeFS staged upload was not found")
            file = session.get(UploadFile, row.upload_file_id)
            if file is None or file.tenant_id != workspace_id or file.created_by != account_id:
                raise KnowledgeFSStagedUploadNotFoundError("KnowledgeFS staged upload file was not found")
            step = claim_step(
                status=row.status,
                claimed_space_id=row.control_space_id,
                requested_space_id=control_space_id,
                has_upload_session=row.upload_session_id is not None,
                expires_at=row.expires_at,
                now=_naive(now),
            )
            match step:
                case StagedUploadClaimStep.REPLAY:
                    return ClaimReplay(document=claimed_document(row.id, row.document_asset_id, row.compilation_job_id))
                case StagedUploadClaimStep.OTHER_SPACE:
                    raise KnowledgeFSStagedUploadConflictError("KnowledgeFS staged upload belongs to another Space")
                case StagedUploadClaimStep.EXPIRE:
                    row.status = KnowledgeFSStagedUploadStatus.EXPIRED
                    row.row_version += 1
                    session.commit()
                    raise KnowledgeFSStagedUploadNotFoundError("KnowledgeFS staged upload has expired")
                case StagedUploadClaimStep.LEAVE_FOR_CLEANUP | StagedUploadClaimStep.ENDED:
                    raise KnowledgeFSStagedUploadNotFoundError("KnowledgeFS staged upload has expired")
                case StagedUploadClaimStep.START:
                    row.status = KnowledgeFSStagedUploadStatus.CLAIMING
                    row.control_space_id = control_space_id
                    row.last_error_code = None
                    row.row_version += 1
                    session.commit()
                    return _to_run(row, file.key)
                case StagedUploadClaimStep.RESUME:
                    return _to_run(row, file.key)

    def active_knowledge_space_id(self, *, workspace_id: str, control_space_id: str) -> str | None:
        with self._session_maker() as session:
            control_space = SQLAlchemyKnowledgeFSControlSpaceRepository(session).get(
                tenant_id=workspace_id, control_space_id=control_space_id
            )
            if control_space is None or control_space.state is not KnowledgeFSControlSpaceState.ACTIVE:
                return None
            return control_space.knowledge_space_id

    def record_upload_session(
        self,
        *,
        workspace_id: str,
        account_id: str,
        upload_id: str,
        control_space_id: str,
        knowledge_space_id: str,
        upload_session_id: str,
    ) -> bool:
        with self._session_maker() as session:
            row = session.scalar(_owned(workspace_id, account_id, upload_id).with_for_update())
            if row is None or not holds_claim(row.status):
                return False
            row.control_space_id = control_space_id
            row.knowledge_space_id = knowledge_space_id
            row.upload_session_id = upload_session_id
            row.row_version += 1
            session.commit()
            return True

    def finish_claim(
        self,
        *,
        workspace_id: str,
        account_id: str,
        upload_id: str,
        document_asset_id: str,
        compilation_job_id: str,
        now: datetime,
    ) -> ClaimedDocument:
        with self._session_maker(expire_on_commit=False) as session:
            row = session.scalar(_owned(workspace_id, account_id, upload_id).with_for_update())
            if row is None:
                raise KnowledgeFSStagedUploadNotFoundError("KnowledgeFS staged upload was not found")
            step = finish_step(row.status)
            if step is StagedUploadFinishStep.CHANGED:
                raise KnowledgeFSStagedUploadConflictError("KnowledgeFS staged upload claim changed")
            if step is StagedUploadFinishStep.FINISH:
                claimed_at = _naive(now)
                row.document_asset_id = document_asset_id
                row.compilation_job_id = compilation_job_id
                row.claimed_at = claimed_at
                row.status = KnowledgeFSStagedUploadStatus.CLAIMED
                row.last_error_code = None
                row.row_version += 1
                file = session.get(UploadFile, row.upload_file_id)
                if file is not None:
                    file.used = True
                    file.used_by = account_id
                    file.used_at = claimed_at
                session.commit()
            return claimed_document(row.id, row.document_asset_id, row.compilation_job_id)

    def record_claim_failure(self, *, workspace_id: str, account_id: str, upload_id: str, error_code: str) -> None:
        with self._session_maker() as session:
            row = session.scalar(_owned(workspace_id, account_id, upload_id).with_for_update())
            if row is None or not records_claim_failure(row.status):
                return
            row.status = KnowledgeFSStagedUploadStatus.FAILED
            row.last_error_code = error_code
            row.row_version += 1
            session.commit()

    def abort(self, *, workspace_id: str, account_id: str, upload_id: str) -> StagedUploadAbortStep | None:
        with self._session_maker() as session:
            row = session.scalar(_owned(workspace_id, account_id, upload_id).with_for_update())
            if row is None:
                return None
            step = abort_step(status=row.status, has_upload_session=row.upload_session_id is not None)
            if step is StagedUploadAbortStep.ABORT:
                row.status = KnowledgeFSStagedUploadStatus.ABORTED
                row.last_error_code = _file_release(session, row)
                row.row_version += 1
                session.commit()
        if step is StagedUploadAbortStep.ABORT:
            self._release_files(_owing_files().where(KnowledgeFSStagedUpload.id == upload_id))
        return step

    def expire_unclaimed(self, *, now: datetime, limit: int) -> int:
        with self._session_maker() as session:
            rows: Sequence[KnowledgeFSStagedUpload] = session.scalars(
                sa.select(KnowledgeFSStagedUpload)
                .where(
                    KnowledgeFSStagedUpload.status.in_(EXPIRABLE_STATUSES),
                    KnowledgeFSStagedUpload.expires_at <= _naive(now),
                    KnowledgeFSStagedUpload.upload_session_id.is_(None),
                )
                .order_by(KnowledgeFSStagedUpload.expires_at, KnowledgeFSStagedUpload.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            ).all()
            for row in rows:
                row.status = KnowledgeFSStagedUploadStatus.EXPIRED
                row.last_error_code = _file_release(session, row)
                row.row_version += 1
            expired = [row.id for row in rows]
            session.commit()
        # The retry window must not skip the first removal: a row may be reached long after its expiry.
        self._release_files(_owing_files().where(KnowledgeFSStagedUpload.id.in_(expired)))
        self._release_files(
            _owing_files()
            .where(
                KnowledgeFSStagedUpload.id.not_in(expired),
                KnowledgeFSStagedUpload.expires_at > _naive(now - FILE_RELEASE_RETRY_WINDOW),
            )
            .order_by(KnowledgeFSStagedUpload.expires_at, KnowledgeFSStagedUpload.id)
            .limit(limit)
        )
        return len(expired)

    def _release_files(self, owing: sa.Select[tuple[str, str]]) -> None:
        """Remove the stored files of the ended rows ``owing`` selects, then clear each row's mark.

        Precondition: every selected row is committed as ended and marked. Postcondition: each row
        whose file was removed is no longer marked; a failed removal is logged and stays marked.
        Removing a file twice does nothing, so two cleanup runs may overlap.
        """
        with self._session_maker() as session:
            files = session.execute(owing).tuples().all()
        released = [upload_id for upload_id, key in files if self._removed(key)]
        if released:
            with self._session_maker() as session:
                session.execute(
                    sa.update(KnowledgeFSStagedUpload)
                    .where(
                        KnowledgeFSStagedUpload.id.in_(released),
                        KnowledgeFSStagedUpload.last_error_code == StagedUploadFileRelease.PENDING,
                    )
                    .values(last_error_code=None)
                )
                session.commit()

    def _removed(self, key: str) -> bool:
        """Remove one stored file; ``False`` when storage failed, so the row stays marked."""
        try:
            self._storage.delete(key)
        except Exception:
            logger.exception("Could not remove the stored file of an ended KnowledgeFS staged upload")
            return False
        return True

    def _discard_unreferenced_file(self, file: StoredFile) -> None:
        """Remove a file whose staged row could not be written, unless a committed row owns it.

        Precondition: the insert for ``file`` failed and was rolled back. Postcondition: when no
        staged row references the file, its bytes and its ``UploadFile`` row are gone; otherwise
        both stay with the row that owns them.
        """
        with self._session_maker() as session:
            owned = session.scalar(
                sa.select(KnowledgeFSStagedUpload.id).where(KnowledgeFSStagedUpload.upload_file_id == file.id).limit(1)
            )
            if owned is not None:
                return
            self._storage.delete(file.key)
            stored = session.get(UploadFile, file.id)
            if stored is not None:
                session.delete(stored)
                session.commit()


def _owned(workspace_id: str, account_id: str, upload_id: str) -> sa.Select[tuple[KnowledgeFSStagedUpload]]:
    return sa.select(KnowledgeFSStagedUpload).where(
        KnowledgeFSStagedUpload.id == upload_id,
        KnowledgeFSStagedUpload.tenant_id == workspace_id,
        KnowledgeFSStagedUpload.account_id == account_id,
    )


def _file_release(session: Session, row: KnowledgeFSStagedUpload) -> StagedUploadFileRelease | None:
    """The mark an ending row gets: pending while its ``UploadFile`` row still exists, else none."""
    return StagedUploadFileRelease.PENDING if session.get(UploadFile, row.upload_file_id) is not None else None


def _owing_files() -> sa.Select[tuple[str, str]]:
    """Ended rows still marked as owing the removal of their file, with the file's storage key.

    A row with an upload session never owes it: KnowledgeFS may be reading the file.
    """
    return (
        sa.select(KnowledgeFSStagedUpload.id, UploadFile.key)
        .join(UploadFile, UploadFile.id == KnowledgeFSStagedUpload.upload_file_id)
        .where(
            KnowledgeFSStagedUpload.status.in_(ENDED_STATUSES),
            KnowledgeFSStagedUpload.last_error_code == StagedUploadFileRelease.PENDING,
            KnowledgeFSStagedUpload.upload_session_id.is_(None),
        )
    )


def _naive(moment: datetime) -> datetime:
    """The UTC moment as the rows store it: without a time zone."""
    return moment.replace(tzinfo=None)


def _to_run(row: KnowledgeFSStagedUpload, file_key: str) -> ClaimToRun:
    return ClaimToRun(
        file=StagedClaimFile(
            id=row.id,
            file_name=row.file_name,
            content_type=row.content_type,
            size_bytes=row.size_bytes,
            checksum_sha256_base64=row.checksum_sha256_base64,
            upload_file_id=row.upload_file_id,
            upload_file_key=file_key,
        ),
        prepared_session=None
        if row.upload_session_id is None
        else PreparedUploadSession(upload_session_id=row.upload_session_id, knowledge_space_id=row.knowledge_space_id),
    )
