"""Persistence and row-lock operations owned by the UploadFile aggregate."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from dify_agent.protocol.snapshot import SessionSnapshot
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from extensions.storage.storage_type import StorageType
from models.model import UploadFile
from models.tools import ToolFile
from services.entities.upload_file import UploadFileRecord
from services.errors.file import UploadFileReferenceNotFoundError
from services.file_reference_parser import (
    TextFileReferenceId,
    TextLinkedUploadFileId,
    added_trusted_upload_file_ids,
    trusted_upload_file_ids,
)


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


def lock_added_upload_file_references(
    *,
    session: Session,
    tenant_id: str,
    previous: object = None,
    current: object = None,
    image_icon_id: str | None = None,
) -> None:
    """Lock new structured or textual file references in the owner transaction."""
    file_ids = added_trusted_upload_file_ids(previous=previous, current=current)
    if image_icon_id:
        file_ids.add(image_icon_id)
    if file_ids:
        lock_and_validate_owned_upload_files_in_session(
            session,
            tenant_id=tenant_id,
            upload_file_ids=tuple(file_ids),
        )


def _previous_snapshot(snapshot: str | None) -> SessionSnapshot | None:
    """Only resumable state may exempt unchanged upload references from validation."""
    if snapshot is None:
        return None
    try:
        return SessionSnapshot.model_validate_json(snapshot)
    except (ValidationError, TypeError):
        # Corrupt legacy slots must not grant exemptions to the replacement snapshot.
        return None


def _snapshot_id(value: str) -> bool:
    """Accept only UUID-shaped candidates for a database lookup."""
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def lock_added_snapshot_upload_references(
    session: Session, *, tenant_id: str, previous: str | None, current: str
) -> None:
    """Lock new UploadFiles while classifying inert tool locators in execution history.

    Structured upload fields require the actual UploadFile even when their ID
    was previously present as an opaque locator. An opaque locator in shell or
    tool output can also name a known ToolFile in this tenant. Classification
    does not grant permission to open that file.
    """
    stored = _previous_snapshot(previous)
    previous_payload = stored.layers if stored is not None else None
    current_payload = SessionSnapshot.model_validate_json(current).layers
    newly_typed = trusted_upload_file_ids(current_payload, include_opaque_references=False) - trusted_upload_file_ids(
        previous_payload, include_opaque_references=False
    )
    candidates = added_trusted_upload_file_ids(previous=previous_payload, current=current_payload) | newly_typed
    ambiguous_ids = {
        file_id
        for file_id in candidates - newly_typed
        if not isinstance(file_id, TextLinkedUploadFileId) and _snapshot_id(file_id)
    }
    if ambiguous_ids:
        known_tools = set(
            session.scalars(select(ToolFile.id).where(ToolFile.tenant_id == tenant_id, ToolFile.id.in_(ambiguous_ids)))
        )
        candidates.difference_update(known_tools)
    if candidates:
        lock_and_validate_owned_upload_files_in_session(session, tenant_id=tenant_id, upload_file_ids=tuple(candidates))


def lock_and_validate_owned_upload_files_in_session(
    session: Session,
    *,
    tenant_id: str,
    upload_file_ids: Sequence[str],
    optional_ids: Sequence[str] = (),
) -> dict[str, UploadFile]:
    """Validate references and lock their UploadFile rows in the owner transaction.

    Preconditions: ``session`` is bound to an active database transaction and ``tenant_id``
    identifies the owning workspace. Plain IDs in ``upload_file_ids`` require a tenant-owned
    ``UploadFile``; empty IDs are rejected. ``TextFileReferenceId`` values from execution
    results can also resolve to a tenant ``ToolFile`` (that lookup only classifies the
    reference and does not attach the tool file or authorize reads).
    ``TextLinkedUploadFileId`` values from preview links and ``optional_ids`` lock portable
    assets only when present in the workspace. Plain IDs take precedence when an ID is
    supplied more than one way.

    Postconditions: acquires ``FOR SHARE`` row locks on tenant-owned ``UploadFile`` rows in
    ascending ``id`` order, hinting ``FORCE INDEX (PRIMARY)`` on MySQL so InnoDB never
    traverses ``upload_file_owner_idx`` before locking the clustered index while keeping
    ``tenant_id`` filtering in SQL. Returns only tenant-owned locked ``UploadFile`` rows keyed
    by ``id``, or raises ``UploadFileReferenceNotFoundError`` for required IDs that cannot be
    resolved without mutating rows.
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
    # Force PRIMARY on MySQL so InnoDB cannot scan upload_file_owner_idx before
    # the clustered index and invert lock order against concurrent PK-first
    # DELETEs during reclamation, while preserving SQL tenant_id filtering.
    files = session.scalars(
        select(UploadFile)
        .with_hint(UploadFile, "FORCE INDEX (PRIMARY)", dialect_name="mysql")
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

    @staticmethod
    def save_created_upload_file_in_session(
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

    def publish_images(self, files: Sequence[UploadFileRecord]) -> None:
        with self._session_factory() as session:
            for file in files:
                self.save_created_upload_file_in_session(session, file=file)
            session.commit()

    def tool_source(self, *, tenant_id: str, file_id: str) -> tuple[str, str, str] | None:
        from repositories.file.file_grant_repository import find_file_row
        from services.entities.file_grant_entities import FileKind

        with self._session_factory() as session:
            row = find_file_row(session, file_id=file_id, kind=FileKind.TOOL, tenant_id=tenant_id)
            if not isinstance(row, ToolFile):
                return None
            return row.file_key, row.name, row.mimetype

    def get_extracted_image(
        self,
        *,
        tenant_id: str,
        name: str,
    ) -> UploadFileRecord | None:
        """Reuse a tenant's source/content image identity from committed uploads.

        Extraction stores its stable identity as the upload name, including in
        legacy rows whose name equals their storage key. New rows use independent
        storage keys, so concurrent misses do not share rollback ownership.
        Only extractor-owned storage keys qualify; an ordinary upload's display
        name must never impersonate a cached image identity.
        """
        with self._session_factory() as session:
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
        """Lock candidate UploadFile rows for reclamation in deterministic primary-key order.

        Preconditions: ``session`` is bound to an active database transaction and ``tenant_id``
        identifies the owning workspace. Empty IDs in ``file_ids`` are ignored.

        Postconditions: acquires ``FOR UPDATE`` row locks on tenant-owned ``UploadFile`` rows in
        ascending ``id`` order, hinting ``FORCE INDEX (PRIMARY)`` on MySQL so InnoDB never
        traverses ``upload_file_owner_idx`` before locking the clustered index while keeping
        ``tenant_id`` filtering in SQL. Returns locked rows in ascending ``id`` order without
        mutating rows.
        """
        ids = tuple(sorted({file_id for file_id in file_ids if file_id}))
        if not ids:
            return ()
        # Force PRIMARY on MySQL so InnoDB cannot scan upload_file_owner_idx
        # before the clustered index and cause tenant-wide gap locks or
        # lock-order inversion with concurrent PK deletes.
        return tuple(
            session.scalars(
                select(UploadFile)
                .with_hint(UploadFile, "FORCE INDEX (PRIMARY)", dialect_name="mysql")
                .where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(ids))
                .order_by(UploadFile.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )

    @staticmethod
    def delete_in_session(session: Session, file: UploadFile) -> None:
        session.delete(file)
