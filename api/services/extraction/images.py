"""Persist images emitted by document parsers in a single batch after parsing."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Protocol
from uuid import uuid4

from enums.creator import CreatorUserRole
from services.entities.upload_file import CreatedUploadArtifact, UploadFileRecord
from services.extraction.contracts import ExtractedImage, ImageReference


class IndexFiles(Protocol):
    def get_files(self, *, tenant_id: str, file_ids: Sequence[str]) -> dict[str, UploadFileRecord]: ...
    def tool_source(self, *, tenant_id: str, file_id: str) -> tuple[str, str, str] | None: ...


class ExtractionImageFileStore(IndexFiles, Protocol):
    def get_extracted_image(self, *, tenant_id: str, name: str) -> UploadFileRecord | None: ...
    def publish_images(self, files: Sequence[UploadFileRecord]) -> None: ...


class ExtractionImages:
    """Keep new images visible within one extraction without holding a database connection."""

    def __init__(self, store: ExtractionImageFileStore):
        self._store = store
        self._by_name: dict[tuple[str, str], UploadFileRecord] = {}
        self._pending: dict[str, UploadFileRecord] = {}

    def find(self, tenant_id: str, name: str) -> UploadFileRecord | None:
        return self._by_name.get((tenant_id, name)) or self._store.get_extracted_image(tenant_id=tenant_id, name=name)

    def add(self, file: UploadFileRecord) -> None:
        self._by_name[file.tenant_id, file.name] = file
        self._pending[file.id] = file

    def get_files(self, *, tenant_id: str, file_ids: Sequence[str]) -> dict[str, UploadFileRecord]:
        pending = {
            key: self._pending[key]
            for key in file_ids
            if key in self._pending and self._pending[key].tenant_id == tenant_id
        }
        return pending | self._store.get_files(
            tenant_id=tenant_id, file_ids=[key for key in file_ids if key not in pending]
        )

    def tool_source(self, *, tenant_id: str, file_id: str) -> tuple[str, str, str] | None:
        return self._store.tool_source(tenant_id=tenant_id, file_id=file_id)

    def publish(self) -> None:
        if self._pending:
            self._store.publish_images(tuple(self._pending.values()))
            self._pending.clear()


class ExtractionImageWriter:
    """Reuse image identities while giving every new upload its own storage key.

    The source/content identity lives in the upload name. Legacy images already
    store that name. Concurrent cache misses may publish separate uploads, but
    rollback of either upload must never remove the other's blob.
    """

    def __init__(
        self,
        *,
        files: ExtractionImages,
        tenant_id: str,
        user_id: str,
        source_file_id: str | None = None,
        storage_type: str,
        files_url: str,
        save_blob: Callable[[str, bytes], None],
        on_artifact_created: Callable[[CreatedUploadArtifact], None] | None,
        clock: Callable[[], datetime],
    ) -> None:
        self._files = files
        self._tenant_id = tenant_id
        self._user_id = user_id
        self._source_file_id = source_file_id
        self._storage_type = storage_type
        self._files_url = files_url.rstrip("/")
        self._save_blob = save_blob
        self._on_artifact_created = on_artifact_created
        self._clock = clock
        self._created_upload_artifacts: list[CreatedUploadArtifact] = []

    @property
    def created_upload_artifacts(self) -> tuple[CreatedUploadArtifact, ...]:
        return tuple(self._created_upload_artifacts)

    def write(self, image: ExtractedImage) -> ImageReference:
        """Stage an image in the extraction batch or return an existing URL.

        A nonempty extension and a safe stable identity are required. Newly
        allocated keys belong exclusively to this upload; register them before
        storage I/O so failure cleanup remains safe even after a partial write.
        Reused uploads are never included in this writer's cleanup evidence.
        """
        normalized_extension = image.extension.strip().lower().lstrip(".")
        if not normalized_extension:
            raise ValueError("An extracted image requires a file extension")

        content_hash = hashlib.sha256(image.content).hexdigest()
        file_id = str(uuid4())
        file_key = f"image_files/{self._tenant_id}/{file_id}.{normalized_extension}"
        file_name = file_key
        if self._source_file_id is not None and image.stable_identity is not None:
            stable_identity = image.stable_identity.strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]+", stable_identity):
                raise ValueError("An extracted image stable identity contains unsupported characters")
            file_name = (
                f"image_files/{self._tenant_id}/{self._source_file_id}/"
                f"{stable_identity}_{content_hash}.{normalized_extension}"
            )
            existing = self._files.find(self._tenant_id, file_name)
            if existing is not None:
                return ImageReference(preview_url=f"{self._files_url}/files/{existing.id}/file-preview")
        now = self._clock()
        file = UploadFileRecord(
            id=file_id,
            tenant_id=self._tenant_id,
            storage_type=self._storage_type,
            key=file_key,
            name=file_name,
            size=len(image.content),
            extension=normalized_extension,
            mime_type=image.mime_type,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=self._user_id,
            created_at=now,
            hash=content_hash,
            source_url="",
            used=True,
            used_by=self._user_id,
            used_at=now,
        )
        artifact = CreatedUploadArtifact(id=file.id, key=file.key)
        self._created_upload_artifacts.append(artifact)
        if self._on_artifact_created is not None:
            self._on_artifact_created(artifact)

        self._save_blob(file.key, image.content)
        self._files.add(file)
        return ImageReference(preview_url=f"{self._files_url}/files/{file.id}/file-preview")
