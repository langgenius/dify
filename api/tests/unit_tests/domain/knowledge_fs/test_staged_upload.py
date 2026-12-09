"""The rules of a staged upload: which file types it accepts and how a claim or discard proceeds."""

from datetime import datetime, timedelta

import pytest

from domain.knowledge_fs.staged_upload import (
    EXPIRABLE_STATUSES,
    StagedUploadAbortStep,
    StagedUploadClaimStep,
    StagedUploadFinishStep,
    abort_step,
    claim_step,
    document_content_type,
    finish_step,
    holds_claim,
    records_claim_failure,
)
from enums.knowledge_fs import KnowledgeFSStagedUploadStatus as Status

NOW = datetime(2026, 1, 1, 12)
LATER = NOW + timedelta(hours=1)
EARLIER = NOW - timedelta(seconds=1)


@pytest.mark.parametrize(
    ("file_name", "content_type"),
    [
        ("Policy.PDF", "application/pdf"),
        ("  notes.md  ", "text/markdown"),
        ("archive.tar.json", "application/json"),
        ("slides.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
        ("README", None),
        ("trailing.", None),
        ("program.exe", None),
    ],
)
def test_the_last_extension_decides_the_stored_content_type(file_name: str, content_type: str | None) -> None:
    assert document_content_type(file_name) == content_type


@pytest.mark.parametrize(
    ("status", "claimed_space", "has_upload_session", "expires_at", "step"),
    [
        (Status.CLAIMED, "space-1", True, EARLIER, StagedUploadClaimStep.REPLAY),
        (Status.CLAIMED, "space-2", True, LATER, StagedUploadClaimStep.OTHER_SPACE),
        (Status.ABORTED, None, False, LATER, StagedUploadClaimStep.ENDED),
        (Status.EXPIRED, "space-1", False, LATER, StagedUploadClaimStep.ENDED),
        (Status.UPLOADED, None, False, NOW, StagedUploadClaimStep.LEAVE_FOR_CLEANUP),
        (Status.FAILED, "space-1", False, EARLIER, StagedUploadClaimStep.LEAVE_FOR_CLEANUP),
        (Status.FAILED, "space-1", True, EARLIER, StagedUploadClaimStep.EXPIRE),
        (Status.CLAIMING, "space-2", False, EARLIER, StagedUploadClaimStep.EXPIRE),
        (Status.CLAIMING, "space-2", False, LATER, StagedUploadClaimStep.OTHER_SPACE),
        (Status.FAILED, "space-2", False, LATER, StagedUploadClaimStep.OTHER_SPACE),
        (Status.CLAIMING, "space-1", True, LATER, StagedUploadClaimStep.RESUME),
        (Status.FAILED, "space-1", False, LATER, StagedUploadClaimStep.START),
        (Status.UPLOADED, None, False, LATER, StagedUploadClaimStep.START),
    ],
)
def test_a_claim_begins_by_status_space_and_time(
    status: Status,
    claimed_space: str | None,
    has_upload_session: bool,
    expires_at: datetime,
    step: StagedUploadClaimStep,
) -> None:
    decided = claim_step(
        status=status,
        claimed_space_id=claimed_space,
        requested_space_id="space-1",
        has_upload_session=has_upload_session,
        expires_at=expires_at,
        now=NOW,
    )

    assert decided is step


@pytest.mark.parametrize(
    ("status", "has_upload_session", "step"),
    [
        (Status.CLAIMED, True, StagedUploadAbortStep.CLAIMED),
        (Status.ABORTED, False, StagedUploadAbortStep.ALREADY_ENDED),
        (Status.EXPIRED, False, StagedUploadAbortStep.ALREADY_ENDED),
        (Status.CLAIMING, False, StagedUploadAbortStep.CLAIMING),
        (Status.FAILED, True, StagedUploadAbortStep.PREPARED),
        (Status.FAILED, False, StagedUploadAbortStep.ABORT),
        (Status.UPLOADED, False, StagedUploadAbortStep.ABORT),
    ],
)
def test_a_discard_proceeds_only_before_any_claim_prepared_the_file(
    status: Status, has_upload_session: bool, step: StagedUploadAbortStep
) -> None:
    assert abort_step(status=status, has_upload_session=has_upload_session) is step


@pytest.mark.parametrize(
    ("status", "step"),
    [
        (Status.CLAIMED, StagedUploadFinishStep.ALREADY_CLAIMED),
        (Status.CLAIMING, StagedUploadFinishStep.FINISH),
        (Status.FAILED, StagedUploadFinishStep.CHANGED),
        (Status.ABORTED, StagedUploadFinishStep.CHANGED),
    ],
)
def test_only_a_row_being_claimed_finishes_its_claim(status: Status, step: StagedUploadFinishStep) -> None:
    assert finish_step(status) is step
    assert holds_claim(status) is (status is Status.CLAIMING)


@pytest.mark.parametrize("status", list(Status))
def test_a_failed_claim_leaves_claimed_and_ended_rows_as_they_are(status: Status) -> None:
    assert records_claim_failure(status) is (status not in {Status.CLAIMED, Status.ABORTED, Status.EXPIRED})


def test_only_unclaimed_rows_may_expire() -> None:
    assert set(EXPIRABLE_STATUSES) == {Status.UPLOADED, Status.FAILED}
