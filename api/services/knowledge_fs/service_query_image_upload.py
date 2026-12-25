"""Dataset API key owned query-image uploads and reference admission."""

import logging
from collections.abc import Sequence
from typing import IO, Protocol, TypedDict

from enums.creator import CreatorUserRole
from libs.datetime_utils import naive_utc_now
from services.entities.upload_file import FileUploadActor, UploadFileRecord
from services.knowledge_fs.authorization import KnowledgeFSServiceApiProfile
from services.knowledge_fs.errors import KnowledgeFSQueryImageError
from services.knowledge_fs.query_image_files import (
    DATASET_API_KEY_SUBJECT_PREFIX,
    QUERY_IMAGE_MAX_BYTES,
    QueryImageFileChecks,
    detect_image_mime_type,
    validate_image_metadata,
)

logger = logging.getLogger(__name__)
_IMAGE_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}


class QueryImageUploadResult(TypedDict):
    upload_file_id: str
    byte_size: int
    mime_type: str


class ServiceImageFiles(QueryImageFileChecks, Protocol):
    def require_active_key(self, *, tenant_id: str, api_token_id: str) -> None: ...
    def save_upload(self, file: UploadFileRecord) -> None: ...


class ImageStorage(Protocol):
    def save(self, filename: str, data: bytes) -> None: ...
    def delete(self, filename: str) -> None: ...


class ServiceQueryImages:
    def __init__(self, *, files: ServiceImageFiles, storage: ImageStorage, storage_type: str) -> None:
        self._files = files
        self._storage = storage
        self._storage_type = storage_type

    def validate_references(self, profile: KnowledgeFSServiceApiProfile, upload_file_ids: Sequence[str]) -> None:
        self._files.check_references(
            tenant_id=profile.tenant_id,
            account_id=f"{DATASET_API_KEY_SUBJECT_PREFIX}{profile.api_token_id}",
            upload_file_ids=upload_file_ids,
            mark_used=True,
        )

    def upload(
        self, *, profile: KnowledgeFSServiceApiProfile, filename: str, mime_type: str, stream: IO[bytes]
    ) -> QueryImageUploadResult:
        """Check the key before the bounded read and publish metadata only after storing the image."""
        filename = filename or "query-image"
        if len(filename) > 200 or any(character in filename for character in ("/", "\\", "\0")):
            raise KnowledgeFSQueryImageError("invalid_filename", "Invalid query image filename")

        self._files.require_active_key(tenant_id=profile.tenant_id, api_token_id=profile.api_token_id)
        body = stream.read(QUERY_IMAGE_MAX_BYTES + 1)
        mime_type = validate_image_metadata(mime_type=mime_type, size=len(body))
        if detect_image_mime_type(body) != mime_type:
            raise KnowledgeFSQueryImageError("QUERY_IMAGE_MIME_MISMATCH", "Query image MIME type does not match")

        upload = UploadFileRecord.from_content(
            actor=FileUploadActor(id=profile.api_token_id, creator_role=CreatorUserRole.DATASET_API_KEY),
            tenant_id=profile.tenant_id,
            storage_type=self._storage_type,
            filename=filename,
            content=body,
            extension=_IMAGE_EXTENSIONS[mime_type],
            mimetype=mime_type,
            created_at=naive_utc_now(),
            source_url="",
        )
        try:
            self._storage.save(upload.key, body)
            self._files.save_upload(upload)
        except Exception:
            try:
                self._storage.delete(upload.key)
            except Exception:
                logger.exception("Failed to remove unadmitted KnowledgeFS query image %s", upload.id)
            raise
        return {"upload_file_id": upload.id, "byte_size": upload.size, "mime_type": mime_type}
