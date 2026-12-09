"""Uploads use cases: staging, claiming into a knowledge base, and upload sessions with renewed grants.

The staged-upload rows are the real repository over SQLite; KnowledgeFS, the file store, the
scanner and object storage are recording stand-ins.
"""

from base64 import b64encode
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest
from sqlalchemy.orm import Session, sessionmaker

from enums.creator import CreatorUserRole
from enums.knowledge_fs import KnowledgeFSStagedUploadStatus as Status
from extensions.storage.storage_type import StorageType
from machinery.context import RequestContext
from models.knowledge_fs import KnowledgeFSControlSpace, KnowledgeFSControlSpaceState, KnowledgeFSStagedUpload
from models.model import UploadFile
from repositories.knowledge_fs.staged_upload_repository import SQLAlchemyStagedUploadRepository
from services.knowledge_fs.documents.contracts import Document, KnowledgeFSDocumentParserStatus
from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSRemoteReplyInvalidError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs.uploads.adapters import RuntimeKnowledgeFSReadiness
from services.knowledge_fs.uploads.application import UploadsService, claim_failure_code
from services.knowledge_fs.uploads.contracts import (
    CreatedUploadSession,
    DocumentUploadAccepted,
    KnowledgeFSUploadSessionMode,
    KnowledgeFSUploadSessionStatus,
    NewUploadSession,
    PresignedUpload,
    QueuedCompilationJob,
    ScanVerdict,
    StoredFile,
    UploadedDocumentFile,
    UploadedLogicalDocument,
    UploadedPart,
    UploadSession,
    UploadSessionChange,
)
from services.knowledge_fs.uploads.errors import (
    KnowledgeFSStagedUploadConflictError,
    KnowledgeFSStagedUploadInvalidError,
    KnowledgeFSStagedUploadNotFoundError,
    KnowledgeFSStagedUploadScanBlockedError,
    UploadRequestMalformedError,
    UploadRequestTooLargeError,
    UploadSessionRequestInvalidError,
)
from tests.helpers.unit.knowledge_fs_space_access import RecordingSpaceAccess

_WORKSPACE = "00000000-0000-0000-0000-000000000001"
_ACCOUNT = "00000000-0000-0000-0000-000000000002"
_SPACE = "00000000-0000-0000-0000-000000000003"
_OTHER_SPACE = "00000000-0000-0000-0000-000000000004"
_KNOWLEDGE_SPACE = "00000000-0000-0000-0000-000000000005"
_FILE = "00000000-0000-0000-0000-000000000006"
_SESSION = "00000000-0000-0000-0000-000000000008"
_KEY = f"upload_files/{_WORKSPACE}/guide.pdf"
_BODY = b"staged knowledge document"
_NOW = datetime(2026, 8, 10, 12, tzinfo=UTC)
_CHECKSUM = b64encode(sha256(_BODY).digest()).decode()
CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id=_ACCOUNT, active_workspace_id=_WORKSPACE)
_ALLOWED = ScanVerdict(allowed=True, error_code=None, message="", details={})


def _session(
    *,
    mode: KnowledgeFSUploadSessionMode = KnowledgeFSUploadSessionMode.SMALL_FALLBACK,
    status: KnowledgeFSUploadSessionStatus = KnowledgeFSUploadSessionStatus.READY,
    document_asset_id: str | None = None,
    compilation_job_id: str | None = None,
) -> UploadSession:
    return UploadSession(
        id=_SESSION,
        mode=mode,
        status=status,
        expected_size_bytes=len(_BODY),
        expires_at=2_000_000_000,
        completed_at=None,
        document_asset_id=document_asset_id,
        compilation_job_id=compilation_job_id,
        multipart_part_count=None,
        multipart_part_size_bytes=None,
    )


_COMPLETED = _session(
    status=KnowledgeFSUploadSessionStatus.COMPLETED, document_asset_id="asset-1", compilation_job_id="job-1"
)


@dataclass
class _Gateway:
    created: list[dict[str, object]] = field(default_factory=list)
    completed: list[dict[str, object]] = field(default_factory=list)
    calls: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    mode: KnowledgeFSUploadSessionMode = KnowledgeFSUploadSessionMode.SMALL_FALLBACK
    completion: UploadSession = _COMPLETED
    completion_failure: Exception | None = None
    max_bytes: int = 1024

    def max_body_bytes(self, operation: KnowledgeFSOperation) -> int:
        del operation
        return self.max_bytes

    def create_upload_session(
        self, *, grant: SpaceGrant, upload: NewUploadSession, idempotency_key: str
    ) -> CreatedUploadSession:
        self.created.append({"operation": grant.operation, "upload": upload, "idempotency_key": idempotency_key})
        return CreatedUploadSession(session=_session(mode=self.mode), upload=None)

    def presign_upload_session_part(self, **kwargs: object) -> PresignedUpload:
        self.calls.append(("presign", kwargs))
        return PresignedUpload(expires_at=1, headers={}, url="https://objects.example/part")

    def complete_upload_session(
        self, *, grant: SpaceGrant, upload_session_id: str, parts: tuple[UploadedPart, ...] | None
    ) -> UploadSessionChange:
        self.completed.append({"operation": grant.operation, "upload_session_id": upload_session_id, "parts": parts})
        if self.completion_failure is not None:
            raise self.completion_failure
        return UploadSessionChange(session=self.completion)

    def abort_upload_session(self, **kwargs: object) -> UploadSessionChange:
        self.calls.append(("abort", kwargs))
        return UploadSessionChange(session=_session(status=KnowledgeFSUploadSessionStatus.ABORTED))

    def upload_small_file(self, **kwargs: object) -> UploadSessionChange:
        self.calls.append(("small", kwargs))
        return UploadSessionChange(session=_session())

    def create_document(self, *, grant: SpaceGrant, file: UploadedDocumentFile) -> DocumentUploadAccepted:
        self.calls.append(("document", {"grant": grant, "file": file}))
        return _ACCEPTED


_ACCEPTED = DocumentUploadAccepted(
    asset=Document(
        id="asset-1",
        knowledge_space_id=_KNOWLEDGE_SPACE,
        filename="guide.pdf",
        metadata={},
        mime_type="application/pdf",
        object_key="objects/guide.pdf",
        parser_status=KnowledgeFSDocumentParserStatus.PENDING,
        sha256="digest",
        size_bytes=len(_BODY),
        source_id=None,
        version=1,
        created_at=datetime(2026, 8, 10),
        updated_at=None,
    ),
    asset_status_url=None,
    compilation_job=QueuedCompilationJob(id="job-1", stage="queued"),
    document_revision=1,
    logical_document=UploadedLogicalDocument(id="logical-1", revision=1),
    logical_document_id="logical-1",
    status="accepted",
    status_url="/status",
)


@dataclass
class _Files:
    """Stores the file as an ``UploadFile`` row, as Dify's file service does."""

    session_maker: sessionmaker[Session]
    stored: list[dict[str, object]] = field(default_factory=list)
    mime_type: str | None = "application/pdf"

    def store(
        self, *, workspace_id: str, account_id: str, file_name: str, content_type: str, body: bytes, size_limit_mb: int
    ) -> StoredFile:
        del workspace_id, account_id
        self.stored.append({"file_name": file_name, "content_type": content_type, "size_limit_mb": size_limit_mb})
        with self.session_maker.begin() as session:
            session.add(_upload_file())
        return StoredFile(id=_FILE, name=file_name, key=_KEY, mime_type=self.mime_type, size=len(body))


@dataclass
class _Scanner:
    verdict: ScanVerdict = _ALLOWED
    scanned: list[dict[str, object]] = field(default_factory=list)

    def scan_stored_file(self, *, workspace_id: str, control_space_id: str, upload_file_id: str) -> ScanVerdict:
        del workspace_id, control_space_id
        self.scanned.append({"upload_file_id": upload_file_id})
        return self.verdict

    def scan_content(self, *, workspace_id: str, control_space_id: str, **file: object) -> ScanVerdict:
        del workspace_id, control_space_id
        self.scanned.append(file)
        return self.verdict


@dataclass
class _Objects:
    adopted: list[dict[str, object]] = field(default_factory=list)

    def adopt(self, **kwargs: object) -> None:
        self.adopted.append(kwargs)


@dataclass
class _Admission:
    admitted: list[int] = field(default_factory=list)

    @contextmanager
    def admit(self, *, reserved_bytes: int) -> Generator[None]:
        self.admitted.append(reserved_bytes)
        yield


@dataclass
class _SizeLimits:
    megabytes: int = 15

    def knowledge_file_size_limit_mb(self, workspace_id: str) -> int:
        del workspace_id
        return self.megabytes


class _Storage:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete(self, filename: str) -> None:
        self.deleted.append(filename)


@dataclass
class _World:
    service: UploadsService
    session_maker: sessionmaker[Session]
    access: RecordingSpaceAccess
    gateway: _Gateway
    files: _Files
    scanner: _Scanner
    objects: _Objects
    admission: _Admission
    size_limits: _SizeLimits
    clock: list[datetime]

    def row(self, upload_id: str) -> KnowledgeFSStagedUpload:
        with self.session_maker() as session:
            row = session.get(KnowledgeFSStagedUpload, upload_id)
            if row is None:
                raise LookupError(upload_id)
            session.expunge(row)
            return row


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session]) -> _World:
    access = RecordingSpaceAccess()
    gateway = _Gateway()
    files = _Files(session_maker=sqlite_session_factory)
    scanner = _Scanner()
    objects = _Objects()
    admission = _Admission()
    size_limits = _SizeLimits()
    clock = [_NOW]
    service = UploadsService(
        space_access=access,
        gateway=gateway,
        staged_uploads=SQLAlchemyStagedUploadRepository(session_maker=sqlite_session_factory, storage=_Storage()),
        files=files,
        scanner=scanner,
        objects=objects,
        admission=admission,
        size_limits=size_limits,
        readiness=RuntimeKnowledgeFSReadiness(load_runtime=lambda: None),
        clock=lambda: clock[0],
    )
    space = KnowledgeFSControlSpace(
        tenant_id=_WORKSPACE,
        owner_account_id=_ACCOUNT,
        provisioning_key="provision",
        knowledge_space_id=_KNOWLEDGE_SPACE,
        state=KnowledgeFSControlSpaceState.ACTIVE,
    )
    space.id = _SPACE
    with sqlite_session_factory.begin() as session:
        session.add(space)
    return _World(
        service, sqlite_session_factory, access, gateway, files, scanner, objects, admission, size_limits, clock
    )


def _upload_file() -> UploadFile:
    file = UploadFile(
        tenant_id=_WORKSPACE,
        storage_type=StorageType.LOCAL,
        key=_KEY,
        name="guide.pdf",
        size=len(_BODY),
        extension="pdf",
        mime_type="application/pdf",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=_ACCOUNT,
        created_at=datetime(2026, 8, 10),
        used=False,
    )
    file.id = _FILE
    return file


def _staged(world: _World) -> str:
    return world.service.stage(context=CONTEXT, file=UploadedDocumentFile("Guide.PDF", " ", _BODY)).id


# Staging


def test_stage_stores_the_file_under_the_type_its_extension_names(world: _World) -> None:
    world.files.mime_type = None

    staged = world.service.stage(context=CONTEXT, file=UploadedDocumentFile("Guide.PDF", "text/plain", _BODY))

    assert world.files.stored == [{"file_name": "Guide.PDF", "content_type": "application/pdf", "size_limit_mb": 15}]
    assert (staged.content_type, staged.status, staged.size_bytes) == ("application/pdf", Status.UPLOADED, len(_BODY))
    assert staged.expires_at == datetime(2026, 8, 11, 12)
    assert world.row(staged.id).checksum_sha256_base64 == _CHECKSUM


@pytest.mark.parametrize("file", [UploadedDocumentFile("a.pdf", "", b""), UploadedDocumentFile("a.exe", "", b"x")])
def test_stage_refuses_an_empty_file_or_a_type_no_knowledge_base_accepts(
    world: _World, file: UploadedDocumentFile
) -> None:
    with pytest.raises(KnowledgeFSStagedUploadInvalidError):
        world.service.stage(context=CONTEXT, file=file)

    assert world.files.stored == []


def test_stage_upload_reads_the_file_once_its_limit_is_admitted(world: _World) -> None:
    read: list[int] = []

    def read_file(max_bytes: int) -> UploadedDocumentFile:
        read.append(max_bytes)
        return UploadedDocumentFile("guide.md", "", _BODY)

    staged = world.service.stage_upload(context=CONTEXT, read_file=read_file)

    assert staged.content_type == "application/pdf"
    assert world.admission.admitted == read == [15 * 1024 * 1024]


def test_stage_upload_refuses_before_reading_when_the_workspace_may_upload_nothing(world: _World) -> None:
    world.size_limits.megabytes = 0

    def read_file(max_bytes: int) -> UploadedDocumentFile:
        raise AssertionError(f"read up to {max_bytes} bytes")

    with pytest.raises(UploadRequestTooLargeError):
        world.service.stage_upload(context=CONTEXT, read_file=read_file)

    assert world.admission.admitted == []


# Claiming


def test_a_claim_opens_one_session_per_staged_file_and_hands_the_file_over(world: _World) -> None:
    upload_id = _staged(world)

    claimed = world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=upload_id)
    again = world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=upload_id)

    assert claimed == again
    assert (claimed.upload_id, claimed.document_asset_id, claimed.compilation_job_id) == (upload_id, "asset-1", "job-1")
    assert world.gateway.created == [
        {
            "operation": KnowledgeFSOperation.CREATE_UPLOAD_SESSION,
            "upload": NewUploadSession(
                checksum_sha256_base64=_CHECKSUM,
                content_type="application/pdf",
                expected_size_bytes=len(_BODY),
                file_name="Guide.PDF",
            ),
            "idempotency_key": f"staged-upload:{upload_id}",
        }
    ]
    assert world.objects.adopted == [
        {
            "workspace_id": _WORKSPACE,
            "knowledge_space_id": _KNOWLEDGE_SPACE,
            "upload_session_id": _SESSION,
            "source_key": _KEY,
            "size_bytes": len(_BODY),
            "checksum_sha256_base64": _CHECKSUM,
            "content_type": "application/pdf",
        }
    ]
    assert world.gateway.completed == [
        {"operation": KnowledgeFSOperation.COMPLETE_UPLOAD_SESSION, "upload_session_id": _SESSION, "parts": None}
    ]
    assert world.access.asked[-1]["resource_id"] == _SESSION
    assert world.row(upload_id).status is Status.CLAIMED


def test_a_claim_that_failed_after_opening_its_session_resumes_without_a_new_session(world: _World) -> None:
    upload_id = _staged(world)
    world.gateway.completion_failure = TimeoutError("completion timed out")

    with pytest.raises(TimeoutError):
        world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=upload_id)
    failed = world.row(upload_id)
    world.gateway.completion_failure = None
    claimed = world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=upload_id)

    assert (failed.status, failed.last_error_code, failed.upload_session_id) == (
        Status.FAILED,
        "TimeoutError",
        _SESSION,
    )
    assert claimed.document_asset_id == "asset-1"
    assert len(world.gateway.created) == 1
    assert len(world.objects.adopted) == 2


def test_a_refused_scan_records_its_reason_and_tells_knowledgefs_nothing(world: _World) -> None:
    upload_id = _staged(world)
    world.scanner.verdict = ScanVerdict(allowed=False, error_code="file_infected", message="Infected", details={})

    with pytest.raises(KnowledgeFSStagedUploadScanBlockedError):
        world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=upload_id)

    assert world.row(upload_id).last_error_code == "file_infected"
    assert world.gateway.created == []


def test_a_multipart_session_is_refused(world: _World) -> None:
    upload_id = _staged(world)
    world.gateway.mode = KnowledgeFSUploadSessionMode.MULTIPART

    with pytest.raises(KnowledgeFSStagedUploadInvalidError):
        world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=upload_id)

    assert world.row(upload_id).upload_session_id is None


def test_a_completion_that_names_no_documents_is_a_conflict(world: _World) -> None:
    upload_id = _staged(world)
    world.gateway.completion = _session(status=KnowledgeFSUploadSessionStatus.COMPLETED, document_asset_id="asset-1")

    with pytest.raises(KnowledgeFSStagedUploadConflictError):
        world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=upload_id)

    assert world.row(upload_id).last_error_code == "KnowledgeFSStagedUploadConflictError"


def test_an_inactive_space_is_not_found(world: _World) -> None:
    upload_id = _staged(world)
    with world.session_maker.begin() as session:
        space = session.get(KnowledgeFSControlSpace, _SPACE)
        assert space is not None
        space.state = KnowledgeFSControlSpaceState.DELETING

    with pytest.raises(KnowledgeFSStagedUploadNotFoundError):
        world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=upload_id)


def test_a_claim_refuses_another_space_and_an_expired_upload(world: _World) -> None:
    upload_id = _staged(world)
    world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=upload_id)

    with pytest.raises(KnowledgeFSStagedUploadConflictError):
        world.service.claim(context=CONTEXT, control_space_id=_OTHER_SPACE, upload_id=upload_id)

    with world.session_maker.begin() as session:
        session.query(KnowledgeFSStagedUpload).delete()
        session.query(UploadFile).delete()
    late = _staged(world)
    world.clock[0] = _NOW + timedelta(days=1)
    with pytest.raises(KnowledgeFSStagedUploadNotFoundError):
        world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=late)
    assert world.row(late).status is Status.UPLOADED
    assert world.service.expire_staged_uploads(limit=5) == 1
    assert world.row(late).status is Status.EXPIRED


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ScanVerdict(allowed=False, error_code="x" * 200, message="", details={}), "x" * 128),
        (
            ScanVerdict(allowed=False, error_code=None, message="", details={}),
            "KnowledgeFSStagedUploadScanBlockedError",
        ),
        (KnowledgeFSSpaceNotFoundError, "LookupError"),
        (KnowledgeFSAccessDeniedError, "LookupError"),
        (KnowledgeFSRemoteReplyInvalidError, "LookupError"),
        (UploadSessionRequestInvalidError, "LookupError"),
        (RuntimeError, "RuntimeError"),
    ],
)
def test_the_failure_code_names_the_reason_or_the_wrapped_error(error: object, code: str) -> None:
    if isinstance(error, ScanVerdict):
        failure: Exception = KnowledgeFSStagedUploadScanBlockedError(error)
    else:
        assert isinstance(error, type)
        try:
            try:
                raise LookupError("cause")
            except LookupError as cause:
                raise error("wrapped") from cause
        except Exception as raised:
            failure = raised

    assert claim_failure_code(failure) == code


def test_a_wrapping_error_without_a_cause_names_itself() -> None:
    assert claim_failure_code(KnowledgeFSSpaceNotFoundError("gone")) == "KnowledgeFSSpaceNotFoundError"


# Discarding and cleanup


def test_discarding_a_staged_file_twice_is_quiet_and_a_claimed_one_conflicts(world: _World) -> None:
    upload_id = _staged(world)

    world.service.abort_staged_upload(context=CONTEXT, upload_id=upload_id)
    world.service.abort_staged_upload(context=CONTEXT, upload_id=upload_id)

    with pytest.raises(KnowledgeFSStagedUploadNotFoundError):
        world.service.abort_staged_upload(context=CONTEXT, upload_id="missing")
    with world.session_maker.begin() as session:
        session.query(KnowledgeFSStagedUpload).delete()
        session.query(UploadFile).delete()
    claimed = _staged(world)
    world.service.claim(context=CONTEXT, control_space_id=_SPACE, upload_id=claimed)
    with pytest.raises(KnowledgeFSStagedUploadConflictError):
        world.service.abort_staged_upload(context=CONTEXT, upload_id=claimed)


def test_cleanup_expires_files_past_their_time(world: _World) -> None:
    upload_id = _staged(world)
    world.clock[0] = _NOW + timedelta(days=2)

    assert world.service.expire_staged_uploads(limit=5) == 1
    assert world.row(upload_id).status is Status.EXPIRED


# Buffered uploads and sessions


def test_create_document_scans_checks_and_forwards_under_a_fresh_grant(world: _World) -> None:
    file = UploadedDocumentFile("guide.pdf", "application/pdf", _BODY)

    accepted = world.service.create_document(context=CONTEXT, control_space_id=_SPACE, read_file=lambda _: file)

    assert accepted is _ACCEPTED
    assert world.admission.admitted == [1024]
    assert world.scanner.scanned == [{"file_name": "guide.pdf", "content_type": "application/pdf", "body": _BODY}]
    assert [asked["operation"] for asked in world.access.asked] == [KnowledgeFSOperation.CREATE_DOCUMENT]


@pytest.mark.parametrize(
    ("file", "error"),
    [
        (UploadedDocumentFile("", "application/pdf", b"x"), UploadRequestMalformedError),
        (UploadedDocumentFile("a.pdf", "", b"x"), UploadRequestMalformedError),
        (UploadedDocumentFile("a.pdf", "application/pdf", b"x" * 1025), UploadRequestTooLargeError),
    ],
)
def test_create_document_refuses_an_incomplete_or_oversized_file(
    world: _World, file: UploadedDocumentFile, error: type[Exception]
) -> None:
    with pytest.raises(error):
        world.service.create_document(context=CONTEXT, control_space_id=_SPACE, read_file=lambda _: file)

    assert world.gateway.calls == []


def test_create_document_scan_refusal_comes_before_the_file_checks(world: _World) -> None:
    world.scanner.verdict = ScanVerdict(allowed=False, error_code=None, message="", details={})

    with pytest.raises(KnowledgeFSStagedUploadScanBlockedError):
        world.service.create_document(
            context=CONTEXT, control_space_id=_SPACE, read_file=lambda _: UploadedDocumentFile("", "", b"")
        )


def test_a_grant_about_to_run_out_is_renewed_under_its_trace(world: _World) -> None:
    world.access.expires_at = _NOW + timedelta(seconds=15)

    world.service.upload_small_file(
        context=CONTEXT, control_space_id=_SPACE, upload_session_id=_SESSION, read_body=lambda _: _BODY
    )

    assert [asked.get("trace_id") for asked in world.access.asked] == [None, "trace-1", "trace-1"]
    assert {asked["resource_id"] for asked in world.access.asked} == {_SESSION}


def test_a_grant_with_time_left_is_kept(world: _World) -> None:
    world.access.expires_at = _NOW + timedelta(seconds=16)

    world.service.upload_small_file(
        context=CONTEXT, control_space_id=_SPACE, upload_session_id=_SESSION, read_body=lambda _: _BODY
    )

    assert len(world.access.asked) == 1


@pytest.mark.parametrize(
    ("body", "error"), [(b"", UploadRequestMalformedError), (b"x" * 1025, UploadRequestTooLargeError)]
)
def test_small_file_refuses_an_empty_or_oversized_body(world: _World, body: bytes, error: type[Exception]) -> None:
    with pytest.raises(error):
        world.service.upload_small_file(
            context=CONTEXT, control_space_id=_SPACE, upload_session_id=_SESSION, read_body=lambda _: body
        )

    assert world.gateway.calls == []


def test_session_operations_ask_access_for_their_own_operation_and_session(world: _World) -> None:
    upload = NewUploadSession(
        checksum_sha256_base64="c", content_type="text/plain", expected_size_bytes=1, file_name="a"
    )
    parts = (UploadedPart(etag="e", part_number=1, checksum_sha256_base64=None),)

    world.service.create_upload_session(
        context=CONTEXT, control_space_id=_SPACE, upload=upload, idempotency_key="k" * 8
    )
    world.service.presign_upload_session_part(
        context=CONTEXT,
        control_space_id=_SPACE,
        upload_session_id=_SESSION,
        part_number=2,
        checksum_sha256_base64="c",
        size=3,
    )
    world.service.complete_upload_session(
        context=CONTEXT, control_space_id=_SPACE, upload_session_id=_SESSION, parts=parts
    )
    world.service.abort_upload_session(context=CONTEXT, control_space_id=_SPACE, upload_session_id=_SESSION)

    assert [(asked["operation"], asked["resource_id"]) for asked in world.access.asked] == [
        (KnowledgeFSOperation.CREATE_UPLOAD_SESSION, None),
        (KnowledgeFSOperation.PRESIGN_UPLOAD_SESSION_PART, _SESSION),
        (KnowledgeFSOperation.COMPLETE_UPLOAD_SESSION, _SESSION),
        (KnowledgeFSOperation.ABORT_UPLOAD_SESSION, _SESSION),
    ]
    assert world.gateway.completed[-1]["parts"] == parts
