"""SQLAlchemy persistence adapter for WorkflowRunRoute ownership and compare-and-swap fencing."""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

from dify_app_proto.routing.v1 import routing_pb2 as routing
from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now, to_utc_timestamp
from models.workflow import Workflow, WorkflowPause, WorkflowRun, WorkflowRunRoute
from repositories.workflow.runtime_pins import pinned_sources, workflow_sources_for_root
from services.app_runtime import UnsupportedWorkflowError, runtime_policy_from_config
from services.app_runtime.ports import (
    PersistedPauseRecord,
    PersistedRouteRecord,
    PersistedRunRecord,
    WorkflowRunRouteStore,
)


def _to_run_record(run: WorkflowRun | None) -> PersistedRunRecord | None:
    if run is None:
        return None
    return PersistedRunRecord(
        id=run.id,
        tenant_id=run.tenant_id,
        app_id=run.app_id,
        workflow_id=run.workflow_id,
        created_by=run.created_by,
        task_id=run.task_id or "",
    )


def _to_pause_record(pause: WorkflowPause | None) -> PersistedPauseRecord | None:
    if pause is None:
        return None
    return PersistedPauseRecord(
        id=pause.id,
        workflow_run_id=pause.workflow_run_id,
        state_object_key=pause.state_object_key,
    )


def _to_route_record(route: WorkflowRunRoute | None) -> PersistedRouteRecord | None:
    if route is None:
        return None
    return PersistedRouteRecord(
        workflow_run_id=route.workflow_run_id,
        tenant_id=route.tenant_id,
        app_id=route.app_id,
        workflow_id=route.workflow_id,
        generation=route.generation,
        task_id=route.task_id,
        attempt_id=route.attempt_id,
        backend=route.backend,
        runner_endpoint=route.runner_endpoint,
        runner_id=route.runner_id,
        runner_epoch=route.runner_epoch,
        updated_at_unix=int(to_utc_timestamp(route.updated_at)),
    )


class SQLAlchemyWorkflowRunRouteRepository(WorkflowRunRouteStore):
    """Persist and query run ownership routes with explicit tenant/app scoping and CAS fencing."""

    def __init__(
        self,
        session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]],
    ) -> None:
        self._session_factory = session_factory

    def _sessions(self) -> sessionmaker[Session]:
        factory = self._session_factory
        if hasattr(factory, "begin"):
            return cast(sessionmaker[Session], factory)
        return cast(Callable[[], sessionmaker[Session]], factory)()

    def load_run_and_route(
        self, *, tenant_id: str, app_id: str, run_id: str
    ) -> tuple[PersistedRunRecord | None, PersistedRouteRecord | None]:
        with self._sessions()() as session:
            run = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.id == run_id,
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                )
            )
            route = session.scalar(
                select(WorkflowRunRoute).where(
                    WorkflowRunRoute.workflow_run_id == run_id,
                    WorkflowRunRoute.tenant_id == tenant_id,
                    WorkflowRunRoute.app_id == app_id,
                )
            )
            return _to_run_record(run), _to_route_record(route)

    def load_resume_ownership(
        self, *, tenant_id: str, app_id: str, run_id: str
    ) -> tuple[PersistedRunRecord | None, PersistedPauseRecord | None, PersistedRouteRecord | None]:
        with self._sessions()() as session:
            run = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.id == run_id,
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                )
            )
            pause = session.scalar(
                select(WorkflowPause)
                .join(WorkflowRun, WorkflowRun.id == WorkflowPause.workflow_run_id)
                .where(
                    WorkflowRun.id == run_id,
                    WorkflowRun.tenant_id == tenant_id,
                    WorkflowRun.app_id == app_id,
                    WorkflowRun.workflow_id == WorkflowPause.workflow_id,
                )
            )
            route = session.scalar(
                select(WorkflowRunRoute).where(
                    WorkflowRunRoute.workflow_run_id == run_id,
                    WorkflowRunRoute.tenant_id == tenant_id,
                    WorkflowRunRoute.app_id == app_id,
                )
            )
            return _to_run_record(run), _to_pause_record(pause), _to_route_record(route)

    def upsert_route(
        self,
        *,
        route: routing.RunRoute,
        backend_name: str,
        expected_runner_epoch: int,
        previous_task_id: str,
    ) -> bool:
        try:
            with self._sessions().begin() as session:
                return upsert_route_in_session(
                    session,
                    route=route,
                    backend_name=backend_name,
                    expected_runner_epoch=expected_runner_epoch,
                    previous_task_id=previous_task_id,
                )
        except IntegrityError:
            return False

    def delete_route(
        self,
        *,
        tenant_id: str,
        app_id: str,
        run_id: str,
        task_id: str,
        expected_runner_epoch: int,
    ) -> bool:
        predicates = [
            WorkflowRunRoute.workflow_run_id == run_id,
            WorkflowRunRoute.tenant_id == tenant_id,
            WorkflowRunRoute.app_id == app_id,
        ]
        if task_id:
            predicates.append(WorkflowRunRoute.task_id == task_id)
        if expected_runner_epoch:
            predicates.append(WorkflowRunRoute.runner_epoch == expected_runner_epoch)
        with self._sessions().begin() as session:
            result = session.execute(delete(WorkflowRunRoute).where(*predicates))
            return isinstance(result, CursorResult) and result.rowcount == 1


def has_pinned_workflow_tools(
    session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]],
    *,
    tenant_id: str,
    workflow_id: str,
    providers: set[str],
    root_graph_json: str = "",
) -> bool:
    """Admit roots with verified pinned sources or resolvable active WorkflowToolProviders in this tenant."""
    sessions = (
        cast(sessionmaker[Session], session_factory)
        if hasattr(session_factory, "begin")
        else cast(Callable[[], sessionmaker[Session]], session_factory)()
    )
    with sessions() as session:
        try:
            return providers <= pinned_sources(session, tenant_id, workflow_id).keys()
        except UnsupportedWorkflowError:
            pass
        graph_str = root_graph_json
        if not graph_str and workflow_id:
            wf = session.scalar(select(Workflow).where(Workflow.id == workflow_id, Workflow.tenant_id == tenant_id))
            if wf is not None:
                graph_str = wf.graph
        if not graph_str:
            return False
        try:
            resolved = workflow_sources_for_root(
                session,
                tenant_id,
                workflow_id,
                graph_str,
                policy=runtime_policy_from_config(),
            )
            return providers <= resolved.keys()
        except UnsupportedWorkflowError:
            return False


def upsert_route_in_session(
    session: Session, *, route: routing.RunRoute, backend_name: str, expected_runner_epoch: int, previous_task_id: str
) -> bool:
    """Stage an owner-scoped route in the caller transaction. Return False on a stale fence or scope mismatch."""
    now = naive_utc_now()
    predicates = [
        WorkflowRunRoute.workflow_run_id == route.run_id,
        WorkflowRunRoute.tenant_id == route.tenant_id,
        WorkflowRunRoute.app_id == route.app_id,
    ]
    existing = session.scalar(select(WorkflowRunRoute).where(*predicates).with_for_update())
    if existing is None:
        if expected_runner_epoch or previous_task_id:
            return False
        new_route = WorkflowRunRoute(
            workflow_run_id=route.run_id,
            tenant_id=route.tenant_id,
            app_id=route.app_id,
            workflow_id=route.revision_id,
            generation=route.generation,
            task_id=route.task_id,
            attempt_id=route.attempt_id,
            backend=backend_name,
            runner_endpoint=route.target.endpoint,
            runner_id=route.target.runner_id,
            runner_epoch=route.target.runner_epoch,
            updated_at=now,
        )
        # A conflicting run ID outside this scope must not be read or overwritten.
        # Let the unique constraint arbitrate concurrent inserts as well.
        try:
            with session.begin_nested():
                session.add(new_route)
        except IntegrityError:
            return False
        return True
    if expected_runner_epoch:
        predicates.append(WorkflowRunRoute.runner_epoch == expected_runner_epoch)
    if previous_task_id:
        predicates.append(WorkflowRunRoute.task_id == previous_task_id)
    changed = session.execute(
        update(WorkflowRunRoute)
        .where(*predicates)
        .values(
            workflow_id=route.revision_id,
            generation=route.generation,
            task_id=route.task_id,
            attempt_id=route.attempt_id,
            backend=backend_name,
            runner_endpoint=route.target.endpoint,
            runner_id=route.target.runner_id,
            runner_epoch=route.target.runner_epoch,
            updated_at=now,
        )
    )
    return isinstance(changed, CursorResult) and changed.rowcount == 1
