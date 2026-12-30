"""Consumer-owned runtime, routing, and scheduling ports (framework, ORM, and transport neutral)."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from typing import Protocol

from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.routing.v1 import routing_pb2 as routing

from ._host_contracts import Revision, Run

# A logical service with SQL-fenced attempts. Health probes identify only
# the replica answering that particular RPC, never the owner of a run.
SHARED_RUNNER_ID = "shared"


class Application(Protocol):
    """Common execution subset supported by local and standalone runtimes."""

    def invoke(self, request: app.InvokeRequest) -> app.InvokeResponse: ...
    def invoke_stream(self, request: app.InvokeRequest) -> Generator[app.ApplicationEvent]: ...
    def get_run_status(self, request: app.GetRunStatusRequest) -> app.RunStatusResponse: ...


class WarmupProbe(Protocol):
    def health_check(self) -> app.HealthCheckResponse: ...
    def warmup(self, request: app.WarmupRequest) -> app.WarmupResponse: ...


class Router(Protocol):
    """Resolve runner endpoints and persisted run ownership independently of rollout policy."""

    def resolve_endpoint(self, request: routing.ResolveEndpointRequest) -> routing.RunnerEndpoint: ...
    def resolve_run(self, request: routing.ResolveRunRequest) -> routing.ResolveRunResponse: ...
    def resolve_resume(self, request: routing.ResolveResumeRequest) -> routing.ResolveResumeResponse: ...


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
