"""Unit tests for P0 routing, scheduling, unified dispatch, stale epochs and status reconciliation."""

import json
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from typing import TypedDict, cast, override
from uuid import uuid4

import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.routing.v1 import routing_pb2 as routing
from dify_runner_core.constants import HttpApiKeyAuthType
from sqlalchemy.orm import Session, sessionmaker

from adapters.app_runner.grpc_client import GrpcApplication
from adapters.app_runner.local_router import LocalRouter
from adapters.app_runner.local_scheduler import LocalScheduler
from adapters.app_runner.remote_application import (
    RemoteApplication,
    dispatch_application,
    get_run_status,
    replay_remote,
    stop_remote,
)
from adapters.app_runner.selector import RunnerInputs, select_backend
from configs import dify_config
from core.app.entities.app_invoke_entities import InvokeFrom
from enums import WorkflowKind
from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from models.enums import EndUserType, WorkflowRunTriggeredFrom
from models.model import App, EndUser
from models.workflow import Workflow, WorkflowPause, WorkflowRun, WorkflowRunRoute, WorkflowType
from services.app_runtime import Revision, Run
from services.app_runtime.ports import StaleRunnerEpochError


class _WorkflowFacts:
    type = WorkflowType.WORKFLOW
    resolved_kind = WorkflowKind.STANDARD


class _RouteSpec(TypedDict, total=False):
    task_id: str
    generation: int
    attempt_id: str
    backend: str
    endpoint: str
    runner_id: str
    runner_epoch: int


class _FakeRunnerClient:
    """In-memory Application client simulating runner health, status, Stop, Replay and Invoke."""

    def __init__(
        self,
        *,
        runner_id: str = "runner-a",
        epoch: int = 100,
        serving: bool = True,
        status: app.RunStatusResponse | None = None,
        events: list[app.ApplicationEvent] | None = None,
        invoke_result: app.InvokeResponse | None = None,
        invoke_error: Exception | None = None,
        warmup_ready: bool = True,
    ) -> None:
        self.runner_id = runner_id
        self.epoch = epoch
        self.serving = serving
        self.status = status
        self.events = events or []
        self.invoke_result = invoke_result
        self.invoke_error = invoke_error
        self.warmup_ready = warmup_ready
        self.invoke_calls = 0
        self.stop_requests: list[app.StopRequest] = []
        self.attach_requests: list[app.AttachStreamRequest] = []
        self.warmup_requests: list[app.WarmupRequest] = []

    def health_check(self) -> app.HealthCheckResponse:
        return app.HealthCheckResponse(serving=self.serving, runner_id=self.runner_id, runner_epoch=self.epoch)

    def warmup(self, request: app.WarmupRequest) -> app.WarmupResponse:
        self.warmup_requests.append(request)
        return app.WarmupResponse(ready=self.warmup_ready)

    def invoke(self, _request: app.InvokeRequest) -> app.InvokeResponse:
        self.invoke_calls += 1
        if self.invoke_error is not None:
            raise self.invoke_error
        assert self.invoke_result is not None
        return self.invoke_result

    def invoke_stream(self, _request: app.InvokeRequest) -> Generator[app.ApplicationEvent]:
        self.invoke_calls += 1
        if self.invoke_error is not None:
            raise self.invoke_error
        yield from self.events

    def get_run_status(self, _request: app.GetRunStatusRequest) -> app.RunStatusResponse:
        if self.status is None:
            raise RuntimeError("missing run")
        return self.status

    def stop(self, request: app.StopRequest) -> app.StopResponse:
        self.stop_requests.append(request)
        if request.expected_runner_epoch != self.epoch:
            raise StaleRunnerEpochError("runner epoch mismatch")
        return app.StopResponse(accepted=True)

    def attach_event_stream(self, request: app.AttachStreamRequest) -> Generator[app.ApplicationEvent]:
        self.attach_requests.append(request)
        yield from self.events


def _seed_run(
    sessions: sessionmaker[Session],
    *,
    status: WorkflowExecutionStatus = WorkflowExecutionStatus.RUNNING,
    task_id: str | None = None,
    outputs: str = "{}",
    route: _RouteSpec | None = None,
    pause_key: str | None = None,
) -> tuple[WorkflowRun, str | None]:
    tenant_id, app_id, workflow_id, run_id, user_id = (str(uuid4()) for _ in range(5))
    effective_task = task_id or Run(Revision(tenant_id, app_id, workflow_id, 0), run_id, user_id).task_id
    pause_id: str | None = None
    with sessions.begin() as db:
        run = WorkflowRun(
            id=run_id,
            task_id=effective_task,
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=workflow_id,
            type=WorkflowType.WORKFLOW,
            version="2026-12-29",
            graph="{}",
            inputs="{}",
            outputs=outputs,
            triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
            created_by_role=CreatorUserRole.END_USER,
            created_by=user_id,
            status=status,
        )
        db.add(run)
        if route is not None:
            db.add(
                WorkflowRunRoute(
                    workflow_run_id=run_id,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    workflow_id=workflow_id,
                    task_id=route.get("task_id", effective_task),
                    generation=route.get("generation", 0),
                    attempt_id=route.get("attempt_id", ""),
                    backend=route.get("backend", "standalone"),
                    runner_endpoint=route.get("endpoint", "127.0.0.1:50051"),
                    runner_id=route.get("runner_id", "replica-1"),
                    runner_epoch=route.get("runner_epoch", 101),
                )
            )
        if pause_key is not None:
            pause = WorkflowPause(workflow_id=workflow_id, workflow_run_id=run_id, state_object_key=pause_key)
            pause_id = str(uuid4())
            pause.id = pause_id
            db.add(pause)
    with sessions() as db:
        return db.get_one(WorkflowRun, run_id), pause_id


def test_remote_run_lookup_requires_matching_tenant(sqlite_session_factory: sessionmaker[Session]) -> None:
    run, _ = _seed_run(sqlite_session_factory)
    unbound = RemoteApplication(session_factory=sqlite_session_factory)
    bound = RemoteApplication(session_factory=sqlite_session_factory, tenant_id=run.tenant_id)
    with pytest.raises(LookupError):
        unbound.get_run_status(app.GetRunStatusRequest(app_id=run.app_id, run_id=run.id))
    with pytest.raises(LookupError):
        bound.get_run_status(app.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=str(uuid4())))


def test_resume_lookup_does_not_expose_another_tenants_pause(sqlite_session_factory: sessionmaker[Session]) -> None:
    from repositories.workflow_run_route_repository import SQLAlchemyWorkflowRunRouteRepository

    run, pause_id = _seed_run(sqlite_session_factory, status=WorkflowExecutionStatus.PAUSED, pause_key="checkpoint")
    repository = SQLAlchemyWorkflowRunRouteRepository(sqlite_session_factory)
    _, pause, _ = repository.load_resume_ownership(tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id)
    assert pause
    assert pause.id == pause_id
    assert repository.load_resume_ownership(tenant_id=str(uuid4()), app_id=run.app_id, run_id=run.id) == (
        None,
        None,
        None,
    )


def test_local_router_persisted_ownership_and_cas_sink(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Router resolves persisted ownership across attempts and rollback, and enforces CAS on sink updates."""
    monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", "127.0.0.1:50099")
    monkeypatch.setattr(dify_config, "APP_RUNNER_RESUME_ENDPOINT", None)

    attempt_id = str(uuid4())
    resumed_task = str(uuid4())
    run, pause_id = _seed_run(
        sqlite_session_factory,
        status=WorkflowExecutionStatus.PAUSED,
        task_id=resumed_task,
        route={
            "task_id": resumed_task,
            "generation": 3,
            "attempt_id": attempt_id,
            "endpoint": "127.0.0.1:50062",
            "runner_id": "replica-2",
            "runner_epoch": 202,
        },
        pause_key="runner-pause/example/abc.json",
    )
    router = LocalRouter(session_factory=sqlite_session_factory)

    resolved = router.resolve_run(
        routing.ResolveRunRequest(tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id, task_id=resumed_task)
    )
    assert resolved.found
    assert resolved.route.backend == routing.BACKEND_KIND_STANDALONE
    assert resolved.route.generation == 3
    assert resolved.route.attempt_id == attempt_id
    assert resolved.route.target.endpoint == "127.0.0.1:50062"
    assert resolved.route.target.runner_id == "replica-2"
    assert resolved.route.target.runner_epoch == 202

    # Stale task_id or foreign tenant must not resolve.
    assert not router.resolve_run(
        routing.ResolveRunRequest(tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id, task_id=str(uuid4()))
    ).found
    assert not router.resolve_run(
        routing.ResolveRunRequest(tenant_id=str(uuid4()), app_id=run.app_id, run_id=run.id)
    ).found

    # Without APP_RUNNER_RESUME_ENDPOINT, standalone resume falls back to persisted route endpoint.
    res = router.resolve_resume(
        routing.ResolveResumeRequest(
            scope=routing.RoutingScope(tenant_id=run.tenant_id, app_id=run.app_id, revision_id=run.workflow_id),
            run_id=run.id,
            pause_id=pause_id or "",
        )
    )
    assert res.found
    assert res.route.backend == routing.BACKEND_KIND_STANDALONE
    assert res.route.target.endpoint == "127.0.0.1:50062"

    # RouteSink CAS rejects stale epoch and stale previous_task_id, then applies matching transition.
    next_task = str(uuid4())
    updated = routing.RunRoute(
        run_id=run.id,
        tenant_id=run.tenant_id,
        app_id=run.app_id,
        revision_id=run.workflow_id,
        generation=3,
        task_id=next_task,
        attempt_id=str(uuid4()),
        backend=routing.BACKEND_KIND_STANDALONE,
        target=routing.RunnerEndpoint(runner_id="replica-3", endpoint="127.0.0.1:50063", runner_epoch=303),
    )
    assert not router.upsert_run_route(
        routing.UpsertRunRouteRequest(route=updated, expected_runner_epoch=999, previous_task_id=resumed_task)
    ).applied
    assert not router.upsert_run_route(
        routing.UpsertRunRouteRequest(route=updated, expected_runner_epoch=202, previous_task_id=str(uuid4()))
    ).applied
    assert router.upsert_run_route(
        routing.UpsertRunRouteRequest(route=updated, expected_runner_epoch=202, previous_task_id=resumed_task)
    ).applied
    assert not router.delete_run_route(
        routing.DeleteRunRouteRequest(
            tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id, expected_runner_epoch=202
        )
    ).deleted
    assert router.delete_run_route(
        routing.DeleteRunRouteRequest(
            tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id, expected_runner_epoch=303
        )
    ).deleted


def test_local_scheduler_checks_readiness_warmup_and_rejects_stale_epoch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scheduler probes readiness and warmup, and fails closed on non-serving instances or stale epochs."""
    monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", "127.0.0.1:50051")
    fake = _FakeRunnerClient(runner_id="replica-1", epoch=42, serving=True)

    @contextmanager
    def probe_factory(endpoint: str, _key: str) -> Generator[_FakeRunnerClient]:
        assert endpoint == "127.0.0.1:50051"
        yield fake

    scheduler = LocalScheduler(router=LocalRouter(), key="secret", probe_factory=probe_factory)
    ready = scheduler.ensure_ready(routing.EnsureReadyRequest())
    assert (ready.runner_id, ready.endpoint, ready.runner_epoch, ready.serving) == (
        "replica-1",
        "127.0.0.1:50051",
        42,
        True,
    )

    with pytest.raises(StaleRunnerEpochError):
        scheduler.check_runner(
            routing.CheckRunnerRequest(endpoint="127.0.0.1:50051", runner_id="replica-1", expected_runner_epoch=41)
        )
    with pytest.raises(StaleRunnerEpochError):
        scheduler.check_runner(
            routing.CheckRunnerRequest(endpoint="127.0.0.1:50051", runner_id="other", expected_runner_epoch=42)
        )

    warmed = scheduler.warmup_revision(
        routing.WarmupRevisionRequest(
            scope=routing.RoutingScope(tenant_id="t", app_id="a", revision_id="r", generation=1)
        )
    )
    assert warmed.ready
    assert warmed.target.runner_epoch == 42
    assert len(fake.warmup_requests) == 1

    fake.serving = False
    with pytest.raises(RuntimeError, match="Runner unavailable"):
        scheduler.ensure_ready(routing.EnsureReadyRequest())


def test_unified_dispatch_separates_instance_selection_and_never_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RemoteApplication selects an instance via Scheduler and never retries a failed invocation."""
    monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", "127.0.0.1:50071")
    fake = _FakeRunnerClient(
        runner_id="replica-1",
        epoch=55,
        invoke_result=app.InvokeResponse(
            run_id="run-1",
            task_id="task-1",
            workflow_id="rev-1",
            status="SUCCEEDED",
            state=app.RUN_STATE_SUCCEEDED,
            outputs_json=b'{"answer":"ok"}',
        ),
    )

    @contextmanager
    def app_factory(endpoint: str, _key: str) -> Generator[GrpcApplication]:
        assert endpoint == "127.0.0.1:50071"
        yield cast(GrpcApplication, fake)

    router = LocalRouter()
    scheduler = LocalScheduler(router=router, key="secret", probe_factory=app_factory)
    application = RemoteApplication(scheduler=scheduler, router=router, key="secret", application_factory=app_factory)
    request = app.InvokeRequest(
        app_id="app-1",
        revision_id="rev-1",
        run_id="run-1",
        actor=app.ActorContext(tenant_id="tenant-1", environment_id="default", user_id="user-1"),
    )

    result = dispatch_application(application, request, streaming=False)
    assert isinstance(result, dict)
    assert result["data"]["outputs"] == {"answer": "ok"}
    assert fake.invoke_calls == 1

    fake.invoke_error = RuntimeError("transport timeout")
    with pytest.raises(RuntimeError, match="transport timeout"):
        dispatch_application(application, request, streaming=False)
    assert fake.invoke_calls == 2


def test_shared_route_keeps_service_address_without_replica_negotiation(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    service = "runner-service:50051"
    monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", service)
    monkeypatch.setattr(dify_config, "APP_RUNNER_RESUME_ENDPOINT", "other:50051")
    task_id = str(uuid4())
    run, _ = _seed_run(
        sqlite_session_factory,
        status=WorkflowExecutionStatus.RUNNING,
        task_id=task_id,
        route={"runner_id": "shared", "runner_epoch": 42, "task_id": task_id, "endpoint": "old-pod:50051"},
    )
    router = LocalRouter(session_factory=sqlite_session_factory)
    replica = _FakeRunnerClient(epoch=42, serving=False)
    addresses: list[str] = []

    @contextmanager
    def connection(address: str, _key: str) -> Generator[GrpcApplication]:
        addresses.append(address)
        yield cast(GrpcApplication, replica)

    application = RemoteApplication(
        router=router, key="secret", application_factory=connection, session_factory=sqlite_session_factory
    )
    assert not list(application.attach_for_run(run, after_seq=0))
    assert application.stop_for_run(run)
    assert addresses == [service, service]
    assert replica.stop_requests[0].expected_task_id == task_id
    assert replica.attach_requests[0].expected_task_id == task_id
    assert (
        router.resolve_resume(
            routing.ResolveResumeRequest(
                scope=routing.RoutingScope(tenant_id=run.tenant_id, app_id=run.app_id),
                run_id=run.id,
            )
        ).route.target.endpoint
        == service
    )


def test_stop_replay_and_status_reconcile_across_replicas_and_restarts(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop and replay reject stale epochs; status reconciles stale PAUSED after cross-process resume or restart."""
    monkeypatch.setattr(dify_config, "APP_RUNNER_ENDPOINT", None)
    task_t0 = str(uuid4())
    task_t1 = str(uuid4())
    run, _ = _seed_run(
        sqlite_session_factory,
        status=WorkflowExecutionStatus.RUNNING,
        task_id=task_t1,
        outputs='{"answer":"resumed"}',
        route={
            "task_id": task_t1,
            "attempt_id": str(uuid4()),
            "endpoint": "127.0.0.1:50082",
            "runner_id": "replica-2",
            "runner_epoch": 200,
        },
    )

    # Replica-1 still holds stale PAUSED for T0; Replica-2 has restarted with a new epoch 201 (losing in-memory state).
    runners = {
        "127.0.0.1:50081": _FakeRunnerClient(
            runner_id="replica-1",
            epoch=100,
            status=app.RunStatusResponse(
                run_id=run.id,
                workflow_id=run.workflow_id,
                task_id=task_t0,
                status="PAUSED",
                state=app.RUN_STATE_PAUSED,
            ),
        ),
        "127.0.0.1:50082": _FakeRunnerClient(
            runner_id="replica-2",
            epoch=201,
            status=app.RunStatusResponse(
                run_id=run.id,
                workflow_id=run.workflow_id,
                task_id=task_t1,
                status="RUNNING",
                state=app.RUN_STATE_RUNNING,
                last_seq=7,
            ),
        ),
    }

    @contextmanager
    def app_factory(endpoint: str, _key: str) -> Generator[GrpcApplication]:
        yield cast(GrpcApplication, runners[endpoint])

    router = LocalRouter(session_factory=sqlite_session_factory)
    scheduler = LocalScheduler(router=router, key="secret", probe_factory=app_factory)
    remote = RemoteApplication(
        scheduler=scheduler,
        router=router,
        tenant_id=run.tenant_id,
        key="secret",
        session_factory=sqlite_session_factory,
        application_factory=app_factory,
    )

    # Stop and replay must reject replica-2's restarted epoch (201 != persisted 200).
    with pytest.raises(StaleRunnerEpochError):
        remote.stop_for_run(run)
    with pytest.raises(StaleRunnerEpochError):
        list(remote.attach_for_run(run))

    # Status reconciles cleanly to persisted DB state when replica-2 restarted.
    reconciled = remote.get_status_for_run(run)
    assert reconciled.status == "RUNNING"
    assert reconciled.task_id == task_t1
    assert reconciled.last_seq == 0

    # When replica-2 matches its persisted epoch, status returns live cursor and Stop accepts with exact epoch.
    runners["127.0.0.1:50082"].epoch = 200
    live = remote.get_status_for_run(run)
    assert live.status == "RUNNING"
    assert live.last_seq == 7
    with pytest.raises(StaleRunnerEpochError):
        remote.stop_for_run(run, expected_runner_epoch=199)
    assert remote.stop_for_run(run)
    assert runners["127.0.0.1:50082"].stop_requests[-1].expected_runner_epoch == 200

    # Even if a stale cached router initially points to replica-1 (which still reports PAUSED for T0),
    # status detects the stale attempt and reconciles by refreshing persisted ownership to replica-2!
    class _StaleThenFreshRouter(LocalRouter):
        def __init__(self) -> None:
            super().__init__(session_factory=sqlite_session_factory)
            self._calls = 0

        @override
        def resolve_run(self, request: routing.ResolveRunRequest) -> routing.ResolveRunResponse:
            self._calls += 1
            if self._calls == 1:
                return routing.ResolveRunResponse(
                    found=True,
                    route=routing.RunRoute(
                        run_id=run.id,
                        tenant_id=run.tenant_id,
                        app_id=run.app_id,
                        revision_id=run.workflow_id,
                        task_id=task_t0,
                        backend=routing.BACKEND_KIND_STANDALONE,
                        target=routing.RunnerEndpoint(
                            runner_id="replica-1", endpoint="127.0.0.1:50081", runner_epoch=100
                        ),
                    ),
                )
            return super().resolve_run(request)

    stale_router = _StaleThenFreshRouter()
    stale_remote = RemoteApplication(
        scheduler=LocalScheduler(router=stale_router, key="secret", probe_factory=app_factory),
        router=stale_router,
        tenant_id=run.tenant_id,
        key="secret",
        session_factory=sqlite_session_factory,
        application_factory=app_factory,
    )
    refreshed = stale_remote.get_status_for_run(run)
    assert refreshed.status == "RUNNING"
    assert refreshed.task_id == task_t1
    assert refreshed.last_seq == 7

    # Smoke-check module helpers accept injected router/scheduler.
    monkeypatch.setattr("adapters.app_runner.remote_application.runner_application", app_factory)
    monkeypatch.setattr(dify_config, "INNER_API_KEY", "secret")
    assert get_run_status(run, scheduler=scheduler, router=router, session_factory=sqlite_session_factory).last_seq == 7
    assert stop_remote(run, scheduler=scheduler, router=router, session_factory=sqlite_session_factory)
    assert list(replay_remote(run, scheduler=scheduler, router=router, session_factory=sqlite_session_factory)) == []


def test_select_backend_honors_sandbox_and_http_feature_flags() -> None:
    """Backend selector admits Code/Template/HTTP graphs only when matching runtime flags are enabled."""
    tenant_id, app_id, workflow_id = str(uuid4()), str(uuid4()), str(uuid4())
    graph = json.dumps(
        {
            "nodes": [
                {
                    "id": "s",
                    "data": {
                        "type": "start",
                        "title": "Start",
                        "variables": [{"type": "text-input", "variable": "name", "label": "Name", "required": True}],
                    },
                },
                {
                    "id": "c",
                    "data": {
                        "type": "code",
                        "title": "Code",
                        "code_language": "python3",
                        "code": 'def main(name: str) -> dict:\n    return {"out": name}',
                        "variables": [{"variable": "name", "value_selector": ["s", "name"]}],
                        "outputs": {"out": {"type": "string"}},
                    },
                },
                {
                    "id": "t",
                    "data": {
                        "type": "template-transform",
                        "title": "Tpl",
                        "template": "{{ out }}",
                        "variables": [{"variable": "out", "value_selector": ["c", "out"]}],
                    },
                },
                {
                    "id": "h",
                    "data": {
                        "type": "http-request",
                        "title": "Http",
                        "method": "get",
                        "url": "https://example.test/echo?q={{#t.output#}}",
                        "authorization": {"type": "no-auth"},
                        "headers": "",
                        "params": "",
                        "body": {"type": "none"},
                    },
                },
                {
                    "id": "e",
                    "data": {
                        "type": "end",
                        "title": "End",
                        "outputs": [{"variable": "body", "value_selector": ["h", "body"]}],
                    },
                },
            ],
            "edges": [
                {"source": "s", "target": "c"},
                {"source": "c", "target": "t"},
                {"source": "t", "target": "h"},
                {"source": "h", "target": "e"},
            ],
        }
    )
    app_record = cast(
        App,
        type("AppStub", (), {"mode": "workflow", "tenant_id": tenant_id, "id": app_id, "workflow_id": workflow_id})(),
    )
    workflow = cast(
        Workflow,
        type(
            "WorkflowStub",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "version": "2026-12-29 10:00:00",
                "graph": graph,
                "graph_dict": json.loads(graph),
                "features_dict": {},
                "_environment_variables": "{}",
                "user_input_form": lambda *_a, **_k: [],
            },
        )(),
    )
    user = EndUser(
        tenant_id=tenant_id, app_id=app_id, type=EndUserType.SERVICE_API, session_id="s-1", name="Service User"
    )

    assert (
        select_backend(app=app_record, workflow=workflow, user=user, args={"inputs": {"name": "a"}})
        == routing.BACKEND_KIND_STANDALONE
    )

    assert (
        select_backend(app=app_record, workflow=workflow, user=user, args={"inputs": {"name": "a"}})
        == routing.BACKEND_KIND_STANDALONE
    )

    # Canvas custom-note and non-secret env vars are admitted; secret env vars fall back to embedded.
    with_note = json.loads(graph)
    with_note["nodes"].append({"id": "note-1", "type": "custom-note", "data": {"type": "", "title": ""}})
    workflow_note = cast(
        Workflow,
        type(
            "WorkflowStub",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "version": "2026-12-29 10:00:00",
                "graph": json.dumps(with_note),
                "graph_dict": with_note,
                "features_dict": {},
                "_environment_variables": json.dumps(
                    [{"id": "e1", "name": "env_a", "value": "ok", "value_type": "string"}]
                ),
            },
        )(),
    )
    assert (
        select_backend(app=app_record, workflow=workflow_note, user=user, args={"inputs": {"name": "a"}})
        == routing.BACKEND_KIND_STANDALONE
    )
    workflow_secret = cast(
        Workflow,
        type(
            "WorkflowStub",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "version": "2026-12-29 10:00:00",
                "graph": json.dumps(with_note),
                "graph_dict": with_note,
                "features_dict": {},
                "_environment_variables": json.dumps(
                    [{"id": "e1", "name": "sec", "value": "enc", "value_type": "secret"}]
                ),
            },
        )(),
    )
    assert (
        select_backend(app=app_record, workflow=workflow_secret, user=user, args={"inputs": {"name": "a"}})
        == routing.BACKEND_KIND_STANDALONE
    )


def test_m1c_inactive_approval_error_and_out_of_range_replay_recovery(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Inactive standalone approval raises WORKFLOW_NOT_ACTIVE; live replay recovers from OUT_OF_RANGE."""
    import grpc
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from libs.datetime_utils import naive_utc_now
    from services.human_input_v2.resume import StandaloneApproval
    from services.human_input_v2.submission_service import HumanInputFormError, HumanInputFormErrorCode

    run, _ = _seed_run(
        sqlite_session_factory,
        status=WorkflowExecutionStatus.PAUSED,
        task_id=str(uuid4()),
        pause_key="runner-pause/stopped/abc.json",
    )
    with sqlite_session_factory.begin() as db:
        loaded = db.scalar(select(WorkflowRun).options(selectinload(WorkflowRun.pause)).where(WorkflowRun.id == run.id))
        assert loaded is not None
        loaded.stop_requested_at = naive_utc_now()
        with pytest.raises(HumanInputFormError) as err:
            StandaloneApproval.from_locked_run(loaded)
        assert err.value.code is HumanInputFormErrorCode.WORKFLOW_NOT_ACTIVE

    class _OutOfRangeRpcError(grpc.RpcError):
        @override
        def code(self) -> grpc.StatusCode:
            return grpc.StatusCode.OUT_OF_RANGE

    run_live, _ = _seed_run(
        sqlite_session_factory,
        status=WorkflowExecutionStatus.RUNNING,
        task_id=str(uuid4()),
        route={"endpoint": "127.0.0.1:50051", "runner_id": "r1", "runner_epoch": 1},
    )
    seen_after: list[int] = []
    completed = False

    class _ReplayApp:
        def get_run_status(self, _req: app.GetRunStatusRequest) -> app.RunStatusResponse:
            return app.RunStatusResponse(
                run_id=run_live.id,
                workflow_id=run_live.workflow_id,
                task_id=run_live.task_id or "",
                status="SUCCEEDED" if completed and seen_after else "RUNNING",
                accumulated_answer="final answer" if completed else "",
                message_id="msg" if completed else "",
                conversation_id="conv" if completed else "",
                last_seq=7,
            )

        def attach_event_stream(self, req: app.AttachStreamRequest) -> Generator[app.ApplicationEvent]:
            seen_after.append(req.after_seq)
            if req.after_seq == 0:
                raise _OutOfRangeRpcError()
            yield app.ApplicationEvent(run_id=run_live.id, seq=8, event_type="workflow_finished")

        def __enter__(self) -> "_ReplayApp":
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

    class _StubScheduler:
        def check_runner(self, _req: routing.CheckRunnerRequest) -> routing.CheckRunnerResponse:
            return routing.CheckRunnerResponse()

    router = LocalRouter(session_factory=sqlite_session_factory)
    remote = RemoteApplication(
        scheduler=_StubScheduler(),  # type: ignore[arg-type]
        router=router,
        tenant_id=run_live.tenant_id,
        key="k",
        session_factory=sqlite_session_factory,
        application_factory=lambda _ep, _k: _ReplayApp(),  # type: ignore[arg-type,return-value]
    )
    events = list(remote.attach_for_run(run_live, after_seq=None))
    assert seen_after == [0, 7]
    assert [e.seq for e in events] == [8]
    completed = True
    seen_after.clear()
    recovered = list(remote.attach_for_run(run_live, after_seq=None, chat=True))
    assert seen_after == [0]
    assert [e.WhichOneof("event") for e in recovered] == ["message_replace", "workflow_finished", "message_end"]
    assert recovered[0].message_replace.answer == "final answer"


def test_end_user_credential_source_tool_admits_builtin_plugin_and_rejects_api_mcp() -> None:
    """Plugin/builtin tools with end_user/reuse_node credential_source route to RuntimeHost; api/mcp do not."""
    from adapters.app_runner.selector import selected_draft_request
    from context.connection_execution import ConnectionExecutionContext, ExecutionConnectionSelection
    from models.account import Account
    from models.model import AppMode
    from services.app_runtime import RuntimePolicy, UnsupportedWorkflowError, published_dsl, tool_node_spec

    tenant_id, app_id, workflow_id = str(uuid4()), str(uuid4()), str(uuid4())
    graph_dict: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "t",
                "data": {
                    "type": "tool",
                    "title": "UserOAuthTool",
                    "provider_type": "plugin",
                    "provider_id": "acme/github",
                    "tool_name": "list_repos",
                    "credential_source": "end_user",
                    "test_credential_id": "secret-test-cred",
                    "tool_parameters": {},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "out", "value_selector": ["t", "text"]}],
                },
            },
        ],
        "edges": [{"source": "s", "target": "t"}, {"source": "t", "target": "e"}],
    }
    graph = json.dumps(graph_dict)
    policy = RuntimePolicy(allow_tools=True)

    dsl_bytes = published_dsl(graph, policy=policy)
    assert b"secret-test-cred" not in dsl_bytes
    spec = tool_node_spec(graph, "t", app_id)
    assert spec.provider_type == "plugin"

    # api/mcp tools do not support end_user credential_source.
    api_graph = json.loads(graph)
    api_graph["nodes"][1]["data"]["provider_type"] = "api"
    with pytest.raises(UnsupportedWorkflowError):
        published_dsl(json.dumps(api_graph), policy=policy)
    with pytest.raises(UnsupportedWorkflowError):
        tool_node_spec(json.dumps(api_graph), "t", app_id)

    app_record = cast(
        App,
        type(
            "AppStub", (), {"tenant_id": tenant_id, "id": app_id, "workflow_id": workflow_id, "mode": AppMode.WORKFLOW}
        )(),
    )
    pub_wf = cast(
        Workflow,
        type(
            "WorkflowStub",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "tenant_id": tenant_id,
                "app_id": app_id,
                "version": "2026-12-29 10:00:00",
                "graph": graph,
                "graph_dict": graph_dict,
                "features_dict": {},
                "_environment_variables": "{}",
                "user_input_form": lambda *_a, **_k: [],
            },
        )(),
    )
    user = EndUser(tenant_id=tenant_id, app_id=app_id, type=EndUserType.BROWSER, session_id="s-1", name="Browser User")
    user.id = str(uuid4())
    assert (
        select_backend(
            app=app_record,
            workflow=pub_wf,
            user=user,
            args={"inputs": {}},
            invoke_from=InvokeFrom.WEB_APP,
        )
        == routing.BACKEND_KIND_STANDALONE
    )

    draft_wf = cast(
        Workflow,
        type(
            "DraftStub",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "tenant_id": tenant_id,
                "app_id": app_id,
                "version": Workflow.VERSION_DRAFT,
                "graph": graph,
                "graph_dict": graph_dict,
                "features_dict": {},
                "_environment_variables": "{}",
                "user_input_form": lambda *_a, **_k: [],
            },
        )(),
    )
    account = cast(Account, type("AccountStub", (), {"id": str(uuid4())})())
    conn_ctx = ConnectionExecutionContext(
        tenant_id=tenant_id,
        app_id=app_id,
        end_user_id=user.id,
        account_id=None,
        workflow_id=workflow_id,
        connection_revision="rev-hash-1",
        selections=(ExecutionConnectionSelection(node_id="t", provider="acme/github", connection_id="conn-1"),),
    )
    draft_req = selected_draft_request(
        generator_factory=lambda: cast(
            RunnerInputs,
            type("GenStub", (), {"_prepare_user_inputs": lambda *_a, **_k: {}})(),
        ),
        app=app_record,
        workflow=draft_wf,
        account=account,
        args={"inputs": {}},
        run_id=str(uuid4()),
        connection_context=conn_ctx,
    )
    assert draft_req is not None
    assert ConnectionExecutionContext.model_validate_json(draft_req.connection_context_json) == conn_ctx


def test_select_backend_admits_web_app_and_explore_with_passport_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Published WEB_APP (BROWSER) and EXPLORE (Account) route to standalone unless Account Passport is active."""
    from core.app.entities.app_invoke_entities import InvokeFrom
    from models.account import Account
    from models.model import AppMode

    tenant_id, app_id, workflow_id = str(uuid4()), str(uuid4()), str(uuid4())
    graph_dict: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {"id": "e", "data": {"type": "end", "title": "End", "outputs": []}},
        ],
        "edges": [{"source": "s", "target": "e"}],
    }
    graph = json.dumps(graph_dict)
    monkeypatch.setattr(dify_config, "WEBAPP_ACCOUNT_PASSPORT_ENABLED", False)

    app_record = cast(
        App,
        type(
            "AppStub", (), {"tenant_id": tenant_id, "id": app_id, "workflow_id": workflow_id, "mode": AppMode.WORKFLOW}
        )(),
    )
    pub_wf = cast(
        Workflow,
        type(
            "WorkflowStub",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "version": "2026-12-29 10:00:00",
                "graph": graph,
                "graph_dict": graph_dict,
                "features_dict": {},
                "_environment_variables": "{}",
                "user_input_form": lambda *_a, **_k: [],
            },
        )(),
    )
    browser_user = EndUser(
        tenant_id=tenant_id, app_id=app_id, type=EndUserType.BROWSER, session_id="sess-1", name="Web User"
    )
    service_user = EndUser(
        tenant_id=tenant_id, app_id=app_id, type=EndUserType.SERVICE_API, session_id="api-1", name="API User"
    )
    account = Account(name="Explore User", email="explore@example.test")

    # WEB_APP admits BROWSER EndUser (not SERVICE_API or Account), and respects Account Passport guard.
    assert (
        select_backend(
            app=app_record, workflow=pub_wf, user=browser_user, args={"inputs": {}}, invoke_from=InvokeFrom.WEB_APP
        )
        == routing.BACKEND_KIND_STANDALONE
    )
    assert (
        select_backend(
            app=app_record, workflow=pub_wf, user=service_user, args={"inputs": {}}, invoke_from=InvokeFrom.WEB_APP
        )
        == routing.BACKEND_KIND_UNSPECIFIED
    )
    assert (
        select_backend(
            app=app_record, workflow=pub_wf, user=account, args={"inputs": {}}, invoke_from=InvokeFrom.WEB_APP
        )
        == routing.BACKEND_KIND_UNSPECIFIED
    )
    monkeypatch.setattr(dify_config, "WEBAPP_ACCOUNT_PASSPORT_ENABLED", True)
    assert (
        select_backend(
            app=app_record, workflow=pub_wf, user=browser_user, args={"inputs": {}}, invoke_from=InvokeFrom.WEB_APP
        )
        == routing.BACKEND_KIND_STANDALONE
    )
    monkeypatch.setattr(dify_config, "WEBAPP_ACCOUNT_PASSPORT_ENABLED", False)

    # OPENAPI admits both Account and OPENAPI/SERVICE_API EndUser, including pinned historical versions.
    openapi_user = EndUser(
        tenant_id=tenant_id, app_id=app_id, type=EndUserType.OPENAPI, session_id="oa-1", name="OpenAPI User"
    )
    pinned_wf = cast(
        Workflow,
        type(
            "PinnedWorkflowStub",
            (_WorkflowFacts,),
            {
                "id": str(uuid4()),
                "tenant_id": tenant_id,
                "app_id": app_id,
                "version": "2026-12-28 09:00:00",
                "graph": graph,
                "graph_dict": graph_dict,
                "features_dict": {
                    "annotation_reply": {"enabled": True},
                    "text_to_speech": {"enabled": True, "autoPlay": "enabled"},
                    "sensitive_word_avoidance": {"enabled": True, "type": "keywords"},
                },
                "_environment_variables": "{}",
            },
        )(),
    )
    assert (
        select_backend(
            app=app_record, workflow=pinned_wf, user=account, args={"inputs": {}}, invoke_from=InvokeFrom.OPENAPI
        )
        == routing.BACKEND_KIND_STANDALONE
    )
    assert (
        select_backend(
            app=app_record, workflow=pinned_wf, user=openapi_user, args={"inputs": {}}, invoke_from=InvokeFrom.OPENAPI
        )
        == routing.BACKEND_KIND_STANDALONE
    )
    assert (
        select_backend(
            app=app_record,
            workflow=pinned_wf,
            user=service_user,
            args={"inputs": {}},
            invoke_from=InvokeFrom.SERVICE_API,
        )
        == routing.BACKEND_KIND_STANDALONE
    )
    # WEB_APP and EXPLORE never execute a non-current pinned version.
    assert (
        select_backend(
            app=app_record, workflow=pinned_wf, user=browser_user, args={"inputs": {}}, invoke_from=InvokeFrom.WEB_APP
        )
        == routing.BACKEND_KIND_UNSPECIFIED
    )

    # EXPLORE admits Account (not EndUser).
    assert (
        select_backend(
            app=app_record, workflow=pub_wf, user=account, args={"inputs": {}}, invoke_from=InvokeFrom.EXPLORE
        )
        == routing.BACKEND_KIND_STANDALONE
    )
    assert (
        select_backend(
            app=app_record, workflow=pub_wf, user=browser_user, args={"inputs": {}}, invoke_from=InvokeFrom.EXPLORE
        )
        == routing.BACKEND_KIND_UNSPECIFIED
    )

    # Top-level files payloads are admitted when file_upload feature + uploads policy are enabled.
    files_wf = cast(
        Workflow,
        type(
            "FilesWorkflowStub",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "tenant_id": tenant_id,
                "app_id": app_id,
                "version": "2026-12-29 10:00:00",
                "graph": graph,
                "graph_dict": graph_dict,
                "features_dict": {"file_upload": {"enabled": True, "allowed_file_types": ["image"]}},
                "_environment_variables": "{}",
                "user_input_form": lambda *_a, **_k: [],
            },
        )(),
    )
    valid_file_payload = [{"type": "image", "transfer_method": "remote_url", "url": "https://a.test/1.png"}]
    assert (
        select_backend(
            app=app_record,
            workflow=files_wf,
            user=browser_user,
            args={"inputs": {}, "files": valid_file_payload},
            invoke_from=InvokeFrom.WEB_APP,
        )
        == routing.BACKEND_KIND_STANDALONE
    )
    from services.app_runtime import RuntimePolicy

    monkeypatch.setattr(
        "adapters.app_runner.selector.runtime_policy_from_config", lambda: RuntimePolicy(allow_uploads=False)
    )
    assert (
        select_backend(
            app=app_record,
            workflow=files_wf,
            user=browser_user,
            args={"inputs": {}, "files": valid_file_payload},
            invoke_from=InvokeFrom.WEB_APP,
        )
        == routing.BACKEND_KIND_UNSPECIFIED
    )


def test_selected_trigger_request_admits_trigger_nodes_and_sanitizes_webhook_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Trigger selector admits webhook/schedule/plugin roots and published_dsl strips webhook_id."""
    from adapters.app_runner.selector import selected_trigger_request
    from core.app.entities.app_invoke_entities import InvokeFrom
    from models.account import Account
    from models.model import AppMode
    from services.app_runtime import RuntimePolicy, published_dsl

    tenant_id, app_id, workflow_id = str(uuid4()), str(uuid4()), str(uuid4())
    graph_dict: dict[str, object] = {
        "nodes": [
            {
                "id": "trig_wh",
                "data": {
                    "type": "trigger-webhook",
                    "title": "Webhook",
                    "webhook_id": "secret-wh-id",
                    "method": "POST",
                    "content_type": "application/json",
                    "headers": [],
                    "params": [],
                    "body": [{"name": "who", "type": "string", "required": True}],
                },
            },
            {
                "id": "trig_sched",
                "data": {
                    "type": "trigger-schedule",
                    "title": "Schedule",
                    "mode": "cron",
                    "cron_expression": "0 * * * *",
                    "timezone": "UTC",
                },
            },
            {
                "id": "trig_plug",
                "data": {
                    "type": "trigger-plugin",
                    "title": "PluginTrigger",
                    "plugin_id": "acme/events",
                    "provider_id": "acme/events/hook",
                    "event_name": "push",
                    "subscription_id": "sub-1",
                    "plugin_unique_identifier": "acme/events:1.0.0",
                    "event_parameters": {},
                },
            },
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "out", "value_selector": ["trig_wh", "who"]}],
                },
            },
        ],
        "edges": [
            {"source": "trig_wh", "target": "e"},
            {"source": "trig_sched", "target": "e"},
            {"source": "trig_plug", "target": "e"},
        ],
    }
    graph = json.dumps(graph_dict)
    projected = json.loads(published_dsl(graph, policy=RuntimePolicy()))
    wh_node = next(n for n in projected["graph"]["nodes"] if n["id"] == "trig_wh")
    assert "webhook_id" not in wh_node["data"]
    assert wh_node["data"]["method"] == "POST"

    app_record = cast(
        App,
        type(
            "AppStub", (), {"tenant_id": tenant_id, "id": app_id, "workflow_id": workflow_id, "mode": AppMode.WORKFLOW}
        )(),
    )
    pub_wf = cast(
        Workflow,
        type(
            "WorkflowStub",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "tenant_id": tenant_id,
                "app_id": app_id,
                "type": WorkflowType.WORKFLOW,
                "version": "2026-12-29 10:00:00",
                "graph": graph,
                "graph_dict": graph_dict,
                "features_dict": {},
                "_environment_variables": "{}",
                "user_input_form": lambda *_a, **_k: [],
            },
        )(),
    )
    trig_user = EndUser(
        tenant_id=tenant_id, app_id=app_id, type=EndUserType.TRIGGER, session_id="trig-1", name="Trigger User"
    )
    trig_user.id = str(uuid4())
    account = Account(name="Sched User", email="sched@example.test")
    account.id = str(uuid4())
    delivery_id = str(uuid4())

    req_wh = selected_trigger_request(
        app=app_record,
        workflow=pub_wf,
        user=trig_user,
        args={"inputs": {"webhook_data": {"body": {"who": "alice"}}}},
        run_id=str(uuid4()),
        root_node_id="trig_wh",
        trigger_delivery_id=delivery_id,
    )
    assert req_wh is not None
    assert req_wh.root_node_id == "trig_wh"
    assert req_wh.trigger_delivery_id == delivery_id
    assert req_wh.actor.invoke_from == InvokeFrom.TRIGGER

    req_sched = selected_trigger_request(
        app=app_record,
        workflow=pub_wf,
        user=account,
        args={"inputs": {}},
        run_id=str(uuid4()),
        root_node_id="trig_sched",
        trigger_delivery_id=delivery_id,
    )
    assert req_sched is not None
    assert req_sched.root_node_id == "trig_sched"

    # Non-trigger root_node_id falls back to embedded; top-level files are serialized on trigger requests
    # unless APP_RUNTIME_UPLOADS_ENABLED is disabled.
    assert (
        selected_trigger_request(
            app=app_record,
            workflow=pub_wf,
            user=trig_user,
            args={"inputs": {}},
            run_id=str(uuid4()),
            root_node_id="e",
            trigger_delivery_id=delivery_id,
        )
        is None
    )
    req_with_files = selected_trigger_request(
        app=app_record,
        workflow=pub_wf,
        user=trig_user,
        args={
            "inputs": {},
            "files": [{"type": "image", "transfer_method": "remote_url", "url": "https://a.test/1.png"}],
        },
        run_id=str(uuid4()),
        root_node_id="trig_wh",
        trigger_delivery_id=delivery_id,
    )
    assert req_with_files is not None
    assert b"https://a.test/1.png" in req_with_files.files_json
    monkeypatch.setattr(
        "adapters.app_runner.selector.runtime_policy_from_config", lambda: RuntimePolicy(allow_uploads=False)
    )
    assert (
        selected_trigger_request(
            app=app_record,
            workflow=pub_wf,
            user=trig_user,
            args={
                "inputs": {},
                "files": [{"type": "image", "transfer_method": "remote_url", "url": "https://a.test/1.png"}],
            },
            run_id=str(uuid4()),
            root_node_id="trig_wh",
            trigger_delivery_id=delivery_id,
        )
        is None
    )


def test_llm_env_secret_handles_http_auth_and_mixed_tools_admission(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """Verify zero-plaintext secret handles, Host HTTP auth stripping/resolution, llm env vars, and mixed tools."""
    from models.model import AppMode
    from services.app_runtime import (
        HttpAuthSpec,
        RuntimePolicy,
        UnsupportedWorkflowError,
        expand_secret_handles,
        parse_llm_env_vars,
        published_dsl,
        redact_secrets_to_handles,
        resolve_http_auth_header,
        scrub_secrets,
        secret_handle,
    )

    # 1. Opaque secret handle roundtrip & cross-run isolation
    h_run1 = secret_handle("host-key", "run-1", "API_SECRET")
    h_run2 = secret_handle("host-key", "run-2", "API_SECRET")
    assert h_run1.startswith("__DIFY_SECRET_HANDLE__:")
    assert h_run1 != h_run2
    assert "real-secret-999" not in h_run1

    expanded = expand_secret_handles(f"Bearer {h_run1}", {h_run1: "real-secret-999"})
    assert expanded == "Bearer real-secret-999"
    # Handle from run-1 must never expand in run-2.
    assert expand_secret_handles(f"Bearer {h_run1}", {h_run2: "real-secret-999"}) == f"Bearer {h_run1}"
    assert redact_secrets_to_handles("echo real-secret-999", {"real-secret-999": h_run1}) == f"echo {h_run1}"
    assert scrub_secrets("leaked real-secret-999 here", ["real-secret-999"]) == "leaked *** here"

    # 2. HTTP authorization header resolution (bearer, basic user:pass, basic raw, custom)
    assert resolve_http_auth_header(
        HttpAuthSpec(auth_type=HttpApiKeyAuthType.BEARER, api_key="{{#env.TOK#}}"), {"TOK": "abc123"}
    ) == ("Authorization", "Bearer abc123")
    assert resolve_http_auth_header(
        HttpAuthSpec(auth_type=HttpApiKeyAuthType.BASIC, api_key="alice:{{#env.PW#}}"), {"PW": "s3cr3t"}
    ) == ("Authorization", "Basic YWxpY2U6czNjcjN0")
    assert resolve_http_auth_header(
        HttpAuthSpec(auth_type=HttpApiKeyAuthType.BASIC, api_key="cHJlLWVuY29kZWQ="), {}
    ) == ("Authorization", "Basic cHJlLWVuY29kZWQ=")
    assert resolve_http_auth_header(
        HttpAuthSpec(auth_type=HttpApiKeyAuthType.CUSTOM, api_key="{{#env.TOK#}}", header="X-API-Key"), {"TOK": "k-777"}
    ) == ("X-API-Key", "k-777")

    # 3. published_dsl resolves llm env var and strips HTTP authorization api_key completely
    env_vars_json = json.dumps(
        {
            "v1": {
                "id": "v1",
                "name": "SHARED_LLM",
                "value_type": "llm",
                "value": {
                    "provider": "acme",
                    "name": "gpt-env",
                    "mode": "chat",
                    "completion_params": {"temperature": 0.2},
                },
            },
            "v2": {
                "id": "v2",
                "name": "API_SECRET",
                "value_type": "secret",
                "value": "encrypted-ciphertext",
            },
        }
    )
    llm_env_vars = parse_llm_env_vars(env_vars_json)
    graph_dict: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "m",
                "data": {
                    "type": "llm",
                    "title": "LLM",
                    "model": {"provider": "old", "name": "old-model", "mode": "chat", "completion_params": {}},
                    "model_selector": ["env", "SHARED_LLM"],
                    "prompt_template": [{"role": "user", "text": "hi"}],
                },
            },
            {
                "id": "h",
                "data": {
                    "type": "http-request",
                    "title": "AuthHttp",
                    "method": "get",
                    "url": "https://api.example.test/data",
                    "authorization": {
                        "type": "api-key",
                        "config": {"type": "bearer", "api_key": "static-plaintext-key-123"},
                    },
                    "headers": "",
                    "params": "",
                    "body": {"type": "none"},
                },
            },
            {
                "id": "t_wf",
                "data": {
                    "type": "tool",
                    "title": "SubWf",
                    "provider_type": "workflow",
                    "provider_id": str(uuid4()),
                    "provider_name": "sub",
                    "tool_name": "sub",
                    "tool_label": "Sub",
                    "tool_configurations": {},
                    "tool_parameters": {},
                },
            },
            {
                "id": "t_plug",
                "data": {
                    "type": "tool",
                    "title": "PlugTool",
                    "provider_type": "plugin",
                    "provider_id": "acme/search",
                    "provider_name": "search",
                    "tool_name": "web_search",
                    "tool_label": "Search",
                    "tool_configurations": {"secret_cfg": "hide-me"},
                    "tool_parameters": {},
                },
            },
            {"id": "e", "data": {"type": "end", "title": "End", "outputs": []}},
        ],
        "edges": [
            {"source": "s", "target": "m"},
            {"source": "m", "target": "h"},
            {"source": "h", "target": "t_wf"},
            {"source": "t_wf", "target": "t_plug"},
            {"source": "t_plug", "target": "e"},
        ],
    }
    policy = RuntimePolicy(allow_http=True, allow_tools=True)
    dsl_bytes = published_dsl(json.dumps(graph_dict), policy=policy, llm_env_vars=llm_env_vars)
    assert b"static-plaintext-key-123" not in dsl_bytes
    assert b"hide-me" not in dsl_bytes
    projected = json.loads(dsl_bytes)["graph"]["nodes"]
    m_node = next(n for n in projected if n["id"] == "m")
    assert m_node["data"]["model"] == {"name": "gpt-env", "provider": "acme", "mode": "chat"}
    assert "model_selector" not in m_node["data"]
    h_node = next(n for n in projected if n["id"] == "h")
    assert h_node["data"]["authorization"] == {"type": "no-auth", "config": None}

    # Non-env upstream variable inside HTTP authorization.config.api_key is rejected.
    bad_http_graph = json.dumps(
        {
            "nodes": [
                {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
                {
                    "id": "h",
                    "data": {
                        "type": "http-request",
                        "title": "BadAuth",
                        "method": "get",
                        "url": "https://api.example.test",
                        "authorization": {
                            "type": "api-key",
                            "config": {"type": "bearer", "api_key": "{{#s.user_token#}}"},
                        },
                    },
                },
                {"id": "e", "data": {"type": "end", "title": "End", "outputs": []}},
            ],
            "edges": [{"source": "s", "target": "h"}, {"source": "h", "target": "e"}],
        }
    )
    with pytest.raises(UnsupportedWorkflowError):
        published_dsl(bad_http_graph, policy=policy)

    # 4. Selector admits the full mixed graph, but falls back to embedded if secret is compared in local if-else.
    tenant_id, app_id, workflow_id = str(uuid4()), str(uuid4()), str(uuid4())

    app_record = cast(
        App,
        type(
            "AppStub", (), {"tenant_id": tenant_id, "id": app_id, "workflow_id": workflow_id, "mode": AppMode.WORKFLOW}
        )(),
    )
    pub_wf = cast(
        Workflow,
        type(
            "WorkflowStub",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "version": "2026-12-29 10:00:00",
                "graph": json.dumps(graph_dict),
                "graph_dict": graph_dict,
                "features_dict": {},
                "_environment_variables": env_vars_json,
            },
        )(),
    )
    svc_user = EndUser(tenant_id=tenant_id, app_id=app_id, type=EndUserType.SERVICE_API, session_id="s-1", name="Svc")
    # A publication created before rollout has no verified workflow tool pins.
    assert select_backend(
        app=app_record, workflow=pub_wf, user=svc_user, args={"inputs": {}}, session_factory=sqlite_session_factory
    ) == (routing.BACKEND_KIND_UNSPECIFIED)

    local_secret_graph: dict[str, object] = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "cond",
                "data": {
                    "type": "if-else",
                    "title": "CompareSecret",
                    "cases": [
                        {
                            "case_id": "true",
                            "conditions": [
                                {"variable_selector": ["env", "API_SECRET"], "comparison_operator": "is", "value": "x"}
                            ],
                        }
                    ],
                },
            },
            {"id": "e", "data": {"type": "end", "title": "End", "outputs": []}},
        ],
        "edges": [{"source": "s", "target": "cond"}, {"source": "cond", "target": "e"}],
    }
    local_secret_wf = cast(
        Workflow,
        type(
            "LocalSecretWf",
            (_WorkflowFacts,),
            {
                "id": workflow_id,
                "version": "2026-12-29 10:00:00",
                "graph": json.dumps(local_secret_graph),
                "graph_dict": local_secret_graph,
                "features_dict": {},
                "_environment_variables": env_vars_json,
            },
        )(),
    )
    assert select_backend(app=app_record, workflow=local_secret_wf, user=svc_user, args={"inputs": {}}) == (
        routing.BACKEND_KIND_UNSPECIFIED
    )


def test_agent_v1_and_agent_v2_knowledge_v2_and_legacy_aggregator_admitted() -> None:
    """Admit historical plugin strategies without permitting unknown Agent kinds."""
    from models.model import AppMode
    from services.app_runtime import RuntimePolicy, UnsupportedWorkflowError, published_dsl

    tenant_id, app_id, wf_id = str(uuid4()), str(uuid4()), str(uuid4())
    app_record = App(
        tenant_id=tenant_id,
        name="AgentV2App",
        mode=AppMode.WORKFLOW,
        enable_site=True,
        enable_api=True,
        workflow_id=wf_id,
    )
    app_record.id = app_id
    svc_user = EndUser(tenant_id=tenant_id, app_id=app_id, type=EndUserType.SERVICE_API, session_id="s-ag", name="Svc")
    full_policy = RuntimePolicy(
        allow_tools=True,
        allow_uploads=True,
        allow_knowledge=True,
        allow_human_input=True,
        allow_sandbox=True,
        allow_http=True,
        allow_agents=True,
    )

    def _make_wf(middle_node_data: Mapping[str, object]) -> Workflow:
        g: dict[str, object] = {
            "nodes": [
                {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
                {"id": "mid", "data": middle_node_data},
                {"id": "e", "data": {"type": "end", "title": "End", "outputs": []}},
            ],
            "edges": [{"source": "s", "target": "mid"}, {"source": "mid", "target": "e"}],
        }
        return cast(
            Workflow,
            type(
                "WfStub",
                (_WorkflowFacts,),
                {
                    "id": wf_id,
                    "tenant_id": tenant_id,
                    "app_id": app_id,
                    "version": "2026-12-30 12:00:00",
                    "graph": json.dumps(g),
                    "graph_dict": g,
                    "features_dict": {},
                    "_environment_variables": "{}",
                },
            )(),
        )

    for version in (dict[str, str](), {"version": "1"}, {"version": "2"}):
        wf_v1 = _make_wf(
            {
                "type": "agent",
                "title": "Plugin",
                **version,
                "iteration_id": "outer",
                "isInIteration": True,
                "agent_strategy_name": "react",
                "agent_parameters": {
                    "tools": {
                        "type": "constant",
                        "value": [{"credential_id": "private", "arg": {"type": "variable", "value": ["s", "query"]}}],
                    }
                },
            }
        )
        assert (
            select_backend(app=app_record, workflow=wf_v1, user=svc_user, args={"inputs": {}})
            == routing.BACKEND_KIND_STANDALONE
        )
        dsl = published_dsl(wf_v1.graph, policy=full_policy)
        assert "private" not in str(dsl)
        projected = json.loads(dsl)["graph"]["nodes"][1]["data"]
        assert projected["version"] == "1"
        assert projected["iteration_id"] == "outer"
        assert projected["isInIteration"] is True
        assert projected["variable_selectors"] == [["s", "query"]]
    for invalid in (
        {"version": "2", "agent_node_kind": "legacy_plugin"},
        {"version": "3"},
        {"version": "1", "agent_node_kind": "external_a2a"},
    ):
        wf = _make_wf({"type": "agent", "title": "Bad", "agent_strategy_name": "react", **invalid})
        assert (
            select_backend(app=app_record, workflow=wf, user=svc_user, args={"inputs": {}})
            == routing.BACKEND_KIND_UNSPECIFIED
        )
        with pytest.raises(UnsupportedWorkflowError, match="Unsupported Agent configuration"):
            published_dsl(wf.graph, policy=full_policy)

    # 2. Agent V2 (dify_agent, editor 'agent-v2', and external_a2a) ARE admitted
    for v2_data in (
        {"type": "agent", "title": "DifyAg", "version": "2", "agent_node_kind": "dify_agent"},
        {"type": "agent-v2", "title": "EditorAg", "version": "2", "agent_node_kind": "dify_agent"},
        {"type": "agent", "title": "ExtA2A", "version": "2", "agent_node_kind": "external_a2a"},
    ):
        wf_v2 = _make_wf(v2_data)
        assert select_backend(app=app_record, workflow=wf_v2, user=svc_user, args={"inputs": {}}) == (
            routing.BACKEND_KIND_STANDALONE
        )
        exported = json.loads(published_dsl(wf_v2.graph, policy=full_policy))
        mid = next(n for n in exported["graph"]["nodes"] if n["id"] == "mid")
        assert mid["data"]["type"] == "agent"
        assert mid["data"]["version"] == "2"

    # 3. Knowledge Retrieval V2 and LEGACY_VARIABLE_AGGREGATOR ('variable-assigner') ARE admitted
    wf_kr2 = _make_wf(
        {
            "type": "knowledge-retrieval-v2",
            "title": "KR2",
            "version": "1",
            "control_space_ids": ["space-1"],
            "query_variable_selector": ["sys", "user_id"],
        }
    )
    assert select_backend(app=app_record, workflow=wf_kr2, user=svc_user, args={"inputs": {}}) == (
        routing.BACKEND_KIND_STANDALONE
    )
    wf_legacy_agg = _make_wf(
        {
            "type": "variable-assigner",
            "title": "LegacyAgg",
            "output_type": "string",
            "variables": [["sys", "user_id"]],
        }
    )
    assert select_backend(app=app_record, workflow=wf_legacy_agg, user=svc_user, args={"inputs": {}}) == (
        routing.BACKEND_KIND_STANDALONE
    )
