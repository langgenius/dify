"""Shared query-image values and file validation, independent of storage and HTTP."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from enums.creator import CreatorUserRole
from graphon.file import File
from services.knowledge_fs.errors import (
    QUERY_IMAGE_MAX_COUNT,
    KnowledgeFSQueryImageError,
    KnowledgeFSWorkflowQueryImageReference,
)

QUERY_IMAGE_MAX_BYTES = 10 * 1024 * 1024
QUERY_IMAGE_MIME_TYPES = frozenset({"image/gif", "image/jpeg", "image/png", "image/webp"})
DATASET_API_KEY_SUBJECT_PREFIX = "dify-dataset-api-key:"


@dataclass(frozen=True)
class KnowledgeFSQueryImageMetadata:
    upload_file_id: str
    byte_size: int
    mime_type: str


@dataclass(frozen=True)
class KnowledgeFSQueryImagePreview:
    """Display metadata and a short-lived signed URL for one persisted query-image reference."""

    upload_file_id: str
    name: str
    mime_type: str | None
    byte_size: int
    preview_url: str


class QueryImageKind(StrEnum):
    UPLOAD_FILE = "upload_file"
    TOOL_FILE = "tool_file"


@dataclass(frozen=True, slots=True)
class QueryImageFile:
    key: str
    mime_type: str | None
    size: int


class QueryImageIssuer(Protocol):
    def __call__(self, *, app_id: str, file: File, tenant_id: str) -> KnowledgeFSWorkflowQueryImageReference: ...


class QueryImageFileChecks(Protocol):
    """Checks uploaded query-image files and marks them used when asked."""

    def check_references(
        self, *, tenant_id: str, account_id: str, upload_file_ids: Sequence[str], mark_used: bool
    ) -> Sequence[KnowledgeFSQueryImageMetadata]: ...


def normalized_reference_ids(upload_file_ids: Sequence[str]) -> list[str]:
    normalized = [str(value).strip() for value in upload_file_ids]
    if len(normalized) > QUERY_IMAGE_MAX_COUNT:
        raise KnowledgeFSQueryImageError(
            "QUERY_IMAGE_COUNT_EXCEEDED", f"queryImages exceeds max count {QUERY_IMAGE_MAX_COUNT}"
        )
    if any(not value for value in normalized):
        raise KnowledgeFSQueryImageError("QUERY_IMAGE_REFERENCE_INVALID", "Query image reference is invalid")
    if len(set(normalized)) != len(normalized):
        raise KnowledgeFSQueryImageError(
            "QUERY_IMAGE_REFERENCE_DUPLICATE", "queryImages must not contain duplicate uploadFileId values"
        )
    return normalized


def image_actor(account_id: str) -> tuple[CreatorUserRole, str]:
    if account_id.startswith(DATASET_API_KEY_SUBJECT_PREFIX):
        try:
            token_id = str(UUID(account_id.removeprefix(DATASET_API_KEY_SUBJECT_PREFIX)))
        except ValueError as error:
            raise KnowledgeFSQueryImageError("QUERY_IMAGE_NOT_FOUND", "Query image was not found") from error
        return CreatorUserRole.DATASET_API_KEY, token_id
    return CreatorUserRole.ACCOUNT, account_id


def validate_image_metadata(*, mime_type: str | None, size: int) -> str:
    mime_type = (mime_type or "").split(";", 1)[0].strip().lower()
    if mime_type not in QUERY_IMAGE_MIME_TYPES:
        raise KnowledgeFSQueryImageError("QUERY_IMAGE_MIME_UNSUPPORTED", "Query image MIME type is not supported")
    if size < 1:
        raise KnowledgeFSQueryImageError("QUERY_IMAGE_EMPTY", "Query image is empty")
    if size > QUERY_IMAGE_MAX_BYTES:
        raise KnowledgeFSQueryImageError(
            "QUERY_IMAGE_TOO_LARGE", f"Query image exceeds max bytes {QUERY_IMAGE_MAX_BYTES}"
        )
    return mime_type


def detect_image_mime_type(body: bytes) -> str:
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if body.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if body.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(body) >= 12 and body.startswith(b"RIFF") and body[8:12] == b"WEBP":
        return "image/webp"
    raise KnowledgeFSQueryImageError("QUERY_IMAGE_CONTENT_UNSUPPORTED", "Query image content is not supported")
