"""Keep offloaded node payloads recoverable from a V2 workflow-run archive bundle.

A large node input, output or process data lives in one ``UploadFile`` that only its
``workflow_node_execution_offload`` row references. Once that row is deleted, orphan cleanup may reclaim both the
``UploadFile`` record and its storage object.

Invariant: before a bundle delete commits, every offloaded file that was still readable has a verified copy under the
bundle prefix. The copies are described by their own index object instead of the immutable bundle manifest, so bundles
archived before this module existed are protected as well, and removing the bundle prefix removes the copies.
"""

import hashlib
import logging
from collections.abc import Iterable, Sequence
from datetime import datetime

from pydantic import BaseModel, ConfigDict, TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from configs import dify_config
from extensions.ext_storage import storage as file_storage
from extensions.storage.storage_type import StorageType
from libs.archive_storage import ArchiveStorage
from models.enums import CreatorUserRole
from models.model import UploadFile
from services.retention.workflow_run.constants import (
    ARCHIVE_BUNDLE_OFFLOAD_FILES_DIRECTORY,
    ARCHIVE_BUNDLE_OFFLOAD_FILES_INDEX_NAME,
)

logger = logging.getLogger(__name__)

_QUERY_CHUNK_SIZE = 1_000


class ArchivedOffloadFile(BaseModel):
    """Metadata of one archived ``UploadFile`` and the SHA-256 digest of its archived bytes."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: str
    key: str
    name: str
    size: int
    extension: str
    mime_type: str | None
    created_by_role: CreatorUserRole
    created_by: str
    created_at: datetime
    used: bool
    used_by: str | None
    used_at: datetime | None
    hash: str | None
    source_url: str
    content_sha256: str = ""


_INDEX_ADAPTER = TypeAdapter(list[ArchivedOffloadFile])


def archive_offload_files(
    session: Session,
    archive: ArchiveStorage,
    *,
    tenant_id: str,
    object_prefix: str,
    file_ids: Iterable[str],
) -> None:
    """Copy the files behind live offload rows into the bundle before those rows are deleted.

    The caller holds locks on the offload rows, so the files cannot be reclaimed concurrently. Files are copied one
    at a time and the index is written last. Copies from an earlier attempt are kept, which makes retries idempotent.
    A file that is already gone cannot be recovered here, so it is logged and does not block retention. Any other
    storage error propagates, and the caller must not delete the rows.
    """
    archived = {entry.id: entry for entry in _load_index(archive, object_prefix)}
    pending_ids = sorted(set(file_ids) - archived.keys())
    if not pending_ids:
        return

    uploads = _load_upload_files(session, tenant_id=tenant_id, file_ids=pending_ids)
    copies = [_copy_to_archive(archive, object_prefix, upload) for upload in uploads.values()]
    archived.update({entry.id: entry for entry in copies if entry is not None})

    missing_ids = [file_id for file_id in pending_ids if file_id not in archived]
    if missing_ids:
        logger.warning(
            "Offloaded workflow files are already missing and cannot be archived: prefix=%s, count=%s, file_ids=%s",
            object_prefix,
            len(missing_ids),
            missing_ids[:10],
        )
    archive.put_object(_index_key(object_prefix), _INDEX_ADAPTER.dump_json(list(archived.values())))


def restore_offload_files(
    session: Session,
    archive: ArchiveStorage,
    *,
    tenant_id: str,
    object_prefix: str,
) -> None:
    """Recreate archived files whose record or storage object was reclaimed, keeping their IDs and storage keys.

    Surviving records and objects are left unchanged. Records join the caller's transaction, which the caller commits
    or rolls back; an object written before a rollback is reused by the next attempt. A bundle without an index has
    nothing to restore. A missing or damaged archived copy raises, so the restore fails instead of losing the payload.
    """
    entries = _load_index(archive, object_prefix)
    uploads = _load_upload_files(session, tenant_id=tenant_id, file_ids=[entry.id for entry in entries])
    for entry in entries:
        upload = uploads.get(entry.id)
        key = entry.key if upload is None else upload.key
        if not file_storage.exists(key):
            file_storage.save(key, _read_archived_content(archive, object_prefix, entry))
        if upload is None:
            session.add(_build_upload_file(entry, tenant_id=tenant_id))
    session.flush()


def _copy_to_archive(archive: ArchiveStorage, object_prefix: str, upload: UploadFile) -> ArchivedOffloadFile | None:
    """Return the entry of the copied file, or None when its storage object no longer exists."""
    try:
        content = file_storage.load_once(upload.key)
    except FileNotFoundError:
        return None
    archive.put_object(_content_key(object_prefix, upload.id), content)
    return ArchivedOffloadFile.model_validate(upload).model_copy(
        update={"content_sha256": hashlib.sha256(content).hexdigest()}
    )


def _read_archived_content(archive: ArchiveStorage, object_prefix: str, entry: ArchivedOffloadFile) -> bytes:
    content = archive.get_object(_content_key(object_prefix, entry.id))
    if hashlib.sha256(content).hexdigest() != entry.content_sha256:
        raise ValueError(f"Archived offload file checksum mismatch: {_content_key(object_prefix, entry.id)}")
    return content


def _build_upload_file(entry: ArchivedOffloadFile, *, tenant_id: str) -> UploadFile:
    upload = UploadFile(
        tenant_id=tenant_id,
        # The object is written through the currently configured backend, which may differ from the original one.
        storage_type=StorageType(dify_config.STORAGE_TYPE),
        key=entry.key,
        name=entry.name,
        size=entry.size,
        extension=entry.extension,
        mime_type=entry.mime_type or "",
        created_by_role=entry.created_by_role,
        created_by=entry.created_by,
        created_at=entry.created_at,
        used=entry.used,
        used_by=entry.used_by,
        used_at=entry.used_at,
        hash=entry.hash,
        source_url=entry.source_url,
    )
    upload.id = entry.id
    return upload


def _load_upload_files(session: Session, *, tenant_id: str, file_ids: Sequence[str]) -> dict[str, UploadFile]:
    uploads: dict[str, UploadFile] = {}
    for start in range(0, len(file_ids), _QUERY_CHUNK_SIZE):
        statement = select(UploadFile).where(
            UploadFile.tenant_id == tenant_id,
            UploadFile.id.in_(file_ids[start : start + _QUERY_CHUNK_SIZE]),
        )
        uploads.update({upload.id: upload for upload in session.scalars(statement)})
    return uploads


def _load_index(archive: ArchiveStorage, object_prefix: str) -> list[ArchivedOffloadFile]:
    try:
        payload = archive.get_object(_index_key(object_prefix))
    except FileNotFoundError:
        return []
    return _INDEX_ADAPTER.validate_json(payload)


def _index_key(object_prefix: str) -> str:
    return f"{object_prefix}/{ARCHIVE_BUNDLE_OFFLOAD_FILES_INDEX_NAME}"


def _content_key(object_prefix: str, file_id: str) -> str:
    return f"{object_prefix}/{ARCHIVE_BUNDLE_OFFLOAD_FILES_DIRECTORY}/{file_id}"
