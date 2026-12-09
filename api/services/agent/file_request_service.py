"""Authorize Agent CLI file requests before allocating signed, origin-free URIs."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from services.file_request_service import DownloadFileRequestResult
    from services.plugin_file_upload_service import PluginUploadUserFrom


class AgentFileTenantNotFoundError(Exception):
    """The requested tenant is unavailable."""


class AgentFileUploadOwnerNotFoundError(Exception):
    """The upload owner cannot be resolved or the URI cannot be signed."""


class AgentFileDownloadUnavailableError(Exception):
    """The requested file cannot be resolved into an accessible download URI."""


class _SignUpload(Protocol):
    def __call__(
        self,
        *,
        filename: str,
        mimetype: str,
        tenant_id: str,
        user_id: str,
        conversation_id: str | None,
        user_from: PluginUploadUserFrom,
        max_size: int | None,
    ) -> str:
        """Sign an origin-free upload URI for the resolved owner."""
        ...


class _DownloadFiles(Protocol):
    def __call__(
        self,
        *,
        tenant_id: str,
        user_id: str,
        user_from: str,
        invoke_from: str,
        file_mapping: Mapping[str, object],
    ) -> DownloadFileRequestResult:
        """Reconstruct the file under its caller scope and return signed metadata."""
        ...


class AgentFileRequestService:
    """Coordinate tenant and owner resolution with the shared file-signing runtime."""

    def __init__(
        self,
        *,
        resolve_tenant_id: Callable[[str], str | None],
        account_is_member: Callable[[str, str], bool],
        resolve_end_user_id: Callable[[str, str | None], str],
        sign_upload: _SignUpload,
        download_files: _DownloadFiles,
    ) -> None:
        """Accept capabilities that resolve owner facts and sign files without leaking sessions."""
        self._resolve_tenant_id = resolve_tenant_id
        self._account_is_member = account_is_member
        self._resolve_end_user_id = resolve_end_user_id
        self._sign_upload = sign_upload
        self._download_files = download_files

    def request_upload(
        self,
        *,
        tenant_id: str,
        user_id: str,
        user_from: PluginUploadUserFrom,
        filename: str,
        mimetype: str,
        conversation_id: str | None,
        max_size: int,
    ) -> str:
        """Check tenant and resolve its owner before allocating an origin-free signed upload URI.

        Sign with the persisted tenant identifier, as opposed to the supplied
        identifier. A missing user source retains the legacy end-user lookup.
        Only a tenant member may use an Account owner; other requests resolve their tenant's
        EndUser. An absent conversation means the upload has no conversation
        association. Tenant/owner failures prevent signing; signer ValueErrors
        retain the legacy upload-owner error.
        """
        resolved_tenant_id = self._resolve_tenant_id(tenant_id)
        if resolved_tenant_id is None:
            raise AgentFileTenantNotFoundError("tenant not found")
        try:
            if user_from == "account":
                if not self._account_is_member(resolved_tenant_id, user_id):
                    raise AgentFileUploadOwnerNotFoundError("account not found")
                owner_id = user_id
            else:
                owner_id = self._resolve_end_user_id(resolved_tenant_id, user_id)
            return self._sign_upload(
                filename=filename,
                mimetype=mimetype,
                tenant_id=resolved_tenant_id,
                user_id=owner_id,
                conversation_id=conversation_id,
                user_from=user_from,
                max_size=max_size,
            )
        except ValueError as exc:
            raise AgentFileUploadOwnerNotFoundError(str(exc)) from exc

    def request_download(
        self,
        *,
        tenant_id: str,
        user_id: str,
        user_from: str,
        invoke_from: str,
        file_mapping: Mapping[str, object],
    ) -> DownloadFileRequestResult:
        """Check tenant before resolving the file within the runtime's caller scope.

        Return detached metadata with an origin-free signed URI; callers select
        the network origin. A missing tenant prevents file access. Preserve
        the requested tenant identifier in the legacy scoped download call;
        runtime ValueErrors report inaccessible files.
        """
        if self._resolve_tenant_id(tenant_id) is None:
            raise AgentFileTenantNotFoundError("tenant not found")
        try:
            return self._download_files(
                tenant_id=tenant_id,
                user_id=user_id,
                user_from=user_from,
                invoke_from=invoke_from,
                file_mapping=file_mapping,
            )
        except ValueError as exc:
            raise AgentFileDownloadUnavailableError(str(exc)) from exc
