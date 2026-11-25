"""Use cases for non-streaming app run jobs: start, view, wait and stop.

Two families of jobs. A workflow or chatflow run executes in a Celery worker and its run row holds its result, so its
job holds nothing in the API process after the start call: the start call reads the run's frames until the stream
ends, the job settles or the wait is used up, then closes them. A chat, agent-chat or completion run executes in the
API process, so its job keeps a reader thread that reads the whole stream, with an alive key and one background slot.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Protocol

from core.app.entities.task_entities import HumanInputRequiredResponse, StreamEvent
from libs.datetime_utils import naive_utc_now
from libs.stream import close_stream
from models.enums import CreatorUserRole
from models.model import AppMode
from services.app_task_service import WorkflowStopOutcome
from services.run_job.contracts import (
    JobEnding,
    JobFailure,
    JobOwner,
    JobRecord,
    JobStatus,
    RunJobStore,
    RunPlan,
)
from services.run_job.frames import RunFrame
from services.run_job.reader import read_in_request, read_to_end, run_finished_ending
from services.workflow.graph_check import GRAPH_MODES, MESSAGE_MODES

WAIT_MAX_SECONDS: Final = 10
POLL_INTERVAL_SECONDS: Final = 1.0
READER_THREAD_NAME: Final = "run-job-reader"
# A caller refused at the background cap is told to come back after this long.
CAPACITY_RETRY_AFTER: Final = timedelta(seconds=5)
# Keyed job ids are uuid5 names in this namespace, so a repeated key names the same job.
JOB_ID_NAMESPACE: Final = uuid.UUID("5c1f2f86-6a47-4d3e-9a39-2f0b8d7c4e21")
# Core checks its run time limit only when a node finishes, so a live run can pass the limit by one node's length.
RUN_TIME_LIMIT_MARGIN: Final = timedelta(minutes=15)
# Core saves a chatflow's answer right after it finishes the run row. An answer still unsaved this long after the run
# finished is taken as never to be saved, as when the worker died in between.
ANSWER_SAVE_GRACE: Final = timedelta(seconds=60)


@dataclass(frozen=True, slots=True, kw_only=True)
class JobOpening:
    """What a start asks for. followed_run_id names an existing run the job follows instead of starting one."""

    owner: JobOwner
    mode: AppMode
    op: str
    idempotency_key: str | None
    followed_run_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RunResult:
    status: JobStatus
    outputs: Mapping[str, Any] | None = None
    error: str | None = None
    # When the run started (naive UTC), for a running run; None when it is not running or this is not known.
    started_at: datetime | None = None
    # When the run finished (naive UTC), for a final run; None when it is not final or this is not known.
    finished_at: datetime | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class MessageResult:
    """A saved message. saved is false while core has not finished writing the answer of a chatflow message."""

    message_id: str
    conversation_id: str | None
    answer: str
    error: str | None
    saved: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class JobView:
    record: JobRecord
    status: JobStatus
    message_id: str | None = None
    conversation_id: str | None = None
    answer: str | None = None
    outputs: Mapping[str, Any] | None = None
    error: str | None = None
    form: HumanInputRequiredResponse | None = None


class RunResultReader(Protocol):
    def run(self, *, tenant_id: str, run_id: str) -> RunResult | None:
        """Postcondition: the stored result of the run, read from its row alone, or None when it is not stored."""

    def running_since(self, *, run_id: str, started_at: datetime) -> datetime | None:
        """Precondition: the run is running and started at started_at. Postcondition: started_at when the run never
        paused; when it did, its last resume, or None when that is not known."""

    def pending_form(
        self, *, tenant_id: str, app_id: str, run_id: str, mode: AppMode
    ) -> HumanInputRequiredResponse | None:
        """Precondition: the run is paused. Postcondition: its pending human input form, or None."""

    def message(self, *, app_id: str, message_id: str) -> MessageResult | None:
        """Postcondition: the message with this id in the app, or None when not stored."""

    def message_of_run(self, *, app_id: str, run_id: str) -> MessageResult | None:
        """Postcondition: the chatflow message that run_id answers in the app, or None when there is none."""


class RunTaskControl(Protocol):
    def stop_workflow_run(
        self,
        *,
        tenant_id: str,
        app_id: str,
        run_id: str,
        app_mode: AppMode,
        caller_role: CreatorUserRole,
        caller_id: str,
    ) -> WorkflowStopOutcome:
        """Postcondition: the run is asked to stop and the outcome is reported."""

    def stop_message_task(self, *, task_id: str, caller_role: CreatorUserRole, caller_id: str) -> bool:
        """Postcondition: the task is asked to stop."""


class JobNotFoundError(Exception):
    """The job does not exist or belongs to another owner."""


class JobModeNotSupportedError(Exception):
    """The app's mode has no job family, so its runs cannot run as jobs."""


class JobCapacityError(Exception):
    """The background run cap of this process is reached; retry_after is how long the caller should wait."""

    def __init__(self, retry_after: timedelta) -> None:
        super().__init__("Too many background runs are active")
        self.retry_after = retry_after


# Starts the run of a new job and returns its SSE frames. A graph job that starts a run passes its RunPlan; any
# other job passes None.
type Launch = Callable[[RunPlan | None], Iterable[str]]
# Runs a job's reader on a thread of its own; raises, starting nothing, when it cannot.
type ReaderStarter = Callable[[Callable[[], None]], None]


@dataclass(frozen=True, slots=True, kw_only=True)
class _Deps:
    """What the families need from the service that holds them."""

    store: RunJobStore
    results: RunResultReader
    tasks: RunTaskControl
    slots: threading.BoundedSemaphore
    start_reader: ReaderStarter
    monotonic: Callable[[], float]
    now: Callable[[], datetime]
    paused_job_life: timedelta


@dataclass(frozen=True, slots=True, kw_only=True)
class _Begin:
    """One new job's start: the stored record, how to launch its run, and the start call's deadline and wait."""

    record: JobRecord
    launch: Launch
    after_launch: Callable[[], None]
    followed: bool
    deadline: float
    wait_seconds: int


class _Looks(Protocol):
    """One call's looks at one job."""

    def look(self) -> JobView:
        """Postcondition: the job's state now; may settle the job (see RunJobService.view)."""
        ...

    def request_stop(self) -> None:
        """Precondition: the job is not final and its stop request is stored. Postcondition: the run was asked to
        stop when the id its family stops by is known."""
        ...


def fail_if_reader_dead(store: RunJobStore, record: JobRecord, failure: JobFailure, *, reader_alive: bool) -> JobRecord:
    """Fail a job whose reader died before recording an ending.

    Precondition: reader_alive was read before record. A reader deletes the alive key after its last write and the
    key lapses when a reader dies, so a record read after the key was found gone holds every write of the reader.
    Postcondition: the record unchanged while the reader is alive; otherwise the job is settled as FAILED for the
    given reason unless it has an ending already, and the stored record is returned (record, if the job is gone).
    """
    if reader_alive:
        return record
    store.settle(record.id, JobEnding(status=JobStatus.FAILED, failure=failure))
    return store.get(record.id) or record


def _job_id(opening: JobOpening) -> str:
    """Postcondition: a random id without an idempotency key; with one, the same id for the same owner and key."""
    if opening.idempotency_key is None:
        return str(uuid.uuid4())
    owner = opening.owner
    name = f"{owner.tenant_id}:{owner.app_id}:{owner.caller_role}:{owner.caller_id}:{opening.idempotency_key}"
    return str(uuid.uuid5(JOB_ID_NAMESPACE, name))


class GraphJobs:
    """Workflow and chatflow jobs: the run id is chosen when the job is created, and the run row is the job's state.

    A run that starts after the start call left and fails before it starts loses its reason, as only its stream
    reports it: with no run row and no ending past the stalled threshold, the job ends as RUN_NOT_CONFIRMED. The same
    holds for a chatflow answered without a run in that case. The app's concurrent-request slot is freed when the start
    call closes the stream, as for a stream whose client disconnects.
    """

    modes: Final = GRAPH_MODES
    # A graph stream ends with workflow_finished or workflow_paused: core's worker follows an error with a failed
    # workflow_finished that carries the same message, and that frame is the only outcome of a run that failed
    # before it was stored. A chatflow answered without a run (annotation reply, input moderation) ends with
    # message_end, after core saved the message.
    ending_events: Final = frozenset({StreamEvent.WORKFLOW_FINISHED, StreamEvent.MESSAGE_END})

    def new_run_id(self, opening: JobOpening) -> str:
        """Postcondition: the followed run's id, or a fresh uuid4 that nothing else derives from."""
        if opening.followed_run_id is not None:
            return opening.followed_run_id
        return str(uuid.uuid4())

    def at_frame(self, record: JobRecord, frame: RunFrame) -> JobEnding | None:
        """Postcondition: the finished run's ending for workflow_finished; SUCCEEDED for message_end; None for any
        other frame. A run row, when there is one, outranks the ending in every view."""
        if frame.event is StreamEvent.MESSAGE_END:
            return JobEnding(status=JobStatus.SUCCEEDED)
        return run_finished_ending(frame)

    def stop(self, tasks: RunTaskControl, record: JobRecord) -> WorkflowStopOutcome:
        """Precondition: record.run_id is set. Postcondition: the workflow run is asked to stop by its run id."""
        if record.run_id is None:
            raise ValueError("A graph job always has its run id")
        return tasks.stop_workflow_run(
            tenant_id=record.owner.tenant_id,
            app_id=record.owner.app_id,
            run_id=record.run_id,
            app_mode=record.mode,
            caller_role=record.owner.caller_role,
            caller_id=record.owner.caller_id,
        )

    def begin(self, deps: _Deps, begin: _Begin) -> None:
        """Launch the job's run and read its frames inside the start call.

        Precondition: the record is stored.
        Postcondition: launch ran once, with the record's run id and the wait as the stream's idle timeout when the
        job starts a run; then after_launch ran. A followed run's frames are closed unread. Otherwise they are read
        until the stream ends, the job settles or the deadline passes (see read_in_request) and closed. The read
        holds the call for at most about twice the wait plus one second: the deadline is checked when a frame
        arrives, and a silent stream ends after the wait (idle timeout) plus core's one-second receive. Nothing is
        left running in this process. When launch raises, the job is removed and the error propagates.
        """
        record = begin.record
        plan = None if begin.followed else RunPlan(run_id=_run_id(record), idle_timeout_seconds=begin.wait_seconds)
        try:
            frames = begin.launch(plan)
        except BaseException:
            deps.store.discard(record.id)
            raise
        begin.after_launch()
        if begin.followed:
            close_stream(frames)
            return
        read_in_request(
            job_id=record.id,
            frames=frames,
            store=deps.store,
            stopper=lambda stopping: self.stop(deps.tasks, stopping),
            endings=self,
            deadline=begin.deadline,
            monotonic=deps.monotonic,
        )

    def looks(self, record: JobRecord, deps: _Deps, *, stalled_before: datetime) -> _GraphLooks:
        """Postcondition: looks that read record no more and the run row by id each time."""
        return _GraphLooks(family=self, record=record, deps=deps, stalled_before=stalled_before)


class _GraphLooks:
    """One call's looks at a graph job: the record is read once, before; each look reads the run row by id, and the
    pause row, the pending form and the message only when it needs them."""

    def __init__(self, *, family: GraphJobs, record: JobRecord, deps: _Deps, stalled_before: datetime) -> None:
        self._family = family
        self._record = record
        self._deps = deps
        self._stalled_before = stalled_before
        self._stop_due = record.stop_requested
        self._kept = False

    def request_stop(self) -> None:
        """Postcondition: the run was asked to stop by its run id; the stop stays due while the run is not stored."""
        self._record = replace(self._record, stop_requested=True)
        self._stop_due = True
        self._deliver_stop()

    def _deliver_stop(self) -> None:
        """Postcondition: a due stop was sent; it stays due unless the run was found and stopped. Core answers a
        stop for a run that has no row yet with NOT_FOUND and nothing more, so a later look sends it again."""
        outcome = self._family.stop(self._deps.tasks, self._record)
        if outcome is WorkflowStopOutcome.STOPPED:
            self._stop_due = False

    def look(self) -> JobView:
        """Postcondition: see RunJobService.view."""
        record = self._record
        if record.failure is not None:
            # Already reported final: a run that starts late is not linked to the job.
            return _record_view(record)
        run = self._deps.results.run(tenant_id=record.owner.tenant_id, run_id=_run_id(record))
        if run is None:
            return self._without_run()
        if self._stalled(run):
            return self._settle(JobFailure.RUN_STALLED)
        if self._stop_due:
            if not run.status.is_final:
                self._deliver_stop()
        form = None
        if run.status is JobStatus.PAUSED:
            form = self._paused_form()
        view = JobView(
            record=record,
            status=run.status,
            message_id=record.message_id,
            conversation_id=record.conversation_id,
            outputs=run.outputs,
            error=run.error,
            form=form,
        )
        if not run.status.is_final:
            return view
        return self._with_answer(view, run)

    def _without_run(self) -> JobView:
        """View a job whose run row is not visible.

        Postcondition: the record's own ending, with the saved message's answer for a chatflow answered without a run;
        RUNNING while the job is younger than the stalled threshold; FAILED as RUN_NOT_CONFIRMED, saved, after it.
        """
        record = self._record
        if record.ending is not None:
            return _answered_without_run(self._deps.results, record)
        if record.started_at < self._stalled_before:
            return self._settle(JobFailure.RUN_NOT_CONFIRMED)
        return _record_view(record)

    def _settle(self, failure: JobFailure) -> JobView:
        """Postcondition: the job is FAILED for failure unless it had an ending; the stored record's view."""
        store = self._deps.store
        store.settle(self._record.id, JobEnding(status=JobStatus.FAILED, failure=failure))
        self._record = store.get(self._record.id) or self._record
        return _record_view(self._record)

    def _stalled(self, run: RunResult) -> bool:
        """Report whether a run stays running past core's time limit and the margin, as when its worker died.

        Postcondition: true only for a running run that started before stalled_before and whose last resume, if any,
        is known and before it. The pause row is read only for such a run. Paused time never counts: a paused run is
        not running, and a resumed run counts from its resume, as core's limit does.
        """
        if run.status is not JobStatus.RUNNING:
            return False
        if run.started_at is None:
            return False
        if run.started_at >= self._stalled_before:
            return False
        since = self._deps.results.running_since(run_id=_run_id(self._record), started_at=run.started_at)
        if since is None:
            return False
        return since < self._stalled_before

    def _paused_form(self) -> HumanInputRequiredResponse | None:
        """Read the form a paused run waits on, and keep the job for as long as a human may take to answer it.

        Postcondition: the pending form or None. The first paused look of this call made the job live at least the
        paused-job lifetime from now (one expiry write at most, none when it already lives that long).
        """
        record = self._record
        deps = self._deps
        if not self._kept:
            deps.store.keep_for(record.id, int(deps.paused_job_life.total_seconds()))
            self._kept = True
        return deps.results.pending_form(
            tenant_id=record.owner.tenant_id, app_id=record.owner.app_id, run_id=_run_id(record), mode=record.mode
        )

    def _with_answer(self, view: JobView, run: RunResult) -> JobView:
        """Add a chatflow's answer to the view of its final run.

        Precondition: view is built from run, and run is final.
        Postcondition: a workflow's view unchanged; for a chatflow whose message core has saved, the view with the
        message's answer and ids. While core has not saved the answer, as it finishes the run row first: RUNNING with
        no answer until ANSWER_SAVE_GRACE has passed since the run finished (or for good when that time is not
        known); after it, the view of the run's own ending with the message's ids and no answer. Nothing is written.
        """
        if view.record.mode is not AppMode.ADVANCED_CHAT:
            return view
        message = self._deps.results.message_of_run(app_id=view.record.owner.app_id, run_id=_run_id(view.record))
        if message is None:
            return view
        with_ids = replace(view, message_id=message.message_id, conversation_id=message.conversation_id)
        if message.saved:
            return replace(with_ids, answer=message.answer)
        if self._answer_may_come(run):
            return replace(view, status=JobStatus.RUNNING, outputs=None, error=None)
        return with_ids

    def _answer_may_come(self, run: RunResult) -> bool:
        """Postcondition: true while the run finished at most ANSWER_SAVE_GRACE ago, or its finish time is unknown."""
        if run.finished_at is None:
            return True
        return run.finished_at >= self._deps.now() - ANSWER_SAVE_GRACE


class MessageJobs:
    """Chat, agent-chat and completion jobs: a reader thread holds a background slot and an alive key while it reads
    the whole stream; the record and the message row are the job's state."""

    modes: Final = MESSAGE_MODES
    ending_events: Final = frozenset({StreamEvent.MESSAGE_END, StreamEvent.ERROR})

    def new_run_id(self, opening: JobOpening) -> None:
        """Postcondition: None; these runs have no run row."""
        return None

    def at_frame(self, record: JobRecord, frame: RunFrame) -> JobEnding | None:
        """Postcondition: FAILED with the message for an error; at message_end, STOPPED when a stop was requested,
        else SUCCEEDED; None for any other frame."""
        if frame.event is StreamEvent.ERROR:
            return JobEnding(status=JobStatus.FAILED, error=frame.error)
        if frame.event is not StreamEvent.MESSAGE_END:
            return None
        if record.stop_requested:
            return JobEnding(status=JobStatus.STOPPED)
        return JobEnding(status=JobStatus.SUCCEEDED)

    def at_stream_end(self, record: JobRecord) -> JobEnding | None:
        """Postcondition: NO_RESULT; a job the stream finished keeps its ending, as settle writes only once."""
        return JobEnding(status=JobStatus.FAILED, failure=JobFailure.NO_RESULT)

    def stop(self, tasks: RunTaskControl, record: JobRecord) -> None:
        """Postcondition: the task is asked to stop; nothing happens while task_id is unset."""
        if record.task_id is None:
            return
        tasks.stop_message_task(
            task_id=record.task_id,
            caller_role=record.owner.caller_role,
            caller_id=record.owner.caller_id,
        )

    def begin(self, deps: _Deps, begin: _Begin) -> None:
        """Launch the job's run and hand its frames to a reader thread.

        Precondition: the record is stored.
        Postcondition: at the cap, JobCapacityError is raised before launching and the job is removed. Otherwise launch
        ran once, after_launch ran, the alive key was refreshed and a daemon reader holds one background slot until
        the stream ends. When launch or the reader start raises, the frames are closed, the slot is released, the job
        is removed and the error propagates.
        """
        record = begin.record
        if not deps.slots.acquire(blocking=False):
            deps.store.discard(record.id)
            raise JobCapacityError(CAPACITY_RETRY_AFTER)
        frames: Iterable[str] = ()
        try:
            frames = begin.launch(None)
            begin.after_launch()
            deps.store.touch(record.id)
            deps.start_reader(self._reader(deps, record.id, frames))
        except BaseException:
            deps.slots.release()
            close_stream(frames)
            deps.store.discard(record.id)
            raise

    def _reader(self, deps: _Deps, job_id: str, frames: Iterable[str]) -> Callable[[], None]:
        """Postcondition: a function that reads the stream to its end, then frees the slot, also when reading raised."""

        def read_and_release() -> None:
            try:
                read_to_end(
                    job_id=job_id,
                    frames=frames,
                    store=deps.store,
                    stopper=lambda stopping: self.stop(deps.tasks, stopping),
                    endings=self,
                    monotonic=deps.monotonic,
                )
            finally:
                deps.slots.release()

        return read_and_release

    def looks(self, record: JobRecord, deps: _Deps, *, stalled_before: datetime) -> _MessageLooks:
        """Precondition: stalled_before does not apply, as a message job has no run row. Postcondition: looks that read
        the alive key and the record each time."""
        return _MessageLooks(family=self, job_id=record.id, deps=deps)


class _MessageLooks:
    def __init__(self, *, family: MessageJobs, job_id: str, deps: _Deps) -> None:
        self._family = family
        self._job_id = job_id
        self._deps = deps

    def _read(self) -> tuple[JobRecord, bool]:
        """Postcondition: the record and whether its reader is alive, read before it; JobNotFoundError when gone."""
        store = self._deps.store
        reader_alive = store.is_alive(self._job_id)
        record = store.get(self._job_id)
        if record is None:
            raise JobNotFoundError(self._job_id)
        return record, reader_alive

    def request_stop(self) -> None:
        """Postcondition: the task was asked to stop when its id is known; otherwise the reader sends the stop once
        the id arrives. The record is read again so ids the reader stored since are not missed."""
        record, _ = self._read()
        self._family.stop(self._deps.tasks, replace(record, stop_requested=True))

    def look(self) -> JobView:
        """Postcondition: see RunJobService.view."""
        record, reader_alive = self._read()
        checked = fail_if_reader_dead(self._deps.store, record, JobFailure.RUN_INTERRUPTED, reader_alive=reader_alive)
        view = _record_view(checked)
        if not checked.status.is_final:
            return view
        if checked.failure is not None:
            return view
        message = _saved_message(self._deps.results, checked)
        if message is None:
            return view
        error = message.error if message.error is not None else checked.error
        return replace(view, answer=message.answer, error=error)


GRAPH_JOBS: Final = GraphJobs()
MESSAGE_JOBS: Final = MessageJobs()


def family_of(mode: AppMode) -> GraphJobs | MessageJobs:
    """Postcondition: the family whose modes hold mode; JobModeNotSupportedError for any other mode."""
    if mode in GRAPH_JOBS.modes:
        return GRAPH_JOBS
    if mode in MESSAGE_JOBS.modes:
        return MESSAGE_JOBS
    raise JobModeNotSupportedError(f"App mode {mode!r} does not support run jobs")


def _run_id(record: JobRecord) -> str:
    """Precondition: record is a graph job. Postcondition: its run id."""
    if record.run_id is None:
        raise ValueError("A graph job always has its run id")
    return record.run_id


def _record_view(record: JobRecord) -> JobView:
    """Build a view from the record's own fields.

    Postcondition: status, ids and error are the record's; answer, outputs and form are None.
    """
    return JobView(
        record=record,
        status=record.status,
        message_id=record.message_id,
        conversation_id=record.conversation_id,
        error=record.error,
    )


def _answered_without_run(results: RunResultReader, record: JobRecord) -> JobView:
    """View a graph job that has an ending and no run row.

    Postcondition: the record's view; for a chatflow that ended without a failure (an annotation reply or input
    moderation answered it and no run started), with the saved message's answer.
    """
    view = _record_view(record)
    if record.failure is not None:
        return view
    message = _saved_message(results, record)
    if message is None:
        return view
    return replace(view, answer=message.answer)


def _saved_message(results: RunResultReader, record: JobRecord) -> MessageResult | None:
    """Read the saved message of a finished job.

    Precondition: the job's status is final.
    Postcondition: the message row; None when the record has no message id or the row is not visible.
    """
    if record.message_id is None:
        return None
    return results.message(app_id=record.owner.app_id, message_id=record.message_id)


class RunJobService:
    """Starts jobs, and answers view, wait and stop for the owner of a job.

    Precondition: built once per process with a store, result reader and task control.
    Postcondition: background readers of this process stay within their cap.
    """

    def __init__(
        self,
        *,
        store: RunJobStore,
        results: RunResultReader,
        tasks: RunTaskControl,
        max_background_runs: int,
        run_time_limit: timedelta,
        paused_job_life: timedelta,
        start_reader: ReaderStarter,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = naive_utc_now,
    ) -> None:
        """Create the service.

        Precondition: max_background_runs is positive; run_time_limit is core's limit on one run's execution time;
        paused_job_life is how long a paused run may wait for a human; start_reader runs the function it gets on a
        thread of its own, or raises and starts nothing; sleep and monotonic are consistent with each other; now
        returns naive UTC time, as run rows store it.
        Postcondition: no slot is held.
        """
        self._deps = _Deps(
            store=store,
            results=results,
            tasks=tasks,
            slots=threading.BoundedSemaphore(max_background_runs),
            start_reader=start_reader,
            monotonic=monotonic,
            now=now,
            paused_job_life=paused_job_life,
        )
        self._stalled_after = run_time_limit + RUN_TIME_LIMIT_MARGIN
        self._sleep = sleep
        self._now = now

    def start(
        self, opening: JobOpening, launch: Launch, *, wait_seconds: int, after_launch: Callable[[], None]
    ) -> JobView:
        """Create a job and start its run, or find the earlier job of the same idempotency key; then wait for it.

        Precondition: opening names a run the caller may start or follow; launch is the operation's handler, which
        checks the app, starts and audits the run and returns its SSE frames; wait_seconds is between 0 and
        WAIT_MAX_SECONDS.
        Postcondition: JobModeNotSupportedError, with nothing stored or launched, when the app's mode has no family.
        The job id is derived from the owner and the key when a key is given, so a repeated key finds the earlier job
        without launching; it is random otherwise. For a new job, the family's begin ran (see GraphJobs.begin and
        MessageJobs.begin). after_launch ran once, right after launch returned or was skipped for a repeated key,
        before any read or wait. Reading and waiting share one budget of wait_seconds: the view is returned once the
        job is final or paused with a waiting form, or the budget is used up. When the store raises, nothing ran.
        JobNotFoundError when a repeated key's job expired meanwhile.
        """
        family = family_of(opening.mode)
        deadline = self._deps.monotonic() + wait_seconds
        record = JobRecord(
            id=_job_id(opening),
            owner=opening.owner,
            mode=opening.mode,
            op=opening.op,
            started_at=self._now(),
            run_id=family.new_run_id(opening),
        )
        # Store first so a repeated key at the cap still finds its earlier job.
        if not self._deps.store.create(record):
            after_launch()
            return self._wait_until(opening.owner, record.id, deadline)
        begin = _Begin(
            record=record,
            launch=launch,
            after_launch=after_launch,
            followed=opening.followed_run_id is not None,
            deadline=deadline,
            wait_seconds=wait_seconds,
        )
        family.begin(self._deps, begin)
        return self._wait_until(opening.owner, record.id, deadline)

    def view(self, owner: JobOwner, job_id: str) -> JobView:
        """Describe a job's current state.

        Postcondition: a view of the job. A job the service failed is FAILED with its failure's message, final for good,
        and has no answer. A GRAPH job with a visible run row takes status, outputs and error from the run, and its form
        from the pending form while paused (None otherwise); a run that stays running past core's time limit and
        RUN_TIME_LIMIT_MARGIN fails the job as RUN_STALLED, saved. A chatflow job whose run is final takes the answer
        and ids of the run's message once core saved it, and is RUNNING with no answer before; when the answer is still
        not saved ANSWER_SAVE_GRACE after the run finished, the run's own ending with the message's ids and no answer.
        Without a visible run row a GRAPH job shows its record's own ending (with the saved message's answer for a
        chatflow answered without a run), else RUNNING until it is older than core's time limit and the margin, and then
        FAILED as RUN_NOT_CONFIRMED, saved. A MESSAGE job takes its record's status; its reader's death (alive key gone,
        no ending) fails it as RUN_INTERRUPTED, saved; once final it takes the message's answer and error, with the
        record's error as the fallback. Raises JobNotFoundError when the job is missing or owned by someone else.
        """
        return self._looks(self._owned(owner, job_id)).look()

    def wait(self, owner: JobOwner, job_id: str, *, wait_seconds: int) -> JobView:
        """Wait for a job to finish or pause.

        Precondition: wait_seconds is between 0 and WAIT_MAX_SECONDS; the routes validate it.
        Postcondition: returns once the job is final or paused with a waiting form, the wait time is used up, or after
        one look for wait_seconds of 0. Raises JobNotFoundError as view does.
        """
        return self._wait_until(owner, job_id, self._deps.monotonic() + wait_seconds)

    def _wait_until(self, owner: JobOwner, job_id: str, deadline: float) -> JobView:
        """Look at the job once a second until it settles or the deadline passes.

        Postcondition: the last look's view. A GRAPH job's record is read once for the whole call.
        """
        looks = self._looks(self._owned(owner, job_id))
        view = looks.look()
        while not _settled(view):
            remaining = deadline - self._deps.monotonic()
            if remaining <= 0:
                return view
            self._sleep(min(POLL_INTERVAL_SECONDS, remaining))
            view = looks.look()
        return view

    def stop(self, owner: JobOwner, job_id: str) -> JobView:
        """Ask a job to stop.

        Postcondition: a final job is left untouched and nothing is sent. Otherwise stop_requested is stored and the
        run is asked to stop now: a GRAPH job by its run id; a MESSAGE job by its task id when known, else its reader
        sends the stop once the id arrives. A GRAPH run that has no row yet does not take the stop (core answers
        NOT_FOUND), so every later look that finds the run running sends it again. Returns the fresh view. Raises
        JobNotFoundError when the job is missing or owned by someone else.
        """
        looks = self._looks(self._owned(owner, job_id))
        view = looks.look()
        if view.status.is_final:
            return view
        self._deps.store.request_stop(job_id)
        looks.request_stop()
        return looks.look()

    def _owned(self, owner: JobOwner, job_id: str) -> JobRecord:
        """Load the owner's job.

        Postcondition: the record; raises JobNotFoundError when the job is missing or owned by someone else.
        """
        record = self._deps.store.get(job_id)
        if record is None:
            raise JobNotFoundError(job_id)
        if record.owner != owner:
            raise JobNotFoundError(job_id)
        return record

    def _looks(self, record: JobRecord) -> _Looks:
        """Postcondition: one call's looks at the job, by its family."""
        stalled_before = self._now() - self._stalled_after
        return family_of(record.mode).looks(record, self._deps, stalled_before=stalled_before)


def _settled(view: JobView) -> bool:
    """Report whether waiting for the job is pointless.

    Postcondition: true when the view's status is final, or paused with a form waiting for input. A paused job
    without a form is being resumed, so it is not settled.
    """
    if view.status.is_final:
        return True
    return view.status is JobStatus.PAUSED and view.form is not None
