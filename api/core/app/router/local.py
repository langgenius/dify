"""CE uses persisted run ownership with a single stable address fallback, even after rollback."""

from collections.abc import Callable
from typing import cast

from dify_app_proto.routing.v1 import routing_pb2 as routing
from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.app.router.protocol import Router, RouteSink
from core.db.session_factory import get_session_maker
from libs.datetime_utils import naive_utc_now, to_utc_timestamp
from models.workflow import WorkflowPause, WorkflowRun, WorkflowRunRoute
from services.app_runtime import Revision, Run, is_standalone_pause_key


def resolve_endpoint() -> str:
    """Return the configured CE address or fail before dispatch. Never retry on Celery."""
    if not dify_config.APP_RUNNER_ENDPOINT:
        raise ValueError("Missing APP_RUNNER_ENDPOINT")
    return dify_config.APP_RUNNER_ENDPOINT


def resolve_resume_endpoint() -> str | None:
    """Return the configured approval destination; None leaves the pause available for explicit recovery."""
    return dify_config.APP_RUNNER_RESUME_ENDPOINT


def owns_initial_run(run: WorkflowRun) -> bool:
    """Match the persisted generation-zero task ID even after rollback. Celery allocates independent UUID4s."""
    revision = Revision(run.tenant_id, run.app_id, run.workflow_id, 0)
    return run.task_id == Run(revision, run.id, run.created_by).task_id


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
        session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
        endpoint_resolver: Callable[[], str] = resolve_endpoint,
        resume_endpoint_resolver: Callable[[], str | None] = resolve_resume_endpoint,
    ) -> None:
        self._session_factory = session_factory
        self._endpoint_resolver = endpoint_resolver
        self._resume_endpoint_resolver = resume_endpoint_resolver

    def _sessions(self) -> sessionmaker[Session]:
        factory = self._session_factory
        if factory is None:
            return get_session_maker()
        if hasattr(factory, "begin"):
            return cast(sessionmaker[Session], factory)
        return cast(Callable[[], sessionmaker[Session]], factory)()

    def resolve_endpoint(self, request: routing.ResolveEndpointRequest) -> routing.RunnerEndpoint:
        """Return the configured CE runner endpoint before readiness probing."""
        return routing.RunnerEndpoint(endpoint=self._endpoint_resolver())

    def resolve_run(self, request: routing.ResolveRunRequest) -> routing.ResolveRunResponse:
        """Resolve persisted ownership across rollbacks, attempts and replicas; reject task mismatches."""
        if not request.tenant_id or not request.app_id or not request.run_id:
            return routing.ResolveRunResponse(found=False)
        with self._sessions()() as session:
            run = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.id == request.run_id,
                    WorkflowRun.tenant_id == request.tenant_id,
                    WorkflowRun.app_id == request.app_id,
                )
            )
            route = session.scalar(
                select(WorkflowRunRoute).where(
                    WorkflowRunRoute.workflow_run_id == request.run_id,
                    WorkflowRunRoute.tenant_id == request.tenant_id,
                    WorkflowRunRoute.app_id == request.app_id,
                )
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
                    updated_at_unix=int(to_utc_timestamp(route.updated_at)),
                ),
            )
        assert run is not None
        if owns_initial_run(run):
            return routing.ResolveRunResponse(
                found=True,
                route=routing.RunRoute(
                    run_id=run.id,
                    tenant_id=run.tenant_id,
                    app_id=run.app_id,
                    revision_id=run.workflow_id,
                    generation=0,
                    task_id=run.task_id or "",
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
                task_id=run.task_id or "",
                backend=routing.BACKEND_KIND_EMBEDDED,
            ),
        )

    def resolve_resume(self, request: routing.ResolveResumeRequest) -> routing.ResolveResumeResponse:
        """Resolve the persisted pause owner and configured CE resume endpoint without inventing a fallback."""
        scope = request.scope
        if not scope.tenant_id or not scope.app_id or not request.run_id:
            return routing.ResolveResumeResponse(found=False)
        with self._sessions()() as session:
            run = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.id == request.run_id,
                    WorkflowRun.tenant_id == scope.tenant_id,
                    WorkflowRun.app_id == scope.app_id,
                )
            )
            pause = session.scalar(select(WorkflowPause).where(WorkflowPause.workflow_run_id == request.run_id))
            route = session.scalar(
                select(WorkflowRunRoute).where(
                    WorkflowRunRoute.workflow_run_id == request.run_id,
                    WorkflowRunRoute.tenant_id == scope.tenant_id,
                    WorkflowRunRoute.app_id == scope.app_id,
                )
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
            or owns_initial_run(run)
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
                task_id=run.task_id or "",
                backend=routing.BACKEND_KIND_EMBEDDED,
            ),
        )

    def upsert_run_route(self, request: routing.UpsertRunRouteRequest) -> routing.UpsertRunRouteResponse:
        """Persist or rotate run ownership with atomic epoch and task compare-and-swap fencing."""
        item = request.route
        if not item.run_id or not item.tenant_id or not item.app_id or not item.revision_id or not item.task_id:
            raise ValueError("Incomplete run route")
        backend = _backend_name(item.backend)
        now = naive_utc_now()
        try:
            with self._sessions().begin() as session:
                existing = session.scalar(
                    select(WorkflowRunRoute).where(WorkflowRunRoute.workflow_run_id == item.run_id).with_for_update()
                )
                if existing is None:
                    if request.expected_runner_epoch or request.previous_task_id:
                        return routing.UpsertRunRouteResponse(applied=False)
                    session.add(
                        WorkflowRunRoute(
                            workflow_run_id=item.run_id,
                            tenant_id=item.tenant_id,
                            app_id=item.app_id,
                            workflow_id=item.revision_id,
                            generation=item.generation,
                            task_id=item.task_id,
                            attempt_id=item.attempt_id,
                            backend=backend,
                            runner_endpoint=item.target.endpoint,
                            runner_id=item.target.runner_id,
                            runner_epoch=item.target.runner_epoch,
                            updated_at=now,
                        )
                    )
                    return routing.UpsertRunRouteResponse(applied=True)
                predicates = [
                    WorkflowRunRoute.workflow_run_id == item.run_id,
                    WorkflowRunRoute.tenant_id == item.tenant_id,
                    WorkflowRunRoute.app_id == item.app_id,
                ]
                if request.expected_runner_epoch:
                    predicates.append(WorkflowRunRoute.runner_epoch == request.expected_runner_epoch)
                if request.previous_task_id:
                    predicates.append(WorkflowRunRoute.task_id == request.previous_task_id)
                changed = session.execute(
                    update(WorkflowRunRoute)
                    .where(*predicates)
                    .values(
                        workflow_id=item.revision_id,
                        generation=item.generation,
                        task_id=item.task_id,
                        attempt_id=item.attempt_id,
                        backend=backend,
                        runner_endpoint=item.target.endpoint,
                        runner_id=item.target.runner_id,
                        runner_epoch=item.target.runner_epoch,
                        updated_at=now,
                    )
                )
                applied = isinstance(changed, CursorResult) and changed.rowcount == 1
                return routing.UpsertRunRouteResponse(applied=applied)
        except IntegrityError:
            return routing.UpsertRunRouteResponse(applied=False)

    def delete_run_route(self, request: routing.DeleteRunRouteRequest) -> routing.DeleteRunRouteResponse:
        """Delete a persisted route atomically only when scope, task and epoch fences match."""
        if not request.tenant_id or not request.app_id or not request.run_id:
            return routing.DeleteRunRouteResponse(deleted=False)
        predicates = [
            WorkflowRunRoute.workflow_run_id == request.run_id,
            WorkflowRunRoute.tenant_id == request.tenant_id,
            WorkflowRunRoute.app_id == request.app_id,
        ]
        if request.task_id:
            predicates.append(WorkflowRunRoute.task_id == request.task_id)
        if request.expected_runner_epoch:
            predicates.append(WorkflowRunRoute.runner_epoch == request.expected_runner_epoch)
        with self._sessions().begin() as session:
            result = session.execute(delete(WorkflowRunRoute).where(*predicates))
            deleted = isinstance(result, CursorResult) and result.rowcount == 1
        return routing.DeleteRunRouteResponse(deleted=deleted)
