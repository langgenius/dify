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

import logging
import re
from collections.abc import Collection, Mapping, Sequence
from enum import Enum
from typing import Final, Literal, Protocol, overload
from urllib.parse import SplitResult, urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from sqlalchemy.exc import SQLAlchemyError

from configs import dify_config
from core.workflow.file_reference import is_canonical_file_reference, resolve_file_record_id
from graphon.file import FileTransferMethod, FileType
from graphon.file import helpers as file_helpers
from graphon.file.constants import DEFAULT_EXTENSION, FILE_MODEL_IDENTITY

logger = logging.getLogger(__name__)

_UPLOAD_PREVIEW_PATH_PATTERN = re.compile(r"/files/(?P<file_id>[a-fA-F0-9-]+)/(?:file-preview|image-preview)")

type FileUrlPayloadValue = (
    None | bool | int | float | str | Enum | Sequence[FileUrlPayloadValue] | Mapping[str, FileUrlPayloadValue]
)


class FileUrlSigner(Protocol):
    """Signs preview URLs for persisted upload and tool files."""

    def sign_upload_file_url(self, upload_file_id: str) -> str: ...

    def sign_tool_file_url(self, tool_file_id: str, extension: str) -> str: ...


class FileRecordAuthorizer(Protocol):
    """Resolves record IDs authorized for preview re-signing within one tenant."""

    def authorize_upload_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]: ...

    def authorize_tool_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]: ...


class _DefaultFileUrlSigner:
    def sign_upload_file_url(self, upload_file_id: str) -> str:
        return file_helpers.get_signed_file_url(upload_file_id=upload_file_id)

    def sign_tool_file_url(self, tool_file_id: str, extension: str) -> str:
        return file_helpers.get_signed_tool_file_url(tool_file_id=tool_file_id, extension=extension)


def _canonical_uuid(raw_id: str | None) -> str | None:
    if not raw_id:
        return None
    try:
        return str(UUID(raw_id))
    except ValueError:
        return None


def _origin_parts(parsed_url: SplitResult) -> tuple[str, str, int] | None:
    scheme = parsed_url.scheme.lower()
    if scheme not in {"http", "https"} or not parsed_url.hostname:
        return None
    try:
        port = parsed_url.port
    except ValueError:
        return None
    default_port = 443 if scheme == "https" else 80
    return scheme, parsed_url.hostname.lower(), default_port if port is None else port


def _extract_upload_preview_file_id(url: str) -> str | None:
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url):
        return None
    parsed = urlsplit(url)
    if parsed.fragment or parsed.username is not None or parsed.password is not None:
        return None

    preview_path: str | None = None
    if not parsed.scheme and not parsed.netloc and not url.startswith("//"):
        preview_path = parsed.path
    else:
        url_origin = _origin_parts(parsed)
        if url_origin is None:
            return None
        for configured_url in (dify_config.FILES_URL, dify_config.INTERNAL_FILES_URL):
            if not configured_url:
                continue
            parsed_base = urlsplit(configured_url)
            if _origin_parts(parsed_base) != url_origin:
                continue
            base_path = parsed_base.path.rstrip("/")
            if not base_path:
                preview_path = parsed.path
                break
            if parsed.path.startswith(f"{base_path}/"):
                preview_path = parsed.path.removeprefix(base_path)
                break

    if preview_path is None:
        return None
    match = _UPLOAD_PREVIEW_PATH_PATTERN.fullmatch(preview_path)
    if match is None:
        return None
    return _canonical_uuid(match.group("file_id"))


def _normalize_uuids(file_ids: Collection[str]) -> tuple[str, ...]:
    valid: list[str] = []
    seen: set[str] = set()
    for file_id in file_ids:
        normalized = _canonical_uuid(file_id)
        if normalized is not None and normalized not in seen:
            seen.add(normalized)
            valid.append(normalized)
    return tuple(valid)


def _normalize_tenant_id(tenant_id: str | None) -> str | None:
    if not isinstance(tenant_id, str):
        return None
    stripped = tenant_id.strip()
    return stripped or None


def _is_non_mp4_mimetype(mimetype: object) -> bool:
    if not isinstance(mimetype, str):
        return False
    media_type = mimetype.split(";", 1)[0].strip().lower()
    return bool(media_type) and media_type != "video/mp4"


class _DefaultFileRecordAuthorizer:
    def authorize_upload_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]:
        normalized_tenant_id = _normalize_tenant_id(tenant_id)
        normalized_ids = _normalize_uuids(file_ids)
        if not normalized_tenant_id or not normalized_ids:
            return frozenset()

        from sqlalchemy import select

        from core.db.session_factory import session_factory
        from models.model import UploadFile

        with session_factory.create_session() as session:
            return frozenset(
                normalized
                for file_id in session.scalars(
                    select(UploadFile.id).where(
                        UploadFile.tenant_id == normalized_tenant_id,
                        UploadFile.id.in_(normalized_ids),
                    )
                )
                if (normalized := _canonical_uuid(file_id)) is not None
            )

    def authorize_tool_files(self, *, tenant_id: str, file_ids: Collection[str]) -> frozenset[str]:
        normalized_tenant_id = _normalize_tenant_id(tenant_id)
        normalized_ids = _normalize_uuids(file_ids)
        if not normalized_tenant_id or not normalized_ids:
            return frozenset()

        from sqlalchemy import select

        from core.db.session_factory import session_factory
        from models.tools import ToolFile

        # Gate on DB ownership and normalized MIME type rather than payload-controlled `type`:
        # agent-run files and MP4 tool videos require separate owner-scoped signing.
        with session_factory.create_session() as session:
            rows = session.execute(
                select(ToolFile.id, ToolFile.mimetype).where(
                    ToolFile.tenant_id == normalized_tenant_id,
                    ToolFile.agent_run_id.is_(None),
                    ToolFile.id.in_(normalized_ids),
                )
            )
            return frozenset(
                normalized
                for file_id, mimetype in rows
                if _is_non_mp4_mimetype(mimetype) and (normalized := _canonical_uuid(file_id)) is not None
            )


_DEFAULT_SIGNER: Final[FileUrlSigner] = _DefaultFileUrlSigner()
_DEFAULT_AUTHORIZER: Final[FileRecordAuthorizer] = _DefaultFileRecordAuthorizer()


class _SerializedFilePayloadBase(BaseModel):
    """Shared fields and transfer-method normalization for serialized file objects."""

    model_config = ConfigDict(extra="ignore")

    dify_model_identity: str = FILE_MODEL_IDENTITY
    id: str | None = None
    type: str | None = None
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

    @field_validator("transfer_method", mode="before", check_fields=False)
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


class SerializedFilePayload(_SerializedFilePayloadBase):
    """Boundary schema for a serialized ``graphon.file.File`` mapping."""

    transfer_method: FileTransferMethod | str | None = None
    reference: str | None = None


class _UploadBackedRemoteFilePayload(_SerializedFilePayloadBase):
    """Upload-backed ``REMOTE_URL`` file payload created by URL download."""

    transfer_method: Literal[FileTransferMethod.REMOTE_URL]
    reference: str

    @field_validator("reference")
    @classmethod
    def _require_canonical_reference(cls, value: str) -> str:
        if not is_canonical_file_reference(value):
            raise ValueError("Upload-backed remote_url file requires a canonical reference")
        return value


type _ParsedFilePayload = SerializedFilePayload | _UploadBackedRemoteFilePayload


def _normalize_extension(extension: str | None) -> str:
    if not extension or not extension.strip("."):
        return DEFAULT_EXTENSION
    return extension if extension.startswith(".") else f".{extension}"


def _parse_file_payload(file_mapping: Mapping[str, FileUrlPayloadValue]) -> _ParsedFilePayload:
    file_payload = SerializedFilePayload.model_validate(file_mapping)
    if file_payload.transfer_method == FileTransferMethod.REMOTE_URL and file_payload.reference is not None:
        try:
            return _UploadBackedRemoteFilePayload.model_validate(file_mapping)
        except ValidationError:
            return file_payload
    return file_payload


def _resolve_record_id(file_payload: _ParsedFilePayload) -> str | None:
    if isinstance(file_payload, _UploadBackedRemoteFilePayload):
        return _canonical_uuid(resolve_file_record_id(file_payload.reference))
    for candidate in (file_payload.reference, file_payload.related_id):
        record_id = resolve_file_record_id(candidate)
        if record_id:
            return _canonical_uuid(record_id)
    return _canonical_uuid(file_payload.upload_file_id or file_payload.tool_file_id or None)


def _resolve_upload_backed_remote_id(file_payload: _ParsedFilePayload) -> str | None:
    if isinstance(file_payload, _UploadBackedRemoteFilePayload):
        return _canonical_uuid(resolve_file_record_id(file_payload.reference))
    if file_payload.transfer_method != FileTransferMethod.REMOTE_URL:
        return None

    if file_payload.reference:
        record_id = _canonical_uuid(resolve_file_record_id(file_payload.reference))
    else:
        record_id = _canonical_uuid(file_payload.related_id or file_payload.upload_file_id or None)
    if record_id is None:
        return None

    candidate_urls = [url for url in (file_payload.remote_url, file_payload.url) if url]
    if not candidate_urls:
        return None
    if any(_extract_upload_preview_file_id(url) != record_id for url in candidate_urls):
        return None
    return record_id


def _collect_candidate_ids(
    value: FileUrlPayloadValue,
    upload_ids: set[str],
    tool_ids: set[str],
) -> None:
    if isinstance(value, Mapping):
        if value.get("dify_model_identity") == FILE_MODEL_IDENTITY:
            try:
                file_payload = _parse_file_payload(value)
            except (TypeError, ValueError):
                return
            upload_remote_id = _resolve_upload_backed_remote_id(file_payload)
            if upload_remote_id is not None:
                upload_ids.add(upload_remote_id)
                return
            if file_payload.transfer_method == FileTransferMethod.REMOTE_URL:
                return
            record_id = _resolve_record_id(file_payload)
            if not record_id:
                return
            if file_payload.transfer_method == FileTransferMethod.LOCAL_FILE:
                upload_ids.add(record_id)
            elif file_payload.transfer_method == FileTransferMethod.TOOL_FILE and file_payload.type != FileType.VIDEO:
                tool_ids.add(record_id)
            return
        for item in value.values():
            _collect_candidate_ids(item, upload_ids, tool_ids)
    elif isinstance(value, list):
        for item in value:
            _collect_candidate_ids(item, upload_ids, tool_ids)


def _authorize_candidates(
    *,
    tenant_id: str | None,
    upload_ids: set[str],
    tool_ids: set[str],
    authorizer: FileRecordAuthorizer,
) -> tuple[frozenset[str], frozenset[str]]:
    normalized_tenant_id = _normalize_tenant_id(tenant_id)
    if not normalized_tenant_id:
        return frozenset(), frozenset()
    authorized_upload_ids: frozenset[str] = frozenset()
    authorized_tool_ids: frozenset[str] = frozenset()
    if upload_ids:
        try:
            raw_uploads = authorizer.authorize_upload_files(tenant_id=normalized_tenant_id, file_ids=upload_ids)
            authorized_upload_ids = frozenset(_normalize_uuids(raw_uploads))
        except (SQLAlchemyError, TypeError, ValueError, RuntimeError) as caught_error:
            logger.warning("Failed to authorize upload files for URL refresh: %s", caught_error)
    if tool_ids:
        try:
            raw_tools = authorizer.authorize_tool_files(tenant_id=normalized_tenant_id, file_ids=tool_ids)
            authorized_tool_ids = frozenset(_normalize_uuids(raw_tools))
        except (SQLAlchemyError, TypeError, ValueError, RuntimeError) as caught_error:
            logger.warning("Failed to authorize tool files for URL refresh: %s", caught_error)
    return authorized_upload_ids, authorized_tool_ids


def _sign_file_url(
    file_payload: _ParsedFilePayload,
    *,
    signer: FileUrlSigner,
    authorized_upload_ids: frozenset[str],
    authorized_tool_ids: frozenset[str],
    upload_remote_id: str | None = None,
) -> str | None:
    """Re-sign the preview URL of one parsed ``SerializedFilePayload``.

    Signing only runs for records resolved as authorized within the caller's
    trusted tenant context. Tool-file videos are excluded here because their
    preview refresh requires caller, tenant, and owner checks performed by
    ``ToolFileDownloadService.refresh_video_previews``.
    """
    if upload_remote_id is not None:
        if upload_remote_id not in authorized_upload_ids:
            return None
        return signer.sign_upload_file_url(upload_remote_id)

    record_id = _resolve_record_id(file_payload)
    if not record_id:
        return None

    match file_payload.transfer_method:
        case FileTransferMethod.LOCAL_FILE:
            if record_id not in authorized_upload_ids:
                return None
            return signer.sign_upload_file_url(record_id)
        case FileTransferMethod.TOOL_FILE:
            if file_payload.type == FileType.VIDEO or record_id not in authorized_tool_ids:
                return None
            return signer.sign_tool_file_url(
                record_id,
                _normalize_extension(file_payload.extension),
            )
        case _:
            # Pure external remote_url files keep their URL, and datasource
            # files have no browser-facing delivery endpoint.
            return None


def _refresh_file_mapping(
    file_mapping: Mapping[str, FileUrlPayloadValue],
    *,
    signer: FileUrlSigner,
    authorized_upload_ids: frozenset[str],
    authorized_tool_ids: frozenset[str],
) -> dict[str, FileUrlPayloadValue]:
    file_payload = _parse_file_payload(file_mapping)
    upload_remote_id = _resolve_upload_backed_remote_id(file_payload)
    refreshed_url = _sign_file_url(
        file_payload,
        signer=signer,
        authorized_upload_ids=authorized_upload_ids,
        authorized_tool_ids=authorized_tool_ids,
        upload_remote_id=upload_remote_id,
    )
    if refreshed_url is not None:
        if upload_remote_id is not None:
            file_payload = file_payload.model_copy(update={"url": refreshed_url, "remote_url": refreshed_url})
        else:
            file_payload = file_payload.model_copy(update={"url": refreshed_url})
    return file_payload.model_dump(mode="json", exclude_unset=True)


def _rewrite_file_urls(
    value: FileUrlPayloadValue,
    *,
    signer: FileUrlSigner,
    authorized_upload_ids: frozenset[str],
    authorized_tool_ids: frozenset[str],
) -> FileUrlPayloadValue:
    if isinstance(value, Mapping):
        if value.get("dify_model_identity") == FILE_MODEL_IDENTITY:
            try:
                return _refresh_file_mapping(
                    value,
                    signer=signer,
                    authorized_upload_ids=authorized_upload_ids,
                    authorized_tool_ids=authorized_tool_ids,
                )
            except (TypeError, ValueError, RuntimeError) as caught_error:
                logger.warning("Failed to refresh signed file url: %s", caught_error)
                return dict(value)
        return {
            key: _rewrite_file_urls(
                item,
                signer=signer,
                authorized_upload_ids=authorized_upload_ids,
                authorized_tool_ids=authorized_tool_ids,
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _rewrite_file_urls(
                item,
                signer=signer,
                authorized_upload_ids=authorized_upload_ids,
                authorized_tool_ids=authorized_tool_ids,
            )
            for item in value
        ]
    return value


@overload
def refresh_file_urls(
    value: Mapping[str, FileUrlPayloadValue],
    *,
    tenant_id: str | None = ...,
    signer: FileUrlSigner = ...,
    authorizer: FileRecordAuthorizer = ...,
) -> dict[str, FileUrlPayloadValue]: ...


@overload
def refresh_file_urls(
    value: FileUrlPayloadValue,
    *,
    tenant_id: str | None = ...,
    signer: FileUrlSigner = ...,
    authorizer: FileRecordAuthorizer = ...,
) -> FileUrlPayloadValue: ...


def refresh_file_urls(
    value: FileUrlPayloadValue,
    *,
    tenant_id: str | None = None,
    signer: FileUrlSigner = _DEFAULT_SIGNER,
    authorizer: FileRecordAuthorizer = _DEFAULT_AUTHORIZER,
) -> FileUrlPayloadValue:
    """Recursively refresh signed preview URLs of serialized file objects.

    File objects are recognized by their ``dify_model_identity`` marker, the
    same convention used when persisting file variables. Only records verified
    to belong to the caller-supplied trusted ``tenant_id`` are re-signed; when
    ``tenant_id`` is missing or verification fails, existing URLs are preserved
    without issuing new credentials.
    """
    normalized_tenant_id = _normalize_tenant_id(tenant_id)
    upload_ids: set[str] = set()
    tool_ids: set[str] = set()
    if normalized_tenant_id:
        _collect_candidate_ids(value, upload_ids, tool_ids)
    authorized_upload_ids, authorized_tool_ids = _authorize_candidates(
        tenant_id=normalized_tenant_id,
        upload_ids=upload_ids,
        tool_ids=tool_ids,
        authorizer=authorizer,
    )
    return _rewrite_file_urls(
        value,
        signer=signer,
        authorized_upload_ids=authorized_upload_ids,
        authorized_tool_ids=authorized_tool_ids,
    )
