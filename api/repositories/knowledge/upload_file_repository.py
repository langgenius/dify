"""SQLAlchemy repository for upload files used by knowledge extraction."""

import json
from collections.abc import Sequence
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import Document
from models.enums import DocumentCreatedFrom
from models.model import UploadFile
from services.extraction.contracts import UploadFileExtractionInput
from services.knowledge.indexing.contracts import PENDING_UPLOAD_CLEANUP_IDS_KEY, pending_upload_cleanup_ids


def _uses_pipeline_cleanup(document: Document) -> bool:
    return (
        document.created_from == DocumentCreatedFrom.RAG_PIPELINE
        or document.pipeline_execution_log_id is not None
        or document.pipeline_upload_cleanup_ids is not None
    )


class CleanupOwner(StrEnum):
    REPLACEMENT = "replacement"
    SEGMENTS = "segments"


def document_cleanup_ids(document: Document, *, owner: CleanupOwner | None = None) -> tuple[str, ...]:
    if _uses_pipeline_cleanup(document):
        groups = document.pipeline_upload_cleanup_ids or {}
        if owner:
            return tuple(groups.get(owner, ()))
        return tuple(dict.fromkeys(file_id for ids in groups.values() for file_id in ids))
    return pending_upload_cleanup_ids(document.data_source_info_dict)


def document_cleanup_file_ids(document: Document) -> tuple[str, ...]:
    source_info = document.data_source_info_dict
    file_ids = list(document_cleanup_ids(document))
    if str(document.data_source_type) == "upload_file":
        file_id = source_info.get("upload_file_id")
        if isinstance(file_id, str) and file_id:
            file_ids.append(file_id)
    return tuple(dict.fromkeys(file_ids))


def store_document_cleanup_ids(document: Document, file_ids: Sequence[str], *, owner: CleanupOwner) -> None:
    if _uses_pipeline_cleanup(document):
        groups = dict(document.pipeline_upload_cleanup_ids or {})
        if file_ids:
            groups[owner] = list(file_ids)
        else:
            groups.pop(owner, None)
        converted = (
            document.created_from != DocumentCreatedFrom.RAG_PIPELINE and document.pipeline_execution_log_id is None
        )
        document.pipeline_upload_cleanup_ids = groups if converted else groups or None
        return
    source_info = dict(document.data_source_info_dict)
    if file_ids:
        source_info[PENDING_UPLOAD_CLEANUP_IDS_KEY] = list(file_ids)
    else:
        source_info.pop(PENDING_UPLOAD_CLEANUP_IDS_KEY, None)
    document.data_source_info = json.dumps(source_info, ensure_ascii=False)


def acknowledge_document_cleanup_ids(document: Document, file_ids: Sequence[str], *, owner: CleanupOwner) -> None:
    processed = frozenset(file_ids)
    store_document_cleanup_ids(
        document,
        [file_id for file_id in document_cleanup_ids(document, owner=owner) if file_id not in processed],
        owner=owner,
    )


def _query_files(session: Session, *, workspace_id: str, file_ids: Sequence[str]) -> dict[str, UploadFile]:
    if not file_ids:
        return {}
    uploads = session.scalars(
        select(UploadFile).where(UploadFile.id.in_(file_ids), UploadFile.tenant_id == workspace_id)
    )
    return {upload.id: upload for upload in uploads}


def query_upload_extraction_inputs(
    session: Session, *, workspace_id: str, file_ids: Sequence[str]
) -> dict[str, UploadFileExtractionInput]:
    """Read detached extraction inputs without changing the caller's session lifecycle."""
    return {
        upload.id: UploadFileExtractionInput.model_validate(upload)
        for upload in _query_files(session, workspace_id=workspace_id, file_ids=file_ids).values()
    }


class SQLAlchemyKnowledgeUploadRepository:
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_by_id(self, *, workspace_id: str, file_id: str) -> UploadFileExtractionInput | None:
        return self.get_by_ids(workspace_id=workspace_id, file_ids=(file_id,)).get(file_id)

    def get_by_ids(self, *, workspace_id: str, file_ids: Sequence[str]) -> dict[str, UploadFileExtractionInput]:
        with self._session_factory() as session:
            return query_upload_extraction_inputs(session, workspace_id=workspace_id, file_ids=file_ids)

    def get_files(self, *, workspace_id: str, file_ids: Sequence[str]) -> dict[str, UploadFile]:
        with self._session_factory() as session:
            return _query_files(session, workspace_id=workspace_id, file_ids=file_ids)

    def get_existing_file_ids(self, *, workspace_id: str, file_ids: Sequence[str]) -> frozenset[str]:
        if not file_ids:
            return frozenset()
        return frozenset(self.get_files(workspace_id=workspace_id, file_ids=file_ids))

    def get_file_name(self, *, workspace_id: str, upload_file_id: str) -> str | None:
        upload = self.get_files(workspace_id=workspace_id, file_ids=(upload_file_id,)).get(upload_file_id)
        return upload.name if upload is not None else None
