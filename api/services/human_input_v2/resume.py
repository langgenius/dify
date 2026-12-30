"""Choose the approval's execution owner under the run lock; contact it only after commit."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from dify_app_proto.routing.v1 import routing_pb2 as routing

from services.app_runtime import is_standalone_pause_key
from services.app_runtime.ports import SHARED_RUNNER_ID, Router, Scheduler


class PauseFacts(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def workflow_id(self) -> str: ...
    @property
    def state_object_key(self) -> str: ...
    @property
    def resumed_at(self) -> object | None: ...


class LockedRun(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def tenant_id(self) -> str: ...
    @property
    def app_id(self) -> str: ...
    @property
    def workflow_id(self) -> str: ...
    @property
    def created_by(self) -> str: ...
    @property
    def pause(self) -> PauseFacts | None: ...
    @property
    def status(self) -> str: ...
    @property
    def stop_requested_at(self) -> object | None: ...


class HumanInputFormErrorCode(StrEnum):
    NOT_FOUND = "not_found"
    ALREADY_SUBMITTED = "already_submitted"
    EXPIRED = "expired"
    WORKFLOW_NOT_ACTIVE = "workflow_not_active"
    INVALID_INPUT = "invalid_input"


class HumanInputFormError(Exception):
    """A rejection translated to an HTTP response by the owning transport."""

    def __init__(self, code: HumanInputFormErrorCode, *, form_id: str | None = None):
        self.code = code
        # Unknown or unauthorized tokens have no form identity to expose.
        self.form_id = form_id
        super().__init__(code.value)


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
    def from_locked_run(cls, run: LockedRun) -> "StandaloneApproval | None":
        """Return the locked Runner checkpoint, or None when there is no resumable owner."""
        pause = run.pause
        if pause is None or not is_standalone_pause_key(pause.state_object_key):
            return None
        if (
            run.status != "paused"
            or run.stop_requested_at is not None
            or pause.resumed_at is not None
            or pause.workflow_id != run.workflow_id
        ):
            raise HumanInputFormError(HumanInputFormErrorCode.WORKFLOW_NOT_ACTIVE)
        return cls(run.tenant_id, run.app_id, run.workflow_id, run.id, pause.id, run.created_by, pause.state_object_key)

    def dispatch(
        self,
        form_ids: frozenset[str],
        *,
        router: Router,
        scheduler: Scheduler,
        send: Callable[[str, frozenset[str]], None],
        retryable: Callable[[Exception], bool],
    ) -> None:
        """After commit, request admission once. A missing endpoint leaves explicit ResumeRun available.

        A transport error cannot undo an accepted decision. Record the affected pause for reconciliation;
        never retry against another runner or publish a Celery task.
        """
        resolved = router.resolve_resume(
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
        retry_delays = (0.0, 0.1, 0.3)
        for attempt, delay in enumerate(retry_delays):
            if delay > 0:
                time.sleep(delay)
            try:
                if resolved.route.target.runner_id != SHARED_RUNNER_ID:
                    scheduler.check_runner(routing.CheckRunnerRequest(endpoint=endpoint))
                send(endpoint, form_ids)
                return
            except Exception as exc:
                if attempt == len(retry_delays) - 1 or not retryable(exc):
                    logger.warning(
                        "Standalone approval resume unconfirmed run_id=%s pause_id=%s error=%s",
                        self.run_id,
                        self.pause_id,
                        type(exc).__name__,
                    )
                    return
