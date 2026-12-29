"""Choose the approval's execution owner under the run lock; contact it only after commit."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import grpc
from dify_app_proto.routing.v1 import routing_pb2 as routing
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from core.app.router.local import LocalRouter
from core.app.router.protocol import Router
from core.app.runner.runtime import resume_approval
from core.app.scheduler.local import LocalScheduler
from core.app.scheduler.protocol import Scheduler
from extensions.ext_storage import storage
from graphon.enums import WorkflowExecutionStatus
from models.workflow import WorkflowRun
from services.app_runtime import is_standalone_pause_key

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class StandaloneApproval:
    """Detached database facts for one pause. The submitting actor cannot select the runner or run owner."""

    tenant_id: str
    app_id: str
    revision_id: str
    run_id: str
    pause_id: str
    end_user_id: str
    checkpoint_key: str

    @classmethod
    def from_locked_run(cls, run: WorkflowRun) -> "StandaloneApproval | None":
        """Return the locked standalone target, or None for the embedded path. Reject stale standalone waits."""
        pause = run.pause
        if pause is None or not is_standalone_pause_key(pause.state_object_key):
            return None
        if (
            run.status != WorkflowExecutionStatus.PAUSED
            or run.stop_requested_at is not None
            or pause.resumed_at is not None
            or pause.workflow_id != run.workflow_id
        ):
            from services.human_input_v2.submission_service import HumanInputFormError, HumanInputFormErrorCode

            raise HumanInputFormError(HumanInputFormErrorCode.WORKFLOW_NOT_ACTIVE)
        return cls(run.tenant_id, run.app_id, run.workflow_id, run.id, pause.id, run.created_by, pause.state_object_key)

    def dispatch(
        self,
        form_ids: frozenset[str],
        *,
        session_factory: sessionmaker[Session] | Callable[[], sessionmaker[Session]] | None = None,
        router: Router | None = None,
        scheduler: Scheduler | None = None,
    ) -> None:
        """After commit, request admission once. A missing endpoint leaves explicit ResumeRun available.

        A transport error cannot undo an accepted decision. Record the affected pause for reconciliation;
        never retry against another runner or publish a Celery task.
        """
        effective_router: Router = router if router is not None else LocalRouter(session_factory=session_factory)
        effective_scheduler: Scheduler = scheduler if scheduler is not None else LocalScheduler(router=effective_router)
        resolved = effective_router.resolve_resume(
            routing.ResolveResumeRequest(
                scope=routing.RoutingScope(
                    tenant_id=self.tenant_id,
                    environment_id="default",
                    app_id=self.app_id,
                    revision_id=self.revision_id,
                ),
                run_id=self.run_id,
                pause_id=self.pause_id,
            )
        )
        if (
            not resolved.found
            or resolved.route.backend != routing.BACKEND_KIND_STANDALONE
            or not resolved.route.target.endpoint
        ):
            return
        endpoint = resolved.route.target.endpoint
        checkpoint_bytes = storage.load(self.checkpoint_key)
        retry_delays = (0.0, 0.1, 0.3)
        for attempt, delay in enumerate(retry_delays):
            if delay > 0:
                time.sleep(delay)
            try:
                effective_scheduler.check_runner(routing.CheckRunnerRequest(endpoint=endpoint))
                resume_approval(
                    endpoint=endpoint,
                    key=dify_config.INNER_API_KEY or "",
                    checkpoint=checkpoint_bytes,
                    form_ids=form_ids,
                    tenant_id=self.tenant_id,
                    app_id=self.app_id,
                    revision_id=self.revision_id,
                    run_id=self.run_id,
                    pause_id=self.pause_id,
                    end_user_id=self.end_user_id,
                )
                return
            except grpc.RpcError as exc:
                if (
                    exc.code()
                    in (
                        grpc.StatusCode.UNAVAILABLE,
                        grpc.StatusCode.DEADLINE_EXCEEDED,
                        grpc.StatusCode.RESOURCE_EXHAUSTED,
                    )
                    and attempt < len(retry_delays) - 1
                ):
                    continue
                logger.warning(
                    "Standalone approval resume unconfirmed run_id=%s pause_id=%s error=%s",
                    self.run_id,
                    self.pause_id,
                    type(exc).__name__,
                )
                return
            except Exception as exc:
                # Transport and validation exceptions can include private checkpoint data.
                logger.warning(
                    "Standalone approval resume unconfirmed run_id=%s pause_id=%s error=%s",
                    self.run_id,
                    self.pause_id,
                    type(exc).__name__,
                )
                return
