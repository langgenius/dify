"""Stream operations answer their stream, or with ``X-Dify-Stream-Result: job`` their run as a background job."""

from __future__ import annotations

import dataclasses
import json
import logging
import threading
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
from flask import Flask
from flask_restx import Resource
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from werkzeug.test import TestResponse

from configs import dify_config
from constants import HEADER_NAME_IDEMPOTENCY_KEY, HEADER_NAME_JOB_WAIT_SECONDS, HEADER_NAME_STREAM_RESULT
from controllers.openapi import app_run, jobs
from controllers.openapi._catalog import iter_handlers
from controllers.openapi._contract import Kind, endpoint, op_of
from controllers.openapi._errors import OpenApiErrorCode
from controllers.openapi._stream_result import JOB_FIELD_HEADERS, STREAM_HEADERS, StreamResult
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.spec import AdmissionContext, spec_of
from controllers.openapi.workflow_events import OpenApiWorkflowEventsApi
from core.app.entities.task_entities import HumanInputRequiredResponse
from enums import DeploymentEdition
from extensions.ext_application_services import ApplicationServices
from graphon.enums import WorkflowExecutionStatus
from libs import helper
from models import Account, App
from models.enums import CreatorUserRole, WorkflowRunTriggeredFrom
from models.model import AppMode
from models.workflow import WorkflowRun, WorkflowType
from repositories.run_job_store import RedisRunJobStore
from services.enterprise.enterprise_service import EnterpriseService, WebAppSettings
from services.entities.feature_entities import SystemFeatureModel
from services.run_job import (
    READER_THREAD_NAME,
    WAIT_MAX_SECONDS,
    JobRecord,
    JobStatus,
    MessageResult,
    RunJobService,
    RunResult,
)
from services.run_job.reader import logger as reader_logger
from services.run_job.service import CAPACITY_RETRY_AFTER, GRAPH_JOBS
from tests.unit_tests.controllers.openapi.conftest import AdmittedWorld
from tests.unit_tests.services.run_job.fakes import (
    CoreRunStream,
    InMemoryRedis,
    InMemoryRunResults,
    RecordingTaskControl,
    polling_service,
    workflow_finished,
)

FOLLOWED_RUN_ID = str(uuid.uuid4())
TASK_ID = "t1"
MESSAGE_ID = "m1"
CONVERSATION_ID = "c1"
FORM_TOKEN = "ft-1"
MISFIT_TEXT = "does not fit core's model"
EVENTS_ROUTE = "/openapi/v1/apps/{app_id}/runs/{run_id}/events"
WAIT_ROUTE = "/openapi/v1/apps/{app_id}/jobs/{job_id}:wait"
STOP_ROUTE = "/openapi/v1/apps/{app_id}/jobs/{job_id}:stop"
AS_JOB = {HEADER_NAME_STREAM_RESULT: StreamResult.JOB.value, HEADER_NAME_JOB_WAIT_SECONDS: "0"}
WAIT_ONE_SECOND = {HEADER_NAME_STREAM_RESULT: StreamResult.JOB.value, HEADER_NAME_JOB_WAIT_SECONDS: "1"}
AS_JOB_WAITING_THE_MOST = {HEADER_NAME_STREAM_RESULT: StreamResult.JOB.value}
PING = "event: ping\n\n"
# Stream mode never names a run id, so the stand-in's frames use this one.
STREAMED_RUN_ID = "streamed-run"


def _frame(payload: Mapping[str, object]) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _graph_frames(run_id: str) -> list[str]:
    finished = workflow_finished(WorkflowExecutionStatus.SUCCEEDED).model_copy(
        update={"task_id": TASK_ID, "workflow_run_id": run_id}
    )
    return [
        PING,
        _frame({"event": "workflow_started", "task_id": TASK_ID, "workflow_run_id": run_id}),
        _frame(finished.model_dump(mode="json")),
    ]


def _message_frames(_run_id: str) -> list[str]:
    """A message_end without a conversation passes the reply layer untouched, so the stream bytes are the frames."""
    return [
        _frame({"event": "message", "task_id": TASK_ID, "message_id": MESSAGE_ID, "answer": "he"}),
        _frame({"event": "message_end", "task_id": TASK_ID, "message_id": MESSAGE_ID, "id": MESSAGE_ID}),
    ]


def _form_event(run_id: str, form_token: str | None) -> dict[str, object]:
    return {
        "event": "human_input_required",
        "task_id": TASK_ID,
        "workflow_run_id": run_id,
        "data": {
            "form_id": "f1",
            "node_id": "n1",
            "node_title": "Review",
            "form_content": "",
            "inputs": [{"type": "paragraph", "output_variable_name": "comment"}],
            "actions": [{"id": "approve", "title": "Approve"}],
            "form_token": form_token,
            "expiration_time": 4102444800,
        },
    }


type Frames = Callable[[str], list[str]]


@dataclass(frozen=True)
class StreamRoute:
    resource: type[Resource]
    segment: str
    mode: AppMode
    body: dict[str, object]
    frames: Frames

    @property
    def op(self) -> str:
        # The per-mode run resources are created dynamically, so pyrefly only sees `Resource`.
        return op_of(self.resource.post)  # pyrefly: ignore[missing-attribute]


RUN_ROUTES = [
    StreamRoute(app_run.WorkflowRunApi, "workflow", AppMode.WORKFLOW, {}, _graph_frames),
    StreamRoute(app_run.ChatRunApi, "chat", AppMode.CHAT, {"query": "hi"}, _message_frames),
    StreamRoute(app_run.AdvancedChatRunApi, "advanced-chat", AppMode.ADVANCED_CHAT, {"query": "hi"}, _graph_frames),
    StreamRoute(app_run.CompletionRunApi, "completion", AppMode.COMPLETION, {}, _message_frames),
    StreamRoute(app_run.WorkflowDraftRunApi, "draft/workflow", AppMode.WORKFLOW, {}, _graph_frames),
    StreamRoute(
        app_run.AdvancedChatDraftRunApi, "draft/advanced-chat", AppMode.ADVANCED_CHAT, {"query": "hi"}, _graph_frames
    ),
]
GRAPH_ROUTES = [route for route in RUN_ROUTES if route.mode in GRAPH_JOBS.modes]
WORKFLOW_ROUTE, CHAT_ROUTE, CHATFLOW_ROUTE = RUN_ROUTES[0], RUN_ROUTES[1], RUN_ROUTES[2]
DRAFT_WORKFLOW_ROUTE = RUN_ROUTES[4]


@dataclass
class Generator:
    """Stands in for the app generation service: records calls and replays the frames for the run id it was given."""

    frames: Frames = _graph_frames
    hold: threading.Event | None = None
    calls: list[dict[str, object]] = field(default_factory=list)
    on_generate: Callable[[str], None] = lambda _run_id: None
    stream: Callable[[dict[str, object]], Iterable[str]] | None = None

    def generate(self, **kwargs: object) -> Iterable[str]:
        self.calls.append(kwargs)
        run_id = str(kwargs.get("streamed_run_id", STREAMED_RUN_ID))
        self.on_generate(run_id)
        if self.stream is not None:
            return self.stream(kwargs)
        return self._stream(self.frames(run_id))

    def _stream(self, frames: list[str]) -> Iterator[str]:
        for frame in frames:
            if self.hold is not None:
                self.hold.wait(timeout=10)
            yield frame


@dataclass(frozen=True)
class _GenerationServices:
    """What the run routes read from the application services to start a run."""

    app_generation: Generator


@dataclass
class World:
    client: AdmittedWorld
    session: Session
    generator: Generator
    redis: InMemoryRedis
    store: RedisRunJobStore
    results: InMemoryRunResults
    tasks: RecordingTaskControl
    service: RunJobService
    caller_id: str

    def join(self) -> None:
        if self.generator.hold is not None:
            self.generator.hold.set()
        for thread in threading.enumerate():
            if thread.name == READER_THREAD_NAME:
                thread.join(timeout=5)

    def set_mode(self, mode: AppMode) -> None:
        app = self.session.get(App, self.client.app_id)
        assert app is not None
        app.mode = mode
        self.session.commit()

    def run(self, route: StreamRoute, headers: Mapping[str, str] | None = None) -> TestResponse:
        self.set_mode(route.mode)
        self.generator.frames = route.frames
        url = f"/openapi/v1/apps/{self.client.app_id}/{route.segment}:run"
        return self.client.client.post(url, json=route.body, headers={**self.client.headers, **(headers or {})})

    def events(self, run_id: str = FOLLOWED_RUN_ID, headers: Mapping[str, str] | None = None) -> TestResponse:
        url = EVENTS_ROUTE.format(app_id=self.client.app_id, run_id=run_id)
        return self.client.client.get(url, headers={**self.client.headers, **(headers or {})})

    def wait(self, job_id: str, query: str = "wait_seconds=5") -> TestResponse:
        url = WAIT_ROUTE.format(app_id=self.client.app_id, job_id=job_id) + f"?{query}"
        return self.client.client.get(url, headers=self.client.headers)

    def stop(self, job_id: str) -> TestResponse:
        url = STOP_ROUTE.format(app_id=self.client.app_id, job_id=job_id)
        return self.client.client.post(url, headers=self.client.headers)

    def run_result(self, run_id: str, result: RunResult) -> None:
        self.results.runs[(self.client.workspace_id, run_id)] = result

    def add_run(self, status: WorkflowExecutionStatus, *, created_by: str | None = None) -> None:
        """Store the followed run's row for get.run.event's own checks."""
        finished = status in {WorkflowExecutionStatus.SUCCEEDED, WorkflowExecutionStatus.FAILED}
        run = WorkflowRun(
            id=FOLLOWED_RUN_ID,
            app_id=self.client.app_id,
            tenant_id=self.client.workspace_id,
            workflow_id=str(uuid.uuid4()),
            type=WorkflowType.WORKFLOW,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            version="1",
            graph="{}",
            inputs="{}",
            outputs='{"x": 1}',
            status=status,
            elapsed_time=0.1,
            total_tokens=0,
            total_steps=1,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=created_by or self.caller_id,
            finished_at=datetime(2026, 1, 1, tzinfo=UTC) if finished else None,
        )
        run.created_at = datetime(2026, 1, 1, tzinfo=UTC)
        self.session.add(run)
        self.session.commit()

    def jobs(self) -> list[str]:
        return [name for name in self.redis.hashes if name.startswith("run_job:")]


def _world(
    admitted_bearer: AdmittedWorld,
    account_application_services: ApplicationServices,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    *,
    max_background_runs: int = 10,
) -> World:
    redis = InMemoryRedis()
    store = RedisRunJobStore(redis_client=redis, job_ttl_seconds=dify_config.RUN_JOB_TTL_SECONDS)
    results = InMemoryRunResults()
    tasks = RecordingTaskControl()
    service = polling_service(store=store, results=results, tasks=tasks, max_background_runs=max_background_runs)
    services = dataclasses.replace(account_application_services, run_jobs=service)
    monkeypatch.setattr(jobs, "application_services", lambda: services)
    generator = Generator()
    generation = _GenerationServices(app_generation=generator)
    monkeypatch.setattr(app_run, "application_services", lambda: generation)
    caller = sqlite_session.scalars(select(Account).where(Account.email == "caller@example.com")).one()
    return World(admitted_bearer, sqlite_session, generator, redis, store, results, tasks, service, caller.id)


@pytest.fixture
def world(
    admitted_bearer: AdmittedWorld,
    account_application_services: ApplicationServices,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[World]:
    built = _world(admitted_bearer, account_application_services, sqlite_session, monkeypatch)
    yield built
    built.join()


def _record_of(world: World, response: TestResponse) -> JobRecord:
    record = world.store.get(response.get_json()["id"])
    assert record is not None
    return record


# Stream mode


@pytest.mark.parametrize("route", RUN_ROUTES, ids=lambda route: route.segment)
def test_without_the_header_a_run_streams_the_bytes_the_old_builder_sent_and_names_no_run(
    world: World, route: StreamRoute
) -> None:
    response = world.run(route)

    old = helper.compact_generate_response(iter(route.frames(STREAMED_RUN_ID)))
    assert response.status_code == 200
    assert response.mimetype == old.mimetype
    assert response.get_data() == old.get_data()
    assert {name: response.headers[name] for name in STREAM_HEADERS} == dict(STREAM_HEADERS)
    assert len(world.generator.calls) == 1
    assert {"streamed_run_id", "stream_idle_timeout"}.isdisjoint(world.generator.calls[0])


def test_another_header_value_streams(world: World) -> None:
    response = world.run(WORKFLOW_ROUTE, {HEADER_NAME_STREAM_RESULT: "inline"})

    assert response.mimetype == "text/event-stream"


# Starting jobs


@pytest.mark.parametrize("route", RUN_ROUTES, ids=lambda route: route.segment)
def test_with_the_header_a_run_answers_a_job_of_its_own_op(world: World, route: StreamRoute) -> None:
    response = world.run(route, AS_JOB)

    assert response.status_code == 200
    assert response.mimetype == "application/json"
    assert response.get_json()["status"] in {JobStatus.RUNNING, JobStatus.SUCCEEDED}
    assert _record_of(world, response).op == route.op
    assert len(world.generator.calls) == 1
    assert world.generator.calls[0]["streaming"] is True


@pytest.mark.parametrize("route", GRAPH_ROUTES, ids=lambda route: route.segment)
def test_the_run_id_in_the_record_is_the_run_id_core_got_and_its_frames_carry(
    world: World, route: StreamRoute, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger=reader_logger.name):
        response = world.run(route, AS_JOB)

    record = _record_of(world, response)
    sent = world.generator.calls[0]
    assert record.run_id == sent["streamed_run_id"] == response.get_json()["run_id"]
    assert sent["stream_idle_timeout"] == 0
    assert record.task_id == TASK_ID
    assert MISFIT_TEXT not in caplog.text


def test_no_wait_time_means_ten_seconds_and_a_longer_one_is_refused_before_anything_runs(world: World) -> None:
    world.generator.on_generate = lambda run_id: world.run_result(run_id, RunResult(status=JobStatus.SUCCEEDED))
    started = world.run(WORKFLOW_ROUTE, AS_JOB_WAITING_THE_MOST)
    refused = world.run(WORKFLOW_ROUTE, {**AS_JOB, HEADER_NAME_JOB_WAIT_SECONDS: str(WAIT_MAX_SECONDS + 1)})

    assert started.status_code == 200
    assert world.generator.calls[0]["stream_idle_timeout"] == WAIT_MAX_SECONDS
    assert refused.status_code == 422
    assert [detail["loc"] for detail in refused.get_json()["details"]] == [[HEADER_NAME_JOB_WAIT_SECONDS]]
    assert len(world.generator.calls) == 1


def test_a_bad_header_value_answers_422_before_anything_runs(world: World) -> None:
    response = world.run(WORKFLOW_ROUTE, {**AS_JOB, HEADER_NAME_JOB_WAIT_SECONDS: "forever"})

    assert response.status_code == 422
    assert [detail["loc"] for detail in response.get_json()["details"]] == [[HEADER_NAME_JOB_WAIT_SECONDS]]
    assert world.generator.calls == []


def test_a_repeated_key_returns_the_first_job_and_runs_the_handler_once(world: World) -> None:
    keyed = {**AS_JOB, HEADER_NAME_IDEMPOTENCY_KEY: "k1"}

    first = world.run(WORKFLOW_ROUTE, keyed)
    second = world.run(WORKFLOW_ROUTE, keyed)

    assert first.status_code == second.status_code == 200
    assert second.get_json()["id"] == first.get_json()["id"]
    assert len(world.generator.calls) == 1


def test_a_job_audits_the_run_inside_its_launch(world: World, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="controllers.openapi._audit"):
        world.run(WORKFLOW_ROUTE, AS_JOB)

    record = next(r for r in caplog.records if "app.run.openapi" in r.getMessage())
    assert record.app_id == world.client.app_id  # type: ignore[attr-defined]


# Graph jobs


def test_a_run_that_finishes_inside_the_hold_answers_final_in_the_start_call(world: World) -> None:
    world.generator.on_generate = lambda run_id: world.run_result(
        run_id, RunResult(status=JobStatus.SUCCEEDED, outputs={"x": 1})
    )

    body = world.run(WORKFLOW_ROUTE, AS_JOB_WAITING_THE_MOST).get_json()

    assert (body["status"], body["outputs"], body["hints"]) == (JobStatus.SUCCEEDED, {"x": 1}, [])


def test_a_longer_run_answers_running_and_then_final_through_wait_job_from_its_run_row(world: World) -> None:
    world.generator.frames = lambda run_id: _graph_frames(run_id)[:2]
    started = world.run(dataclasses.replace(WORKFLOW_ROUTE, frames=world.generator.frames), AS_JOB)
    run_id = started.get_json()["run_id"]
    world.run_result(run_id, RunResult(status=JobStatus.SUCCEEDED, outputs={"x": 1}))

    body = world.wait(started.get_json()["id"]).get_json()

    assert started.get_json()["status"] == JobStatus.RUNNING
    assert [hint["op"] for hint in started.get_json()["hints"]] == [jobs.WAIT_JOB_OP]
    assert (body["status"], body["outputs"]) == (JobStatus.SUCCEEDED, {"x": 1})


def test_bad_inputs_answer_the_failure_with_cores_reason_in_the_start_call(world: World) -> None:
    """Core's worker reports a run that fails before it is stored only through a synthetic failed frame."""

    def failed(run_id: str) -> list[str]:
        finished = workflow_finished(WorkflowExecutionStatus.FAILED, "topic is required").model_copy(
            update={"task_id": run_id, "workflow_run_id": run_id}
        )
        started = {"event": "workflow_started", "task_id": run_id, "workflow_run_id": run_id}
        return [PING, _frame(started), _frame(finished.model_dump(mode="json"))]

    body = world.run(dataclasses.replace(WORKFLOW_ROUTE, frames=failed), AS_JOB_WAITING_THE_MOST).get_json()

    assert (body["status"], body["error"]) == (JobStatus.FAILED, "topic is required")


def test_after_the_start_call_a_running_graph_job_holds_no_thread_subscription_alive_key_or_app_slot(
    world: World,
) -> None:
    run = CoreRunStream()

    def core_stream(kwargs: dict[str, object]) -> Iterable[str]:
        run_id = str(kwargs["streamed_run_id"])
        started = {"event": "workflow_started", "task_id": TASK_ID, "workflow_run_id": run_id}
        run.subscription.publish(json.dumps(started).encode())
        return run.frames(idle_timeout=float(str(kwargs["stream_idle_timeout"])))

    world.generator.stream = core_stream

    body = world.run(WORKFLOW_ROUTE, WAIT_ONE_SECOND).get_json()

    assert body["status"] == JobStatus.RUNNING
    assert [thread for thread in threading.enumerate() if thread.name == READER_THREAD_NAME] == []
    assert run.subscription.closed
    assert run.slot.held == 0
    assert run.enqueued == 1
    assert not world.store.is_alive(body["id"])


def _chatflow_message(*, saved: bool) -> MessageResult:
    return MessageResult(
        message_id=MESSAGE_ID, conversation_id=CONVERSATION_ID, answer="the answer", error=None, saved=saved
    )


def test_a_chatflow_answer_and_reply_hint_come_from_its_frames(world: World) -> None:
    def frames(run_id: str) -> list[str]:
        end = {"event": "message_end", "task_id": TASK_ID, "id": MESSAGE_ID, "message_id": MESSAGE_ID}
        ids = {"workflow_run_id": run_id, "conversation_id": CONVERSATION_ID}
        return [*_graph_frames(run_id)[:2], _frame({**end, **ids}), _graph_frames(run_id)[2]]

    def finished(run_id: str) -> None:
        world.run_result(run_id, RunResult(status=JobStatus.SUCCEEDED, outputs={"answer": "the answer"}))
        world.results.run_messages[(world.client.app_id, run_id)] = _chatflow_message(saved=True)

    world.generator.on_generate = finished

    body = world.run(dataclasses.replace(CHATFLOW_ROUTE, frames=frames), AS_JOB_WAITING_THE_MOST).get_json()

    assert (body["status"], body["answer"], body["conversation_id"]) == (
        JobStatus.SUCCEEDED,
        "the answer",
        CONVERSATION_ID,
    )
    assert [(hint["op"], hint["input"]["conversation_id"]) for hint in body["hints"]] == [
        (CHATFLOW_ROUTE.op, CONVERSATION_ID)
    ]


def test_a_chatflow_answer_and_reply_hint_come_from_its_message_when_the_frames_named_none(world: World) -> None:
    started = world.run(dataclasses.replace(CHATFLOW_ROUTE, frames=lambda _run_id: [PING]), AS_JOB).get_json()
    run_id = started["run_id"]
    world.run_result(run_id, RunResult(status=JobStatus.SUCCEEDED))
    world.results.run_messages[(world.client.app_id, run_id)] = _chatflow_message(saved=False)

    saving = world.wait(started["id"], "wait_seconds=0").get_json()
    world.results.run_messages[(world.client.app_id, run_id)] = _chatflow_message(saved=True)
    body = world.wait(started["id"]).get_json()

    assert (started["message_id"], started["conversation_id"]) == (None, None)
    assert (saving["status"], saving["answer"]) == (JobStatus.RUNNING, None)
    assert (body["status"], body["answer"], body["message_id"], body["conversation_id"]) == (
        JobStatus.SUCCEEDED,
        "the answer",
        MESSAGE_ID,
        CONVERSATION_ID,
    )
    assert [(hint["op"], hint["input"]["conversation_id"]) for hint in body["hints"]] == [
        (CHATFLOW_ROUTE.op, CONVERSATION_ID)
    ]


def _pause(world: World, run_id: str, form_token: str | None, mode: AppMode = AppMode.WORKFLOW) -> None:
    world.run_result(run_id, RunResult(status=JobStatus.PAUSED))
    form = HumanInputRequiredResponse.model_validate(_form_event(run_id, form_token))
    world.results.forms[(world.client.workspace_id, world.client.app_id, run_id, mode)] = form


def test_a_paused_run_offers_its_form_and_the_wait(world: World) -> None:
    world.generator.on_generate = lambda run_id: _pause(world, run_id, FORM_TOKEN)

    body = world.run(WORKFLOW_ROUTE, AS_JOB_WAITING_THE_MOST).get_json()

    assert (body["status"], body["note"]) == (JobStatus.PAUSED, None)
    assert [hint["input"].get("form_token") for hint in body["hints"]] == [FORM_TOKEN, None]


def test_a_paused_draft_test_says_a_human_must_answer_its_form_in_the_console(world: World) -> None:
    world.generator.on_generate = lambda run_id: _pause(world, run_id, None)

    body = world.run(DRAFT_WORKFLOW_ROUTE, AS_JOB_WAITING_THE_MOST).get_json()

    assert body["status"] == JobStatus.PAUSED
    assert body["note"] == jobs.CONSOLE_FORM_NOTE
    assert [hint["summary"] for hint in body["hints"]] == [jobs.CONSOLE_FORM_WAIT_SUMMARY]


def test_stop_job_right_after_the_start_call_stops_the_run_by_its_run_id(world: World) -> None:
    started = world.run(dataclasses.replace(WORKFLOW_ROUTE, frames=lambda _run_id: [PING]), AS_JOB).get_json()

    stopped = world.stop(started["id"])

    assert stopped.status_code == 200
    assert [stop.run_id for stop in world.tasks.workflow_stops] == [started["run_id"]]


# Following a run with get.run.event, with its default query and its own event source


def test_following_a_finished_run_answers_its_result_at_once(world: World) -> None:
    world.add_run(WorkflowExecutionStatus.SUCCEEDED)
    world.run_result(FOLLOWED_RUN_ID, RunResult(status=JobStatus.SUCCEEDED, outputs={"x": 1}))

    started = world.events(headers=AS_JOB_WAITING_THE_MOST)

    body = started.get_json()
    assert started.status_code == 200
    assert _record_of(world, started).op == op_of(OpenApiWorkflowEventsApi.get)
    assert (body["status"], body["run_id"], body["outputs"], body["hints"]) == (
        JobStatus.SUCCEEDED,
        FOLLOWED_RUN_ID,
        {"x": 1},
        [],
    )


def test_following_a_paused_run_answers_its_form_at_once(world: World) -> None:
    world.add_run(WorkflowExecutionStatus.PAUSED)
    _pause(world, FOLLOWED_RUN_ID, FORM_TOKEN)

    body = world.events(headers=AS_JOB_WAITING_THE_MOST).get_json()

    assert (body["status"], body["run_id"], body["note"]) == (JobStatus.PAUSED, FOLLOWED_RUN_ID, None)
    assert [hint["input"].get("form_token") for hint in body["hints"]] == [FORM_TOKEN, None]


def test_following_a_running_run_answers_running_at_once(world: World) -> None:
    world.add_run(WorkflowExecutionStatus.RUNNING)
    world.run_result(FOLLOWED_RUN_ID, RunResult(status=JobStatus.RUNNING))

    body = world.events(headers=AS_JOB).get_json()

    assert (body["status"], [hint["op"] for hint in body["hints"]]) == (JobStatus.RUNNING, [jobs.WAIT_JOB_OP])


@pytest.mark.parametrize(
    ("setup", "status"),
    [
        (lambda world: world.add_run(WorkflowExecutionStatus.RUNNING, created_by=str(uuid.uuid4())), 404),
        (lambda _world: None, 404),
        (lambda world: world.set_mode(AppMode.CHAT), 422),
    ],
    ids=["another caller's run", "unknown run", "non-graph app"],
)
def test_following_a_run_the_handler_refuses_answers_its_own_error_and_leaves_no_job(
    world: World, setup: Callable[[World], None], status: int
) -> None:
    world.set_mode(AppMode.WORKFLOW)
    setup(world)

    streamed = world.events()
    as_job = world.events(headers=AS_JOB)

    assert streamed.status_code == as_job.status_code == status
    assert as_job.get_json() == streamed.get_json()
    assert world.jobs() == []


# Chat-type jobs


def test_at_the_cap_a_chat_start_answers_429_with_retry_after_and_launches_nothing(
    admitted_bearer: AdmittedWorld,
    account_application_services: ApplicationServices,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = _world(admitted_bearer, account_application_services, sqlite_session, monkeypatch, max_background_runs=1)
    world.generator.hold = threading.Event()
    try:
        held = world.run(CHAT_ROUTE, AS_JOB)
        refused = world.run(CHAT_ROUTE, AS_JOB)
        world.generator.hold.set()
        graph = world.run(WORKFLOW_ROUTE, AS_JOB)
    finally:
        world.join()

    assert held.status_code == 200
    assert refused.status_code == 429
    assert refused.get_json()["code"] == OpenApiErrorCode.JOB_CAPACITY_REACHED
    assert refused.headers["Retry-After"] == str(int(CAPACITY_RETRY_AFTER.total_seconds()))
    assert len(world.generator.calls) == 2
    assert graph.status_code == 200


def test_the_reader_takes_frames_that_carry_hints_without_a_misfit(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    def frames(run_id: str) -> list[str]:
        end = {"event": "message_end", "task_id": TASK_ID, "message_id": MESSAGE_ID, "id": MESSAGE_ID}
        return [_message_frames(run_id)[0], _frame({**end, "conversation_id": CONVERSATION_ID})]

    with caplog.at_level(logging.ERROR, logger=reader_logger.name):
        started = world.run(dataclasses.replace(CHAT_ROUTE, frames=frames), AS_JOB)
        world.join()
        body = world.wait(started.get_json()["id"]).get_json()

    assert body["status"] == JobStatus.SUCCEEDED
    assert body["hints"][0]["op"] == CHAT_ROUTE.op
    assert not [r for r in caplog.records if MISFIT_TEXT in r.getMessage()]


def _private_enterprise_app(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> None:
    """An enterprise app whose web access is private and which this caller may not open as a web app."""
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
    monkeypatch.setattr("controllers.openapi.auth.router.assert_license_valid", lambda: None)
    monkeypatch.setattr(
        "controllers.openapi.auth.requirements.SystemFeatureService.get_public_system_features",
        lambda: SystemFeatureModel(
            agent_tracing_api_collection_enabled=False, deployment_edition=DeploymentEdition.ENTERPRISE
        ),
    )
    monkeypatch.setattr(
        EnterpriseService.WebAppAuth,
        "get_app_access_mode_by_id",
        lambda **_: WebAppSettings(access_mode="private"),
    )
    monkeypatch.setattr(EnterpriseService.WebAppAuth, "is_user_allowed_to_access_webapp", lambda **_: False)


def test_an_editor_starts_and_waits_on_a_draft_test_of_a_private_app(
    world: World, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    _private_enterprise_app(monkeypatch, config_overrides)
    world.generator.on_generate = lambda run_id: world.run_result(run_id, RunResult(status=JobStatus.SUCCEEDED))

    refused = world.run(WORKFLOW_ROUTE, AS_JOB)
    started = world.run(DRAFT_WORKFLOW_ROUTE, AS_JOB)
    waited = world.wait(started.get_json()["id"])

    assert refused.status_code == 403
    assert started.status_code == 200
    assert _record_of(world, started).op == DRAFT_WORKFLOW_ROUTE.op
    assert waited.status_code == 200
    assert waited.get_json()["status"] == JobStatus.SUCCEEDED


# The contract of a stream operation


def test_every_stream_op_is_one_of_the_seven_these_tests_cover(openapi_app: Flask) -> None:
    streams = {
        spec.catalog.op
        for _, _, handler in iter_handlers(openapi_app)
        if (spec := spec_of(handler)) is not None and spec.catalog.kind is Kind.SSE
    }

    assert streams == {route.op for route in RUN_ROUTES} | {op_of(OpenApiWorkflowEventsApi.get)}


def test_the_job_fields_are_the_headers_they_arrive_in() -> None:
    assert JOB_FIELD_HEADERS == {
        "wait_seconds": HEADER_NAME_JOB_WAIT_SECONDS,
        "idempotency_key": HEADER_NAME_IDEMPOTENCY_KEY,
    }


class _WithWaitSeconds(BaseModel):
    wait_seconds: int = Field(default=1)


def _stream_handler(self: Resource, ctx: Context, app_id: str) -> Iterable[str]:  # noqa: ARG001
    return iter(())


def _no_app_handler(self: Resource, ctx: Context) -> Iterable[str]:  # noqa: ARG001
    return iter(())


@dataclass(frozen=True)
class Refused:
    handler: Callable[..., Iterable[str]]
    reason: str
    context: AdmissionContext | None = "orm"
    query: type[BaseModel] | None = None
    body: type[BaseModel] | None = None


@pytest.mark.parametrize(
    "case",
    [
        Refused(_stream_handler, "'orm' context", context="workspace"),
        Refused(_stream_handler, "'orm' context", context=None),
        Refused(_no_app_handler, "'app_id'"),
        Refused(_stream_handler, "job start field names", body=_WithWaitSeconds),
        Refused(_stream_handler, "job start field names", query=_WithWaitSeconds),
    ],
    ids=["workspace context", "no context", "no app", "body field", "query field"],
)
def test_a_stream_op_that_cannot_run_as_a_job_fails_at_import(case: Refused) -> None:
    declare = endpoint(
        op="test.stream", kind=Kind.SSE, summary="A stream", context=case.context, query=case.query, body=case.body
    )
    with pytest.raises(TypeError, match=case.reason):
        declare(case.handler)
