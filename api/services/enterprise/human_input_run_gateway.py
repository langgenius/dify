"""AppDeploy execution adapter; form and recipient state remains owned by Dify."""

import logging
from enum import StrEnum
from urllib.parse import quote

from pydantic import BaseModel
from sqlalchemy.orm import Session

from repositories.human_input_v2.form_repository import Form
from services.enterprise.base import EnterpriseRequest
from services.errors.enterprise import EnterpriseAPINotFoundError
from services.human_input_v2.run_gateway import HumanInputRunStoppedError

logger = logging.getLogger(__name__)


class RunState(StrEnum):
    PAUSED = "paused"
    RUNNING = "running"
    STOPPED = "stopped"
    FINISHED = "finished"


class PauseState(BaseModel):
    state: RunState
    has_checkpoint: bool


class EnterpriseHumanInputRunGateway:
    """Notify Enterprise without reading or writing a community WorkflowRun."""

    @staticmethod
    def _path(form: Form) -> str:
        """Require a runtime form and encode its persisted application/run IDs."""
        if form.workflow_run_id is None:
            raise ValueError("Enterprise form requires a workflow run")
        return f"/app-deploy/apps/{quote(form.app_id, safe='')}/workflow-runs/{quote(form.workflow_run_id, safe='')}"

    def is_paused(self, form: Form, session: Session) -> bool:
        """Accept only a known paused run with a checkpoint; propagate dependency failures."""
        try:
            state = PauseState.model_validate(EnterpriseRequest.send_request("GET", self._path(form) + "/pause-state"))
        except EnterpriseAPINotFoundError:
            return False
        if state.state == RunState.STOPPED:
            raise HumanInputRunStoppedError
        return state.state == RunState.PAUSED and state.has_checkpoint

    def request_resume(self, form: Form) -> None:
        self._notify(form)

    def stop(self, form: Form, error: str) -> None:
        self._notify(form)

    def _notify(self, form: Form) -> None:
        """Hint after commit; Enterprise reconciles persisted form states even if this fails."""
        try:
            EnterpriseRequest.send_request(
                "POST", self._path(form) + ":notifyFormChanged", timeout=1.0, raise_for_status=True
            )
        except Exception:
            logger.warning(
                "Enterprise HITL notification failed: form_id=%s run_id=%s",
                form.id,
                form.workflow_run_id,
                exc_info=True,
            )
