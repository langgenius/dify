"""Dispatch claimed trigger deliveries to the standalone runtime."""

from datetime import datetime
from typing import Protocol
from uuid import uuid4

from adapters.app_runner.remote_application import dispatch_remote
from adapters.app_runner.selector import selected_trigger_request
from graphon.enums import WorkflowExecutionStatus
from models.account import Account
from models.model import App, EndUser
from models.workflow import Workflow
from services.trigger.execution_store import TriggerExecution


class TriggerExecutionModels(Protocol):
    def get_execution_models(self, execution: TriggerExecution) -> tuple[App, Workflow, Account | EndUser]: ...


class WorkflowTriggerExecutionGateway:
    def __init__(self, *, models: TriggerExecutionModels) -> None:
        """Bind the scoped model loader without opening a session."""
        self._models = models

    def run(self, execution: TriggerExecution, started_at: datetime) -> None:
        """Dispatch a newly claimed synchronous delivery once; propagate failures to the log owner."""
        self.dispatch(execution, run_id=str(uuid4()))

    def dispatch(self, execution: TriggerExecution, *, run_id: str) -> None:
        """Use the claimed delivery and assigned run identity; reject unsupported graphs before dispatch.

        The Host projects terminal and paused outcomes. An ambiguous transport failure must never
        cause a second invocation.
        """
        app, workflow, actor = self._models.get_execution_models(execution)
        request = selected_trigger_request(
            app=app,
            workflow=workflow,
            user=actor,
            args={"inputs": dict(execution.data.inputs), "files": list(execution.data.files)},
            run_id=run_id,
            root_node_id=execution.data.root_node_id,
            trigger_delivery_id=execution.log.id,
        )
        if request is None:
            raise ValueError("Trigger workflow or root node is not supported by the runner")
        response = dispatch_remote(request, streaming=False)
        if isinstance(response, dict) and response["data"]["status"] == WorkflowExecutionStatus.FAILED:
            # StartRun may fail before the Host can take ownership of the delivery.
            # Both log owners condition their failure writes on the log still being RUNNING.
            raise RuntimeError(response["data"]["error"] or "Trigger workflow execution failed")
