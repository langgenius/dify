"""The console requests of Uploads recorded in ``fixtures/uploads_console_baseline.json``.

Staged uploads, upload sessions and document creation touch more than the capability issuer and
the remote service: Dify's upload files, its file storage, the malware scan, the staged-upload
rows and the workspace's file size limit. ``UploadsWorld`` holds a recording stand-in for each,
and ``run_upload_case`` reports everything a request changed in them.

The table imports nothing of the Uploads slice, so the same cases can be replayed against the
commit the slice started from to record the baseline.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import override

import sqlalchemy as sa
from flask.testing import FlaskClient
from pydantic import JsonValue
from sqlalchemy.orm import Session, sessionmaker

from enums.creator import CreatorUserRole
from enums.knowledge_fs import KnowledgeFSStagedUploadStatus
from extensions.storage.storage_type import StorageType
from libs.datetime_utils import naive_utc_now
from models.knowledge_fs import (
    KnowledgeFSControlSpace,
    KnowledgeFSControlSpaceState,
    KnowledgeFSStagedUpload,
)
from models.model import UploadFile
from services.entities.upload_file import FileUploadActor, UploadFileRecord
from services.errors.file import BlockedFileExtensionError, FileTooLargeError, UnsupportedFileTypeError
from services.file_scan import ScanErrorCode, ScanOutcome, ScanScope
from services.knowledge_fs.capability_broker import KnowledgeFSIssuedProductCapability
from services.knowledge_fs.product_remote import KnowledgeFSRemoteBinaryRequest, KnowledgeFSRemoteMultipartRequest
from tests.helpers.unit.knowledge_fs_console import (
    ACCOUNT_ID,
    ISSUER_ERRORS,
    KNOWLEDGE_SPACE_ID,
    REMOTE_ERRORS,
    WORKSPACE_ID,
    RecordingCapabilityIssuer,
    RecordingRemote,
    RecordingStorage,
)

SPACE = "11111111-1111-1111-1111-111111111111"
OTHER_SPACE = "22222222-2222-2222-2222-222222222222"
INACTIVE_SPACE = "33333333-3333-3333-3333-333333333333"
UPLOADS = "/console/api/knowledge-fs/uploads"
BASE = f"/console/api/knowledge-fs/spaces/{SPACE}"
DOCUMENTS = f"{BASE}/documents"
SESSIONS = f"{BASE}/upload-sessions"
SESSION = f"{SESSIONS}/session-1"
PRESIGN = f"{SESSION}/parts/3/presign"
COMPLETE = f"{SESSION}/complete"
SESSION_ABORT = f"{SESSION}/abort"
SMALL_FILE = f"{SESSION}/small-file"

STAGED_ID = "staged-1"
UPLOAD_FILE_ID = "upload-file-1"
NEW_UPLOAD_FILE_ID = "upload-file-new"
FILE_KEY = f"upload_files/{WORKSPACE_ID}/{UPLOAD_FILE_ID}.pdf"
FILE_BYTES = b"%PDF staged refunds policy"
CHECKSUM = "xKqH7p1p2fE5O0p1ZTVyMW3QfZ0X2q1kB4N2ZbM0iZc="
IDEMPOTENCY = (("Idempotency-Key", "session-key-1"),)
CAPABILITY_EXPIRES = datetime(2030, 1, 1, tzinfo=UTC)
EXPIRED_CAPABILITY = datetime(2000, 1, 1, tzinfo=UTC)
KNOWLEDGE_FILE_LIMIT_MB = 15

SESSION_REPLY: dict[str, JsonValue] = {
    "compilationJobId": None,
    "completedAt": None,
    "documentAssetId": None,
    "expectedSizeBytes": len(FILE_BYTES),
    "expiresAt": 2_000_000_000,
    "id": "session-1",
    "mode": "single",
    "multipartPartCount": None,
    "multipartPartSizeBytes": None,
    "status": "ready",
    "unknown": "dropped",
}
SESSION_SNAKE: dict[str, JsonValue] = {
    "compilation_job_id": "job-9",
    "completed_at": 1_900_000_000,
    "document_asset_id": "asset-9",
    "expected_size_bytes": 5,
    "expires_at": 0,
    "id": "session-2",
    "mode": "multipart",
    "multipart_part_count": 2,
    "multipart_part_size_bytes": 5_242_880,
    "status": "completed",
}
COMPLETED_SESSION: dict[str, JsonValue] = {
    **SESSION_REPLY,
    "compilationJobId": "job-1",
    "completedAt": 1_900_000_000,
    "documentAssetId": "asset-1",
    "status": "completed",
}
PRESIGNED: dict[str, JsonValue] = {
    "expiresAt": 2_000_000_000,
    "headers": {"Content-Type": "application/pdf", "x-amz-checksum-sha256": CHECKSUM},
    "method": "PUT",
    "url": "https://objects.example.com/upload?part=3",
    "unknown": "dropped",
}
CREATED_SESSION: dict[str, JsonValue] = {"session": SESSION_REPLY, "upload": PRESIGNED}
CREATE_SESSION_BODY: dict[str, JsonValue] = {
    "checksumSha256Base64": CHECKSUM,
    "contentType": "application/pdf",
    "expectedSizeBytes": len(FILE_BYTES),
    "fileName": "Refunds policy.pdf",
}
PRESIGN_BODY: dict[str, JsonValue] = {"checksumSha256Base64": CHECKSUM, "contentLength": 5_242_880}
COMPLETE_BODY: dict[str, JsonValue] = {
    "parts": [
        {"etag": "etag-1", "partNumber": 1, "checksumSha256Base64": CHECKSUM},
        {"etag": "etag-2", "partNumber": 2},
    ]
}
ASSET: dict[str, JsonValue] = {
    "createdAt": "2026-01-01T00:00:00Z",
    "filename": "Refunds policy.pdf",
    "id": "asset-1",
    "knowledgeSpaceId": KNOWLEDGE_SPACE_ID,
    "metadata": {"pages": 3},
    "mimeType": "application/pdf",
    "objectKey": "namespaces/workspace-1/spaces/ks-1/documents/asset-1",
    "parserStatus": "pending",
    "sha256": "a" * 64,
    "sizeBytes": len(FILE_BYTES),
    "sourceId": None,
    "updatedAt": None,
    "version": 1,
    "unknown": "dropped",
}
UPLOAD_ACCEPTED: dict[str, JsonValue] = {
    "asset": ASSET,
    "assetStatusUrl": "/knowledge-spaces/ks-1/documents/asset-1",
    "compilationJob": {"id": "job-1", "stage": "queued"},
    "documentRevision": 1,
    "logicalDocument": {"id": "ldoc-1", "revision": 1},
    "logicalDocumentId": "ldoc-1",
    "status": "accepted",
    "statusUrl": "/jobs/job-1",
    "unknown": "dropped",
}
UPLOAD_ACCEPTED_SNAKE: dict[str, JsonValue] = {
    "asset": {**ASSET, "mimeType": None, "mime_type": "text/plain"},
    "asset_status_url": None,
    "compilation_job": {"id": "job-2", "stage": "queued"},
    "document_revision": 2,
    "logical_document": {"id": "ldoc-2", "revision": 2},
    "logical_document_id": "ldoc-2",
    "status_url": "/jobs/job-2",
}


def _without(reply: dict[str, JsonValue], *names: str) -> dict[str, JsonValue]:
    return {key: value for key, value in reply.items() if key not in names}


# ---------------------------------------------------------------------------------------------
# The world a request runs in.


@dataclass(frozen=True)
class StagedSeed:
    """One staged-upload row present before the request, with the upload file it points to."""

    status: KnowledgeFSStagedUploadStatus = KnowledgeFSStagedUploadStatus.UPLOADED
    control_space_id: str | None = None
    knowledge_space_id: str | None = None
    upload_session_id: str | None = None
    claimed: bool = False
    expired: bool = False
    owner_account_id: str = ACCOUNT_ID
    file: bool = True
    file_owner_account_id: str = ACCOUNT_ID
    file_stored: bool = True


@dataclass(frozen=True)
class FilePart:
    """One multipart field of the request."""

    name: str
    filename: str
    content_type: str
    body: bytes


@dataclass(frozen=True)
class UploadCase:
    """One console request with the world it meets."""

    method: str
    path: str
    body: JsonValue = None
    files: tuple[FilePart, ...] = ()
    form: tuple[tuple[str, str], ...] = ()
    raw_body: bytes | None = None
    raw_content_type: str | None = None
    headers: tuple[tuple[str, str], ...] = ()
    replies: tuple[JsonValue, ...] = ()
    issuer_error: Callable[[], Exception] | None = None
    issuer_error_at: int | None = None
    remote_error: Callable[[], Exception] | None = None
    remote_error_at: int | None = None
    capability_expires_at: datetime = CAPABILITY_EXPIRES
    enabled: bool = True
    rate_limited: bool = False
    staged: StagedSeed | None = None
    file_limit_mb: int = KNOWLEDGE_FILE_LIMIT_MB
    file_error: Callable[[], Exception] | None = None
    scan: ScanOutcome | None = None


@dataclass
class RecordingUploadIssuer(RecordingCapabilityIssuer):
    """The recording issuer with a configurable expiry; a renewal keeps the first grant's trace."""

    expires_at: datetime = CAPABILITY_EXPIRES
    traces: list[str | None] = field(default_factory=list)

    @override
    def issue_interactive(
        self,
        *,
        tenant_id: str,
        account_id: str,
        control_space_id: str,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability:
        self.traces.append(trace_id)
        issued = super().issue_interactive(
            tenant_id=tenant_id,
            account_id=account_id,
            control_space_id=control_space_id,
            operation_id=operation_id,
            resource_id=resource_id,
            trace_id=trace_id,
        )
        return issued._replace(expires_at=self.expires_at)


@dataclass
class RecordingUploadRemote(RecordingRemote):
    """The recording remote, also answering multipart and binary requests in the same order."""

    def execute_multipart(self, request: KnowledgeFSRemoteMultipartRequest) -> JsonValue:
        self.requests.append(
            {
                "operation_id": str(request.operation_id),
                "method": str(request.method),
                "path": request.path,
                "namespace_id": request.namespace_id,
                "knowledge_space_id": request.knowledge_space_id,
                "capability_token": request.capability_token,
                "trace_id": request.trace_id,
                "file": [request.file.filename, request.file.content_type, request.file.body.hex()],
                "query": [list(pair) for pair in request.query],
            }
        )
        return self._answer()

    def execute_binary(self, request: KnowledgeFSRemoteBinaryRequest) -> JsonValue:
        self.requests.append(
            {
                "operation_id": str(request.operation_id),
                "method": str(request.method),
                "path": request.path,
                "namespace_id": request.namespace_id,
                "knowledge_space_id": request.knowledge_space_id,
                "capability_token": request.capability_token,
                "trace_id": request.trace_id,
                "body": request.body.hex(),
                "query": [list(pair) for pair in request.query],
            }
        )
        return self._answer()

    def _answer(self) -> JsonValue:
        index = len(self.requests) - 1
        if self.error is not None and self.error_at in (None, index):
            raise self.error
        return self.replies[index] if index < len(self.replies) else self.reply


@dataclass
class RecordingFileCreator:
    """Dify's upload-file service: stores the bytes and the row, or fails with ``error``."""

    session_maker: sessionmaker[Session]
    storage: RecordingStorage
    error: Exception | None = None
    calls: list[dict[str, object]] = field(default_factory=list)

    def upload_file(
        self,
        *,
        actor: FileUploadActor,
        tenant_id: str,
        filename: str,
        content: bytes,
        mimetype: str,
        allowed_extensions: frozenset[str] | None = None,
        source_url: str = "",
        default_file_size_limit: int | None = None,
    ) -> UploadFileRecord:
        self.calls.append(
            {
                "actor": [actor.id, str(actor.creator_role)],
                "tenant_id": tenant_id,
                "filename": filename,
                "content": content.hex(),
                "mimetype": mimetype,
                "allowed_extensions": sorted(allowed_extensions) if allowed_extensions is not None else None,
                "source_url": source_url,
                "default_file_size_limit": default_file_size_limit,
            }
        )
        if self.error is not None:
            raise self.error
        extension = filename.rsplit(".", 1)[-1].lower()
        key = f"upload_files/{tenant_id}/{NEW_UPLOAD_FILE_ID}.{extension}"
        self.storage.save(key, content)
        created_at = datetime(2026, 8, 10)
        upload_file = UploadFile(
            tenant_id=tenant_id,
            storage_type=StorageType.LOCAL,
            key=key,
            name=filename,
            size=len(content),
            extension=extension,
            mime_type=mimetype,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=actor.id,
            created_at=created_at,
            used=False,
        )
        upload_file.id = NEW_UPLOAD_FILE_ID
        with self.session_maker.begin() as session:
            session.add(upload_file)
        return UploadFileRecord(
            id=NEW_UPLOAD_FILE_ID,
            tenant_id=tenant_id,
            storage_type=StorageType.LOCAL.value,
            key=key,
            name=filename,
            size=len(content),
            extension=extension,
            mime_type=mimetype,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=actor.id,
            created_at=created_at,
            hash=None,
            source_url=source_url,
        )


ALLOWED = ScanOutcome(allowed=True, status="disabled")


@dataclass
class RecordingFileScan:
    """The malware scan: answers ``outcome`` and records what it was asked to scan."""

    outcome: ScanOutcome = ALLOWED
    calls: list[dict[str, object]] = field(default_factory=list)

    def scan_upload_file(
        self, *, tenant_id: str, upload_file_id: str, scope: ScanScope, wait_for_result: bool = True
    ) -> ScanOutcome:
        self.calls.append(
            {
                "kind": "upload_file",
                "tenant_id": tenant_id,
                "upload_file_id": upload_file_id,
                "scope": [scope.type, scope.id],
                "wait_for_result": wait_for_result,
            }
        )
        return self.outcome

    def scan_content(
        self, *, tenant_id: str, scope: ScanScope, file_name: str, mime_type: str, content: bytes
    ) -> ScanOutcome:
        self.calls.append(
            {
                "kind": "content",
                "tenant_id": tenant_id,
                "scope": [scope.type, scope.id],
                "file_name": file_name,
                "mime_type": mime_type,
                "content": content.hex(),
            }
        )
        return self.outcome


@dataclass
class UploadsWorld:
    session_maker: sessionmaker[Session]
    issuer: RecordingUploadIssuer
    remote: RecordingUploadRemote
    storage: RecordingStorage
    files: RecordingFileCreator
    scans: RecordingFileScan
    state: dict[str, object]
    limit_requests: list[str] = field(default_factory=list)

    @classmethod
    def create(cls, session_maker: sessionmaker[Session]) -> UploadsWorld:
        storage = RecordingStorage()
        return cls(
            session_maker=session_maker,
            issuer=RecordingUploadIssuer(),
            remote=RecordingUploadRemote(),
            storage=storage,
            files=RecordingFileCreator(session_maker=session_maker, storage=storage),
            scans=RecordingFileScan(),
            state={"enabled": True, "rate_limited": False, "file_limit_mb": KNOWLEDGE_FILE_LIMIT_MB},
        )

    def knowledge_file_size_limit(self, tenant_id: str) -> int:
        self.limit_requests.append(tenant_id)
        limit = self.state["file_limit_mb"]
        if not isinstance(limit, int):
            raise TypeError("file limit is not set")
        return limit


def _seed(session_maker: sessionmaker[Session], storage: RecordingStorage, seed: StagedSeed) -> None:
    now = naive_utc_now()
    with session_maker.begin() as session:
        for control_space_id, knowledge_space_id, state in (
            (SPACE, KNOWLEDGE_SPACE_ID, KnowledgeFSControlSpaceState.ACTIVE),
            (OTHER_SPACE, "ks-2", KnowledgeFSControlSpaceState.ACTIVE),
            (INACTIVE_SPACE, None, KnowledgeFSControlSpaceState.PROVISIONING),
        ):
            control_space = KnowledgeFSControlSpace(
                tenant_id=WORKSPACE_ID,
                owner_account_id=ACCOUNT_ID,
                provisioning_key=f"provision-{control_space_id}",
                knowledge_space_id=knowledge_space_id,
                state=state,
            )
            control_space.id = control_space_id
            session.add(control_space)
        if seed.file:
            upload_file = UploadFile(
                tenant_id=WORKSPACE_ID,
                storage_type=StorageType.LOCAL,
                key=FILE_KEY,
                name="Refunds policy.pdf",
                size=len(FILE_BYTES),
                extension="pdf",
                mime_type="application/pdf",
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=seed.file_owner_account_id,
                created_at=datetime(2026, 8, 10),
                used=False,
            )
            upload_file.id = UPLOAD_FILE_ID
            session.add(upload_file)
        staged = KnowledgeFSStagedUpload(
            tenant_id=WORKSPACE_ID,
            account_id=seed.owner_account_id,
            upload_file_id=UPLOAD_FILE_ID,
            file_name="Refunds policy.pdf",
            content_type="application/pdf",
            size_bytes=len(FILE_BYTES),
            checksum_sha256_base64=CHECKSUM,
            expires_at=now - timedelta(hours=1) if seed.expired else now + timedelta(hours=1),
            status=seed.status,
            control_space_id=seed.control_space_id,
            knowledge_space_id=seed.knowledge_space_id,
            upload_session_id=seed.upload_session_id,
            document_asset_id="asset-0" if seed.claimed else None,
            compilation_job_id="job-0" if seed.claimed else None,
            claimed_at=now if seed.claimed else None,
        )
        staged.id = STAGED_ID
        session.add(staged)
    if seed.file and seed.file_stored:
        storage.save(FILE_KEY, FILE_BYTES)


def _reset(world: UploadsWorld, case: UploadCase) -> None:
    with world.session_maker.begin() as session:
        for model in (KnowledgeFSStagedUpload, UploadFile, KnowledgeFSControlSpace):
            session.execute(sa.delete(model))
    world.storage.files = {}
    world.storage.error = None
    world.storage.reads.clear()
    world.files.calls.clear()
    world.files.error = case.file_error() if case.file_error else None
    world.scans.calls.clear()
    world.scans.outcome = case.scan or ALLOWED
    world.limit_requests.clear()
    world.issuer.calls.clear()
    world.issuer.traces.clear()
    world.issuer.error = case.issuer_error() if case.issuer_error else None
    world.issuer.error_at = case.issuer_error_at
    world.issuer.expires_at = case.capability_expires_at
    world.remote.requests.clear()
    world.remote.error = case.remote_error() if case.remote_error else None
    world.remote.error_at = case.remote_error_at
    world.remote.reply = None
    world.remote.replies = list(case.replies)
    world.state.update(enabled=case.enabled, rate_limited=case.rate_limited, file_limit_mb=case.file_limit_mb)
    if case.staged is not None:
        _seed(world.session_maker, world.storage, case.staged)


def _staged_rows(session_maker: sessionmaker[Session]) -> list[dict[str, object]]:
    now = naive_utc_now()
    with session_maker() as session:
        rows = session.scalars(sa.select(KnowledgeFSStagedUpload).order_by(KnowledgeFSStagedUpload.id)).all()
        return [
            {
                "id": row.id if row.id == STAGED_ID else "<new>",
                "tenant_id": row.tenant_id,
                "account_id": row.account_id,
                "upload_file_id": row.upload_file_id,
                "file_name": row.file_name,
                "content_type": row.content_type,
                "size_bytes": row.size_bytes,
                "checksum_sha256_base64": row.checksum_sha256_base64,
                "status": str(row.status),
                "control_space_id": row.control_space_id,
                "knowledge_space_id": row.knowledge_space_id,
                "upload_session_id": row.upload_session_id,
                "document_asset_id": row.document_asset_id,
                "compilation_job_id": row.compilation_job_id,
                "claimed": row.claimed_at is not None,
                "last_error_code": row.last_error_code,
                "row_version": row.row_version,
                "expires_in": "future" if row.expires_at > now else "past",
                "expires_about_a_day_ahead": abs((row.expires_at - now - timedelta(hours=24)).total_seconds()) < 300,
            }
            for row in rows
        ]


def _upload_file_rows(session_maker: sessionmaker[Session]) -> list[dict[str, object]]:
    with session_maker() as session:
        rows = session.scalars(sa.select(UploadFile).order_by(UploadFile.id)).all()
        return [
            {
                "id": row.id,
                "key": row.key,
                "used": row.used,
                "used_by": row.used_by,
                "used_at_set": row.used_at is not None,
            }
            for row in rows
        ]


def run_upload_case(client: FlaskClient, world: UploadsWorld, case: UploadCase) -> dict[str, object]:
    """Send the case and return everything observable about how the route behaved."""
    _reset(world, case)
    headers = dict(case.headers)
    if case.files or case.form:
        data: dict[str, object] = {
            part.name: (io.BytesIO(part.body), part.filename, part.content_type) for part in case.files
        }
        if len({part.name for part in case.files}) != len(case.files):
            data = {"file": [(io.BytesIO(part.body), part.filename, part.content_type) for part in case.files]}
        data.update(dict(case.form))
        response = client.open(
            case.path, method=case.method, data=data, content_type="multipart/form-data", headers=headers
        )
    elif case.raw_body is not None:
        response = client.open(
            case.path,
            method=case.method,
            data=case.raw_body,
            content_type=case.raw_content_type or "application/octet-stream",
            headers=headers,
        )
    elif case.method in {"GET", "DELETE"} and case.body is None:
        response = client.open(case.path, method=case.method, headers=headers)
    else:
        response = client.open(case.path, method=case.method, json=case.body, headers=headers)
    body = response.get_json(silent=True)
    if response.status_code == 201 and isinstance(body, dict) and "id" in body:
        body = {**body, "id": "<new>", "expires_at": "<a day ahead>" if body.get("expires_at") else None}
    return {
        "status": response.status_code,
        "body": body,
        "issued": list(world.issuer.calls),
        "issued_traces": list(world.issuer.traces),
        "forwarded": list(world.remote.requests),
        "file_size_limit_lookups": list(world.limit_requests),
        "file_uploads": list(world.files.calls),
        "scans": list(world.scans.calls),
        "staged_uploads": _staged_rows(world.session_maker),
        "upload_files": _upload_file_rows(world.session_maker),
        "stored": {key: sha256(value).hexdigest() for key, value in sorted(world.storage.files.items())},
    }


# ---------------------------------------------------------------------------------------------
# The cases.


def _pdf(name: str = "Refunds policy.pdf", body: bytes = FILE_BYTES, content_type: str = "application/pdf") -> FilePart:
    return FilePart("file", name, content_type, body)


def _stage(*files: FilePart) -> UploadCase:
    return UploadCase("POST", UPLOADS, files=files)


def _abort(seed: StagedSeed | None, path: str = f"{UPLOADS}/{STAGED_ID}") -> UploadCase:
    return UploadCase("DELETE", path, staged=seed)


def _claim(seed: StagedSeed | None, *replies: JsonValue, body: JsonValue = None) -> UploadCase:
    return UploadCase(
        "POST", DOCUMENTS, {"upload_id": STAGED_ID} if body is None else body, replies=replies, staged=seed
    )


def _multipart(*replies: JsonValue, files: tuple[FilePart, ...] = ()) -> UploadCase:
    return UploadCase("POST", DOCUMENTS, files=files or (_pdf(),), replies=replies)


def _send(path: str, body: JsonValue, *replies: JsonValue) -> UploadCase:
    return UploadCase("POST", path, body, replies=replies)


CLAIM_FLOW: tuple[JsonValue, ...] = (CREATED_SESSION, {"session": COMPLETED_SESSION})
CLAIMING = StagedSeed(status=KnowledgeFSStagedUploadStatus.CLAIMING, control_space_id=SPACE)
PREPARED = StagedSeed(
    status=KnowledgeFSStagedUploadStatus.FAILED,
    control_space_id=SPACE,
    knowledge_space_id=KNOWLEDGE_SPACE_ID,
    upload_session_id="session-1",
)
CLAIMED = StagedSeed(
    status=KnowledgeFSStagedUploadStatus.CLAIMED,
    control_space_id=SPACE,
    knowledge_space_id=KNOWLEDGE_SPACE_ID,
    upload_session_id="session-0",
    claimed=True,
)
BLOCKED = ScanOutcome(
    allowed=False,
    status="infected",
    code=ScanErrorCode.MALWARE_DETECTED,
    file_name="Refunds policy.pdf",
    provider_name="ClamAV",
    provider_type="clamav",
    threats=("Eicar-Test-Signature",),
)
SCAN_UNKNOWN = ScanOutcome(allowed=False, status="error", file_name="Refunds policy.pdf")
PENDING = ScanOutcome(allowed=False, status="pending", code=ScanErrorCode.PENDING, file_name="Refunds policy.pdf")


STAGE: dict[str, UploadCase] = {
    "stage/pdf": _stage(_pdf()),
    "stage/declared_type_ignored": _stage(_pdf(content_type="text/plain")),
    "stage/upper_extension": _stage(_pdf(name="  NOTES.MD ")),
    "stage/every_extension_txt": _stage(_pdf(name="a.b.txt")),
    "stage/no_content_type": _stage(_pdf(content_type="")),
    "stage/disabled": replace(_stage(_pdf()), enabled=False),
    "stage/rate_limited": replace(_stage(_pdf()), rate_limited=True),
    "stage/unsupported_extension": _stage(_pdf(name="tool.exe")),
    "stage/no_extension": _stage(_pdf(name="README")),
    "stage/trailing_dot": _stage(_pdf(name="report.")),
    "stage/empty_body": _stage(_pdf(body=b"")),
    "stage/no_file": replace(_stage(), form=(("name", "x"),)),
    "stage/other_field": UploadCase("POST", UPLOADS, files=(FilePart("upload", "a.pdf", "application/pdf", b"x"),)),
    "stage/two_files": _stage(_pdf(), _pdf(name="b.pdf")),
    "stage/extra_form_field": replace(_stage(_pdf()), form=(("note", "x"),)),
    "stage/no_filename": _stage(_pdf(name="")),
    "stage/json_body": UploadCase("POST", UPLOADS, {"file": "x"}),
    "stage/over_limit": replace(_stage(_pdf(body=b"x" * (1024 * 1024 + 1))), file_limit_mb=1),
    "stage/at_limit": replace(_stage(_pdf(name="a.txt", body=b"x" * (1024 * 1024))), file_limit_mb=1),
    "stage/zero_limit": replace(_stage(_pdf()), file_limit_mb=0),
    "stage/negative_limit": replace(_stage(_pdf()), file_limit_mb=-1),
    "stage/file_too_large": replace(_stage(_pdf()), file_error=lambda: FileTooLargeError("too large")),
    "stage/file_unsupported": replace(_stage(_pdf()), file_error=lambda: UnsupportedFileTypeError()),
    "stage/file_blocked": replace(_stage(_pdf()), file_error=lambda: BlockedFileExtensionError("blocked")),
    "stage/file_value_error": replace(_stage(_pdf()), file_error=lambda: ValueError("bad")),
    "stage/file_missing": replace(_stage(_pdf()), file_error=lambda: FileNotFoundError("gone")),
    "stage/file_storage_down": replace(_stage(_pdf()), file_error=lambda: OSError("storage is down")),
}

STAGED_ABORT: dict[str, UploadCase] = {
    "abort/uploaded": _abort(StagedSeed()),
    "abort/failed": _abort(StagedSeed(status=KnowledgeFSStagedUploadStatus.FAILED)),
    "abort/aborted": _abort(StagedSeed(status=KnowledgeFSStagedUploadStatus.ABORTED)),
    "abort/expired": _abort(StagedSeed(status=KnowledgeFSStagedUploadStatus.EXPIRED, expired=True)),
    "abort/elapsed_uploaded": _abort(StagedSeed(expired=True)),
    "abort/claimed": _abort(CLAIMED),
    "abort/claiming": _abort(CLAIMING),
    "abort/prepared": _abort(PREPARED),
    "abort/missing": _abort(None),
    "abort/other_owner": _abort(StagedSeed(owner_account_id="account-2")),
    "abort/file_row_missing": _abort(StagedSeed(file=False)),
    "abort/file_bytes_missing": _abort(StagedSeed(file_stored=False)),
    "abort/unknown_id": _abort(StagedSeed(), path=f"{UPLOADS}/staged-2"),
    "abort/disabled": replace(_abort(StagedSeed()), enabled=False),
}

CLAIM: dict[str, UploadCase] = {
    "claim/flow": _claim(StagedSeed(), *CLAIM_FLOW),
    "claim/flow_snake_replies": _claim(
        StagedSeed(),
        {"session": {**SESSION_SNAKE, "mode": "single", "id": "session-1"}},
        {"session": SESSION_SNAKE},
    ),
    "claim/flow_small_fallback": _claim(
        StagedSeed(), {"session": {**SESSION_REPLY, "mode": "small_fallback"}}, {"session": COMPLETED_SESSION}
    ),
    "claim/flow_failed_before": _claim(StagedSeed(status=KnowledgeFSStagedUploadStatus.FAILED), *CLAIM_FLOW),
    "claim/claiming_resumes": _claim(CLAIMING, *CLAIM_FLOW),
    "claim/claiming_other_space": _claim(replace(CLAIMING, control_space_id=OTHER_SPACE), *CLAIM_FLOW),
    "claim/prepared_completes": _claim(PREPARED, {"session": COMPLETED_SESSION}),
    "claim/claimed_replays": _claim(CLAIMED),
    "claim/claimed_other_space": _claim(replace(CLAIMED, control_space_id=OTHER_SPACE)),
    "claim/aborted": _claim(StagedSeed(status=KnowledgeFSStagedUploadStatus.ABORTED)),
    "claim/expired": _claim(StagedSeed(status=KnowledgeFSStagedUploadStatus.EXPIRED)),
    "claim/elapsed": _claim(StagedSeed(expired=True)),
    "claim/elapsed_failed": _claim(StagedSeed(status=KnowledgeFSStagedUploadStatus.FAILED, expired=True)),
    "claim/missing": _claim(None),
    "claim/other_owner": _claim(StagedSeed(owner_account_id="account-2")),
    "claim/file_row_missing": _claim(StagedSeed(file=False)),
    "claim/file_other_owner": _claim(StagedSeed(file_owner_account_id="account-2")),
    "claim/file_bytes_missing": _claim(StagedSeed(file_stored=False), *CLAIM_FLOW),
    "claim/other_space_uploaded": _claim(StagedSeed(control_space_id=OTHER_SPACE), *CLAIM_FLOW),
    "claim/inactive_space": replace(
        _claim(StagedSeed(), *CLAIM_FLOW), path=f"/console/api/knowledge-fs/spaces/{INACTIVE_SPACE}/documents"
    ),
    "claim/scan_blocked": replace(_claim(StagedSeed(), *CLAIM_FLOW), scan=BLOCKED),
    "claim/scan_without_code": replace(_claim(StagedSeed(), *CLAIM_FLOW), scan=SCAN_UNKNOWN),
    "claim/scan_pending": replace(_claim(StagedSeed(), *CLAIM_FLOW), scan=PENDING),
    "claim/multipart_session": _claim(StagedSeed(), {"session": {**SESSION_REPLY, "mode": "multipart"}}),
    "claim/completion_without_ids": _claim(StagedSeed(), CREATED_SESSION, {"session": SESSION_REPLY}),
    "claim/completion_without_job": _claim(
        StagedSeed(), CREATED_SESSION, {"session": {**COMPLETED_SESSION, "compilationJobId": ""}}
    ),
    "claim/create_reply_invalid": _claim(StagedSeed(), {"session": {"id": "session-1"}}),
    "claim/create_reply_list": _claim(StagedSeed(), []),
    "claim/complete_reply_invalid": _claim(StagedSeed(), CREATED_SESSION, {"session": None}),
    "claim/no_upload_id": _claim(StagedSeed(), body={}),
    "claim/empty_upload_id": _claim(StagedSeed(), body={"upload_id": ""}),
    "claim/long_upload_id": _claim(StagedSeed(), body={"upload_id": "x" * 256}),
    "claim/extra_field": _claim(StagedSeed(), body={"upload_id": STAGED_ID, "name": "x"}),
    "claim/camel_upload_id": _claim(StagedSeed(), body={"uploadId": STAGED_ID}),
    "claim/null_body": replace(
        _claim(StagedSeed(), *CLAIM_FLOW), body=None, raw_body=b"null", raw_content_type="application/json"
    ),
    "claim/list_body": _claim(StagedSeed(), body=[STAGED_ID]),
    "claim/disabled": replace(_claim(StagedSeed(), *CLAIM_FLOW), enabled=False),
    "claim/rate_limited": replace(_claim(StagedSeed(), *CLAIM_FLOW), rate_limited=True),
    "claim/renews_capabilities": replace(_claim(StagedSeed(), *CLAIM_FLOW), capability_expires_at=EXPIRED_CAPABILITY),
}
for _name, _error in ISSUER_ERRORS.items():
    CLAIM[f"claim/issuer_{_name}_at_create"] = replace(
        _claim(StagedSeed(), *CLAIM_FLOW), issuer_error=_error, issuer_error_at=0
    )
    CLAIM[f"claim/issuer_{_name}_at_complete"] = replace(
        _claim(StagedSeed(), *CLAIM_FLOW), issuer_error=_error, issuer_error_at=1
    )
for _name, _error in REMOTE_ERRORS.items():
    CLAIM[f"claim/remote_{_name}_at_create"] = replace(
        _claim(StagedSeed(), *CLAIM_FLOW), remote_error=_error, remote_error_at=0
    )
    CLAIM[f"claim/remote_{_name}_at_complete"] = replace(
        _claim(StagedSeed(), *CLAIM_FLOW), remote_error=_error, remote_error_at=1
    )

MULTIPART: dict[str, UploadCase] = {
    "multipart/accepted": _multipart(UPLOAD_ACCEPTED),
    "multipart/accepted_snake": _multipart(UPLOAD_ACCEPTED_SNAKE),
    "multipart/accepted_minimal": _multipart(_without(UPLOAD_ACCEPTED, "assetStatusUrl", "status")),
    "multipart/no_content_type": _multipart(UPLOAD_ACCEPTED, files=(_pdf(content_type=""),)),
    "multipart/any_extension": _multipart(UPLOAD_ACCEPTED, files=(_pdf(name="tool.exe"),)),
    "multipart/renews_capability": replace(_multipart(UPLOAD_ACCEPTED), capability_expires_at=EXPIRED_CAPABILITY),
    "multipart/scan_blocked": replace(_multipart(UPLOAD_ACCEPTED), scan=BLOCKED),
    "multipart/scan_without_code": replace(_multipart(UPLOAD_ACCEPTED), scan=SCAN_UNKNOWN),
    "multipart/empty_body": _multipart(UPLOAD_ACCEPTED, files=(_pdf(body=b""),)),
    "multipart/no_filename": _multipart(UPLOAD_ACCEPTED, files=(_pdf(name=""),)),
    "multipart/two_files": _multipart(UPLOAD_ACCEPTED, files=(_pdf(), _pdf(name="b.pdf"))),
    "multipart/other_field": _multipart(UPLOAD_ACCEPTED, files=(FilePart("upload", "a.pdf", "application/pdf", b"x"),)),
    "multipart/extra_form_field": replace(_multipart(UPLOAD_ACCEPTED), form=(("note", "x"),)),
    "multipart/form_only": replace(_multipart(UPLOAD_ACCEPTED), files=(), form=(("note", "x"),)),
    "multipart/text_body": UploadCase(
        "POST", DOCUMENTS, replies=(UPLOAD_ACCEPTED,), raw_body=b"hello", raw_content_type="text/plain"
    ),
    "multipart/disabled": replace(_multipart(UPLOAD_ACCEPTED), enabled=False),
    "multipart/rate_limited": replace(_multipart(UPLOAD_ACCEPTED), rate_limited=True),
    "multipart/reply_invalid": _multipart(_without(UPLOAD_ACCEPTED, "statusUrl")),
    "multipart/reply_stage": _multipart({**UPLOAD_ACCEPTED, "compilationJob": {"id": "job-1", "stage": "running"}}),
    "multipart/reply_status": _multipart({**UPLOAD_ACCEPTED, "status": "queued"}),
    "multipart/reply_revision_zero": _multipart({**UPLOAD_ACCEPTED, "documentRevision": 0}),
    "multipart/reply_list": _multipart([]),
}
for _name, _error in ISSUER_ERRORS.items():
    MULTIPART[f"multipart/issuer_{_name}"] = replace(_multipart(UPLOAD_ACCEPTED), issuer_error=_error)
    MULTIPART[f"multipart/issuer_{_name}_on_renewal"] = replace(
        _multipart(UPLOAD_ACCEPTED), issuer_error=_error, issuer_error_at=1, capability_expires_at=EXPIRED_CAPABILITY
    )
    MULTIPART[f"multipart/issuer_{_name}_on_second_renewal"] = replace(
        _multipart(UPLOAD_ACCEPTED), issuer_error=_error, issuer_error_at=2, capability_expires_at=EXPIRED_CAPABILITY
    )
for _name, _error in REMOTE_ERRORS.items():
    MULTIPART[f"multipart/remote_{_name}"] = replace(_multipart(UPLOAD_ACCEPTED), remote_error=_error)

SESSIONS_CASES: dict[str, UploadCase] = {
    "session_create/created": replace(_send(SESSIONS, CREATE_SESSION_BODY, CREATED_SESSION), headers=IDEMPOTENCY),
    "session_create/snake_body": replace(
        _send(
            SESSIONS,
            {
                "checksum_sha256_base64": CHECKSUM,
                "content_type": "text/plain",
                "expected_size_bytes": 1,
                "file_name": "a",
            },
            {"session": SESSION_SNAKE},
        ),
        headers=IDEMPOTENCY,
    ),
    "session_create/without_upload": replace(
        _send(SESSIONS, CREATE_SESSION_BODY, {"session": SESSION_REPLY}), headers=IDEMPOTENCY
    ),
    "session_create/upload_null": replace(
        _send(SESSIONS, CREATE_SESSION_BODY, {"session": SESSION_REPLY, "upload": None}), headers=IDEMPOTENCY
    ),
    "session_create/no_idempotency_key": _send(SESSIONS, CREATE_SESSION_BODY, CREATED_SESSION),
    "session_create/short_idempotency_key": replace(
        _send(SESSIONS, CREATE_SESSION_BODY, CREATED_SESSION), headers=(("Idempotency-Key", "short"),)
    ),
    "session_create/idempotency_key_space": replace(
        _send(SESSIONS, CREATE_SESSION_BODY, CREATED_SESSION), headers=(("Idempotency-Key", "key with space "),)
    ),
    "session_create/no_body_no_key": _send(SESSIONS, None, CREATED_SESSION),
    "session_create/missing_field": replace(
        _send(SESSIONS, _without(CREATE_SESSION_BODY, "fileName"), CREATED_SESSION), headers=IDEMPOTENCY
    ),
    "session_create/extra_field": replace(
        _send(SESSIONS, {**CREATE_SESSION_BODY, "idempotencyKey": "x" * 8}, CREATED_SESSION), headers=IDEMPOTENCY
    ),
    "session_create/zero_size": replace(
        _send(SESSIONS, {**CREATE_SESSION_BODY, "expectedSizeBytes": 0}, CREATED_SESSION), headers=IDEMPOTENCY
    ),
    "session_create/long_name": replace(
        _send(SESSIONS, {**CREATE_SESSION_BODY, "fileName": "n" * 513}, CREATED_SESSION), headers=IDEMPOTENCY
    ),
    "session_create/disabled": replace(
        _send(SESSIONS, CREATE_SESSION_BODY, CREATED_SESSION), headers=IDEMPOTENCY, enabled=False
    ),
    "session_create/rate_limited": replace(
        _send(SESSIONS, CREATE_SESSION_BODY, CREATED_SESSION), headers=IDEMPOTENCY, rate_limited=True
    ),
    "session_create/reply_mode": replace(
        _send(SESSIONS, CREATE_SESSION_BODY, {"session": {**SESSION_REPLY, "mode": "stream"}}), headers=IDEMPOTENCY
    ),
    "session_create/reply_method": replace(
        _send(SESSIONS, CREATE_SESSION_BODY, {"session": SESSION_REPLY, "upload": {**PRESIGNED, "method": "POST"}}),
        headers=IDEMPOTENCY,
    ),
    "presign/created": _send(PRESIGN, PRESIGN_BODY, PRESIGNED),
    "presign/snake_reply": _send(PRESIGN, PRESIGN_BODY, {**PRESIGNED, "expiresAt": None, "expires_at": 5}),
    "presign/snake_body": _send(PRESIGN, {"checksum_sha256_base64": CHECKSUM, "content_length": 1}, PRESIGNED),
    "presign/zero_length": _send(PRESIGN, {**PRESIGN_BODY, "contentLength": 0}, PRESIGNED),
    "presign/extra_field": _send(PRESIGN, {**PRESIGN_BODY, "partNumber": 3}, PRESIGNED),
    "presign/part_zero": _send(f"{SESSION}/parts/0/presign", PRESIGN_BODY, PRESIGNED),
    "presign/part_text": _send(f"{SESSION}/parts/x/presign", PRESIGN_BODY, PRESIGNED),
    "presign/session_id_percent": _send(f"{SESSIONS}/a%25b/parts/1/presign", PRESIGN_BODY, PRESIGNED),
    "presign/reply_headers_numbers": _send(PRESIGN, PRESIGN_BODY, {**PRESIGNED, "headers": {"a": 1}}),
    "presign/reply_empty_url": _send(PRESIGN, PRESIGN_BODY, {**PRESIGNED, "url": ""}),
    "complete/parts": _send(COMPLETE, COMPLETE_BODY, {"session": COMPLETED_SESSION}),
    "complete/empty_body": _send(COMPLETE, {}, {"session": COMPLETED_SESSION}),
    "complete/parts_null": _send(COMPLETE, {"parts": None}, {"session": COMPLETED_SESSION}),
    "complete/parts_empty": _send(COMPLETE, {"parts": []}, {"session": SESSION_SNAKE}),
    "complete/no_body": _send(COMPLETE, None, {"session": COMPLETED_SESSION}),
    "complete/snake_part": _send(
        COMPLETE,
        {"parts": [{"etag": "e", "part_number": 2, "checksum_sha256_base64": None}]},
        {"session": SESSION_REPLY},
    ),
    "complete/part_number_high": _send(
        COMPLETE, {"parts": [{"etag": "e", "partNumber": 10_001}]}, {"session": SESSION_REPLY}
    ),
    "complete/part_without_etag": _send(COMPLETE, {"parts": [{"partNumber": 1}]}, {"session": SESSION_REPLY}),
    "complete/extra_field": _send(COMPLETE, {"parts": [], "x": 1}, {"session": SESSION_REPLY}),
    "complete/reply_status": _send(COMPLETE, {}, {"session": {**SESSION_REPLY, "status": "done"}}),
    "complete/reply_without_session": _send(COMPLETE, {}, {}),
    "complete/disabled": replace(_send(COMPLETE, {}, {"session": SESSION_REPLY}), enabled=False),
    "abort_session/aborted": _send(SESSION_ABORT, {}, {"session": {**SESSION_REPLY, "status": "aborted"}}),
    "abort_session/no_body": _send(SESSION_ABORT, None, {"session": SESSION_REPLY}),
    "abort_session/extra_field": _send(SESSION_ABORT, {"reason": "x"}, {"session": SESSION_REPLY}),
    "abort_session/rate_limited": replace(_send(SESSION_ABORT, {}, {"session": SESSION_REPLY}), rate_limited=True),
    "abort_session/reply_invalid": _send(SESSION_ABORT, {}, {"session": {**SESSION_REPLY, "expectedSizeBytes": 0}}),
    "small_file/uploaded": replace(_send(SMALL_FILE, None, {"session": COMPLETED_SESSION}), files=(_pdf(),)),
    "small_file/renews_capability": replace(
        _send(SMALL_FILE, None, {"session": COMPLETED_SESSION}),
        files=(_pdf(),),
        capability_expires_at=EXPIRED_CAPABILITY,
    ),
    "small_file/empty": replace(_send(SMALL_FILE, None, {"session": SESSION_REPLY}), files=(_pdf(body=b""),)),
    "small_file/no_filename": replace(_send(SMALL_FILE, None, {"session": SESSION_REPLY}), files=(_pdf(name=""),)),
    "small_file/two_files": replace(
        _send(SMALL_FILE, None, {"session": SESSION_REPLY}), files=(_pdf(), _pdf(name="b.pdf"))
    ),
    "small_file/extra_form_field": replace(
        _send(SMALL_FILE, None, {"session": SESSION_REPLY}), files=(_pdf(),), form=(("note", "x"),)
    ),
    "small_file/json_body": _send(SMALL_FILE, {"file": "x"}, {"session": SESSION_REPLY}),
    "small_file/disabled": replace(_send(SMALL_FILE, None, {"session": SESSION_REPLY}), files=(_pdf(),), enabled=False),
    "small_file/rate_limited": replace(
        _send(SMALL_FILE, None, {"session": SESSION_REPLY}), files=(_pdf(),), rate_limited=True
    ),
    "small_file/reply_invalid": replace(_send(SMALL_FILE, None, {"session": {}}), files=(_pdf(),)),
    "small_file/session_id_space": replace(
        _send(f"{SESSIONS}/%20session/small-file", None, {"session": SESSION_REPLY}), files=(_pdf(),)
    ),
}
_SESSION_ROUTES: dict[str, UploadCase] = {
    "session_create": replace(_send(SESSIONS, CREATE_SESSION_BODY, CREATED_SESSION), headers=IDEMPOTENCY),
    "presign": _send(PRESIGN, PRESIGN_BODY, PRESIGNED),
    "complete": _send(COMPLETE, COMPLETE_BODY, {"session": COMPLETED_SESSION}),
    "abort_session": _send(SESSION_ABORT, {}, {"session": SESSION_REPLY}),
    "small_file": replace(_send(SMALL_FILE, None, {"session": COMPLETED_SESSION}), files=(_pdf(),)),
}
for _route, _case in _SESSION_ROUTES.items():
    for _name, _error in ISSUER_ERRORS.items():
        SESSIONS_CASES[f"{_route}/issuer_{_name}"] = replace(_case, issuer_error=_error)
    for _name, _error in REMOTE_ERRORS.items():
        SESSIONS_CASES[f"{_route}/remote_{_name}"] = replace(_case, remote_error=_error)
for _name, _error in ISSUER_ERRORS.items():
    SESSIONS_CASES[f"small_file/issuer_{_name}_on_renewal"] = replace(
        _SESSION_ROUTES["small_file"], issuer_error=_error, issuer_error_at=1, capability_expires_at=EXPIRED_CAPABILITY
    )

CASES: dict[str, UploadCase] = {**STAGE, **STAGED_ABORT, **CLAIM, **MULTIPART, **SESSIONS_CASES}
