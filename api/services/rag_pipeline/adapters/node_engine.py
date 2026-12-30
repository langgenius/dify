"""Run isolated pipeline nodes and persist debugger outputs through the configured engine adapters."""

from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session, sessionmaker

from enterprise.telemetry.draft_trace import enqueue_draft_node_execution_trace
from models import Account
from models.dataset import Pipeline
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
)
from repositories.knowledge.pipeline_query_repository import get_pipeline_workflow

if TYPE_CHECKING:
    pass


class PipelineNodeEngine:
    def __init__(
        self,
        session: Session,
        *,
        sessions: sessionmaker[Session],
    ) -> None:
        self._session = session
        self._sessions = sessions

    def get_draft_workflow(self, pipeline: Pipeline) -> Workflow | None:
        return get_pipeline_workflow(pipeline, self._session, published=False)

    def run_draft_workflow_node(
        self,
        pipeline: Pipeline,
        node_id: str,
        user_inputs: dict[str, Any],
        account: Account,
        *,
        dataset_id: str = "",
        datasource: dict[str, Any] | None = None,
    ) -> WorkflowNodeExecutionModel:
        from dify_runner_core.constants import RuntimeExecutionMode
        from sqlalchemy import select

        from adapters.app_runner.pipeline import pipeline_request
        from adapters.app_runner.remote_application import dispatch_remote

        workflow = self.get_draft_workflow(pipeline)
        if workflow is None:
            raise ValueError("Workflow not initialized")
        if not node_id:
            raise ValueError("Node id is required")
        request = pipeline_request(
            workflow,
            user_id=account.id,
            node_id=node_id,
            inputs=user_inputs,
            mode=RuntimeExecutionMode.SINGLE_STEP,
            context={"dataset_id": dataset_id, "credential_actor": True, **(datasource or {})},
        )
        response = dispatch_remote(request, streaming=False)
        with self._sessions() as session:
            row = session.scalar(
                select(WorkflowNodeExecutionModel).where(
                    WorkflowNodeExecutionModel.workflow_run_id == request.run_id,
                    WorkflowNodeExecutionModel.tenant_id == pipeline.tenant_id,
                    WorkflowNodeExecutionModel.app_id == pipeline.id,
                    WorkflowNodeExecutionModel.workflow_id == workflow.id,
                    WorkflowNodeExecutionModel.node_id == node_id,
                )
            )
            if row is None:
                error = response.get("data", {}).get("error") if isinstance(response, dict) else None
                raise ValueError(error or "Workflow node execution not found")
            enqueue_draft_node_execution_trace(
                execution=row, outputs=row.outputs_dict, workflow_execution_id=None, user_id=account.id
            )
            return row

    def set_datasource_variables(
        self, pipeline: Pipeline, args: dict[str, Any], current_user: Account, *, dataset_id: str = ""
    ) -> WorkflowNodeExecutionModel:
        return self.run_draft_workflow_node(
            pipeline,
            args.get("start_node_id") or "",
            {},
            current_user,
            dataset_id=dataset_id,
            datasource={
                "datasource_type": args.get("datasource_type", "online_document"),
                "datasource_info": args.get("datasource_info", {}),
            },
        )
