"""Stable, non-enumerating Console error contract for KnowledgeFS."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from http import HTTPStatus

from libs.exception import BaseHTTPException
from services.knowledge_fs.errors import (
    KnowledgeFSAccessDeniedError,
    KnowledgeFSFailure,
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRemoteError,
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSProductResourceNotFoundError,
    KnowledgeFSRemoteReplyInvalidError,
    KnowledgeFSSpaceNotFoundError,
)
from services.knowledge_fs.product_dto import KnowledgeFSPublicFailureResponse
from services.knowledge_fs_capability import KnowledgeFSCapabilityConfigurationError


class _PlainNotFoundHTTPError(BaseHTTPException):
    """A 404 that carries the generic body the console has always received for it."""

    error_code = "not_found"
    description = (
        "The requested URL was not found on the server. "
        "If you entered the URL manually please check your spelling and try again."
    )
    code = 404


class _PlainTooLargeHTTPError(BaseHTTPException):
    """A 413 that carries the generic body the console has always received for it."""

    error_code = "request_entity_too_large"
    description = "The data value transmitted exceeds the capacity limit."
    code = 413


class KnowledgeFSDisabledHTTPError(_PlainNotFoundHTTPError):
    """Agent Knowledge Base is switched off: its routes answer as if they did not exist."""


class _KnowledgeFSFailureHTTPError(BaseHTTPException):
    details_model = KnowledgeFSPublicFailureResponse

    def __init__(self, failure: KnowledgeFSFailure | None = None) -> None:
        super().__init__(failure.message if failure else None)
        if failure is not None and self.data is not None:
            details = dict(failure.details)
            self.data["details"] = details
            # Keep the legacy field for clients that do not consume the documented error details.
            self.data["failure"] = details


class KnowledgeFSSpaceNotFoundHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_space_not_found"
    description = "Agent Knowledge Base was not found."
    code = 404


class KnowledgeFSResourceNotFoundHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_resource_not_found"
    description = "Agent Knowledge Base resource was not found."
    code = 404


class KnowledgeFSOperationUnavailableHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_operation_unavailable"
    description = "Agent Knowledge Base operation is not available."
    code = 503


class KnowledgeFSUpstreamUnavailableHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_upstream_unavailable"
    description = "Agent Knowledge Base is unavailable."
    code = 503


class KnowledgeFSTimeoutHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_timeout"
    description = "Agent Knowledge Base request timed out."
    code = 504


class KnowledgeFSInvalidRequestHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_invalid_request"
    description = "Agent Knowledge Base request is invalid."
    code = 400


class KnowledgeFSAccessDeniedHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_access_denied"
    description = "Agent Knowledge Base operation is not allowed."
    code = 403


class KnowledgeFSConflictHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_conflict"
    description = "Agent Knowledge Base operation conflicts with the current resource state."
    code = 409


class KnowledgeFSRequestTooLargeHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_request_too_large"
    description = "Agent Knowledge Base request is too large."
    code = 413


class KnowledgeFSRequestRejectedHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_request_rejected"
    description = "Agent Knowledge Base request was rejected."
    code = 422


class KnowledgeFSRateLimitHTTPError(_KnowledgeFSFailureHTTPError):
    error_code = "knowledge_fs_rate_limit_exceeded"
    description = "Agent Knowledge Base request rate limit exceeded."
    code = 429


class KnowledgeFSPreviewJobNotFoundHTTPError(_PlainNotFoundHTTPError):
    """A datasource preview job is not one of the caller's, or it expired; answered as a plain 404."""


class KnowledgeFSPreviewUrlMissingHTTPError(BaseHTTPException):
    """A website preview names no URL to crawl."""

    error_code = "bad_request"
    description = "Website preview URL is required"
    code = 400


class KnowledgeFSCapabilityKeysUnavailableHTTPError(BaseHTTPException):
    """Capability signing is switched on but its keys are not configured."""

    error_code = "service_unavailable"
    description = "Agent Knowledge Base capability issuance is not configured"
    code = 503


class KnowledgeFSQueryImageNotFoundHTTPError(_PlainNotFoundHTTPError):
    """A query image is not an upload the caller can use; answered as a plain 404, as clients expect."""


class KnowledgeFSQueryImageTooLargeHTTPError(_PlainTooLargeHTTPError):
    """A query image is larger than the upload limit."""


class KnowledgeFSSpaceTagsInvalidHTTPError(BaseHTTPException):
    """A requested tag is not a knowledge tag of the workspace; the message says which rule failed."""

    error_code = "unprocessable_entity"
    code = 422


class KnowledgeFSMultimodalManifestNotFoundHTTPError(BaseHTTPException):
    error_code = "not_found"
    description = "Agent Knowledge Base document multimodal manifest not found"
    code = 404


class KnowledgeFSMultimodalAssetNotFoundHTTPError(BaseHTTPException):
    error_code = "not_found"
    description = "Agent Knowledge Base document multimodal asset not found"
    code = 404


class KnowledgeFSMultimodalAssetTooLargeHTTPError(BaseHTTPException):
    error_code = "request_entity_too_large"
    description = "Agent Knowledge Base document multimodal asset is too large"
    code = 413


class KnowledgeFSObjectStorageUnavailableHTTPError(BaseHTTPException):
    error_code = "service_unavailable"
    description = "Agent Knowledge Base object storage is unavailable"
    code = 503


class KnowledgeFSDocumentObjectNotFoundHTTPError(BaseHTTPException):
    error_code = "not_found"
    description = "Agent Knowledge Base document object not found"
    code = 404


class KnowledgeFSDownloadTooLargeHTTPError(BaseHTTPException):
    error_code = "request_entity_too_large"
    description = "Agent Knowledge Base batch download exceeds the size limit"
    code = 413


# The staged-upload answers keep the generic bodies the console has always received for them.
class KnowledgeFSStagedUploadNotFoundHTTPError(_PlainNotFoundHTTPError):
    """A staged upload is not one of the caller's, or it is gone."""


class KnowledgeFSStagedUploadConflictHTTPError(BaseHTTPException):
    error_code = "conflict"
    description = (
        "A conflict happened while processing the request. "
        "The resource might have been modified while the request was being processed."
    )
    code = 409


class KnowledgeFSStagedUploadTooLargeHTTPError(_PlainTooLargeHTTPError):
    """A staged upload is larger than the upload limit."""


class KnowledgeFSStagedUploadInvalidHTTPError(BaseHTTPException):
    error_code = "unprocessable_entity"
    description = "The request was well-formed but was unable to be followed due to semantic errors."
    code = 422


# How a request KnowledgeFS itself refused is reported, by the status it refused with.
_REJECTION_ERRORS: Mapping[int, type[_KnowledgeFSFailureHTTPError]] = {
    HTTPStatus.BAD_REQUEST: KnowledgeFSInvalidRequestHTTPError,
    HTTPStatus.CONFLICT: KnowledgeFSConflictHTTPError,
    HTTPStatus.FORBIDDEN: KnowledgeFSAccessDeniedHTTPError,
    HTTPStatus.REQUEST_ENTITY_TOO_LARGE: KnowledgeFSRequestTooLargeHTTPError,
    HTTPStatus.TOO_MANY_REQUESTS: KnowledgeFSRateLimitHTTPError,
    HTTPStatus.SERVICE_UNAVAILABLE: KnowledgeFSOperationUnavailableHTTPError,
    HTTPStatus.GATEWAY_TIMEOUT: KnowledgeFSTimeoutHTTPError,
}


@contextmanager
def knowledge_fs_space_call_errors() -> Generator[None]:
    """Translate what any call on one Agent Knowledge Base can fail with, whichever operation it runs."""
    try:
        yield
    except KnowledgeFSSpaceNotFoundError as error:
        raise KnowledgeFSSpaceNotFoundHTTPError() from error
    except KnowledgeFSOperationUnavailableError as error:
        raise KnowledgeFSOperationUnavailableHTTPError() from error
    except KnowledgeFSProductResourceNotFoundError as error:
        raise KnowledgeFSResourceNotFoundHTTPError(error.failure) from error
    except KnowledgeFSProductRemoteError as error:
        raise KnowledgeFSUpstreamUnavailableHTTPError(error.failure) from error
    except KnowledgeFSProductRequestRejectedError as error:
        rejection = _REJECTION_ERRORS.get(error.status_code, KnowledgeFSRequestRejectedHTTPError)
        raise rejection(error.failure) from error
    except KnowledgeFSRemoteReplyInvalidError as error:
        # KnowledgeFS answered outside its contract: an upstream failure, not the caller's input.
        raise KnowledgeFSUpstreamUnavailableHTTPError() from error
    except KnowledgeFSAccessDeniedError as error:
        raise KnowledgeFSAccessDeniedHTTPError() from error
    except KnowledgeFSCapabilityConfigurationError as error:
        raise KnowledgeFSOperationUnavailableHTTPError() from error


# What every Space-scoped KnowledgeFS call can answer with, whichever upstream operation it reaches: the
# Space lookup and permission check, malformed path ids (400), operation-manifest or capability configuration
# drift, and transport failures. Operations add the outcomes their upstream operation declares in
# knowledge-fs-contract/knowledge-fs.openapi.json (404, 409, 413, 422, 429) and any local checks.
KNOWLEDGE_FS_SPACE_CALL_ERRORS = (
    KnowledgeFSSpaceNotFoundHTTPError,
    KnowledgeFSAccessDeniedHTTPError,
    KnowledgeFSInvalidRequestHTTPError,
    KnowledgeFSOperationUnavailableHTTPError,
    KnowledgeFSUpstreamUnavailableHTTPError,
)


__all__ = [
    "KNOWLEDGE_FS_SPACE_CALL_ERRORS",
    "KnowledgeFSAccessDeniedHTTPError",
    "KnowledgeFSCapabilityKeysUnavailableHTTPError",
    "KnowledgeFSConflictHTTPError",
    "KnowledgeFSDisabledHTTPError",
    "KnowledgeFSDocumentObjectNotFoundHTTPError",
    "KnowledgeFSDownloadTooLargeHTTPError",
    "KnowledgeFSInvalidRequestHTTPError",
    "KnowledgeFSMultimodalAssetNotFoundHTTPError",
    "KnowledgeFSMultimodalAssetTooLargeHTTPError",
    "KnowledgeFSMultimodalManifestNotFoundHTTPError",
    "KnowledgeFSObjectStorageUnavailableHTTPError",
    "KnowledgeFSOperationUnavailableHTTPError",
    "KnowledgeFSPreviewJobNotFoundHTTPError",
    "KnowledgeFSPreviewUrlMissingHTTPError",
    "KnowledgeFSQueryImageNotFoundHTTPError",
    "KnowledgeFSQueryImageTooLargeHTTPError",
    "KnowledgeFSRateLimitHTTPError",
    "KnowledgeFSRequestRejectedHTTPError",
    "KnowledgeFSRequestTooLargeHTTPError",
    "KnowledgeFSResourceNotFoundHTTPError",
    "KnowledgeFSSpaceNotFoundHTTPError",
    "KnowledgeFSSpaceTagsInvalidHTTPError",
    "KnowledgeFSStagedUploadConflictHTTPError",
    "KnowledgeFSStagedUploadInvalidHTTPError",
    "KnowledgeFSStagedUploadNotFoundHTTPError",
    "KnowledgeFSStagedUploadTooLargeHTTPError",
    "KnowledgeFSTimeoutHTTPError",
    "KnowledgeFSUpstreamUnavailableHTTPError",
    "knowledge_fs_space_call_errors",
]
