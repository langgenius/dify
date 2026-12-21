"""Errors and image-reference values shared across KnowledgeFS capability boundaries."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

QUERY_IMAGE_MAX_COUNT = 4
QUERY_IMAGE_MAX_TOTAL_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class KnowledgeFSFailure:
    """A failure KnowledgeFS reported under its public error contract, already made safe to show.

    ``details`` is that contract's documented shape, with its camelCase keys, passed to clients as is.
    """

    code: str
    message: str
    details: Mapping[str, object]


class KnowledgeFSError(Exception):
    """Base of the failures KnowledgeFS use cases report to their callers."""


class KnowledgeFSSpaceNotFoundError(KnowledgeFSError):
    """The Agent Knowledge Base does not exist or is not visible to the caller."""


class KnowledgeFSAccessDeniedError(KnowledgeFSError):
    """The caller can see the Agent Knowledge Base but may not run this operation on it."""


class KnowledgeFSRemoteReplyInvalidError(KnowledgeFSError):
    """KnowledgeFS answered with a body that does not match the operation's contract."""


class KnowledgeFSAppAdmissionError(RuntimeError):
    """The app is not explicitly bound to an enabled KnowledgeFS channel."""


class KnowledgeFSAppBindingNotEnabledError(KnowledgeFSAppAdmissionError):
    """The requested app binding is missing, revoked, or outside the caller scope."""


class KnowledgeFSAppChannelDisabledError(KnowledgeFSAppAdmissionError):
    """The requested app caller channel is disabled for the control-space."""


class KnowledgeFSAppSpaceUnavailableError(KnowledgeFSAppAdmissionError):
    """The bound control-space is not active and provisioned for product traffic."""


class KnowledgeFSAppAuthorizationNotReadyError(KnowledgeFSAppAdmissionError):
    """Required local authorization policy or revision state is unavailable."""


class KnowledgeFSAppBindingManagementError(RuntimeError):
    """An app binding cannot be created or changed safely."""


class KnowledgeFSProductRemoteError(RuntimeError):
    """KnowledgeFS could not provide an authoritative product response."""

    def __init__(
        self,
        message: str,
        *,
        failure: KnowledgeFSFailure | None = None,
    ) -> None:
        super().__init__(message)
        self.failure = failure


class KnowledgeFSProductResourceNotFoundError(KnowledgeFSProductRemoteError):
    """KnowledgeFS authoritatively reported that an authorized child resource is absent."""


class KnowledgeFSOperationUnavailableError(RuntimeError):
    """The operation is disabled or unavailable in the Dify/KFS/Capability deployment."""


class KnowledgeFSProductRequestRejectedError(RuntimeError):
    """A bounded product request was rejected locally or by authoritative KFS validation."""

    def __init__(
        self,
        *,
        status_code: Literal[400, 403, 409, 413, 422, 429, 503, 504],
        violations: list[dict[str, str | int | float | list[str]]] | None = None,
        failure: KnowledgeFSFailure | None = None,
    ) -> None:
        super().__init__(f"KnowledgeFS rejected the product request with HTTP {status_code}")
        self.status_code = status_code
        self.violations = violations
        self.failure = failure


class KnowledgeFSQueryImageError(ValueError):
    """A safe validation error raised before query model or retrieval work starts."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class KnowledgeFSWorkflowQueryImageReference:
    """One workflow-authorized Dify file reference safe to forward through KnowledgeFS."""

    upload_file_id: str
    access_grant: str = field(repr=False)
    byte_size: int
    mime_type: str


class KnowledgeFSProductNotFoundError(RuntimeError):
    """A missing and an unauthorized control-space deliberately share one error."""


class KnowledgeFSRevocationCommandError(RuntimeError):
    """A revoke command could not be bound to exact durable authorization state."""


class KnowledgeFSSpaceTagValidationError(ValueError):
    """The requested tag set is invalid for the tenant or resource type."""
