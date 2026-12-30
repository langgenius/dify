"""Consumer-owned runtime, routing, and scheduling ports (framework, ORM, and transport neutral)."""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Protocol

from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.routing.v1 import routing_pb2 as routing
from dify_app_proto.runtime.v1 import runtime_pb2 as rt

from ._host_contracts import Revision, Run


class Application(Protocol):
    """Common execution subset supported by local and standalone runtimes."""

    def invoke(self, request: app.InvokeRequest) -> app.InvokeResponse: ...
    def invoke_stream(self, request: app.InvokeRequest) -> Generator[app.ApplicationEvent]: ...
    def get_run_status(self, request: app.GetRunStatusRequest) -> app.RunStatusResponse: ...


class Starter(Protocol):
    def start(self, request: app.InvokeRequest) -> app.StartResponse: ...


class Stopper(Protocol):
    def stop(self, request: app.StopRequest) -> app.StopResponse: ...


class Resumer(Protocol):
    def resume_run(self, request: app.ResumeRunRequest) -> Generator[app.ApplicationEvent]: ...


class Replay(Protocol):
    def attach_event_stream(self, request: app.AttachStreamRequest) -> Generator[app.ApplicationEvent]: ...


class HealthProbe(Protocol):
    def health_check(self) -> app.HealthCheckResponse: ...


class WarmupProbe(HealthProbe, Protocol):
    def warmup(self, request: app.WarmupRequest) -> app.WarmupResponse: ...


def require_serving_epoch(runner: HealthProbe) -> int:
    """Probe the selected instance once and return its stop fence, failing closed on unavailable or absent epochs."""
    health = runner.health_check()
    if not health.serving or not health.runner_epoch:
        raise RuntimeError("Runner unavailable")
    return health.runner_epoch


class Router(Protocol):
    """Resolve runner endpoints and persisted run ownership independently of rollout policy."""

    def resolve_endpoint(self, request: routing.ResolveEndpointRequest) -> routing.RunnerEndpoint: ...
    def resolve_run(self, request: routing.ResolveRunRequest) -> routing.ResolveRunResponse: ...
    def resolve_resume(self, request: routing.ResolveResumeRequest) -> routing.ResolveResumeResponse: ...


class RouteSink(Protocol):
    """Publish and reconcile persisted run ownership transitions."""

    def upsert_run_route(self, request: routing.UpsertRunRouteRequest) -> routing.UpsertRunRouteResponse: ...
    def delete_run_route(self, request: routing.DeleteRunRouteRequest) -> routing.DeleteRunRouteResponse: ...


class StaleRunnerEpochError(RuntimeError):
    """The target runner restarted or its identity/epoch no longer matches the persisted attempt."""


class Scheduler(Protocol):
    """Select or probe a serving runner instance without deciding rollout policy."""

    def ensure_ready(self, request: routing.EnsureReadyRequest) -> routing.RunnerEndpoint: ...
    def check_runner(self, request: routing.CheckRunnerRequest) -> routing.RunnerEndpoint: ...
    def warmup_revision(self, request: routing.WarmupRevisionRequest) -> routing.WarmupRevisionResponse: ...


@dataclass(frozen=True, slots=True)
class PersistedRunRecord:
    id: str
    tenant_id: str
    app_id: str
    workflow_id: str
    created_by: str
    task_id: str


@dataclass(frozen=True, slots=True)
class PersistedPauseRecord:
    id: str
    workflow_run_id: str
    state_object_key: str


@dataclass(frozen=True, slots=True)
class PersistedRouteRecord:
    workflow_run_id: str
    tenant_id: str
    app_id: str
    workflow_id: str
    generation: int
    task_id: str
    attempt_id: str
    backend: str
    runner_endpoint: str
    runner_id: str
    runner_epoch: int
    updated_at_unix: int


class WorkflowRunRouteStore(Protocol):
    """Persistence port for run ownership routing and atomic compare-and-swap route fencing."""

    def load_run_and_route(
        self, *, tenant_id: str, app_id: str, run_id: str
    ) -> tuple[PersistedRunRecord | None, PersistedRouteRecord | None]: ...

    def load_resume_ownership(
        self, *, tenant_id: str, app_id: str, run_id: str
    ) -> tuple[PersistedRunRecord | None, PersistedPauseRecord | None, PersistedRouteRecord | None]: ...

    def upsert_route(
        self,
        *,
        route: routing.RunRoute,
        backend_name: str,
        expected_runner_epoch: int,
        previous_task_id: str,
    ) -> bool: ...

    def delete_route(
        self,
        *,
        tenant_id: str,
        app_id: str,
        run_id: str,
        task_id: str,
        expected_runner_epoch: int,
    ) -> bool: ...


def owns_initial_run_ids(
    *,
    tenant_id: str,
    app_id: str,
    workflow_id: str,
    run_id: str,
    created_by: str,
    task_id: str | None,
) -> bool:
    """Match the deterministic generation-zero standalone task ID even after rollback."""
    revision = Revision(tenant_id, app_id, workflow_id, 0)
    return task_id == Run(revision, run_id, created_by).task_id


class LocalRuntimePort(Protocol):
    """In-process scoped runtime reader bound to a single workflow execution context."""

    @property
    def identity(self) -> rt.RunIdentity: ...
    @property
    def run_id(self) -> str: ...
    def read_upload(self, file_id: str) -> bytes: ...
    def invoke(self, call: rt.InvokeModelRequest) -> Iterator[rt.ModelChunk]: ...


model_runtime: ContextVar[LocalRuntimePort | None] = ContextVar("model_runtime", default=None)
upload_runtime: ContextVar[LocalRuntimePort | None] = ContextVar("upload_runtime", default=None)
