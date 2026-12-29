"""Contracts for non-streaming app run jobs: records, their writes and the store protocol."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from models.enums import CreatorUserRole
from models.model import AppMode


class JobStatus(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    STOPPED = "stopped"

    @property
    def is_final(self) -> bool:
        """Report whether no further status change can follow.

        Postcondition: true exactly for SUCCEEDED, FAILED and STOPPED.
        """
        return self in (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.STOPPED)


class JobFailure(StrEnum):
    """Why the job service, not the run, failed a job; message is the error text reported for it."""

    message: str

    RUN_NOT_CONFIRMED = ("run_not_confirmed", "run start was not confirmed; it may still execute")
    RUN_STALLED = ("run_stalled", "run passed its time limit without finishing; its worker may have stopped")
    RUN_INTERRUPTED = ("run_interrupted", "run ended without a result")

    def __new__(cls, value: str, message: str) -> JobFailure:
        member = str.__new__(cls, value)
        member._value_ = value
        member.message = message
        return member


@dataclass(frozen=True, slots=True, kw_only=True)
class JobOwner:
    tenant_id: str
    app_id: str
    caller_role: CreatorUserRole
    caller_id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class JobKey:
    """Where a job is stored: its tenant and its id. The public job id stays the id alone."""

    tenant_id: str
    job_id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class JobEnding:
    """A job's final state. error is the run's own text; a failure reason carries its message instead."""

    status: JobStatus
    failure: JobFailure | None = None
    error: str | None = None

    def __post_init__(self) -> None:
        """Postcondition: raises ValueError unless status is final."""
        if not self.status.is_final:
            raise ValueError(f"A job ending needs a final status, not {self.status}")


@dataclass(frozen=True, slots=True, kw_only=True)
class JobRecord:
    """A job as stored. started_at is when the job was created, in naive UTC; a graph job knows its run_id from then,
    an Agent job its task_id."""

    id: str
    owner: JobOwner
    mode: AppMode
    op: str
    started_at: datetime
    task_id: str | None = None
    run_id: str | None = None
    message_id: str | None = None
    conversation_id: str | None = None
    stop_requested: bool = False
    ending: JobEnding | None = None

    @property
    def status(self) -> JobStatus:
        """Postcondition: RUNNING until the job has an ending, then the ending's status."""
        if self.ending is None:
            return JobStatus.RUNNING
        return self.ending.status

    @property
    def key(self) -> JobKey:
        """Postcondition: the job's store key, from its owner's tenant and its id."""
        return JobKey(tenant_id=self.owner.tenant_id, job_id=self.id)

    @property
    def failure(self) -> JobFailure | None:
        """Postcondition: why the service failed the job, or None."""
        if self.ending is None:
            return None
        return self.ending.failure

    @property
    def error(self) -> str | None:
        """Postcondition: the failure reason's message when the service failed the job, else the run's error."""
        if self.failure is not None:
            return self.failure.message
        if self.ending is None:
            return None
        return self.ending.error


@dataclass(frozen=True, slots=True, kw_only=True)
class RunPlan:
    """What a job hands the run it starts.

    A graph run takes the run id the job chose and how long its stream may stay silent. An Agent run has neither: a
    worker starts it, reads it to its end and reports to the job (see RunJobService.run_to_end).
    """

    job: JobKey
    run_id: str | None = None
    idle_timeout_seconds: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class JobIds:
    task_id: str | None = None
    run_id: str | None = None
    message_id: str | None = None
    conversation_id: str | None = None


class RunJobStore(Protocol):
    def create(self, record: JobRecord) -> bool:
        """Precondition: record is a new job. Postcondition: true when stored; false, writing nothing, when a job
        with its id exists. Atomic on the job's key."""

    def get(self, key: JobKey) -> JobRecord | None:
        """Postcondition: the stored record, or None."""

    def record_ids(self, key: JobKey, ids: JobIds) -> None:
        """Postcondition: the ids that are set are stored; a missing job is not recreated."""

    def settle(self, key: JobKey, ending: JobEnding) -> bool:
        """Postcondition: true when the job existed without an ending and now holds this one;
        false, with nothing written, otherwise. The ending is written once, atomically on the job's key."""

    def request_stop(self, key: JobKey) -> None:
        """Postcondition: stop_requested is set; a missing job is not recreated."""

    def keep_for(self, key: JobKey, seconds: int) -> None:
        """Precondition: seconds is positive. Postcondition: the job lives at least seconds from now; a job that
        already lives that long, or is gone, is not written."""

    def discard(self, key: JobKey) -> None:
        """Postcondition: the job is gone."""
