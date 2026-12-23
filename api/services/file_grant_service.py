from __future__ import annotations

import base64
import hashlib
from collections.abc import Sequence
from typing import IO, Protocol
from uuid import UUID

from services.entities.file_grant_entities import (
    FileContent,
    FileContentClaims,
    FileContentRecord,
    FileGrantClaims,
    FileGrantContext,
    FileGrantOwnerRequest,
    FileGrantOwnerResult,
    FileKind,
    FileRef,
    GatewayUploadGrantClaims,
    RemoteFile,
    ResolvedFile,
    ResolvedFileAccess,
    StoredProducedFile,
    StoredUpload,
)
from services.errors.file_grant import (
    AppNotFoundError,
    EndUserNotFoundError,
    InvalidFileGrantError,
    InvalidSubjectError,
    RemoteFileUnavailableError,
    TooManyFileRefsError,
)

# One resolve batch can carry Enterprise's 100 required and 100 optional refs.
MAX_FILE_GRANT_REFS = 200
MAX_RUN_USER_BYTES = 512
RUN_CREATOR_SERVICE_API_USER = "service_api_user"
# Go's strings.TrimSpace uses Unicode White_Space, excluding Python's extra U+001C–U+001F.
_GO_WHITESPACE = (
    "\t\n\v\f\r \u0085\u00a0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)


class FileGrantRepository(Protocol):
    def get_or_create_subject(
        self,
        *,
        tenant_id: str,
        app_id: str,
        session_id: str,
        external_user_id: str,
        is_anonymous: bool,
    ) -> str | None: ...

    def get_subject(
        self,
        *,
        tenant_id: str,
        app_id: str,
        session_id: str,
    ) -> str | None: ...

    def resolve_owned_files(
        self,
        *,
        context: FileGrantContext,
        refs: Sequence[FileRef],
    ) -> list[ResolvedFile | None]: ...

    def get_owned_content_record(
        self,
        *,
        context: FileGrantContext,
        file_id: str,
        kind: FileKind,
    ) -> FileContentRecord | None: ...


class FileGrantFiles(Protocol):
    def store_upload_stream(
        self,
        *,
        context: FileGrantContext,
        filename: str,
        stream: IO[bytes],
        mimetype: str,
    ) -> StoredUpload: ...

    def store_upload(
        self,
        *,
        context: FileGrantContext,
        filename: str,
        content: bytes,
        mimetype: str,
        source_url: str = "",
    ) -> StoredUpload: ...

    def store_produced(
        self,
        *,
        context: FileGrantContext,
        filename: str | None,
        stream: IO[bytes],
        mimetype: str,
    ) -> StoredProducedFile: ...

    def open_content(self, record: FileContentRecord) -> FileContent: ...


class FileGrantTokens(Protocol):
    def decode_grant(self, token: str) -> FileGrantClaims | None: ...

    def decode_upload_grant(self, token: str) -> FileGrantClaims | GatewayUploadGrantClaims | None: ...

    def issue_content_urls(self, *, context: FileGrantContext, file_id: str, kind: FileKind) -> tuple[str, str]: ...

    def decode_content_token(self, token: str) -> FileContentClaims | None: ...


class FileGrantRemoteFiles(Protocol):
    def fetch(self, url: str) -> RemoteFile | None: ...


class FileGrantService:
    def __init__(
        self,
        *,
        repository: FileGrantRepository,
        files: FileGrantFiles,
        tokens: FileGrantTokens,
        remote_files: FileGrantRemoteFiles,
    ) -> None:
        self._repository = repository
        self._files = files
        self._tokens = tokens
        self._remote_files = remote_files

    @staticmethod
    def session_id_for_subject(subject: str) -> str:
        digest = hashlib.sha256(subject.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    @staticmethod
    def validate_subject(subject: str) -> None:
        if not subject.strip() or "\x00" in subject:
            raise InvalidSubjectError()

    @staticmethod
    def validate_run_user(user: str) -> None:
        """Reject blank, oversized or NUL-containing users without changing accepted text."""
        if not user.strip(_GO_WHITESPACE) or "\x00" in user or len(user.encode("utf-8")) > MAX_RUN_USER_BYTES:
            raise InvalidSubjectError()

    @staticmethod
    def encode_run_subject(*, environment_id: str, kind: str, subject_id: str) -> str:
        try:
            env_uuid = str(UUID(environment_id))
        except ValueError as exc:
            raise InvalidSubjectError() from exc
        buf = bytearray()
        for segment in (env_uuid, kind, subject_id):
            raw = segment.encode("utf-8")
            buf.extend(len(raw).to_bytes(4, "big"))
            buf.extend(raw)
        return base64.urlsafe_b64encode(bytes(buf)).decode("ascii").rstrip("=")

    def ensure_owner(self, request: FileGrantOwnerRequest) -> FileGrantOwnerResult:
        self.validate_subject(request.subject)
        end_user_id = self._repository.get_or_create_subject(
            tenant_id=request.tenant_id,
            app_id=request.app_id,
            session_id=self.session_id_for_subject(request.subject),
            external_user_id=request.subject[:255],
            is_anonymous=request.is_anonymous,
        )
        if end_user_id is None:
            raise AppNotFoundError(request.app_id)
        return FileGrantOwnerResult(end_user_id=end_user_id)

    def decode_grant(self, token: str) -> FileGrantClaims | None:
        return self._tokens.decode_grant(token)

    def decode_upload_grant(self, token: str) -> FileGrantClaims | GatewayUploadGrantClaims | None:
        return self._tokens.decode_upload_grant(token)

    def store_upload(
        self,
        *,
        claims: FileGrantClaims,
        filename: str,
        stream: IO[bytes],
        mimetype: str,
    ) -> tuple[StoredUpload, str]:
        """Materialize the grant owner, store the file and return its owner-bound URL."""
        context = self._materialize_context(claims)
        stored = self._files.store_upload_stream(
            context=context,
            filename=filename,
            stream=stream,
            mimetype=mimetype,
        )
        return self._with_upload_url(stored, context=context)

    def store_gateway_upload(
        self,
        *,
        claims: GatewayUploadGrantClaims,
        user: str,
        filename: str,
        stream: IO[bytes],
        mimetype: str,
    ) -> tuple[StoredUpload, str]:
        """Validate the gateway's raw user and store under its derived subject."""
        self.validate_run_user(user)
        subject = self.encode_run_subject(
            environment_id=claims.environment_id,
            kind=RUN_CREATOR_SERVICE_API_USER,
            subject_id=user,
        )
        resolved_claims = FileGrantClaims(
            tenant_id=claims.tenant_id,
            app_id=claims.app_id,
            subject=subject,
            is_anonymous=False,
            scopes=claims.scopes,
            exp=claims.exp,
        )
        return self.store_upload(
            claims=resolved_claims,
            filename=filename,
            stream=stream,
            mimetype=mimetype,
        )

    def store_remote_upload(self, *, claims: FileGrantClaims, url: str) -> tuple[StoredUpload, str]:
        """Store fetched bytes for the grant owner and return their owner-bound URL."""
        context = self._materialize_context(claims)
        remote_file = self._remote_files.fetch(url)
        if remote_file is None:
            raise RemoteFileUnavailableError(url)
        stored = self._files.store_upload(
            context=context,
            filename=remote_file.filename,
            content=remote_file.content,
            mimetype=remote_file.mimetype,
            source_url=url,
        )
        return self._with_upload_url(stored, context=context)

    def store_produced(
        self,
        *,
        claims: FileGrantClaims,
        filename: str | None,
        stream: IO[bytes],
        mimetype: str,
    ) -> tuple[StoredProducedFile, ResolvedFileAccess]:
        context = self._materialize_context(claims)
        stored = self._files.store_produced(
            context=context,
            filename=filename,
            stream=stream,
            mimetype=mimetype,
        )
        file = ResolvedFile(stored.id, FileKind.TOOL, stored.name, stored.size, "", stored.mime_type)
        return stored, self._with_access(file, context=context)

    def resolve_file_access(
        self,
        *,
        claims: FileGrantClaims,
        refs: Sequence[FileRef],
    ) -> list[ResolvedFileAccess | None]:
        """Resolve and sign owned refs without creating a missing owner or modifying files."""
        self._validate_ref_count(refs)
        context = self._resolve_existing_context(claims)
        return [
            self._with_access(file, context=context) if file is not None else None
            for file in self._repository.resolve_owned_files(context=context, refs=refs)
        ]

    def load_preview(
        self,
        *,
        claims: FileGrantClaims,
        file_id: str,
        kind: FileKind,
    ) -> FileContent | None:
        context = self._resolve_existing_context(claims)
        record = self._repository.get_owned_content_record(context=context, file_id=file_id, kind=kind)
        return self._files.open_content(record) if record is not None else None

    def load_content(self, *, token: str, requested_file_id: str) -> FileContent | None:
        """Open content only if the valid token's exact owner still owns the requested file."""
        claims = self._tokens.decode_content_token(token)
        if claims is None:
            raise InvalidFileGrantError()
        if claims.file_id != requested_file_id:
            return None
        context = FileGrantContext(claims.tenant_id, claims.app_id, claims.end_user_id)
        record = self._repository.get_owned_content_record(context=context, file_id=requested_file_id, kind=claims.kind)
        return self._files.open_content(record) if record is not None else None

    def _with_upload_url(self, upload: StoredUpload, *, context: FileGrantContext) -> tuple[StoredUpload, str]:
        """Sign the newly stored upload for the same owner used for storage."""
        external_url, _ = self._tokens.issue_content_urls(context=context, file_id=upload.id, kind=FileKind.UPLOAD)
        return upload, external_url

    def _materialize_context(self, claims: FileGrantClaims) -> FileGrantContext:
        self.validate_subject(claims.subject)
        end_user_id = self._repository.get_or_create_subject(
            tenant_id=claims.tenant_id,
            app_id=claims.app_id,
            session_id=self.session_id_for_subject(claims.subject),
            external_user_id=claims.subject[:255],
            is_anonymous=claims.is_anonymous,
        )
        if end_user_id is None:
            raise AppNotFoundError(claims.app_id)
        return FileGrantContext(claims.tenant_id, claims.app_id, end_user_id)

    def _resolve_existing_context(self, claims: FileGrantClaims) -> FileGrantContext:
        self.validate_subject(claims.subject)
        end_user_id = self._repository.get_subject(
            tenant_id=claims.tenant_id,
            app_id=claims.app_id,
            session_id=self.session_id_for_subject(claims.subject),
        )
        if end_user_id is None:
            raise EndUserNotFoundError(claims.subject)
        return FileGrantContext(claims.tenant_id, claims.app_id, end_user_id)

    def _with_access(self, file: ResolvedFile, *, context: FileGrantContext) -> ResolvedFileAccess:
        """Sign the resolved file under the context that owns it."""
        external_url, internal_url = self._tokens.issue_content_urls(context=context, file_id=file.id, kind=file.kind)
        return ResolvedFileAccess(file=file, external_url=external_url, internal_url=internal_url)

    @staticmethod
    def _validate_ref_count(refs: Sequence[FileRef]) -> None:
        if len(refs) > MAX_FILE_GRANT_REFS:
            raise TooManyFileRefsError(f"A file grant request may contain at most {MAX_FILE_GRANT_REFS} references.")


__all__ = [
    "MAX_FILE_GRANT_REFS",
    "MAX_RUN_USER_BYTES",
    "RUN_CREATOR_SERVICE_API_USER",
    "AppNotFoundError",
    "EndUserNotFoundError",
    "FileGrantService",
    "InvalidFileGrantError",
    "InvalidSubjectError",
    "RemoteFileUnavailableError",
    "TooManyFileRefsError",
]
