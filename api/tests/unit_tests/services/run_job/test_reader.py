import json
import logging
import math
from collections.abc import Iterable, Iterator
from datetime import datetime
from typing import override

import pytest

from configs import dify_config
from core.app.entities.task_entities import StreamEvent
from graphon.enums import WorkflowExecutionStatus
from models.enums import CreatorUserRole
from models.model import AppMode
from repositories.run_job_store import RedisRunJobStore
from services.run_job.contracts import JobEnding, JobIds, JobKey, JobOwner, JobRecord, JobStatus
from services.run_job.reader import FRAMES_BEFORE_SUBSCRIBE, read_in_request
from services.run_job.service import GRAPH_JOBS
from tests.unit_tests.services.run_job.fakes import (
    ClosableFrames,
    InMemoryRedis,
    RecordingJobStopper,
    workflow_finished,
)

JOB_ID = "job-1"
TENANT_ID = "t1"
KEY = JobKey(tenant_id=TENANT_ID, job_id=JOB_ID)
RUN_ID = "run-1"
SAMPLE_OP = "run.sample"
STARTED_AT = datetime(2026, 11, 29, 12, 0, 0)
IDS = {"task_id": "task-1", "workflow_run_id": RUN_ID, "message_id": "msg-1", "conversation_id": "conv-1"}


def _frame(event: StreamEvent, **fields: object) -> str:
    return f"data: {json.dumps({'event': event.value, **fields})}\n\n"


PING = f"event: {StreamEvent.PING.value}\n\n"


def _finished(status: WorkflowExecutionStatus, error: str | None = None) -> str:
    return f"data: {workflow_finished(status, error).model_dump_json()}\n\n"


class RaisingFrames:
    def __init__(self, frames: list[str]) -> None:
        self._frames = frames

    def __iter__(self) -> Iterator[str]:
        yield from self._frames
        raise ConnectionError("stream broke")


@pytest.fixture
def redis() -> InMemoryRedis:
    return InMemoryRedis()


@pytest.fixture
def store(redis: InMemoryRedis) -> RedisRunJobStore:
    return RedisRunJobStore(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)


@pytest.fixture
def stopper() -> RecordingJobStopper:
    return RecordingJobStopper()


def _open(store: RedisRunJobStore, mode: AppMode) -> None:
    """Store a new job as the service does: a graph job knows its run id from the start."""
    store.create(
        JobRecord(
            id=JOB_ID,
            owner=JobOwner(
                tenant_id=TENANT_ID, app_id="app-1", caller_role=CreatorUserRole.ACCOUNT, caller_id="acct-1"
            ),
            mode=mode,
            op=SAMPLE_OP,
            started_at=STARTED_AT,
            run_id=RUN_ID,
        )
    )


def _read(store: RedisRunJobStore, stopper: RecordingJobStopper, frames: Iterable[str]) -> JobRecord:
    """Read the whole stream in the request, as a graph job's start call does when it has no deadline."""
    read_in_request(key=KEY, frames=frames, store=store, stopper=stopper, endings=GRAPH_JOBS, deadline=math.inf)
    record = store.get(KEY)
    assert record is not None
    return record


def test_message_end_ends_a_chatflow_answered_without_a_run(
    store: RedisRunJobStore, stopper: RecordingJobStopper
) -> None:
    """A chatflow's run row, when it has one, outranks this ending in every view."""
    _open(store, AppMode.ADVANCED_CHAT)
    end = _frame(StreamEvent.MESSAGE_END, task_id="task-1", id="msg-1", metadata={})

    assert _read(store, stopper, [end]).status is JobStatus.SUCCEEDED


def test_a_graph_job_ends_with_workflow_finished_not_the_error_before_it(
    store: RedisRunJobStore, stopper: RecordingJobStopper
) -> None:
    """Core's worker follows an error with a failed workflow_finished that carries the same message."""
    _open(store, AppMode.WORKFLOW)
    error = _frame(StreamEvent.ERROR, code="internal_server_error", status=500, message="boom")

    assert _read(store, stopper, [error]).ending is None

    store.discard(KEY)
    _open(store, AppMode.WORKFLOW)
    record = _read(store, stopper, [error, _finished(WorkflowExecutionStatus.FAILED, "boom")])

    assert (record.status, record.error, record.failure) == (JobStatus.FAILED, "boom", None)


def test_a_graph_stream_of_pings_leaves_the_job_to_its_run_row(
    store: RedisRunJobStore, stopper: RecordingJobStopper
) -> None:
    """A queued run is silent until its stream's idle timeout ends it; the run row decides the job later."""
    _open(store, AppMode.WORKFLOW)

    record = _read(store, stopper, [PING])

    assert (record.run_id, record.ending) == (RUN_ID, None)


def test_a_stream_that_raises_leaves_a_graph_job_to_its_run_row(
    store: RedisRunJobStore, stopper: RecordingJobStopper
) -> None:
    _open(store, AppMode.WORKFLOW)
    graph_job = _read(store, stopper, RaisingFrames([PING]))

    assert graph_job.ending is None


def test_a_pending_stop_is_applied_once_the_task_id_arrives(
    store: RedisRunJobStore, stopper: RecordingJobStopper
) -> None:
    _open(store, AppMode.WORKFLOW)
    store.request_stop(KEY)
    frames = [
        _frame(StreamEvent.WORKFLOW_STARTED, **IDS, data={}),
        _frame(StreamEvent.NODE_STARTED, **IDS, data={}),
    ]

    _read(store, stopper, frames)

    assert [(record.task_id, record.run_id) for record in stopper.stopped] == [("task-1", RUN_ID)]


def test_a_stop_requested_after_the_ids_are_stored_is_not_sent_by_the_reader(
    store: RedisRunJobStore, stopper: RecordingJobStopper
) -> None:
    _open(store, AppMode.WORKFLOW)
    frames = (
        frame
        for frame in [
            _frame(StreamEvent.WORKFLOW_STARTED, **IDS, data={}),
            _frame(StreamEvent.NODE_STARTED, **IDS, data={}),
        ]
    )

    def late_stop() -> Iterator[str]:
        for index, frame in enumerate(frames):
            if index == 1:
                store.request_stop(KEY)
            yield frame

    _read(store, stopper, late_stop())

    assert stopper.stopped == []


class CountingStore(RedisRunJobStore):
    def __init__(self, redis: InMemoryRedis) -> None:
        super().__init__(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)
        self.gets = 0
        self.writes = 0

    @override
    def get(self, key: JobKey) -> JobRecord | None:
        self.gets += 1
        return super().get(key)

    @override
    def record_ids(self, key: JobKey, ids: JobIds) -> None:
        self.writes += 1
        super().record_ids(key, ids)

    @override
    def settle(self, key: JobKey, ending: JobEnding) -> bool:
        self.writes += 1
        return super().settle(key, ending)


def test_a_graph_read_in_the_request_takes_the_frame_after_cores_first_ping_before_it_stops(
    store: RedisRunJobStore, stopper: RecordingJobStopper
) -> None:
    """Core subscribes, and so enqueues the run, only when its second frame is asked for."""
    _open(store, AppMode.WORKFLOW)
    asked: list[int] = []

    def frames() -> Iterator[str]:
        for index in range(5):
            asked.append(index)
            yield PING

    read_in_request(key=KEY, frames=frames(), store=store, stopper=stopper, endings=GRAPH_JOBS, deadline=-math.inf)

    assert len(asked) == FRAMES_BEFORE_SUBSCRIBE + 1


def test_a_graph_read_in_the_request_stops_once_the_job_has_its_ending(
    store: RedisRunJobStore, stopper: RecordingJobStopper
) -> None:
    _open(store, AppMode.WORKFLOW)
    frames = ClosableFrames([PING, _finished(WorkflowExecutionStatus.SUCCEEDED), PING, PING])
    asked: list[str] = []

    def counted() -> Iterator[str]:
        for frame in frames:
            asked.append(frame)
            yield frame

    read_in_request(key=KEY, frames=counted(), store=store, stopper=stopper, endings=GRAPH_JOBS, deadline=math.inf)

    record = store.get(KEY)
    assert record is not None
    assert (record.status, len(asked)) == (JobStatus.SUCCEEDED, 2)


def test_a_graph_read_in_the_request_closes_the_stream(store: RedisRunJobStore, stopper: RecordingJobStopper) -> None:
    _open(store, AppMode.WORKFLOW)
    frames = ClosableFrames([PING, PING, PING])

    read_in_request(key=KEY, frames=frames, store=store, stopper=stopper, endings=GRAPH_JOBS, deadline=-math.inf)

    assert frames.closed


class IdsFailOnceStore(RedisRunJobStore):
    def __init__(self, redis: InMemoryRedis) -> None:
        super().__init__(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)
        self.failures_left = 0

    @override
    def record_ids(self, key: JobKey, ids: JobIds) -> None:
        if self.failures_left > 0:
            self.failures_left -= 1
            raise ConnectionError("redis blip")
        super().record_ids(key, ids)


class SettleFailsOnceStore(RedisRunJobStore):
    def __init__(self, redis: InMemoryRedis) -> None:
        super().__init__(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)
        self.failures_left = 1

    @override
    def settle(self, key: JobKey, ending: JobEnding) -> bool:
        if self.failures_left > 0:
            self.failures_left -= 1
            raise ConnectionError("redis blip")
        return super().settle(key, ending)


def test_an_ending_whose_save_failed_is_saved_when_the_stream_ends(
    redis: InMemoryRedis, stopper: RecordingJobStopper
) -> None:
    store = SettleFailsOnceStore(redis)
    _open(store, AppMode.ADVANCED_CHAT)
    end = _frame(StreamEvent.MESSAGE_END, task_id="task-1", id="msg-1", message_id="msg-1", metadata={})

    record = _read(store, stopper, [end, PING])

    assert (record.status, record.failure) == (JobStatus.SUCCEEDED, None)


class StoppedMeanwhileStore(SettleFailsOnceStore):
    """Someone asks for a stop right after the first save of the ending failed."""

    @override
    def settle(self, key: JobKey, ending: JobEnding) -> bool:
        try:
            return super().settle(key, ending)
        except ConnectionError:
            self.request_stop(key)
            raise


def test_a_stop_after_the_ending_was_found_does_not_change_it(
    redis: InMemoryRedis, stopper: RecordingJobStopper
) -> None:
    store = StoppedMeanwhileStore(redis)
    _open(store, AppMode.AGENT)
    end = _frame(StreamEvent.MESSAGE_END, task_id="task-1", id="msg-1", message_id="msg-1", metadata={})

    assert _read(store, stopper, [end]).status is JobStatus.SUCCEEDED


class GetFailsStore(RedisRunJobStore):
    def __init__(self, redis: InMemoryRedis) -> None:
        super().__init__(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)
        self.failures_left = 0

    @override
    def get(self, key: JobKey) -> JobRecord | None:
        if self.failures_left > 0:
            self.failures_left -= 1
            raise ConnectionError("redis blip")
        return super().get(key)


def test_an_ending_whose_job_could_not_be_read_is_saved_when_the_stream_ends(
    redis: InMemoryRedis, stopper: RecordingJobStopper
) -> None:
    store = GetFailsStore(redis)
    _open(store, AppMode.ADVANCED_CHAT)
    store.failures_left = 1
    end = _frame(StreamEvent.MESSAGE_END, task_id="task-1", id="msg-1", message_id="msg-1", metadata={})

    record = _read(store, stopper, [end, PING])

    assert (record.status, record.message_id, record.failure) == (JobStatus.SUCCEEDED, "msg-1", None)


def test_ids_whose_save_failed_are_saved_by_the_next_frame(redis: InMemoryRedis, stopper: RecordingJobStopper) -> None:
    store = IdsFailOnceStore(redis)
    _open(store, AppMode.WORKFLOW)
    store.failures_left = 1
    frames = [_frame(StreamEvent.WORKFLOW_STARTED, **IDS, data={}), _frame(StreamEvent.NODE_STARTED, **IDS, data={})]

    record = _read(store, stopper, frames)

    assert (record.task_id, record.message_id) == ("task-1", "msg-1")


def test_a_pending_stop_is_sent_once_after_a_failed_id_save(redis: InMemoryRedis, stopper: RecordingJobStopper) -> None:
    store = IdsFailOnceStore(redis)
    _open(store, AppMode.WORKFLOW)
    store.request_stop(KEY)
    store.failures_left = 1
    frames = [
        _frame(StreamEvent.WORKFLOW_STARTED, **IDS, data={}),
        _frame(StreamEvent.NODE_STARTED, **IDS, data={}),
        _frame(StreamEvent.NODE_FINISHED, **IDS, data={}),
    ]

    _read(store, stopper, frames)

    assert [(record.task_id, record.run_id) for record in stopper.stopped] == [("task-1", RUN_ID)]


def test_a_frame_that_does_not_fit_cores_model_is_logged_once_per_event(
    store: RedisRunJobStore, stopper: RecordingJobStopper, caplog: pytest.LogCaptureFixture
) -> None:
    _open(store, AppMode.ADVANCED_CHAT)
    broken_end = _frame(StreamEvent.MESSAGE_END, id="msg-1", answer="secret answer")
    frames = [broken_end, broken_end, "data: not json\n\n", PING]

    with caplog.at_level(logging.ERROR, logger="services.run_job.reader"):
        record = _read(store, stopper, frames)

    misfits = [entry for entry in caplog.records if "does not fit" in entry.getMessage()]
    assert [entry.levelno for entry in misfits] == [logging.ERROR, logging.ERROR]
    assert JOB_ID in misfits[0].getMessage()
    assert "message_end" in misfits[0].getMessage()
    assert "task_id" in misfits[0].getMessage()
    assert "secret answer" not in caplog.text
    assert record.ending is None


CHAT_IDS = {"task_id": "task-1", "message_id": "msg-1", "conversation_id": "conv-1"}


def test_token_frames_with_known_ids_make_no_store_call(redis: InMemoryRedis, stopper: RecordingJobStopper) -> None:
    store = CountingStore(redis)
    _open(store, AppMode.ADVANCED_CHAT)
    first = _frame(StreamEvent.MESSAGE, answer="a", **CHAT_IDS)
    tokens = [_frame(StreamEvent.MESSAGE, answer="t", **CHAT_IDS) for _ in range(50)]
    tokens += [_frame(StreamEvent.MESSAGE, answer="t") for _ in range(50)]
    counts_at_end: list[tuple[int, int]] = []

    def frames() -> Iterator[str]:
        yield first
        store.gets = store.writes = 0
        yield from tokens
        counts_at_end.append((store.gets, store.writes))

    _read(store, stopper, frames())

    assert counts_at_end == [(0, 0)]
