"""Why a file cannot be staged, claimed or uploaded into an Agent Knowledge Base.

The class names of the staged-upload errors are recorded as the failure code of a staged upload
whose claim failed, so they keep the names those records already hold.
"""

from services.knowledge_fs.uploads.contracts import ScanVerdict


class KnowledgeFSStagedUploadError(Exception):
    """Base of the refusals of the Uploads use cases."""


class KnowledgeFSStagedUploadNotFoundError(KnowledgeFSStagedUploadError):
    """The staged file, its stored file or the knowledge base to claim it into is not there for the account."""


class KnowledgeFSStagedUploadConflictError(KnowledgeFSStagedUploadError):
    """The staged file is claimed elsewhere, mid-claim, or KnowledgeFS answered a claim incompletely."""


class KnowledgeFSStagedUploadInvalidError(KnowledgeFSStagedUploadError):
    """The file may not be staged, or KnowledgeFS offered an upload the claim cannot use."""


class KnowledgeFSStagedUploadTooLargeError(KnowledgeFSStagedUploadInvalidError):
    """The file is larger than the workspace may store."""


class KnowledgeFSStagedUploadScanBlockedError(KnowledgeFSStagedUploadError):
    """The knowledge base's malware scan does not let the file in; ``verdict`` says why."""

    def __init__(self, verdict: ScanVerdict) -> None:
        super().__init__(verdict.message)
        self.verdict = verdict


class UploadRequestTooLargeError(KnowledgeFSStagedUploadError):
    """The request carries more bytes than the operation accepts, or the workspace may upload none."""


class UploadRequestMalformedError(KnowledgeFSStagedUploadError):
    """The request does not carry exactly one named, non-empty file."""


class UploadSessionRequestInvalidError(KnowledgeFSStagedUploadError):
    """The file cannot be described to KnowledgeFS as an upload session, e.g. its name is too long."""
