"""Files entering an Agent Knowledge Base: staged uploads, upload sessions and direct document uploads.

A staged upload is a file Dify stores for one account before any knowledge base has it; a claim
moves it into one knowledge base through a KnowledgeFS upload session. Clients that upload to
object storage themselves drive the upload session directly, and older clients send the file in
one multipart request.

Records hold what KnowledgeFS reported, already validated. ``UploadsGateway`` raises
``KnowledgeFSRemoteReplyInvalidError`` for a reply that does not match the operation, and the
shared KnowledgeFS remote errors when the service refuses or cannot be reached.
"""

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from domain.knowledge_fs.staged_upload import StagedUploadAbortStep
from enums.knowledge_fs import KnowledgeFSStagedUploadStatus
from services.knowledge_fs.documents.contracts import Document
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceGrant


class KnowledgeFSUploadSessionMode(StrEnum):
    """How the client sends the file's bytes in an upload session."""

    MULTIPART = "multipart"
    SINGLE = "single"
    SMALL_FALLBACK = "small_fallback"


class KnowledgeFSUploadSessionStatus(StrEnum):
    CREATING = "creating"
    READY = "ready"
    COMPLETING = "completing"
    COMPLETED = "completed"
    ABORTING = "aborting"
    ABORTED = "aborted"
    EXPIRED = "expired"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ScanVerdict:
    """What the knowledge base's malware scan decided about one file.

    ``error_code`` names why a file was refused, when the scan names a reason; ``message`` is one
    English sentence for people, and ``details`` the structured reason clients word themselves.
    """

    allowed: bool
    error_code: str | None
    message: str
    details: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class UploadedDocumentFile:
    """A file as the client sent it, with the content type it declared."""

    filename: str
    content_type: str
    body: bytes


@dataclass(frozen=True, slots=True)
class StoredFile:
    """A file Dify stored for an account, before any knowledge base has it."""

    id: str
    name: str
    key: str
    # ``None`` when the file store did not record one.
    mime_type: str | None
    size: int


@dataclass(frozen=True, slots=True)
class NewStagedUpload:
    workspace_id: str
    account_id: str
    file: StoredFile
    content_type: str
    checksum_sha256_base64: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class StagedUpload:
    """A staged file as its owner sees it."""

    id: str
    file_name: str
    content_type: str
    size_bytes: int
    status: KnowledgeFSStagedUploadStatus
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class StagedClaimFile:
    """The staged file a claim moves into a knowledge base, read under the row lock."""

    id: str
    file_name: str
    content_type: str
    size_bytes: int
    checksum_sha256_base64: str
    upload_file_id: str
    upload_file_key: str


@dataclass(frozen=True, slots=True)
class PreparedUploadSession:
    """The upload session an earlier attempt of the claim opened.

    ``knowledge_space_id`` is ``None`` only for a row that recorded the session without its knowledge
    base; the claim refuses such a row once the file passed its scan.
    """

    upload_session_id: str
    knowledge_space_id: str | None


@dataclass(frozen=True, slots=True)
class ClaimToRun:
    """A claim that begins now or resumes: the row is ``claiming`` for the asked knowledge base.

    ``prepared_session`` is ``None`` until an attempt opened an upload session.
    """

    file: StagedClaimFile
    prepared_session: PreparedUploadSession | None


@dataclass(frozen=True, slots=True)
class ClaimedDocument:
    """A staged file a knowledge base accepted for processing."""

    upload_id: str
    document_asset_id: str
    compilation_job_id: str
    status: Literal["accepted"] = "accepted"


@dataclass(frozen=True, slots=True)
class ClaimReplay:
    """A claim that finished before, into the asked knowledge base: its result is the answer."""

    document: ClaimedDocument


@dataclass(frozen=True, slots=True)
class NewUploadSession:
    """The file a client is about to upload through an upload session."""

    checksum_sha256_base64: str
    content_type: str
    expected_size_bytes: int
    file_name: str


@dataclass(frozen=True, slots=True)
class UploadSession:
    """An upload session as KnowledgeFS reported it; times are Unix seconds."""

    id: str
    mode: KnowledgeFSUploadSessionMode
    status: KnowledgeFSUploadSessionStatus
    expected_size_bytes: int
    expires_at: int
    completed_at: int | None
    # Set once the upload completed and the file became a document.
    document_asset_id: str | None
    compilation_job_id: str | None
    multipart_part_count: int | None
    multipart_part_size_bytes: int | None


@dataclass(frozen=True, slots=True)
class PresignedUpload:
    """Where and how the client sends the bytes of the file, or of one part of it."""

    expires_at: int
    headers: Mapping[str, str]
    url: str
    method: Literal["PUT"] = "PUT"


@dataclass(frozen=True, slots=True)
class CreatedUploadSession:
    session: UploadSession
    # ``None`` for a multipart session, whose parts are presigned one by one.
    upload: PresignedUpload | None


@dataclass(frozen=True, slots=True)
class UploadSessionChange:
    """An upload session after the client completed, aborted or uploaded into it."""

    session: UploadSession


@dataclass(frozen=True, slots=True)
class UploadedPart:
    """One uploaded part of a multipart upload, as the object store acknowledged it."""

    etag: str
    part_number: int
    checksum_sha256_base64: str | None


@dataclass(frozen=True, slots=True)
class QueuedCompilationJob:
    id: str
    stage: Literal["queued"]


@dataclass(frozen=True, slots=True)
class UploadedLogicalDocument:
    id: str
    revision: int


@dataclass(frozen=True, slots=True)
class DocumentUploadAccepted:
    """A file sent in one request that a knowledge base accepted for processing."""

    asset: Document
    asset_status_url: str | None
    compilation_job: QueuedCompilationJob
    document_revision: int
    logical_document: UploadedLogicalDocument
    logical_document_id: str
    status: Literal["accepted"] | None
    status_url: str


# Reads the request's file once it may be held in memory; the argument is the most bytes it may
# hold. Raises ``UploadRequestTooLargeError`` or ``UploadRequestMalformedError``.
type DocumentFileReader = Callable[[int], UploadedDocumentFile]
type SmallFileReader = Callable[[int], bytes]


class UploadsGateway(Protocol):
    """Upload operations of KnowledgeFS, each run under the grant issued for it."""

    def max_body_bytes(self, operation: KnowledgeFSOperation) -> int:
        """The largest request body KnowledgeFS accepts for an operation that carries a file."""
        ...

    def create_upload_session(
        self, *, grant: SpaceGrant, upload: NewUploadSession, idempotency_key: str
    ) -> CreatedUploadSession:
        """Open an upload session; KnowledgeFS answers a repeated ``idempotency_key`` with the first session.

        Raises ``UploadSessionRequestInvalidError`` when the file cannot be described to KnowledgeFS.
        """
        ...

    def presign_upload_session_part(
        self, *, grant: SpaceGrant, upload_session_id: str, part_number: int, checksum_sha256_base64: str, size: int
    ) -> PresignedUpload: ...

    def complete_upload_session(
        self, *, grant: SpaceGrant, upload_session_id: str, parts: tuple[UploadedPart, ...] | None
    ) -> UploadSessionChange:
        """Complete the session; ``parts`` lists the parts of a multipart upload and is ``None`` otherwise."""
        ...

    def abort_upload_session(self, *, grant: SpaceGrant, upload_session_id: str) -> UploadSessionChange: ...

    def upload_small_file(self, *, grant: SpaceGrant, upload_session_id: str, body: bytes) -> UploadSessionChange: ...

    def create_document(self, *, grant: SpaceGrant, file: UploadedDocumentFile) -> DocumentUploadAccepted: ...


class StagedFileStore(Protocol):
    """Dify's own file storage, where a staged file waits for its claim."""

    def store(
        self, *, workspace_id: str, account_id: str, file_name: str, content_type: str, body: bytes, size_limit_mb: int
    ) -> StoredFile:
        """Store the file for the account.

        Raises ``KnowledgeFSStagedUploadTooLargeError`` when it is larger than the limit and
        ``KnowledgeFSStagedUploadInvalidError`` when the file store refuses its name or type.
        """
        ...


class StagedUploadStore(Protocol):
    """The staged-upload rows of a workspace; each change happens under the row's lock.

    ``now`` is the current time in UTC.
    """

    def add(self, upload: NewStagedUpload) -> StagedUpload:
        """Save a staged upload; when it cannot be saved, remove its stored file and re-raise."""
        ...

    def begin_claim(
        self, *, workspace_id: str, account_id: str, upload_id: str, control_space_id: str, now: datetime
    ) -> ClaimReplay | ClaimToRun:
        """Decide how a claim begins and record it on the row.

        A row whose time ran out is refused: one that holds a file no upload session owns is left for
        ``expire_unclaimed``, any other is committed ``expired`` first. Raises
        ``KnowledgeFSStagedUploadNotFoundError`` when the account has no such upload, its stored file
        is gone, or it was discarded or expired, and ``KnowledgeFSStagedUploadConflictError`` when
        the upload belongs to another knowledge base or a finished claim names no documents.
        """
        ...

    def active_knowledge_space_id(self, *, workspace_id: str, control_space_id: str) -> str | None:
        """The knowledge base an active control space reaches; ``None`` for any other control space."""
        ...

    def record_upload_session(
        self,
        *,
        workspace_id: str,
        account_id: str,
        upload_id: str,
        control_space_id: str,
        knowledge_space_id: str,
        upload_session_id: str,
    ) -> bool:
        """Remember the upload session a claim opened; ``False`` when the row is no longer being claimed."""
        ...

    def finish_claim(
        self,
        *,
        workspace_id: str,
        account_id: str,
        upload_id: str,
        document_asset_id: str,
        compilation_job_id: str,
        now: datetime,
    ) -> ClaimedDocument:
        """Mark the row claimed and its stored file used; a row claimed by an earlier attempt answers as it is.

        Raises ``KnowledgeFSStagedUploadNotFoundError`` when the row is gone, and
        ``KnowledgeFSStagedUploadConflictError`` when it left ``claiming`` while the claim ran or names
        no documents. Nothing is written when it raises.
        """
        ...

    def record_claim_failure(self, *, workspace_id: str, account_id: str, upload_id: str, error_code: str) -> None:
        """Mark the row ``failed`` with ``error_code``, unless the domain keeps its status."""
        ...

    def abort(self, *, workspace_id: str, account_id: str, upload_id: str) -> StagedUploadAbortStep | None:
        """Decide whether the row may be discarded; ``None`` when it is gone.

        A discarded row is committed as ``aborted`` first; its stored file is removed afterwards,
        and a removal that fails is left for ``expire_unclaimed`` to retry.
        """
        ...

    def expire_unclaimed(self, *, now: datetime, limit: int) -> int:
        """Expire at most ``limit`` rows whose time ran out before any upload session existed.

        This includes rows a claim found expired and left for this task. Removes their stored files,
        then retries those still owed by at most ``limit`` rows that ended earlier and expired within
        the retry window, including discards whose removal failed. A row with an upload session keeps
        its file: KnowledgeFS may be reading it. Returns how many rows became ``expired``.
        """
        ...


class UploadScanner(Protocol):
    """The malware scan of a control space's knowledge base."""

    def scan_stored_file(self, *, workspace_id: str, control_space_id: str, upload_file_id: str) -> ScanVerdict:
        """Scan a stored file once; a scan still running comes back as a retryable refusal."""
        ...

    def scan_content(
        self, *, workspace_id: str, control_space_id: str, file_name: str, content_type: str, body: bytes
    ) -> ScanVerdict: ...


class KnowledgeObjectStore(Protocol):
    """The object storage KnowledgeFS reads uploaded files from."""

    def adopt(
        self,
        *,
        workspace_id: str,
        knowledge_space_id: str,
        upload_session_id: str,
        source_key: str,
        size_bytes: int,
        checksum_sha256_base64: str,
        content_type: str,
    ) -> None:
        """Hand a stored file to the upload session without copying its bytes."""
        ...


class UploadAdmission(Protocol):
    """Bounds the memory buffered uploads may hold in this process at once."""

    def admit(self, *, reserved_bytes: int) -> AbstractContextManager[None]: ...


class UploadSizeLimits(Protocol):
    def knowledge_file_size_limit_mb(self, workspace_id: str) -> int: ...


class KnowledgeFSReadiness(Protocol):
    """Whether this deployment has KnowledgeFS configured, checked before a staged upload is touched."""

    def require_ready(self) -> None:
        """Return when KnowledgeFS is configured; raise ``KnowledgeFSOperationUnavailableError`` otherwise."""
        ...
