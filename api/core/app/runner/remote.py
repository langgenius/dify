"""Standalone Application calls routed through injected Scheduler and Router protocols."""

from collections.abc import Callable, Generator
from contextlib import AbstractContextManager
from typing import Any, cast

import grpc
from dify_app_proto.application.v1 import application_pb2 as pb
from dify_app_proto.routing.v1 import routing_pb2 as routing
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.app.router.local import LocalRouter, resolve_endpoint
from core.app.router.protocol import Router
from core.app.runner.application import (
    Application,
    GrpcApplication,
    Replay,
    Resumer,
    Stopper,
    generate,
    render_events,
    run_state,
)
from core.app.runner.runtime import runner_application
from core.app.scheduler.local import LocalScheduler
from core.app.scheduler.protocol import Scheduler, StaleRunnerEpochError
from core.db.session_factory import get_session_maker
from graphon.enums import WorkflowExecutionStatus
from models.workflow import WorkflowRun

_TERMINAL_STATUSES = frozenset(
    {
        WorkflowExecutionStatus.SUCCEEDED,
        WorkflowExecutionStatus.FAILED,
        WorkflowExecutionStatus.STOPPED,
        WorkflowExecutionStatus.PARTIAL_SUCCEEDED,
    }
)


def _scope_from_invoke(request: pb.InvokeRequest) -> routing.RoutingScope:
    return routing.RoutingScope(
        tenant_id=request.actor.tenant_id,
        environment_id=request.actor.environment_id or "default",
        app_id=request.app_id,
        revision_id=request.revision_id,
        generation=request.generation,
    )


def _persisted_status(run: WorkflowRun) -> pb.RunStatusResponse:
    """Build the authoritative status snapshot from persisted database state."""
    return pb.RunStatusResponse(
        run_id=run.id,
        workflow_id=run.workflow_id,
        task_id=run.task_id or "",
        status=run.status.name,
        state=run_state(run.status),
        outputs_json=(run.outputs or "").encode(),
        error=run.error or "",
    )


class RemoteApplication(Application, Stopper, Replay, Resumer):
    """Managed gRPC Application backed by injected Scheduler and Router implementations.

    Backend selection happens before this object is invoked. Instance selection uses the Scheduler,
    and run-scoped operations (status, Stop, replay, resume) follow persisted ownership from the Router.
    Never retries an uncertain invocation on another backend or instance.
    """

    def __init__(
        self,
        *,
        scheduler: Scheduler | None = None,
        router: Router | None = None,
        tenant_id: str = "",
        key: str | Callable[[], str] | None = None,
        session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
        application_factory: Callable[[str, str], AbstractContextManager[GrpcApplication]] | None = None,
    ) -> None:
        self._router: Router = router if router is not None else LocalRouter(session_factory=session_factory)
        self._key = key if key is not None else (lambda: dify_config.INNER_API_KEY or "")
        self._application_factory = application_factory if application_factory is not None else runner_application
        self._scheduler: Scheduler = (
            scheduler
            if scheduler is not None
            else LocalScheduler(router=self._router, key=self._key, probe_factory=self._application_factory)
        )
        self._tenant_id = tenant_id
        self._session_factory = session_factory

    def _shared_key(self) -> str:
        return self._key() if callable(self._key) else self._key

    def _sessions(self) -> sessionmaker[Session]:
        factory = self._session_factory
        if factory is None:
            return get_session_maker()
        if hasattr(factory, "begin"):
            return cast(sessionmaker[Session], factory)
        return cast(Callable[[], sessionmaker[Session]], factory)()

    def _load_run(self, app_id: str, run_id: str, tenant_id: str = "") -> WorkflowRun | None:
        effective_tenant = tenant_id or self._tenant_id
        with self._sessions()() as session:
            stmt = select(WorkflowRun).where(WorkflowRun.id == run_id, WorkflowRun.app_id == app_id)
            if effective_tenant:
                stmt = stmt.where(WorkflowRun.tenant_id == effective_tenant)
            return session.scalar(stmt)

    def invoke(self, request: pb.InvokeRequest) -> pb.InvokeResponse:
        """Select one ready runner instance and submit a blocking invocation once."""
        target = self._scheduler.ensure_ready(
            routing.EnsureReadyRequest(
                scope=_scope_from_invoke(request),
                run_id=request.run_id,
                execution_mode=request.execution_mode,
            )
        )
        with self._application_factory(target.endpoint, self._shared_key()) as application:
            return application.invoke(request)

    def invoke_stream(self, request: pb.InvokeRequest) -> Generator[pb.ApplicationEvent]:
        """Select one ready runner instance before opening the stream; keep the channel open until exit."""
        target = self._scheduler.ensure_ready(
            routing.EnsureReadyRequest(
                scope=_scope_from_invoke(request),
                run_id=request.run_id,
                execution_mode=request.execution_mode,
            )
        )
        key = self._shared_key()

        def stream() -> Generator[pb.ApplicationEvent]:
            with self._application_factory(target.endpoint, key) as application:
                yield from application.invoke_stream(request)

        return stream()

    def _probe_live_status(self, route: routing.RunRoute, run: WorkflowRun) -> pb.RunStatusResponse | None:
        """Query the routed runner once; return None when unreachable, restarted or stale."""
        endpoint = route.target.endpoint
        if not endpoint:
            return None
        try:
            if route.target.runner_epoch:
                self._scheduler.check_runner(
                    routing.CheckRunnerRequest(
                        endpoint=endpoint,
                        runner_id=route.target.runner_id,
                        expected_runner_epoch=route.target.runner_epoch,
                    )
                )
            with self._application_factory(endpoint, self._shared_key()) as application:
                live = application.get_run_status(
                    pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=run.tenant_id)
                )
        except (StaleRunnerEpochError, RuntimeError, ValueError, grpc.RpcError):
            return None
        if live.workflow_id != run.workflow_id or live.task_id != (run.task_id or ""):
            return None
        if run.status in _TERMINAL_STATUSES and live.status != run.status.name:
            return None
        if live.status == "PAUSED" and run.status != WorkflowExecutionStatus.PAUSED:
            return None
        return live

    def get_run_status(self, request: pb.GetRunStatusRequest) -> pb.RunStatusResponse:
        """Route status by persisted ownership and reconcile stale runner status after resume or restart."""
        run = self._load_run(request.app_id, request.run_id)
        if run is None:
            raise LookupError("Unknown workflow run")
        return self.get_status_for_run(run)

    def get_status_for_run(self, run: WorkflowRun) -> pb.RunStatusResponse:
        """Resolve an authorized run's current status, reconciling stale PAUSED or restarted-runner state."""
        resolved = self._router.resolve_run(
            routing.ResolveRunRequest(tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id)
        )
        if not resolved.found or resolved.route.backend != routing.BACKEND_KIND_STANDALONE:
            return _persisted_status(run)
        route = resolved.route
        live = self._probe_live_status(route, run)
        if live is not None:
            return live
        # Ownership or durable state may have rotated (e.g. cross-process resume). Refresh once from persistence.
        refreshed = self._load_run(run.app_id, run.id, tenant_id=run.tenant_id)
        if refreshed is None:
            return _persisted_status(run)
        resolved_again = self._router.resolve_run(
            routing.ResolveRunRequest(tenant_id=refreshed.tenant_id, app_id=refreshed.app_id, run_id=refreshed.id)
        )
        if resolved_again.found and resolved_again.route.backend == routing.BACKEND_KIND_STANDALONE:
            new_route = resolved_again.route
            changed = (
                new_route.target.endpoint != route.target.endpoint
                or new_route.target.runner_epoch != route.target.runner_epoch
                or new_route.task_id != route.task_id
            )
            if changed:
                live = self._probe_live_status(new_route, refreshed)
                if live is not None:
                    return live
        return _persisted_status(refreshed)

    def stop_for_run(self, run: WorkflowRun, *, expected_runner_epoch: int = 0, reason: str = "") -> bool:
        """Stop only the persisted active attempt on its owning runner; reject stale epochs."""
        resolved = self._router.resolve_run(
            routing.ResolveRunRequest(
                tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id, task_id=run.task_id or ""
            )
        )
        if not resolved.found or resolved.route.backend != routing.BACKEND_KIND_STANDALONE:
            return False
        route = resolved.route
        endpoint = route.target.endpoint or resolve_endpoint()
        persisted_epoch = route.target.runner_epoch
        if expected_runner_epoch and persisted_epoch and expected_runner_epoch != persisted_epoch:
            raise StaleRunnerEpochError("Runner epoch mismatch")
        fence_epoch = expected_runner_epoch or persisted_epoch
        checked = self._scheduler.check_runner(
            routing.CheckRunnerRequest(
                endpoint=endpoint,
                runner_id=route.target.runner_id,
                expected_runner_epoch=fence_epoch,
            )
        )
        with self._application_factory(endpoint, self._shared_key()) as application:
            status = application.get_run_status(
                pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=run.tenant_id)
            )
            if status.task_id != (run.task_id or "") or status.workflow_id != run.workflow_id:
                return False
            return application.stop(
                pb.StopRequest(
                    app_id=run.app_id,
                    run_id=run.id,
                    expected_runner_epoch=checked.runner_epoch,
                    reason=reason,
                    tenant_id=run.tenant_id,
                )
            ).accepted

    def stop(self, request: pb.StopRequest) -> pb.StopResponse:
        """Route an epoch-fenced Stop to the run's persisted standalone owner."""
        run = self._load_run(request.app_id, request.run_id)
        if run is None:
            raise LookupError("Unknown workflow run")
        accepted = self.stop_for_run(run, expected_runner_epoch=request.expected_runner_epoch, reason=request.reason)
        return pb.StopResponse(accepted=accepted)

    def attach_for_run(self, run: WorkflowRun, *, after_seq: int | None = 0) -> Generator[pb.ApplicationEvent]:
        """Attach to the persisted owning runner without issuing a second invocation."""
        resolved = self._router.resolve_run(
            routing.ResolveRunRequest(
                tenant_id=run.tenant_id, app_id=run.app_id, run_id=run.id, task_id=run.task_id or ""
            )
        )
        if not resolved.found or resolved.route.backend != routing.BACKEND_KIND_STANDALONE:
            raise LookupError("Unknown standalone workflow run")
        route = resolved.route
        endpoint = route.target.endpoint or resolve_endpoint()
        if route.target.runner_epoch:
            self._scheduler.check_runner(
                routing.CheckRunnerRequest(
                    endpoint=endpoint,
                    runner_id=route.target.runner_id,
                    expected_runner_epoch=route.target.runner_epoch,
                )
            )
        key = self._shared_key()

        def stream() -> Generator[pb.ApplicationEvent]:
            with self._application_factory(endpoint, key) as application:
                status = application.get_run_status(
                    pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=run.tenant_id)
                )
                if status.task_id != (run.task_id or "") or status.workflow_id != run.workflow_id:
                    raise ValueError("Runner attempt mismatch")
                if after_seq is not None:
                    yield from application.attach_event_stream(
                        pb.AttachStreamRequest(
                            app_id=run.app_id, run_id=run.id, after_seq=after_seq, tenant_id=run.tenant_id
                        )
                    )
                    return
                try:
                    yield from application.attach_event_stream(
                        pb.AttachStreamRequest(app_id=run.app_id, run_id=run.id, after_seq=0, tenant_id=run.tenant_id)
                    )
                except grpc.RpcError as exc:
                    if exc.code() != grpc.StatusCode.OUT_OF_RANGE:
                        raise
                    refreshed = application.get_run_status(
                        pb.GetRunStatusRequest(app_id=run.app_id, run_id=run.id, tenant_id=run.tenant_id)
                    )
                    yield from application.attach_event_stream(
                        pb.AttachStreamRequest(
                            app_id=run.app_id,
                            run_id=run.id,
                            after_seq=refreshed.last_seq,
                            tenant_id=run.tenant_id,
                        )
                    )

        return stream()

    def attach_event_stream(self, request: pb.AttachStreamRequest) -> Generator[pb.ApplicationEvent]:
        """Replay events from the persisted owning runner."""
        run = self._load_run(request.app_id, request.run_id)
        if run is None:
            raise LookupError("Unknown workflow run")
        return self.attach_for_run(run, after_seq=request.after_seq)

    def resume_run(self, request: pb.ResumeRunRequest) -> Generator[pb.ApplicationEvent]:
        """Resolve persisted pause ownership and resume once on a serving standalone runner."""
        resolved = self._router.resolve_resume(
            routing.ResolveResumeRequest(
                scope=routing.RoutingScope(
                    tenant_id=request.actor.tenant_id,
                    environment_id=request.actor.environment_id or "default",
                    app_id=request.app_id,
                    revision_id=request.revision_id,
                    generation=request.generation,
                ),
                run_id=request.run_id,
                pause_id=request.pause_id,
            )
        )
        if not resolved.found or resolved.route.backend != routing.BACKEND_KIND_STANDALONE:
            raise LookupError("Unknown standalone workflow pause")
        endpoint = resolved.route.target.endpoint
        if not endpoint:
            raise ValueError("Missing APP_RUNNER_RESUME_ENDPOINT")
        self._scheduler.check_runner(routing.CheckRunnerRequest(endpoint=endpoint))
        key = self._shared_key()

        def stream() -> Generator[pb.ApplicationEvent]:
            with self._application_factory(endpoint, key) as application:
                yield from application.resume_run(request)

        return stream()


def dispatch(
    request: pb.InvokeRequest,
    *,
    streaming: bool,
    chat: bool = False,
    scheduler: Scheduler | None = None,
    router: Router | None = None,
) -> dict[str, Any] | Generator[dict[str, Any] | str]:
    """Invoke once via the unified Application interface. Never retry on another backend."""
    application = RemoteApplication(scheduler=scheduler, router=router)
    return generate(application, request, streaming=streaming, chat=chat)


def get_run_status(
    run: WorkflowRun,
    *,
    scheduler: Scheduler | None = None,
    router: Router | None = None,
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> pb.RunStatusResponse:
    """Resolve and reconcile a run's status using its persisted owner."""
    application = RemoteApplication(
        scheduler=scheduler, router=router, tenant_id=run.tenant_id, session_factory=session_factory
    )
    return application.get_status_for_run(run)


def stop_remote(
    run: WorkflowRun,
    *,
    expected_runner_epoch: int = 0,
    scheduler: Scheduler | None = None,
    router: Router | None = None,
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> bool:
    """Stop only the authorized active attempt on its persisted owner; reject stale epochs."""
    application = RemoteApplication(
        scheduler=scheduler, router=router, tenant_id=run.tenant_id, session_factory=session_factory
    )
    return application.stop_for_run(run, expected_runner_epoch=expected_runner_epoch)


def replay_remote(
    run: WorkflowRun,
    *,
    after_seq: int | None = 0,
    chat: bool = False,
    scheduler: Scheduler | None = None,
    router: Router | None = None,
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
) -> Generator[dict[str, Any] | str]:
    """Replay a previously authorized standalone run from its persisted owning runner."""
    application = RemoteApplication(
        scheduler=scheduler, router=router, tenant_id=run.tenant_id, session_factory=session_factory
    )
    return render_events(application.attach_for_run(run, after_seq=after_seq), chat=chat)
