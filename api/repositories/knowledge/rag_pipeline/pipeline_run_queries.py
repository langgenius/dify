"""Materialize console run projections through the configured workflow storage backends."""

from sqlalchemy.orm import Session, sessionmaker

from fields.workflow_run_fields import (
    WorkflowRunDetailResponse,
    WorkflowRunNodeExecutionListResponse,
    WorkflowRunNodeExecutionResponse,
    WorkflowRunPaginationResponse,
    node_execution_response_source,
    workflow_run_pagination_response_source,
    workflow_run_response_source,
)
from models.enums import WorkflowRunTriggeredFrom
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from repositories.api_workflow_run_repository import APIWorkflowRunRepository
from repositories.knowledge.rag_pipeline.pipeline_query_repository import get_pipeline_workflow, require_pipeline
from services.errors.app import WorkflowNotFoundError
from services.rag_pipeline.entity.workflow import PipelineScope
from services.workflow_node_execution_trace_service import assemble_workflow_node_execution_traces


class PipelineRunQueries:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        runs: APIWorkflowRunRepository,
        nodes: DifyAPIWorkflowNodeExecutionRepository,
    ) -> None:
        self._sessions = sessions
        self._runs = runs
        self._nodes = nodes

    def list_runs(self, scope: PipelineScope, last_id: str | None, limit: int) -> WorkflowRunPaginationResponse:
        """Read only pipeline run/debug events under the admitted binding."""
        with self._sessions() as session:
            pipeline = require_pipeline(session, scope)
            page = self._runs.get_paginated_workflow_runs(
                tenant_id=pipeline.tenant_id,
                app_id=pipeline.id,
                triggered_from=[
                    WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN,
                    WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING,
                ],
                limit=limit,
                last_id=last_id,
            )
            return WorkflowRunPaginationResponse.model_validate(
                workflow_run_pagination_response_source(page, session=session)
            )

    def detail(self, scope: PipelineScope, run_id: str) -> WorkflowRunDetailResponse | None:
        """Reject unknown or foreign runs and resolve author fields before closing the session."""
        with self._sessions() as session:
            pipeline = require_pipeline(session, scope)
            run = self._runs.get_workflow_run_by_id(tenant_id=pipeline.tenant_id, app_id=pipeline.id, run_id=run_id)
            if run is None:
                return None
            return WorkflowRunDetailResponse.model_validate(workflow_run_response_source(run, session=session))

    def executions(self, scope: PipelineScope, run_id: str) -> WorkflowRunNodeExecutionListResponse | None:
        """Return terminal and retry traces belonging to the requested run."""
        with self._sessions() as session:
            pipeline = require_pipeline(session, scope)
            run = self._runs.get_workflow_run_by_id(tenant_id=pipeline.tenant_id, app_id=pipeline.id, run_id=run_id)
            if run is None:
                return None
            rows = self._nodes.get_executions_by_workflow_run(
                tenant_id=pipeline.tenant_id, app_id=pipeline.id, workflow_run_id=run_id
            )
        with self._sessions() as session:
            return WorkflowRunNodeExecutionListResponse.model_validate(
                {"data": assemble_workflow_node_execution_traces(rows, self._nodes, session=session)}
            )

    def last_execution(self, scope: PipelineScope, node_id: str) -> WorkflowRunNodeExecutionResponse | None:
        """Use the current draft's identity to retrieve the latest single-node execution."""
        with self._sessions() as session:
            pipeline = require_pipeline(session, scope)
            draft = get_pipeline_workflow(pipeline, session, published=False)
            if draft is None:
                raise WorkflowNotFoundError("Workflow not found")
            row = self._nodes.get_node_last_execution(
                tenant_id=pipeline.tenant_id, app_id=pipeline.id, workflow_id=draft.id, node_id=node_id
            )
            if row is None:
                return None
        with self._sessions() as session:
            return WorkflowRunNodeExecutionResponse.model_validate(node_execution_response_source(row, session=session))
