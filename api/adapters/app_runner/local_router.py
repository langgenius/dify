"""CE Router and RouteSink adapter backed by SQLAlchemyWorkflowRunRouteRepository."""

from __future__ import annotations

from collections.abc import Callable

from dify_app_proto.routing.v1 import routing_pb2 as routing
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.db.session_factory import get_session_maker
from models.workflow import WorkflowRun
from repositories.workflow_run_route_repository import SQLAlchemyWorkflowRunRouteRepository
from services.app_runtime import is_standalone_pause_key
from services.app_runtime.ports import (
    Router,
    RouteSink,
    WorkflowRunRouteStore,
    owns_initial_run_ids,
)


def resolve_endpoint() -> str:
    """Return the configured CE address or fail before dispatch. Never retry on Celery."""
    if not dify_config.APP_RUNNER_ENDPOINT:
        raise ValueError("Missing APP_RUNNER_ENDPOINT")
    return dify_config.APP_RUNNER_ENDPOINT


def resolve_resume_endpoint() -> str | None:
    """Return the configured approval destination; None leaves the pause available for explicit recovery."""
    return dify_config.APP_RUNNER_RESUME_ENDPOINT


def owns_initial_run(run: WorkflowRun) -> bool:
    """Match the persisted generation-zero task ID even after rollback."""
    return owns_initial_run_ids(
        tenant_id=run.tenant_id,
        app_id=run.app_id,
        workflow_id=run.workflow_id,
        run_id=run.id,
        created_by=run.created_by,
        task_id=run.task_id,
    )


def _backend_kind(name: str) -> routing.BackendKind.ValueType:
    if name == "standalone":
        return routing.BACKEND_KIND_STANDALONE
    if name == "embedded":
        return routing.BACKEND_KIND_EMBEDDED
    return routing.BACKEND_KIND_UNSPECIFIED


def _backend_name(kind: routing.BackendKind.ValueType) -> str:
    if kind == routing.BACKEND_KIND_STANDALONE:
        return "standalone"
    if kind == routing.BACKEND_KIND_EMBEDDED:
        return "embedded"
    raise ValueError("Unsupported route backend")


class LocalRouter(Router, RouteSink):
    """CE router backed by workflow_run_routes, falling back to single-instance config and legacy task IDs."""

    def __init__(
        self,
        *,
        store: WorkflowRunRouteStore | None = None,
        session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
        endpoint_resolver: Callable[[], str] = resolve_endpoint,
        resume_endpoint_resolver: Callable[[], str | None] = resolve_resume_endpoint,
    ) -> None:
        self._store: WorkflowRunRouteStore = (
            store if store is not None else SQLAlchemyWorkflowRunRouteRepository(session_factory or get_session_maker)
        )
        self._endpoint_resolver = endpoint_resolver
        self._resume_endpoint_resolver = resume_endpoint_resolver

    def resolve_endpoint(self, request: routing.ResolveEndpointRequest) -> routing.RunnerEndpoint:
        return routing.RunnerEndpoint(endpoint=self._endpoint_resolver())

    def resolve_run(self, request: routing.ResolveRunRequest) -> routing.ResolveRunResponse:
        if not request.tenant_id or not request.app_id or not request.run_id:
            return routing.ResolveRunResponse(found=False)
        run, route = self._store.load_run_and_route(
            tenant_id=request.tenant_id,
            app_id=request.app_id,
            run_id=request.run_id,
        )
        if run is None and route is None:
            return routing.ResolveRunResponse(found=False)
        if request.task_id:
            expected_task = run.task_id if run is not None else (route.task_id if route is not None else None)
            if expected_task != request.task_id:
                return routing.ResolveRunResponse(found=False)
        if route is not None:
            backend = _backend_kind(route.backend)
            endpoint = route.runner_endpoint
            if backend == routing.BACKEND_KIND_STANDALONE and not endpoint:
                endpoint = dify_config.APP_RUNNER_ENDPOINT or ""
            return routing.ResolveRunResponse(
                found=True,
                route=routing.RunRoute(
                    run_id=route.workflow_run_id,
                    tenant_id=route.tenant_id,
                    app_id=route.app_id,
                    revision_id=route.workflow_id,
                    generation=route.generation,
                    task_id=run.task_id if run is not None and run.task_id else route.task_id,
                    attempt_id=route.attempt_id,
                    backend=backend,
                    target=routing.RunnerEndpoint(
                        runner_id=route.runner_id,
                        endpoint=endpoint,
                        runner_epoch=route.runner_epoch,
                    ),
                    updated_at_unix=route.updated_at_unix,
                ),
            )
        assert run is not None
        if owns_initial_run_ids(
            tenant_id=run.tenant_id,
            app_id=run.app_id,
            workflow_id=run.workflow_id,
            run_id=run.id,
            created_by=run.created_by,
            task_id=run.task_id,
        ):
            return routing.ResolveRunResponse(
                found=True,
                route=routing.RunRoute(
                    run_id=run.id,
                    tenant_id=run.tenant_id,
                    app_id=run.app_id,
                    revision_id=run.workflow_id,
                    generation=0,
                    task_id=run.task_id,
                    backend=routing.BACKEND_KIND_STANDALONE,
                    target=routing.RunnerEndpoint(endpoint=dify_config.APP_RUNNER_ENDPOINT or ""),
                ),
            )
        return routing.ResolveRunResponse(
            found=True,
            route=routing.RunRoute(
                run_id=run.id,
                tenant_id=run.tenant_id,
                app_id=run.app_id,
                revision_id=run.workflow_id,
                generation=0,
                task_id=run.task_id,
                backend=routing.BACKEND_KIND_EMBEDDED,
            ),
        )

    def resolve_resume(self, request: routing.ResolveResumeRequest) -> routing.ResolveResumeResponse:
        scope = request.scope
        if not scope.tenant_id or not scope.app_id or not request.run_id:
            return routing.ResolveResumeResponse(found=False)
        run, pause, route = self._store.load_resume_ownership(
            tenant_id=scope.tenant_id,
            app_id=scope.app_id,
            run_id=request.run_id,
        )
        if run is None:
            return routing.ResolveResumeResponse(found=False)
        if request.task_id and run.task_id != request.task_id:
            return routing.ResolveResumeResponse(found=False)
        if request.pause_id and (pause is None or pause.id != request.pause_id):
            return routing.ResolveResumeResponse(found=False)
        standalone = (
            (pause is not None and is_standalone_pause_key(pause.state_object_key))
            or (route is not None and route.backend == "standalone")
            or owns_initial_run_ids(
                tenant_id=run.tenant_id,
                app_id=run.app_id,
                workflow_id=run.workflow_id,
                run_id=run.id,
                created_by=run.created_by,
                task_id=run.task_id,
            )
        )
        if standalone:
            endpoint = (
                self._resume_endpoint_resolver()
                or (route.runner_endpoint if route is not None else "")
                or (dify_config.APP_RUNNER_ENDPOINT or "")
            )
            return routing.ResolveResumeResponse(
                found=True,
                route=routing.RunRoute(
                    run_id=run.id,
                    tenant_id=run.tenant_id,
                    app_id=run.app_id,
                    revision_id=route.workflow_id if route is not None else run.workflow_id,
                    generation=route.generation if route is not None else scope.generation,
                    task_id=run.task_id or (route.task_id if route is not None else ""),
                    attempt_id=route.attempt_id if route is not None else "",
                    backend=routing.BACKEND_KIND_STANDALONE,
                    target=routing.RunnerEndpoint(
                        runner_id=route.runner_id if route is not None else "",
                        endpoint=endpoint,
                        runner_epoch=route.runner_epoch if route is not None else 0,
                    ),
                ),
            )
        return routing.ResolveResumeResponse(
            found=True,
            route=routing.RunRoute(
                run_id=run.id,
                tenant_id=run.tenant_id,
                app_id=run.app_id,
                revision_id=run.workflow_id,
                generation=0,
                task_id=run.task_id,
                backend=routing.BACKEND_KIND_EMBEDDED,
            ),
        )

    def upsert_run_route(self, request: routing.UpsertRunRouteRequest) -> routing.UpsertRunRouteResponse:
        item = request.route
        if not item.run_id or not item.tenant_id or not item.app_id or not item.revision_id or not item.task_id:
            raise ValueError("Incomplete run route")
        applied = self._store.upsert_route(
            route=item,
            backend_name=_backend_name(item.backend),
            expected_runner_epoch=request.expected_runner_epoch,
            previous_task_id=request.previous_task_id,
        )
        return routing.UpsertRunRouteResponse(applied=applied)

    def delete_run_route(self, request: routing.DeleteRunRouteRequest) -> routing.DeleteRunRouteResponse:
        if not request.tenant_id or not request.app_id or not request.run_id:
            return routing.DeleteRunRouteResponse(deleted=False)
        deleted = self._store.delete_route(
            tenant_id=request.tenant_id,
            app_id=request.app_id,
            run_id=request.run_id,
            task_id=request.task_id,
            expected_runner_epoch=request.expected_runner_epoch,
        )
        return routing.DeleteRunRouteResponse(deleted=deleted)
