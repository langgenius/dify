"""Uploads use cases: stage a file, claim it into a knowledge base, and drive upload sessions.

Every console method takes the caller's ``RequestContext``. A refused authorization raises the
shared space access errors before anything is forwarded; KnowledgeFS refusals and unreadable
replies raise the shared KnowledgeFS errors.

A request that carries a file is held in memory, so it is read only once the process admitted
its largest possible size, and its grant is renewed around the read: reading a slow upload can
outlast a grant issued before it.
"""

from base64 import b64encode
from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256

from domain.knowledge_fs.staged_upload import (
    STAGED_UPLOAD_TTL,
    StagedUploadAbortStep,
    StagedUploadClaimStep,
    StagedUploadFinishStep,
    document_content_type,
)
from machinery.context import RequestContext
from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSRemoteReplyInvalidError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.operations import KnowledgeFSOperation
from services.knowledge_fs.space_access.contracts import SpaceAccess, SpaceGrant
from services.knowledge_fs.uploads.contracts import (
    ClaimedDocument,
    CreatedUploadSession,
    DocumentFileReader,
    DocumentUploadAccepted,
    KnowledgeFSUploadSessionMode,
    KnowledgeObjectStore,
    NewStagedUpload,
    NewUploadSession,
    PresignedUpload,
    SmallFileReader,
    StagedFileStore,
    StagedUpload,
    StagedUploadClaim,
    StagedUploadStore,
    UploadAdmission,
    UploadedDocumentFile,
    UploadedPart,
    UploadScanner,
    UploadSessionChange,
    UploadsGateway,
    UploadSizeLimits,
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

# A grant with less time left than this is renewed before a buffered upload is read or forwarded.
_GRANT_MIN_REMAINING = timedelta(seconds=15)
_FAILURE_CODE_MAX_LENGTH = 128
# Errors that wrap the error the claim failed with before they existed; the failure code keeps
# naming the wrapped error, as staged-upload rows always recorded it.
_WRAPPING_ERRORS = (
    KnowledgeFSSpaceNotFoundError,
    KnowledgeFSAccessDeniedError,
    KnowledgeFSRemoteReplyInvalidError,
    UploadSessionRequestInvalidError,
)


def claim_failure_code(error: Exception) -> str:
    """The failure code a staged upload records when its claim fails with ``error``.

    A scan refusal records the scan's reason when it names one; a wrapping error records the
    class name of the error it wraps; anything else records its own class name. At most 128
    characters.
    """
    if isinstance(error, KnowledgeFSStagedUploadScanBlockedError) and error.verdict.error_code:
        code = error.verdict.error_code
    elif isinstance(error, _WRAPPING_ERRORS) and isinstance(error.__cause__, Exception):
        code = type(error.__cause__).__name__
    else:
        code = type(error).__name__
    return code[:_FAILURE_CODE_MAX_LENGTH]


class UploadsService:
    def __init__(
        self,
        *,
        space_access: SpaceAccess,
        gateway: UploadsGateway,
        staged_uploads: StagedUploadStore,
        files: StagedFileStore,
        scanner: UploadScanner,
        objects: KnowledgeObjectStore,
        admission: UploadAdmission,
        size_limits: UploadSizeLimits,
        clock: Callable[[], datetime],
    ) -> None:
        """``clock`` returns the current time in UTC, with its time zone."""
        self._space_access = space_access
        self._gateway = gateway
        self._staged_uploads = staged_uploads
        self._files = files
        self._scanner = scanner
        self._objects = objects
        self._admission = admission
        self._size_limits = size_limits
        self._clock = clock

    def stage_upload(self, *, context: RequestContext, read_file: DocumentFileReader) -> StagedUpload:
        """Read the request's file within the workspace's file size limit and stage it.

        Raises ``UploadRequestTooLargeError`` before reading when the workspace may upload no
        bytes at all, the reader's errors, and the errors of ``stage``.
        """
        size_limit_mb = self._size_limits.knowledge_file_size_limit_mb(context.active_workspace_id)
        max_bytes = size_limit_mb * 1024 * 1024
        if max_bytes < 1:
            raise UploadRequestTooLargeError("The workspace may not upload files")
        with self._admission.admit(reserved_bytes=max_bytes):
            file = read_file(max_bytes)
            return self._stage(context=context, file=file, size_limit_mb=size_limit_mb)

    def stage(self, *, context: RequestContext, file: UploadedDocumentFile) -> StagedUpload:
        """Stage a file already in memory for the caller, within the workspace's file size limit.

        The file's extension decides its stored content type; the declared one is ignored. Raises
        ``KnowledgeFSStagedUploadInvalidError`` for an empty file or a type a knowledge base does
        not accept, ``KnowledgeFSStagedUploadTooLargeError`` above the limit. Storage failures
        pass through, and a row that cannot be saved leaves no stored file behind.
        """
        size_limit_mb = self._size_limits.knowledge_file_size_limit_mb(context.active_workspace_id)
        return self._stage(context=context, file=file, size_limit_mb=size_limit_mb)

    def claim(self, *, context: RequestContext, control_space_id: str, upload_id: str) -> ClaimedDocument:
        """Move one of the caller's staged files into the control space's knowledge base.

        Safe to repeat: a claim that stopped half way resumes from its upload session, and a
        finished claim answers with its result. The file is scanned before KnowledgeFS learns of
        it, in one attempt; a scan still running is refused as retryable.

        Raises ``KnowledgeFSStagedUploadNotFoundError`` for a missing, discarded or expired
        upload or an inactive control space, ``KnowledgeFSStagedUploadConflictError`` when the
        upload belongs to another knowledge base or the claim changed under it,
        ``KnowledgeFSStagedUploadScanBlockedError`` when the scan refuses the file, and
        ``KnowledgeFSStagedUploadInvalidError`` when KnowledgeFS asks for a multipart upload.
        Any failure after the claim began is recorded on the row before it is raised.
        """
        workspace_id, account_id = context.active_workspace_id, context.account_id
        beginning = self._staged_uploads.begin_claim(
            workspace_id=workspace_id,
            account_id=account_id,
            upload_id=upload_id,
            control_space_id=control_space_id,
            now=self._clock(),
        )
        match beginning.step:
            case StagedUploadClaimStep.REPLAY:
                upload = beginning.upload
                return _claimed(upload.id, upload.document_asset_id, upload.compilation_job_id)
            case StagedUploadClaimStep.OTHER_SPACE:
                raise KnowledgeFSStagedUploadConflictError("KnowledgeFS staged upload belongs to another Space")
            case StagedUploadClaimStep.EXPIRE | StagedUploadClaimStep.ENDED:
                raise KnowledgeFSStagedUploadNotFoundError("KnowledgeFS staged upload has expired")
            case StagedUploadClaimStep.RESUME | StagedUploadClaimStep.START:
                upload = beginning.upload
        try:
            return self._carry_out_claim(context=context, control_space_id=control_space_id, upload=upload)
        except Exception as error:
            self._staged_uploads.record_claim_failure(
                workspace_id=workspace_id,
                account_id=account_id,
                upload_id=upload.id,
                error_code=claim_failure_code(error),
            )
            raise

    def abort_staged_upload(self, *, context: RequestContext, upload_id: str) -> None:
        """Discard one of the caller's staged files; discarding it again does nothing.

        Raises ``KnowledgeFSStagedUploadNotFoundError`` when the caller has no such upload, and
        ``KnowledgeFSStagedUploadConflictError`` once a claim began: a claimed file is deleted as
        a document, and a claim in progress is settled by retrying it.
        """
        step = self._staged_uploads.abort(
            workspace_id=context.active_workspace_id, account_id=context.account_id, upload_id=upload_id
        )
        match step:
            case None:
                raise KnowledgeFSStagedUploadNotFoundError("KnowledgeFS staged upload was not found")
            case StagedUploadAbortStep.CLAIMED:
                raise KnowledgeFSStagedUploadConflictError("Claimed KnowledgeFS uploads must be deleted as documents")
            case StagedUploadAbortStep.CLAIMING:
                raise KnowledgeFSStagedUploadConflictError("KnowledgeFS staged upload is being claimed")
            case StagedUploadAbortStep.PREPARED:
                raise KnowledgeFSStagedUploadConflictError(
                    "Prepared KnowledgeFS staged upload can only be resolved by retrying its claim"
                )
            case StagedUploadAbortStep.ABORT | StagedUploadAbortStep.ALREADY_ENDED:
                return

    def expire_staged_uploads(self, *, limit: int) -> int:
        """Remove the files of at most ``limit`` staged uploads whose time ran out before any claim opened a session.

        Returns how many uploads expired. KnowledgeFS cleans up after an upload session itself.
        """
        return self._staged_uploads.expire_unclaimed(now=self._clock(), limit=limit)

    def create_document(
        self, *, context: RequestContext, control_space_id: str, read_file: DocumentFileReader
    ) -> DocumentUploadAccepted:
        """Upload a file sent in this request straight into the knowledge base.

        The file is scanned before it is checked and forwarded. Raises the reader's errors,
        ``KnowledgeFSStagedUploadScanBlockedError`` when the scan refuses the file,
        ``UploadRequestMalformedError`` for a file without name, type or bytes, and
        ``UploadRequestTooLargeError`` above the operation's limit.
        """
        operation = KnowledgeFSOperation.CREATE_DOCUMENT
        grant = self._grant(context, control_space_id, operation)
        max_bytes = self._gateway.max_body_bytes(operation)
        with self._admission.admit(reserved_bytes=max_bytes):
            grant = self._fresh(grant, context, control_space_id)
            file = read_file(max_bytes)
            verdict = self._scanner.scan_content(
                workspace_id=context.active_workspace_id,
                control_space_id=control_space_id,
                file_name=file.filename,
                content_type=file.content_type,
                body=file.body,
            )
            if not verdict.allowed:
                raise KnowledgeFSStagedUploadScanBlockedError(verdict)
            if not file.filename or not file.content_type or not file.body:
                raise UploadRequestMalformedError("KnowledgeFS document upload is incomplete")
            if len(file.body) > max_bytes:
                raise UploadRequestTooLargeError("KnowledgeFS document upload is too large")
            grant = self._fresh(grant, context, control_space_id)
            return self._gateway.create_document(grant=grant, file=file)

    def create_upload_session(
        self, *, context: RequestContext, control_space_id: str, upload: NewUploadSession, idempotency_key: str
    ) -> CreatedUploadSession:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.CREATE_UPLOAD_SESSION)
        return self._gateway.create_upload_session(grant=grant, upload=upload, idempotency_key=idempotency_key)

    def presign_upload_session_part(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        upload_session_id: str,
        part_number: int,
        checksum_sha256_base64: str,
        size: int,
    ) -> PresignedUpload:
        grant = self._grant(
            context, control_space_id, KnowledgeFSOperation.PRESIGN_UPLOAD_SESSION_PART, upload_session_id
        )
        return self._gateway.presign_upload_session_part(
            grant=grant,
            upload_session_id=upload_session_id,
            part_number=part_number,
            checksum_sha256_base64=checksum_sha256_base64,
            size=size,
        )

    def complete_upload_session(
        self,
        *,
        context: RequestContext,
        control_space_id: str,
        upload_session_id: str,
        parts: tuple[UploadedPart, ...] | None,
    ) -> UploadSessionChange:
        """Complete the session; ``parts`` lists the parts of a multipart upload and is ``None`` otherwise."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.COMPLETE_UPLOAD_SESSION, upload_session_id)
        return self._gateway.complete_upload_session(grant=grant, upload_session_id=upload_session_id, parts=parts)

    def abort_upload_session(
        self, *, context: RequestContext, control_space_id: str, upload_session_id: str
    ) -> UploadSessionChange:
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.ABORT_UPLOAD_SESSION, upload_session_id)
        return self._gateway.abort_upload_session(grant=grant, upload_session_id=upload_session_id)

    def upload_small_file(
        self, *, context: RequestContext, control_space_id: str, upload_session_id: str, read_body: SmallFileReader
    ) -> UploadSessionChange:
        """Send the bytes of a small file through the session, for clients that cannot reach object storage.

        Raises the reader's errors, ``UploadRequestMalformedError`` for an empty body and
        ``UploadRequestTooLargeError`` above the operation's limit.
        """
        operation = KnowledgeFSOperation.UPLOAD_SMALL_FILE
        grant = self._grant(context, control_space_id, operation, upload_session_id)
        max_bytes = self._gateway.max_body_bytes(operation)
        with self._admission.admit(reserved_bytes=max_bytes):
            grant = self._fresh(grant, context, control_space_id, upload_session_id)
            body = read_body(max_bytes)
            if not body:
                raise UploadRequestMalformedError("KnowledgeFS small-file upload is empty")
            if len(body) > max_bytes:
                raise UploadRequestTooLargeError("KnowledgeFS small-file upload is too large")
            grant = self._fresh(grant, context, control_space_id, upload_session_id)
            return self._gateway.upload_small_file(grant=grant, upload_session_id=upload_session_id, body=body)

    def _stage(self, *, context: RequestContext, file: UploadedDocumentFile, size_limit_mb: int) -> StagedUpload:
        if not file.body:
            raise KnowledgeFSStagedUploadInvalidError("KnowledgeFS staged upload is empty")
        content_type = document_content_type(file.filename)
        if content_type is None:
            raise KnowledgeFSStagedUploadInvalidError("KnowledgeFS staged upload is invalid")
        checksum = b64encode(sha256(file.body).digest()).decode()
        stored = self._files.store(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            file_name=file.filename,
            content_type=content_type,
            body=file.body,
            size_limit_mb=size_limit_mb,
        )
        return self._staged_uploads.add(
            NewStagedUpload(
                workspace_id=context.active_workspace_id,
                account_id=context.account_id,
                file=stored,
                content_type=stored.mime_type or content_type,
                checksum_sha256_base64=checksum,
                expires_at=self._clock() + STAGED_UPLOAD_TTL,
            )
        )

    def _carry_out_claim(
        self, *, context: RequestContext, control_space_id: str, upload: StagedUploadClaim
    ) -> ClaimedDocument:
        workspace_id, account_id = context.active_workspace_id, context.account_id
        verdict = self._scanner.scan_stored_file(
            workspace_id=workspace_id, control_space_id=control_space_id, upload_file_id=upload.upload_file_id
        )
        if not verdict.allowed:
            raise KnowledgeFSStagedUploadScanBlockedError(verdict)
        upload_session_id, knowledge_space_id = upload.upload_session_id, upload.knowledge_space_id
        if upload_session_id is None:
            upload_session_id, knowledge_space_id = self._open_upload_session(
                context=context, control_space_id=control_space_id, upload=upload
            )
        if knowledge_space_id is None:
            raise KnowledgeFSStagedUploadConflictError("KnowledgeFS staged upload session is incomplete")
        self._objects.adopt(
            workspace_id=workspace_id,
            knowledge_space_id=knowledge_space_id,
            upload_session_id=upload_session_id,
            source_key=upload.upload_file_key,
            size_bytes=upload.size_bytes,
            checksum_sha256_base64=upload.checksum_sha256_base64,
            content_type=upload.content_type,
        )
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.COMPLETE_UPLOAD_SESSION, upload_session_id)
        completed = self._gateway.complete_upload_session(
            grant=grant, upload_session_id=upload_session_id, parts=None
        ).session
        if not completed.document_asset_id or not completed.compilation_job_id:
            raise KnowledgeFSStagedUploadConflictError("KnowledgeFS upload completion is incomplete")
        finish = self._staged_uploads.finish_claim(
            workspace_id=workspace_id,
            account_id=account_id,
            upload_id=upload.id,
            document_asset_id=completed.document_asset_id,
            compilation_job_id=completed.compilation_job_id,
            now=self._clock(),
        )
        if finish is None:
            raise KnowledgeFSStagedUploadNotFoundError("KnowledgeFS staged upload was not found")
        if finish.step is StagedUploadFinishStep.CHANGED:
            raise KnowledgeFSStagedUploadConflictError("KnowledgeFS staged upload claim changed")
        return _claimed(upload.id, finish.document_asset_id, finish.compilation_job_id)

    def _open_upload_session(
        self, *, context: RequestContext, control_space_id: str, upload: StagedUploadClaim
    ) -> tuple[str, str]:
        """Open the upload session of a claim and remember it on the row; returns its id and knowledge base."""
        grant = self._grant(context, control_space_id, KnowledgeFSOperation.CREATE_UPLOAD_SESSION)
        created = self._gateway.create_upload_session(
            grant=grant,
            upload=NewUploadSession(
                checksum_sha256_base64=upload.checksum_sha256_base64,
                content_type=upload.content_type,
                expected_size_bytes=upload.size_bytes,
                file_name=upload.file_name,
            ),
            # One key per staged upload: a retried claim reopens the same session.
            idempotency_key=f"staged-upload:{upload.id}",
        )
        if created.session.mode is KnowledgeFSUploadSessionMode.MULTIPART:
            raise KnowledgeFSStagedUploadInvalidError(
                "KnowledgeFS staged uploads do not use multipart object credentials"
            )
        knowledge_space_id = self._staged_uploads.active_knowledge_space_id(
            workspace_id=context.active_workspace_id, control_space_id=control_space_id
        )
        if knowledge_space_id is None:
            raise KnowledgeFSStagedUploadNotFoundError("KnowledgeFS Space is not active")
        recorded = self._staged_uploads.record_upload_session(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            upload_id=upload.id,
            control_space_id=control_space_id,
            knowledge_space_id=knowledge_space_id,
            upload_session_id=created.session.id,
        )
        if not recorded:
            raise KnowledgeFSStagedUploadConflictError("KnowledgeFS staged upload claim changed")
        return created.session.id, knowledge_space_id

    def _grant(
        self,
        context: RequestContext,
        control_space_id: str,
        operation: KnowledgeFSOperation,
        resource_id: str | None = None,
    ) -> SpaceGrant:
        return self._space_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            operation=operation,
            resource_id=resource_id,
        )

    def _fresh(
        self, grant: SpaceGrant, context: RequestContext, control_space_id: str, resource_id: str | None = None
    ) -> SpaceGrant:
        """Return ``grant``, or a renewal under the same trace when it is about to run out."""
        if grant.expires_at - self._clock() > _GRANT_MIN_REMAINING:
            return grant
        return self._space_access.authorize(
            workspace_id=context.active_workspace_id,
            account_id=context.account_id,
            control_space_id=control_space_id,
            operation=grant.operation,
            resource_id=resource_id,
            trace_id=grant.trace_id,
        )


def _claimed(upload_id: str, document_asset_id: str | None, compilation_job_id: str | None) -> ClaimedDocument:
    """The answer to a finished claim; a claimed row that names no documents is a conflict."""
    if not document_asset_id or not compilation_job_id:
        raise KnowledgeFSStagedUploadConflictError("KnowledgeFS staged upload completion is incomplete")
    return ClaimedDocument(
        upload_id=upload_id, document_asset_id=document_asset_id, compilation_job_id=compilation_job_id
    )
