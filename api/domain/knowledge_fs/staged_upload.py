"""The rules of a file staged in a workspace before one knowledge base claims it.

A staged upload holds a file Dify stored for one account. A claim moves it into exactly one
knowledge base; once claimed it never moves again. These invariants hold for every row:

- A row that reached ``claimed`` stays ``claimed`` and keeps its knowledge base.
- ``aborted`` and ``expired`` are final.
- Once KnowledgeFS opened an upload session for the file, only a retried claim may settle it,
  because KnowledgeFS cleans up after the session from then on.

The functions here decide; the caller holds the row lock and applies the decision.
"""

from datetime import datetime, timedelta
from enum import StrEnum

from enums.knowledge_fs import KnowledgeFSStagedUploadStatus

# How long a staged file waits for its claim.
STAGED_UPLOAD_TTL = timedelta(hours=24)

# The file types a knowledge base accepts, by extension, with the one content type each is
# stored and parsed as. Browsers and operating systems declare content types inconsistently and
# can route a binary document through a text parser, so the declared type is never used.
_DOCUMENT_CONTENT_TYPES = {
    "csv": "text/csv",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "eml": "message/rfc822",
    "epub": "application/epub+zip",
    "htm": "text/html",
    "html": "text/html",
    "json": "application/json",
    "jsonl": "application/x-ndjson",
    "markdown": "text/markdown",
    "md": "text/markdown",
    "mdx": "text/mdx",
    "msg": "application/vnd.ms-outlook",
    "odt": "application/vnd.oasis.opendocument.text",
    "pdf": "application/pdf",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "properties": "text/x-java-properties",
    "rtf": "application/rtf",
    "text": "text/plain",
    "txt": "text/plain",
    "vtt": "text/vtt",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xml": "application/xml",
}

_ENDED = frozenset({KnowledgeFSStagedUploadStatus.ABORTED, KnowledgeFSStagedUploadStatus.EXPIRED})
# Statuses a failed claim leaves as they are: a finished claim, or a row that no longer holds a file.
_FAILURE_KEEPS = frozenset({KnowledgeFSStagedUploadStatus.CLAIMED, *_ENDED})
# Statuses whose file may be removed once the row expired, as long as no upload session exists.
EXPIRABLE_STATUSES = (KnowledgeFSStagedUploadStatus.UPLOADED, KnowledgeFSStagedUploadStatus.FAILED)
# Statuses whose stored file must be removed: an ended row no longer holds its file.
RELEASED_FILE_STATUSES = (KnowledgeFSStagedUploadStatus.ABORTED, KnowledgeFSStagedUploadStatus.EXPIRED)


def document_content_type(file_name: str) -> str | None:
    """Return the content type a file with this name is stored as, or ``None`` when it may not be staged.

    The name's last extension decides, ignoring case and surrounding whitespace; a name without
    an extension is refused.
    """
    _, separator, extension = file_name.strip().lower().rpartition(".")
    return _DOCUMENT_CONTENT_TYPES.get(extension) if separator else None


class StagedUploadClaimStep(StrEnum):
    """What a claim does first, decided under the row lock."""

    # Already claimed into the asked knowledge base: answer with the earlier result.
    REPLAY = "replay"
    # Claimed, or being claimed, into another knowledge base.
    OTHER_SPACE = "other_space"
    # The row ran out of time just now: record ``expired``, then refuse.
    EXPIRE = "expire"
    # Aborted or expired before: refuse.
    ENDED = "ended"
    # A claim into the asked knowledge base stopped half way: carry on from where it stopped.
    RESUME = "resume"
    # Begin the claim: the row becomes ``claiming`` for the asked knowledge base.
    START = "start"


def claim_step(
    *,
    status: KnowledgeFSStagedUploadStatus,
    claimed_space_id: str | None,
    requested_space_id: str,
    expires_at: datetime,
    now: datetime,
) -> StagedUploadClaimStep:
    """Decide how a claim of the row into ``requested_space_id`` begins.

    A claimed row answers for its own knowledge base even after its time ran out; every other
    row is refused once its time ran out, before its knowledge base is compared.
    """
    if status is KnowledgeFSStagedUploadStatus.CLAIMED:
        return (
            StagedUploadClaimStep.REPLAY
            if claimed_space_id == requested_space_id
            else StagedUploadClaimStep.OTHER_SPACE
        )
    if status in _ENDED:
        return StagedUploadClaimStep.ENDED
    if expires_at <= now:
        return StagedUploadClaimStep.EXPIRE
    if claimed_space_id is not None and claimed_space_id != requested_space_id:
        return StagedUploadClaimStep.OTHER_SPACE
    if status is KnowledgeFSStagedUploadStatus.CLAIMING:
        return StagedUploadClaimStep.RESUME
    return StagedUploadClaimStep.START


class StagedUploadAbortStep(StrEnum):
    """What discarding a staged file does, decided under the row lock."""

    ABORT = "abort"
    # Aborted or expired before: nothing to do.
    ALREADY_ENDED = "already_ended"
    CLAIMED = "claimed"
    CLAIMING = "claiming"
    # KnowledgeFS holds an upload session for the file: only a retried claim settles it.
    PREPARED = "prepared"


def abort_step(*, status: KnowledgeFSStagedUploadStatus, has_upload_session: bool) -> StagedUploadAbortStep:
    """Decide whether the account may discard the row's file now; time running out does not matter."""
    if status is KnowledgeFSStagedUploadStatus.CLAIMED:
        return StagedUploadAbortStep.CLAIMED
    if status in _ENDED:
        return StagedUploadAbortStep.ALREADY_ENDED
    if status is KnowledgeFSStagedUploadStatus.CLAIMING:
        return StagedUploadAbortStep.CLAIMING
    if has_upload_session:
        return StagedUploadAbortStep.PREPARED
    return StagedUploadAbortStep.ABORT


def records_claim_failure(status: KnowledgeFSStagedUploadStatus) -> bool:
    """Whether a claim that failed marks the row ``failed``: not once it is claimed, aborted or expired."""
    return status not in _FAILURE_KEEPS


def holds_claim(status: KnowledgeFSStagedUploadStatus) -> bool:
    """Whether a claim may still record its progress on the row: only while it is ``claiming``."""
    return status is KnowledgeFSStagedUploadStatus.CLAIMING


class StagedUploadFinishStep(StrEnum):
    """What finishing a claim does, decided under the row lock."""

    # Claimed already, by an earlier attempt of the same claim: answer with that result.
    ALREADY_CLAIMED = "already_claimed"
    # The row is being claimed: it becomes ``claimed``.
    FINISH = "finish"
    # The row left ``claiming`` while the claim ran: refuse.
    CHANGED = "changed"


def finish_step(status: KnowledgeFSStagedUploadStatus) -> StagedUploadFinishStep:
    if status is KnowledgeFSStagedUploadStatus.CLAIMED:
        return StagedUploadFinishStep.ALREADY_CLAIMED
    return StagedUploadFinishStep.FINISH if holds_claim(status) else StagedUploadFinishStep.CHANGED
