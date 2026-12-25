"""The uploaded files that KnowledgeFS query images name, read and marked used in one session."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from core.app.file_access import FileAccessControllerProtocol
from enums.creator import CreatorUserRole
from graphon.file import helpers as file_helpers
from libs.datetime_utils import naive_utc_now
from models.enums import ApiTokenType
from models.model import ApiToken, UploadFile
from models.tools import ToolFile
from repositories.file.upload_file_repository import UploadFileRepository, get_upload_files_in_session
from services.entities.upload_file import UploadFileRecord
from services.knowledge_fs.errors import QUERY_IMAGE_MAX_TOTAL_BYTES, KnowledgeFSQueryImageError
from services.knowledge_fs.query_image_files import (
    KnowledgeFSQueryImageMetadata,
    KnowledgeFSQueryImagePreview,
    QueryImageFile,
    QueryImageKind,
    image_actor,
    normalized_reference_ids,
    validate_image_metadata,
)


def _require_active_key(session: Session, *, tenant_id: str, api_token_id: str, lock: bool = False) -> None:
    # Dataset credentials are revoked by deleting ApiToken. Recheck at admission and at byte
    # loading so a previously admitted capability never resurrects a removed credential.
    statement = sa.select(ApiToken.id).where(
        ApiToken.id == api_token_id,
        ApiToken.tenant_id == tenant_id,
        ApiToken.type == ApiTokenType.DATASET,
    )
    if lock:
        statement = statement.with_for_update(read=True)
    if session.scalar(statement) is None:
        raise KnowledgeFSQueryImageError("QUERY_IMAGE_NOT_FOUND", "Query image was not found")


def _owned_uploads(session: Session, *, tenant_id: str, account_id: str, file_ids: Sequence[str]) -> list[UploadFile]:
    role, actor_id = image_actor(account_id)
    if role is CreatorUserRole.DATASET_API_KEY:
        _require_active_key(session, tenant_id=tenant_id, api_token_id=actor_id)
    by_id = get_upload_files_in_session(session, tenant_id=tenant_id, upload_file_ids=file_ids)
    rows = []
    for file_id in file_ids:
        row = by_id.get(file_id)
        if row is None or row.tenant_id != tenant_id or row.created_by_role != role or row.created_by != actor_id:
            raise KnowledgeFSQueryImageError("QUERY_IMAGE_NOT_FOUND", "Query image was not found")
        rows.append(row)
    return rows


class SQLAlchemyQueryImageFileRepository:
    """Query-image files of a workspace, each call in its own session from ``session_maker``."""

    def __init__(self, *, session_maker: sessionmaker[Session], file_access: FileAccessControllerProtocol) -> None:
        self._session_maker = session_maker
        self._file_access = file_access

    def owned_upload(self, *, tenant_id: str, account_id: str, file_id: str) -> QueryImageFile:
        with self._session_maker() as session:
            [row] = _owned_uploads(session, tenant_id=tenant_id, account_id=account_id, file_ids=[file_id])
            return QueryImageFile(row.key, row.mime_type, row.size)

    def workflow_file(self, *, tenant_id: str, file_id: str, kind: QueryImageKind) -> QueryImageFile:
        """Apply the executing workflow's file scope before issuing a grant."""
        return self._read_file(tenant_id, file_id, kind, access=self._file_access)

    def granted_file(self, *, tenant_id: str, file_id: str, kind: QueryImageKind) -> QueryImageFile:
        """After grant verification, recheck that the exact file still belongs to this tenant."""
        return self._read_file(tenant_id, file_id, kind, access=None)

    def _read_file(
        self, tenant_id: str, file_id: str, kind: QueryImageKind, *, access: FileAccessControllerProtocol | None
    ) -> QueryImageFile:
        with self._session_maker() as session:
            if kind == QueryImageKind.TOOL_FILE:
                tools = sa.select(ToolFile).where(ToolFile.tenant_id == tenant_id, ToolFile.id == file_id)
                if access is not None:
                    tools = access.apply_tool_file_filters(tools)
                tool = session.scalar(tools)
                if tool is not None:
                    return QueryImageFile(tool.file_key, tool.mimetype, tool.size)
            else:
                uploads = sa.select(UploadFile).where(UploadFile.tenant_id == tenant_id, UploadFile.id == file_id)
                if access is not None:
                    uploads = access.apply_upload_file_filters(uploads)
                upload = session.scalar(uploads)
                if upload is not None:
                    return QueryImageFile(upload.key, upload.mime_type, upload.size)
            raise KnowledgeFSQueryImageError("QUERY_IMAGE_NOT_FOUND", "Query image was not found")

    def require_active_key(self, *, tenant_id: str, api_token_id: str) -> None:
        with self._session_maker() as session:
            _require_active_key(session, tenant_id=tenant_id, api_token_id=api_token_id)

    def save_upload(self, file: UploadFileRecord) -> None:
        with self._session_maker.begin() as session:
            _require_active_key(session, tenant_id=file.tenant_id, api_token_id=file.created_by, lock=True)
            UploadFileRepository.save_created_upload_file_in_session(session, file=file)

    def check_references(
        self, *, tenant_id: str, account_id: str, upload_file_ids: Sequence[str], mark_used: bool
    ) -> list[KnowledgeFSQueryImageMetadata]:
        """Validate tenant/actor ownership and static bounds in one database round trip.

        The files are read, and marked used when ``mark_used`` is set, in one session.
        """

        normalized_ids = normalized_reference_ids(upload_file_ids)
        if not normalized_ids:
            return []

        with self._session_maker() as session:
            rows = _owned_uploads(session, tenant_id=tenant_id, account_id=account_id, file_ids=normalized_ids)
            result: list[KnowledgeFSQueryImageMetadata] = []
            total_bytes = 0
            for upload_file in rows:
                mime_type = validate_image_metadata(mime_type=upload_file.mime_type, size=upload_file.size)
                total_bytes += upload_file.size
                result.append(
                    KnowledgeFSQueryImageMetadata(
                        upload_file_id=upload_file.id,
                        byte_size=upload_file.size,
                        mime_type=mime_type,
                    )
                )
                if mark_used:
                    upload_file.used = True
                    upload_file.used_by = upload_file.created_by
                    upload_file.used_at = naive_utc_now()

            if total_bytes > QUERY_IMAGE_MAX_TOTAL_BYTES:
                raise KnowledgeFSQueryImageError(
                    "QUERY_IMAGE_TOTAL_TOO_LARGE",
                    f"Query images exceed aggregate max bytes {QUERY_IMAGE_MAX_TOTAL_BYTES}",
                )
            if mark_used:
                session.commit()
            return result

    def load_previews(
        self, *, tenant_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> dict[str, KnowledgeFSQueryImagePreview]:
        """Resolve preview URLs for the query images a persisted run was asked with.

        Only files the acting account still owns are returned, mirroring the write-side ownership
        rule; a reference whose file was deleted since is simply absent so history can render a
        placeholder instead of failing.
        """

        unique_ids = list(dict.fromkeys(str(value).strip() for value in upload_file_ids if str(value).strip()))
        if not unique_ids:
            return {}

        with self._session_maker() as session:
            files_by_id = get_upload_files_in_session(session, tenant_id=tenant_id, upload_file_ids=unique_ids)
            previews: dict[str, KnowledgeFSQueryImagePreview] = {}
            for upload_file_id in unique_ids:
                upload_file = files_by_id.get(upload_file_id)
                if (
                    upload_file is None
                    or upload_file.created_by_role != CreatorUserRole.ACCOUNT
                    or upload_file.created_by != account_id
                ):
                    continue
                previews[upload_file_id] = KnowledgeFSQueryImagePreview(
                    upload_file_id=upload_file_id,
                    name=upload_file.name,
                    mime_type=upload_file.mime_type,
                    byte_size=upload_file.size,
                    preview_url=file_helpers.get_signed_file_url(upload_file_id=upload_file_id),
                )
            return previews
