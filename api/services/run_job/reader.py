"""Read a run's SSE stream and record its progress as job state."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from types import MappingProxyType
from typing import Final, Protocol

from core.app.entities.task_entities import StreamEvent
from graphon.enums import WorkflowExecutionStatus
from libs.stream import close_stream
from services.run_job.contracts import JobEnding, JobIds, JobRecord, JobStatus, RunJobStore
from services.run_job.frames import Misfit, RunFrame, read_frame

logger = logging.getLogger(__name__)

# A chat-type job's alive key means "its reader thread is reading". The reader refreshes it when a frame arrives, at
# most this often; core sends such a run a ping at least every 10 seconds, so a live reader always has a frame to do it.
ALIVE_REFRESH_SECONDS: Final = 10
# Core's run stream sends one ping before it subscribes to the run's events (stream_topic_events), and a graph run is
# enqueued when that subscription opens. A graph job's read therefore takes at least one more frame before it may stop.
FRAMES_BEFORE_SUBSCRIBE: Final = 1

RUN_STATUS_TO_JOB_STATUS: Final[Mapping[WorkflowExecutionStatus, JobStatus]] = MappingProxyType(
    {
        WorkflowExecutionStatus.SUCCEEDED: JobStatus.SUCCEEDED,
        WorkflowExecutionStatus.PARTIAL_SUCCEEDED: JobStatus.SUCCEEDED,
        WorkflowExecutionStatus.FAILED: JobStatus.FAILED,
        WorkflowExecutionStatus.STOPPED: JobStatus.STOPPED,
    }
)


# Asks the run behind a record to stop. Precondition: the id the record's family stops by is set.
type JobStopper = Callable[[JobRecord], object]


class StreamEndings(Protocol):
    """A job family's rules for how its stream ends a job."""

    @property
    def ending_events(self) -> frozenset[StreamEvent]:
        """The events at_frame can end a job on; the reader skips the job record for any other frame."""
        ...

    def at_frame(self, record: JobRecord, frame: RunFrame) -> JobEnding | None:
        """Precondition: frame fits core's model. Postcondition: the job's ending, or None to leave it."""
        ...


class WholeStreamEndings(StreamEndings, Protocol):
    """The rules of a job family whose reader reads the whole stream, and so also sees it end."""

    def at_stream_end(self, record: JobRecord) -> JobEnding | None:
        """Precondition: the stream ended or raised. Postcondition: the job's ending, or None to leave it."""
        ...


def run_finished_ending(frame: RunFrame) -> JobEnding | None:
    """Map a workflow_finished frame to a final job status.

    Postcondition: for a workflow_finished frame, an ending for succeeded, partial-succeeded, failed or stopped
    runs, with the error kept only for a failed run; None for any other frame or status.
    """
    if frame.run_status is None:
        return None
    status = RUN_STATUS_TO_JOB_STATUS.get(frame.run_status)
    if status is None:
        return None
    if status is not JobStatus.FAILED:
        return JobEnding(status=status)
    return JobEnding(status=status, error=frame.error)


def _unstored_ids(ids: JobIds, stored: JobIds) -> dict[str, str]:
    """Pick the ids that this frame carries and that were not stored yet.

    Postcondition: the JobIds fields to store, by name; neither argument is changed.
    """
    known = asdict(stored)
    return {name: value for name, value in asdict(ids).items() if value is not None and known[name] is None}


@dataclass(slots=True)
class _Reading:
    """What one read has stored so far, the misfit events it has reported, an ending it could not save, and whether
    the job has its ending."""

    stored: JobIds = field(default_factory=JobIds)
    reported: set[str | None] = field(default_factory=set)
    unsaved: JobEnding | None = None
    settled: bool = False


def _report(job_id: str, misfit: Misfit, reading: _Reading) -> None:
    """Postcondition: the first misfit of each event name is logged as an error, without any frame value."""
    if misfit.event in reading.reported:
        return
    reading.reported.add(misfit.event)
    logger.error("Run job %s: a %s frame does not fit core's model at %s", job_id, misfit.event, misfit.fields)


def _consume(
    frame: str, *, job_id: str, store: RunJobStore, stopper: JobStopper, endings: StreamEndings, reading: _Reading
) -> None:
    """Apply one frame to the job.

    Precondition: the job exists; reading.stored holds the ids already written.
    Postcondition: ids and ending from the frame are stored and reading.stored names them; the job record is read
    only when the frame carries an id not stored yet or one of the family's ending events; ids count as
    stored only after the store accepted them, so a failed save is retried by the next frame that carries them; an
    ending stays in reading.unsaved until the store accepted it, so a failed save is retried when the read ends, and
    reading.settled is set once it was saved; a pending stop is sent once when the task id is first stored. A frame
    that does not fit core's model changes nothing and is reported.
    """
    read = read_frame(frame)
    if isinstance(read, Misfit):
        _report(job_id, read, reading)
        return
    if read is None:
        return
    found = _unstored_ids(read.ids, reading.stored)
    if not found:
        if read.event not in endings.ending_events:
            return
    if found:
        store.record_ids(job_id, JobIds(**found))
    task_id_known = reading.stored.task_id is not None
    reading.stored = replace(reading.stored, **found)
    record = store.get(job_id)
    if record is None:
        return
    if not task_id_known and record.task_id is not None:
        if record.stop_requested:
            stopper(record)
    ending = endings.at_frame(record, read)
    if ending is None:
        return
    reading.unsaved = ending
    store.settle(job_id, ending)
    reading.unsaved = None
    reading.settled = True


# Called after each frame with how many frames were read; true stops the read.
type _AfterFrame = Callable[[int, _Reading], bool]


def _read(
    *,
    job_id: str,
    frames: Iterable[str],
    store: RunJobStore,
    stopper: JobStopper,
    endings: StreamEndings,
    after_frame: _AfterFrame,
) -> None:
    """Consume frames until the stream ends or after_frame stops the read, then close them.

    Precondition: the job exists.
    Postcondition: frames is closed when it has a close method. A frame whose handling raises is logged and skipped; a
    stream that raises is logged and treated as ended. An ending the store refused at its frame is saved here.
    """
    reading = _Reading()

    def consume_until_stopped() -> None:
        for count, frame in enumerate(frames, start=1):
            try:
                _consume(frame, job_id=job_id, store=store, stopper=stopper, endings=endings, reading=reading)
            except Exception:
                logger.exception("Run job %s frame handling failed", job_id)
            if after_frame(count, reading):
                return

    try:
        consume_until_stopped()
    except Exception:
        logger.exception("Run job %s stream failed", job_id)
    finally:
        close_stream(frames)
    if reading.unsaved is not None:
        store.settle(job_id, reading.unsaved)


def _refresh_alive(job_id: str, store: RunJobStore) -> None:
    """Postcondition: the alive key is refreshed, or the failure is logged."""
    try:
        store.touch(job_id)
    except Exception:
        logger.exception("Run job %s alive refresh failed", job_id)


def read_to_end(
    *,
    job_id: str,
    frames: Iterable[str],
    store: RunJobStore,
    stopper: JobStopper,
    endings: WholeStreamEndings,
    monotonic: Callable[[], float] = time.monotonic,
) -> None:
    """Read a chat-type run's whole stream on its reader thread and record it as job state.

    Precondition: the job exists and its alive key was refreshed just before this started.
    Postcondition: every frame was consumed, ids are stored, an ending the store refused at its frame is saved, then
    the family's stream-end ending is settled when it gives one, and frames is closed. When a frame arrives at least
    ALIVE_REFRESH_SECONDS after the last refresh, the alive key is refreshed; it is deleted last, so a viewer that finds
    it gone reads every write of this reader. The first frame of each event name that does not fit core's model is
    logged as an error.
    """
    refreshed_at = monotonic()

    def refresh_when_due(_count: int, _reading: _Reading) -> bool:
        nonlocal refreshed_at
        now = monotonic()
        if now - refreshed_at >= ALIVE_REFRESH_SECONDS:
            _refresh_alive(job_id, store)
            refreshed_at = now
        return False

    _read(job_id=job_id, frames=frames, store=store, stopper=stopper, endings=endings, after_frame=refresh_when_due)
    record = store.get(job_id)
    if record is not None:
        ending = endings.at_stream_end(record)
        if ending is not None:
            store.settle(job_id, ending)
    store.drop_alive(job_id)


def read_in_request(
    *,
    job_id: str,
    frames: Iterable[str],
    store: RunJobStore,
    stopper: JobStopper,
    endings: StreamEndings,
    deadline: float,
    monotonic: Callable[[], float] = time.monotonic,
) -> None:
    """Read a graph run's stream inside the start call, then close it.

    Precondition: the job exists; deadline is a monotonic() time.
    Postcondition: frames were read until the stream ended, the job got its ending, or a frame arrived at or after
    the deadline, but never fewer than FRAMES_BEFORE_SUBSCRIBE + 1 frames unless the stream ended first, so the run
    is enqueued. Ids and endings are stored as read_to_end stores them. No thread is started and no alive key is
    written. frames is closed.
    A graph stream's end settles nothing: it may end by its idle timeout while the run still waits in the queue.
    """

    def stop_when_done(count: int, reading: _Reading) -> bool:
        if reading.settled:
            return True
        if count <= FRAMES_BEFORE_SUBSCRIBE:
            return False
        return monotonic() >= deadline

    _read(job_id=job_id, frames=frames, store=store, stopper=stopper, endings=endings, after_frame=stop_when_done)
