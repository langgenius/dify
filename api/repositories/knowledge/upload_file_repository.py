"""SQLAlchemy repository for upload files used by knowledge extraction."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.model import UploadFile
from repositories.file.file_grant_repository import apply_upload_file_filters
from repositories.file.upload_file_repository import get_upload_files_in_session
from services.entities.file_access import FileAccessScopeView
from services.extraction.contracts import UploadFileExtractionInput


def get_query_file_key(
    session: Session, *, tenant_id: str, file_id: str, scope: FileAccessScopeView | None
) -> str | None:
    statement = select(UploadFile).where(UploadFile.tenant_id == tenant_id, UploadFile.id == file_id)
    upload = session.scalar(apply_upload_file_filters(statement, scope=scope))
    return upload.key if upload else None


def query_upload_extraction_inputs(
    session: Session, *, workspace_id: str, file_ids: Sequence[str]
) -> dict[str, UploadFileExtractionInput]:
    """Read detached extraction inputs without changing the caller's session lifecycle."""
    return {
        upload.id: UploadFileExtractionInput.model_validate(upload)
        for upload in get_upload_files_in_session(session, tenant_id=workspace_id, upload_file_ids=file_ids).values()
    }


class SQLAlchemyKnowledgeUploadRepository:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_by_id(self, *, workspace_id: str, file_id: str) -> UploadFileExtractionInput | None:
        return self.get_by_ids(workspace_id=workspace_id, file_ids=(file_id,)).get(file_id)

    def get_by_ids(self, *, workspace_id: str, file_ids: Sequence[str]) -> dict[str, UploadFileExtractionInput]:
        with self._session_factory() as session:
            return query_upload_extraction_inputs(session, workspace_id=workspace_id, file_ids=file_ids)

    def _get_files(self, *, workspace_id: str, file_ids: Sequence[str]) -> dict[str, UploadFile]:
        with self._session_factory() as session:
            return get_upload_files_in_session(session, tenant_id=workspace_id, upload_file_ids=file_ids)

    def get_existing_file_ids(self, *, workspace_id: str, file_ids: Sequence[str]) -> frozenset[str]:
        if not file_ids:
            return frozenset()
        return frozenset(self._get_files(workspace_id=workspace_id, file_ids=file_ids))

    def get_file_name(self, *, workspace_id: str, upload_file_id: str) -> str | None:
        upload = self._get_files(workspace_id=workspace_id, file_ids=(upload_file_id,)).get(upload_file_id)
        return upload.name if upload is not None else None
