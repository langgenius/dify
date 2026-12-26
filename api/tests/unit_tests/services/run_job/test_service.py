import json
import queue
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import override

import pytest

from configs import dify_config
from core.app.apps import streaming_utils
from core.app.entities.task_entities import StreamEvent
from graphon.enums import WorkflowExecutionStatus
from models.enums import CreatorUserRole
from models.model import AppMode
from repositories.run_job_store import RedisRunJobStore
from services.app_generate_service import AppGenerateService
from services.run_job.contracts import JobEnding, JobFailure, JobIds, JobOwner, JobRecord, JobStatus, RunPlan
from services.run_job.service import (
    AGENT_JOBS,
    ANSWER_SAVE_GRACE,
    GRAPH_JOBS,
    POLL_INTERVAL_SECONDS,
    RUN_TIME_LIMIT_MARGIN,
    WAIT_MAX_SECONDS,
    JobModeNotSupportedError,
    JobNotFoundError,
    JobNotSupportedError,
    JobOpening,
    JobView,
    MessageResult,
    RunJobService,
    RunResult,
    family_of,
)
from services.workflow.graph_check import MESSAGE_MODES
from tests.unit_tests.services.run_job.fakes import (
    AGENT_RUN_TIME_LIMIT,
    PAUSED_JOB_LIFE,
    RUN_TIME_LIMIT,
    CoreRunStream,
    InMemoryRedis,
    InMemoryRunResults,
    RecordingTaskControl,
    human_input_form,
    workflow_finished,
)

OWNER = JobOwner(tenant_id="t1", app_id="a1", caller_role=CreatorUserRole.ACCOUNT, caller_id="u1")
OTHER = JobOwner(tenant_id="t1", app_id="a1", caller_role=CreatorUserRole.ACCOUNT, caller_id="u2")
SAMPLE_OP = "run.sample"
FOLLOWED_RUN_ID = "followed-run"
STALLED_AFTER = RUN_TIME_LIMIT + RUN_TIME_LIMIT_MARGIN
ONE_SECOND = timedelta(seconds=1)
PING = f"event: {StreamEvent.PING.value}\n\n"
# Core's receive() waits one second for a message before stream_topic_events checks its idle timeout.
CORE_RECEIVE_SECONDS = 1
# Room for the test machine, on top of a stated bound.
SLACK_SECONDS = 1


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.wall = datetime(2026, 11, 18, 12, 0, 0)
        self.slept: list[float] = []

    def utc_now(self) -> datetime:
        return self.wall

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


class CountingRedis(InMemoryRedis):
    """Counts reads of job hashes."""

    def __init__(self) -> None:
        super().__init__()
        self.record_reads = 0

    @override
    def hgetall(self, name: str) -> dict[bytes, bytes]:
        self.record_reads += 1
        return super().hgetall(name)


class BrokenStore(RedisRunJobStore):
    def __init__(self) -> None:
        super().__init__(redis_client=InMemoryRedis(), job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)

    @override
    def create(self, record: JobRecord) -> bool:
        raise ConnectionError(f"redis down for {record.id}")


@dataclass
class Harness:
    service: RunJobService
    store: RedisRunJobStore
    results: InMemoryRunResults
    tasks: RecordingTaskControl
    redis: CountingRedis
    clock: FakeClock


def _harness(
    *,
    store: RedisRunJobStore | None = None,
    real_clock: bool = False,
) -> Harness:
    clock = FakeClock()
    redis = CountingRedis()
    store = store or RedisRunJobStore(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)
    results = InMemoryRunResults()
    tasks = RecordingTaskControl(results=results)
    service = RunJobService(
        store=store,
        results=results,
        tasks=tasks,
        run_time_limit=RUN_TIME_LIMIT,
        agent_run_time_limit=AGENT_RUN_TIME_LIMIT,
        paused_job_life=PAUSED_JOB_LIFE,
        sleep=time.sleep if real_clock else clock.sleep,
        monotonic=time.monotonic if real_clock else clock.monotonic,
        now=clock.utc_now,
    )
    return Harness(service=service, store=store, results=results, tasks=tasks, redis=redis, clock=clock)


def _opening(mode: AppMode = AppMode.WORKFLOW, key: str | None = None, followed: str | None = None) -> JobOpening:
    return JobOpening(owner=OWNER, mode=mode, op=SAMPLE_OP, idempotency_key=key, followed_run_id=followed)


def _job(harness: Harness, mode: AppMode = AppMode.WORKFLOW, *, age: timedelta = timedelta()) -> JobRecord:
    """Store a job as start would, without launching a run: a graph job with its run id, created age ago."""
    record = JobRecord(
        id=str(uuid.uuid4()),
        owner=OWNER,
        mode=mode,
        op=SAMPLE_OP,
        started_at=harness.clock.wall - age,
        run_id=str(uuid.uuid4()) if mode in GRAPH_JOBS.modes else None,
    )
    harness.store.create(record)
    return record


def _run_of(job: JobRecord) -> tuple[str, str]:
    assert job.run_id is not None
    return (job.owner.tenant_id, job.run_id)


def _data(payload: dict[str, object]) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _started(run_id: str) -> str:
    return _data({"event": "workflow_started", "task_id": "task-1", "workflow_run_id": run_id, "data": {}})


def _finished(run_id: str, status: WorkflowExecutionStatus, error: str | None = None) -> str:
    finished = workflow_finished(status, error).model_copy(update={"workflow_run_id": run_id})
    return f"data: {finished.model_dump_json()}\n\n"


@dataclass(frozen=True)
class GraphPlan:
    run_id: str
    idle_timeout: float


def _graph(plan: RunPlan | None) -> GraphPlan:
    """The two values every graph job's plan must carry."""
    assert plan is not None
    assert plan.run_id is not None
    assert plan.idle_timeout_seconds is not None
    return GraphPlan(run_id=plan.run_id, idle_timeout=plan.idle_timeout_seconds)


@dataclass
class Launches:
    """Records each launch's plan and hands out the frames make_frames builds for it."""

    make_frames: Callable[[RunPlan | None], Iterable[str]] = lambda _plan: [PING]
    plans: list[RunPlan | None] = field(default_factory=list)

    def __call__(self, plan: RunPlan | None) -> Iterable[str]:
        self.plans.append(plan)
        return self.make_frames(plan)

    @property
    def count(self) -> int:
        return len(self.plans)


def _start(
    harness: Harness,
    launch: Callable[[RunPlan | None], Iterable[str]],
    *,
    opening: JobOpening | None = None,
    wait_seconds: int = 0,
    after_launch: Callable[[], None] = lambda: None,
) -> JobView:
    return harness.service.start(opening or _opening(), launch, wait_seconds=wait_seconds, after_launch=after_launch)


# Starting jobs


def test_start_fails_before_any_run_when_the_store_is_unavailable() -> None:
    launches = Launches()
    harness = _harness(store=BrokenStore())

    with pytest.raises(ConnectionError):
        _start(harness, launches)

    assert launches.count == 0


@pytest.mark.parametrize("mode", [AppMode.CHANNEL, AppMode.RAG_PIPELINE])
def test_a_mode_without_a_family_is_refused_before_anything_is_stored_or_launched(mode: AppMode) -> None:
    launches = Launches()
    harness = _harness()

    with pytest.raises(JobModeNotSupportedError):
        _start(harness, launches, opening=_opening(mode))

    assert launches.count == 0
    assert harness.redis.hashes == {}


def test_a_graph_job_chooses_a_fresh_run_id_and_launches_with_it_and_the_wait() -> None:
    launches = Launches()
    harness = _harness()

    first = _start(harness, launches, opening=_opening(key="k1"), wait_seconds=3)
    second = _start(harness, launches, opening=_opening(key="k2"), wait_seconds=3)

    assert launches.plans == [
        RunPlan(job=first.record.key, run_id=first.record.run_id, idle_timeout_seconds=3),
        RunPlan(job=second.record.key, run_id=second.record.run_id, idle_timeout_seconds=3),
    ]
    assert first.record.run_id != second.record.run_id
    assert first.record.run_id not in {first.record.id, second.record.id}
    assert uuid.UUID(first.record.run_id or "").version == 4


def test_a_repeated_key_finds_the_first_job_without_launching_and_still_runs_after_launch() -> None:
    launches = Launches()
    harness = _harness()
    after: list[str] = []

    first = _start(harness, launches, opening=_opening(key="k1"), after_launch=lambda: after.append("first"))
    again = _start(harness, launches, opening=_opening(key="k1"), after_launch=lambda: after.append("again"))

    assert again.record.id == first.record.id
    assert launches.count == 1
    assert after == ["first", "again"]


def test_a_keyed_job_id_follows_the_owner_and_the_key_and_an_unkeyed_one_is_new_each_time() -> None:
    harness = _harness()
    launches = Launches()

    keyed = _start(harness, launches, opening=_opening(key="k1")).record.id
    other_owner = harness.service.start(
        JobOpening(owner=OTHER, mode=AppMode.WORKFLOW, op=SAMPLE_OP, idempotency_key="k1"),
        launches,
        wait_seconds=0,
        after_launch=lambda: None,
    ).record.id
    unkeyed = {_start(harness, launches).record.id for _ in range(2)}

    assert keyed != other_owner
    assert len(unkeyed) == 2


def test_a_failed_launch_leaves_no_job_and_runs_no_after_launch() -> None:
    harness = _harness()
    after: list[str] = []

    def refuse(_plan: RunPlan | None) -> Iterable[str]:
        raise ValueError("bad input")

    with pytest.raises(ValueError, match="bad input"):
        _start(harness, refuse, after_launch=lambda: after.append("ran"))

    assert harness.redis.hashes == {}
    assert after == []


def test_after_launch_runs_before_the_graph_frames_are_read() -> None:
    harness = _harness()
    order: list[str] = []

    def frames(_plan: RunPlan | None) -> Iterator[str]:
        order.append("read")
        yield PING

    _start(harness, frames, after_launch=lambda: order.append("after_launch"))

    assert order == ["after_launch", "read"]


def _use_virtual_stream_clock(monkeypatch: pytest.MonkeyPatch, harness: Harness, run: CoreRunStream) -> None:
    """Advance harness.clock on empty subscription receives instead of blocking in real time."""
    monkeypatch.setattr(streaming_utils.time, "time", harness.clock.monotonic)

    def virtual_receive(timeout: float | None = 0.1) -> bytes | None:
        try:
            return run.subscription._queue.get_nowait()
        except queue.Empty:
            if timeout is not None:
                harness.clock.sleep(timeout)
            return None

    monkeypatch.setattr(run.subscription, "receive", virtual_receive)


# Graph jobs: the start call


def test_a_graph_job_holds_no_subscription_or_app_slot_after_the_start_call_while_its_run_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _harness()
    run = CoreRunStream()
    _use_virtual_stream_clock(monkeypatch, harness, run)

    def launch(plan: RunPlan | None) -> Iterable[str]:
        graph = _graph(plan)
        run.subscription.publish(_started(graph.run_id).removeprefix("data: ").encode())
        return run.frames(idle_timeout=graph.idle_timeout)

    view = _start(harness, launch, wait_seconds=1)

    assert view.status is JobStatus.RUNNING
    assert run.subscription.closed
    assert run.slot.held == 0
    assert run.enqueued == 1


def test_a_queued_silent_run_answers_within_twice_the_wait_and_one_second(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _harness()
    run = CoreRunStream()
    _use_virtual_stream_clock(monkeypatch, harness, run)
    wait_seconds = 1

    began = harness.clock.monotonic()
    view = _start(
        harness,
        lambda plan: run.frames(idle_timeout=_graph(plan).idle_timeout),
        wait_seconds=wait_seconds,
    )
    held = harness.clock.monotonic() - began

    assert view.status is JobStatus.RUNNING
    assert held < 2 * wait_seconds + CORE_RECEIVE_SECONDS + SLACK_SECONDS
    assert run.enqueued == 1


@pytest.mark.parametrize("channel_type", ["pubsub", "streams"])
def test_a_wait_of_zero_still_enqueues_the_run(channel_type: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The service's own enqueue-on-subscribe, for each PUBSUB_REDIS_CHANNEL_TYPE, under core's stream."""
    monkeypatch.setattr(dify_config, "PUBSUB_REDIS_CHANNEL_TYPE", channel_type)
    harness = _harness()
    run = CoreRunStream()
    _use_virtual_stream_clock(monkeypatch, harness, run)
    enqueued: list[str] = []

    def launch(plan: RunPlan | None) -> Iterable[str]:
        graph = _graph(plan)
        on_subscribe = AppGenerateService._build_streaming_task_on_subscribe(lambda: enqueued.append(graph.run_id))
        return run.frames(idle_timeout=graph.idle_timeout, on_subscribe=on_subscribe)

    view = _start(harness, launch, wait_seconds=0)

    assert enqueued == [view.record.run_id]
    assert run.subscription.closed


def test_a_run_that_finishes_inside_the_hold_answers_final_in_the_start_call() -> None:
    harness = _harness()

    def launch(plan: RunPlan | None) -> list[str]:
        graph = _graph(plan)
        harness.results.runs[("t1", graph.run_id)] = RunResult(status=JobStatus.SUCCEEDED, outputs={"x": 1})
        return [PING, _started(graph.run_id), _finished(graph.run_id, WorkflowExecutionStatus.SUCCEEDED)]

    view = _start(harness, launch, wait_seconds=WAIT_MAX_SECONDS)

    assert (view.status, view.outputs) == (JobStatus.SUCCEEDED, {"x": 1})


def test_bad_inputs_answer_the_failure_with_cores_reason_in_the_start_call() -> None:
    """A run that fails before it is stored reports only through core's synthetic started and failed frames."""
    harness = _harness()

    def launch(plan: RunPlan | None) -> list[str]:
        graph = _graph(plan)
        failed = _finished(graph.run_id, WorkflowExecutionStatus.FAILED, "topic is required")
        return [PING, _started(graph.run_id), failed]

    view = _start(harness, launch, wait_seconds=WAIT_MAX_SECONDS)

    assert (view.status, view.error) == (JobStatus.FAILED, "topic is required")


def test_a_longer_run_answers_running_and_then_final_from_its_run_row_alone() -> None:
    harness = _harness()

    started = _start(harness, lambda plan: [PING, _started(_graph(plan).run_id)], wait_seconds=0)
    harness.results.runs[_run_of(started.record)] = RunResult(status=JobStatus.SUCCEEDED, outputs={"x": 1})
    later = harness.service.wait(OWNER, started.record.id, wait_seconds=WAIT_MAX_SECONDS)

    assert started.status is JobStatus.RUNNING
    assert (later.status, later.outputs) == (JobStatus.SUCCEEDED, {"x": 1})


# Graph jobs: following a run


def test_a_followed_run_is_launched_once_closed_unread_and_answered_from_its_row() -> None:
    harness = _harness()
    read: list[str] = []

    def frames() -> Iterator[str]:
        read.append("read")
        yield PING

    launches = Launches(make_frames=lambda _plan: frames())
    harness.results.runs[("t1", FOLLOWED_RUN_ID)] = RunResult(status=JobStatus.SUCCEEDED, outputs={"x": 1})

    view = _start(harness, launches, opening=_opening(followed=FOLLOWED_RUN_ID), wait_seconds=WAIT_MAX_SECONDS)

    assert launches.plans == [None]
    assert read == []
    assert (view.record.run_id, view.status, view.outputs) == (FOLLOWED_RUN_ID, JobStatus.SUCCEEDED, {"x": 1})


# Graph jobs: their state


def test_view_and_stop_hide_a_job_from_another_owner() -> None:
    harness = _harness()
    job = _job(harness)

    with pytest.raises(JobNotFoundError):
        harness.service.view(OTHER, job.id)
    with pytest.raises(JobNotFoundError):
        harness.service.view(OWNER, "missing")
    with pytest.raises(JobNotFoundError):
        harness.service.stop(OTHER, job.id)


def test_the_run_row_outranks_the_records_own_ending() -> None:
    harness = _harness()
    job = _job(harness, AppMode.ADVANCED_CHAT)
    harness.store.settle(job.key, JobEnding(status=JobStatus.SUCCEEDED))
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.FAILED, error="node failed")

    view = harness.service.view(OWNER, job.id)

    assert (view.status, view.error) == (JobStatus.FAILED, "node failed")


def test_without_a_run_row_a_young_graph_job_is_running() -> None:
    harness = _harness()
    job = _job(harness, age=STALLED_AFTER - ONE_SECOND)

    view = harness.service.view(OWNER, job.id)

    assert (view.status, view.outputs, view.error) == (JobStatus.RUNNING, None, None)


def test_no_run_row_past_the_stalled_threshold_fails_as_not_confirmed_and_stays_final() -> None:
    harness = _harness()
    job = _job(harness, age=STALLED_AFTER + ONE_SECOND)

    reported = harness.service.view(OWNER, job.id)
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.SUCCEEDED, outputs={"x": 1})
    later = harness.service.view(OWNER, job.id)

    not_confirmed = (JobStatus.FAILED, JobFailure.RUN_NOT_CONFIRMED.message)
    assert (reported.status, reported.error) == not_confirmed
    assert (later.status, later.error, later.outputs) == (*not_confirmed, None)


def test_a_chatflow_answered_without_a_run_carries_its_saved_answer() -> None:
    """An annotation reply or input moderation: message_end recorded success and the message id; no run row."""
    harness = _harness()
    job = _job(harness, AppMode.ADVANCED_CHAT)
    harness.store.record_ids(job.key, JobIds(task_id="task-1", message_id="msg-1", conversation_id="conv-1"))
    harness.store.settle(job.key, JobEnding(status=JobStatus.SUCCEEDED))
    harness.results.messages[("a1", "msg-1")] = MessageResult(
        message_id="msg-1", conversation_id="conv-1", answer="a preset answer", saved=True
    )

    view = harness.service.view(OWNER, job.id)

    assert (view.status, view.error, view.answer, view.conversation_id) == (
        JobStatus.SUCCEEDED,
        None,
        "a preset answer",
        "conv-1",
    )


def _running_for(harness: Harness, job: JobRecord, age: timedelta, *, resumed: timedelta | None = None) -> None:
    """Give the job a run that started age ago and, when resumed is given, last resumed that long ago."""
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.RUNNING, started_at=harness.clock.wall - age)
    if resumed is not None:
        harness.results.resumes[_run_of(job)[1]] = harness.clock.wall - resumed


@pytest.mark.parametrize(
    ("age", "resumed"),
    [(STALLED_AFTER - ONE_SECOND, None), (STALLED_AFTER * 24, STALLED_AFTER - ONE_SECOND)],
    ids=["inside the limit and margin", "resumed inside them"],
)
def test_a_graph_job_is_never_failed_by_the_time_limit_inside_it(age: timedelta, resumed: timedelta | None) -> None:
    harness = _harness()
    job = _job(harness)
    _running_for(harness, job, age, resumed=resumed)

    view = harness.service.view(OWNER, job.id)

    assert view.status is JobStatus.RUNNING


def test_a_graph_job_running_past_the_time_limit_and_margin_fails_once_and_stays_failed() -> None:
    harness = _harness()
    job = _job(harness)
    _running_for(harness, job, STALLED_AFTER + ONE_SECOND)

    stalled = harness.service.view(OWNER, job.id)
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.SUCCEEDED, outputs={"x": 1})
    later = harness.service.view(OWNER, job.id)

    failed = (JobStatus.FAILED, JobFailure.RUN_STALLED.message)
    assert (stalled.status, stalled.error) == failed
    assert (later.status, later.error, later.outputs) == (*failed, None)


def _chatflow_message(*, saved: bool) -> MessageResult:
    return MessageResult(message_id="msg-1", conversation_id="conv-1", answer="the answer", saved=saved)


def test_a_chatflow_is_running_until_core_saved_its_answer_then_final_with_the_ids_of_its_message() -> None:
    """Core finishes the run row before it saves the answer; the frames never named the message here."""
    harness = _harness()
    job = _job(harness, AppMode.ADVANCED_CHAT)
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.SUCCEEDED, outputs={"answer": "the answer"})
    harness.results.run_messages[("a1", _run_of(job)[1])] = _chatflow_message(saved=False)

    saving = harness.service.view(OWNER, job.id)
    harness.results.run_messages[("a1", _run_of(job)[1])] = _chatflow_message(saved=True)
    saved = harness.service.view(OWNER, job.id)

    assert (saving.status, saving.answer) == (JobStatus.RUNNING, None)
    assert (saved.status, saved.answer, saved.message_id, saved.conversation_id) == (
        JobStatus.SUCCEEDED,
        "the answer",
        "msg-1",
        "conv-1",
    )


def test_a_chatflow_whose_answer_core_never_saves_is_final_with_its_runs_outputs_after_the_grace() -> None:
    """Core finishes the run row first; when its worker dies before the answer is saved, the job still ends."""
    harness = _harness()
    job = _job(harness, AppMode.ADVANCED_CHAT)
    finished_at = harness.clock.wall
    harness.results.runs[_run_of(job)] = RunResult(
        status=JobStatus.FAILED, outputs={"partial": 1}, error="node failed", finished_at=finished_at
    )
    message_key = ("a1", _run_of(job)[1])
    harness.results.run_messages[message_key] = _chatflow_message(saved=False)

    harness.clock.wall = finished_at + ANSWER_SAVE_GRACE
    inside = harness.service.view(OWNER, job.id)
    harness.clock.wall = finished_at + ANSWER_SAVE_GRACE + ONE_SECOND
    past = harness.service.view(OWNER, job.id)
    harness.results.run_messages[message_key] = _chatflow_message(saved=True)
    saved_later = harness.service.view(OWNER, job.id)

    assert (inside.status, inside.outputs, inside.error, inside.answer) == (JobStatus.RUNNING, None, None, None)
    assert (past.status, past.outputs, past.error, past.answer) == (
        JobStatus.FAILED,
        {"partial": 1},
        "node failed",
        None,
    )
    assert (past.message_id, past.conversation_id) == ("msg-1", "conv-1")
    assert (saved_later.status, saved_later.answer) == (JobStatus.FAILED, "the answer")
    assert harness.store.get(job.key) == job


@pytest.mark.parametrize(
    ("mode", "run", "expected"),
    [
        (AppMode.WORKFLOW, RunResult(status=JobStatus.RUNNING), ["run"]),
        (AppMode.WORKFLOW, RunResult(status=JobStatus.PAUSED), ["run", "pending_form"]),
        (AppMode.ADVANCED_CHAT, RunResult(status=JobStatus.SUCCEEDED), ["run", "message_of_run"]),
        (AppMode.WORKFLOW, None, ["run"]),
    ],
    ids=["running", "paused", "final chatflow", "no row"],
)
def test_lookups_per_look_for_a_graph_job(mode: AppMode, run: RunResult | None, expected: list[str]) -> None:
    harness = _harness()
    job = _job(harness, mode)
    if run is not None:
        harness.results.runs[_run_of(job)] = run

    harness.service.view(OWNER, job.id)

    assert harness.results.lookups == expected


def test_a_run_old_enough_to_be_stalled_reads_its_pause_row_too() -> None:
    harness = _harness()
    job = _job(harness)
    _running_for(harness, job, STALLED_AFTER * 2, resumed=ONE_SECOND)

    harness.service.view(OWNER, job.id)

    assert harness.results.lookups == ["run", "running_since"]


def test_one_wait_call_reads_a_graph_jobs_record_once_and_then_only_its_run_row() -> None:
    harness = _harness()
    job = _job(harness)
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.RUNNING)
    harness.redis.record_reads = 0

    harness.service.wait(OWNER, job.id, wait_seconds=3)

    assert harness.redis.record_reads == 1
    assert harness.results.lookups == ["run"] * 4


def test_a_paused_job_lives_as_long_as_its_form_may_wait_extended_once_not_on_every_look() -> None:
    harness = _harness()
    job = _job(harness)
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.PAUSED)
    job_key = f"run_job:{job.owner.tenant_id}:{job.id}"
    harness.redis.expires.clear()

    for _ in range(3):
        harness.service.wait(OWNER, job.id, wait_seconds=3)

    life = int(PAUSED_JOB_LIFE.total_seconds())
    assert [expire for expire in harness.redis.expires if expire[0] == job_key] == [(job_key, life)]
    assert harness.results.lookups.count("pending_form") == 12


def test_a_paused_job_with_a_waiting_form_settles_the_wait() -> None:
    harness = _harness()
    job = _job(harness)
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.PAUSED)
    harness.results.forms[("t1", "a1", _run_of(job)[1], AppMode.WORKFLOW)] = human_input_form()

    view = harness.service.wait(OWNER, job.id, wait_seconds=WAIT_MAX_SECONDS)

    assert (view.status, view.form) == (JobStatus.PAUSED, human_input_form())
    assert harness.clock.slept == []


# Stopping


def test_stop_of_a_final_job_sends_nothing() -> None:
    harness = _harness()
    job = _job(harness)
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.SUCCEEDED)

    view = harness.service.stop(OWNER, job.id)

    assert view.status is JobStatus.SUCCEEDED
    assert harness.tasks.workflow_stops == []


def test_a_stop_right_after_the_start_call_reaches_the_run_once_its_row_exists() -> None:
    """Core answers a stop for a run with no row yet with NOT_FOUND; the next look that finds the run sends it."""
    harness = _harness()
    started = _start(harness, lambda _plan: [PING])

    harness.service.stop(OWNER, started.record.id)
    harness.results.runs[_run_of(started.record)] = RunResult(status=JobStatus.RUNNING)
    harness.service.wait(OWNER, started.record.id, wait_seconds=2)

    assert [stop.run_id for stop in harness.tasks.workflow_stops] == [started.record.run_id] * 2


# Waiting


@pytest.mark.parametrize("retry_start", [False, True], ids=["wait", "idempotent-start"])
def test_wait_observes_a_chatflow_reply_saved_without_a_run_row(retry_start: bool) -> None:
    harness = _harness()
    opening = _opening(AppMode.ADVANCED_CHAT, key="annotation")
    launches = Launches()
    pending = _start(harness, launches, opening=opening)
    assert pending.status is JobStatus.RUNNING

    def save_reply_during_sleep(seconds: float) -> None:
        harness.clock.sleep(seconds)
        harness.results.messages.setdefault(
            (OWNER.app_id, "msg-1"),
            MessageResult(message_id="msg-1", conversation_id="conv-1", answer="preset answer", saved=True),
        )
        harness.store.record_ids(pending.record.key, JobIds(message_id="msg-1", conversation_id="conv-1"))
        harness.store.settle(pending.record.key, JobEnding(status=JobStatus.SUCCEEDED))

    service = RunJobService(
        store=harness.store,
        results=harness.results,
        tasks=harness.tasks,
        run_time_limit=RUN_TIME_LIMIT,
        agent_run_time_limit=AGENT_RUN_TIME_LIMIT,
        paused_job_life=PAUSED_JOB_LIFE,
        sleep=save_reply_during_sleep,
        monotonic=harness.clock.monotonic,
        now=harness.clock.utc_now,
    )
    if retry_start:
        view = service.start(opening, launches, wait_seconds=3, after_launch=lambda: None)
    else:
        view = service.wait(OWNER, pending.record.id, wait_seconds=3)

    assert view.record.id == pending.record.id
    assert (view.status, view.answer, view.message_id, view.conversation_id) == (
        JobStatus.SUCCEEDED,
        "preset answer",
        "msg-1",
        "conv-1",
    )
    assert harness.clock.slept == [POLL_INTERVAL_SECONDS]
    assert launches.count == 1


def test_wait_looks_once_a_second_and_gives_up_after_wait_seconds() -> None:
    harness = _harness()
    job = _job(harness)

    view = harness.service.wait(OWNER, job.id, wait_seconds=WAIT_MAX_SECONDS)

    assert view.status is JobStatus.RUNNING
    assert harness.clock.slept == [POLL_INTERVAL_SECONDS] * WAIT_MAX_SECONDS


def test_wait_keeps_looking_at_a_paused_job_without_a_waiting_form() -> None:
    """A paused run without a form is being resumed."""
    harness = _harness()
    job = _job(harness)
    harness.results.runs[_run_of(job)] = RunResult(status=JobStatus.PAUSED)

    view = harness.service.wait(OWNER, job.id, wait_seconds=2)

    assert view.status is JobStatus.PAUSED
    assert harness.clock.slept == [POLL_INTERVAL_SECONDS] * 2


def test_each_mode_runs_as_a_job_of_its_family_and_message_apps_are_not_supported() -> None:
    assert family_of(AppMode.AGENT) is AGENT_JOBS
    for mode in GRAPH_JOBS.modes:
        assert family_of(mode) is GRAPH_JOBS
    for mode in MESSAGE_MODES:
        with pytest.raises(JobNotSupportedError):
            family_of(mode)


# Agent jobs: a worker reads the run


def _agent_job(harness: Harness, *, wait_seconds: int = 0, launches: Launches | None = None) -> JobRecord:
    launches = launches or Launches(make_frames=lambda _plan: ())
    return _start(harness, launches, opening=_opening(AppMode.AGENT), wait_seconds=wait_seconds).record


def _agent_frame(event: StreamEvent, task_id: str, **fields: object) -> str:
    ids = {"task_id": task_id, "message_id": "m1", "conversation_id": "c1"}
    return _data({"event": event.value, **ids, **fields})


def _answering(task_id: str) -> str:
    return _agent_frame(StreamEvent.AGENT_MESSAGE, task_id, id="m1", answer="hel")


def _answered(task_id: str) -> str:
    return _agent_frame(StreamEvent.MESSAGE_END, task_id, id="m1", metadata={})


def _run_to_end(harness: Harness, job: JobRecord, start: Callable[[str], Iterable[str]]) -> None:
    harness.service.run_to_end(job.key, start, describe_error=lambda error: f"told: {error}")


def _save_answer(harness: Harness, answer: str) -> None:
    harness.results.messages[("a1", "m1")] = MessageResult(
        message_id="m1", conversation_id="c1", answer=answer, saved=True
    )


def test_an_agent_job_is_handed_over_with_its_key_and_the_start_call_reads_nothing() -> None:
    harness = _harness()

    def unread(_plan: RunPlan | None) -> Iterator[str]:
        pytest.fail("the start call read the run")
        yield PING

    launches = Launches(make_frames=unread)
    job = _agent_job(harness, launches=launches)

    assert launches.plans == [RunPlan(job=job.key)]
    assert job.task_id is not None
    assert job.run_id is None
    assert harness.service.view(OWNER, job.id).status is JobStatus.RUNNING


def test_a_worker_reads_an_agent_run_past_its_ending_and_the_answer_is_the_saved_message() -> None:
    harness = _harness()
    job = _agent_job(harness)
    read: list[str] = []
    seen: list[JobView] = []

    def frames(task_id: str) -> Iterator[str]:
        read.append(task_id)
        yield PING
        yield _answering(task_id)
        seen.append(harness.service.view(OWNER, job.id))
        _save_answer(harness, "hello")
        yield _answered(task_id)
        read.append("after the ending")

    _run_to_end(harness, job, frames)
    view = harness.service.view(OWNER, job.id)

    assert read == [job.task_id, "after the ending"]
    assert [(early.status, early.conversation_id, early.answer) for early in seen] == [(JobStatus.RUNNING, "c1", None)]
    assert (view.status, view.answer, view.message_id) == (JobStatus.SUCCEEDED, "hello", "m1")


def test_an_agent_run_that_reports_an_error_fails_the_job_with_it() -> None:
    harness = _harness()
    job = _agent_job(harness)

    _run_to_end(
        harness,
        job,
        lambda task_id: [_agent_frame(StreamEvent.ERROR, task_id, code="x", status=400, message="no quota")],
    )

    view = harness.service.view(OWNER, job.id)
    assert (view.status, view.error) == (JobStatus.FAILED, "no quota")


def test_an_agent_run_that_cannot_start_fails_the_job_with_the_described_error() -> None:
    harness = _harness()
    job = _agent_job(harness)

    def refuse(_task_id: str) -> Iterable[str]:
        raise ValueError("no model")

    _run_to_end(harness, job, refuse)

    view = harness.service.view(OWNER, job.id)
    assert (view.status, view.error) == (JobStatus.FAILED, "told: no model")


def test_an_agent_stream_that_ends_or_breaks_without_a_result_fails_the_job() -> None:
    def breaks(task_id: str) -> Iterator[str]:
        yield _answering(task_id)
        raise ConnectionError("lost")

    for start in (breaks, lambda task_id: [_answering(task_id)]):
        harness = _harness()
        job = _agent_job(harness)

        _run_to_end(harness, job, start)

        view = harness.service.view(OWNER, job.id)
        assert (view.status, view.error) == (JobStatus.FAILED, JobFailure.RUN_INTERRUPTED.message)


def test_a_stop_reaches_a_running_agent_by_its_task_id_and_keeps_the_answer_so_far() -> None:
    harness = _harness()
    job = _agent_job(harness)
    asked: list[JobStatus] = []

    def frames(task_id: str) -> Iterator[str]:
        yield _answering(task_id)
        asked.append(harness.service.stop(OWNER, job.id).status)
        _save_answer(harness, "hel")
        yield _answered(task_id)

    _run_to_end(harness, job, frames)

    view = harness.service.view(OWNER, job.id)
    assert asked == [JobStatus.RUNNING]
    assert harness.tasks.task_stops == [job.task_id]
    assert (view.status, view.answer) == (JobStatus.STOPPED, "hel")


def test_an_agent_job_stopped_or_ended_before_its_worker_came_never_starts() -> None:
    def never(_task_id: str) -> Iterable[str]:
        pytest.fail("the run started")

    stopped = _harness()
    job = _agent_job(stopped)
    stopped.service.stop(OWNER, job.id)
    _run_to_end(stopped, job, never)
    assert stopped.service.view(OWNER, job.id).status is JobStatus.STOPPED

    late = _harness()
    job = _agent_job(late)
    late.clock.wall += AGENT_RUN_TIME_LIMIT + RUN_TIME_LIMIT_MARGIN + ONE_SECOND
    assert late.service.view(OWNER, job.id).error == JobFailure.RUN_STALLED.message
    _run_to_end(late, job, never)

    gone = _harness()
    job = _agent_job(gone)
    gone.store.discard(job.key)
    _run_to_end(gone, job, never)


def test_an_agent_job_is_held_to_the_agent_time_limit() -> None:
    harness = _harness()
    job = _agent_job(harness)

    harness.clock.wall += AGENT_RUN_TIME_LIMIT

    assert harness.service.view(OWNER, job.id).status is JobStatus.RUNNING


def test_waiting_for_an_agent_job_sees_the_ending_a_worker_wrote_meanwhile(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _harness()
    job = _agent_job(harness)

    def worker_finishes(_seconds: float) -> None:
        _save_answer(harness, "done")
        harness.store.record_ids(job.key, JobIds(message_id="m1", conversation_id="c1"))
        harness.store.settle(job.key, JobEnding(status=JobStatus.SUCCEEDED))

    monkeypatch.setattr(harness.service, "_sleep", worker_finishes)

    assert harness.service.wait(OWNER, job.id, wait_seconds=1).answer == "done"
