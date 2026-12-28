"""Shared workflow dispatch after HTTP or Celery has resolved the caller and enforced policy."""

from collections.abc import Generator, Mapping
from typing import Any

from context.connection_execution import ConnectionExecutionContext
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from core.app_runner.application import generate
from core.app_runner.local import LocalWorkflowApplication
from models.account import Account
from models.enums import EndUserType
from models.model import App, EndUser
from models.workflow import Workflow
from services.workflow_execution_identity import build_workflow_execution_identity


def generate_workflow(
    generator: WorkflowAppGenerator,
    *,
    app_model: App,
    workflow: Workflow,
    user: Account | EndUser,
    args: Mapping[str, Any],
    connection_context: ConnectionExecutionContext | None,
    invoke_from: InvokeFrom,
    streaming: bool,
    call_depth: int,
    root_node_id: str | None,
    workflow_run_id: str,
    pause_state_config: PauseStateLayerConfig,
) -> Mapping[str, Any] | Generator[Mapping[str, Any] | str]:
    """Use the shared contract for published Service API workflows; never retry a failed invocation."""
    if (
        invoke_from == InvokeFrom.SERVICE_API
        and isinstance(user, EndUser)
        and user.type == EndUserType.SERVICE_API
        and workflow.version != Workflow.VERSION_DRAFT
        and connection_context is None
        and not args.get("files")
    ):
        application = LocalWorkflowApplication(
            generator=generator,
            app=app_model,
            workflow=workflow,
            user=user,
            pause=pause_state_config,
            args=args,
            run_id=workflow_run_id,
            root_node_id=root_node_id,
            call_depth=call_depth,
        )
        return generate(application, application.request(), streaming=streaming)
    return generator.generate(
        app_model=app_model,
        workflow=workflow,
        user=user,
        execution_identity=build_workflow_execution_identity(user),
        args=args,
        connection_context=connection_context,
        invoke_from=invoke_from,
        streaming=streaming,
        call_depth=call_depth,
        root_node_id=root_node_id,
        workflow_run_id=workflow_run_id,
        pause_state_config=pause_state_config,
    )
