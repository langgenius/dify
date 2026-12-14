"""Persistence and row-lock operations owned by the UploadFile aggregate."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from extensions.storage.storage_type import StorageType
from models.model import UploadFile
from models.tools import ToolFile
from services.entities.upload_file import UploadFileRecord
from services.errors.file import UploadFileReferenceNotFoundError
from services.file_reference_parser import TextFileReferenceId, TextLinkedUploadFileId, trusted_upload_file_ids


def _to_upload_file_record(file: UploadFile) -> UploadFileRecord:
    return UploadFileRecord(
        id=file.id,
        tenant_id=file.tenant_id,
        storage_type=file.storage_type.value,
        key=file.key,
        name=file.name,
        size=file.size,
        extension=file.extension,
        mime_type=file.mime_type,
        created_by_role=file.created_by_role,
        created_by=file.created_by,
        created_at=file.created_at,
        hash=file.hash,
        source_url=file.source_url,
        used=file.used,
        used_by=file.used_by,
        used_at=file.used_at,
    )


def _decode_json_payload(payload: object) -> object:
    if isinstance(payload, Mapping):
        return {key: _decode_json_payload(value) for key, value in payload.items()}
    if isinstance(payload, (list, tuple)):
        return [_decode_json_payload(value) for value in payload]
    if isinstance(payload, str):
        try:
            decoded = json.loads(payload)
        except (TypeError, ValueError):
            return payload
        if decoded == payload:
            return payload
        return _decode_json_payload(decoded)
    return payload


def lock_added_upload_file_references(
    *,
    session: Session,
    tenant_id: str,
    previous: object = None,
    current: object = None,
    previous_execution_results: object = (),
    current_execution_results: object = (),
    image_icon_id: str | None = None,
) -> None:
    """Lock new structured or textual file references in the owner transaction.

    Preconditions: ``session`` is an active caller-owned transaction scoped to
    ``tenant_id``; ``previous`` and ``current`` carry configuration payloads
    whose canonical file references require a tenant ``UploadFile``, while
    ``previous_execution_results`` and ``current_execution_results`` carry
    execution or session-snapshot payloads (mappings or serialized JSON) whose
    untyped canonical text references may also resolve to a tenant ``ToolFile``.
    Postconditions: locks every newly added tenant ``UploadFile`` (including
    when a prior text-only reference is promoted to an explicit upload
    reference) and raises ``UploadFileReferenceNotFoundError`` for any
    unresolved required reference.
    """
    previous_ids = trusted_upload_file_ids(
        previous,
        execution_results=_decode_json_payload(previous_execution_results),
    )
    current_ids = trusted_upload_file_ids(
        current,
        execution_results=_decode_json_payload(current_execution_results),
    )
    previous_checked = {file_id for file_id in previous_ids if not isinstance(file_id, TextLinkedUploadFileId)}
    previous_required = {file_id for file_id in previous_checked if not isinstance(file_id, TextFileReferenceId)}
    file_ids: list[str] = [
        file_id
        for file_id in current_ids
        if file_id not in previous_required
        and (not isinstance(file_id, TextFileReferenceId) or file_id not in previous_checked)
        and (not isinstance(file_id, TextLinkedUploadFileId) or file_id not in previous_ids)
    ]
    if image_icon_id:
        file_ids.append(image_icon_id)
    if file_ids:
        lock_and_validate_owned_upload_files_in_session(
            session,
            tenant_id=tenant_id,
            upload_file_ids=tuple(file_ids),
        )


def lock_and_validate_owned_upload_files_in_session(
    session: Session,
    *,
    tenant_id: str,
    upload_file_ids: Sequence[str],
    optional_ids: Sequence[str] = (),
) -> dict[str, UploadFile]:
    """Validate references and lock their UploadFile rows in the owner transaction.

    Optional ids lock portable assets only when present in the workspace.
    Plain IDs require a tenant UploadFile. ``TextFileReferenceId`` values from
    execution results can also resolve to a tenant ToolFile. That lookup only
    classifies the reference; it does not attach the tool file or authorize reads.
    ``TextLinkedUploadFileId`` values from preview links are optional.
    Plain IDs take precedence when an ID is supplied more than one way.
    Return locked UploadFiles or raise ``UploadFileReferenceNotFoundError``
    for required IDs that cannot be resolved.
    """

    invalid_ids = {file_id for file_id in upload_file_ids if not file_id}
    if invalid_ids:
        raise UploadFileReferenceNotFoundError(invalid_ids)
    required_ids = {
        str(file_id)
        for file_id in upload_file_ids
        if not isinstance(file_id, (TextLinkedUploadFileId, TextFileReferenceId))
    }
    text_reference_ids = {str(file_id) for file_id in upload_file_ids if isinstance(file_id, TextFileReferenceId)}
    ids = tuple(sorted({str(file_id) for file_id in upload_file_ids}.union(optional_ids)))
    if not ids:
        return {}
    files = session.scalars(
        select(UploadFile)
        .where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(ids))
        .order_by(UploadFile.id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).all()
    files_by_id = {file.id: file for file in files}
    missing_ids = required_ids - files_by_id.keys()
    unresolved_text_ids = text_reference_ids - files_by_id.keys() - required_ids
    if unresolved_text_ids:
        tool_file_ids = session.scalars(
            select(ToolFile.id).where(ToolFile.tenant_id == tenant_id, ToolFile.id.in_(sorted(unresolved_text_ids)))
        ).all()
        missing_ids.update(unresolved_text_ids.difference(tool_file_ids))
    if missing_ids:
        raise UploadFileReferenceNotFoundError(missing_ids)
    return files_by_id


def get_upload_files_in_session(
    session: Session, *, tenant_id: str, upload_file_ids: Sequence[str]
) -> dict[str, UploadFile]:
    """Load tenant-scoped rows for an owner transaction that updates file usage."""
    ids = tuple(dict.fromkeys(str(file_id) for file_id in upload_file_ids))
    if not ids:
        return {}
    files = session.scalars(select(UploadFile).where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(ids))).all()
    return {file.id: file for file in files}


class UploadFileRepository:
    """Short SQLAlchemy transactions used by the file application service."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save_created_upload_file(self, *, file: UploadFileRecord) -> None:
        with self._session_factory.begin() as session:
            self.save_created_upload_file_in_session(session, file=file)

    def save_created_upload_file_in_session(
        self,
        session: Session,
        *,
        file: UploadFileRecord,
    ) -> None:
        """Stage a newly created upload in the caller-owned transaction."""
        if file.mime_type is None:
            raise ValueError("A newly uploaded file requires its MIME type")
        upload = UploadFile(
            tenant_id=file.tenant_id,
            storage_type=StorageType(file.storage_type),
            key=file.key,
            name=file.name,
            size=file.size,
            extension=file.extension,
            mime_type=file.mime_type,
            created_by_role=file.created_by_role,
            created_by=file.created_by,
            created_at=file.created_at,
            used=file.used,
            used_by=file.used_by,
            used_at=file.used_at,
            hash=file.hash,
            source_url=file.source_url,
        )
        upload.id = file.id
        session.add(upload)

    def get_file(self, *, tenant_id: str, file_id: str) -> UploadFileRecord | None:
        with self._session_factory() as session:
            file = session.scalar(
                select(UploadFile).where(UploadFile.tenant_id == tenant_id, UploadFile.id == file_id).limit(1)
            )
            return _to_upload_file_record(file) if file is not None else None

    @staticmethod
    def get_extracted_image_in_session(
        session: Session,
        *,
        tenant_id: str,
        name: str,
    ) -> UploadFileRecord | None:
        """Reuse a tenant's source/content image identity in the caller's transaction.

        Extraction stores its stable identity as the upload name, including in
        legacy rows whose name equals their storage key. New rows use independent
        storage keys, so concurrent misses do not share rollback ownership.
        Only extractor-owned storage keys qualify; an ordinary upload's display
        name must never impersonate a cached image identity.
        """
        file = session.scalar(
            select(UploadFile)
            .where(
                UploadFile.tenant_id == tenant_id,
                UploadFile.name == name,
                UploadFile.key.startswith(f"image_files/{tenant_id}/", autoescape=True),
            )
            .limit(1)
        )
        return _to_upload_file_record(file) if file is not None else None

    def get_files(self, *, tenant_id: str, file_ids: Sequence[str]) -> dict[str, UploadFileRecord]:
        ids = tuple(dict.fromkeys(file_id for file_id in file_ids if file_id))
        if not ids:
            return {}
        with self._session_factory() as session:
            files = session.scalars(
                select(UploadFile).where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(ids))
            ).all()
            return {file.id: _to_upload_file_record(file) for file in files}

    def lock_reclamation_candidates_in_session(
        self,
        session: Session,
        *,
        tenant_id: str,
        file_ids: Sequence[str],
    ) -> tuple[UploadFile, ...]:
        ids = tuple(sorted({file_id for file_id in file_ids if file_id}))
        if not ids:
            return ()
        return tuple(
            session.scalars(
                select(UploadFile)
                .where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(ids))
                .order_by(UploadFile.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )

    @staticmethod
    def delete_in_session(session: Session, file: UploadFile) -> None:
        session.delete(file)
