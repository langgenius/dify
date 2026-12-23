"""Uploads adapters: the bodies sent to KnowledgeFS, the replies read, and Dify's file, scan and object stores."""

from dataclasses import dataclass, field
from datetime import datetime

import pytest
from pydantic import JsonValue

from enums.creator import CreatorUserRole
from services.entities.upload_file import FileUploadActor, UploadFileRecord
from services.errors.file import BlockedFileExtensionError, FileTooLargeError, UnsupportedFileTypeError
from services.file_scan import ScanErrorCode, ScanOutcome, ScanScope
from services.file_scan.entities import SCOPE_KNOWLEDGE_FS_SPACE
from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.operation_specs import KNOWLEDGE_FS_OPERATION_SPECS
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.product_remote import (
    KnowledgeFSRemoteBinaryRequest,
    KnowledgeFSRemoteMultipartFile,
    KnowledgeFSRemoteMultipartRequest,
)
from services.knowledge_fs.remote_calls import KnowledgeFSFileRemoteCalls, KnowledgeFSRemoteCalls
from services.knowledge_fs.uploads.adapters import (
    AdoptingKnowledgeObjectStore,
    FeatureServiceUploadSizeLimits,
    FileScanUploadScanner,
    FileServiceStagedFileStore,
    RemoteUploadsGateway,
)
from services.knowledge_fs.uploads.contracts import (
    KnowledgeFSUploadSessionMode,
    KnowledgeFSUploadSessionStatus,
    NewUploadSession,
    ScanVerdict,
    StoredFile,
    UploadedDocumentFile,
    UploadedPart,
)
from services.knowledge_fs.uploads.errors import (
    KnowledgeFSStagedUploadInvalidError,
    KnowledgeFSStagedUploadTooLargeError,
    UploadSessionRequestInvalidError,
)
from tests.helpers.unit.knowledge_fs_console import RecordingRemote, RecordingStorage
from tests.helpers.unit.knowledge_fs_space_access import space_grant

SESSION_REPLY: dict[str, JsonValue] = {
    "id": "session-1",
    "mode": "small_fallback",
    "status": "ready",
    "expectedSizeBytes": 7,
    "expiresAt": 2_000_000_000,
}
UPLOAD = NewUploadSession(
    checksum_sha256_base64="checksum", content_type="application/pdf", expected_size_bytes=7, file_name="guide.pdf"
)


@dataclass
class _FileRemote:
    reply: JsonValue = None
    requests: list[KnowledgeFSRemoteMultipartRequest | KnowledgeFSRemoteBinaryRequest] = field(default_factory=list)

    def execute_multipart(self, request: KnowledgeFSRemoteMultipartRequest) -> JsonValue:
        self.requests.append(request)
        return self.reply

    def execute_binary(self, request: KnowledgeFSRemoteBinaryRequest) -> JsonValue:
        self.requests.append(request)
        return self.reply


def _gateway(reply: JsonValue = None) -> tuple[RemoteUploadsGateway, RecordingRemote, _FileRemote]:
    remote = RecordingRemote(reply=reply)
    files = _FileRemote(reply=reply)
    gateway = RemoteUploadsGateway(
        remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote),
        files=KnowledgeFSFileRemoteCalls(load_remote=lambda: files),
    )
    return gateway, remote, files


# KnowledgeFS


def test_opening_a_session_sends_the_file_and_key_in_the_order_knowledgefs_received_them() -> None:
    gateway, remote, _ = _gateway({"session": SESSION_REPLY})

    created = gateway.create_upload_session(
        grant=space_grant(KnowledgeFSOperation.CREATE_UPLOAD_SESSION), upload=UPLOAD, idempotency_key="key-12345"
    )

    payload = remote.requests[0]["payload"]
    assert isinstance(payload, dict)
    assert list(payload.items()) == [
        ("checksumSha256Base64", "checksum"),
        ("contentType", "application/pdf"),
        ("expectedSizeBytes", 7),
        ("fileName", "guide.pdf"),
        ("idempotencyKey", "key-12345"),
    ]
    assert created.upload is None
    assert (created.session.mode, created.session.status) == (
        KnowledgeFSUploadSessionMode.SMALL_FALLBACK,
        KnowledgeFSUploadSessionStatus.READY,
    )


@pytest.mark.parametrize("idempotency_key", ["short", "k" * 256])
def test_a_file_that_cannot_be_described_is_refused_before_sending(idempotency_key: str) -> None:
    gateway, remote, _ = _gateway()

    with pytest.raises(UploadSessionRequestInvalidError):
        gateway.create_upload_session(
            grant=space_grant(KnowledgeFSOperation.CREATE_UPLOAD_SESSION),
            upload=UPLOAD,
            idempotency_key=idempotency_key,
        )

    assert remote.requests == []


def test_a_reply_in_both_spellings_reads_the_snake_case_one() -> None:
    gateway, _, _ = _gateway(
        {"session": {**SESSION_REPLY, "expected_size_bytes": 9, "document_asset_id": "a", "documentAssetId": "b"}}
    )

    change = gateway.abort_upload_session(
        grant=space_grant(KnowledgeFSOperation.ABORT_UPLOAD_SESSION), upload_session_id="session-1"
    )

    assert (change.session.expected_size_bytes, change.session.document_asset_id) == (9, "a")


@pytest.mark.parametrize(
    "reply",
    [
        None,
        {},
        {"session": {**SESSION_REPLY, "mode": "stream"}},
        {"session": {**SESSION_REPLY, "expectedSizeBytes": 0}},
    ],
)
def test_an_unreadable_reply_is_a_remote_reply_error(reply: JsonValue) -> None:
    gateway, _, _ = _gateway(reply)

    with pytest.raises(KnowledgeFSRemoteReplyInvalidError):
        gateway.abort_upload_session(
            grant=space_grant(KnowledgeFSOperation.ABORT_UPLOAD_SESSION), upload_session_id="session-1"
        )


def test_presign_binds_the_part_and_names_the_space_last() -> None:
    gateway, remote, _ = _gateway({"expiresAt": 1, "headers": {"x": "y"}, "method": "PUT", "url": "https://o/p"})

    presigned = gateway.presign_upload_session_part(
        grant=space_grant(KnowledgeFSOperation.PRESIGN_UPLOAD_SESSION_PART),
        upload_session_id="session-1",
        part_number=3,
        checksum_sha256_base64="c",
        size=5,
    )

    assert remote.requests[0]["path"] == "/upload-sessions/session-1/parts/3/presign"
    payload = remote.requests[0]["payload"]
    assert isinstance(payload, dict)
    assert list(payload.items()) == [("checksumSha256Base64", "c"), ("contentLength", 5), ("knowledgeSpaceId", "ks-1")]
    assert (presigned.url, dict(presigned.headers), presigned.method) == ("https://o/p", {"x": "y"}, "PUT")


@pytest.mark.parametrize(
    ("parts", "payload"),
    [
        (None, {"knowledgeSpaceId": "ks-1"}),
        (
            (
                UploadedPart(etag="e1", part_number=1, checksum_sha256_base64="c1"),
                UploadedPart(etag="e2", part_number=2, checksum_sha256_base64=None),
            ),
            {
                "parts": [
                    {"checksumSha256Base64": "c1", "etag": "e1", "partNumber": 1},
                    {"etag": "e2", "partNumber": 2},
                ],
                "knowledgeSpaceId": "ks-1",
            },
        ),
    ],
)
def test_completion_lists_parts_only_for_a_multipart_upload(
    parts: tuple[UploadedPart, ...] | None, payload: dict[str, JsonValue]
) -> None:
    gateway, remote, _ = _gateway({"session": SESSION_REPLY})

    gateway.complete_upload_session(
        grant=space_grant(KnowledgeFSOperation.COMPLETE_UPLOAD_SESSION), upload_session_id="session-1", parts=parts
    )

    sent = remote.requests[0]["payload"]
    assert isinstance(sent, dict)
    assert list(sent.items()) == list(payload.items())
    first_part = sent.get("parts")
    if isinstance(first_part, list) and isinstance(first_part[0], dict):
        assert list(first_part[0]) == ["checksumSha256Base64", "etag", "partNumber"]


def test_small_file_sends_the_bytes_to_the_session() -> None:
    gateway, _, files = _gateway({"session": SESSION_REPLY})

    change = gateway.upload_small_file(
        grant=space_grant(KnowledgeFSOperation.UPLOAD_SMALL_FILE), upload_session_id="session-1", body=b"bytes"
    )

    assert change.session.id == "session-1"
    request = files.requests[0]
    assert isinstance(request, KnowledgeFSRemoteBinaryRequest)
    assert (request.path, request.body, request.query) == (
        "/upload-sessions/session-1/small-file",
        b"bytes",
        (("knowledgeSpaceId", "ks-1"),),
    )


def test_create_document_sends_the_file_and_reads_the_accepted_upload() -> None:
    reply: dict[str, JsonValue] = {
        "asset": {
            "id": "asset-1",
            "knowledgeSpaceId": "ks-1",
            "filename": "guide.pdf",
            "metadata": {},
            "mimeType": "application/pdf",
            "objectKey": "objects/guide.pdf",
            "parserStatus": "pending",
            "sha256": "digest",
            "sizeBytes": 7,
            "version": 1,
            "createdAt": "2026-08-10T12:00:00Z",
        },
        "compilationJob": {"id": "job-1", "stage": "queued"},
        "documentRevision": 1,
        "logicalDocument": {"id": "logical-1", "revision": 1},
        "logicalDocumentId": "logical-1",
        "status": "accepted",
        "statusUrl": "/status",
    }
    gateway, _, files = _gateway(reply)

    accepted = gateway.create_document(
        grant=space_grant(KnowledgeFSOperation.CREATE_DOCUMENT),
        file=UploadedDocumentFile("guide.pdf", "application/pdf", b"pdf"),
    )

    request = files.requests[0]
    assert isinstance(request, KnowledgeFSRemoteMultipartRequest)
    assert request.file == KnowledgeFSRemoteMultipartFile(
        filename="guide.pdf", content_type="application/pdf", body=b"pdf"
    )
    assert (accepted.asset.id, accepted.compilation_job.id, accepted.logical_document.id) == (
        "asset-1",
        "job-1",
        "logical-1",
    )
    assert (accepted.asset_status_url, accepted.asset.source_id) == (None, None)


@pytest.mark.parametrize("operation", [KnowledgeFSOperation.CREATE_DOCUMENT, KnowledgeFSOperation.UPLOAD_SMALL_FILE])
def test_the_body_limit_is_the_operations_own(operation: KnowledgeFSOperation) -> None:
    gateway, _, _ = _gateway()

    assert gateway.max_body_bytes(operation) == KNOWLEDGE_FS_OPERATION_SPECS[operation].max_request_bytes


# Dify's file store


@dataclass
class _FileCreator:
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
                "actor": actor,
                "tenant_id": tenant_id,
                "filename": filename,
                "mimetype": mimetype,
                "allowed_extensions": allowed_extensions,
                "source_url": source_url,
                "default_file_size_limit": default_file_size_limit,
            }
        )
        if self.error is not None:
            raise self.error
        return UploadFileRecord(
            id="file-1",
            tenant_id=tenant_id,
            storage_type="local",
            key="upload_files/ws-1/file-1.pdf",
            name=filename,
            size=len(content),
            extension="pdf",
            mime_type=None,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=actor.id,
            created_at=datetime(2026, 8, 10),
            hash=None,
            source_url=source_url,
        )


def _store(files: _FileCreator) -> StoredFile:
    return FileServiceStagedFileStore(files=files).store(
        workspace_id="ws-1",
        account_id="account-1",
        file_name="guide.pdf",
        content_type="application/pdf",
        body=b"pdf",
        size_limit_mb=15,
    )


def test_the_file_store_stores_for_the_account_within_the_limit() -> None:
    files = _FileCreator()

    stored = _store(files)

    assert stored == StoredFile(
        id="file-1", name="guide.pdf", key="upload_files/ws-1/file-1.pdf", mime_type=None, size=3
    )
    assert files.calls == [
        {
            "actor": FileUploadActor(id="account-1", creator_role=CreatorUserRole.ACCOUNT),
            "tenant_id": "ws-1",
            "filename": "guide.pdf",
            "mimetype": "application/pdf",
            "allowed_extensions": None,
            "source_url": "",
            "default_file_size_limit": 15,
        }
    ]


@pytest.mark.parametrize(
    ("error", "raised"),
    [
        (FileTooLargeError("big"), KnowledgeFSStagedUploadTooLargeError),
        (BlockedFileExtensionError("blocked"), KnowledgeFSStagedUploadInvalidError),
        (UnsupportedFileTypeError(), KnowledgeFSStagedUploadInvalidError),
        (ValueError("bad name"), KnowledgeFSStagedUploadInvalidError),
        (FileNotFoundError("gone"), KnowledgeFSStagedUploadInvalidError),
    ],
)
def test_the_file_store_names_what_it_refused(error: Exception, raised: type[Exception]) -> None:
    with pytest.raises(raised) as caught:
        _store(_FileCreator(error=error))

    assert caught.value.__cause__ is error


def test_a_storage_failure_passes_through() -> None:
    with pytest.raises(OSError, match="disk"):
        _store(_FileCreator(error=OSError("disk")))


# Malware scan


@dataclass
class _Scans:
    outcome: ScanOutcome
    calls: list[dict[str, object]] = field(default_factory=list)

    def scan_upload_file(
        self, *, tenant_id: str, upload_file_id: str, scope: ScanScope, wait_for_result: bool = True
    ) -> ScanOutcome:
        self.calls.append(
            {"tenant_id": tenant_id, "upload_file_id": upload_file_id, "scope": scope, "wait": wait_for_result}
        )
        return self.outcome

    def scan_content(
        self, *, tenant_id: str, scope: ScanScope, file_name: str, mime_type: str, content: bytes
    ) -> ScanOutcome:
        self.calls.append(
            {"tenant_id": tenant_id, "scope": scope, "file_name": file_name, "mime_type": mime_type, "body": content}
        )
        return self.outcome


def test_a_stored_file_is_scanned_once_in_the_space_scope() -> None:
    scans = _Scans(ScanOutcome(allowed=True, status="clean"))

    verdict = FileScanUploadScanner(load_scans=lambda: scans).scan_stored_file(
        workspace_id="ws-1", control_space_id="space-1", upload_file_id="file-1"
    )

    assert verdict.allowed
    assert verdict.error_code is None
    assert scans.calls == [
        {
            "tenant_id": "ws-1",
            "upload_file_id": "file-1",
            "scope": ScanScope(SCOPE_KNOWLEDGE_FS_SPACE, "space-1"),
            "wait": False,
        }
    ]


def test_a_refused_scan_keeps_its_code_message_and_details() -> None:
    outcome = ScanOutcome(allowed=False, status="infected", code=ScanErrorCode.MALWARE_DETECTED, file_name="a.pdf")
    scans = _Scans(outcome)

    verdict = FileScanUploadScanner(load_scans=lambda: scans).scan_content(
        workspace_id="ws-1", control_space_id="space-1", file_name="a.pdf", content_type="application/pdf", body=b"x"
    )

    assert verdict == ScanVerdict(
        allowed=False, error_code="file_scan_malware_detected", message=outcome.describe(), details=outcome.to_error()
    )
    assert scans.calls[0]["mime_type"] == "application/pdf"


# Object storage and limits


def test_adopting_points_the_session_source_at_the_stored_file() -> None:
    backend = RecordingStorage(files={"upload_files/ws-1/file-1.pdf": b"pdf"})
    object_storage = KnowledgeFSObjectStorageService(backend=backend)

    AdoptingKnowledgeObjectStore(object_storage=object_storage).adopt(
        workspace_id="ws-1",
        knowledge_space_id="ks-1",
        upload_session_id="session-1",
        source_key="upload_files/ws-1/file-1.pdf",
        size_bytes=3,
        checksum_sha256_base64="ZGlnZXN0ZGlnZXN0ZGlnZXN0ZGlnZXN0ZGlnZXN0ZGk=",
        content_type="application/pdf",
    )

    adopted = object_storage.head_object(key="namespaces/ws-1/spaces/ks-1/uploads/session-1/source")
    assert adopted is not None
    assert (adopted.size_bytes, adopted.content_type) == (3, "application/pdf")
    assert dict(adopted.metadata) == {
        "checksum_sha256_base64": "ZGlnZXN0ZGlnZXN0ZGlnZXN0ZGlnZXN0ZGlnZXN0ZGk=",
        "knowledge_space_id": "ks-1",
        "tenant_id": "ws-1",
        "upload_session_id": "session-1",
    }


def test_size_limits_come_from_the_workspace_features() -> None:
    asked: list[str] = []

    def limit(workspace_id: str) -> int:
        asked.append(workspace_id)
        return 42

    assert FeatureServiceUploadSizeLimits(knowledge_file_size_limit=limit).knowledge_file_size_limit_mb("ws-1") == 42
    assert asked == ["ws-1"]


def test_an_unreadable_session_reply_keeps_the_validation_text_upgrades_record() -> None:
    gateway, _, _ = _gateway("x")

    with pytest.raises(KnowledgeFSRemoteReplyInvalidError) as created:
        gateway.create_upload_session(
            grant=space_grant(KnowledgeFSOperation.CREATE_UPLOAD_SESSION), upload=UPLOAD, idempotency_key="key-12345"
        )
    with pytest.raises(KnowledgeFSRemoteReplyInvalidError) as completed:
        gateway.complete_upload_session(
            grant=space_grant(KnowledgeFSOperation.COMPLETE_UPLOAD_SESSION), upload_session_id="s", parts=None
        )

    assert str(created.value.__cause__).startswith(
        "1 validation error for KnowledgeFSUploadSessionCreateResponse\n"
        "  Input should be a valid dictionary or object to extract fields from"
    )
    assert str(completed.value.__cause__).startswith("1 validation error for KnowledgeFSUploadSessionMutationResponse")
