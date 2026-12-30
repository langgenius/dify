"""Pinned, non-interactive workflow invocations for evaluation targets and evaluators."""

import hashlib
import logging
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from dify_app_proto.application.v1 import application_pb2 as pb
from dify_runner_core.constants import DEFAULT_ENVIRONMENT_ID, RuntimeExecutionMode
from sqlalchemy import select

from adapters.app_runner.remote_application import dispatch_remote, stop_remote
from adapters.app_runner.requests import _encode_inputs_json
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.db.session_factory import session_factory
from enums.creator import CreatorUserRole
from graphon.enums import WorkflowExecutionStatus
from models.account import Account
from models.enums import WorkflowRunTriggeredFrom
from models.model import App
from models.workflow import Workflow, WorkflowRun

logger = logging.getLogger(__name__)


def stop_evaluation_tasks(tenant_id: str, task_ids: list[str]) -> None:
    """Stop all active attempts for the tenant's selected rows, including overlapping retries."""
    with session_factory.create_session() as session:
        runs = session.scalars(
            select(WorkflowRun).where(
                WorkflowRun.tenant_id == tenant_id,
                WorkflowRun.task_id.in_(task_ids),
                WorkflowRun.created_by_role == CreatorUserRole.ACCOUNT,
                WorkflowRun.triggered_from == WorkflowRunTriggeredFrom.APP_RUN,
                WorkflowRun.status == WorkflowExecutionStatus.RUNNING,
            )
        ).all()
        for run in runs:
            session.expunge(run)
    for run in runs:
        try:
            if not stop_remote(run):
                logger.warning("Runner did not accept stop for evaluation run %s", run.id)
        except Exception:
            logger.exception("Failed to stop evaluation workflow run %s", run.id)


def invoke_evaluation(
    *,
    app_model: App,
    workflow: Workflow,
    user: Account,
    args: Mapping[str, Any],
    task_id: str | None,
    capture_agent_evaluation_trace: bool,
) -> dict[str, Any]:
    """Run one published row under its creator. Retries share a task ID but always get a new run ID."""
    inputs = args.get("inputs")
    if (
        workflow.app_id != app_model.id
        or workflow.tenant_id != app_model.tenant_id
        or workflow.version == Workflow.VERSION_DRAFT
        or not isinstance(inputs, Mapping)
    ):
        raise ValueError("Invalid pinned evaluation workflow")
    request = pb.InvokeRequest(
        app_id=app_model.id,
        revision_id=workflow.id,
        generation=max(1, int(hashlib.sha256(workflow.graph.encode()).hexdigest()[:12], 16)),
        run_id=str(uuid4()),
        execution_mode=RuntimeExecutionMode.NORMAL,
        evaluation_task_id=task_id or str(uuid4()),
        capture_agent_evaluation_trace=capture_agent_evaluation_trace,
        actor=pb.ActorContext(
            tenant_id=app_model.tenant_id,
            environment_id=DEFAULT_ENVIRONMENT_ID,
            user_id=user.id,
            user_from=UserFrom.ACCOUNT,
            invoke_from=InvokeFrom.SERVICE_API,
        ),
        inputs_json=_encode_inputs_json(inputs),
        allow_pause=False,
        detail_view=True,
    )
    response = dispatch_remote(request, streaming=False)
    if not isinstance(response, dict):
        raise RuntimeError("Expected blocking evaluation response")
    return response
