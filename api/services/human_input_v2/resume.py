"""Choose the approval's execution owner under the run lock; contact it only after commit."""

import logging
from dataclasses import dataclass

from configs import dify_config
from core.app.router.local import resolve_resume_endpoint
from core.app.runner.runtime import resume_approval
from extensions.ext_storage import storage
from graphon.enums import WorkflowExecutionStatus
from models.workflow import WorkflowRun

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
        if pause is None or not pause.standalone:
            return None
        if (
            run.status != WorkflowExecutionStatus.PAUSED
            or run.stop_requested_at is not None
            or pause.resumed_at is not None
            or pause.workflow_id != run.workflow_id
        ):
            raise ValueError("Inactive standalone approval")
        return cls(run.tenant_id, run.app_id, run.workflow_id, run.id, pause.id, run.created_by, pause.state_object_key)

    def dispatch(self, form_ids: frozenset[str]) -> None:
        """After commit, request admission once. A missing endpoint leaves explicit ResumeRun available.

        A transport error cannot undo an accepted decision. Record the affected pause for reconciliation;
        never retry against another runner or publish a Celery task.
        """
        endpoint = resolve_resume_endpoint()
        if not endpoint:
            return
        try:
            resume_approval(
                endpoint=endpoint,
                key=dify_config.INNER_API_KEY or "",
                checkpoint=storage.load(self.checkpoint_key),
                form_ids=form_ids,
                tenant_id=self.tenant_id,
                app_id=self.app_id,
                revision_id=self.revision_id,
                run_id=self.run_id,
                pause_id=self.pause_id,
                end_user_id=self.end_user_id,
            )
        except Exception as exc:
            # Transport and validation exceptions can include private checkpoint data.
            logger.warning(
                "Standalone approval resume unconfirmed run_id=%s pause_id=%s error=%s",
                self.run_id,
                self.pause_id,
                type(exc).__name__,
            )
