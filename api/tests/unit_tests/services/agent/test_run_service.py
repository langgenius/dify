"""AgentRunService: what is refused before a run is accepted, what a worker is handed, and what it does with it."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.agent_app.errors import AgentAppGeneratorError, AgentAppNotPublishedError
from core.app.entities.app_invoke_entities import InvokeFrom
from enums.creator import CreatorUserRole
from models.account import Account, TenantAccountJoin, TenantAccountRole
from models.agent import AgentConfigDraftType, AgentConfigRevision, AgentConfigRevisionOperation, AgentSource
from models.model import App, AppMode
from repositories.run_job_store import RedisRunJobStore
from services.agent.console_runtime import AgentConsoleConversationMissingError, AgentConsolePreviewDisabledError
from services.agent.run_service import AgentRunJob, AgentRunService
from services.errors.conversation import ConversationNotExistsError
from services.run_job import JobKey, JobOwner, JobRecord, JobStatus
from tests.helpers.unit.agent_model_factories import (
    make_test_agent,
    make_test_agent_account,
    make_test_agent_app,
    make_test_agent_snapshot,
)
from tests.helpers.unit.model_factories import make_tenant
from tests.unit_tests.services.run_job.fakes import (
    InMemoryRedis,
    InMemoryRunResults,
    RecordingTaskControl,
    polling_service,
)

JOB = JobKey(tenant_id="tenant-1", job_id="job-1")
END = 'data: {"event": "message_end", "task_id": "task-1", "message_id": "m1", "conversation_id": "c1", "id": "m1"}\n\n'


@dataclass
class Engine:
    """Stands in for the generation service and the console's preview; records what each was asked."""

    runs: list[dict[str, object]] = field(default_factory=list)
    opened: list[dict[str, object]] = field(default_factory=list)
    refuse_run: Exception | None = None
    refuse_open: Exception | None = None

    def generate(self, *, app_model: App, user: object, session: Session, **asked: object) -> Iterable[str]:
        if self.refuse_run is not None:
            raise self.refuse_run
        assert isinstance(user, Account)
        self.runs.append({"app": app_model.id, "user": user.id, "workspace": user.current_tenant_id, **asked})
        return self._frames(session, in_worker=asked["agent_task_id"] is not None)

    def _frames(self, session: Session, *, in_worker: bool) -> Iterator[str]:
        assert not (in_worker and session.in_transaction())
        yield END

    def open(self, session: Session, *, app_model: App, **asked: object) -> str:
        assert session.get(App, app_model.id) is not None
        if self.refuse_open is not None:
            raise self.refuse_open
        self.opened.append({"app": app_model.id, **asked})
        return "preview-1"


@dataclass
class World:
    session: Session
    app: App
    account: Account
    engine: Engine
    store: RedisRunJobStore
    service: AgentRunService
    queued: list[str]

    def start(
        self, *, job: JobKey | None = JOB, invoke_from: InvokeFrom = InvokeFrom.OPENAPI, **args: object
    ) -> list[str]:
        frames = self.service.start(
            self.session,
            app=self.app,
            caller=self.account,
            args={"query": "hi", "inputs": {}, **args},
            invoke_from=invoke_from,
            job=job,
        )
        return list(frames)

    def record(self) -> JobRecord:
        record = self.store.get(JOB)
        assert record is not None
        return record


@pytest.fixture
def world(sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]) -> World:
    """A published standalone Agent, an editor of its workspace, and a stored job."""
    app = make_test_agent_app(mode=AppMode.AGENT)
    agent = make_test_agent(source=AgentSource.AGENT_APP, app_id=app.id)
    snapshot = make_test_agent_snapshot(agent_id=agent.id)
    agent.active_config_snapshot_id = snapshot.id
    published = AgentConfigRevision(
        tenant_id=app.tenant_id,
        agent_id=agent.id,
        current_snapshot_id=snapshot.id,
        revision=1,
        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
        created_by="account-1",
    )
    account = make_test_agent_account()
    tenant = make_tenant(tenant_id=app.tenant_id)
    member = TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.EDITOR)
    sqlite_session.add_all([app, agent, snapshot, published, account, tenant, member])
    sqlite_session.commit()

    store = RedisRunJobStore(redis_client=InMemoryRedis(), job_ttl_seconds=60)
    store.create(
        JobRecord(
            id=JOB.job_id,
            owner=JobOwner(
                tenant_id=JOB.tenant_id, app_id=app.id, caller_role=CreatorUserRole.ACCOUNT, caller_id=account.id
            ),
            mode=AppMode.AGENT,
            op="run.sample",
            started_at=datetime(2026, 12, 21),
            task_id="task-1",
        )
    )
    engine = Engine()
    queued: list[str] = []
    service = AgentRunService(
        session_factory=sqlite_session_factory,
        generate=engine.generate,
        open_debug_conversation=engine.open,
        jobs=polling_service(store=store, results=InMemoryRunResults(), tasks=RecordingTaskControl()),
        enqueue=queued.append,
    )
    return World(sqlite_session, app, account, engine, store, service, queued)


@pytest.mark.parametrize(
    ("invoke_from", "conversation"), [(InvokeFrom.OPENAPI, {}), (InvokeFrom.DEBUGGER, {"conversation_id": "preview-1"})]
)
def test_a_job_hands_the_run_to_a_worker_which_runs_it_as_the_same_caller(
    world: World, invoke_from: InvokeFrom, conversation: dict[str, str]
) -> None:
    assert world.start(invoke_from=invoke_from) == []
    assert world.engine.runs == []

    world.service.run_in_worker(world.queued[0])

    assert world.engine.runs == [
        {
            "app": world.app.id,
            "user": world.account.id,
            "workspace": world.app.tenant_id,
            "args": {"query": "hi", "inputs": {}, **conversation},
            "invoke_from": invoke_from,
            "streaming": True,
            "agent_task_id": "task-1",
        }
    ]
    assert world.record().status is JobStatus.SUCCEEDED


def test_without_a_job_the_run_streams_in_the_request(world: World) -> None:
    assert world.start(job=None) == [END]
    assert world.queued == []


def test_a_draft_run_opens_the_callers_own_preview(world: World) -> None:
    world.start(invoke_from=InvokeFrom.DEBUGGER, conversation_id="preview-1")

    assert world.engine.opened == [
        {
            "app": world.app.id,
            "account_id": world.account.id,
            "draft_type": AgentConfigDraftType.DRAFT,
            "conversation_id": "preview-1",
        }
    ]


@pytest.mark.parametrize("refusal", [AgentConsolePreviewDisabledError(), AgentConsoleConversationMissingError()])
def test_a_draft_run_the_console_refuses_is_refused_before_it_is_queued(world: World, refusal: Exception) -> None:
    world.engine.refuse_open = refusal

    with pytest.raises(type(refusal)):
        world.start(invoke_from=InvokeFrom.DEBUGGER)

    assert world.queued == []


def test_an_unpublished_agent_and_an_unknown_conversation_are_refused_before_the_run_is_queued(world: World) -> None:
    with pytest.raises(ConversationNotExistsError):
        world.start(conversation_id="somebody-elses")

    unpublished = make_test_agent_app(app_id="app-2", mode=AppMode.AGENT)
    draft_only = make_test_agent(agent_id="agent-2", source=AgentSource.AGENT_APP, app_id="app-2", name="Draft only")
    world.session.add_all([unpublished, draft_only])
    world.session.commit()
    world.app = unpublished
    with pytest.raises(AgentAppNotPublishedError):
        world.start()

    assert world.queued == []


def test_a_run_that_cannot_start_in_the_worker_tells_the_reason_through_the_job(world: World) -> None:
    world.start()
    world.engine.refuse_run = AgentAppGeneratorError("the Agent has no model")

    world.service.run_in_worker(world.queued[0])

    assert (world.record().status, world.record().error) == (JobStatus.FAILED, "the Agent has no model")


def test_a_caller_who_left_the_workspace_meanwhile_starts_nothing(world: World) -> None:
    world.start()
    request = AgentRunJob.model_validate_json(world.queued[0])
    stranger = request.model_copy(update={"caller_id": "someone-else"})

    world.service.run_in_worker(stranger.model_dump_json())

    assert world.engine.runs == []
    assert world.record().status is JobStatus.FAILED
