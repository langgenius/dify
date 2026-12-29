"""Refresh expiring signed file URLs embedded in persisted workflow payloads.

Node executions and workflow runs persist ``graphon`` ``File`` objects as JSON.
Each serialized file embeds a signed preview URL whose HMAC signature carries a
timestamp and stops being accepted after ``FILES_ACCESS_TIMEOUT`` seconds
(default 300). Replaying those stored payloads to the console log/trace views
therefore renders broken image previews for any run older than the signature
TTL. Re-signing at response time gives every viewer a fresh, valid preview URL
without touching the persisted data.
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Mapping, Sequence
from enum import Enum
from typing import Final, Protocol, overload

from pydantic import BaseModel, ConfigDict, field_validator

from graphon.file import FileTransferMethod, FileType
from graphon.file import helpers as file_helpers
from graphon.file.constants import DEFAULT_EXTENSION, FILE_MODEL_IDENTITY

logger = logging.getLogger(__name__)

_FILE_REFERENCE_PREFIX = "dify-file-ref:"

type FileUrlPayloadValue = (
    None | bool | int | float | str | Enum | Sequence[FileUrlPayloadValue] | Mapping[str, FileUrlPayloadValue]
)


class FileUrlSigner(Protocol):
    """Signs preview URLs for persisted upload and tool files."""

    def sign_upload_file_url(self, upload_file_id: str) -> str: ...

    def sign_tool_file_url(self, tool_file_id: str, extension: str) -> str: ...


class _DefaultFileUrlSigner:
    def sign_upload_file_url(self, upload_file_id: str) -> str:
        return file_helpers.get_signed_file_url(upload_file_id=upload_file_id)

    def sign_tool_file_url(self, tool_file_id: str, extension: str) -> str:
        return file_helpers.get_signed_tool_file_url(tool_file_id=tool_file_id, extension=extension)


_DEFAULT_SIGNER: Final[FileUrlSigner] = _DefaultFileUrlSigner()


class _EncodedFileReference(BaseModel):
    record_id: str


class SerializedFilePayload(BaseModel):
    """Boundary schema for a serialized ``graphon.file.File`` mapping."""

    model_config = ConfigDict(extra="ignore")

    dify_model_identity: str = FILE_MODEL_IDENTITY
    id: str | None = None
    type: str | None = None
    transfer_method: FileTransferMethod | str | None = None
    reference: str | None = None
    related_id: str | None = None
    upload_file_id: str | None = None
    tool_file_id: str | None = None
    datasource_file_id: str | None = None
    remote_url: str | None = None
    filename: str | None = None
    extension: str | None = None
    mime_type: str | None = None
    size: int | None = None
    url: str | None = None

    @field_validator("transfer_method", mode="before")
    @classmethod
    def _normalize_transfer_method(
        cls,
        value: FileTransferMethod | Enum | str | None,
    ) -> FileTransferMethod | str | None:
        if value is None or isinstance(value, FileTransferMethod):
            return value
        raw = value.value if isinstance(value, Enum) else value
        if isinstance(raw, str):
            try:
                return FileTransferMethod.value_of(raw)
            except ValueError:
                return raw
        raise ValueError(f"Unsupported transfer_method: {type(raw).__name__}")


def _normalize_extension(extension: str | None) -> str:
    if not extension or not extension.strip("."):
        return DEFAULT_EXTENSION
    return extension if extension.startswith(".") else f".{extension}"


def _parse_reference_record_id(reference: str | None) -> str | None:
    if not reference:
        return None
    if not reference.startswith(_FILE_REFERENCE_PREFIX):
        return reference
    encoded_payload = reference.removeprefix(_FILE_REFERENCE_PREFIX)
    try:
        decoded = base64.urlsafe_b64decode(encoded_payload.encode())
        parsed = _EncodedFileReference.model_validate_json(decoded)
    except ValueError:
        return reference
    return parsed.record_id or reference


def _resolve_record_id(file_payload: SerializedFilePayload) -> str | None:
    for candidate in (file_payload.reference, file_payload.related_id):
        record_id = _parse_reference_record_id(candidate)
        if record_id:
            return record_id
    return file_payload.upload_file_id or file_payload.tool_file_id or None


def _sign_file_url(file_payload: SerializedFilePayload, *, signer: FileUrlSigner) -> str | None:
    """Re-sign the preview URL of one parsed ``SerializedFilePayload``.

    The HMAC signature is the only credential the ``/files`` delivery endpoints
    check, so refreshing it only needs the backing record id — no tenant or
    session context. Tool-file videos are excluded here because their preview
    refresh requires caller, tenant, and owner checks performed by
    ``ToolFileDownloadService.refresh_video_previews``.
    """
    record_id = _resolve_record_id(file_payload)
    if not record_id:
        return None

    match file_payload.transfer_method:
        case FileTransferMethod.LOCAL_FILE:
            return signer.sign_upload_file_url(record_id)
        case FileTransferMethod.TOOL_FILE:
            if file_payload.type == FileType.VIDEO:
                return None
            return signer.sign_tool_file_url(
                record_id,
                _normalize_extension(file_payload.extension),
            )
        case _:
            # remote_url files keep their external absolute URL, and datasource
            # files have no browser-facing delivery endpoint.
            return None


def _refresh_file_mapping(
    file_mapping: Mapping[str, FileUrlPayloadValue],
    *,
    signer: FileUrlSigner,
) -> dict[str, FileUrlPayloadValue]:
    file_payload = SerializedFilePayload.model_validate(file_mapping)
    refreshed_url = _sign_file_url(file_payload, signer=signer)
    if refreshed_url is not None:
        file_payload = file_payload.model_copy(update={"url": refreshed_url})
    return file_payload.model_dump(mode="json", exclude_unset=True)


@overload
def refresh_file_urls(
    value: Mapping[str, FileUrlPayloadValue],
    *,
    signer: FileUrlSigner = ...,
) -> dict[str, FileUrlPayloadValue]: ...


@overload
def refresh_file_urls(
    value: FileUrlPayloadValue,
    *,
    signer: FileUrlSigner = ...,
) -> FileUrlPayloadValue: ...


def refresh_file_urls(
    value: FileUrlPayloadValue,
    *,
    signer: FileUrlSigner = _DEFAULT_SIGNER,
) -> FileUrlPayloadValue:
    """Recursively refresh signed preview URLs of serialized file objects.

    File objects are recognized by their ``dify_model_identity`` marker, the
    same convention used when persisting file variables. Any structure may be
    passed in; non-file values are returned unchanged. A file whose URL cannot
    be re-signed (e.g. no resolvable record id) is kept as-is so the endpoint
    degrades to the previous behavior instead of failing.
    """
    if isinstance(value, Mapping):
        if value.get("dify_model_identity") == FILE_MODEL_IDENTITY:
            try:
                return _refresh_file_mapping(value, signer=signer)
            except (TypeError, ValueError, RuntimeError) as caught_error:
                logger.warning("Failed to refresh signed file url: %s", caught_error)
                return dict(value)
        return {key: refresh_file_urls(item, signer=signer) for key, item in value.items()}
    if isinstance(value, list):
        return [refresh_file_urls(item, signer=signer) for item in value]
    return value
