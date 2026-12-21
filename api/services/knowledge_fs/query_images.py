"""Validation and bounded loading for KnowledgeFS query-image UploadFile references."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from core.workflow.file_reference import parse_file_reference
from graphon.file import File, FileTransferMethod, FileType
from services.knowledge_fs.errors import (
    KnowledgeFSQueryImageError,
    KnowledgeFSWorkflowQueryImageReference,
)
from services.knowledge_fs.query_image_files import (
    QUERY_IMAGE_MAX_BYTES,
    KnowledgeFSQueryImageMetadata,
    QueryImageFile,
    QueryImageKind,
    detect_image_mime_type,
    normalized_reference_ids,
    validate_image_metadata,
)

WORKFLOW_QUERY_IMAGE_GRANT_TTL_SECONDS = 5 * 60
_WORKFLOW_QUERY_IMAGE_GRANT_DOMAIN = b"knowledge-fs-workflow-query-image-v1"
_WORKFLOW_QUERY_IMAGE_GRANT_VERSION = 1


@dataclass(frozen=True)
class KnowledgeFSResolvedQueryImage(KnowledgeFSQueryImageMetadata):
    body: bytes
    sha256: str


class QueryImageRecords(Protocol):
    def owned_upload(self, *, tenant_id: str, account_id: str, file_id: str) -> QueryImageFile: ...
    def workflow_file(self, *, tenant_id: str, file_id: str, kind: QueryImageKind) -> QueryImageFile: ...
    def granted_file(self, *, tenant_id: str, file_id: str, kind: QueryImageKind) -> QueryImageFile: ...


@dataclass(frozen=True)
class _WorkflowQueryImageGrant:
    expires_at: int
    file_id: str
    file_kind: QueryImageKind
    subject_id: str
    tenant_id: str


class QueryImageReader:
    def __init__(
        self, *, files: QueryImageRecords, load_stream: Callable[[str], Iterator[bytes]], signing_key: str
    ) -> None:
        self._files = files
        self._load_stream = load_stream
        self._signing_key = signing_key.encode()

    def issue(
        self,
        *,
        app_id: str,
        file: File,
        tenant_id: str,
        now: int | None = None,
    ) -> KnowledgeFSWorkflowQueryImageReference:
        """Authorize one graph file before an app-scoped KnowledgeFS request.

        The current workflow file-access scope remains authoritative.  The short-lived grant lets the
        inner storage endpoint prove that this exact file was selected by an authorized workflow run;
        KnowledgeFS never receives Dify storage keys or a tenant-wide file capability.
        """

        normalized_app_id = app_id.strip()
        normalized_tenant_id = tenant_id.strip()
        if not normalized_app_id or not normalized_tenant_id:
            raise KnowledgeFSQueryImageError("QUERY_IMAGE_CONTEXT_INVALID", "Workflow query image context is invalid")
        if file.type is not FileType.IMAGE:
            raise KnowledgeFSQueryImageError("QUERY_IMAGE_MIME_UNSUPPORTED", "Workflow query file must be an image")
        reference = parse_file_reference(file.reference)
        if reference is None:
            raise KnowledgeFSQueryImageError(
                "QUERY_IMAGE_REFERENCE_UNSUPPORTED",
                "Workflow query image must be backed by Dify-managed storage",
            )

        file_kind: QueryImageKind
        if file.transfer_method is FileTransferMethod.TOOL_FILE:
            file_kind = "tool_file"
        elif file.transfer_method in {
            FileTransferMethod.LOCAL_FILE,
            FileTransferMethod.DATASOURCE_FILE,
            FileTransferMethod.REMOTE_URL,
        }:
            file_kind = "upload_file"
        else:
            raise KnowledgeFSQueryImageError(
                "QUERY_IMAGE_REFERENCE_UNSUPPORTED", "Workflow query image transfer method is not supported"
            )
        record = self._files.workflow_file(tenant_id=normalized_tenant_id, file_id=reference.record_id, kind=file_kind)
        mime_type = validate_image_metadata(mime_type=record.mime_type, size=record.size)
        issued_at = int(time.time()) if now is None else now
        grant = _WorkflowQueryImageGrant(
            expires_at=issued_at + WORKFLOW_QUERY_IMAGE_GRANT_TTL_SECONDS,
            file_id=reference.record_id,
            file_kind=file_kind,
            subject_id=f"dify-app:{normalized_app_id}",
            tenant_id=normalized_tenant_id,
        )
        return KnowledgeFSWorkflowQueryImageReference(
            access_grant=_encode_workflow_query_image_grant(grant, self._signing_key),
            # The existing wire name remains uploadFileId for compatibility.  The signed grant carries
            # the authoritative backing kind, so tool files cannot be confused with UploadFile rows.
            upload_file_id=reference.record_id,
            byte_size=record.size,
            mime_type=mime_type,
        )

    def load(
        self,
        *,
        tenant_id: str,
        upload_file_id: str,
        account_id: str | None = None,
        access_grant: str | None = None,
        subject_id: str | None = None,
    ) -> KnowledgeFSResolvedQueryImage:
        """Load and sniff one actor-owned or workflow-granted image from configured storage."""

        normalized_reference_ids([upload_file_id])
        if access_grant:
            grant = _decode_workflow_query_image_grant(
                access_grant,
                signing_key=self._signing_key,
                expected_file_id=upload_file_id,
                expected_subject_id=subject_id,
                expected_tenant_id=tenant_id,
            )
            record = self._files.granted_file(tenant_id=tenant_id, file_id=grant.file_id, kind=grant.file_kind)
        else:
            if not account_id:
                raise KnowledgeFSQueryImageError("QUERY_IMAGE_SUBJECT_INVALID", "Query image subject is invalid")
            record = self._files.owned_upload(tenant_id=tenant_id, account_id=account_id, file_id=upload_file_id)

        mime_type = validate_image_metadata(mime_type=record.mime_type, size=record.size)
        body = _load_bounded_body(self._load_stream(record.key), expected_size=record.size)
        if not body:
            raise KnowledgeFSQueryImageError("QUERY_IMAGE_EMPTY", "Query image is empty")
        detected_mime_type = detect_image_mime_type(body)
        if detected_mime_type != mime_type:
            raise KnowledgeFSQueryImageError(
                "QUERY_IMAGE_MIME_MISMATCH", "Query image content does not match its MIME type"
            )

        return KnowledgeFSResolvedQueryImage(
            upload_file_id=upload_file_id,
            byte_size=len(body),
            mime_type=detected_mime_type,
            body=body,
            sha256=hashlib.sha256(body).hexdigest(),
        )


@runtime_checkable
class _ClosableStream(Protocol):
    def close(self) -> None: ...


def _load_bounded_body(stream: Iterator[bytes], *, expected_size: int) -> bytes:
    chunks: list[bytes] = []
    total_bytes = 0
    try:
        for chunk in stream:
            if not isinstance(chunk, (bytes, bytearray, memoryview)):
                raise KnowledgeFSQueryImageError("QUERY_IMAGE_SIZE_INVALID", "Query image stream is invalid")
            body_chunk = bytes(chunk)
            total_bytes += len(body_chunk)
            if total_bytes > QUERY_IMAGE_MAX_BYTES or total_bytes > expected_size:
                raise KnowledgeFSQueryImageError(
                    "QUERY_IMAGE_SIZE_INVALID", "Query image size does not match its metadata"
                )
            chunks.append(body_chunk)
    finally:
        if isinstance(stream, _ClosableStream):
            stream.close()

    if total_bytes != expected_size:
        raise KnowledgeFSQueryImageError("QUERY_IMAGE_SIZE_INVALID", "Query image size does not match its metadata")
    return b"".join(chunks)


def _encode_workflow_query_image_grant(grant: _WorkflowQueryImageGrant, signing_key: bytes) -> str:
    payload = json.dumps(
        {
            "exp": grant.expires_at,
            "fileId": grant.file_id,
            "fileKind": grant.file_kind,
            "subjectId": grant.subject_id,
            "tenantId": grant.tenant_id,
            "v": _WORKFLOW_QUERY_IMAGE_GRANT_VERSION,
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    encoded_payload = _base64url_encode(payload)
    signature = hmac.new(
        signing_key,
        _WORKFLOW_QUERY_IMAGE_GRANT_DOMAIN + b"." + encoded_payload.encode(),
        hashlib.sha256,
    ).digest()
    return f"{encoded_payload}.{_base64url_encode(signature)}"


def _decode_workflow_query_image_grant(
    value: str,
    *,
    signing_key: bytes,
    expected_file_id: str,
    expected_subject_id: str | None,
    expected_tenant_id: str,
) -> _WorkflowQueryImageGrant:
    if not expected_subject_id or len(value) > 2_048:
        raise KnowledgeFSQueryImageError("QUERY_IMAGE_GRANT_INVALID", "Workflow query image grant is invalid")
    try:
        encoded_payload, encoded_signature = value.split(".", 1)
        payload = _base64url_decode(encoded_payload)
        signature = _base64url_decode(encoded_signature)
        expected_signature = hmac.new(
            signing_key,
            _WORKFLOW_QUERY_IMAGE_GRANT_DOMAIN + b"." + encoded_payload.encode(),
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(signature, expected_signature):
            raise ValueError("signature mismatch")
        raw = json.loads(payload)
        if not isinstance(raw, dict):
            raise ValueError("payload must be an object")
        grant = _WorkflowQueryImageGrant(
            expires_at=int(raw["exp"]),
            file_id=str(raw["fileId"]),
            file_kind=raw["fileKind"],
            subject_id=str(raw["subjectId"]),
            tenant_id=str(raw["tenantId"]),
        )
        if raw.get("v") != _WORKFLOW_QUERY_IMAGE_GRANT_VERSION or grant.file_kind not in {
            "tool_file",
            "upload_file",
        }:
            raise ValueError("unsupported grant")
    except (KeyError, TypeError, ValueError) as exc:
        raise KnowledgeFSQueryImageError("QUERY_IMAGE_GRANT_INVALID", "Workflow query image grant is invalid") from exc
    if grant.expires_at <= int(time.time()):
        raise KnowledgeFSQueryImageError("QUERY_IMAGE_GRANT_EXPIRED", "Workflow query image grant has expired")
    if (
        grant.file_id != expected_file_id
        or grant.subject_id != expected_subject_id
        or grant.tenant_id != expected_tenant_id
    ):
        raise KnowledgeFSQueryImageError("QUERY_IMAGE_GRANT_INVALID", "Workflow query image grant is invalid")
    return grant


def _base64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _base64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


__all__ = [
    "WORKFLOW_QUERY_IMAGE_GRANT_TTL_SECONDS",
    "KnowledgeFSResolvedQueryImage",
    "QueryImageReader",
]
