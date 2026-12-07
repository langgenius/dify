"""Uploads over the remote KnowledgeFS service, Dify's file service, its malware scan and object storage."""

from collections.abc import Callable
from datetime import datetime
from typing import Literal, Protocol
from urllib.parse import quote

from pydantic import AliasChoices, AliasGenerator, BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

from enums.creator import CreatorUserRole
from services.entities.upload_file import FileUploadActor
from services.errors.file import BlockedFileExtensionError, FileTooLargeError, UnsupportedFileTypeError
from services.file_scan import ScanOutcome, ScanScope
from services.file_scan.entities import SCOPE_KNOWLEDGE_FS_SPACE
from services.file_service import UploadFileCreator
from services.knowledge_fs.documents.contracts import KnowledgeFSDocumentParserStatus
from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.operation_specs import KNOWLEDGE_FS_OPERATION_SPECS
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.product_remote import KnowledgeFSRemoteMultipartFile
from services.knowledge_fs.remote_calls import KnowledgeFSFileRemoteCalls, KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs.uploads.contracts import (
    CreatedUploadSession,
    DocumentUploadAccepted,
    KnowledgeFSUploadSessionMode,
    KnowledgeFSUploadSessionStatus,
    NewUploadSession,
    PresignedUpload,
    ScanVerdict,
    StoredFile,
    UploadedDocumentFile,
    UploadedPart,
    UploadSessionChange,
)
from services.knowledge_fs.uploads.errors import (
    KnowledgeFSStagedUploadInvalidError,
    KnowledgeFSStagedUploadTooLargeError,
    UploadSessionRequestInvalidError,
)


def _either_spelling(name: str) -> AliasChoices:
    # KnowledgeFS releases differ in spelling; when a reply carries both, the snake_case one counts.
    return AliasChoices(name, to_camel(name))


class _Reply(BaseModel):
    """A KnowledgeFS reply body: snake_case or camelCase keys, unknown fields ignored."""

    # ``from_attributes`` keeps the wording of validation errors as KnowledgeFS replies were always checked.
    model_config = ConfigDict(
        alias_generator=AliasGenerator(validation_alias=_either_spelling), extra="ignore", from_attributes=True
    )


class _SessionReply(_Reply):
    compilation_job_id: str | None = None
    completed_at: int | None = None
    document_asset_id: str | None = None
    expected_size_bytes: int = Field(gt=0)
    expires_at: int = Field(ge=0)
    id: str = Field(min_length=1, max_length=255)
    mode: KnowledgeFSUploadSessionMode
    multipart_part_count: int | None = Field(default=None, ge=1)
    multipart_part_size_bytes: int | None = Field(default=None, gt=0)
    status: KnowledgeFSUploadSessionStatus


class _PresignedReply(_Reply):
    expires_at: int = Field(ge=0)
    headers: dict[str, str]
    method: Literal["PUT"]
    url: str = Field(min_length=1, max_length=8_192)


class _CreatedSessionReply(_Reply):
    # Upgrade records keep the validation error text, which names the reply as before.
    model_config = ConfigDict(title="KnowledgeFSUploadSessionCreateResponse")

    session: _SessionReply
    upload: _PresignedReply | None = None


class _SessionChangeReply(_Reply):
    model_config = ConfigDict(title="KnowledgeFSUploadSessionMutationResponse")

    session: _SessionReply


class _AssetReply(_Reply):
    id: str
    knowledge_space_id: str
    filename: str
    metadata: dict[str, object]
    mime_type: str
    object_key: str
    parser_status: KnowledgeFSDocumentParserStatus
    sha256: str
    size_bytes: int = Field(ge=0)
    source_id: str | None = None
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime | None = None


class _QueuedJobReply(_Reply):
    id: str
    stage: Literal["queued"]


class _LogicalDocumentReply(_Reply):
    id: str
    revision: int = Field(ge=1)


class _DocumentUploadReply(_Reply):
    asset: _AssetReply
    asset_status_url: str | None = None
    compilation_job: _QueuedJobReply
    document_revision: int = Field(ge=1)
    logical_document: _LogicalDocumentReply
    logical_document_id: str
    status: Literal["accepted"] | None = None
    status_url: str


class _NewSessionRequest(BaseModel):
    """The body that opens an upload session, in the key order KnowledgeFS has always received."""

    checksum_sha256_base64: str = Field(min_length=1, max_length=255, serialization_alias="checksumSha256Base64")
    content_type: str = Field(min_length=1, max_length=255, serialization_alias="contentType")
    expected_size_bytes: int = Field(gt=0, serialization_alias="expectedSizeBytes")
    file_name: str = Field(min_length=1, max_length=512, serialization_alias="fileName")
    idempotency_key: str = Field(min_length=8, max_length=255, serialization_alias="idempotencyKey")


_CREATED_SESSION = TypeAdapter(CreatedUploadSession)
_PRESIGNED = TypeAdapter(PresignedUpload)
_SESSION_CHANGE = TypeAdapter(UploadSessionChange)
_DOCUMENT_UPLOAD = TypeAdapter(DocumentUploadAccepted)


def _read[RecordT](reply: type[_Reply], record: TypeAdapter[RecordT], body: JsonValue) -> RecordT:
    try:
        return record.validate_python(reply.model_validate(body).model_dump(by_alias=False))
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError("KnowledgeFS returned an invalid uploads reply") from error


def _part(part: UploadedPart) -> JsonValue:
    body: dict[str, JsonValue] = {}
    if part.checksum_sha256_base64 is not None:
        body["checksumSha256Base64"] = part.checksum_sha256_base64
    body["etag"] = part.etag
    body["partNumber"] = part.part_number
    return body


def _bound(grant: SpaceGrant, body: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """Name the knowledge base in the body, last: upload-session paths do not name it."""
    return {**body, "knowledgeSpaceId": grant.knowledge_space_id}


class RemoteUploadsGateway:
    """Request bodies keep the key order KnowledgeFS has always received."""

    def __init__(self, *, remote: KnowledgeFSRemoteCalls, files: KnowledgeFSFileRemoteCalls) -> None:
        self._remote = remote
        self._files = files

    def max_body_bytes(self, operation: KnowledgeFSOperation) -> int:
        return KNOWLEDGE_FS_OPERATION_SPECS[operation].max_request_bytes

    def create_upload_session(
        self, *, grant: SpaceGrant, upload: NewUploadSession, idempotency_key: str
    ) -> CreatedUploadSession:
        try:
            request = _NewSessionRequest(
                checksum_sha256_base64=upload.checksum_sha256_base64,
                content_type=upload.content_type,
                expected_size_bytes=upload.expected_size_bytes,
                file_name=upload.file_name,
                idempotency_key=idempotency_key,
            )
        except ValidationError as error:
            raise UploadSessionRequestInvalidError("The file cannot be described to KnowledgeFS") from error
        reply = self._remote.json(grant=grant, payload=request.model_dump(mode="json", by_alias=True))
        return _read(_CreatedSessionReply, _CREATED_SESSION, reply)

    def presign_upload_session_part(
        self, *, grant: SpaceGrant, upload_session_id: str, part_number: int, checksum_sha256_base64: str, size: int
    ) -> PresignedUpload:
        reply = self._remote.json(
            grant=grant,
            resource_id=upload_session_id,
            path_parameters=(("partNumber", str(part_number)),),
            payload=_bound(grant, {"checksumSha256Base64": checksum_sha256_base64, "contentLength": size}),
        )
        return _read(_PresignedReply, _PRESIGNED, reply)

    def complete_upload_session(
        self, *, grant: SpaceGrant, upload_session_id: str, parts: tuple[UploadedPart, ...] | None
    ) -> UploadSessionChange:
        body: dict[str, JsonValue] = {} if parts is None else {"parts": [_part(part) for part in parts]}
        reply = self._remote.json(grant=grant, resource_id=upload_session_id, payload=_bound(grant, body))
        return _read(_SessionChangeReply, _SESSION_CHANGE, reply)

    def abort_upload_session(self, *, grant: SpaceGrant, upload_session_id: str) -> UploadSessionChange:
        reply = self._remote.json(grant=grant, resource_id=upload_session_id, payload=_bound(grant, {}))
        return _read(_SessionChangeReply, _SESSION_CHANGE, reply)

    def upload_small_file(self, *, grant: SpaceGrant, upload_session_id: str, body: bytes) -> UploadSessionChange:
        reply = self._files.binary(grant=grant, resource_id=upload_session_id, body=body)
        return _read(_SessionChangeReply, _SESSION_CHANGE, reply)

    def create_document(self, *, grant: SpaceGrant, file: UploadedDocumentFile) -> DocumentUploadAccepted:
        reply = self._files.multipart(
            grant=grant,
            file=KnowledgeFSRemoteMultipartFile(filename=file.filename, content_type=file.content_type, body=file.body),
        )
        return _read(_DocumentUploadReply, _DOCUMENT_UPLOAD, reply)


class FileServiceStagedFileStore:
    def __init__(self, *, files: UploadFileCreator) -> None:
        self._files = files

    def store(
        self, *, workspace_id: str, account_id: str, file_name: str, content_type: str, body: bytes, size_limit_mb: int
    ) -> StoredFile:
        try:
            stored = self._files.upload_file(
                filename=file_name,
                content=body,
                mimetype=content_type,
                actor=FileUploadActor(id=account_id, creator_role=CreatorUserRole.ACCOUNT),
                tenant_id=workspace_id,
                default_file_size_limit=size_limit_mb,
            )
        except FileTooLargeError as error:
            raise KnowledgeFSStagedUploadTooLargeError("KnowledgeFS staged upload is too large") from error
        # The file service reports a name or content it refuses as ValueError or a missing file.
        except (BlockedFileExtensionError, UnsupportedFileTypeError, ValueError, FileNotFoundError) as error:
            raise KnowledgeFSStagedUploadInvalidError("KnowledgeFS staged upload is invalid") from error
        return StoredFile(id=stored.id, name=stored.name, key=stored.key, mime_type=stored.mime_type, size=stored.size)


def _verdict(outcome: ScanOutcome) -> ScanVerdict:
    return ScanVerdict(
        allowed=outcome.allowed,
        error_code=outcome.code.value if outcome.code else None,
        message=outcome.describe(),
        details=outcome.to_error(),
    )


class FileScans(Protocol):
    """The two scans an upload needs from Dify's malware scan service."""

    def scan_upload_file(
        self, *, tenant_id: str, upload_file_id: str, scope: ScanScope, wait_for_result: bool = True
    ) -> ScanOutcome: ...

    def scan_content(
        self, *, tenant_id: str, scope: ScanScope, file_name: str, mime_type: str, content: bytes
    ) -> ScanOutcome: ...


class FileScanUploadScanner:
    def __init__(self, *, load_scans: Callable[[], FileScans]) -> None:
        # Loaded per call, as the scan service reads its policies through a fresh session factory.
        self._load_scans = load_scans

    def scan_stored_file(self, *, workspace_id: str, control_space_id: str, upload_file_id: str) -> ScanVerdict:
        outcome = self._load_scans().scan_upload_file(
            tenant_id=workspace_id,
            upload_file_id=upload_file_id,
            scope=ScanScope(SCOPE_KNOWLEDGE_FS_SPACE, control_space_id),
            # Inside a web request: one attempt, a running scan is answered as retryable.
            wait_for_result=False,
        )
        return _verdict(outcome)

    def scan_content(
        self, *, workspace_id: str, control_space_id: str, file_name: str, content_type: str, body: bytes
    ) -> ScanVerdict:
        outcome = self._load_scans().scan_content(
            tenant_id=workspace_id,
            scope=ScanScope(SCOPE_KNOWLEDGE_FS_SPACE, control_space_id),
            file_name=file_name,
            mime_type=content_type,
            content=body,
        )
        return _verdict(outcome)


class AdoptingKnowledgeObjectStore:
    def __init__(self, *, object_storage: KnowledgeFSObjectStorageService) -> None:
        self._object_storage = object_storage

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
        # Where KnowledgeFS looks for the source file of an upload session.
        key = (
            f"namespaces/{quote(workspace_id, safe='')}/spaces/{quote(knowledge_space_id, safe='')}"
            f"/uploads/{quote(upload_session_id, safe='')}/source"
        )
        self._object_storage.adopt_upload_file(
            key=key,
            source_path=source_key,
            tenant_id=workspace_id,
            size_bytes=size_bytes,
            checksum_sha256_base64=checksum_sha256_base64,
            content_type=content_type,
            metadata={
                "checksum_sha256_base64": checksum_sha256_base64,
                "knowledge_space_id": knowledge_space_id,
                "tenant_id": workspace_id,
                "upload_session_id": upload_session_id,
            },
        )


class FeatureServiceUploadSizeLimits:
    def __init__(self, *, knowledge_file_size_limit: Callable[[str], int]) -> None:
        self._knowledge_file_size_limit = knowledge_file_size_limit

    def knowledge_file_size_limit_mb(self, workspace_id: str) -> int:
        return self._knowledge_file_size_limit(workspace_id)
